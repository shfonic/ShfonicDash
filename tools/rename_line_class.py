#!/usr/bin/env python3
"""Move a track map's racing line from one car class to another.

Forza Motorsport filed every car as class "fm" before v0.148.0, so a line
recorded in a GT3 car before then is under "fm". Re-file it rather than
re-drive it:

    python tools/rename_line_class.py tracks/fm_road-atlanta-club.json fm gt3

Only the racing-line entry moves (its gears and notes go with it); the
circuit's edges, pit lane and corners are shared by every class and are left
alone. Refuses to overwrite a line the target class already has unless
--force. The original is kept beside the file as <name>.json.bak.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys


def rename(m: dict, old: str, new: str, force: bool = False) -> dict:
    lines = dict(m.get("lines") or {})
    if old not in lines:
        raise ValueError(f"no racing line for class {old!r} "
                         f"(this map has: {', '.join(sorted(lines)) or 'none'})")
    if new in lines and not force:
        raise ValueError(f"class {new!r} already has a line — use --force to replace it")
    lines[new] = lines.pop(old)
    return dict(m, lines=lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file")
    ap.add_argument("old_class")
    ap.add_argument("new_class")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    with open(args.file) as f:
        m = json.load(f)
    try:
        out = rename(m, args.old_class, args.new_class, args.force)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    shutil.copy2(args.file, args.file + ".bak")
    with open(args.file, "w") as f:
        json.dump(out, f, indent=2)
    print(f"{args.file}: line moved {args.old_class} → {args.new_class} "
          f"(original kept as {args.file}.bak)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
