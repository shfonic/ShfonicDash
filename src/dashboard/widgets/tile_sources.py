"""What a GT tile shows — the data half of the GT dashboards (gt_tiles.py).

The GT layouts serve several games under one car class: a GT3 in Forza
Motorsport and a GT3 in Project CARS 2 both resolve to `gt3_race.json`. The
games report very different things — PC2 sends the gap to the cars around you
and Forza does not; Forza's fuel is a percentage and PC2's is litres — so a
tile cannot name one field and hope. Each tile names a **priority list** of
sources instead, and the first one this game reports wins:

    "sources": ["gap_ahead", "last_lap"]

Every source is a function ``(data, session) -> Reading | None``. ``None``
means *this game does not report it*, never "zero" — the tile then tries the
next source, and only when every one of them is out does it draw its first
caption over a dash. A tile is never blank and never shows a number the game
did not send.

Pure Python (no pygame) so the selection rules are unit-tested directly.
Colours are **role names** (``"green"``, ``"amber"`` …), resolved against the
design system at draw time so the active skin applies.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from core.telemetry_model import lap_offset, shown_lap

from . import units


@dataclass
class Reading:
    caption: str
    value: str
    colour: str = "text"
    foot_label: str = ""
    foot_value: str = ""
    foot_colour: str = "text"
    suffix: str = ""          # small unit after the value ("laps")
    border: str = ""          # role for the tile's frame, "" = the default


# ── Formatting ──────────────────────────────────────────────────────────────

MINUS = "−"
DASH = "—"


def fmt_lap(t: float) -> str:
    """1:47.820 — or 58.214 under a minute is still drawn 0:58.214, as the
    design does, so the column of lap times keeps one shape."""
    if not t or t <= 0:
        return DASH
    m, s = divmod(t, 60.0)
    return f"{int(m)}:{s:06.3f}"


def fmt_signed(d: float, places: int = 3) -> str:
    sign = MINUS if d < 0 else "+"
    return f"{sign}{abs(d):.{places}f}"


def fmt_clock(seconds: float) -> str:
    """10:02, or 1:52:10 past the hour."""
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def _fmt_temp(c: float) -> str:
    return f"{units.convert_temp(c):.0f}"


def _speed(kmh: float) -> str:
    return f"{units.convert_speed(kmh):.0f}"


# ── Shared derivations ──────────────────────────────────────────────────────

def _session_attr(session, name, default=None):
    return getattr(session, name, default) if session is not None else default


def best_lap(data, session) -> float:
    b = _session_attr(session, "best_lap", 0.0) or 0.0
    return b if b > 0 else (data.best_lap if data.best_lap > 0 else 0.0)


def best_sectors(data, session) -> tuple:
    """(s1, s2, s3) best this session — from the completed laps where there
    are any (that is what every game produces), else the source's own."""
    laps = _session_attr(session, "laps", []) or []
    out = []
    for key, fallback in (("s1_t", data.best_sector1), ("s2_t", data.best_sector2),
                          ("s3_t", data.best_sector3)):
        times = [l[key] for l in laps if not l.get("invalid") and l.get(key)]
        out.append(min(times) if times else (fallback if fallback > 0 else 0.0))
    return tuple(out)


def lap_invalid(data, session) -> bool:
    return bool(data.lap_invalid or _session_attr(session, "running_lap_invalid", False))


def fuel_unit(data) -> str:
    """Forza reports fuel as a fraction of the tank; F1 in kilograms."""
    if data.game in ("fm", "fh6"):
        return "%"
    if data.game.startswith("f1"):
        return "KG"
    return "L"


def fuel_per_lap(data, session) -> float:
    if data.fuel_per_lap > 0:
        return data.fuel_per_lap
    return _session_attr(session, "fuel_per_lap", 0.0) or 0.0


def fuel_laps_left(data, session) -> float:
    # F1 sends a margin (fuel_delta_laps) and its fuel_laps_remaining is that
    # margin clamped at zero, not laps of fuel — so F1 is derived like the
    # games that send nothing.
    if data.fuel_laps_remaining > 0 and data.fuel_delta_laps is None:
        return data.fuel_laps_remaining
    fpl = fuel_per_lap(data, session)
    return data.fuel_remaining / fpl if fpl > 0 and data.fuel_remaining > 0 else 0.0


def laps_to_go(data, session) -> float:
    """Laps still to run including this one, 0.0 where it cannot be said.

    A lap race counts down from total_laps; a timed race divides the clock
    by a representative lap. A practice session has neither.
    """
    lap = shown_lap(data)
    if data.total_laps > 0 and lap > 0:
        return max(0.0, data.total_laps - lap + 1)
    if data.session_time_remaining > 0:
        lap = best_lap(data, session) or data.last_lap
        if lap > 0:
            # The lap under way finishes after the flag, so it counts too.
            return math.ceil(data.session_time_remaining / lap) + 1.0
    return 0.0


def _fuel(v: float, unit: str) -> str:
    return f"{v:.0f}" if unit == "%" else f"{v:.1f}"


# ── Alerts (header banner, LED blink, gear brackets) ────────────────────────

@dataclass
class Alert:
    kind: str
    text: str
    sub: str
    bg: tuple        # banner fill
    fg: tuple        # banner text
    led: tuple       # lamp / bracket colour


# Fixed colours, from the design: an alert's colour is its meaning, so it does
# not follow the skin.
_PIT_BLUE = ((31, 127, 224), (255, 255, 255), (58, 160, 255))
_YELLOW = ((255, 200, 30), (0, 0, 0), (255, 200, 30))
_RED = ((224, 38, 27), (255, 255, 255), (255, 59, 59))
_BLACK = ((255, 255, 255), (0, 0, 0), (255, 255, 255))


def alert_state(data) -> Alert | None:
    """The one alert a GT dashboard announces, most urgent first."""
    flag = data.flag
    if flag == "red":
        return Alert("red", "RED FLAG", "SESSION STOPPED · SLOW DOWN", *_RED)
    if data.pit_limiter:
        speed = _speed(data.speed)
        limit = (f" / {_speed(data.pit_speed_limit)}"
                 if data.pit_speed_limit > 0 else f" {units.speed_label()}")
        return Alert("pit", "PIT LIMITER ACTIVE", speed + limit, *_PIT_BLUE)
    if data.safety_car == "sc":
        return Alert("sc", "SAFETY CAR", "NO OVERTAKING", *_YELLOW)
    if data.safety_car == "vsc":
        return Alert("vsc", "VIRTUAL SAFETY CAR", "HOLD THE DELTA", *_YELLOW)
    if flag == "yellow":
        return Alert("yellow", "YELLOW FLAG", "NO OVERTAKING", *_YELLOW)
    if flag == "blue":
        return Alert("blue", "BLUE FLAG", "LET THE FASTER CAR PASS", *_PIT_BLUE)
    if flag == "black":
        return Alert("black", "BLACK FLAG", "PIT THIS LAP", *_BLACK)
    return None


# ── Tile sources ────────────────────────────────────────────────────────────

def _delta(data, session, foot: str = "") -> Reading:
    """The delta and nothing else: the best lap it is measured against has
    its own tile beside the sectors on every board, so a footer here only
    repeated it."""
    if best_lap(data, session) <= 0:
        return Reading("DELTA", DASH, "text2")
    d = data.delta
    colour = "green" if d < 0 else ("red" if d > 0.0005 else "text")
    return Reading("DELTA", fmt_signed(d), colour)


# The F1 boards' overtaking aid per car: the word in the footer and the
# colour it is drawn in when usable.
# Boost is blue, as the 2026 game draws the battery when it is earned — the
# battery tile turns blue then, so the chip and the footer say it the same way.
_AIDS = {"drs": ("DRS", "green"), "boost": ("BOOST", "blue")}


def _gap(data, session, ahead: bool, aid: str = "") -> Reading | None:
    gap = data.gap_ahead if ahead else data.gap_behind
    if gap <= 0:
        return None
    number = data.number_ahead if ahead else data.number_behind
    tag = f"#{number}" if number else (data.name_ahead if ahead else data.name_behind)
    caption = ("AHEAD" if ahead else "BEHIND") + (f" {tag}" if tag else "")
    if aid in _AIDS:
        word, use = _AIDS[aid]
        if ahead:
            active = data.drs_active if aid == "drs" else data.boost_active
            ready = data.drs_available if aid == "drs" else data.boost_available
            if active or ready:
                return Reading(caption.upper(), f"{gap:.3f}", "text", word,
                               "Open" if active and aid == "drs" else
                               ("Active" if active else "Available"), use)
        elif gap < 1.0:
            # Within a second the car behind gets the same aid on you.
            return Reading(caption.upper(), f"{gap:.3f}", "amber", f"{word} RANGE",
                           "Under threat", "red")
    change = _session_attr(session, "gap_ahead_change" if ahead else "gap_behind_change")
    if change is None or abs(change) < 0.005:
        foot, fcol = (DASH, "text2") if change is None else ("0.00 holding", "text")
    elif ahead:
        # The gap to the car in front shrinking is you catching it.
        foot = fmt_signed(change, 2) + (" closing" if change < 0 else " losing")
        fcol = "green" if change < 0 else "red"
    else:
        # The gap behind shrinking is the car behind catching you.
        foot = fmt_signed(change, 2) + (" losing" if change < 0 else " pulling away")
        fcol = "red" if change < 0 else "green"
    colour = "text" if ahead or gap >= 1.0 else "amber"
    return Reading(caption.upper(), f"{gap:.3f}", colour, "PER LAP", foot, fcol)


def _last_lap(data, session) -> Reading:
    best = best_lap(data, session)
    foot = (fmt_signed(data.last_lap - best) if data.last_lap > 0 and best > 0
            else DASH)
    fcol = "text" if foot == DASH else ("green" if data.last_lap <= best else "amber")
    return Reading("LAST LAP", fmt_lap(data.last_lap), "text", "VS BEST", foot, fcol)


def _best(data, session, foot: str) -> Reading:
    best = best_lap(data, session)
    if foot == "position":
        pos = f"P{data.position}" if data.position > 0 else DASH
        return Reading("BEST LAP", fmt_lap(best), "green" if best else "text2",
                       "POSITION", pos)
    num = _session_attr(session, "best_lap_num", 0)
    # Lap 0 is a real lap in the games that count from 0, so "set" is
    # judged by the best time, and the number shown as the game's HUD does.
    shown = str(num + lap_offset(data.game)) if best else DASH
    return Reading("BEST LAP", fmt_lap(best), "purple" if best else "text2",
                   "SET ON LAP", shown)


def _theoretical(data, session) -> Reading | None:
    theo = _session_attr(session, "theoretical_best", 0.0) or 0.0
    if theo <= 0:
        return None
    best = best_lap(data, session)
    foot = fmt_signed(theo - best) if best > 0 else DASH
    return Reading("THEORETICAL BEST", fmt_lap(theo), "text", "POTENTIAL", foot)


def _lap_time(data, session, foot: str) -> Reading:
    invalid = lap_invalid(data, session)
    caption = "LAP INVALID" if invalid else "LAP TIME"
    colour = "red" if invalid else "text"
    border = "red" if invalid else ""
    if foot == "sector":
        n = min(2, max(0, data.sector))
        b = best_sectors(data, session)[n]
        return Reading(caption, fmt_lap(data.lap_time), colour,
                       f"BEST S{n + 1}", f"{b:.3f}" if b else DASH, border=border)
    return Reading(caption, fmt_lap(data.lap_time), colour, "LAST",
                   fmt_lap(data.last_lap), border=border)


def _fuel_tile(data, session) -> Reading | None:
    if data.fuel_remaining <= 0 and data.fuel_capacity <= 0:
        return None
    unit = fuel_unit(data)
    left = fuel_laps_left(data, session)
    colour = "red" if 0 < left < 2 else ("amber" if 0 < left < 4 else "text")
    return Reading(f"FUEL {unit}", _fuel(data.fuel_remaining, unit), colour,
                   "LAPS", f"{left:.1f}" if left > 0 else DASH)


def _fuel_laps(data, session) -> Reading | None:
    if data.fuel_remaining <= 0:
        return None
    unit = fuel_unit(data)
    u = "" if unit == "%" else f" {unit}"
    left = fuel_laps_left(data, session)
    fpl = fuel_per_lap(data, session)
    colour = "red" if 0 < left < 2 else ("amber" if 0 < left < 4 else "text")
    caption = f"FUEL · {_fuel(data.fuel_remaining, unit)}{u or '%'}"
    return Reading(caption, f"{left:.1f}" if left > 0 else DASH, colour,
                   "PER LAP", f"{_fuel(fpl, unit)}{u}" if fpl > 0 else DASH,
                   suffix="laps")


def _pit_window(data, session) -> Reading | None:
    fpl = fuel_per_lap(data, session)
    togo = laps_to_go(data, session)
    if fpl <= 0 or togo <= 0 or data.fuel_capacity <= 0:
        return None
    unit = fuel_unit(data)
    u = "" if unit == "%" else f" {unit}"
    need = togo * fpl - data.fuel_remaining
    if need <= 0:
        return Reading("PIT WINDOW", "NO STOP", "green", "SPARE",
                       f"{_fuel(-need, unit)}{u}")
    left = fuel_laps_left(data, session)
    lap = max(1, shown_lap(data))
    last = lap + max(0, int(left) - 1)
    # The earliest stop that a full tank still gets to the flag from.
    tank_laps = data.fuel_capacity / fpl
    first = max(lap, int(math.ceil(lap + togo - tank_laps)))
    add = min(data.fuel_capacity, need)
    if first > last:
        # One tank will not bridge the gap: the window is "now, and again".
        first = last
    window = f"Lap {first}" if first == last else f"Lap {first}–{last}"
    return Reading("PIT WINDOW", window, "amber", "ADD AT STOP",
                   f"{_fuel(add, unit)}{u}")


def _stint(data, session) -> Reading | None:
    if session is None:
        return None
    t = _session_attr(session, "stint_time", 0.0)
    laps = _session_attr(session, "stint_laps", 0)
    return Reading("STINT TIME", fmt_clock(t), "text", "LAPS", str(laps))


def _race_clock(data, session) -> Reading | None:
    togo = (f"{int(data.total_laps - shown_lap(data) + 1)} laps"
            if data.total_laps > 0 and shown_lap(data) > 0 else "")
    if data.session_elapsed > 0:
        foot = togo or (fmt_clock(data.session_time_remaining)
                        if data.session_time_remaining > 0 else DASH)
        return Reading("RACE TIME", fmt_clock(data.session_elapsed), "text",
                       "TO GO", foot)
    if data.session_time_remaining > 0:
        return Reading("REMAINING", fmt_clock(data.session_time_remaining), "text",
                       "TO GO", togo or DASH)
    if togo:
        return Reading("TO GO", togo.split()[0], "text", "OF", str(data.total_laps),
                       suffix="laps")
    return None


def _stops_left(data, session) -> str:
    fpl = fuel_per_lap(data, session)
    togo = laps_to_go(data, session)
    if fpl <= 0 or togo <= 0 or data.fuel_capacity <= 0:
        return DASH
    need = togo * fpl - data.fuel_remaining
    return str(max(0, math.ceil(need / data.fuel_capacity))) if need > 0 else "0"


def _remaining(data, session) -> Reading | None:
    if data.session_time_remaining > 0:
        return Reading("REMAINING", fmt_clock(data.session_time_remaining), "text",
                       "STOPS LEFT", _stops_left(data, session))
    if data.total_laps > 0 and shown_lap(data) > 0:
        return Reading("REMAINING", str(int(data.total_laps - shown_lap(data) + 1)),
                       "text", "STOPS LEFT", _stops_left(data, session), suffix="laps")
    return None


def _sector_target(data, session) -> Reading | None:
    bests = best_sectors(data, session)
    if not any(bests):
        return None
    n = min(2, max(0, data.sector))
    nxt = (n + 1) % 3
    return Reading(f"S{n + 1} TARGET", f"{bests[n]:.3f}" if bests[n] else DASH,
                   "purple" if bests[n] else "text2",
                   f"BEST S{nxt + 1}", f"{bests[nxt]:.3f}" if bests[nxt] else DASH)


def _track_temp(data, session) -> Reading | None:
    if data.track_temp == 0 and data.air_temp == 0:
        return None
    unit = units.temp_label()
    air = f"{_fmt_temp(data.air_temp)} {unit}" if data.air_temp else DASH
    return Reading(f"TRACK {unit}", _fmt_temp(data.track_temp), "text", "AIR", air)


def _water(data, session) -> Reading | None:
    water = getattr(data, "water_temp", 0.0)
    oil = getattr(data, "oil_temp", 0.0)
    if water <= 0 and oil <= 0:
        return None
    unit = units.temp_label()
    wcol = "red" if water >= 110 else ("amber" if water >= 100 else "text")
    ocol = "red" if oil >= 125 else ("amber" if oil >= 100 else "text")
    return Reading(f"WATER {unit}", _fmt_temp(water) if water > 0 else DASH, wcol,
                   "OIL", _fmt_temp(oil) if oil > 0 else DASH, ocol)


def _tyre_wear(data, session) -> Reading | None:
    wear = [w for w in data.tyre_wear if w > 0]
    if not wear:
        return None
    worst = max(data.tyre_wear)
    names = ("FL", "FR", "RL", "RR")
    corner = names[list(data.tyre_wear).index(worst)]
    colour = "red" if worst >= 0.6 else ("amber" if worst >= 0.35 else "text")
    return Reading("TYRE WEAR", f"{worst * 100:.0f}", colour, "WORST", corner,
                   suffix="%")


def _top_speed(data, session) -> Reading:
    top = _session_attr(session, "top_speed", 0.0) or data.speed
    return Reading("TOP SPEED", _speed(top), "text", "NOW", _speed(data.speed),
                   suffix=units.speed_label())


def _speed_tile(data, session) -> Reading:
    # The unit in the caption: the figure alone could be either, and the
    # driver can switch between them.
    return Reading(f"SPEED {units.speed_label().upper()}", _speed(data.speed))


# ── F1 boards ──────────────────────────────────────────────────────────────

FUEL_MIX = {0: "Lean", 1: "Standard", 2: "Rich", 3: "Max"}


def _fuel_margin(data, session, foot: str) -> Reading | None:
    """F1's own fuel figure: laps to spare at the flag (− = short)."""
    m = data.fuel_delta_laps
    if m is None:
        return None
    colour = "green" if m >= 0 else "red"
    if foot == "mix" and data.fuel_mix in FUEL_MIX:
        return Reading("FUEL LAPS", fmt_signed(m, 1), colour, "MIX",
                       FUEL_MIX[data.fuel_mix])
    left = fuel_laps_left(data, session)
    return Reading("FUEL LAPS", fmt_signed(m, 1), colour, "LAPS",
                   f"{left:.1f}" if left > 0 else DASH)


def _brake_bias(data, session) -> Reading | None:
    if data.brake_bias <= 0:
        return None
    return Reading("BB", str(data.brake_bias))


def _diff(data, session) -> Reading | None:
    if data.diff_on_throttle < 0:
        return None
    return Reading("DIFF", str(data.diff_on_throttle))


def _laps_to_go(data, session) -> Reading | None:
    """Laps after the one under way — LAP 18 / 58 leaves 40 to go."""
    if data.total_laps <= 0 or shown_lap(data) <= 0:
        return None
    return Reading("LAPS TO GO", str(max(0, data.total_laps - shown_lap(data))), "text")


def _own_best(data, session) -> float:
    """The player's best as the field sees it: their own participants row
    where the game sends one (so it agrees with the standings), else the
    session's own best."""
    own = next((p.get("best_lap", 0.0) for p in (data.participants or [])
                if data.position > 0 and p.get("position") == data.position), 0.0)
    return own if own and own > 0 else best_lap(data, session)


def _gap_to_pole(data, session) -> Reading | None:
    """Your best against the fastest lap in the field. F1 sends every car's
    best; a game that sends no field has no pole to measure against."""
    parts = data.participants or []
    field = [b for b in (p.get("best_lap", 0.0) for p in parts) if b and b > 0]
    # The player's own row where the game sends one, so the gap agrees with
    # the standings beside it; otherwise the session's own best.
    mine = _own_best(data, session)
    if not field or mine <= 0:
        return None
    pos = f"P{data.position}" if data.position > 0 else DASH
    gap = mine - min(field)
    if gap <= 0.0005:
        return Reading("GAP TO POLE", "POLE", "purple", "POSITION", pos)
    return Reading("GAP TO POLE", fmt_signed(gap), "amber", "POSITION", pos)


def _to_beat(data, session) -> Reading | None:
    """The best lap here from earlier sessions, and this session's best
    against it — in a time trial the record you are chasing is your own.
    Without history it says so rather than borrow a figure the board
    already shows elsewhere."""
    target = _session_attr(session, "to_beat", 0.0) or 0.0
    if target <= 0:
        return Reading("TO BEAT", DASH, "text2", "NO EARLIER SESSION HERE", "")
    best = best_lap(data, session)
    if best <= 0:
        return Reading("TO BEAT", fmt_lap(target), "purple", "TODAY", DASH, "text2")
    # The target stays the figure — your best today is beside the sectors,
    # and one number in two places is a tile wasted.
    gap = best - target
    if gap < 0:
        return Reading("TO BEAT", fmt_lap(target), "text2", "BEATEN",
                       fmt_signed(gap), "green")
    return Reading("TO BEAT", fmt_lap(target), "purple", "TODAY",
                   fmt_signed(gap), "amber")


def _best_vs_pole(data, session) -> Reading | None:
    """Qualifying's best-lap tile: the lap, and how far it is off pole.
    None where the game sends no field, so the plain best lap stands in."""
    pole = _gap_to_pole(data, session)
    if pole is None:
        return None
    best = _own_best(data, session)
    colour = "purple" if pole.value == "POLE" else "green"
    foot = "P1" if pole.value == "POLE" else pole.value
    return Reading("BEST LAP", fmt_lap(best), colour, "TO POLE", foot,
                   "purple" if pole.value == "POLE" else "amber")


ERS_MODES = {0: "NONE", 1: "MEDIUM", 2: "HOTLAP", 3: "OVERTAKE"}
_DEPLOY_LIMIT_J = 4_000_000.0      # the per-lap deployment limit (F1 25)


def ers_reading(data, kind: str = "ers") -> dict:
    """The energy tile: caption, charge fraction and footer.

    ``ers`` is the 2025 car — deploy mode in the caption and the energy
    still allowed out this lap; ``battery`` the 2026 car, where what has
    been harvested this lap is the figure the driver manages.
    """
    pct = max(0.0, min(1.0, data.ers_stored_energy))
    if kind == "battery":
        return {"caption": "BATTERY", "pct": pct, "foot_label": "HARVEST THIS LAP",
                "foot_value": f"{data.ers_harvested_lap / 1e6:.1f} MJ"}
    left = max(0.0, _DEPLOY_LIMIT_J - data.ers_deployed_lap) / 1e6
    mode = ERS_MODES.get(data.ers_deploy_mode, "")
    return {"caption": f"ERS · {mode}" if mode else "ERS", "pct": pct,
            "foot_label": "DEPLOY LEFT", "foot_value": f"{left:.1f} MJ"}


def _ers_mode(data, session) -> Reading | None:
    """The 2025 car's deploy mode, with the energy still allowed out this
    lap — the charge itself is on the gear tile."""
    mode = ERS_MODES.get(data.ers_deploy_mode)
    if mode is None:
        return None
    r = ers_reading(data, "ers")
    colour = "amber" if data.ers_deploy_mode == 3 else "text"
    # "DEPLOY", not the energy tile's "DEPLOY LEFT": this tile also sits in
    # the bottom row's 128 px cell, where the longer label ran into the value.
    return Reading("ERS MODE", mode, colour, "DEPLOY", r["foot_value"])


def chip_state(kind: str, data) -> tuple:
    """(text, style, colour role) of a gear-tile chip. style is ``fill``
    (engaged), ``out`` (usable) or ``dim`` (not now)."""
    if kind == "drs":
        if data.drs_active:
            return "DRS OPEN", "fill", "green"
        return "DRS", ("out" if data.drs_available else "dim"), "green"
    if kind == "aero":
        # Straight mode is the one the driver opens, like DRS; corner mode is
        # simply the car's normal state and has no chip of its own.
        if data.active_aero_mode == "straight":
            return "S MODE", "fill", "cyan"
        return "S MODE", ("out" if data.active_aero_available else "dim"), "cyan"
    if kind == "boost":
        if data.boost_active:
            return "BOOST", "fill", "blue"
        return "BOOST", ("out" if data.boost_available else "dim"), "blue"
    return kind.upper(), "dim", "text"


# Compound → (badge letter, ring colour role).
COMPOUNDS = {
    "soft": ("S", "red"), "medium": ("M", "amber"), "hard": ("H", "text"),
    "inter": ("I", "green"), "wet": ("W", "blue"), "super soft": ("SS", "red"),
    "hyper soft": ("HS", "purple"), "classic dry": ("D", "text"),
}


def compound_badge(name: str) -> tuple | None:
    return COMPOUNDS.get((name or "").strip().lower())


def wear_role(w: float) -> str:
    return "red" if w >= 0.6 else ("amber" if w >= 0.35 else "green")


def _position(data, session) -> Reading | None:
    if data.position <= 0:
        return None
    total = f"/ {data.total_cars}" if data.total_cars > 0 else ""
    return Reading("POSITION", f"P{data.position}", "text", "", "", suffix=total)


SOURCES = {
    "delta":            lambda d, s: _delta(d, s, "best"),
    "delta_last":       lambda d, s: _delta(d, s, "last"),
    "delta_predicted":  lambda d, s: _delta(d, s, "predicted"),
    "delta_best":       lambda d, s: _delta(d, s, "best_purple"),
    "gap_ahead":        lambda d, s: _gap(d, s, True),
    "gap_behind":       lambda d, s: _gap(d, s, False),
    "gap_ahead_drs":    lambda d, s: _gap(d, s, True, "drs"),
    "gap_behind_drs":   lambda d, s: _gap(d, s, False, "drs"),
    "gap_ahead_boost":  lambda d, s: _gap(d, s, True, "boost"),
    "gap_behind_boost": lambda d, s: _gap(d, s, False, "boost"),
    "fuel_margin":      lambda d, s: _fuel_margin(d, s, "mix"),
    "fuel_margin_laps": lambda d, s: _fuel_margin(d, s, "laps"),
    "brake_bias":       _brake_bias,
    "diff":             _diff,
    "laps_to_go":       _laps_to_go,
    "gap_to_pole":      _gap_to_pole,
    "last_lap":         _last_lap,
    "best_lap":         lambda d, s: _best(d, s, "lap"),
    "best_lap_pos":     lambda d, s: _best(d, s, "position"),
    "best_lap_pole":    _best_vs_pole,
    "to_beat":          _to_beat,
    "ers_mode":         lambda d, s: _ers_mode(d, s),
    "theoretical":      _theoretical,
    "lap_time":         lambda d, s: _lap_time(d, s, "last"),
    "lap_time_sector":  lambda d, s: _lap_time(d, s, "sector"),
    "fuel":             _fuel_tile,
    "fuel_laps":        _fuel_laps,
    "pit_window":       _pit_window,
    "stint":            _stint,
    "race_clock":       _race_clock,
    "remaining":        _remaining,
    "sector_target":    _sector_target,
    "track_temp":       _track_temp,
    "water_temp":       _water,
    "tyre_wear":        _tyre_wear,
    "top_speed":        _top_speed,
    "speed":            _speed_tile,
    "position":         _position,
}

# What a tile is called when none of its sources is reported — the first
# source's caption over a dash.
CAPTIONS = {
    "delta": "DELTA", "delta_last": "DELTA",
    "delta_predicted": "DELTA", "delta_best": "DELTA",
    "gap_ahead": "AHEAD", "gap_behind": "BEHIND", "last_lap": "LAST LAP",
    "gap_ahead_drs": "AHEAD", "gap_behind_drs": "BEHIND",
    "gap_ahead_boost": "AHEAD", "gap_behind_boost": "BEHIND",
    "fuel_margin": "FUEL LAPS", "fuel_margin_laps": "FUEL LAPS",
    "brake_bias": "BB", "diff": "DIFF", "laps_to_go": "LAPS TO GO",
    "gap_to_pole": "GAP TO POLE",
    "best_lap": "BEST LAP", "best_lap_pos": "BEST LAP", "best_lap_pole": "BEST LAP", "to_beat": "TO BEAT", "ers_mode": "ERS MODE",
    "theoretical": "THEORETICAL BEST", "lap_time": "LAP TIME",
    "lap_time_sector": "LAP TIME", "fuel": "FUEL", "fuel_laps": "FUEL",
    "pit_window": "PIT WINDOW", "stint": "STINT TIME", "race_clock": "RACE TIME",
    "remaining": "REMAINING", "sector_target": "SECTOR TARGET",
    "track_temp": "TRACK", "water_temp": "WATER", "tyre_wear": "TYRE WEAR",
    "top_speed": "TOP SPEED", "speed": "SPEED", "position": "POSITION",
}


def resolve(sources, data, session) -> Reading:
    """The first reported source's reading, or the placeholder."""
    for name in sources:
        fn = SOURCES.get(name)
        if fn is None:
            continue
        reading = fn(data, session)
        if reading is not None:
            return reading
    first = sources[0] if sources else ""
    return Reading(CAPTIONS.get(first, first.upper()), DASH, "text2")


# ── Header slots ────────────────────────────────────────────────────────────

def header_slot(kind: str, data, session) -> tuple | None:
    """(label, value, suffix) for the header's right-hand slot, or None."""
    if kind == "pos":
        if data.position <= 0:
            return None
        return ("POS", f"P{data.position}",
                f"/ {data.total_cars}" if data.total_cars > 0 else "")
    if kind == "time_left":
        if data.session_time_remaining <= 0:
            return None
        return ("LEFT", fmt_clock(data.session_time_remaining), "")
    if kind == "valid":
        done = _session_attr(session, "laps_done", 0)
        valid = _session_attr(session, "laps_valid", 0)
        return ("VALID", f"{valid} / {done}", "")
    return None


def lap_label(data) -> str:
    lap = shown_lap(data)
    if lap <= 0:
        return DASH
    if data.total_laps > 0 and data.session_type == "race":
        return f"{lap} / {data.total_laps}"
    return str(lap)


# ── Tyres ───────────────────────────────────────────────────────────────────

# The figure's colour and the three steps of the heat bar for each band.
TYRE_TEXT = {"none": "text2", "cold": "blue", "ok": "text", "warm": "amber",
             "hot": "red"}
TYRE_BARS = {
    "none": ("off", "off", "off"),
    "cold": ("blue", "off", "off"),
    "ok":   ("green", "green", "green"),
    "warm": ("green", "amber", "amber"),
    "hot":  ("amber", "red", "red"),
}


def tyre_band(t: float, cold: float, hot: float) -> str:
    """cold below `cold`; warm from 40% of the way from the window's middle
    to `hot` (the design's 94 °C on a 60–105 window); hot from `hot`."""
    if t <= 0:
        return "none"
    if t < cold:
        return "cold"
    if t >= hot:
        return "hot"
    mid = (cold + hot) / 2.0
    return "warm" if t >= mid + 0.4 * (hot - mid) else "ok"


# ── Sectors ─────────────────────────────────────────────────────────────────

def sector_rows(data, session) -> list:
    """[(time, delta_vs_best, colour)] × 3 for the lap under way. A sector
    not yet driven is (0.0, None, "text2")."""
    bests = best_sectors(data, session)
    s1 = data.sector1_time if data.sector1_time > 0 else 0.0
    s2 = (data.sector2_time - data.sector1_time
          if data.sector2_time > 0 and data.sector1_time > 0 else 0.0)
    flags = (data.sector1_flag, data.sector2_flag, "")
    out = []
    for t, best, flag in zip((s1, s2, 0.0), bests, flags):
        if t <= 0:
            out.append((0.0, None, "text2"))
            continue
        delta = t - best if best > 0 else None
        if flag == "purple" or (delta is not None and delta < -0.0005 and not flag):
            colour = "purple" if flag == "purple" else "green"
        elif flag == "green" or (delta is not None and delta <= 0.0005):
            colour = "green"
        else:
            colour = "amber"
        out.append((t, delta, colour))
    return out


# ── Driver aids ─────────────────────────────────────────────────────────────

def aid_cells(data) -> list:
    """[(name, value)] for the aids this game reports. Every source has the
    TC/ABS fields and most leave them at 0, so they count as reported only
    when one of them is set."""
    cells = []
    if data.tc_level > 0 or data.abs_level > 0:
        cells += [("TC", str(data.tc_level)), ("ABS", str(data.abs_level))]
    if data.fuel_mix >= 0:
        cells.append(("MAP", str(data.fuel_mix)))
    return cells


# ── Standings (qualifying board) ────────────────────────────────────────────

def standings_rows(participants, player_pos: int, max_rows: int) -> list:
    """[(position, entry or None, gap_before)] for the qualifying board's
    timing tile: P1 always, the player always, then the cars either side of
    the player until `max_rows` — the same choice as QualifyingTableWidget.
    `gap_before` marks a row that does not follow on from the one above it.
    """
    by_pos = {p.get("position"): p for p in participants or [] if p.get("position")}
    total = max(by_pos) if by_pos else 0
    if total <= 0 or max_rows <= 0:
        return []
    if player_pos <= 0 or player_pos > total:
        chosen = list(range(1, min(total, max_rows) + 1))
    elif max_rows >= total:
        chosen = list(range(1, total + 1))
    else:
        chosen = {1, player_pos}
        radius = 0
        while len(chosen) < max_rows and radius < total:
            radius += 1
            for c in (player_pos - radius, player_pos + radius):
                if 2 <= c <= total and len(chosen) < max_rows:
                    chosen.add(c)
        chosen = sorted(chosen)
    out, prev = [], None
    for pos in chosen:
        out.append((pos, by_pos.get(pos), prev is not None and pos > prev + 1))
        prev = pos
    return out


# ── Lap history ─────────────────────────────────────────────────────────────

def lap_table(session, rows: int = 5, game: str = "") -> dict:
    """The newest `rows` laps as cells [(text, colour)] × 5, plus the
    theoretical best. Lap numbers read as `game`'s HUD shows them."""
    off = lap_offset(game)
    laps = (_session_attr(session, "laps", []) or [])[:rows]
    all_laps = _session_attr(session, "laps", []) or []
    valid = [l for l in all_laps if not l.get("invalid")]
    best_t = min((l["time"] for l in valid if l.get("time")), default=0.0)
    best_s = [min((l[k] for l in valid if l.get(k)), default=0.0)
              for k in ("s1_t", "s2_t", "s3_t")]
    out = []
    for lap in laps:
        bad = lap.get("invalid")
        base = "red" if bad else "text"
        row = [(str(lap["num"] + off), base)]
        for k, key in enumerate(("s1_t", "s2_t", "s3_t")):
            v = lap.get(key) or 0.0
            col = "purple" if (not bad and v and v == best_s[k]) else base
            row.append((f"{v:.3f}" if v else DASH, col))
        col = "purple" if (not bad and lap["time"] and lap["time"] == best_t) else base
        row.append((fmt_lap(lap["time"]), col))
        out.append(row)
    return {"rows": out,
            "theoretical": _session_attr(session, "theoretical_best", 0.0) or 0.0}
