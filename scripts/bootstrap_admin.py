"""Controlled CLI for creating the initial StayEasy administrator account.

Reads credentials from protected environment variables:
  - STAYEASY_BOOTSTRAP_ADMIN_EMAIL
  - STAYEASY_BOOTSTRAP_ADMIN_NAME
  - STAYEASY_BOOTSTRAP_ADMIN_PASSWORD
or interactively via stdin/getpass when attached to a TTY. Never prints secrets.
"""

import getpass
import sys

import stayeasy.db_models  # noqa: F401
from stayeasy.core.config import Settings
from stayeasy.core.database import db_manager
from stayeasy.modules.accounts.bootstrap import bootstrap_initial_admin


def main() -> int:
    settings = Settings()
    email = settings.bootstrap_admin_email
    full_name = settings.bootstrap_admin_name
    password = settings.bootstrap_admin_password_value

    if not email and sys.stdin.isatty():
        email = input("Initial admin email: ").strip()
    if not full_name and sys.stdin.isatty():
        full_name = input("Initial admin full name: ").strip()
    if not password and sys.stdin.isatty():
        password = getpass.getpass("Initial admin password: ")

    if not email or not full_name or not password:
        sys.stderr.write(
            "Missing bootstrap admin credentials. Provide STAYEASY_BOOTSTRAP_ADMIN_EMAIL, "
            "STAYEASY_BOOTSTRAP_ADMIN_NAME, and STAYEASY_BOOTSTRAP_ADMIN_PASSWORD in environment "
            "or run interactively on a TTY.\n"
        )
        return 2

    session = db_manager.get_session_factory()()
    try:
        admin_id = bootstrap_initial_admin(
            session,
            email=email,
            full_name=full_name,
            password=password,
            settings=settings,
        )
    except Exception as exc:
        session.rollback()
        sys.stderr.write(f"Admin bootstrap aborted ({type(exc).__name__}): {exc}\n")
        return 1
    finally:
        session.close()
        db_manager.dispose()

    sys.stdout.write(f"Initial administrator created successfully (id={admin_id}).\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
