"""
Tests for core.raw_line_tracker — buffering per-frame world positions and
resampling a completed lap into a driven-path row, driven by LapTracker events.

Pi-only (imports core.*, not shared with the companion).
"""

import math

from core.lap_tracker import LapCompleted, Rewind
from core.raw_line_tracker import RawWorldLineTracker
from core.telemetry_model import TelemetryData

N = 200
RADIUS = 100.0
LENGTH = 2 * math.pi * RADIUS   # circle circumference


def _frame(u, radius, lap_number=1, in_pits=False):
    ang = 2 * math.pi * u
    return TelemetryData(
        pos_x=radius * math.cos(ang),
        pos_z=radius * math.sin(ang),
        pos_valid=True,
        lap_distance=u * LENGTH,
        lap_number=lap_number,
        in_pits=in_pits,
    )


def _drive_lap(tracker, radius, steps=720, lap_number=1):
    for i in range(steps):
        tracker.update(_frame(i / steps, radius, lap_number), [])


def _complete(tracker, lap_number=2):
    tracker.update(_frame(0.0, RADIUS, lap_number=lap_number),
                   [LapCompleted(num=1, time=90.0, invalid=False,
                                 s1=0, s2=0, s3=0, rewinds=0)])


def test_active_needs_no_racing_line():
    assert RawWorldLineTracker(LENGTH).active is True
    assert RawWorldLineTracker(0.0).active is True          # length unknown → still records


def test_path_traces_the_driven_circle():
    tr = RawWorldLineTracker(LENGTH, n_stations=N)
    _drive_lap(tr, RADIUS)
    _complete(tr)
    path = tr.take(1)
    assert path is not None and len(path) == N
    # Every point sits on the driven circle of RADIUS (decimetres → /10 metres).
    for x_dm, z_dm in path:
        r = math.hypot(x_dm / 10.0, z_dm / 10.0)
        assert abs(r - RADIUS) < 2.0


def test_works_without_known_length():
    tr = RawWorldLineTracker(0.0, n_stations=N)   # no track length supplied
    _drive_lap(tr, RADIUS)
    _complete(tr)
    path = tr.take(1)
    assert path is not None and len(path) == N
    for x_dm, z_dm in path:
        assert abs(math.hypot(x_dm / 10.0, z_dm / 10.0) - RADIUS) < 3.0


def test_pit_lane_frames_skipped():
    """Pit-lane frames (a wildly different radius) must not drag the path off
    the driven circle."""
    tr = RawWorldLineTracker(LENGTH, n_stations=N)
    _drive_lap(tr, RADIUS)
    for i in range(20):
        tr.update(_frame(i / 720, RADIUS + 40.0, in_pits=True), [])
    _complete(tr)
    path = tr.take(1)
    assert path is not None
    for x_dm, z_dm in path:
        assert abs(math.hypot(x_dm / 10.0, z_dm / 10.0) - RADIUS) < 2.0


def test_rewind_discards_in_progress_lap():
    tr = RawWorldLineTracker(LENGTH, n_stations=N)
    for i in range(360):
        tr.update(_frame(i / 720, RADIUS + 30.0), [])   # wrong radius, discarded
    tr.update(_frame(0.0, RADIUS + 30.0),
              [Rewind(lap_num=1, lap_time=45.0, lap_distance=0.0,
                      crossed_sf=False)])
    _drive_lap(tr, RADIUS)
    _complete(tr)
    path = tr.take(1)
    assert path is not None
    for x_dm, z_dm in path:
        assert abs(math.hypot(x_dm / 10.0, z_dm / 10.0) - RADIUS) < 2.0


def test_take_is_one_shot():
    tr = RawWorldLineTracker(LENGTH, n_stations=N)
    _drive_lap(tr, RADIUS)
    _complete(tr)
    assert tr.take(1) is not None
    assert tr.take(1) is None


# --- A source with no lap distance (Forza) --------------------------------

from core.lap_tracker import LineCrossed  # noqa: E402


def _forza(u, radius, lap_number=1):
    f = _frame(u, radius, lap_number)
    f.lap_distance = 0.0
    return f


def _points_in_order(path):
    """Angles of the path's points, unwrapped — rising for a CCW lap."""
    angs = [math.atan2(z, x) for x, z in path]
    out = [angs[0]]
    for a in angs[1:]:
        while a < out[-1] - math.pi:
            a += 2 * math.pi
        out.append(a)
    return out


def test_no_lap_distance_uses_its_own_odometer():
    # The map's length is longer than the lap driven: the odometer lap must
    # scale to itself, not fold onto the map length and wrap its end round.
    tr = RawWorldLineTracker(LENGTH * 1.1, n_stations=N)
    for i in range(720):
        tr.update(_forza(i / 720, RADIUS), [])
    tr.update(_forza(0.0, RADIUS, lap_number=2),
              [LapCompleted(num=1, time=90.0, invalid=False,
                            s1=0, s2=0, s3=0, rewinds=0)])
    path = tr.take(1)
    assert path is not None and len(path) == N
    for x_dm, z_dm in path:
        assert abs(math.hypot(x_dm / 10.0, z_dm / 10.0) - RADIUS) < 2.0
    angs = _points_in_order(path)
    assert all(b > a for a, b in zip(angs, angs[1:]))
    assert angs[-1] - angs[0] > 1.9 * math.pi        # the whole lap, in order


def test_line_crossed_starts_the_lap_afresh():
    tr = RawWorldLineTracker(0.0, n_stations=N)
    for i in range(540, 720):                         # run-up, 30 m outside
        tr.update(_forza(i / 720, RADIUS + 30.0, lap_number=0), [])
    tr.update(_forza(0.0, RADIUS, lap_number=0),
              [LineCrossed(lap_num=0, lap_time=8.0)])
    for i in range(1, 720):
        tr.update(_forza(i / 720, RADIUS, lap_number=0), [])
    tr.update(_forza(0.0, RADIUS, lap_number=1),
              [LapCompleted(num=0, time=90.0, invalid=False,
                            s1=0, s2=0, s3=0, rewinds=0)])
    for x_dm, z_dm in tr.take(0):
        assert abs(math.hypot(x_dm / 10.0, z_dm / 10.0) - RADIUS) < 2.0
