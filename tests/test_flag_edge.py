"""The full-screen flag alert.

A flag is the one thing on the dashboard that must be noticed *without* being
looked at, and the 148x28 corner chip it replaces was the wrong shape for that
job. These tests pin the three properties that make the edge ring work: it
fires for the flags that matter, it stays dark for the "normal" ones, and the
urgent ones pulse.
"""
import pygame
import pytest

from core.dashboard_manager import DashboardManager
from core.telemetry_model import TelemetryData
from dashboard.widgets.flag import (EDGE_DEPTH, draw_flag_edge, edge_level)


@pytest.fixture(autouse=True)
def _pygame():
    from dashboard.widgets import fonts
    pygame.init()
    fonts.clear_cache()
    yield
    pygame.quit()
    fonts.clear_cache()


def _blank():
    surf = pygame.Surface((800, 480))
    surf.fill((0, 0, 0))
    return surf


def _edge_is_lit(surf) -> bool:
    return surf.get_at((0, 240))[:3] != (0, 0, 0)


# ── which flags ring the screen ──────────────────────────────────────────────

@pytest.mark.parametrize("flag", ["yellow", "red", "blue", "chequered"])
def test_a_flag_rings_the_screen(flag):
    surf = _blank()
    assert draw_flag_edge(surf, flag, ticks_ms=0) is True
    assert _edge_is_lit(surf)


def test_no_flag_draws_nothing():
    surf = _blank()
    assert draw_flag_edge(surf, "", ticks_ms=0) is False
    assert not _edge_is_lit(surf)


def test_green_is_deliberately_not_an_alert():
    """F1's per-car FIA flag reports green for the normal state, so a green
    ring would be lit almost continuously and stop meaning anything."""
    surf = _blank()
    assert draw_flag_edge(surf, "green", ticks_ms=0) is False
    assert not _edge_is_lit(surf)


def test_an_unknown_flag_is_ignored_rather_than_crashing():
    surf = _blank()
    assert draw_flag_edge(surf, "some_new_flag_code", ticks_ms=0) is False


def test_safety_car_outranks_the_flag():
    """A yellow is shown alongside an SC; the SC is the more specific
    instruction, so it is the one that pulses at the SC rate."""
    assert edge_level("sc", 0) == edge_level("sc", 0)
    lit = _blank()
    draw_flag_edge(lit, "yellow", safety_car="sc", ticks_ms=312)
    yellow_only = _blank()
    draw_flag_edge(yellow_only, "yellow", ticks_ms=312)
    # Same hue (both amber), different pulse depth → different brightness.
    assert lit.get_at((0, 240)) != yellow_only.get_at((0, 240))


# ── the ring itself ──────────────────────────────────────────────────────────

def test_the_ring_fades_inward_and_leaves_the_middle_alone():
    surf = _blank()
    draw_flag_edge(surf, "red", ticks_ms=0)
    outer = surf.get_at((0, 240))[0]
    mid   = surf.get_at((EDGE_DEPTH // 2, 240))[0]
    assert outer > mid > 0
    # …and it has faded out entirely by the time it reaches the content.
    assert surf.get_at((EDGE_DEPTH, 240))[:3] == (0, 0, 0)
    assert surf.get_at((400, 240))[:3] == (0, 0, 0)   # dashboard untouched


def test_all_four_edges_are_lit():
    surf = _blank()
    draw_flag_edge(surf, "red", ticks_ms=0)
    for point in ((0, 240), (799, 240), (400, 0), (400, 479)):
        assert surf.get_at(point)[:3] != (0, 0, 0), point


# ── the pulse ────────────────────────────────────────────────────────────────

def test_urgent_flags_pulse_and_informational_ones_hold_still():
    """A pulse costs attention, so it is spent only on the flags that demand
    an action right now."""
    for flag in ("red", "yellow", "sc", "vsc"):
        levels = {edge_level(flag, t) for t in range(0, 700, 60)}
        assert len(levels) > 1, flag
    for flag in ("blue", "chequered"):
        assert {edge_level(flag, t) for t in range(0, 700, 60)} == {1.0}


def test_the_pulse_never_goes_dark():
    """It rides a sine between full and a floor rather than blinking off — a
    ring that vanishes is a ring you can miss between glances."""
    for flag in ("red", "yellow", "sc", "vsc"):
        for t in range(0, 1300, 25):
            assert 0.2 <= edge_level(flag, t) <= 1.0


def test_red_pulses_deepest():
    reds = [edge_level("red", t) for t in range(0, 700, 10)]
    yellows = [edge_level("yellow", t) for t in range(0, 700, 10)]
    assert min(reds) < min(yellows)


# ── wired into every dashboard ───────────────────────────────────────────────

def test_the_manager_rings_the_screen_for_any_layout():
    """Drawn over the finished dashboard rather than as a widget, so every
    config and every game gets it without a JSON change."""
    mgr = DashboardManager(800, 480)
    mgr.update(TelemetryData(session_type="race", car_class="formula1",
                             flag="red"))
    surf = _blank()
    mgr.render(surf)
    assert surf.get_at((0, 240))[:3] != (0, 0, 0)


def test_no_ring_when_the_track_is_clear():
    mgr = DashboardManager(800, 480)
    mgr.update(TelemetryData(session_type="race", car_class="formula1",
                             flag="green"))
    before = _blank()
    surf = _blank()
    mgr.render(surf)
    assert surf.get_at((0, 479))[:3] == before.get_at((0, 479))[:3]
