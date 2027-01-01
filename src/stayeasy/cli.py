"""Terminal-only StayEasy administrator account commands."""

import argparse
import getpass
import logging
import os
import sys
import uuid
import warnings
from enum import IntEnum
from typing import Never

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

import stayeasy.db_models  # noqa: F401
from stayeasy.core.config import Settings
from stayeasy.core.database import DatabaseManager
from stayeasy.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from stayeasy.core.logging import configure_logging, correlation_id_var, register_sensitive_values
from stayeasy.modules.accounts.bootstrap import (
    BootstrapCompatibilityError,
    bootstrap_identity,
    bootstrap_initial_admin,
    check_initial_admin_available,
    validate_bootstrap_password,
)
from stayeasy.modules.accounts.bootstrap_target import (
    BootstrapPrivilegeError,
    BootstrapTarget,
    BootstrapTargetError,
    configured_database,
    verify_bootstrap_target,
)
from stayeasy.modules.accounts.recovery import preview_admin_recovery, recover_admin_password

logger = logging.getLogger(__name__)
APPLICATION_SCHEMA = "public"


class Exit(IntEnum):
    SUCCESS = 0
    INPUT = 2
    CANCELLED = 3
    TERMINAL = 4
    CONFIGURATION = 5
    DATABASE = 6
    MIGRATIONS = 7
    PRIVILEGES = 8
    ADMIN_EXISTS = 9
    INITIALIZED = 10
    CONCURRENT = 11
    TRANSACTION = 12
    INCONSISTENT = 13
    RECOVERY_TARGET = 14
    INTERRUPTED = 130


class PrivateArgumentParser(argparse.ArgumentParser):
    def error(self, _message: str) -> Never:
        # ArgumentParser would otherwise repeat unknown arguments verbatim.
        self.exit(
            Exit.INPUT,
            "Use stayeasy admin bootstrap or stayeasy admin reset-password. "
            "Enter inputs only at the terminal.\n",
        )


def _report(exit_code: Exit, message: str, *, recovery: bool = False) -> Exit:
    event = "auth.admin_recovery_cli" if recovery else "auth.admin_bootstrap_cli"
    logger.info(
        event,
        extra={"event": event, "outcome": exit_code.name.lower()},
    )
    print(message, file=sys.stdout if exit_code == Exit.SUCCESS else sys.stderr)
    return exit_code


def _has_terminal() -> bool:
    return all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))


def _run_account_command(settings: Settings, *, recovery: bool) -> Exit:
    database = configured_database(settings.database_url_value)
    manager = DatabaseManager(settings.model_copy(update={"db_echo": False}))
    operation = "recovery" if recovery else "provisioning"
    writing = False

    def report(code: Exit, message: str) -> Exit:
        return _report(code, message, recovery=recovery)

    def verify(db: Session) -> BootstrapTarget:
        return verify_bootstrap_target(
            db,
            database=database,
            schema=APPLICATION_SCHEMA,
            require_tls=settings.is_production,
            recovery=recovery,
        )

    try:
        sys.stdout.write(f"StayEasy Administrator {operation.title()}\n")
        factory = manager.get_session_factory()
        with factory() as db:
            db.execute(text("SET TRANSACTION READ ONLY"))
            target = verify(db)
            if not recovery:
                check_initial_admin_available(db)
        sys.stdout.write("Configuration, database, revision and privileges verified.\n")
        sys.stdout.write(
            f"Target {settings.env} database {target.database!a}, schema {target.schema!a}.\n"
        )
        account = None
        identity = None
        if recovery:
            identifier = input("Administrator account UUID or login email: ")
            with factory() as db:
                db.execute(text("SET TRANSACTION READ ONLY"))
                if verify(db) != target:
                    raise BootstrapTargetError("The target changed during selection. Start again.")
                account = preview_admin_recovery(db, identifier)
            state = "ACTIVE" if account.is_active else "DISABLED"
            sys.stdout.write(f"Account {account.user_id}. Role: admin. Status: {state}.\n")
            if account.all_administrators_inactive:
                sys.stdout.write(
                    "All administrator accounts are inactive. Recovery preserves account status.\n"
                )
            email = account.email
        else:
            sys.stdout.write("Administrator slot available.\nAssigned role: admin\n")
            identity = bootstrap_identity(email=input("Email: "), full_name=input("Full name: "))
            email = identity.email

        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Password: ")
            confirmation = getpass.getpass("Confirm password: ")
        if password != confirmation:
            return report(Exit.INPUT, "The password confirmation did not match.")
        validate_bootstrap_password(password, email=email, settings=settings)
        action = "password recovery" if recovery else "administrator creation"
        if input(f"Confirm {action}? [y/N]: ").strip().lower() not in {"y", "yes"}:
            return report(Exit.CANCELLED, f"Administrator {operation} cancelled.")

        writing = True
        with factory() as db:
            if verify(db) != target:
                raise BootstrapTargetError("The target changed during confirmation. Start again.")
            if account is not None:
                revoked = recover_admin_password(
                    db,
                    target=account,
                    password=password,
                    settings=settings,
                    operator_uid=os.getuid(),
                )
            else:
                assert identity is not None
                bootstrap_initial_admin(
                    db,
                    email=identity.email,
                    full_name=identity.full_name,
                    password=password,
                    settings=settings,
                    operator_uid=os.getuid(),
                )
        if account is not None:
            return report(
                Exit.SUCCESS, f"Administrator password recovered. Sessions revoked: {revoked}."
            )
        return report(Exit.SUCCESS, "Administrator created successfully. Status: ACTIVE.")
    except getpass.GetPassWarning:
        return report(Exit.TERMINAL, "Hidden password input is unavailable. Use a secure terminal.")
    except EOFError:
        return report(Exit.CANCELLED, f"Input ended. Administrator {operation} cancelled.")
    except BadRequestError as exc:
        return report(Exit.INPUT, exc.message)
    except (ForbiddenError, NotFoundError) as exc:
        return report(Exit.RECOVERY_TARGET, exc.message)
    except ConflictError as exc:
        if exc.code in {"initial_admin_exists", "already_initialized"} and writing:
            return report(
                Exit.CONCURRENT, "Another operation claimed administrator initialization."
            )
        outcome = {
            "initial_admin_exists": Exit.ADMIN_EXISTS,
            "already_initialized": Exit.INITIALIZED,
            "bootstrap_state_inconsistent": Exit.INCONSISTENT,
            "duplicate_email": Exit.INPUT,
            "recovery_target_changed": Exit.CONCURRENT,
            "recovery_target_invalid": Exit.RECOVERY_TARGET,
        }.get(exc.code, Exit.TRANSACTION)
        return report(outcome, exc.message)
    except BootstrapPrivilegeError as exc:
        return report(Exit.PRIVILEGES, str(exc))
    except BootstrapCompatibilityError as exc:
        return report(Exit.MIGRATIONS, str(exc))
    except DBAPIError as exc:
        sqlstate = getattr(exc.orig, "sqlstate", None)
        if sqlstate == "42501":
            return report(Exit.PRIVILEGES, "The PostgreSQL role lacks required permissions.")
        if writing and sqlstate in {"40001", "40P01", "55P03"}:
            return report(
                Exit.CONCURRENT, f"A concurrent database operation prevented {operation}."
            )
        if not writing and isinstance(exc, OperationalError | InterfaceError):
            return report(Exit.DATABASE, "Unable to connect to or check the application database.")
        return report(
            Exit.TRANSACTION, "Database operation failed. Verify account state before retrying."
        )
    except SQLAlchemyError:
        return report(
            Exit.TRANSACTION, "Database operation failed. Verify account state before retrying."
        )
    finally:
        manager.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = PrivateArgumentParser(prog="stayeasy")
    admins = parser.add_subparsers(required=True).add_parser(
        "admin", help="Administrator account operations"
    )
    commands = admins.add_subparsers(dest="command", required=True)
    commands.add_parser("bootstrap", help="Create the initial administrator")
    commands.add_parser("reset-password", help="Recover an existing administrator credential")
    recovery = parser.parse_args(argv).command == "reset-password"
    if not _has_terminal():
        return _report(
            Exit.TERMINAL,
            "Administrator commands require an interactive terminal.",
            recovery=recovery,
        )

    correlation = correlation_id_var.set(uuid.uuid4().hex)
    try:
        settings = Settings()
        configure_logging(level=settings.log_level, use_json=settings.log_json)
        register_sensitive_values(settings.all_secret_values)
        return _run_account_command(settings, recovery=recovery)
    except ValidationError:
        return _report(
            Exit.CONFIGURATION, "Application configuration is invalid.", recovery=recovery
        )
    except BootstrapTargetError as exc:
        return _report(Exit.CONFIGURATION, str(exc), recovery=recovery)
    except KeyboardInterrupt:
        return _report(
            Exit.INTERRUPTED,
            "Command interrupted. Verify account state before retrying.",
            recovery=recovery,
        )
    except Exception:
        return _report(
            Exit.TRANSACTION,
            "Administrator command failed. Verify account state before retrying.",
            recovery=recovery,
        )
    finally:
        correlation_id_var.reset(correlation)
