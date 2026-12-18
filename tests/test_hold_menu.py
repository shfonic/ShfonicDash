"""The in-session hold menu: SETTINGS / END SESSION / END + NEXT / CANCEL."""
import pygame
import pytest

from core import hold_menu
from core.hold_menu import HoldMenu, SETTINGS, END, NEXT, CANCEL, QUIT


@pytest.fixture(autouse=True)
def _pygame():
    from dashboard.widgets import fonts
    pygame.init()
    fonts.clear_cache()
    yield
    pygame.quit()
    fonts.clear_cache()


def _centre(action):
    return dict(hold_menu.button_rects())[action].center


def _down(pos):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=1)


def _up(pos):
    return pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=1)


@pytest.mark.parametrize("action", [SETTINGS, END, NEXT, CANCEL])
def test_a_tap_on_a_button_chooses_it(action):
    m = HoldMenu()
    assert m.handle(_down(_centre(action))) is None
    assert m.handle(_up(_centre(action))) == action


def test_the_release_of_the_opening_hold_is_ignored():
    """The menu opens while the finger is still down; its release may land
    on END SESSION and must not end the session."""
    m = HoldMenu()
    assert m.handle(_up(_centre(END))) is None


def test_sliding_off_a_button_cancels_that_press():
    m = HoldMenu()
    m.handle(_down(_centre(END)))
    assert m.handle(_up(_centre(SETTINGS))) is None


def test_a_tap_outside_the_card_cancels():
    m = HoldMenu()
    m.handle(_down((10, 10)))
    assert m.handle(_up((12, 12))) == CANCEL


def test_escape_cancels_and_window_close_quits():
    m = HoldMenu()
    assert m.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)) \
        == CANCEL
    assert m.handle(pygame.event.Event(pygame.QUIT)) == QUIT


def test_flipped_screen_maps_taps():
    from core.flip import flip_pos
    m = HoldMenu()
    raw = flip_pos(_centre(END), True)       # where the finger really is
    m.handle(_down(raw), flip=True)
    assert m.handle(_up(raw), flip=True) == END


def test_it_draws():
    screen = pygame.Surface((800, 480))
    HoldMenu().draw(screen, screen.copy())


# ── App wiring ────────────────────────────────────────────────────────────

def _app_with(monkeypatch, choice, settings_action="dismiss"):
    from core.app import App
    app = App.__new__(App)
    app._flip = False
    monkeypatch.setattr(HoldMenu, "run", lambda self, s, f: choice)
    monkeypatch.setattr(pygame.display, "flip", lambda: None)
    seen = {}

    def fake_settings(screen, show_menu_action=True):
        seen["show_menu_action"] = show_menu_action
        return settings_action
    app._open_settings = fake_settings
    return app, seen


@pytest.mark.parametrize("choice, expected", [
    (END, "menu"), (NEXT, "next"), (CANCEL, "dismiss"), (QUIT, "quit")])
def test_app_maps_each_choice(monkeypatch, choice, expected):
    app, _ = _app_with(monkeypatch, choice)
    assert app._open_hold_menu(pygame.Surface((800, 480))) == expected


def test_settings_from_the_hold_menu_has_no_menu_button(monkeypatch):
    app, seen = _app_with(monkeypatch, SETTINGS)
    assert app._open_hold_menu(pygame.Surface((800, 480))) == "dismiss"
    assert seen["show_menu_action"] is False


def test_window_close_from_settings_still_quits(monkeypatch):
    app, _ = _app_with(monkeypatch, SETTINGS, settings_action="quit")
    assert app._open_hold_menu(pygame.Surface((800, 480))) == "quit"


def test_record_mode_offers_no_next_session():
    """Recording a track is not a session, so there is no next one."""
    actions = [a for a, _ in hold_menu.button_rects(allow_next=False)]
    assert NEXT not in actions and END in actions
    m = HoldMenu(allow_next=False)
    centre = dict(hold_menu.button_rects())[NEXT].center
    m.handle(_down(centre))
    assert m.handle(_up(centre)) != NEXT


def test_it_draws_without_next():
    screen = pygame.Surface((800, 480))
    HoldMenu(allow_next=False).draw(screen, screen.copy())


def test_the_card_fits_the_screen():
    assert pygame.Rect(0, 0, 800, 480).contains(hold_menu.card_rect())
