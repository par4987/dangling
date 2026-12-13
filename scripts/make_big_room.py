#!/usr/bin/env python
"""Build a large synthetic data room to exercise long-context packing offline.

Each copy is the sample room with a marker line, so the packed corpus grows
linearly with ``--copies``. It is a scale test for packing and budget
behaviour, not an audit-quality test: the same deliberate issues repeat.

    python scripts/make_big_room.py --copies 300
    python -m dangling pack examples/big-room --budget 3800000
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=str(ROOT / "examples" / "data-room"))
    parser.add_argument("--out", default=str(ROOT / "examples" / "big-room"))
    parser.add_argument("--copies", type=int, default=300)
    parser.add_argument("--clean", action="store_true", help="Delete the output first.")
    args = parser.parse_args()

    source, out = Path(args.source), Path(args.out)
    if out.exists() and args.clean:
        shutil.rmtree(out)
    for copy in range(1, args.copies + 1):
        target = out / f"deal-{copy:04d}"
        target.mkdir(parents=True, exist_ok=True)
        for document in sorted(source.rglob("*")):
            if not document.is_file():
                continue
            relative = document.relative_to(source)
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            text = document.read_text(encoding="utf-8", errors="replace")
            destination.write_text(
                f"<!-- synthetic copy {copy} of the Halcon data room -->\n{text}",
                encoding="utf-8",
            )
    print(f"wrote {args.copies} copies under {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
