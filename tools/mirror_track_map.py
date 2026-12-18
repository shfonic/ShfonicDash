#!/usr/bin/env python3
"""Mirror a saved track map across its Z axis (negate every X).

For maps recorded before a source's handedness was corrected — Forza
Motorsport maps saved before v0.146.2 came out mirror-imaged. Re-driving the
whole map would fix it too; this saves the forty minutes.

Mirroring turns the driver's left into their right, so the two edges swap as
well as flip, and the start/finish heading is negated (heading is
atan2(dx, dz), so negating dx negates it). Lap distances, sections and gears
are measured along the lap and are untouched.

    python tools/mirror_track_map.py tracks/fm_road-atlanta-club.json
    python tools/mirror_track_map.py --dry-run tracks/fm_*.json

The original is kept beside the file as <name>.json.bak.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys


def _flip(points):
    return [[-p[0], p[1]] for p in points] if points else points


def mirror(m: dict) -> dict:
    m = dict(m)
    m["left_edge"], m["right_edge"] = _flip(m.get("right_edge")), _flip(m.get("left_edge"))
    if m.get("pit_lane"):
        m["pit_lane"] = _flip(m["pit_lane"])
    sf = m.get("sf_line")
    if sf and sf.get("pos"):
        m["sf_line"] = dict(sf, pos=[-sf["pos"][0], sf["pos"][1]],
                            heading=-sf.get("heading", 0.0))
    if m.get("sectors"):
        m["sectors"] = [dict(s, pos=[-s["pos"][0], s["pos"][1]]) if s.get("pos") else s
                        for s in m["sectors"]]
    lines = {}
    for cls, entry in (m.get("lines") or {}).items():
        entry = dict(entry)
        if entry.get("racing_line"):
            entry["racing_line"] = _flip(entry["racing_line"])
        lines[cls] = entry
    if "lines" in m:
        m["lines"] = lines
    return m


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    for path in args.files:
        with open(path) as f:
            m = json.load(f)
        if args.dry_run:
            print(f"would mirror {path} ({m.get('game')} {m.get('track')})")
            continue
        shutil.copy2(path, path + ".bak")
        with open(path, "w") as f:
            json.dump(mirror(m), f, indent=2)
        print(f"mirrored {path}  (original kept as {path}.bak)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
