"""What the rim display should name as the time to beat, and what to call it.

The rim has room for one target on its stopped-car screen, and the most
useful one changes with the session. A time trial has only ever had one
answer — your own previous best here. Qualifying has several, and which
matters depends entirely on where you are in the order:

  * in the drop zone, the only number that counts is the cutoff — the lap
    that gets you into the next segment, because the alternative is going
    home
  * once you are safely through, the cutoff stops saying anything new and
    the car immediately ahead becomes the thing worth chasing

So the target is chosen per frame and **carries its own label**: "TO MAKE
Q2" and "FOR P9" are different instructions, and a bare time under a fixed
heading would leave the driver to work out which one they were looking at.
The Pi picks both, for the same reason it owns every other word on the rim
— changing wording here is a line of Python, and on the firmware it is a
reflash of a display bolted inside a steering wheel.

Pure functions over plain dicts, so the whole decision is testable without
a game, a Pi or a panel.
"""

# Raw F1 session ids, which `session_type` flattens to "qualifying" — the
# distinction it drops is exactly the one needed here. Short (8) and
# one-shot (9) qualifying have no segments at all, so they are absent: in
# those there is nothing to be eliminated from and the plain next-position
# target applies.
_SEGMENT_AFTER = {
    5:  "Q2",      # Q1
    6:  "Q3",      # Q2
    10: "SQ2",     # Sprint Shootout 1
    11: "SQ3",     # Sprint Shootout 2
}

# How many cars drop out of each qualifying segment. The F1 rule, and the
# only sensible default — a session with fewer cars than this is handled by
# the guard in `_cutoff_position` rather than by pretending.
_ELIMINATED_PER_SEGMENT = 5


def _cutoff_position(total_cars: int) -> int:
    """Worst position that still goes through, or 0 if that is meaningless.

    `total_cars` is the number *still running* in this segment, which is
    what the game reports: 20 in Q1, 15 in Q2. So "bottom five go out"
    gives P15 and then P10 from the same arithmetic, with no need to know
    which segment it is.
    """
    if total_cars <= _ELIMINATED_PER_SEGMENT:
        return 0
    return total_cars - _ELIMINATED_PER_SEGMENT


def _best_at(participants, position: int) -> float:
    """The best lap of whoever is in `position`, or 0.0 if not yet set.

    A car that has not run reports 0.0, which is correctly falsy here: a
    cutoff nobody has set yet is not a target, it is an empty slot.
    """
    for p in participants or ():
        if p.get("position") == position:
            try:
                return float(p.get("best_lap") or 0.0)
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def qualifying_target(data, participants) -> tuple:
    """`(seconds, label)` for the qualifying time to beat, or `(0.0, "")`.

    `(0.0, "")` whenever there is nothing honest to show — on provisional
    pole, before the order has formed, or when the relevant car has not set
    a lap. The rim then falls back to the readings it always has, which is
    better than a heading over a blank.
    """
    position = int(getattr(data, "position", 0) or 0)
    total = int(getattr(data, "total_cars", 0) or 0)
    if position <= 0 or total <= 1:
        return (0.0, "")

    next_segment = _SEGMENT_AFTER.get(int(getattr(data, "session_type_raw", -1)))
    cutoff = _cutoff_position(total) if next_segment else 0

    # In the drop zone: the cutoff is the whole story, and the car directly
    # ahead is not — gaining one place from P18 still sends you home.
    if cutoff and position > cutoff:
        target = _best_at(participants, cutoff)
        if target:
            return (target, f"TO MAKE {next_segment}")
        # Nobody has set the cutoff lap yet, so there is no bar to clear.
        # Fall through to the car ahead rather than inventing one.

    if position == 1:
        return (0.0, "")           # provisional pole: nothing ahead to chase
    target = _best_at(participants, position - 1)
    return (target, f"FOR P{position - 1}") if target else (0.0, "")
