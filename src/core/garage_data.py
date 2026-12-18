"""The garage view's figures — where you sit in the field, and what is true
about it right now.

Pure standard library over plain dicts (the `participants` rows the F1 source
builds), so every line the garage screen prints is unit-tested without a game.

The notes follow the Race Engineer Notes' rule: **evidence only**. Each one is
a fact the timing screen already proves — a gap, a cutoff, who is on a timed
lap — never a prediction. "When to go out" is deliberately absent: traffic
timing is a forecast, and a forecast on a screen reads as a fact. It belongs
here once it can be shown to be right.
"""

from core.rim_target import _SEGMENT_AFTER, _cutoff_position

# F1 driverStatus, per car.
STATUS_GARAGE, STATUS_FLYING, STATUS_IN_LAP, STATUS_OUT_LAP, STATUS_ON_TRACK = \
    0, 1, 2, 3, 4

# A theoretical best has to beat the driver's real best by at least this much
# before it is worth a line — inside it, "your sectors add up to P9" when you
# are already P9 is noise.
_THEO_MARGIN_S = 0.05


def fmt_lap(seconds: float) -> str:
    """1:27.812, or "--" for a lap not yet set."""
    if not seconds or seconds <= 0:
        return "--"
    m, s = divmod(seconds, 60.0)
    return f"{int(m)}:{s:06.3f}"


def fmt_gap(seconds: float) -> str:
    return f"{seconds:.3f}"


def _best(row) -> float:
    try:
        return float(row.get("best_lap") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _surname(name: str) -> str:
    return (name or "").strip() or "?"


def _row_at(rows, position):
    for r in rows:
        if r.get("position") == position:
            return r
    return None


def field_counts(participants, player_idx: int = -1) -> dict:
    """How many *other* cars are doing what — the field's state at a glance."""
    out = {"flying": 0, "out_lap": 0, "in_lap": 0, "on_track": 0, "garage": 0}
    key = {STATUS_FLYING: "flying", STATUS_OUT_LAP: "out_lap",
           STATUS_IN_LAP: "in_lap", STATUS_ON_TRACK: "on_track",
           STATUS_GARAGE: "garage"}
    for p in participants or ():
        if p.get("idx", -2) == player_idx:
            continue
        k = key.get(p.get("driver_status"))
        if k:
            out[k] += 1
    return out


def build_garage(participants, *, player_idx: int = -1, position: int = 0,
                 total_cars: int = 0, session_type_raw: int = -1,
                 own_best: float = 0.0, theoretical: float = 0.0) -> dict:
    """Rows and notes for the garage screen.

    `position` / `total_cars` / `session_type_raw` come from the telemetry
    snapshot, `own_best` and `theoretical` from `SessionHistory` (accumulated
    state, which the snapshot does not carry).

    Returns ``{"rows", "cutoff", "segment", "counts", "notes"}`` where each row
    adds ``gap`` (to P1, 0.0 when either lap is unset) and ``is_player``.
    """
    rows = []
    for p in sorted(participants or (), key=lambda r: r.get("position") or 99):
        if not p.get("position"):
            continue
        r = dict(p)
        r["is_player"] = (p.get("idx", -2) == player_idx
                          or (player_idx < 0 and p.get("position") == position))
        rows.append(r)

    p1 = _best(rows[0]) if rows else 0.0
    for r in rows:
        b = _best(r)
        r["gap"] = (b - p1) if (b and p1) else 0.0

    me = next((r for r in rows if r["is_player"]), None)
    if position <= 0 and me is not None:
        position = int(me.get("position") or 0)
    if own_best <= 0 and me is not None:
        own_best = _best(me)

    segment = _SEGMENT_AFTER.get(int(session_type_raw))
    cutoff = _cutoff_position(total_cars or len(rows)) if segment else 0

    notes = []
    leader = rows[0] if rows else None

    # 1. Where you sit, against the front.
    if position and own_best:
        if position == 1:
            p2 = _row_at(rows, 2)
            if p2 and _best(p2):
                notes.append(f"Provisional P1 — {fmt_gap(_best(p2) - own_best)} s "
                             f"clear of {_surname(p2.get('name'))}.")
            else:
                notes.append("Provisional P1.")
        elif leader is not None and p1:
            notes.append(f"P{position} — {fmt_gap(own_best - p1)} s off P1 "
                         f"({_surname(leader.get('name'))}).")
    elif position and not own_best:
        notes.append("No lap time set yet.")

    # 2. The cutoff, where this session has one.
    if cutoff and own_best:
        if position > cutoff:
            bar = _row_at(rows, cutoff)
            if bar and _best(bar):
                notes.append(f"In the drop zone — {fmt_gap(own_best - _best(bar))} s "
                             f"short of P{cutoff} ({_surname(bar.get('name'))}) "
                             f"to make {segment}.")
        else:
            chaser = _row_at(rows, cutoff + 1)
            if chaser and _best(chaser):
                notes.append(f"Through to {segment} for now — "
                             f"{fmt_gap(_best(chaser) - own_best)} s clear of "
                             f"P{cutoff + 1} ({_surname(chaser.get('name'))}).")
    elif position > 1 and own_best:
        # 2b. No cutoff in play: the next place up.
        ahead = _row_at(rows, position - 1)
        if ahead and _best(ahead):
            notes.append(f"P{position - 1} is {fmt_gap(own_best - _best(ahead))} s "
                         f"up the road ({_surname(ahead.get('name'))}).")

    # 3. What the driver's own best sectors are worth.
    if theoretical and own_best and theoretical < own_best - _THEO_MARGIN_S:
        others = [_best(r) for r in rows if not r["is_player"] and _best(r)]
        rank = 1 + sum(1 for b in others if b < theoretical)
        if not position or rank < position:
            notes.append(f"Your best sectors add up to {fmt_lap(theoretical)} — "
                         f"that would be P{rank}.")

    # 4. The field right now.
    counts = field_counts(participants, player_idx)
    moving = []
    if counts["flying"]:
        moving.append(f"{counts['flying']} on a flying lap"
                      if counts["flying"] == 1
                      else f"{counts['flying']} on flying laps")
    if counts["out_lap"]:
        moving.append(f"{counts['out_lap']} on an out-lap"
                      if counts["out_lap"] == 1
                      else f"{counts['out_lap']} on out-laps")
    if counts["in_lap"]:
        moving.append(f"{counts['in_lap']} on an in-lap"
                      if counts["in_lap"] == 1
                      else f"{counts['in_lap']} on in-laps")
    if moving:
        notes.append("On track: " + ", ".join(moving) + ".")
    elif rows:
        notes.append("Nobody on a timed lap right now.")

    return {"rows": rows, "cutoff": cutoff, "segment": segment or "",
            "counts": counts, "notes": notes}
