"""Per-game dashboard picks: storage, and how they steer resolution."""
import os

import pytest

from core import dashboard_prefs as prefs
from core.dashboard_manager import DashboardManager, _RIM_DIR, _resolve_config
from core.telemetry_model import TelemetryData


def _name(path):
    rel = os.path.relpath(path, os.path.dirname(_RIM_DIR))
    return rel.replace(os.sep, "/")


def test_set_and_clear_a_theme_and_race_view_without_saving():
    cfg = {}
    prefs.set_theme(cfg, "formula1", "Tiles", save=False)
    prefs.set_race_view(cfg, "formula1", "formula1_raceboard", save=False)
    assert cfg["dashboards"] == {"formula1": {"theme": "Tiles",
                                              "race_view": "formula1_raceboard"}}
    prefs.set_theme(cfg, "formula1", None, save=False)
    prefs.set_race_view(cfg, "formula1", None, save=False)
    assert "dashboards" not in cfg      # an empty block is removed entirely


@pytest.mark.parametrize("session,expected", [
    ("race", "formula1_raceboard.json"),
    ("qualifying", "formula1_qualiboard.json"),
    ("practice", "formula1_hotlapboard.json"),
    ("hotlap", "formula1_hotlapboard.json"),
])
def test_a_theme_gives_each_session_its_own_layout(session, expected):
    picks = {"formula1": {"theme": "Tiles"}}
    assert _name(_resolve_config("formula1", session, picks=picks)) == expected


def test_a_theme_follows_onto_the_rim():
    picks = {"formula1": {"theme": "Tiles"}}
    assert _name(_resolve_config("formula1", "qualifying", rim=True, picks=picks)) \
        == "rim/formula1_qualiboard.json"


def test_the_race_view_applies_only_to_races_in_its_own_theme():
    picks = {"formula1": {"theme": "Cockpit", "race_view": "formula1_spotter"}}
    assert _name(_resolve_config("formula1", "race", picks=picks)) == \
        "formula1_spotter.json"
    assert _name(_resolve_config("formula1", "qualifying", picks=picks)) == \
        "formula1_qualifying.json"
    # The spotter view has no rim version: the theme's rim race layout.
    assert _name(_resolve_config("formula1", "race", rim=True, picks=picks)) == \
        "rim/formula1_race.json"
    # Another family's race view never strands a race off-theme.
    picks = {"formula1": {"theme": "Tiles", "race_view": "formula1_spotter"}}
    assert _name(_resolve_config("formula1", "race", picks=picks)) == \
        "formula1_raceboard.json"


def test_a_stale_choice_falls_through_silently():
    # A theme with no layouts: the automatic choice (the default theme).
    for picks in ({"formula1": {"theme": "Neon"}},
                  {"formula1": {"race_view": "formula1_renamed_long_ago"}}):
        assert _name(_resolve_config("formula1", "race", picks=picks)) == \
            "formula1_raceboard.json"


def test_old_per_session_picks_read_as_a_theme():
    old = {"formula1": {"race": "formula1_raceboard", "rim:race": "formula1_race"}}
    assert prefs.entry(old, "formula1") == {"theme": "Tiles",
                                            "race_view": "formula1_raceboard"}
    assert _name(_resolve_config("formula1", "hotlap", picks=old)) == \
        "formula1_hotlapboard.json"


def test_the_manager_opens_a_session_on_the_theme():
    import pygame
    from dashboard.widgets import fonts
    pygame.init(); fonts.clear_cache()
    try:
        mgr = DashboardManager(800, 480, layout_picks={
            "formula1": {"theme": "Tiles"}})
        mgr.update(TelemetryData(session_type="qualifying", car_class="formula1"))
        assert _name(mgr._current_path) == "formula1_qualiboard.json"
        # ...and the swipe cycle still holds every layout, positioned on it.
        assert mgr._cycle_paths[mgr._cycle_index] == mgr._current_path
        assert len(mgr._cycle_paths) > 1
    finally:
        pygame.quit(); fonts.clear_cache()


def test_every_theme_has_a_layout_for_every_session_its_games_report():
    """Picking a theme must never leave a session on a sibling's screen
    when a layout made for it exists elsewhere, nor on nothing at all."""
    for game, spec in prefs.GAMES.items():
        for cls, _ in spec["classes"]:
            for theme in prefs.themes(cls):
                if len(prefs.themes(cls)) < 2:
                    continue
                for session in spec["sessions"]:
                    assert prefs.theme_path({}, cls, session, theme=theme), \
                        (game, cls, theme, session)


def test_every_listed_class_exists_somewhere_for_its_game():
    """A class in prefs.GAMES with no layouts would be a dead section — the
    browser drops those, but the table should not carry one by accident."""
    from core.dashboards_browser import options
    for game, spec in prefs.GAMES.items():
        for car_class, _ in spec["classes"]:
            assert options(car_class, rim=False), (game, car_class)


def test_browser_rows_offer_a_theme_and_race_view_only_where_there_is_a_choice():
    from core.dashboards_browser import build_rows
    f1 = build_rows("f1_25", {})
    sections = [item for kind, item in f1 if kind == "section"]
    assert sections[:3] == ["F1", "F1 2026 CARS", "F2"]
    # The default theme (Tiles) has one race board: no race view to choose.
    f1_rows = [i["kind"] for k, i in f1 if k == "row" and i["car_class"] == "formula1"]
    assert f1_rows == ["theme"]
    cockpit = build_rows("f1_25", {"dashboards": {"formula1": {"theme": "Cockpit"}}})
    assert [i["kind"] for k, i in cockpit
            if k == "row" and i["car_class"] == "formula1"] == ["theme", "race_view"]
    # F2's Cockpit theme has one race screen: nothing to choose there.
    f2 = [i["kind"] for k, i in f1 if k == "row" and i["car_class"] == "f2"]
    assert f2 == ["theme"]
    # Cockpit for F2 brings no race view either (one race layout).
    f2_cockpit = [i["kind"] for k, i in build_rows(
        "f1_25", {"dashboards": {"f2": {"theme": "Cockpit"}}})
        if k == "row" and i["car_class"] == "f2"]
    assert f2_cockpit == ["theme"]
    # GT3 on PC2: one theme, two race screens (Race, Endurance).
    gt3 = [i["kind"] for k, i in build_rows("pcars2", {})
           if k == "row" and i["car_class"] == "gt3"]
    assert gt3 == ["race_view"]
    assert build_rows("no_such_game") == []


def test_layout_names_drop_the_rim_suffix():
    path = os.path.join(_RIM_DIR, "formula1_race.json")
    assert "Rim" not in prefs.layout_name(path)


# ── Names, descriptions and previews (the picker's cards) ─────────────────

def _pickable():
    """Every layout the DASHBOARDS screen can offer, both columns."""
    from core.dashboard_manager import _scan_class, _CONFIGS_DIR
    out = set()
    for game in prefs.GAMES.values():
        for cls, _ in game["classes"]:
            out |= set(_scan_class(cls, _CONFIGS_DIR)) | set(_scan_class(cls, _RIM_DIR))
    return sorted(out)


def test_every_pickable_layout_says_what_it_is():
    for path in _pickable():
        assert prefs.layout_description(path), f"{_name(path)} has no description"


def test_every_pickable_layout_has_a_preview():
    missing = [_name(p) for p in _pickable() if not os.path.isfile(prefs.preview_path(p))]
    assert not missing, ("no preview — run take_screenshots.py: " + ", ".join(missing))


def test_names_split_into_family_and_title():
    from core.dashboard_manager import _CONFIGS_DIR
    board = os.path.join(_CONFIGS_DIR, "formula1_qualiboard.json")
    assert (prefs.layout_family(board), prefs.layout_title(board)) == (
        "Tiles", "Qualifying (standings)")
    classic = os.path.join(_CONFIGS_DIR, "classic_default.json")
    assert (prefs.layout_family(classic), prefs.layout_title(classic)) == ("", "Classic")


def test_the_two_f1_families_carry_their_names():
    from core.dashboards_browser import options
    fams = {prefs.layout_family(p) for p in options("formula1", False)}
    assert fams == {"Cockpit", "Tiles"}


def test_rim_layouts_get_their_own_previews(tmp_path):
    path = os.path.join(_RIM_DIR, "formula1_race.json")
    assert os.sep + "rim" + os.sep in prefs.preview_path(path)


# ── The picker grid ───────────────────────────────────────────────────────

@pytest.fixture
def _browser():
    import pygame
    from dashboard.widgets import fonts
    pygame.init()
    screen = pygame.display.set_mode((800, 480))
    fonts.clear_cache()      # fonts cached before another test's quit() are dead
    from core.dashboards_browser import DashboardsBrowser
    cfg = {}
    b = DashboardsBrowser(screen, cfg, [{"id": "f1_25", "name": "F1 25", "color": None}],
                          start_game="f1_25")
    b._load()
    row = next(i for k, i in b._rows if k == "row" and i["car_class"] == "formula1"
               and i["kind"] == "theme")
    yield b, cfg, row
    pygame.quit()


def test_tapping_a_theme_card_chooses_that_theme(_browser, monkeypatch):
    from core import config_store
    monkeypatch.setattr(config_store, "save", lambda c: None)
    b, cfg, row = _browser
    b._open_picker(row)
    kind, value, rect = next(item for item in b._picker_layout()
                             if item[1] == "Tiles")
    b._on_picker_tap(rect.center)
    assert cfg["dashboards"]["formula1"]["theme"] == "Tiles"
    assert b._picker is None


def test_tapping_a_race_view_after_scrolling(_browser, monkeypatch):
    from core import config_store
    monkeypatch.setattr(config_store, "save", lambda c: None)
    b, cfg, _ = _browser
    prefs.set_theme(cfg, "formula1", "Cockpit", save=False)
    b._load()
    row = next(i for k, i in b._rows if k == "row" and i["car_class"] == "formula1"
               and i["kind"] == "race_view")
    b._open_picker(row)
    b._pick_pane.offset = 300
    b._pick_pane._clamp()
    off = b._pick_pane.offset
    kind, path, rect = next(item for item in b._picker_layout()
                            if item[1] is not None and item[2].y - off > b.PICK_TOP)
    b._on_picker_tap(rect.move(0, -off).center)
    assert cfg["dashboards"]["formula1"]["race_view"] == prefs.stem(path)


def test_picker_draws_every_card_without_error(_browser):
    b, _cfg, _row = _browser
    for _, row in [r for r in b._rows if r[0] == "row"]:
        b._open_picker(row)
        for offset in (0, 10_000):
            b._pick_pane.offset = offset
            b._pick_pane._clamp()
            b._draw_picker()
    b._picker = None
    b._draw()


def test_description_wraps_to_two_lines_and_ellipsizes():
    import pygame
    from dashboard.widgets import fonts
    pygame.init()
    fonts.clear_cache()
    from core.dashboards_browser import _wrap
    f = fonts.load_ui(12)
    lines = _wrap(f, "word " * 60, 200, 2)
    assert len(lines) == 2 and lines[-1].endswith("…")
    assert _wrap(f, "short", 200, 2) == ["short"]
