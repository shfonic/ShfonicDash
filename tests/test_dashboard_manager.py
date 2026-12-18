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


# ── rim layouts ──────────────────────────────────────────────────────────────

import os as _os

from core.dashboard_manager import (_RIM_DIR, _RIM_ENGAGE_S, _configs_for_class,
                                    _resolve_config)


def _name(path):
    """`rim/formula1_raceboard.json` or `formula1_raceboard.json`."""
    rel = _os.path.relpath(path, _os.path.dirname(_RIM_DIR))
    return rel.replace(_os.sep, "/")


def test_with_no_choice_a_car_with_tiles_opens_on_them():
    """Tiles is the default theme (v0.166.0); Cockpit only when chosen."""
    assert _name(_resolve_config("formula1", "qualifying")) == "formula1_qualiboard.json"
    cockpit = {"formula1": {"theme": "Cockpit"}}
    assert _name(_resolve_config("formula1", "race", picks=cockpit)) == \
        "formula1_race.json"
    # A car with no Tiles layouts keeps its own.
    assert _name(_resolve_config("fm", "race")) == "fm_race.json"


def test_rim_resolution_prefers_the_rim_set():
    assert _name(_resolve_config("formula1", "race", rim=True)) == \
        "rim/formula1_raceboard.json"
    assert _name(_resolve_config("formula1", "race")) == "formula1_raceboard.json"


def test_rim_resolution_follows_the_layout_alias():
    """F1 2017 borrows formula1's layouts — and so its rim layouts too."""
    assert _name(_resolve_config("formula1_2017", "race", rim=True)) == \
        "rim/formula1_raceboard.json"


def test_a_class_without_rim_layouts_keeps_its_own():
    """No rim set must never mean a generic one: gt3 keeps gt3_race, and an
    unknown class still reaches default.json from the normal set."""
    assert _name(_resolve_config("gt3", "race", rim=True)) == "gt3_race.json"
    assert (_resolve_config("no_such_class", "race", rim=True)
            == _resolve_config("no_such_class", "race"))


def test_rim_swipe_cycle_is_the_rim_set_when_there_is_one():
    rim = [_name(p) for p in _configs_for_class("formula1", rim=True)]
    assert rim and all(n.startswith("rim/formula1_") for n in rim)
    assert not any(n.startswith("rim/formula1_2026") for n in rim)
    gt3 = [_name(p) for p in _configs_for_class("gt3", rim=True)]
    assert "gt3_race.json" in gt3


def test_every_rim_layout_loads():
    from dashboard.config_dashboard import ConfigDashboard
    files = sorted(f for f in _os.listdir(_RIM_DIR) if f.endswith(".json"))
    assert files
    for f in files:
        ConfigDashboard(_os.path.join(_RIM_DIR, f), 800, 480)


def test_rim_layouts_never_repeat_what_the_rim_shows():
    import json
    on_rim = {"RevArcWidget", "PedalsWidget", "GearWidget", "SpeedWidget",
              "RPMGaugeWidget", "RevSweepWidget"}
    for f in _os.listdir(_RIM_DIR):
        with open(_os.path.join(_RIM_DIR, f)) as fh:
            types = {w["type"] for w in json.load(fh)["widgets"]}
        assert not (types & on_rim), f


def test_rim_layouts_are_up_to_date_with_the_generator():
    import subprocess, sys
    root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, _os.path.join(root, "tools",
                                                      "build_rim_layouts.py"),
                        "--check"], capture_output=True, text=True)
    assert r.returncode == 0, ("configs/rim/ is stale — run "
                               "tools/build_rim_layouts.py\n" + r.stdout)


def _rim_mgr():
    mgr = DashboardManager(800, 480)
    _open_race(mgr)
    assert _name(mgr._current_path) == "formula1_raceboard.json"
    return mgr


def test_rim_engages_only_after_the_dwell():
    mgr = _rim_mgr()
    mgr.set_rim_active(True, now=100.0)
    mgr.set_rim_active(True, now=100.0 + _RIM_ENGAGE_S - 0.1)
    assert not mgr.rim_layouts
    assert _name(mgr._current_path) == "formula1_raceboard.json"
    mgr.set_rim_active(True, now=100.0 + _RIM_ENGAGE_S)
    assert mgr.rim_layouts
    assert _name(mgr._current_path) == "rim/formula1_raceboard.json"


def test_a_flicker_restarts_the_dwell():
    mgr = _rim_mgr()
    mgr.set_rim_active(True, now=0.0)
    mgr.set_rim_active(False, now=2.0)
    mgr.set_rim_active(True, now=2.5)
    mgr.set_rim_active(True, now=2.5 + _RIM_ENGAGE_S - 0.1)
    assert not mgr.rim_layouts


def test_rim_drop_restores_the_full_layout_at_once():
    """The gap is a driver with no speedometer anywhere — no dwell."""
    mgr = _rim_mgr()
    mgr.set_rim_active(True, now=0.0)
    mgr.set_rim_active(True, now=_RIM_ENGAGE_S)
    mgr.set_rim_active(False, now=_RIM_ENGAGE_S + 0.01)
    assert not mgr.rim_layouts
    assert _name(mgr._current_path) == "formula1_raceboard.json"


def test_a_rim_switch_does_not_restart_the_session():
    mgr = _rim_mgr()
    mgr.update(_racing(position=7))
    assert mgr.session.start_position == 7
    mgr.set_rim_active(True, now=0.0)
    mgr.set_rim_active(True, now=_RIM_ENGAGE_S)
    mgr.update(_racing(position=6))
    assert mgr.session.start_position == 7


def test_a_rim_switch_drops_a_swipe_override():
    mgr = _rim_mgr()
    mgr._cycle(1)
    assert mgr._manual_override
    mgr.set_rim_active(True, now=0.0)
    mgr.set_rim_active(True, now=_RIM_ENGAGE_S)
    assert not mgr._manual_override
    assert _name(mgr._current_path) == "rim/formula1_raceboard.json"
    assert all(_name(p).startswith("rim/") for p in mgr._cycle_paths)


def test_a_forced_config_ignores_the_rim():
    forced = _resolve_config("gt3", "race")
    mgr = DashboardManager(800, 480, force_config=forced)
    mgr.update(_racing())
    mgr.set_rim_active(True, now=0.0)
    mgr.set_rim_active(True, now=_RIM_ENGAGE_S)
    assert mgr._current_path == forced


def test_rim_state_before_any_telemetry_applies_on_the_first_frame():
    """A rim already live when the session starts: the first resolved layout
    is the rim one, not the full one followed by a swap."""
    mgr = DashboardManager(800, 480)
    mgr.set_rim_active(True, now=0.0)
    mgr.set_rim_active(True, now=_RIM_ENGAGE_S)
    mgr.update(_racing())
    assert _name(mgr._current_path) == "rim/formula1_raceboard.json"


# ── shift lights ─────────────────────────────────────────────────────────────

def _widget_types(mgr):
    return {type(w).__name__ for w in mgr._current_dashboard._widgets}


def test_shift_lights_can_be_switched_off():
    on = DashboardManager(800, 480)
    on.update(_racing())
    assert "ShiftLightsWidget" in _widget_types(on)

    off = DashboardManager(800, 480, show_shift_lights=False)
    off.update(_racing())
    types = _widget_types(off)
    assert "ShiftLightsWidget" not in types
    assert "GearTileWidget" in types       # everything else still there


def test_every_class_a_game_sends_has_a_layout_for_every_session():
    # FM gained hotlap/qualifying (v0.146.0) with only race + practice
    # layouts, and with no default.json the screen sat on "Waiting for
    # telemetry" over a live feed. A missing session borrows a sibling's.
    from core.dashboard_manager import _resolve_config
    from core.dashboard_prefs import GAMES
    missing = [(cls, st) for g in GAMES.values() for cls, _ in g["classes"]
               for st in ("race", "practice", "qualifying", "hotlap")
               for rim in (False, True)
               if _resolve_config(cls, st, rim, {}) is None]
    assert missing == []
