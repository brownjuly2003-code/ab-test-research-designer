"""Standalone, offline command line for verifying one Trialmark archive."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.backend.app.evidence.abx import verify_bundle
from app.backend.app.evidence.abx.design import apply_design_policy


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trialmark-verify",
        description="Verify one Trialmark ABX archive offline and emit JSON.",
    )
    parser.add_argument("archive", type=Path)
    parser.add_argument("--require-design-conformance", action="store_true",
                        help="Require the declared design to match the binary kernel.")
    parser.add_argument("--require-statistical-replay", action="store_true",
                        help="Require binary statistics to match the bound aggregates.")
    return parser


def _print_json(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 for a conforming archive and 1 for a structured rejection."""

    args = _parser().parse_args(argv)
    result = verify_bundle(args.archive)
    accepted = apply_design_policy(result, required=args.require_design_conformance,
                                   require_replay=args.require_statistical_replay)
    _print_json(result)
    return 0 if accepted else 1


if __name__ == "__main__":
    sys.exit(main())
