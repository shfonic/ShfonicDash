#!/usr/bin/env python3
"""Generate the GT dashboards from one definition.

The design is the Claude Design GT boards (`ideas/ShfonicDash GT dashboards.html`):
a row of round shift lights, a header strip, three columns of outlined tiles
(272 · 224 · 272 px) and a row of tiles along the bottom. Every GT class
shares it, so the layouts are generated rather than copied — a fix to the
race board here reaches GT3, GT4, GTE and the GT7 views at once, and
`test_gt_layouts_are_up_to_date_with_the_generator` holds the files to it.
Hand edits to the generated files are overwritten; change this instead.

The same grammar carries the **F1 / F2 boards** (`ideas/ShfonicDash GT
dashboards - F1 F2.html`): alternate views for `formula1`, `formula1_2026`
and `f2` (`<class>_raceboard`, `<class>_qualiboard`, `<class>_hotlapboard`), never auto-selected —
swiped to or picked on the DASHBOARDS screen — so the existing F1 layouts
stay the default. A view's suffix must be one token (`raceboard`, not
`race_board`): `_configs_for_class` reads a multi-token suffix as a
different car class.

Each tile names a priority list of sources (`dashboard/widgets/tile_sources.py`):
the same layout serves Forza Motorsport, which reports no gaps, and Project
CARS 2, which does, and the first source a game reports wins.

    python3 tools/build_gt_layouts.py           # write
    python3 tools/build_gt_layouts.py --check   # exit 1 if out of date
"""

import contextlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIGS = os.path.join(ROOT, "src", "dashboard", "configs")

# class → (display name, tyre window °C)
CLASSES = {
    "gt3": ("GT3", 60, 105),
    "gt4": ("GT4", 60, 105),
    "gte": ("GTE", 60, 105),
}
# GT7 sends one class for every car, so its GT boards are alternate views —
# swiped to or picked on the DASHBOARDS screen, never selected on their own.
# One-token suffixes: `gt7_gt_race` read as a class "gt7_gt", so the boards
# were never in GT7's swipe set or picker (v0.158.0–v0.164.0).
GT7_VIEWS = {"gt7_raceboard": "race", "gt7_practiceboard": "practice",
             "gt7_hotlapboard": "hotlap", "gt7_enduranceboard": "endurance"}

# ── Geometry (px, from the design) ──────────────────────────────────────────
PAD = 8
COL_L, COL_M, COL_R = (8, 272), (288, 224), (520, 272)
LED = {"type": "ShiftLightsWidget", "x": 0, "y": 8, "width": 800, "height": 20,
       "count": 15, "style": "round", "lamp_px": 16, "pitch": 40, "ring": False,
       "flag_blink": True}
HEADER_Y, HEADER_Y_NOLED = 40, 8
MAIN_Y, MAIN_Y_NOLED = 80, 48
MAIN_BOTTOM = 372
BOTTOM_Y, BOTTOM_H = 384, 88
GAP = 12


def _tile(sources, x, y, w, h, size=40, **kw):
    return {"type": "TileWidget", "x": x, "y": y, "width": w, "height": h,
            "sources": sources, "size": size, **kw}


def _left_column(specs):
    """specs: [(sources, size, weight)] stacked down the left column, the
    weights setting each tile's share of the height. Returns widgets with
    the reflowed position for a layout without shift lights."""
    out = []
    for led_top, key in ((MAIN_Y, "led"), (MAIN_Y_NOLED, "noled")):
        total = MAIN_BOTTOM - led_top - GAP * (len(specs) - 1)
        units = sum(s[2] for s in specs)
        y = led_top
        for k, (sources, size, weight, kind) in enumerate(specs):
            h = round(total * weight / units) if k < len(specs) - 1 else MAIN_BOTTOM - y
            if key == "led":
                if kind == "history":
                    w = {"type": "LapHistoryTileWidget", "x": COL_L[0], "y": y,
                         "width": COL_L[1], "height": h, "rows": 5}
                elif kind == "standings":
                    w = {"type": "StandingsTileWidget", "x": COL_L[0], "y": y,
                         "width": COL_L[1], "height": h}
                elif kind.startswith("ers:"):
                    w = {"type": "ERSTileWidget", "x": COL_L[0], "y": y,
                         "width": COL_L[1], "height": h, "kind": kind[4:]}
                else:
                    w = _tile(sources, COL_L[0], y, COL_L[1], h, size)
                out.append(w)
            else:
                out[k]["no_shift_lights"] = {"y": y, "height": h}
            y += h + GAP
    return out


def _centre(chips=()):
    speed = _tile(["speed"], COL_M[0], MAIN_Y, COL_M[1], 68, 52)
    speed["no_shift_lights"] = {"y": MAIN_Y_NOLED}
    gear_y = MAIN_Y + 68 + GAP
    gear_y2 = MAIN_Y_NOLED + 68 + GAP
    gear = {"type": "GearTileWidget", "x": COL_M[0], "y": gear_y, "width": COL_M[1],
            "height": MAIN_BOTTOM - gear_y,
            # Shift lights are switched off because the wheel has its own;
            # a rev bar here would put back exactly what the driver removed.
            "no_shift_lights": {"y": gear_y2, "height": MAIN_BOTTOM - gear_y2}}
    if chips:
        # The F1 / F2 boards: revs as a number between the digit and the
        # mode chips.
        gear["chips"] = list(chips)
        gear["rpm"] = True
    return [speed, gear]


def _tyres(cold, hot, brakes=False, style=""):
    w = {"type": "TyreTileWidget", "x": COL_R[0], "y": MAIN_Y, "width": COL_R[1],
         "height": MAIN_BOTTOM - MAIN_Y, "cold_temp": cold, "hot_temp": hot,
         "no_shift_lights": {"y": MAIN_Y_NOLED, "height": MAIN_BOTTOM - MAIN_Y_NOLED}}
    if style:
        w["style"] = style
    if brakes:
        w["show_brake_temps"] = True
        w["size"] = 36
    return w


PEDALS_H = 64


def _with_pedals(widgets: list) -> list:
    """Throttle and brake under the tyres: the tyre tile gives up the
    bottom of the right column to a PEDALS tile, with and without the
    shift lights."""
    out = []
    for w in widgets:
        if w["type"] == "TyreTileWidget":
            w = dict(w, height=w["height"] - PEDALS_H - GAP, size=34)
            w["no_shift_lights"] = dict(w["no_shift_lights"],
                                        height=w["no_shift_lights"]["height"] - PEDALS_H - GAP)
            out.append(w)
            out.append({"type": "PedalsTileWidget", "x": COL_R[0],
                        "y": MAIN_BOTTOM - PEDALS_H, "width": COL_R[1],
                        "height": PEDALS_H})
            continue
        out.append(w)
    return out


def _bottom(cells, height=None):
    """cells: [(kind, width, sources, size)] left to right; the last cell
    takes whatever width is left."""
    out, x = [], PAD
    right = 800 - PAD
    for k, (kind, width, sources, size) in enumerate(cells):
        if k == len(cells) - 1:
            width = right - x
        base = {"x": x, "y": BOTTOM_Y, "width": width, "height": height or BOTTOM_H}
        if kind == "sectors":
            out.append({"type": "SectorTileWidget", **base})
        elif kind.startswith("ers:"):
            out.append({"type": "ERSTileWidget", **base, "kind": kind[4:],
                        "compact": True})
        elif kind == "aids":
            out.append({"type": "AidsTileWidget", **base,
                        "fallback": sources or ["tyre_wear", "top_speed"]})
        else:
            out.append({"type": "TileWidget", **base, "sources": sources, "size": size})
        x += width + 8
    return out


def _header(right, label=""):
    w = {"type": "GTHeaderWidget", "x": PAD, "y": HEADER_Y, "width": 800 - 2 * PAD,
         "height": 28, "right": right,
         "no_shift_lights": {"y": HEADER_Y_NOLED}}
    if label:
        w["label"] = label
    return w


# ── The boards ──────────────────────────────────────────────────────────────

TIME_W = 160


def _timing(lap=("lap_time",), best=("best_lap",)):
    """The timing block every board's bottom row starts with, left to right:
    the sector splits, the lap they add up to, the best lap it is measured
    against. One block in one place on every board, so the eye goes there
    without searching."""
    return [("sectors", 168, None, 0), ("tile", TIME_W, list(lap), 28),
            ("tile", TIME_W, list(best), 28)]


def board(kind: str, cold: int, hot: int) -> list:
    # Every board's bottom row starts with the same timing block (_timing);
    # the best lap appears nowhere else.
    if kind == "race":
        left = [(["delta"], 40, 1, ""),
                (["gap_ahead", "last_lap"], 40, 1, ""),
                (["gap_behind", "theoretical"], 40, 1, "")]
        bottom = _timing() + [("tile", 112, ["fuel", "top_speed"], 28),
                              ("aids", 0, ["remaining", "race_clock", "tyre_wear"], 0)]
        return ([_header(["pos"])] + _left_column(left) + _centre()
                + [_tyres(cold, hot)] + _bottom(bottom))
    if kind == "qualifying":
        # The design's GAP TO POLE and TYRE SET: no GT game reports either,
        # so the last lap is read against the best, and the theoretical best
        # takes the tyre-set tile.
        left = [(["last_lap"], 40, 1, ""),
                (["theoretical", "top_speed"], 40, 1, ""),
                (["delta"], 40, 1, "")]
        bottom = _timing(["lap_time_sector"], ["best_lap_pos"]) + [
            ("tile", 112, ["fuel", "top_speed"], 28),
            ("aids", 0, ["track_temp", "top_speed"], 0)]
        return ([_header(["time_left", "pos"])] + _left_column(left) + _centre()
                + [_tyres(cold, hot)] + _bottom(bottom))
    if kind in ("hotlap", "practice"):
        if kind == "hotlap":
            left = [(["delta"], 40, 1, ""),
                    (["last_lap"], 40, 1, ""),
                    (["theoretical", "top_speed"], 40, 1, "")]
        else:
            left = [(["delta"], 40, 89, ""),
                    ([], 0, 191, "history")]
        bottom = _timing() + [("tile", 136, ["sector_target", "top_speed"], 28),
                              ("aids", 0, ["track_temp", "top_speed"], 0)]
        header = _header(["valid"], "PRACTICE" if kind == "practice" else "")
        return ([header] + _left_column(left) + _centre()
                + [_tyres(cold, hot)] + _bottom(bottom))
    if kind == "endurance":
        left = [(["fuel_laps", "fuel"], 40, 1, ""),
                (["pit_window", "last_lap"], 40, 1, ""),
                (["stint"], 40, 1, "")]
        bottom = _timing() + [("tile", 112, ["water_temp", "track_temp", "tyre_wear"], 28),
                              ("aids", 0, ["remaining", "race_clock", "position"], 0)]
        return ([_header(["pos"], "ENDURANCE")] + _left_column(left) + _centre()
                + [_tyres(cold, hot, brakes=True)] + _bottom(bottom))
    raise ValueError(kind)


# ── The F1 / F2 boards ──────────────────────────────────────────────────────

# class → (name, overtaking aid, energy tile kind or None, chips in a race,
# chips in qualifying). F2 has DRS and no hybrid; the 2026 car has boost in
# place of DRS, and its straight/corner mode on the gear tile.
F1_CLASSES = {
    "formula1":      ("F1", "drs", "ers", ["drs"], ["drs"]),
    "formula1_2026": ("F1 2026", "boost", "battery", ["aero", "boost"], ["aero"]),
    "f2":            ("F2", "drs", None, ["drs"], ["drs"]),
}
# Core temperatures: the design draws 108 °C amber and 104 °C white.
F1_COLD, F1_HOT = 80, 115


TO_BEAT_H = 66
# The hybrid boards' battery: a tile drawn as a battery across the foot of
# the screen (BatteryTileWidget), roughly the Ferrari dash's proportion. The
# main area and the bottom row give up the height for it (_hybrid_geometry).
BATTERY_H = 38
HYBRID_MAIN_BOTTOM, HYBRID_BOTTOM_Y, HYBRID_BOTTOM_H = 346, 358, 72


@contextlib.contextmanager
def _hybrid_geometry(hybrid: bool):
    """The hybrid boards' vertical geometry for the duration of a build.
    The column helpers read the module's geometry at call time, so this
    swaps it rather than thread a parameter through every one of them."""
    global MAIN_BOTTOM, BOTTOM_Y, BOTTOM_H
    saved = MAIN_BOTTOM, BOTTOM_Y, BOTTOM_H
    if hybrid:
        MAIN_BOTTOM, BOTTOM_Y, BOTTOM_H = (HYBRID_MAIN_BOTTOM, HYBRID_BOTTOM_Y,
                                           HYBRID_BOTTOM_H)
    try:
        yield
    finally:
        MAIN_BOTTOM, BOTTOM_Y, BOTTOM_H = saved


def _battery_tile() -> dict:
    y = BOTTOM_Y + BOTTOM_H + 8
    return {"type": "BatteryTileWidget", "x": PAD, "y": y,
            "width": 800 - 2 * PAD, "height": BATTERY_H}


def _hotlap_side() -> list:
    """The F1 hotlap board's right column: the corner-ahead map over the
    TO BEAT tile (the best lap here from earlier sessions). The pedals go
    under them, as on every board."""
    to_beat_y = MAIN_BOTTOM - PEDALS_H - GAP - TO_BEAT_H
    out = []
    for key, top in (("led", MAIN_Y), ("noled", MAIN_Y_NOLED)):
        geo = {"y": top, "height": to_beat_y - GAP - top}
        if key == "led":
            out.append({"type": "MiniMapTileWidget", "x": COL_R[0],
                        "width": COL_R[1], **geo})
        else:
            out[0]["no_shift_lights"] = geo
    out.append(_tile(["to_beat"], COL_R[0], to_beat_y,
                     COL_R[1], TO_BEAT_H, 30))
    out.append({"type": "PedalsTileWidget", "x": COL_R[0],
                "y": MAIN_BOTTOM - PEDALS_H, "width": COL_R[1],
                "height": PEDALS_H})
    return out


def _foot(cells, energy) -> list:
    """The bottom row, and on a hybrid car the battery strip under it."""
    return _bottom(cells, BOTTOM_H) + ([_battery_tile()] if energy else [])


def _rim_centre(kind: str) -> list:
    """The centre column while the rim carries speed, gear, revs and the
    mode chips: the cars around you in a race, the corner ahead otherwise —
    the same choice the cockpit rim layouts make."""
    w = ({"type": "SpotterTileWidget", "range_m": 28} if kind == "race"
         else {"type": "MiniMapTileWidget", "range_m": 260})
    w.update({"x": COL_M[0], "y": MAIN_Y, "width": COL_M[1],
              "height": MAIN_BOTTOM - MAIN_Y,
              "no_shift_lights": {"y": MAIN_Y_NOLED,
                                  "height": MAIN_BOTTOM - MAIN_Y_NOLED}})
    return [w]


def _rim_hotlap_side() -> list:
    """The hotlap board's right column with the rim: the map has moved to
    the centre and the pedals are on the wheel, so TO BEAT over the tyres."""
    beat = _tile(["to_beat"], COL_R[0], MAIN_Y, COL_R[1], TO_BEAT_H, 30)
    beat["no_shift_lights"] = {"y": MAIN_Y_NOLED}
    tyres = _tyres(F1_COLD, F1_HOT, style="wear")
    for geo, top in ((tyres, MAIN_Y), (tyres["no_shift_lights"], MAIN_Y_NOLED)):
        geo["y"] = top + TO_BEAT_H + GAP
        geo["height"] = MAIN_BOTTOM - geo["y"]
    return [beat, tyres]


def f1_board(cls: str, kind: str, rim: bool = False) -> list:
    """The same bottom row as the GT boards: the timing block first. `rim`
    builds the version for while the wheel's rim display is live (see
    _rim_centre)."""
    _, aid, energy, race_chips, quali_chips = F1_CLASSES[cls]
    if kind == "race":
        # The charge is on the gear tile; the 2025 car's deploy mode takes
        # the slot its energy tile had, everything else the delta.
        third = ((["ers_mode"], 40, 1, "") if energy == "ers"
                 else (["delta"], 40, 1, ""))
        left = [([f"gap_ahead_{aid}", "last_lap"], 40, 1, ""),
                ([f"gap_behind_{aid}", "theoretical"], 40, 1, ""),
                third]
        fuel = ["fuel_margin", "fuel"] if energy else ["fuel_margin_laps", "fuel"]
        bottom = _timing() + [("tile", 112, fuel, 28), ("tile", 74, ["brake_bias"], 28),
                              ("tile", 0, ["diff"], 28)]
        return ([_header(["pos"])] + _left_column(left)
                + (_rim_centre(kind) if rim else _centre(race_chips))
                + [_tyres(F1_COLD, F1_HOT, style="wear")] + _foot(bottom, energy))
    if kind in ("qualifying", "hotlap"):
        # Qualifying: the order around you, and the best lap read against
        # pole. Time trial / practice: your own last laps.
        second = ([], 0, 191, "standings" if kind == "qualifying" else "history")
        middle = (("tile", 128, ["ers_mode"], 28) if energy == "ers" else
                  ("tile", 128, ["fuel_margin_laps", "fuel"], 28))
        left = [(["delta"], 40, 89, ""), second]
        best = ["best_lap_pole", "best_lap_pos"] if kind == "qualifying" else ["best_lap"]
        bottom = _timing(best=best) + [middle, ("tile", 64, ["brake_bias"], 28),
                                       ("tile", 0, ["diff"], 28)]
        right = ["time_left", "pos"] if kind == "qualifying" else ["time_left", "valid"]
        # Over a run of hot laps the tyres hold one temperature, so the time
        # trial board spends the right column on the corner ahead and the
        # record you are chasing instead.
        if kind == "qualifying":
            side = [_tyres(F1_COLD, F1_HOT, style="wear")]
        else:
            side = _rim_hotlap_side() if rim else _hotlap_side()
        return ([_header(right)] + _left_column(left)
                + (_rim_centre(kind) if rim else _centre(quali_chips)) + side
                + _foot(bottom, energy))
    raise ValueError(kind)




# The picker's name and one-line description. Names are "Family · Purpose":
# the picker groups by the family and its title already names the car and
# session, so neither is repeated here.
_GT_NAMES = {
    "race": ("Tiles · Race", "Delta, gaps ahead and behind, gear, tyres, pedals, sectors, fuel"),
    "qualifying": ("Tiles · Qualifying", "Last lap, theoretical, delta, gear, tyres, pedals, sectors, best lap"),
    "hotlap": ("Tiles · Hotlap", "Delta, last and theoretical lap, gear, tyres, pedals, sectors, best lap"),
    "practice": ("Tiles · Practice (last 5 laps)", "Delta, your last five laps, gear, tyres, pedals, sectors"),
    "endurance": ("Tiles · Endurance", "Fuel laps, pit window, stint time, tyres with brake temps"),
}
_F1_NAMES = {
    "race": "Tiles · Race",
    "qualifying": "Tiles · Qualifying (standings)",
    "hotlap": "Tiles · Hotlap (last 5 laps)",
}


_F1_SESSIONS = {"race": ["race"], "qualifying": ["qualifying"],
                "hotlap": ["hotlap", "practice"]}
_RIM_DESCRIPTIONS = {
    "race": "Speed, gear, revs and pedals on the wheel; cars around you here",
    "qualifying": "Speed, gear, revs and pedals on the wheel; corner ahead and standings here",
    "hotlap": "Speed, gear, revs and pedals on the wheel; corner ahead and time to beat here",
}


def _f1_description(cls: str, kind: str) -> str:
    if kind == "qualifying":
        return "P1 and the cars around you, delta, sectors, best lap to pole"
    if kind == "hotlap":
        return "Delta, your last five laps, corner-ahead map, best lap here to beat"
    if cls == "formula1_2026":
        return "Gaps with boost, delta, gear and revs, S mode, tyre wear, pedals, battery"
    if cls == "f2":
        return "Gaps with DRS, delta, gear and revs, tyre wear, pedals, fuel margin"
    return "Gaps with DRS, ERS mode, gear and revs, tyre wear, pedals, battery"


def build(kind: str, cold: int, hot: int) -> dict:
    widgets = board(kind, cold, hot)
    if kind != "endurance":      # its tyre tile carries brake temps too
        widgets = _with_pedals(widgets)
    name, description = _GT_NAMES[kind]
    return {"name": name, "description": description, "skin": "gt",
            "flag_banner": "header", "widgets": [LED] + widgets}


def layouts() -> dict:
    out = {}
    for cls, (label, cold, hot) in CLASSES.items():
        for kind in ("race", "qualifying", "hotlap", "practice", "endurance"):
            out[f"{cls}_{kind}"] = build(kind, cold, hot)
    for stem, kind in GT7_VIEWS.items():
        cfg = build(kind, 60, 105)
        if kind != "endurance":
            # The view name is not a session, so the Tiles theme is told
            # which session each board is for.
            cfg = {**cfg, "sessions": [kind]}
            cfg = {k: cfg[k] for k in ("name", "description", "sessions", "skin",
                                       "flag_banner", "widgets")}
        out[stem] = cfg
    for cls in F1_CLASSES:
        for kind, view in (("race", "raceboard"), ("qualifying", "qualiboard"),
                           ("hotlap", "hotlapboard")):
            with _hybrid_geometry(bool(F1_CLASSES[cls][2])):
                widgets = _with_pedals(f1_board(cls, kind))
                # The rim set (configs/rim/): the wheel carries speed, gear,
                # revs, pedals and the mode chips, so they leave the screen.
                rim_widgets = f1_board(cls, kind, rim=True)
            # The sessions this board is the Tiles theme's layout for (see
            # dashboard_prefs.theme_path) — its file name is a view, not a
            # session, so it has to say.
            sessions = _F1_SESSIONS[kind]
            out[f"{cls}_{view}"] = {
                "name": _F1_NAMES[kind], "description": _f1_description(cls, kind),
                "sessions": sessions,
                "skin": "gt", "flag_banner": "header",
                "widgets": [LED] + widgets}
            out[f"rim/{cls}_{view}"] = {
                "name": f"{_F1_NAMES[kind]} · Rim",
                "description": _RIM_DESCRIPTIONS[kind],
                "sessions": sessions,
                "skin": "gt", "flag_banner": "header",
                "widgets": [LED] + rim_widgets}
    return out


def main(argv) -> int:
    check = "--check" in argv
    stale = []
    for stem, cfg in layouts().items():
        path = os.path.join(CONFIGS, f"{stem}.json")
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
