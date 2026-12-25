"""CLI entry point for idempotent remote PostgreSQL bootstrap.

Usage:
    uv run python scripts/bootstrap_db.py
"""

import json
import sys
from dataclasses import asdict
from pathlib import Path

from stayeasy.core.config import Settings
from stayeasy.core.db_bootstrap import bootstrap_databases


def main() -> int:
    settings = Settings()
    if not settings.database_bootstrap_url_value:
        sys.stderr.write(
            "STAYEASY_DATABASE_BOOTSTRAP_URL is not set in .env or environment.\n"
            "Configure it locally (never paste credentials into chat) and re-run.\n"
        )
        return 2
    try:
        report = bootstrap_databases(settings, env_path=Path(".env"), write_env=True)
    except Exception as exc:
        # Never print raw SQLAlchemy URLs or exception payloads containing credentials.
        sys.stderr.write(f"Bootstrap failed ({type(exc).__name__}).\n")
        return 1
    sys.stdout.write(json.dumps(asdict(report), indent=2) + "\n")
    return 0 if report.completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
