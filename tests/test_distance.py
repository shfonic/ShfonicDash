"""Trip-meter formatting and average speed — pure maths, no pygame."""
import pygame
import pytest

from core.telemetry_model import TelemetryData
from dashboard.widgets import fonts
from dashboard.widgets.distance import (
    DistanceWidget, average_speed, format_distance,
)


@pytest.fixture(autouse=True)
def _pygame():
    """Cached Font objects die with pygame.quit(); reusing one after a re-init
    segfaults the interpreter, so the cache is dropped on each cycle (see the
    note in dashboard/widgets/fonts.py)."""
    pygame.init()
    fonts.clear_cache()
    yield
    fonts.clear_cache()
    pygame.quit()


# ── formatting ───────────────────────────────────────────────────────────────

def test_short_distances_read_in_metres():
    assert format_distance(820.0) == ('820', 'm')


def test_long_distances_read_in_kilometres():
    assert format_distance(8420.0) == ('8.42', 'km')


def test_the_switch_is_at_a_whole_kilometre():
    """The big unit must start at 1.0, never at a fraction."""
    assert format_distance(999.0)[1] == 'm'
    assert format_distance(1000.0) == ('1.00', 'km')


def test_imperial_uses_yards_then_miles():
    assert format_distance(100.0, metric=False)[1] == 'yd'
    assert format_distance(8420.0, metric=False)[1] == 'mi'
    value, _ = format_distance(1609.344 * 3, metric=False)
    assert value == '3.00'


def test_negative_distance_never_displays():
    assert format_distance(-50.0) == ('0', 'm')


# ── average speed ────────────────────────────────────────────────────────────

def test_average_speed_is_distance_over_time():
    assert average_speed(1000.0, 100.0) == pytest.approx(36.0)


def test_average_speed_is_zero_before_the_clock_is_meaningful():
    """Dividing by a near-zero clock puts a nonsense number on a big readout."""
    assert average_speed(500.0, 0.2) == 0.0
    assert average_speed(0.0, 60.0) == 0.0


# ── source pairing ───────────────────────────────────────────────────────────

def test_travelled_source_pairs_with_session_elapsed():
    """Cumulative distance over lap time reports several times the real
    average — the two clocks must match their distances."""
    widget = DistanceWidget(0, 0, 300, 120)
    widget.update(TelemetryData(distance_travelled=8420.0,
                                session_elapsed=432.0, lap_time=64.9))
    assert widget._elapsed == 432.0
    assert average_speed(widget._metres, widget._elapsed) == pytest.approx(70.2, abs=0.5)


def test_lap_source_pairs_with_lap_time():
    widget = DistanceWidget(0, 0, 300, 120, source='lap')
    widget.update(TelemetryData(lap_distance=1500.0, lap_time=60.0,
                                distance_travelled=8420.0, session_elapsed=432.0))
    assert widget._metres == 1500.0
    assert widget._elapsed == 60.0


def test_lap_source_clamps_the_pre_start_line_run_up():
    """F1 reports a negative lap_distance before the S/F line."""
    widget = DistanceWidget(0, 0, 300, 120, source='lap')
    widget.update(TelemetryData(lap_distance=-120.0))
    assert widget._metres == 0.0


def test_missing_fields_leave_the_widget_at_zero():
    """Most sources provide neither field; the widget must read 0, not crash."""
    widget = DistanceWidget(0, 0, 300, 120)
    widget.update(TelemetryData())
    widget.draw(pygame.Surface((300, 120)))
    assert widget._metres == 0.0
