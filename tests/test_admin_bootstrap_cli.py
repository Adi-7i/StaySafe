"""Terminal input, failures and command routing without database writes."""

import argparse
import getpass
import uuid
import warnings
from contextlib import nullcontext
from typing import Any

import pytest

from stayeasy import cli
from stayeasy.core.config import Settings
from stayeasy.core.exceptions import ConflictError
from stayeasy.modules.accounts.bootstrap import BootstrapCompatibilityError
from stayeasy.modules.accounts.bootstrap_target import BootstrapPrivilegeError, BootstrapTarget
from stayeasy.modules.accounts.recovery import RecoveryTarget

_FIXTURE_URL = "postgresql://operator:synthetic@example.invalid/configured"
_SYNTHETIC = "Fictional long passphrase 42"


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    monkeypatch.setattr(cli, "_has_terminal", lambda: True)
    settings = Settings(env="test", _env_file=None, database_url=_FIXTURE_URL, log_json=False)
    target = BootstrapTarget("configured", "public", 12345, "operator")
    writes: list[dict[str, Any]] = []

    class FakeSession:
        def execute(self, _statement: object) -> None:
            pass

    class FakeManager:
        def __init__(self, _settings: Settings) -> None:
            pass

        def get_session_factory(self) -> Any:
            return lambda: nullcontext(FakeSession())

        def dispose(self) -> None:
            pass

    monkeypatch.setattr(cli, "Settings", lambda: settings)
    monkeypatch.setattr(cli, "DatabaseManager", FakeManager)
    monkeypatch.setattr(cli, "verify_bootstrap_target", lambda *_args, **_kwargs: target)
    monkeypatch.setattr(cli, "check_initial_admin_available", lambda _db: None)
    monkeypatch.setattr(cli, "bootstrap_initial_admin", lambda _db, **kwargs: writes.append(kwargs))
    return writes


def _answers(monkeypatch: pytest.MonkeyPatch, answers: list[str], passwords: list[str]) -> None:
    fields, hidden = iter(answers), iter(passwords)
    monkeypatch.setattr("builtins.input", lambda _prompt: next(fields))
    monkeypatch.setattr(getpass, "getpass", lambda _prompt: next(hidden))


@pytest.mark.parametrize(
    ("email", "passwords", "confirmation", "expected"),
    [
        ("no-address", [], "yes", cli.Exit.INPUT),
        ("@example.invalid", [], "yes", cli.Exit.INPUT),
        ("admin@example.invalid", [_SYNTHETIC, "different"], "yes", cli.Exit.INPUT),
        ("admin@example.invalid", ["short", "short"], "yes", cli.Exit.INPUT),
        ("admin@example.invalid", ["", ""], "yes", cli.Exit.INPUT),
        ("admin@example.invalid", [_SYNTHETIC, _SYNTHETIC], "no", cli.Exit.CANCELLED),
        ("admin@example.invalid", [_SYNTHETIC, _SYNTHETIC], "", cli.Exit.CANCELLED),
    ],
)
def test_input_refusal_performs_no_mutation(
    terminal: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    email: str,
    passwords: list[str],
    confirmation: str,
    expected: cli.Exit,
) -> None:
    _answers(monkeypatch, [email, "Synthetic Operator", confirmation], passwords)
    assert cli.main(["admin", "bootstrap"]) == expected
    assert terminal == []


@pytest.mark.parametrize(
    ("error", "expected"),
    [(EOFError(), cli.Exit.CANCELLED), (KeyboardInterrupt(), cli.Exit.INTERRUPTED)],
)
def test_interrupted_input(
    terminal: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
    expected: cli.Exit,
) -> None:
    def interrupted(_prompt: str) -> str:
        raise error

    monkeypatch.setattr("builtins.input", interrupted)
    assert cli.main(["admin", "bootstrap"]) == expected
    assert terminal == []


def test_getpass_fallback_aborts_before_echo(
    terminal: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _answers(monkeypatch, ["admin@example.invalid", "Synthetic Operator"], [])

    def fallback(_prompt: str) -> str:
        warnings.warn("Hidden input failed", getpass.GetPassWarning, stacklevel=1)
        pytest.fail("fallback continued")

    monkeypatch.setattr(getpass, "getpass", fallback)
    assert cli.main(["admin", "bootstrap"]) == cli.Exit.TERMINAL
    assert terminal == []
    assert "Hidden password input is unavailable" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["bootstrap", "reset-password"])
def test_noninteractive_and_arguments_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    monkeypatch.setattr(cli, "_has_terminal", lambda: False)
    assert cli.main(["admin", command]) == cli.Exit.TERMINAL
    with pytest.raises(SystemExit) as caught:
        cli.main(["admin", command, "--password", _SYNTHETIC])
    assert caught.value.code == cli.Exit.INPUT
    captured = capsys.readouterr()
    assert _SYNTHETIC not in captured.out + captured.err


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (BootstrapCompatibilityError("Apply the authorized migration."), cli.Exit.MIGRATIONS),
        (BootstrapPrivilegeError("Insufficient PostgreSQL access."), cli.Exit.PRIVILEGES),
        (
            ConflictError("Existing administrator", code="initial_admin_exists"),
            cli.Exit.ADMIN_EXISTS,
        ),
        (ConflictError("Already initialized", code="already_initialized"), cli.Exit.INITIALIZED),
        (ConflictError("Inconsistent", code="bootstrap_state_inconsistent"), cli.Exit.INCONSISTENT),
    ],
)
def test_preflight_failure_precedes_input(
    terminal: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    status: cli.Exit,
) -> None:
    def fail(*_a: object, **_kw: object) -> None:
        raise error

    monkeypatch.setattr(cli, "verify_bootstrap_target", fail)
    monkeypatch.setattr(
        "builtins.input", lambda _: pytest.fail("credential prompt before preflight")
    )
    assert cli.main(["admin", "bootstrap"]) == status
    assert terminal == []


def test_terminal_confirms_before_write_and_keeps_credentials_out_of_output(
    terminal: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _answers(
        monkeypatch,
        [" Admin@example.invalid ", " Synthetic Operator ", "y"],
        [_SYNTHETIC, _SYNTHETIC],
    )
    assert cli.main(["admin", "bootstrap"]) == cli.Exit.SUCCESS
    assert len(terminal) == 1 and terminal[0]["email"] == "admin@example.invalid"
    assert terminal[0]["full_name"] == "Synthetic Operator"
    captured = capsys.readouterr()
    assert "Status: ACTIVE" in captured.out
    assert all(value not in captured.out + captured.err for value in (_SYNTHETIC, _FIXTURE_URL))


def test_private_argument_parser_error_never_repeats_input(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser: argparse.ArgumentParser = cli.PrivateArgumentParser()
    with pytest.raises(SystemExit):
        parser.error(_SYNTHETIC)
    assert _SYNTHETIC not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        ("cancel", cli.Exit.CANCELLED),
        ("mismatch", cli.Exit.INPUT),
        ("weak", cli.Exit.INPUT),
        ("eof", cli.Exit.CANCELLED),
        ("interrupt", cli.Exit.INTERRUPTED),
        ("echo", cli.Exit.TERMINAL),
    ],
)
def test_recovery_handles_password_input_without_exposing_credentials(
    terminal: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: str,
    expected: cli.Exit,
) -> None:
    target = RecoveryTarget(uuid.uuid4(), False, True, "identified@example.invalid", "private")
    monkeypatch.setattr(cli, "preview_admin_recovery", lambda *_: target)
    monkeypatch.setattr(cli, "recover_admin_password", lambda *_a, **kw: terminal.append(kw))
    passwords = {
        "mismatch": [_SYNTHETIC, "different"],
        "weak": ["", ""],
    }.get(failure, [_SYNTHETIC, _SYNTHETIC])
    _answers(monkeypatch, [str(target.user_id), "no"], passwords)
    errors = {"eof": EOFError, "interrupt": KeyboardInterrupt, "echo": getpass.GetPassWarning}
    if failure in errors:

        def fail(_prompt: str) -> str:
            raise errors[failure]()

        monkeypatch.setattr(getpass, "getpass", fail)
    assert cli.main(["admin", "reset-password"]) == expected
    assert terminal == []
    captured = capsys.readouterr()
    assert "All administrator accounts are inactive" in captured.out
    assert all(value not in captured.out + captured.err for value in (_SYNTHETIC, _FIXTURE_URL))
