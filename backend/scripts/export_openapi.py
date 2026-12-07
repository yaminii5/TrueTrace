"""Export FastAPI OpenAPI schema to docs/api-spec.yaml or verify zero CI drift."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import yaml

from productensure.core.config import BACKEND_DIR, get_settings

REPO_ROOT = BACKEND_DIR.parent
DEFAULT_OUT = REPO_ROOT / "docs" / "api-spec.yaml"


def _ensure_fallback_env() -> None:
    """Provide safe dummy env defaults when running in CI without backend/.env."""
    defaults = {
        "ENVIRONMENT": "test",
        "DATABASE_URL": "postgresql+psycopg://pe_app:pe_app@127.0.0.1:5432/productensure",
        "MIGRATOR_DATABASE_URL": (
            "postgresql+psycopg://pe_migrator:pe_migrator@127.0.0.1:5432/productensure"
        ),
        "JWT_SECRET": "ci-openapi-export-placeholder-secret-32chars",
    }
    for key, val in defaults.items():
        os.environ.setdefault(key, val)


def render_openapi_yaml() -> str:
    """Build FastAPI app and serialize its OpenAPI schema as deterministic YAML."""
    _ensure_fallback_env()
    get_settings.cache_clear()
    from productensure.main import create_app

    spec = create_app().openapi()
    rendered: str = yaml.safe_dump(spec, sort_keys=False, allow_unicode=True)
    return rendered


def main() -> None:
    parser = argparse.ArgumentParser(description="Export or verify FastAPI OpenAPI YAML.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if committed OpenAPI YAML differs from generated schema.",
    )
    args = parser.parse_args()

    rendered = render_openapi_yaml()
    if args.check:
        if not args.out.exists():
            print(f"Missing OpenAPI file: {args.out}", file=sys.stderr)
            raise SystemExit(1)
        existing = args.out.read_text(encoding="utf-8")
        if existing != rendered:
            print(
                f"OpenAPI drift detected in {args.out}. Re-run `python -m scripts.export_openapi`.",
                file=sys.stderr,
            )
            raise SystemExit(1)
        print(f"OpenAPI schema matches {args.out} cleanly.")
        return

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(rendered, encoding="utf-8")
    print(f"Wrote OpenAPI schema to {args.out} ({len(rendered)} bytes).")


if __name__ == "__main__":
    main()
