"""Dial gauge geometry — the pure sweep/tick maths, no pygame needed."""
import math

from dashboard.widgets.dial_gauge import (
    START_ANGLE, SWEEP_ANGLE, needle_angle, polar, tick_values,
)


def test_needle_sits_at_the_sweep_ends():
    assert needle_angle(0, 0, 100) == START_ANGLE
    assert needle_angle(100, 0, 100) == START_ANGLE + SWEEP_ANGLE


def test_needle_is_linear_across_the_scale():
    assert needle_angle(50, 0, 100) == START_ANGLE + SWEEP_ANGLE / 2
    assert needle_angle(25, 0, 100) == START_ANGLE + SWEEP_ANGLE / 4


def test_over_range_value_clamps_rather_than_wrapping():
    """A needle that wrapped past its stop would read as the opposite end."""
    assert needle_angle(150, 0, 100) == START_ANGLE + SWEEP_ANGLE
    assert needle_angle(-40, 0, 100) == START_ANGLE


def test_zero_span_scale_does_not_divide_by_zero():
    assert needle_angle(5, 10, 10) == START_ANGLE


def test_sweep_dead_zone_is_at_the_bottom():
    """The default 270° sweep must leave the bottom of the face clear — the
    readout's unit caption is drawn there."""
    for value in (0, 25, 50, 75, 100):
        angle = needle_angle(value, 0, 100) % 360.0
        assert not (170.0 < angle < 190.0), f"{value} lands at the 6 o'clock gap"


def test_polar_is_clockwise_from_twelve():
    cx, cy, r = 100.0, 100.0, 10.0
    x, y = polar(cx, cy, r, 0.0)
    assert (round(x), round(y)) == (100, 90)      # straight up
    x, y = polar(cx, cy, r, 90.0)
    assert (round(x), round(y)) == (110, 100)     # right
    x, y = polar(cx, cy, r, 180.0)
    assert (round(x), round(y)) == (100, 110)     # down


def test_tick_values_span_the_scale_inclusively():
    assert tick_values(0, 100, 25) == [0, 25, 50, 75, 100]


def test_tick_values_survive_a_degenerate_step():
    assert tick_values(0, 100, 0) == [0, 100]
    assert tick_values(10, 10, 5) == [10, 10]


def test_tick_values_are_capped_so_a_tiny_step_cannot_hang():
    values = tick_values(0, 1_000_000, 1)
    assert len(values) <= 64


def test_needle_angle_respects_custom_geometry():
    assert needle_angle(0, 0, 10, start=0.0, sweep=180.0) == 0.0
    assert needle_angle(10, 0, 10, start=0.0, sweep=180.0) == 180.0
