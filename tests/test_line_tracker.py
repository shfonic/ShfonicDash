"""
Tests for core.line_tracker — buffering per-frame racing-line offsets and
resampling a completed lap into an offset profile, driven by LapTracker events.

Pi-only (imports core.*, not shared with the companion).
"""

import math

from core.lap_tracker import LapCompleted, Restart, Rewind
from core.line_tracker import LineTracker
from core.telemetry_model import TelemetryData

N = 360
RADIUS = 100.0
LENGTH = 2 * math.pi * RADIUS   # circle circumference
RACING = [(RADIUS * math.cos(2 * math.pi * i / N),
           RADIUS * math.sin(2 * math.pi * i / N)) for i in range(N)]


def _frame(u, player_radius, lap_number=1):
    """A telemetry frame at lap fraction u, driving a circle of player_radius."""
    ang = 2 * math.pi * u
    return TelemetryData(
        pos_x=player_radius * math.cos(ang),
        pos_z=player_radius * math.sin(ang),
        pos_valid=True,
        lap_distance=u * LENGTH,
        lap_number=lap_number,
    )


def _drive_lap(tracker, player_radius, steps=720, lap_number=1):
    for i in range(steps):
        tracker.update(_frame(i / steps, player_radius, lap_number), [])


def test_active_requires_line_and_length():
    assert LineTracker(RACING, LENGTH).active is True
    assert LineTracker([], LENGTH).active is False
    assert LineTracker(RACING, 0).active is False


def test_completed_lap_profile_matches_constant_offset():
    tr = LineTracker(RACING, LENGTH)
    _drive_lap(tr, RADIUS + 2.0)                      # 2 m outside the line
    tr.update(_frame(0.0, RADIUS + 2.0, lap_number=2),
              [LapCompleted(num=1, time=90.0, invalid=False, s1=0, s2=0, s3=0,
                            rewinds=0)])
    prof = tr.take(1)
    assert prof is not None and len(prof) == N
    # Outward offset ⇒ positive (right of travel on a CCW circle); ~+20 dm.
    assert all(18 <= v <= 22 for v in prof)


def test_take_is_one_shot():
    tr = LineTracker(RACING, LENGTH)
    _drive_lap(tr, RADIUS + 1.0)
    tr.update(_frame(0.0, RADIUS + 1.0, lap_number=2),
              [LapCompleted(num=1, time=90.0, invalid=False, s1=0, s2=0, s3=0,
                            rewinds=0)])
    assert tr.take(1) is not None
    assert tr.take(1) is None


def test_rewind_discards_in_progress_lap():
    tr = LineTracker(RACING, LENGTH)
    # Drive half a lap, then a rewind wipes the buffer...
    for i in range(360):
        tr.update(_frame(i / 720, RADIUS + 5.0), [])
    tr.update(_frame(0.0, RADIUS + 5.0),
              [Rewind(lap_num=1, lap_time=45.0, lap_distance=0.0,
                      crossed_sf=False)])
    # ...then a clean lap at a different offset is what gets recorded.
    _drive_lap(tr, RADIUS + 1.0)
    tr.update(_frame(0.0, RADIUS + 1.0, lap_number=2),
              [LapCompleted(num=1, time=90.0, invalid=False, s1=0, s2=0, s3=0,
                            rewinds=0)])
    prof = tr.take(1)
    assert prof is not None
    assert all(8 <= v <= 12 for v in prof)     # ~+10 dm, not the discarded +50


def test_restart_discards_in_progress_lap():
    tr = LineTracker(RACING, LENGTH)
    for i in range(200):
        tr.update(_frame(i / 720, RADIUS + 8.0), [])
    tr.update(_frame(0.0, RADIUS + 8.0),
              [Restart(lap_num=1, lap_time=20.0, lap_distance=-5.0)])
    _drive_lap(tr, RADIUS + 1.0)
    tr.update(_frame(0.0, RADIUS + 1.0, lap_number=2),
              [LapCompleted(num=1, time=90.0, invalid=False, s1=0, s2=0, s3=0,
                            rewinds=0)])
    assert all(8 <= v <= 12 for v in tr.take(1))


def test_invalid_position_frames_skipped():
    tr = LineTracker(RACING, LENGTH)
    # A frame with no valid position must not enter the buffer.
    tr.update(TelemetryData(pos_valid=False, lap_distance=10.0), [])
    _drive_lap(tr, RADIUS + 1.0)
    tr.update(_frame(0.0, RADIUS + 1.0, lap_number=2),
              [LapCompleted(num=1, time=90.0, invalid=False, s1=0, s2=0, s3=0,
                            rewinds=0)])
    assert tr.take(1) is not None


def test_pit_lane_frames_skipped():
    """An out-/in-lap drives through the pit lane, ~20 m off the racing line at
    the same lap distance as the pit straight. Those frames must not enter the
    buffer, or they alias with the on-track pit-straight samples and produce the
    squiggle. The recorded profile must stay the clean on-track offset."""
    tr = LineTracker(RACING, LENGTH)
    _drive_lap(tr, RADIUS + 1.0)               # clean flying lap, ~+10 dm
    # Now the car peels into the pit lane near S/F (far off the line) — several
    # frames at the same low lap distances as the pit straight.
    for i in range(20):
        f = _frame(i / 720, RADIUS + 20.0)     # ~+200 dm off the line
        f.in_pits = True
        tr.update(f, [])
    tr.update(_frame(0.0, RADIUS + 1.0, lap_number=2),
              [LapCompleted(num=1, time=90.0, invalid=False, s1=0, s2=0, s3=0,
                            rewinds=0)])
    prof = tr.take(1)
    assert prof is not None
    # Every station stays near the clean on-track offset — no pit-lane spikes.
    assert all(8 <= v <= 12 for v in prof)


def test_inactive_tracker_is_noop():
    tr = LineTracker([], LENGTH)
    tr.update(_frame(0.1, RADIUS + 1.0), [])
    tr.update(_frame(0.0, RADIUS + 1.0, lap_number=2),
              [LapCompleted(num=1, time=90.0, invalid=False, s1=0, s2=0, s3=0,
                            rewinds=0)])
    assert tr.take(1) is None


# --- A source with no lap distance (Forza) --------------------------------

from core.lap_tracker import LineCrossed  # noqa: E402


def _forza_frame(u, player_radius, lap_number=1):
    """As _frame, but the game reports no lap distance."""
    f = _frame(u, player_radius, lap_number)
    f.lap_distance = 0.0
    return f


def _done(num=1):
    return [LapCompleted(num=num, time=90.0, invalid=False, s1=0, s2=0, s3=0,
                         rewinds=0)]


def test_no_lap_distance_places_frames_by_projection():
    closed = RACING + [RACING[0]]
    tr = LineTracker(closed, LENGTH)
    for i in range(720):
        tr.update(_forza_frame(i / 720, RADIUS + 2.0), [])
    tr.update(_forza_frame(0.0, RADIUS + 2.0, lap_number=2), _done())
    prof = tr.take(1)
    assert prof is not None and len(prof) == len(closed)
    assert all(18 <= v <= 22 for v in prof)


def test_line_crossed_drops_the_run_up():
    # Run-up driven 10 m outside the line, then the clock restarts at the
    # line and the lap is driven 2 m outside: none of the run-up may remain.
    closed = RACING + [RACING[0]]
    tr = LineTracker(closed, LENGTH)
    for i in range(540, 720):
        tr.update(_forza_frame(i / 720, RADIUS + 10.0, lap_number=0), [])
    tr.update(_forza_frame(0.0, RADIUS + 2.0, lap_number=0),
              [LineCrossed(lap_num=0, lap_time=8.0)])
    for i in range(1, 720):
        tr.update(_forza_frame(i / 720, RADIUS + 2.0, lap_number=0), [])
    tr.update(_forza_frame(0.0, RADIUS + 2.0, lap_number=1), _done(0))
    assert all(18 <= v <= 22 for v in tr.take(0))


def test_projection_keeps_to_its_own_leg_at_a_crossover():
    # A figure of eight: near the crossing a car driving off the line is
    # nearer the *other* leg, so a search of the whole line would hop it
    # there. Every station must still rise steadily round the lap.
    n = 400

    def at(u):
        return (200 * math.sin(2 * math.pi * u), 100 * math.sin(4 * math.pi * u))

    eight = [at(i / n) for i in range(n + 1)]
    length = sum(math.dist(a, b) for a, b in zip(eight, eight[1:]))
    tr = LineTracker(eight, length)
    for i in range(1, 2000):
        u = 0.1 + i / 2000        # start clear of the crossing (u = 0, 0.5)
        (x0, z0), (x1, z1) = at(u - 1e-4), at(u + 1e-4)
        tx, tz = x1 - x0, z1 - z0
        k = 4.0 / math.hypot(tx, tz)                 # 4 m right of travel
        x, z = at(u)
        tr.update(TelemetryData(pos_x=x + tz * k, pos_z=z - tx * k,
                                pos_valid=True, lap_number=1), [])
    # Rising, apart from the one wrap past the line's end back to its start.
    stations = [s for s, _o in tr._buf]
    drops = [(a, b) for a, b in zip(stations, stations[1:]) if b <= a]
    assert len(drops) == 1 and drops[0][0] > 0.99 * length and drops[0][1] < 0.01 * length
