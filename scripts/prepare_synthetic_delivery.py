"""Prepare a verified portable synthetic export in a new local directory."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.verify_synthetic_export import _read_file, verify_export


def prepare_delivery(source: Path, output_dir: Path) -> dict[str, Any]:
    source = source.resolve()
    output_dir = output_dir.absolute()
    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError(f"destination already exists: {output_dir}")
    verified = verify_export(source)
    names = [*verified["verified_artifacts"], "report.json"]
    with tempfile.TemporaryDirectory(prefix="trialmark-delivery-") as temporary:
        staging = Path(temporary)
        for name in names:
            limit = 64 * 1024 if name == "report.json" else 16 * 1024 * 1024
            (staging / name).write_bytes(_read_file(source, name, limit))
        result = verify_export(staging)
        output_dir.mkdir(parents=True, exist_ok=False)
        for name in names:
            with (output_dir / name).open("xb") as stream:
                stream.write((staging / name).read_bytes())
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = prepare_delivery(args.source, args.output_dir)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
