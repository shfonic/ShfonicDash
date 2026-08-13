"""Race-end results banner state — warns until the final classification
packet (sent only at the official results screen) has been received."""
import pygame
import pytest

from core.dashboard_manager import DashboardManager, _results_state
from core.telemetry_model import TelemetryData


@pytest.mark.parametrize("session_type, finish_status, classified, expected", [
    ("race",       "",         False, None),        # still racing
    ("race",       "finished", False, "pending"),   # crossed the line, packet not yet in
    ("race",       "finished", True,  "saved"),
    ("race",       "dnf",      False, "pending"),   # DNF results also come with the packet
    ("race",       "retired",  True,  "saved"),
    ("qualifying", "finished", False, None),        # races only
    ("hotlap",     "",         False, None),
])
def test_results_state(session_type, finish_status, classified, expected):
    data = TelemetryData(session_type=session_type, finish_status=finish_status,
                         classification_received=classified)
    assert _results_state(data) == expected


@pytest.fixture(autouse=True)
def _pygame():
    # Cached Font objects die with pygame.quit(); reusing one after the next
    # init segfaults the interpreter (fonts.clear_cache exists for this).
    from dashboard.widgets import fonts
    pygame.init()
    fonts.clear_cache()
    yield
    pygame.quit()
    fonts.clear_cache()


def test_results_banner_renders():
    surface = pygame.Surface((800, 480))
    before = surface.copy()
    mgr = DashboardManager(800, 480)

    mgr.update(TelemetryData(session_type="race", finish_status="finished",
                             classification_received=True))
    assert mgr.results_state == "saved"
    mgr._render_results_banner(surface)   # must not raise, must draw something
    assert surface.get_at((400, 5)) != before.get_at((400, 5))

    # Back on track (race restart) — banner gone
    mgr.update(TelemetryData(session_type="race", finish_status=""))
    assert mgr.results_state is None


# ── the classification hold ──────────────────────────────────────────────────

def test_the_wait_replaces_the_dashboard_rather_than_annotating_it(monkeypatch):
    """Pending is a screen, not a banner. Nothing else may draw over it —
    including the pause overlay, since the game's own results screen reads as
    paused and "PAUSED" is not news once the race is over."""
    mgr = DashboardManager(800, 480)
    drawn = []
    for name in ("_render_pause_overlay", "_render_results_banner",
                 "_render_waiting", "_render_error_banner"):
        monkeypatch.setattr(mgr, name, lambda s, n=name: drawn.append(n))

    mgr.update(TelemetryData(session_type="race", finish_status="finished",
                             game_paused=True))
    assert mgr.results_state == "pending"
    mgr.render(pygame.Surface((800, 480)))
    assert drawn == []


def _racing(**kwargs):
    """A race frame. car_class matters: without one that resolves a config,
    _auto_switch resets SessionHistory on every single frame."""
    return TelemetryData(session_type="race", car_class="formula1", **kwargs)


def _open_race(mgr):
    """Feed the frame that opens the session. update() runs SessionHistory
    before _auto_switch, so the frame a session starts on is accumulated and
    then reset away — harmless live (position is 0 until the participant data
    lands, which is why start_position takes the first *non-zero* one) but a
    test that squeezes a race into two frames loses the first."""
    mgr.update(_racing())


def test_the_wait_reports_the_move_not_just_the_place():
    """The screen leads with the result, and the result is a *move* — the grid
    slot is gone from the snapshot by the finish, so it comes from
    SessionHistory, which accumulated it at the start of the race."""
    mgr = DashboardManager(800, 480)
    _open_race(mgr)
    mgr.update(_racing(position=7, total_cars=20))
    mgr.update(_racing(position=4, total_cars=20, finish_status="finished"))

    assert mgr._session.start_position == 7
    assert mgr._session.position_at_finish == 4
    mgr.render(pygame.Surface((800, 480)))   # must not raise


def test_the_finishing_place_is_held_against_later_frames():
    """Cars still circulating keep the live position field moving; what the
    driver did is where they were when the result was decided."""
    mgr = DashboardManager(800, 480)
    _open_race(mgr)
    mgr.update(_racing(position=4, finish_status="finished"))
    mgr.update(_racing(position=9, finish_status="finished"))
    assert mgr._session.position_at_finish == 4


@pytest.mark.parametrize("status", ["finished", "dnf", "dsq", "retired",
                                    "not_classified", "some_new_status"])
def test_the_wait_renders_for_every_finish_status(status):
    """Every result reaches this screen, including ones with no headline of
    their own — an unmapped status must fall back, not blank the title. Only
    "finished" gets a position; the rest must still say something."""
    surface = pygame.Surface((800, 480))
    surface.fill((255, 0, 255))
    mgr = DashboardManager(800, 480)
    mgr.update(_racing(position=4, total_cars=20, finish_status=status))
    mgr.render(surface)

    assert surface.get_at((0, 0))[:3] != (255, 0, 255)      # background painted
    # The result band (headline or position) carries ink, not just background.
    bg  = surface.get_at((0, 0))[:3]
    ink = sum(1 for y in range(70, 250) for x in range(100, 700, 3)
              if surface.get_at((x, y))[:3] != bg)
    assert ink > 100


# ── swipe cycle ──────────────────────────────────────────────────────────────

def test_swipe_cycle_includes_alternate_views():
    """Alternate views are never auto-selected, so swiping is the only way to
    reach them — a session-name whitelist silently hid every one."""
    import os
    from core.dashboard_manager import _configs_for_class

    names = [os.path.basename(p) for p in _configs_for_class("gt3")]
    assert "gt3_endurance.json" in names
    assert "gt3_race.json" in names

    names = [os.path.basename(p) for p in _configs_for_class("formula1")]
    assert "formula1_overview.json" in names


def test_swipe_cycle_excludes_sub_namespaced_classes():
    """formula1_2026 is its own car class; its configs share the formula1_
    prefix but must never appear in formula1's cycle."""
    import os
    from core.dashboard_manager import _configs_for_class

    names = [os.path.basename(p) for p in _configs_for_class("formula1")]
    assert not any(n.startswith("formula1_2026") for n in names)

    names = [os.path.basename(p) for p in _configs_for_class("formula1_2026")]
    assert "formula1_2026_race.json" in names
