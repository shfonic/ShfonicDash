"""CarSetupWidget / DamageWidget — what they choose to show, and the
change highlight that confirms a click made without looking down."""
import pygame
import pytest

from core.telemetry_model import TelemetryData
from dashboard.widgets import car_setup, damage
from dashboard.widgets.car_setup import CarSetupWidget, CHANGE_HOLD_MS
from dashboard.widgets.damage import DamageWidget


@pytest.fixture(autouse=True)
def _pygame():
    from dashboard.widgets import fonts
    pygame.init()
    fonts.clear_cache()
    yield
    pygame.quit()
    fonts.clear_cache()


def _f1(**kw):
    base = dict(brake_bias=56, fuel_mix=1, tc_level=2, abs_level=0)
    base.update(kw)
    return TelemetryData(**base)


def test_cells_for_an_f1_car():
    assert car_setup.cells(_f1()) == [
        ("bias", "BIAS", "56%"), ("mix", "MIX", "STD"),
        ("tc", "TC", "FULL"), ("abs", "ABS", "OFF")]


def test_a_source_reporting_none_of_it_shows_nothing():
    """Every source has tc/abs fields; most never set them. Without bias
    reported the widget stays empty rather than showing TC OFF / ABS OFF."""
    assert car_setup.cells(TelemetryData()) == []


def test_engine_cell_is_opt_in_and_only_when_reported():
    assert not any(c[0] == "eng" for c in car_setup.cells(_f1(engine_temp=108)))
    assert ("eng", "ENG", "108°") in car_setup.cells(_f1(engine_temp=108),
                                                     engine=True)
    assert not any(c[0] == "eng" for c in car_setup.cells(_f1(), engine=True))


def test_a_changed_setting_is_highlighted_for_the_hold():
    w = CarSetupWidget(0, 0, 234, 58)
    w.update(_f1(brake_bias=56), now_ms=1000)
    assert not w.highlighted("bias", 1000)        # first sight is not a change
    w.update(_f1(brake_bias=57), now_ms=2000)
    assert w.highlighted("bias", 2000)
    assert not w.highlighted("mix", 2000)
    assert not w.highlighted("bias", 2000 + CHANGE_HOLD_MS)


def test_engine_temp_never_highlights():
    w = CarSetupWidget(0, 0, 234, 58, show_engine_temp=True)
    w.update(_f1(engine_temp=100), now_ms=0)
    w.update(_f1(engine_temp=104), now_ms=100)
    assert not w.highlighted("eng", 100)


def test_setup_widget_draws_five_cells_in_a_narrow_column():
    w = CarSetupWidget(0, 0, 234, 52, show_engine_temp=True)
    w.update(_f1(engine_temp=108))
    w.draw(pygame.Surface((800, 480)))


def test_damage_rows_are_worst_first_and_skip_clean_parts():
    rows = damage.damage_rows(TelemetryData(wing_damage=(14, 0, 40),
                                            floor_damage=6))
    assert rows == [("REAR WING", 40), ("FL WING", 14), ("FLOOR", 6)]
    assert damage.damage_rows(TelemetryData()) == []


def test_damage_colour_bands():
    from dashboard.widgets import design_system as DS
    assert damage.colour(0) == DS.BORDER
    assert damage.colour(damage.SEVERE) == DS.RED
    assert damage.colour(5) not in (DS.BORDER, DS.RED)


@pytest.mark.parametrize("data", [
    TelemetryData(),
    TelemetryData(wing_damage=(100, 100, 100), floor_damage=80,
                  drs_fault=True, ers_fault=True, gearbox_damage=30,
                  engine_damage=12, sidepod_damage=50, diffuser_damage=70),
])
def test_damage_widget_draws_clean_and_wrecked(data):
    for h in (74, 128):
        w = DamageWidget(0, 0, 234, h)
        w.update(data)
        w.draw(pygame.Surface((800, 480)))
