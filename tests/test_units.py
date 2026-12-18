import pytest

from dashboard.widgets import units


@pytest.fixture(autouse=True)
def reset_units():
    """Each test starts from the default unit system and restores it after."""
    units.set_unit_system(units.DEFAULT_UNITS)
    units.set_temp_unit(units.DEFAULT_TEMP)
    yield
    units.set_unit_system(units.DEFAULT_UNITS)
    units.set_temp_unit(units.DEFAULT_TEMP)


def test_default_unit_system_is_metric():
    assert units.get_unit_system() == "metric"
    assert units.speed_label() == "km/h"
    assert units.temp_label() == "°C"
    assert units.pressure_label() == "bar"


def test_metric_conversions_are_passthrough_except_pressure():
    assert units.convert_speed(100.0) == 100.0
    assert units.convert_temp(20.0) == 20.0
    # tyre_pressure is stored as PSI; metric converts to bar
    assert units.convert_pressure(29.0) == pytest.approx(29.0 * 0.0689476)


def test_set_unit_system_to_imperial():
    units.set_unit_system("imperial")

    assert units.get_unit_system() == "imperial"
    assert units.speed_label() == "mph"
    assert units.pressure_label() == "psi"
    # Temperature is its own setting (v0.157.0): the preset leaves it alone.
    assert units.temp_label() == "°C"


def test_imperial_conversions():
    units.set_unit_system("imperial")

    assert units.convert_speed(100.0) == pytest.approx(62.1371)
    assert units.convert_temp(100.0) == 100.0
    # tyre_pressure is already PSI; imperial passes it through unchanged
    assert units.convert_pressure(29.0) == 29.0


def test_set_unit_system_with_invalid_value_falls_back_to_default():
    units.set_unit_system("imperial")
    units.set_unit_system("not-a-real-unit-system")

    assert units.get_unit_system() == units.DEFAULT_UNITS


# --- Temperature, its own choice (v0.157.0) ---------------------------------

def test_fahrenheit_on_its_own():
    units.set_temp_unit("F")
    assert units.temp_label() == "°F"
    assert units.convert_temp(0.0) == pytest.approx(32.0)
    assert units.convert_temp(100.0) == pytest.approx(212.0)
    # ...and km/h stays km/h: the two choices are independent.
    assert units.speed_label() == "km/h" and units.convert_speed(100.0) == 100.0


def test_celsius_with_imperial_speed():
    units.set_unit_system("imperial")
    units.set_temp_unit("C")
    assert units.speed_label() == "mph" and units.temp_label() == "°C"


def test_an_unknown_temp_unit_falls_back_to_celsius():
    units.set_temp_unit("K")
    assert units.get_temp_unit() == "C"


@pytest.mark.parametrize("config,expected", [
    ({}, "C"),
    ({"units": "metric"}, "C"),
    ({"units": "imperial"}, "F"),                    # kept what the preset gave
    ({"units": "imperial", "temp_unit": "C"}, "C"),  # an explicit choice wins
    ({"units": "metric", "temp_unit": "F"}, "F"),
    ({"temp_unit": "nonsense"}, "C"),
])
def test_config_temp_unit_defaults_from_the_preset(config, expected):
    from core import config_store
    assert config_store.temp_unit(config) == expected


def test_the_rim_is_told_the_units():
    from core import rim_link as RL
    from core.telemetry_model import TelemetryData

    def byte():
        f = RL.encode(TelemetryData())
        return f[4 + 43]

    assert byte() == 0
    units.set_temp_unit("F")
    assert byte() == RL.UNITS_F
    units.set_unit_system("imperial")
    assert byte() == RL.UNITS_F | RL.UNITS_MPH
    units.set_temp_unit("C")
    assert byte() == RL.UNITS_MPH


def test_a_tyre_widget_draws_in_fahrenheit():
    import pygame
    pygame.font.init()
    from dashboard.widgets.tyres import TyreWidget
    units.set_temp_unit("F")
    w = TyreWidget(0, 0, 200, 120)
    # Drawing must not raise and the number is converted at draw time;
    # thresholds stay in °C (cold_temp / hot_temp are °C).
    from core.telemetry_model import TelemetryData
    w.update(TelemetryData(tyre_temp=(100.0, 100.0, 100.0, 100.0)))
    w.draw(pygame.Surface((200, 120)))
