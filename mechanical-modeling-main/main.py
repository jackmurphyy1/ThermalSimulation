"""Project entrypoint for parameter-driven FreeCAD package generation."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _bootstrap_import_path() -> None:
    """Allow running from source without installing the package."""
    repo_root = Path(__file__).resolve().parent
    src_path = repo_root / "src"
    if str(src_path) not in sys.path:
        sys.path.insert(0, str(src_path))


def main() -> int:
    _bootstrap_import_path()

    from fc_parametric.models.vsvj1760 import build_cli, run_from_cli

    parser = build_cli()
    args = parser.parse_args()
    result = run_from_cli(args)

    if args.dry_run:
        print(json.dumps(result, indent=2))
        return 0

    if result.get("status") == "ok":
        print(f"Model generated: {result['output_file']}")
        return 0

    print(result.get("error", "Unknown error while generating model."), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
