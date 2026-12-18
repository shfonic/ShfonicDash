#!/usr/bin/env python3
"""Does a lap you drove fit a track map recorded for another game?

Owning the same circuit in two titles should not mean recording it twice —
but a circuit that was reprofiled between the two must not be adopted by
mistake. This answers that from a session you have already driven: no special
recording mode, because every F1 session already stores its raw driven path in
world coordinates (the ``W`` rows).

    python3 tools/match_track.py logs/session_20261004_1750_hotlap.csv

With no further arguments it finds every map in ``tracks/`` for the same
circuit name — including the ones recorded under a *different game id*, which
is the whole point — and scores the lap against each.

    --tracks DIR     where the maps live (default: ../tracks)
    --map FILE       score against one specific map instead of searching
    --verbose        list every labelled section's divergence, not just the worst
    --adopt          write the matched map as this game's own copy
    --force          adopt even on a 'partial' — say so only if you disagree
                     with the divergence it found

Read `frame:` first when comparing two different games. If it says the frames
are not shared, nothing else in the report means anything until the two
recordings are aligned — see the module docstring of sessionlog/track_match.py.
"""
import argparse
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "src"))

from core.track_recorder import _slug               # noqa: E402
from sessionlog import lines, parser, track_match   # noqa: E402

_VERDICT_NOTE = {
    "match": "same layout — safe to adopt this map",
    "partial": "same circuit, but part of it has moved — look at where",
    "mismatch": "not this circuit",
    "different_frame": "the two recordings are not in the same coordinate "
                       "frame; nothing above can be compared until they are "
                       "aligned",
}


def _load_maps(tracks_dir):
    out = []
    try:
        names = sorted(os.listdir(tracks_dir))
    except OSError:
        return out
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(tracks_dir, name), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("track"):
            out.append((name, data))
    return out


def _report(name, tmap, result, verbose):
    print(f"  {name}")
    print(f"    game {tmap.get('game')!r}   length "
          f"{tmap.get('game_track_length_m')} m   "
          f"classes {sorted((tmap.get('lines') or {}))}")
    if result is None:
        print("    no racing line or edges to measure against\n")
        return
    f = result["frame"]
    print(f"    {track_match.summary_line(result)}")
    print(f"    verdict {result['verdict']}  —  "
          f"{_VERDICT_NOTE.get(result['verdict'], '')}")
    print(f"    offsets: median {result['median_m']} m   p95 {result['p95_m']} m"
          f"   max {result['max_m']} m   on-line {result['on_track']:.0%}")
    print(f"    frame: shared={f['shared']}  extents {f['driven_extent_m']} vs "
          f"{f['map_extent_m']}  centroid gap {f['centroid_gap_m']} m")
    worst = result["worst"] if verbose else result["worst"][:4]
    for w in worst:
        print(f"      {w['label']:<28} {w['offset_m']:7.1f} m  "
              f"at {w['distance']:.0f} m")
    if result["diverged"] and not result["worst"]:
        d = result["diverged"]
        print(f"      diverges at {len(d)} stations, "
              f"{d[0]:.0f}–{d[-1]:.0f} m round the lap "
              f"(map has no labelled sections to name them)")
    print()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session", help="a session CSV containing W rows")
    ap.add_argument("--tracks", default=os.path.join(_ROOT, "tracks"))
    ap.add_argument("--map", default=None, help="score against this map only")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--adopt", action="store_true",
                    help="write the matched map as this game's own copy")
    ap.add_argument("--force", action="store_true",
                    help="adopt even when the verdict is not a clean match")
    args = ap.parse_args(argv)

    try:
        with open(args.session, encoding="utf-8") as f:
            session = parser.parse(f.read())
    except OSError as exc:
        print(f"cannot read {args.session}: {exc}")
        return 2

    track = session.get("track") or ""
    car_class = session.get("car_class") or ""
    game = session.get("game") or ""
    path = lines.best_world_path(session)

    print(f"\nsession  {os.path.basename(args.session)}")
    print(f"  game {game!r}  track {track!r}  class {car_class!r}  "
          f"{session.get('session_type')!r}")
    if not path:
        print("\n  No driven path in this file. The W rows are written for F1 "
              "sessions from v0.74.0 on, once a lap completes — an older file, "
              "or one with no completed lap, has nothing to compare.\n")
        return 1
    print(f"  driven path: {len(path)} stations\n")

    if args.map:
        with open(args.map, encoding="utf-8") as f:
            tmap = json.load(f)
        _report(os.path.basename(args.map), tmap,
                track_match.compare(path, tmap, car_class), args.verbose)
        return 0

    candidates = [(n, m) for n, m in _load_maps(args.tracks)
                  if (m.get("track") or "").strip().lower() == track.strip().lower()]
    if not candidates:
        print(f"  No map in {args.tracks} is for {track!r}. Nothing to adopt — "
              f"this circuit has to be recorded.\n")
        return 1

    own = [c for c in candidates if c[1].get("game") == game]
    other = [c for c in candidates if c[1].get("game") != game]
    if own:
        print("THIS GAME'S OWN MAP (expect a match — it is the control)\n")
        for name, tmap in own:
            _report(name, tmap, track_match.compare(path, tmap, car_class),
                    args.verbose)
    results = []
    if other:
        print("MAPS FROM OTHER GAMES (the question)\n")
        for name, tmap in other:
            res = track_match.compare(path, tmap, car_class)
            _report(name, tmap, res, args.verbose)
            results.append((name, tmap, res))

    if args.adopt:
        return _adopt(results, game, car_class, args.tracks, args.force)
    adoptable = [r for r in results if r[2] and r[2]["verdict"] == "match"]
    if adoptable:
        print(f"  Re-run with --adopt to write this map as {game}'s own copy.\n")
    return 0


def _adopt(results, game, car_class, tracks_dir, force):
    """Write the matched map as the adopting game's own copy."""
    if own := [r for r in results if r[2] and r[2]["verdict"] == "match"]:
        name, tmap, res = own[0]
    elif force and results:
        name, tmap, res = results[0]
        print(f"  --force: adopting on a '{res['verdict']}' verdict.\n")
    else:
        verdicts = ", ".join(sorted({r[2]["verdict"] for r in results if r[2]}))
        print(f"  Nothing to adopt — no map came back 'match' "
              f"({verdicts or 'no candidates'}). A 'partial' means the layout "
              f"really has changed: record this circuit rather than adopt it, "
              f"or --force if you disagree.\n")
        return 1

    import datetime
    now = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    new_map = track_match.adopt(tmap, game, car_class, source_name=name, now=now)

    out_name = f"{_slug(game)}_{_slug(new_map['track'])}.json"
    out_path = os.path.join(tracks_dir, out_name)
    if os.path.exists(out_path):
        print(f"  {out_name} already exists — not overwriting. Delete it first "
              f"if you mean to replace it.\n")
        return 1
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(new_map, f, indent=2)
    print(f"  Wrote {out_path}")
    print(f"    game {game!r}  track {new_map['track']!r}  "
          f"class {car_class!r} seeded from {name}")
    print(f"    Gears are null — fill them in the map utility. The line was "
          f"copied, not driven here; re-drive it to make it this game's own.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
