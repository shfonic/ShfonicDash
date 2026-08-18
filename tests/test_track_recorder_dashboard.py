"""The recorder dashboard stands in for DashboardManager while recording.

App.run reads attributes off `manager` unconditionally, so anything the manager
grows must be answered by the stand-in or record mode crashes on the first
frame (as `results_state` did in v0.112.4). Rather than list the surface by
hand — which is what drifted — scan the loop for what it actually reads.
"""

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

from core.dashboard_manager import DashboardManager          # noqa: E402
from dashboard.track_recorder_dashboard import TrackRecorderDashboard  # noqa: E402

_APP_PY = os.path.join(os.path.dirname(__file__), "..", "src", "core", "app.py")


def _manager_attrs() -> set:
    """Every `manager.<attr>` App.run touches."""
    src = open(_APP_PY).read()
    return set(re.findall(r"\bmanager\.(\w+)", src))


def test_scan_finds_the_surface():
    attrs = _manager_attrs()
    # Sanity: the scan is looking at the right file.
    assert {"update", "render", "results_state"} <= attrs


def test_recorder_dashboard_answers_every_manager_attribute():
    dash = TrackRecorderDashboard(800, 480)
    missing = sorted(a for a in _manager_attrs() if not hasattr(dash, a))
    assert not missing, (
        "TrackRecorderDashboard is missing part of the DashboardManager "
        "surface App.run reads: %s" % ", ".join(missing))


def test_stand_in_values_read_as_an_undriven_session():
    dash = TrackRecorderDashboard(800, 480)
    assert dash.results_state is None
    assert dash.session.top_speed == 0.0
    assert dash.session.laps == []


def test_manager_still_has_those_attributes():
    """If the manager drops one, the stand-in scan above stops guarding it."""
    for attr in ("session", "results_state"):
        assert hasattr(DashboardManager, attr)
