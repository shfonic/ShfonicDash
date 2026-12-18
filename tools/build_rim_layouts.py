#!/usr/bin/env python3
"""Generate the rim-display layouts (`src/dashboard/configs/rim/`) from the
normal ones.

While the steering-wheel rim is live it carries speed, gear, revs and the
pedals, so the 7" screen repeating them wastes its two biggest slots. A rim
layout is the normal layout with those readouts taken out and the space given
to things the rim has no room for:

- the centre (the rev arc's slot): the spotter for race and qualifying, the
  corner-ahead mini-map for practice and hotlap;
- the pedals' slot (race): the car's settings (bias / mix / TC / ABS / engine
  temp) over a damage panel;
- practice / hotlap: the settings in the free space under the right column;
- qualifying: the settings under the sector times;
- every layout: brake temps on the tyre car.

Generated rather than hand-copied so the two sets cannot drift: improve
`formula1_race.json` and re-run this, and the rim version follows. Hand edits
to files under `rim/` are overwritten — change the rules here instead.

    python3 tools/build_rim_layouts.py           # write
    python3 tools/build_rim_layouts.py --check   # exit 1 if out of date
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIGS = os.path.join(ROOT, "src", "dashboard", "configs")
RIM = os.path.join(CONFIGS, "rim")

# Classes that get a rim set, and the session layouts each one has.
CLASSES = ("formula1", "formula1_2026", "f2")
SESSIONS = ("race", "qualifying", "practice", "hotlap")

# What the rim already shows. Removed outright; the two big ones donate their
# slots below.
_ON_THE_RIM = {"RevArcWidget", "PedalsWidget", "GearWidget", "SpeedWidget",
               "RPMGaugeWidget", "RevSweepWidget"}

# The centre (RevArc's slot). Racing sessions are about the cars around you;
# lap sessions are about the corner coming up.
_CENTRE = {
    "race":       {"type": "SpotterWidget", "range_m": 28},
    "qualifying": {"type": "SpotterWidget", "range_m": 28},
    "practice":   {"type": "MiniMapWidget"},
    "hotlap":     {"type": "MiniMapWidget"},
}

_SETUP = {"type": "CarSetupWidget", "show_engine_temp": True}
_GAP = 6
# Below this the setup cells' text stops fitting.
_SETUP_MIN_H = 46
_SETUP_H = 58
# Right-column limit for lap-session layouts: the sector-times row starts at
# y≈340 on every one of them.
_RIGHT_COLUMN_BOTTOM = 334


def _slot(widget: dict) -> dict:
    return {k: widget[k] for k in ("x", "y", "width", "height")}


def build(car_class: str, session: str) -> dict | None:
    src = os.path.join(CONFIGS, f"{car_class}_{session}.json")
    if not os.path.isfile(src):
        return None
    with open(src) as f:
        cfg = json.load(f)

    widgets = []
    for w in cfg["widgets"]:
        if w["type"] == "RevArcWidget":
            widgets.append({**_CENTRE[session], **_slot(w)})
        elif w["type"] == "PedalsWidget":
            # Settings on top, damage beneath — the pedals had the tallest
            # slot in the right column.
            setup_h = _SETUP_H if w["height"] >= 170 else 52
            widgets.append({**_SETUP, "x": w["x"], "y": w["y"],
                            "width": w["width"], "height": setup_h})
            widgets.append({"type": "DamageWidget", "x": w["x"],
                            "y": w["y"] + setup_h + _GAP,
                            "width": w["width"],
                            "height": w["height"] - setup_h - _GAP})
        elif w["type"] in _ON_THE_RIM:
            continue
        elif w["type"] == "TyreCarWidget":
            widgets.append({**w, "show_brake_temps": True})
        else:
            widgets.append(dict(w))

    if not any(w["type"] == "CarSetupWidget" for w in widgets):
        _place_setup(widgets)

    out = {"name": f"{cfg['name']} · Rim"}
    out.update({k: v for k, v in cfg.items() if k not in ("name", "widgets")})
    # What the picker's card says: the layout is defined by what it hands
    # to the wheel, not by the screen layout it was built from.
    out["description"] = ("Speed, gear, revs and pedals on the wheel; "
                          "spotter, setup and damage here")
    out["widgets"] = widgets
    return out


def _place_setup(widgets: list) -> None:
    """Find room for the settings cells in a layout with no pedals slot."""
    sectors = next((w for w in widgets if w["type"] == "SectorTimesWidget"),
                   None)
    table = any(w["type"] == "QualifyingTableWidget" for w in widgets)
    if table and sectors:
        # Qualifying: the table owns the right; the space under the sector
        # times on the left is free.
        y = sectors["y"] + sectors["height"] + _GAP + 2
        widgets.append({**_SETUP, "x": sectors["x"], "y": y,
                        "width": sectors["width"],
                        "height": min(_SETUP_H, 474 - y)})
        return
    # Lap sessions: under the right column (ERS / DRS / Aero).
    column = [w for w in widgets if w["x"] >= 540 and 100 <= w["y"] < 330]
    if not column:
        return
    bottom = max(w["y"] + w["height"] for w in column)
    if _RIGHT_COLUMN_BOTTOM - bottom - _GAP < _SETUP_MIN_H:
        # The 2026 Aero panel stacks its two cells at full height; side by
        # side (its row layout, under 86 px) they leave room for the setup.
        for w in column:
            if w["type"] == "AeroWidget" and w["height"] > 60:
                w["height"] = 54
        bottom = max(w["y"] + w["height"] for w in column)
    y = bottom + _GAP
    h = min(_SETUP_H, _RIGHT_COLUMN_BOTTOM - y)
    if h < _SETUP_MIN_H:
        return
    x = min(w["x"] for w in column)
    width = max(w["x"] + w["width"] for w in column) - x
    widgets.append({**_SETUP, "x": x, "y": y, "width": width, "height": h})


def main(argv) -> int:
    check = "--check" in argv
    os.makedirs(RIM, exist_ok=True)
    stale = []
    for car_class in CLASSES:
        for session in SESSIONS:
            cfg = build(car_class, session)
            if cfg is None:
                continue
            path = os.path.join(RIM, f"{car_class}_{session}.json")
            text = json.dumps(cfg, indent=4, ensure_ascii=False) + "\n"
            current = open(path).read() if os.path.isfile(path) else None
            if current == text:
                continue
            stale.append(os.path.relpath(path, ROOT))
            if not check:
                with open(path, "w") as f:
                    f.write(text)
    for p in stale:
        print(("out of date: " if check else "wrote ") + p)
    return 1 if (check and stale) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
