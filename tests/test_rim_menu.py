"""The RIM pill on the game menu, and the link that outlives it.

Geometry is tested rather than eyeballed because the pill is placed
*relative* to the SYNC pill, whose width changes with the server URL and a
waiting-file count — so "it looked fine" only ever means "it looked fine in
the configuration I happened to have".
"""
import os
import types

import pygame
import pytest

from core.game_menu import GameMenu


@pytest.fixture(autouse=True)
def _pygame():
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    from dashboard.widgets import fonts
    fonts.clear_cache()
    yield
    pygame.quit()


@pytest.fixture
def screen():
    return pygame.display.set_mode((800, 480))


def test_hidden_when_the_rim_is_switched_off(screen):
    # A pill for hardware you do not own is noise — the same rule the SYNC
    # and WHEEL pills follow. Zero-width, and the loop guards on .width.
    assert GameMenu(screen, {})._rim_rect().width == 0


def test_shown_when_switched_on(screen):
    assert GameMenu(screen, {"rim_display": True})._rim_rect().width > 0


def test_it_never_collides_with_the_sync_pill(screen):
    m = GameMenu(screen, {"rim_display": True, "show_sync_button": True})
    assert not m._rim_rect().colliderect(m._sync_rect())


def test_it_stays_clear_of_the_title_and_the_right_hand_pills(screen):
    # The centred "SHFONIC DASH" starts around x=335, and the right side is
    # already crowded by the power button, the COMPANION pill and the mock
    # badge. The whole reason this pill lives top-left.
    for cfg in ({"rim_display": True},
                {"rim_display": True, "show_sync_button": True}):
        m = GameMenu(screen, cfg)
        r = m._rim_rect()
        assert r.right < 335, cfg
        assert not r.colliderect(m._qr_rect()), cfg
        assert not r.colliderect(m._power_rect()), cfg


def test_the_pill_reads_the_link_rather_than_polling(screen):
    # `RimLink.connected` is maintained by the link thread while it retries;
    # the menu reads it per frame. Nothing here should rate-limit it.
    link = types.SimpleNamespace(connected=False)
    m = GameMenu(screen, {"rim_display": True}, rim_link=link)
    m._draw_rim_pill(m._rim_rect())          # dim
    link.connected = True
    m._draw_rim_pill(m._rim_rect())          # lit — must not raise


def test_a_missing_link_draws_without_raising(screen):
    # rim_display on but nothing constructed (no termios, import failed):
    # the pill still draws, dim, which is exactly the diagnostic case.
    m = GameMenu(screen, {"rim_display": True}, rim_link=None)
    m._draw_rim_pill(m._rim_rect())


def test_entering_the_menu_parks_the_rim(screen):
    """The link now survives menu -> game -> menu, so the menu must say what
    it wants shown. Without this the rim holds the final frame of the
    session it just left — a gear and a delta from a car long stopped."""
    from core.rim_link import RIM_MENU
    calls = []
    link = types.SimpleNamespace(
        connected=True,
        set_idle=lambda st: calls.append(("idle", st)),
        set_ui=lambda *a, **k: calls.append(("ui", a, k)),
        poll_events=lambda **k: [],
    )
    m = GameMenu(screen, {"rim_display": True}, rim_link=link)
    m._loop = lambda: None
    m.run()
    assert ("idle", RIM_MENU) in calls


def _menu_with_link(screen, events=(), home=True):
    """A menu whose rim yields `events` once, then nothing."""
    pending = list(events)
    sent = []

    def poll(**_):
        out, pending[:] = list(pending), []
        return out

    link = types.SimpleNamespace(connected=True, set_idle=lambda st: None,
                                 set_ui=lambda *a, **k: sent.append((a, k)),
                                 poll_events=poll)
    m = GameMenu(screen, {"rim_display": True}, rim_link=link)
    if home:
        # `_home` normally arrives on a background thread; pin it so the
        # tests are not racing the loader.
        m._home = {"game": m._enabled_games()[0], "when": "TODAY"}
    return m, sent


def test_with_no_swipe_the_rim_shows_what_the_hub_shows(screen):
    m, _ = _menu_with_link(screen)
    assert m._selected_game()["id"] == m._home["game"]["id"]


def test_before_the_home_loads_there_is_nothing_to_start(screen):
    # `_home` is filled by a background thread, so the first frames have no
    # game. Resolving a selection here would pin it to the head of the list
    # and then override the real last game when it arrived.
    m, _ = _menu_with_link(screen, home=False)
    assert m._selected_game() is None


def test_the_carousel_walks_the_enabled_games(screen):
    # The rim holds no game table: it says "swiped" and the Pi moves its
    # own selection, so enabling a game in settings adds it to the wheel
    # with no firmware change.
    m, _ = _menu_with_link(screen)
    first = m._selected_game()
    m._rim_step(1)
    second = m._selected_game()
    assert first and second and first["id"] != second["id"]
    m._rim_step(-1)
    assert m._selected_game()["id"] == first["id"]


def test_the_carousel_wraps_in_both_directions(screen):
    m, _ = _menu_with_link(screen)
    n = len(m._rim_games())
    start = m._selected_game()["id"]
    for _ in range(n):
        m._rim_step(1)
    assert m._selected_game()["id"] == start
    m._rim_step(-1)
    m._rim_step(1)
    assert m._selected_game()["id"] == start


def test_the_first_swipe_with_nothing_selected_opens_the_list(screen):
    m, _ = _menu_with_link(screen, home=False)
    m._rim_step(-1)
    assert m._selected_game()["id"] == m._rim_games()[0]["id"]


def test_a_game_disabled_in_settings_releases_the_selection(screen):
    # Settings is a blocking sub-screen the menu returns from, so the
    # enabled set can change underneath a selection. An index would have
    # silently slid onto a different game.
    m, _ = _menu_with_link(screen)
    m._rim_step(1)
    picked = m._selected_game()["id"]
    m._config["enabled_games"] = {g["id"]: g["id"] != picked
                                  for g in m._rim_games()}
    assert m._selected_game()["id"] != picked
    assert m._selected_game()["id"] == m._home["game"]["id"]


def test_the_card_names_the_selected_game_and_prompts(screen):
    m, sent = _menu_with_link(screen)
    m._rim_push()
    (args, kwargs) = sent[-1]
    assert m._selected_game()["name"] in args
    assert "HOLD TO START" in args


def test_a_busy_card_withdraws_the_prompt(screen):
    # While a blocking sub-screen owns the hub it cannot see an event for
    # as long as that screen is open. A prompt that does nothing is worse
    # than no prompt.
    m, sent = _menu_with_link(screen)
    with m._rim_busy():
        assert "HOLD TO START" not in sent[-1][0]
    assert "HOLD TO START" in sent[-1][0]        # restored on the way out


def test_one_selection_drives_both_screens(screen):
    """The rim's swipes move the same thing the hub's CONTINUE WITH card
    shows, so the two cannot disagree about what START will launch."""
    m, _ = _menu_with_link(screen)
    m._rim_step(1)
    picked = m._selected_game()
    assert m._select(picked) == (picked["id"],
                                 {"game_name": picked["name"],
                                  "game_color": picked["color"],
                                  "record_track": False})


def test_every_blocking_sub_screen_withdraws_the_prompt():
    """A tripwire, like the manager-attribute scan in the track-recorder
    tests: a ninth sub-screen added without the decorator leaves the rim
    offering START while the menu loop is not running to hear it."""
    import ast
    import pathlib

    src = pathlib.Path(__file__).parents[1] / "src" / "core" / "game_menu.py"
    tree = ast.parse(src.read_text())
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == "GameMenu")
    missing = [
        n.name for n in cls.body
        if isinstance(n, ast.FunctionDef)
        and (n.name.startswith(("_open_", "_pick_")) or n.name == "_power_menu")
        and not n.name.endswith("_rect")        # geometry helpers, not screens
        and not any(isinstance(d, ast.Name) and d.id == "_sub_screen"
                    for d in n.decorator_list)
    ]
    assert not missing, f"blocking sub-screens missing @_sub_screen: {missing}"


# ------------------------------------------------- turning the rim on and off

class _FakeLink:
    """A RimLink with the start/stop surface the menu reconciles against."""

    def __init__(self, running=False):
        self.running = running
        self.connected = False
        self.starts = self.stops = 0

    def start(self):
        self.starts += 1
        self.running = True

    def stop(self):
        self.stops += 1
        self.running = False

    def set_idle(self, status):
        pass

    def set_ui(self, *a, **k):
        pass

    def poll_events(self, **k):
        return []


def _settings_returning(monkeypatch, **overrides):
    """Stub the overlay so _open_settings returns a chosen result."""
    from core import config_store, settings_overlay

    base = {
        "action": "dismiss", "flip": False, "theme": "dark",
        "accent_mode": "normal", "units": "metric", "share_logs": False,
        "share_window_days": 7, "show_session_summary": True,
        "enabled_games": {}, "debrief_enabled": True,
        "screensaver_enabled": True, "record_button_enabled": False,
        "web_app_mode": "menu", "show_sync_button": False,
        "rim_display": False,
    }
    base.update(overrides)

    class _Stub:
        def run(self, *a, **k):
            return base

    monkeypatch.setattr(settings_overlay, "SettingsOverlay", _Stub)
    monkeypatch.setattr(config_store, "save", lambda cfg: None)
    return base


def test_switching_the_rim_on_starts_the_link(screen, monkeypatch):
    """The link object always exists; the setting starts and stops its
    thread, the way the DATA tab's other switches reconcile the server."""
    _settings_returning(monkeypatch, rim_display=True)
    link = _FakeLink(running=False)
    m = GameMenu(screen, {"rim_display": False}, rim_link=link)
    m._open_settings()
    assert m._rim_enabled is True
    assert link.starts == 1 and link.running


def test_switching_the_rim_off_stops_the_link(screen, monkeypatch):
    _settings_returning(monkeypatch, rim_display=False)
    link = _FakeLink(running=True)
    m = GameMenu(screen, {"rim_display": True}, rim_link=link)
    m._open_settings()
    assert m._rim_enabled is False
    assert link.stops == 1 and not link.running


def test_leaving_the_setting_alone_does_not_restart_anything(screen, monkeypatch):
    # start()/stop() are cheap but not free — stop() joins a thread. Settings
    # is opened for all sorts of reasons and most of them are not this one.
    _settings_returning(monkeypatch, rim_display=True)
    link = _FakeLink(running=True)
    m = GameMenu(screen, {"rim_display": True}, rim_link=link)
    m._open_settings()
    assert link.starts == 0 and link.stops == 0


def test_the_setting_is_persisted(screen, monkeypatch):
    saved = {}
    from core import config_store, settings_overlay
    _settings_returning(monkeypatch, rim_display=True)
    monkeypatch.setattr(config_store, "save", lambda cfg: saved.update(cfg))
    m = GameMenu(screen, {"rim_display": False}, rim_link=_FakeLink())
    m._open_settings()
    assert saved.get("rim_display") is True


def test_the_pill_appears_without_reopening_the_menu(screen, monkeypatch):
    # _rim_rect is zero-width while the feature is off, so the switch has to
    # move _rim_enabled or the driver turns it on and sees no change at all.
    _settings_returning(monkeypatch, rim_display=True)
    m = GameMenu(screen, {"rim_display": False}, rim_link=_FakeLink())
    assert m._rim_rect().width == 0
    m._open_settings()
    assert m._rim_rect().width > 0
