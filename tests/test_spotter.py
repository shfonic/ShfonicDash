"""Spotter radar projection + threat maths — pure module-level functions,
no pygame surfaces needed (same pattern as test_tyre_chip.py)."""
import math

import pytest

from dashboard.widgets.spotter import (
    ALONGSIDE_LAT_M,
    CAR_LENGTH_M,
    CAR_WIDTH_M,
    car_corners,
    threat_level,
    to_local,
)


# ── to_local ─────────────────────────────────────────────────────────────────
# Model heading convention: 0 faces +Z, increasing toward +X;
# forward = (sin h, cos h). F1 reports a LEFT-handed world (x right, y up,
# z forward), so right = (-cos h, sin h) — verified on the rig 2026-08-08,
# where the earlier right-handed derivation drew a car passing on the right
# as passing on the left.

def test_to_local_heading_zero():
    """Facing +Z: a car 10 m up the +Z axis is dead ahead; +X is to the LEFT."""
    assert to_local(0.0, 10.0, 0.0) == pytest.approx((0.0, 10.0))
    assert to_local(3.0, 0.0, 0.0) == pytest.approx((-3.0, 0.0))


def test_to_local_heading_quarter_turn():
    """Facing +X (heading π/2): a car 10 m up the +X axis is dead ahead,
    and a car up the +Z axis is on the RIGHT."""
    assert to_local(10.0, 0.0, math.pi / 2) == pytest.approx((0.0, 10.0))
    assert to_local(0.0, 10.0, math.pi / 2) == pytest.approx((10.0, 0.0))


def test_to_local_heading_reversed():
    """Facing -Z (heading π): ahead/right both flip sign."""
    right, ahead = to_local(3.0, 10.0, math.pi)
    assert right == pytest.approx(3.0)
    assert ahead == pytest.approx(-10.0)


def test_overtaking_car_appears_on_the_side_it_actually_passes():
    """The rig bug, pinned. Facing +Z, a car that goes by on the driver's
    right must render to the right of centre — `right` positive."""
    forward = 0.0                     # heading 0 → facing +Z
    # "Driver's right" while facing +Z in F1's left-handed world is −X.
    right, ahead = to_local(-4.0, 2.0, forward)
    assert right > 0, "a car passing on the right must not draw on the left"


# ── threat_level ─────────────────────────────────────────────────────────────

def test_threat_far_away_is_clear():
    assert threat_level(0.0, 30.0) == 0


def test_threat_close_is_amber():
    assert threat_level(0.0, 10.0) == 1
    assert threat_level(-8.0, -8.0) == 1


def test_threat_alongside_is_red():
    assert threat_level(3.0, 2.0) == 2
    assert threat_level(-3.5, -5.0) == 2


def test_threat_overlap_needs_both_axes():
    """Just outside the lateral alongside window → amber, not red; ditto a
    car 10 m directly ahead (no longitudinal overlap)."""
    assert threat_level(ALONGSIDE_LAT_M + 0.1, 2.0) == 1
    assert threat_level(0.0, CAR_LENGTH_M + 1.0) == 1


# ── car_corners ──────────────────────────────────────────────────────────────

def test_car_corners_axis_aligned():
    """rel_yaw 0 → rectangle spans width across, length along."""
    corners = car_corners(10.0, 20.0, 0.0)
    rights = [c[0] for c in corners]
    aheads = [c[1] for c in corners]
    assert max(rights) - min(rights) == pytest.approx(CAR_WIDTH_M)
    assert max(aheads) - min(aheads) == pytest.approx(CAR_LENGTH_M)


def test_car_corners_quarter_turn_swaps_extents():
    corners = car_corners(0.0, 0.0, math.pi / 2)
    rights = [c[0] for c in corners]
    aheads = [c[1] for c in corners]
    assert max(rights) - min(rights) == pytest.approx(CAR_LENGTH_M)
    assert max(aheads) - min(aheads) == pytest.approx(CAR_WIDTH_M)


def test_car_corners_nose_swings_the_way_the_car_is_steering():
    """A car yawing toward world +X leans toward the player's left.

    The extent tests above are blind to the sign of the rotation, and it was
    wrong: the radar drew a car turning left as leaning right. Yaw increases
    toward +X and `to_local`'s "right" is −X, so a positive rel_yaw must put
    the nose corners at negative right.
    """
    corners = car_corners(0.0, 0.0, math.pi / 2)
    nose = corners[:2]     # the cl = +half_l pair
    tail = corners[2:]
    assert all(c[0] < 0 for c in nose)
    assert all(c[0] > 0 for c in tail)
    # …and a right-hand turn mirrors it.
    mirrored = car_corners(0.0, 0.0, -math.pi / 2)
    assert all(c[0] > 0 for c in mirrored[:2])


def test_car_corners_centroid_is_the_car_position():
    corners = car_corners(-4.0, 7.5, 1.234)
    cx = sum(c[0] for c in corners) / 4.0
    cy = sum(c[1] for c in corners) / 4.0
    assert (cx, cy) == pytest.approx((-4.0, 7.5))


# ── side_threats ─────────────────────────────────────────────────────────────

def _at(right_m, ahead_m, heading=0.0):
    """An opponent at a given driver-relative offset, in world coordinates.

    Facing +Z in F1's left-handed frame, the driver's right is −X — the
    inverse of `to_local`, so these fixtures fail if the chirality regresses.
    """
    return {'x': -right_m, 'z': ahead_m, 'yaw': heading}


def test_side_threats_reports_the_side_the_car_is_actually_on():
    from dashboard.widgets.spotter import side_threats
    left, right = side_threats([_at(3.2, 0.5)], (0.0, 0.0), 0.0)
    assert right == 2 and left == 0

    left, right = side_threats([_at(-3.2, 0.5)], (0.0, 0.0), 0.0)
    assert left == 2 and right == 0


def test_side_threats_keeps_the_worst_on_each_side():
    """Two cars the same side must not let the harmless one mask the close one."""
    from dashboard.widgets.spotter import side_threats
    left, right = side_threats([_at(3.0, 0.0), _at(8.0, 8.0)], (0.0, 0.0), 0.0)
    assert right == 2


def test_side_threats_ignores_cars_that_are_no_threat():
    from dashboard.widgets.spotter import side_threats
    assert side_threats([_at(30.0, 40.0)], (0.0, 0.0), 0.0) == (0, 0)
    assert side_threats([], (0.0, 0.0), 0.0) == (0, 0)
    assert side_threats(None, (0.0, 0.0), 0.0) == (0, 0)


def test_side_threats_is_relative_to_the_player_not_the_origin():
    from dashboard.widgets.spotter import side_threats
    player = (500.0, -250.0)
    car = {'x': player[0] - 3.2, 'z': player[1] + 0.5, 'yaw': 0.0}
    left, right = side_threats([car], player, 0.0)
    assert right == 2 and left == 0
