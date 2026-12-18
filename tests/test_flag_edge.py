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
from dashboard.widgets.flag import (BANNER_H, EDGE_CORE, EDGE_FADE,
                                    draw_flag_edge, edge_level)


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


# ── green is an event, not a state ───────────────────────────────────────────

def _alert():
    from dashboard.widgets.flag import FlagAlert
    return FlagAlert()


def test_a_permanently_green_track_is_never_lit():
    """F1 reports its per-car FIA flag as green for the whole time nothing is
    wrong, so a ring driven off the raw field would be lit almost permanently
    and would stop meaning anything."""
    alert = _alert()
    assert [alert.update("green", "", t) for t in range(0, 30000, 1000)] == \
        [""] * 30


def test_the_green_flag_is_waved_when_a_restriction_lifts():
    from dashboard.widgets.flag import GREEN_HOLD_MS
    alert = _alert()
    assert alert.update("yellow", "", 0) == "yellow"
    assert alert.update("green", "", 1000) == "green"
    assert alert.update("green", "", 1000 + GREEN_HOLD_MS - 1) == "green"
    assert alert.update("green", "", 1000 + GREEN_HOLD_MS) == ""
    # …and it does not come back on its own.
    assert alert.update("green", "", 60000) == ""


def test_the_safety_car_coming_in_also_waves_it():
    alert = _alert()
    assert alert.update("yellow", "sc", 0) == "sc"
    assert alert.update("green", "", 500) == "green"


@pytest.mark.parametrize("flag", ["blue", "chequered"])
def test_information_flags_lifting_wave_nothing(flag):
    """Only the flags that forbid racing arm it — their clearance is the news.
    Blue and chequered lift into nothing worth announcing."""
    alert = _alert()
    assert alert.update(flag, "", 0) == flag
    assert alert.update("green", "", 500) == ""


def test_a_restriction_returning_cancels_the_green():
    alert = _alert()
    alert.update("yellow", "", 0)
    assert alert.update("green", "", 100) == "green"
    assert alert.update("yellow", "", 200) == "yellow"   # yellow again
    assert alert.update("yellow", "", 5000) == "yellow"  # not the stale green


def test_green_gets_the_glow_but_no_banner():
    from dashboard.widgets import design_system as DS
    # Off-centre, clear of both the side frame and the banner's centred text.
    mid_band = (120, 480 - BANNER_H // 2)

    surf = _blank()
    assert draw_flag_edge(surf, "green", ticks_ms=0) is True
    assert _edge_is_lit(surf)
    # Only the frame's falloff reaches that row — not a solid plate of colour.
    assert surf.get_at(mid_band)[:3] != tuple(DS.GREEN)

    # …whereas a flag that does get a banner paints it solid there.
    banner = _blank()
    draw_flag_edge(banner, "red", ticks_ms=0)
    assert banner.get_at(mid_band)[:3] == tuple(DS.RED)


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

def test_the_frame_has_a_solid_core_then_fades_inward():
    """A pure gradient peaking at one outermost row read as a soft vignette
    rather than an alert — the frame has to actually be a frame."""
    surf = _blank()
    draw_flag_edge(surf, "red", ticks_ms=0)
    core = surf.get_at((EDGE_CORE // 2, 240))[0]
    mid  = surf.get_at((EDGE_CORE + EDGE_FADE // 2, 240))[0]
    assert core == 255                     # solid, not a wash
    assert core > mid > 0                  # then a falloff
    # …and it is gone by the time it reaches the content.
    assert surf.get_at((EDGE_CORE + EDGE_FADE, 240))[:3] == (0, 0, 0)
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


# ── the banner ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("flag,label", [
    ("yellow", "YELLOW"), ("red", "RED FLAG"),
    ("sc", "SAFETY CAR"), ("vsc", "VIRTUAL SC"),
])
def test_instructions_get_the_word_across_the_top(flag, label):
    """These four are instructions — slow down, no overtaking, hold a delta,
    stop — and an instruction deserves to be read, not decoded from a
    colour."""
    surf = _blank()
    draw_flag_edge(surf, flag, ticks_ms=0)
    band = [surf.get_at((x, BANNER_H // 2))[:3] for x in range(0, 800, 4)]
    assert len(set(band)) > 1          # colour + text, not a plain fill
    assert surf.get_at((400, 4))[:3] != (0, 0, 0)


@pytest.mark.parametrize("flag", ["blue", "chequered"])
def test_information_keeps_to_the_frame(flag):
    """Blue ("a faster car is lapping you") and chequered do not ask for an
    action, so they do not take the top of the screen."""
    surf = _blank()
    draw_flag_edge(surf, flag, ticks_ms=0)
    assert surf.get_at((400, BANNER_H - 4))[:3] == (0, 0, 0)
    assert surf.get_at((400, 2))[:3] != (0, 0, 0)      # frame is still there


def test_the_banner_text_is_readable_on_its_own_colour():
    """Amber is light and red is dark, so one fixed text colour is unreadable
    on one of them."""
    from dashboard.widgets.flag import _text_on
    assert _text_on((255, 179, 0))[0] < 60      # near-black on amber
    assert _text_on((255, 59, 48))[0] > 200     # white on red


# ------------------------------------------- the rim mirrors the same flag

def test_the_manager_publishes_the_flag_it_drew():
    """The rim shows the flag the cockpit screen is showing, by reading the
    verdict rather than asking for a second one.

    `FlagAlert.update()` is a state machine that owns the "green is waved,
    not held" timer. A second caller would advance it twice a frame, so the
    wheel and the screen would disagree about when racing resumed and the
    green hold would be half as long as it looks.
    """
    import pygame
    from core.dashboard_manager import DashboardManager

    m = DashboardManager.__new__(DashboardManager)       # no config loading
    calls = []

    class _Spy:
        def update(self, flag, sc, ticks):
            calls.append((flag, sc))
            return "yellow"

    m._flag_alert = _Spy()
    m._flag, m._safety_car, m._flag_now = "yellow", "", ""

    # Stand in for the one line of render() that settles it.
    m._flag_now = m._flag_alert.update(m._flag, m._safety_car, 0)

    assert m.active_flag == "yellow"
    m.active_flag, m.active_flag        # reading is free
    assert len(calls) == 1, "active_flag must not advance the state machine"



# ── SC / VSC takeover ────────────────────────────────────────────────────────

from dashboard.widgets import design_system as DS
from dashboard.widgets.sc_overlay import (FOOT_H, TOP_H, draw_sc_overlay,
                                          race_cells, sc_delta_reading)


@pytest.mark.parametrize("delta,text,within", [
    (1.26, "+1.3", True),
    (0.0, "+0.0", True),
    (-0.04, "+0.0", True),     # shows 0.0, so it must not read red
    (-0.06, "-0.1", False),
    (-1.5, "-1.5", False),
])
def test_sc_delta_reading(delta, text, within):
    value, word, ok = sc_delta_reading(delta)
    assert value == text
    assert ok is within
    assert word == ("IN DELTA" if within else "TOO FAST")


def test_race_cells_say_unknown_rather_than_zero():
    cells = dict(race_cells(0, 0, 0, 0, 0.0, 0.0))
    assert cells["POSITION"] == "--"
    assert cells["LAP"] == "--"
    assert cells["GAP AHEAD"] == "--"


def test_race_cells_known_values():
    cells = dict(race_cells(5, 20, 12, 30, 1.234, 80.0))
    assert cells["POSITION"] == "P5/20"
    assert cells["LAP"] == "12/30"
    assert cells["GAP AHEAD"] == "+1.2"
    assert dict(race_cells(1, 20, 12, 30, 0.0, 80.0))["GAP AHEAD"] == "LEADER"


def _colour_present(surf, rect, pred):
    return any(pred(surf.get_at((x, y))[:3])
               for x in range(rect[0], rect[0] + rect[2], 3)
               for y in range(rect[1], rect[1] + rect[3], 3))


_RED = lambda px: px[0] > 200 and px[1] < 120 and px[2] < 120
_GREEN = lambda px: px[1] > 180 and px[0] < 120


def test_too_fast_reads_red_and_within_reads_green():
    cells = race_cells(5, 20, 12, 30, 1.0, 80.0)
    slow, fast = _blank(), _blank()
    draw_sc_overlay(slow, "sc", 1.2, "deployed", cells)
    draw_sc_overlay(fast, "sc", -0.9, "deployed", cells)
    delta_area = (180, TOP_H + 12, 340, 300)
    assert _colour_present(slow, delta_area, _GREEN)
    assert not _colour_present(slow, delta_area, _RED)
    assert _colour_present(fast, delta_area, _RED)


def test_the_ending_warning_lights_the_foot_green():
    surf = _blank()
    draw_sc_overlay(surf, "vsc", 1.0, "ending", [], ticks_ms=0)
    assert _GREEN(surf.get_at((10, 480 - FOOT_H // 2))[:3])
    calm = _blank()
    draw_sc_overlay(calm, "vsc", 1.0, "deployed", [], ticks_ms=0)
    assert not _GREEN(calm.get_at((10, 480 - FOOT_H // 2))[:3])


def test_only_sc_and_vsc_take_over():
    assert not draw_sc_overlay(_blank(), "yellow", 1.0, "deployed", [])


def _sc_manager(**kw):
    mgr = DashboardManager(800, 480)
    mgr.update(TelemetryData(session_type="race", car_class="formula1",
                             position=5, total_cars=20, lap_number=12,
                             **kw))
    return mgr


def test_the_manager_takes_over_under_a_safety_car():
    mgr = _sc_manager(safety_car="vsc", safety_car_delta=-0.9,
                      safety_car_phase="deployed")
    assert mgr.sc_takeover
    surf = _blank()
    mgr.render(surf)
    assert _colour_present(surf, (180, TOP_H + 12, 340, 300), _RED)
    # The amber top band is the overlay's own; the flag banner is off, so the
    # bottom belongs to the overlay's message rather than "VIRTUAL SC".
    assert surf.get_at((400, TOP_H // 2))[:3] != (0, 0, 0)


@pytest.mark.parametrize("kw", [
    dict(safety_car="sc", safety_car_phase="formation"),
    dict(safety_car="sc", game_paused=True),
    dict(flag="yellow"),
])
def test_no_takeover_for_formation_pause_or_a_plain_flag(kw):
    assert not _sc_manager(**kw).sc_takeover


def test_flag_edge_can_drop_its_banner():
    surf = _blank()
    draw_flag_edge(surf, "sc", ticks_ms=0, banner=False)
    assert surf.get_at((400, 480 - BANNER_H + 2))[:3] == (0, 0, 0)


def test_mock_safety_car_cycles_and_warns_before_it_ends():
    from telemetry.mock import mock_safety_car
    assert mock_safety_car("sc", 2.0) == ("", None, "")
    deltas = [mock_safety_car("sc", 10.0 + t / 2)[1] for t in range(0, 24)]
    assert max(deltas) > 0 and min(deltas) < 0
    assert mock_safety_car("sc", 15.0)[2] == "deployed"
    assert mock_safety_car("sc", 45.0)[2] == "ending"


def _gear_panel_drawn(mgr):
    surf = _blank()
    mgr.render(surf)
    # x=174 is the gap between the gear and delta panels when the gear is
    # drawn, and inside the (wider) delta panel when it is not.
    return surf.get_at((174, 380))[:3] == tuple(DS.BG)


def test_gear_shows_unless_the_rim_has_it():
    mgr = _sc_manager(safety_car="sc", safety_car_delta=1.0, gear="4")
    assert _gear_panel_drawn(mgr)
    mgr._rim_layouts = True
    assert not _gear_panel_drawn(mgr)
