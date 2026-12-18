"""Choosing the session before listening (Forza Motorsport sends no type),
and the NEXT SESSION holding screen that END + NEXT lands on."""
import pygame
import pytest

from core import config_store, session_picker
from core.session_picker import BACK, START, SessionPicker


@pytest.fixture(autouse=True)
def _pygame():
    from dashboard.widgets import fonts
    pygame.init()
    fonts.clear_cache()
    yield
    pygame.quit()
    fonts.clear_cache()


def _centre(value, choose=True):
    return dict(session_picker.button_rects(choose))[value].center


def _tap(picker, pos, now=10.0):
    picker.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=1),
                  now=now)
    return picker.handle(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=1),
                         now=now)


def _picker(**kw):
    p = SessionPicker("Forza Motorsport", **kw)
    p._opened = 0.0
    return p


@pytest.mark.parametrize("value", ["race", "qualifying", "practice", "hotlap"])
def test_each_session_type_can_be_chosen(value):
    assert _tap(_picker(), _centre(value)) == value


def test_a_game_that_reports_its_type_gets_one_start_button():
    p = _picker(choose_type=False)
    assert [v for v, _ in session_picker.button_rects(False)] == [START]
    assert _tap(p, _centre(START, choose=False)) == START


def test_back_returns_to_the_menu():
    assert _tap(_picker(), session_picker._BACK_RECT.center) == BACK


def test_taps_are_ignored_just_after_it_opens():
    """It is reached straight from the debrief, whose last answer is a tap."""
    p = _picker()
    assert _tap(p, _centre("race"), now=0.1) is None


def test_a_stray_release_is_not_a_choice():
    p = _picker()
    up = pygame.event.Event(pygame.MOUSEBUTTONUP, pos=_centre("race"), button=1)
    assert p.handle(up, now=10.0) is None


def test_sliding_between_buttons_chooses_nothing():
    p = _picker()
    p.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=_centre("race"),
                                button=1), now=10.0)
    up = pygame.event.Event(pygame.MOUSEBUTTONUP, pos=_centre("hotlap"), button=1)
    assert p.handle(up, now=10.0) is None


def test_buttons_fit_the_screen_without_overlapping():
    screen = pygame.Rect(0, 0, 800, 480)
    rects = [r for _, r in session_picker.button_rects(True)]
    rects.append(session_picker._BACK_RECT)
    for i, r in enumerate(rects):
        assert screen.contains(r)
        assert not any(r.colliderect(o) for o in rects[i + 1:])


@pytest.mark.parametrize("choose,holding", [(True, True), (True, False),
                                            (False, True)])
def test_it_draws(choose, holding):
    _picker(choose_type=choose, holding=holding).draw(pygame.Surface((800, 480)))


# ── Remembered choice ─────────────────────────────────────────────────────

@pytest.fixture
def _no_save(monkeypatch):
    monkeypatch.setattr(config_store, "save", lambda cfg: None)


def test_choice_defaults_to_race_and_is_remembered_per_game(_no_save):
    cfg = {}
    assert config_store.session_choice(cfg, "fm") == "race"
    config_store.set_session_choice(cfg, "fm", "hotlap")
    assert config_store.session_choice(cfg, "fm") == "hotlap"
    assert config_store.session_choice(cfg, "f1_25") == "race"


def test_a_bad_stored_choice_reads_as_race(_no_save):
    assert config_store.session_choice({"session_choice": {"fm": "drift"}}, "fm") == "race"
    cfg = {}
    config_store.set_session_choice(cfg, "fm", "drift")
    assert cfg == {}


def test_choose_session_remembers_only_for_games_that_ask(monkeypatch, _no_save):
    monkeypatch.setattr(SessionPicker, "run", lambda self, *a, **k: "practice")
    cfg = {}
    got = session_picker.choose_session(
        None, {"id": "fm", "name": "FM", "asks_session_type": True}, cfg,
        holding=True)
    assert got == "practice" and cfg["session_choice"] == {"fm": "practice"}


# ── Menu wiring ───────────────────────────────────────────────────────────

def _menu(monkeypatch, picked):
    from core.game_menu import GameMenu
    m = GameMenu.__new__(GameMenu)
    m._config = {"session_choice": {"fm": "qualifying"}}
    m._record_armed = False
    m._rim = None
    calls = []

    def fake_pick(game):
        calls.append(game["id"])
        return picked
    m._pick_session = fake_pick
    monkeypatch.setattr(config_store, "save", lambda cfg: None)
    return m, calls


def _game(gid):
    from core.game_menu import get_game_info
    return get_game_info(gid)


def test_forza_motorsport_asks_and_passes_the_choice_on(monkeypatch):
    m, calls = _menu(monkeypatch, "hotlap")
    game_id, kwargs = m._choose(_game("fm"))
    assert calls == ["fm"] and game_id == "fm"
    assert kwargs["session_type"] == "hotlap"


def test_backing_out_of_the_picker_starts_nothing(monkeypatch):
    m, _ = _menu(monkeypatch, None)
    assert m._choose(_game("fm")) is None


def test_a_start_from_the_rim_uses_the_last_choice(monkeypatch):
    m, calls = _menu(monkeypatch, "hotlap")
    _, kwargs = m._choose(_game("fm"), from_rim=True)
    assert calls == [] and kwargs["session_type"] == "qualifying"


def test_games_that_report_their_type_are_not_asked(monkeypatch):
    m, calls = _menu(monkeypatch, "hotlap")
    _, kwargs = m._choose(_game("f1_25"))
    assert calls == [] and kwargs["session_type"] is None


def test_record_mode_is_not_asked(monkeypatch):
    m, calls = _menu(monkeypatch, "hotlap")
    m._record_armed = True
    _, kwargs = m._choose(_game("fm"))
    assert calls == [] and kwargs["session_type"] is None


# ── The source ────────────────────────────────────────────────────────────

def test_fm_reports_the_chosen_session_type():
    from tests.test_fm_track import _packet
    from telemetry.fm import FMTelemetry
    s = FMTelemetry(session_type="hotlap")
    s._cars = {}
    assert s._parse(_packet(pos=(1.0, 0.0, 1.0), track=840)).session_type == "hotlap"
    s = FMTelemetry()
    s._cars = {}
    assert s._parse(_packet(pos=(1.0, 0.0, 1.0), track=840)).session_type == "race"
