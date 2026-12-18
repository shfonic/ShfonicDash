"""Tests for ShiftLightsWidget — in particular which signal drives the strip.

The LED strip is a *shift indicator*, not a tachometer. Where a game reports
the fill of its own strip (`rev_lights_percent`) that is what the cockpit must
show, because the driver is comparing it against the lights on the wheel. Only
where no game percentage exists does the widget fall back to rpm/max_rpm, and
that fallback must keep behaving exactly as it always has.
"""

import os

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

from core.telemetry_model import TelemetryData            # noqa: E402
from dashboard.widgets.shift_lights import ShiftLightsWidget  # noqa: E402


def _widget(count=16, **kwargs):
    return ShiftLightsWidget(0, 0, 800, 32, count=count, **kwargs)


def _lit(widget, **telemetry):
    widget.update(TelemetryData(**telemetry))
    return widget._active_count()


# ── The game's own strip wins ────────────────────────────────────────────────

@pytest.mark.parametrize("pct, expected", [
    (0.0, 0), (0.25, 4), (0.5, 8), (0.75, 12), (1.0, 16),
])
def test_game_percentage_maps_straight_onto_the_strip(pct, expected):
    # No rev band applied: the game's percentage IS the fill, dark at idle and
    # full at the shift point.
    w = _widget()
    assert _lit(w, rpm=11000, max_rpm=15000, rev_lights_percent=pct) == expected


def test_game_percentage_beats_a_disagreeing_rev_fraction():
    """The reported F1 2017 symptom: the game's lights full, the dash half.

    m_max_rpm sits well above where the game put its last LED, so the rev
    fraction at the shift point is only ~0.85 — about half the strip.
    """
    w = _widget()
    half = _lit(w, rpm=12800, max_rpm=15000)                  # no game value
    full = _lit(w, rpm=12800, max_rpm=15000, rev_lights_percent=1.0)
    assert half == 9        # the bug, reproduced: a touch over half the strip
    assert full == 16       # the fix: what the wheel is actually showing
    assert w._flash is True


def test_game_percentage_is_clamped():
    w = _widget()
    assert _lit(w, rev_lights_percent=4.0) == 16
    assert _lit(w, rev_lights_percent=-0.0) == 0


def test_flash_follows_the_games_strip():
    w = _widget()
    w.update(TelemetryData(rpm=0, max_rpm=13000, rev_lights_percent=0.5))
    assert w._flash is False
    w.update(TelemetryData(rpm=0, max_rpm=13000, rev_lights_percent=1.0))
    assert w._flash is True


# ── The rpm/max_rpm fallback is untouched ────────────────────────────────────

def test_no_game_value_falls_back_to_the_rev_fraction():
    # -1.0 is the "not provided" sentinel; every non-F1-2017 source leaves it.
    w = _widget()
    assert _lit(w, rpm=12600, max_rpm=13000) == 15
    assert _lit(w, rpm=12600, max_rpm=13000, rev_lights_percent=-1.0) == 15


@pytest.mark.parametrize("rpm, expected", [
    (8000, 0),       # below rpm_start (0.70) — dark
    (10000, 4),
    (11000, 8),
    (13000, 16),     # at the limiter — full
])
def test_fallback_band_mapping_is_unchanged(rpm, expected):
    assert _lit(_widget(), rpm=rpm, max_rpm=13000) == expected


def test_fallback_flash_threshold_is_unchanged():
    """Flash is tested against the raw rev fraction, not the stretched fill —
    testing the fill would bring the flash on a shade early."""
    w = _widget()
    w.update(TelemetryData(rpm=12609, max_rpm=13000))     # frac 0.9699
    assert w._flash is False
    w.update(TelemetryData(rpm=12610, max_rpm=13000))     # frac 0.9700
    assert w._flash is True


def test_zero_max_rpm_does_not_divide_by_zero():
    w = _widget()
    w.max_rpm = 0
    assert w._rpm_frac() == 0.0
