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
    pygame.init()
    yield
    pygame.quit()


def test_results_banner_renders():
    surface = pygame.Surface((800, 480))
    before = surface.copy()
    mgr = DashboardManager(800, 480)

    mgr.update(TelemetryData(session_type="race", finish_status="finished"))
    assert mgr._results_state == "pending"
    mgr._render_results_banner(surface)   # must not raise, must draw something
    assert surface.get_at((400, 5)) != before.get_at((400, 5))

    mgr.update(TelemetryData(session_type="race", finish_status="finished",
                             classification_received=True))
    assert mgr._results_state == "saved"
    mgr._render_results_banner(surface)

    # Back on track (race restart) — banner gone
    mgr.update(TelemetryData(session_type="race", finish_status=""))
    assert mgr._results_state is None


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
