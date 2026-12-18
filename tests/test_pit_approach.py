"""Pit-entry detection (core/pit_approach.py).

The point of the detector is to say "pit approach" *before* the game does —
the game's own pit flag rises at the entry line, which is where the speeding
penalty is given. So the tests that matter most are the ones that say it
comes up early on a real entry road, and does not come up for a car that is
merely driving the lap.
"""
import glob
import json
import math
import os

import pytest

from core.pit_approach import (PIT_APPROACH, PIT_LANE, PIT_NONE,
                               PitApproach)
from core.telemetry_model import TelemetryData

_TRACKS = os.path.join(os.path.dirname(__file__), "..", "tracks")

# A straight circuit running north along x=0, and a pit road that leaves it
# at z=0, bends 15 m east over the next 100 m, runs the lane, and rejoins.
LINE = [(0.0, z) for z in range(-500, 1501, 20)]
PIT = [(0.0, 0.0), (15.0, 100.0), (15.0, 600.0), (0.0, 700.0)]


def frame(x, z, **kw):
    return TelemetryData(pos_valid=True, pos_x=x, pos_z=z, **kw)


def drive(det, points, **kw):
    return [det.update(frame(x, z, **kw)) for x, z in points]


def along(poly, step=2.5):
    out = []
    for (ax, az), (bx, bz) in zip(poly, poly[1:]):
        n = max(1, int(math.hypot(bx - ax, bz - az) / step))
        out += [(ax + (bx - ax) * k / n, az + (bz - az) * k / n)
                for k in range(n)]
    return out + [poly[-1]]


def test_the_entry_road_raises_approach_before_the_lane():
    det = PitApproach(PIT, LINE)
    phases = drive(det, along(PIT[:2]))
    assert PIT_APPROACH in phases
    # Comes up once the car is clear of the racing line — well before the end
    # of a 100 m slip road, where the entry line would be.
    first = phases.index(PIT_APPROACH)
    assert first < len(phases) * 0.7


def test_driving_the_lap_never_raises_it():
    det = PitApproach(PIT, LINE)
    assert set(drive(det, along([(0.0, -500.0), (0.0, 1500.0)]))) == {PIT_NONE}


def test_running_wide_and_coming_back_releases_it():
    # Swing out onto the slip road's mouth, then straight back to the line.
    det = PitApproach(PIT, LINE)
    out = along([(0.0, -50.0), (0.0, 30.0), (8.0, 60.0)])
    back = along([(8.0, 60.0), (1.0, 90.0), (0.0, 300.0)])
    drive(det, out)
    assert drive(det, back)[-1] == PIT_NONE


def test_the_exit_road_does_not_raise_it():
    # Driving the exit road out of the lane, in the direction of travel, with
    # the game's pit flag already down — the exit has no limit to manage.
    det = PitApproach(PIT, LINE)
    assert set(drive(det, along(PIT[2:]))) == {PIT_NONE}


def test_driving_the_entry_road_backwards_does_not_raise_it():
    det = PitApproach(PIT, LINE)
    assert PIT_APPROACH not in drive(det, along(PIT[1::-1]))


def test_the_game_flag_and_the_limiter_mean_the_lane():
    det = PitApproach()                     # no map at all
    assert det.update(TelemetryData(in_pits=True)) == PIT_LANE
    assert det.update(TelemetryData(pit_limiter=True)) == PIT_LANE
    assert det.update(TelemetryData()) == PIT_NONE


def test_the_garage_is_not_the_pit_lane():
    # Parked in the garage the game says "in pits", but there is no speed to
    # manage and the dashboard is what the driver wants while waiting.
    det = PitApproach()
    assert det.update(TelemetryData(in_pits=True, driver_status=0)) == PIT_NONE


def test_paused_shows_nothing():
    det = PitApproach(PIT, LINE)
    assert det.update(TelemetryData(in_pits=True, game_paused=True)) == PIT_NONE


def test_without_position_only_the_game_can_say():
    det = PitApproach(PIT, LINE)
    pts = along(PIT[:2])
    assert set(det.update(TelemetryData(pos_x=x, pos_z=z)) for x, z in pts) \
        == {PIT_NONE}


_MAPS = sorted(glob.glob(os.path.join(_TRACKS, "*.json")))


@pytest.mark.parametrize("path", _MAPS, ids=[os.path.basename(p) for p in _MAPS])
def test_every_recorded_entry_road_is_caught_early(path):
    """On each real map, the readout must come up within the first 120 m of
    the recorded pit road — the slip road before the entry line — and must
    stay silent for a lap driven on the racing line."""
    with open(path) as f:
        tmap = json.load(f)
    pit = tmap.get("pit_lane") or []
    lines = tmap.get("lines") or {}
    line = next((e["racing_line"] for e in lines.values()
                 if isinstance(e, dict) and e.get("racing_line")), None)
    if len(pit) < 2 or not line:
        pytest.skip("no pit lane or racing line recorded")

    det = PitApproach(pit, line)
    pts = along(pit)
    metres, first = 0.0, None
    for i, (x, z) in enumerate(pts):
        if i:
            metres += math.dist(pts[i - 1], pts[i])
        if det.update(frame(x, z)) == PIT_APPROACH:
            first = metres
            break
    assert first is not None and first <= 120.0, first

    det = PitApproach(pit, line)
    lap = along(line + [line[0]])
    assert PIT_APPROACH not in drive(det, lap)
