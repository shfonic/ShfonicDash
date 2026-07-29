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
