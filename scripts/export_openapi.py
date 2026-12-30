"""Write or check the standard versioned StayEasy OpenAPI integration artifact."""

import argparse
import json
from pathlib import Path

from stayeasy.core.config import Settings
from stayeasy.main import create_app

OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "openapi.json"


def render_openapi() -> str:
    settings = Settings(
        _env_file=None,
        env="test",
        app_name="StayEasy API",
        api_v1_prefix="/api/v1",
        docs_enabled=True,
        database_url=None,
        database_migration_url=None,
        database_bootstrap_url=None,
        test_database_url=None,
        test_database_migration_url=None,
    )
    return json.dumps(create_app(settings).openapi(), indent=2, sort_keys=True) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the checked-in spec differs.")
    args = parser.parse_args()
    spec = render_openapi()
    if args.check:
        if not OUTPUT.is_file() or OUTPUT.read_text(encoding="utf-8") != spec:
            parser.exit(
                1, "docs/openapi.json is missing or out of date. Run scripts/export_openapi.py.\n"
            )
    else:
        OUTPUT.write_text(spec, encoding="utf-8")


if __name__ == "__main__":
    main()
