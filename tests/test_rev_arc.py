"""Rev arc + delta readout — the pure ramp/state maths, no pygame needed."""
import pygame
import pytest

from dashboard.widgets import design_system as DS
from dashboard.widgets import fonts
from dashboard.widgets.delta import DEADBAND, delta_state
from dashboard.widgets.rev_arc import lit_count, segment_colours
from dashboard.widgets.tyre_car import heat_fraction


# ── lit segments ─────────────────────────────────────────────────────────────

def test_arc_fills_in_proportion_to_revs():
    assert lit_count(0, 10000, 40) == 0
    assert lit_count(5000, 10000, 40) == 20
    assert lit_count(10000, 10000, 40) == 40


def test_over_limit_revs_fill_the_arc_rather_than_wrapping():
    """A wrap would show an empty arc at peak revs — the worst possible moment."""
    assert lit_count(13000, 10000, 40) == 40


def test_negative_or_missing_rev_limit_is_safe():
    assert lit_count(5000, 0, 40) == 0
    assert lit_count(-100, 10000, 40) == 0


# ── colour ramp ──────────────────────────────────────────────────────────────

def test_zones_run_green_amber_red():
    colours = segment_colours(100, lit=100)
    assert colours[0] == DS.GREEN
    assert colours[70] == DS.AMBER
    assert colours[95] == DS.RED


def test_unlit_segments_read_as_the_dark_trough():
    colours = segment_colours(10, lit=4)
    assert colours[4:] == [DS.PANEL3] * 6
    assert DS.PANEL3 not in colours[:4]


def test_zone_thresholds_are_fractions_not_absolute_revs():
    """One config has to serve a 6,000 rpm road car and a 12,500 rpm F1
    engine, so the zones must scale with the range."""
    for count in (20, 44, 100):
        colours = segment_colours(count, lit=count)
        assert colours[0] == DS.GREEN
        assert colours[-1] == DS.RED


def test_custom_zone_thresholds_are_respected():
    colours = segment_colours(100, lit=100, amber_at=0.5, red_at=0.9)
    assert colours[49] == DS.GREEN
    assert colours[50] == DS.AMBER
    assert colours[90] == DS.RED


# ── delta state ──────────────────────────────────────────────────────────────

def test_delta_state_reads_sign():
    assert delta_state(-0.280) == 'faster'
    assert delta_state(0.280) == 'slower'


def test_delta_deadband_stops_the_word_flickering():
    """The games' delta fields jitter by a few thousandths; a word that
    flickers between FASTER and SLOWER is worse than no word."""
    assert delta_state(DEADBAND / 2) == 'level'
    assert delta_state(-DEADBAND / 2) == 'level'
    assert delta_state(0.0) == 'level'


# ── tyre heat ────────────────────────────────────────────────────────────────

def test_heat_fraction_spans_cold_to_hot():
    assert heat_fraction(70, 70, 110) == 0.0
    assert heat_fraction(90, 70, 110) == pytest.approx(0.5)
    assert heat_fraction(110, 70, 110) == 1.0


def test_heat_fraction_clamps_outside_the_span():
    assert heat_fraction(20, 70, 110) == 0.0
    assert heat_fraction(200, 70, 110) == 1.0


def test_heat_fraction_survives_an_inverted_span():
    assert heat_fraction(90, 110, 70) == 0.0


# ── rendering smoke ──────────────────────────────────────────────────────────

@pytest.fixture
def _pygame():
    pygame.init()
    fonts.clear_cache()
    yield
    fonts.clear_cache()
    pygame.quit()


def test_new_widgets_render_at_a_small_size(_pygame):
    """Config authors will place these in boxes smaller than designed for;
    they must degrade rather than raise."""
    from dashboard.widgets.delta import DeltaWidget
    from dashboard.widgets.rev_arc import RevArcWidget
    from dashboard.widgets.tyre_car import TyreCarWidget
    from core.telemetry_model import TelemetryData

    surface = pygame.Surface((800, 480))
    data = TelemetryData(rpm=9600, max_rpm=12000, gear='5', speed=259.0,
                         delta=-0.28, tyre_temp=(102, 102, 100, 100),
                         tyre_compound='Soft')
    for widget in (RevArcWidget(0, 0, 40, 40), RevArcWidget(0, 0, 278, 278),
                   DeltaWidget(0, 0, 60, 30), DeltaWidget(0, 0, 226, 76),
                   TyreCarWidget(0, 0, 50, 50), TyreCarWidget(0, 0, 238, 196)):
        widget.update(data)
        widget.draw(surface)


# ── stat formatting ──────────────────────────────────────────────────────────

def test_power_converts_watts_to_horsepower():
    """Forza reports watts; nobody quotes a car in watts."""
    from dashboard.widgets.stat import format_stat
    assert format_stat('power', 268_000.0) == ('359', 'HP')


def test_distance_switches_unit_at_a_whole_kilometre_or_mile():
    from dashboard.widgets.stat import format_stat
    assert format_stat('distance', 900.0)[1] == 'M'
    assert format_stat('distance', 20_000.0) == ('20.0', 'KM')
    assert format_stat('distance', 1_000.0) == ('1.0', 'KM')
    assert format_stat('distance', 900.0, metric=False)[1] == 'YD'


def test_g_force_dial_clamps_by_magnitude_not_per_axis():
    """Clipping the axes separately drags a 45-degree load toward the corner
    of a square, misreporting which way the car is loaded."""
    from dashboard.widgets.gforce import clamp_to_dial
    import math
    x, y = clamp_to_dial(3.0, 3.0, 2.0)
    assert math.hypot(x, y) == pytest.approx(1.0)
    assert x == pytest.approx(y)            # direction preserved


def test_g_force_inside_the_limit_is_left_alone():
    from dashboard.widgets.gforce import clamp_to_dial
    x, y = clamp_to_dial(1.0, 0.0, 2.0)
    assert (x, y) == pytest.approx((0.5, 0.0))


# ── rev sweep ────────────────────────────────────────────────────────────────

def test_rev_sweep_numbers_both_ends_of_the_scale():
    """Majors must land on the first and last tick, or the top of the range —
    the number a driver most wants printed — is never drawn."""
    from dashboard.widgets import rev_sweep as RS
    assert (RS.MINOR_TICKS - 1) % RS.MAJOR_EVERY == 0
    majors = list(range(0, RS.MINOR_TICKS, RS.MAJOR_EVERY))
    assert majors[0] == 0
    assert majors[-1] == RS.MINOR_TICKS - 1


def test_rev_sweep_marker_clamps_rather_than_wrapping():
    from dashboard.widgets.rev_sweep import marker_fraction
    assert marker_fraction(0, 8000) == 0.0
    assert marker_fraction(4000, 8000) == pytest.approx(0.5)
    assert marker_fraction(12000, 8000) == 1.0
    assert marker_fraction(5000, 0) == 0.0


def test_rev_sweep_spans_its_full_arc():
    from dashboard.widgets.rev_sweep import tick_angle, START_ANGLE, SWEEP_ANGLE
    assert tick_angle(0, 121) == START_ANGLE
    assert tick_angle(120, 121) == pytest.approx(START_ANGLE + SWEEP_ANGLE)
    assert tick_angle(0, 1) == START_ANGLE       # degenerate count is safe
