"""Forza Motorsport car classes: the table, the parser, the card, the hook."""
import os
import sys
import types

import pygame

from core.telemetry_model import TelemetryData
from telemetry import forza_classes
from test_fm_track import _POS, _STRUCT_BASE, _SIZE_FM7, _source

_ORD = _POS - 5           # CarOrdinal sits five fields before PositionX


def _packet(ordinal):
    fields = list(_STRUCT_BASE.unpack(b"\x00" * _SIZE_FM7))
    fields[0] = 1
    fields[2] = 8000.0
    fields[_ORD] = ordinal
    return _STRUCT_BASE.pack(*fields)


# --- the table -------------------------------------------------------------

def test_every_tagged_class_is_offered_on_the_card():
    assert set(forza_classes.RACE_CLASSES.values()) <= forza_classes.CLASS_IDS


def test_road_cars_named_like_race_cars_are_not_tagged():
    # 911 GT3 / GT3 RS / Cayman GT4 are road cars; the names mislead.
    for road in (262, 263, 2528, 3072, 3667, 3781, 2529, 3760):
        assert road not in forza_classes.RACE_CLASSES
    assert forza_classes.RACE_CLASSES[3951] == "gt3"     # 911 GT3 R
    assert forza_classes.RACE_CLASSES[3427] == "gt4"     # Ginetta G55 GT4


def test_remembered_answer_is_used_and_the_table_wins():
    assert forza_classes.class_for(99999, {"99999": "touring"}) == "touring"
    assert forza_classes.class_for(3951, {"3951": "fm"}) == "gt3"
    assert forza_classes.class_for(99999, {"99999": "nonsense"}) is None
    assert forza_classes.class_for(99999) is None


# --- the parser ------------------------------------------------------------

def test_a_tagged_car_gets_its_class():
    d = _source()._parse(_packet(3951))
    assert (d.car_class, d.car_class_unknown, d.car_ordinal) == ("gt3", False, 3951)


def test_an_untagged_car_is_fm_and_asks():
    d = _source()._parse(_packet(99999))
    assert d.car_class == "fm" and d.car_class_unknown


def test_the_answer_applies_from_the_next_packet():
    s = _source()
    s.set_car_class(99999, "gte")
    d = s._parse(_packet(99999))
    assert d.car_class == "gte" and not d.car_class_unknown


def test_no_car_yet_does_not_ask():
    assert not _source()._parse(_packet(0)).car_class_unknown


# --- the card --------------------------------------------------------------

def _card(chosen):
    pygame.font.init()
    from core.car_class_card import CarClassCard
    return CarClassCard("2023 Ferrari 296 GT3", chosen.append)


def test_card_buttons_fit_and_do_not_overlap():
    from core.car_class_card import _NOT_NOW_RECT, button_rects
    rects = [r for _c, r in button_rects()] + [_NOT_NOW_RECT]
    screen = pygame.Rect(0, 0, 800, 480)
    assert all(screen.contains(r) for r in rects)
    assert not any(a.colliderect(b) for i, a in enumerate(rects) for b in rects[i + 1:])
    assert [c for c, _r in button_rects()] == [c for c, _l in forza_classes.CLASSES]


def test_card_tap_chooses_a_class():
    from core.car_class_card import button_rects
    chosen = []
    card = _card(chosen)
    rect = dict(button_rects())["gt3"]
    assert card.tap(rect.center) is True
    assert chosen == ["gt3"] and card.choice == "gt3"


def test_card_ignores_the_background_and_not_now_chooses_nothing():
    from core.car_class_card import _NOT_NOW_RECT
    chosen = []
    card = _card(chosen)
    assert card.tap((5, 5)) is False
    assert card.tap(_NOT_NOW_RECT.center) is True
    assert chosen == [] and card.not_now


def test_card_renders():
    pygame.font.init()
    surf = pygame.Surface((800, 480))
    _card([]).render(surf)


# --- the App hook ----------------------------------------------------------

def _app():
    from core.app import App
    fake = types.SimpleNamespace(
        _class_card_armed=True, _class_not_now=set(), _summary_view=None,
        _drive_detector=None, _telemetry=_source())
    return fake, (lambda data: App._maybe_ask_car_class(fake, data))


def _data(speed=0.0, paused=False, unknown=True, ordinal=99999):
    return TelemetryData(speed=speed, game_paused=paused, car_ordinal=ordinal,
                         car_class_unknown=unknown, car_name="Mystery car")


def test_asks_only_when_stopped_or_paused():
    pygame.font.init()
    fake, ask = _app()
    ask(_data(speed=120.0))
    assert fake._summary_view is None
    ask(_data(speed=0.0))
    assert fake._summary_view is not None


def test_paused_at_speed_counts_as_stopped():
    pygame.font.init()
    fake, ask = _app()
    ask(_data(speed=150.0, paused=True))
    assert fake._summary_view is not None


def test_a_known_car_is_never_asked_about():
    fake, ask = _app()
    ask(_data(unknown=False))
    assert fake._summary_view is None


def test_asked_again_only_after_driving_on():
    pygame.font.init()
    fake, ask = _app()
    ask(_data())
    fake._summary_view = None                    # driven away unanswered
    ask(_data())
    assert fake._summary_view is None            # still stopped: not again
    ask(_data(speed=80.0))
    ask(_data())
    assert fake._summary_view is not None


def test_not_now_silences_that_car():
    pygame.font.init()
    fake, ask = _app()
    fake._class_not_now.add(99999)
    ask(_data())
    assert fake._summary_view is None


def test_choosing_saves_and_reclassifies(monkeypatch):
    pygame.font.init()
    from core import config_store
    saved = {}
    monkeypatch.setattr(config_store, "load", lambda: {})
    monkeypatch.setattr(config_store, "save", lambda c: saved.update(c))
    fake, ask = _app()
    ask(_data())
    from core.car_class_card import button_rects
    fake._summary_view.tap(dict(button_rects())["prototype"].center)
    assert saved["fm_car_classes"] == {"99999": "prototype"}
    assert fake._telemetry._parse(_packet(99999)).car_class == "prototype"


# --- the rename tool -------------------------------------------------------

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
from rename_line_class import rename  # noqa: E402


def test_rename_moves_only_the_line():
    m = {"left_edge": [[0, 0]], "lines": {"fm": {"racing_line": [[1, 2]], "gears": None}}}
    out = rename(m, "fm", "gt3")
    assert out["lines"] == {"gt3": {"racing_line": [[1, 2]], "gears": None}}
    assert out["left_edge"] == m["left_edge"]


def test_rename_will_not_overwrite_without_force():
    import pytest
    m = {"lines": {"fm": {"racing_line": [[1, 2]]}, "gt3": {"racing_line": [[3, 4]]}}}
    with pytest.raises(ValueError):
        rename(m, "fm", "gt3")
    assert rename(m, "fm", "gt3", force=True)["lines"] == {"gt3": {"racing_line": [[1, 2]]}}
    with pytest.raises(ValueError):
        rename(m, "touring", "gt3")
