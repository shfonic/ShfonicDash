"""Which lap time the rim names as the target in qualifying.

The cases that matter are the boundaries: P15 of 20 is through and P16 is
not, and the advice flips completely across that line — one more place is
useless to a driver who is going home without a faster lap.
"""
import pytest

from core.rim_target import qualifying_target
from core.telemetry_model import TelemetryData


def field(n=20, best=None):
    """A grid where P1 is 80.0 and each place behind is a tenth slower."""
    best = best or {}
    return [{"position": p, "name": f"CAR {p}",
             "best_lap": best.get(p, 80.0 + (p - 1) * 0.1)}
            for p in range(1, n + 1)]


def quali(position, raw=5, total=20):
    return TelemetryData(session_type="qualifying", session_type_raw=raw,
                         position=position, total_cars=total)


# ------------------------------------------------------- the drop zone

def test_in_the_drop_zone_the_cutoff_is_the_target():
    # P18 of 20 in Q1: bottom five go out, so P15 is the bar.
    secs, label = qualifying_target(quali(18), field())
    assert label == "TO MAKE Q2"
    assert secs == pytest.approx(80.0 + 14 * 0.1)      # P15's lap


def test_q2_uses_the_same_arithmetic_on_a_smaller_field():
    # The game reports cars still running, so Q2 is 15 and the bottom five
    # of those go out — P10 is the bar, from the same rule.
    secs, label = qualifying_target(quali(13, raw=6, total=15), field(15))
    assert label == "TO MAKE Q3"
    assert secs == pytest.approx(80.0 + 9 * 0.1)       # P10's lap


def test_sprint_shootout_segments_work_the_same_way():
    _, label = qualifying_target(quali(18, raw=10), field())
    assert label == "TO MAKE SQ2"
    _, label = qualifying_target(quali(13, raw=11, total=15), field(15))
    assert label == "TO MAKE SQ3"


# ------------------------------------------------------- safely through

def test_safe_drivers_chase_the_car_ahead():
    secs, label = qualifying_target(quali(9), field())
    assert label == "FOR P8"
    assert secs == pytest.approx(80.0 + 7 * 0.1)


def test_the_boundary_flips_the_advice():
    # P15 is through and chases a place; P16 is out and chases the cutoff.
    # One more place is useless to the driver who is going home.
    _, through = qualifying_target(quali(15), field())
    _, out = qualifying_target(quali(16), field())
    assert through == "FOR P14"
    assert out == "TO MAKE Q2"


def test_provisional_pole_has_nothing_to_chase():
    assert qualifying_target(quali(1), field()) == (0.0, "")


# ----------------------------------------------------- nothing to say

def test_q3_has_no_cutoff_so_it_is_places_all_the_way_down():
    # Everyone left is through; the only thing to gain is a position.
    _, label = qualifying_target(quali(8, raw=7, total=10), field(10))
    assert label == "FOR P7"


def test_short_and_one_shot_qualifying_have_no_segments():
    for raw in (8, 9):
        _, label = qualifying_target(quali(18, raw=raw), field())
        assert label == "FOR P17", "no segment to be eliminated from"


def test_an_unset_cutoff_lap_is_not_a_target():
    # Early in the segment the car on the bubble may not have run. A
    # heading over a blank is worse than falling back to the car ahead.
    secs, label = qualifying_target(quali(18), field(best={15: 0.0}))
    assert label == "FOR P17" and secs > 0


def test_no_order_yet_means_no_target():
    assert qualifying_target(quali(0), field()) == (0.0, "")
    assert qualifying_target(quali(5, total=0), field()) == (0.0, "")
    assert qualifying_target(quali(5), []) == (0.0, "")


def test_a_tiny_field_has_no_meaningful_cutoff():
    # Five cars and five eliminated is not a qualifying segment. Fall back
    # to the car ahead rather than computing a cutoff of zero.
    _, label = qualifying_target(quali(4, total=5), field(5))
    assert label == "FOR P3"
