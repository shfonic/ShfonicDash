"""Invalidating a lap from the cockpit: the double tap, the menu, the V row
in the session file, the parser and the live lap list, and the rim's bytes."""
import csv
import os
import types

import pygame
import pytest

from core import rim_link as RL
from core.lap_menu import (CANCEL, CHOOSE, CHOOSE_S, DONE, DONE_S, INVALIDATE_LAST,
                           INVALIDATE_THIS, RIM, SCREEN, UNDO, DoubleTap, LapMenu,
                           hit, screen_buttons)
from core.session_history import SessionHistory
from core.session_logger import SessionLogger
from core.telemetry_model import TelemetryData
from sessionlog import parser


# --- the double tap ----------------------------------------------------------

def _taps(dt, *taps):
    """taps: (x, y, down_at, up_at); returns what the last release said."""
    out = False
    for x, y, t0, t1 in taps:
        dt.down((x, y), t0)
        out = dt.up((x, y), t1)
    return out


def test_two_quick_taps_are_a_double_tap():
    assert _taps(DoubleTap(), (400, 200, 0.0, 0.1), (405, 204, 0.3, 0.38))


def test_a_slow_second_tap_is_not():
    assert not _taps(DoubleTap(), (400, 200, 0.0, 0.1), (400, 200, 0.7, 0.8))


def test_a_hold_is_not_a_tap():
    assert not _taps(DoubleTap(), (400, 200, 0.0, 0.1), (400, 200, 0.2, 0.9))


def test_taps_far_apart_are_not():
    assert not _taps(DoubleTap(), (100, 200, 0.0, 0.1), (600, 200, 0.2, 0.3))


def test_a_swipe_end_then_a_tap_is_not():
    dt = DoubleTap()
    dt.down((100, 200), 0.0)
    assert not dt.up((400, 200), 0.15)            # a swipe
    assert not _taps(dt, (400, 200, 0.2, 0.3))


def test_a_triple_tap_opens_once():
    dt = DoubleTap()
    assert not _taps(dt, (400, 200, 0.0, 0.1))
    assert _taps(dt, (400, 200, 0.2, 0.3))
    assert not _taps(dt, (400, 200, 0.4, 0.5))


# --- the menu ----------------------------------------------------------------

def test_choose_this_lap_then_undo():
    m = LapMenu()
    m.open_on(SCREEN, 8, 7, now=0.0)
    assert m.choose(INVALIDATE_THIS, 1.0) == (8, True)
    assert m.state == DONE and m.done_lap == 8
    assert m.choose(UNDO, 2.0) == (8, False)
    assert not m.open


def test_choose_last_lap():
    m = LapMenu()
    m.open_on(SCREEN, 8, 7, now=0.0)
    assert m.choose(INVALIDATE_LAST, 1.0) == (7, True)


def test_no_last_lap_cannot_be_chosen():
    m = LapMenu()
    m.open_on(SCREEN, 1, None, now=0.0)
    assert m.choose(INVALIDATE_LAST, 1.0) is None and m.state == CHOOSE


def test_cancel_and_timeouts_close_it():
    m = LapMenu()
    m.open_on(SCREEN, 8, 7, now=0.0)
    assert m.choose(CANCEL, 1.0) is None and not m.open
    m.open_on(SCREEN, 8, 7, now=10.0)
    m.tick(10.0 + CHOOSE_S - 0.1)
    assert m.open
    m.tick(10.0 + CHOOSE_S)
    assert not m.open
    m.open_on(SCREEN, 8, 7, now=20.0)
    m.choose(INVALIDATE_THIS, 21.0)
    m.tick(21.0 + DONE_S)
    assert not m.open


def test_the_rim_sees_only_a_menu_opened_on_the_rim():
    m = LapMenu()
    m.open_on(SCREEN, 8, 7, now=0.0)
    assert m.rim_bytes() == (RL.LAP_MENU_NONE, RL.LAP_NONE, RL.LAP_NONE)
    m.open_on(RIM, 8, None, now=0.0)
    assert m.rim_bytes() == (RL.LAP_MENU_CHOOSE, 8, RL.LAP_NONE)
    m.choose(INVALIDATE_THIS, 1.0)
    assert m.rim_bytes() == (RL.LAP_MENU_DONE, 8, RL.LAP_NONE)


def test_the_screen_shows_only_a_menu_opened_on_the_screen():
    m = LapMenu()
    m.open_on(RIM, 8, 7, now=0.0)
    assert screen_buttons(m) == []


def test_strip_buttons_fit_and_are_hit():
    m = LapMenu()
    m.open_on(SCREEN, 8, 7, now=0.0)
    btns = screen_buttons(m)
    assert [a for a, _r, _l in btns] == [INVALIDATE_THIS, INVALIDATE_LAST, CANCEL]
    assert btns[0][2] == "INVALIDATE LAP 8" and btns[1][2] == "INVALIDATE LAP 7"
    rects = [r for _a, r, _l in btns]
    assert all(pygame.Rect(0, 0, 800, 480).contains(r) for r in rects)
    assert not any(a.colliderect(b) for i, a in enumerate(rects) for b in rects[i + 1:])
    assert hit(m, rects[1].center) == INVALIDATE_LAST
    assert hit(m, (400, 100)) is None              # off the strip
    m.open_on(SCREEN, 1, None, now=0.0)
    assert [a for a, _r, _l in screen_buttons(m)] == [INVALIDATE_THIS, CANCEL]


def test_the_strip_draws():
    pygame.font.init()
    from core.lap_menu import StripRenderer
    surf = pygame.Surface((800, 480))
    m = LapMenu()
    m.open_on(SCREEN, 8, 7, now=0.0)
    StripRenderer().draw(surf, m, 0.0)
    m.choose(INVALIDATE_LAST, 0.5)
    StripRenderer().draw(surf, m, 0.5)


# --- the rim's bytes ---------------------------------------------------------

def test_rim_frame_carries_the_menu():
    frame = RL.encode(TelemetryData(), lap_menu=(RL.LAP_MENU_CHOOSE, 8, 7))
    payload = frame[4:4 + frame[3]]
    assert tuple(payload[40:43]) == (RL.LAP_MENU_CHOOSE, 8, 7)
    closed = RL.encode(TelemetryData())
    assert tuple(closed[4 + 40:4 + 43]) == (0, 0xFF, 0xFF)
    # Lap 0 is a real lap (F1 2017); only None and out-of-range are "none".
    zero = RL.encode(TelemetryData(), lap_menu=(RL.LAP_MENU_CHOOSE, 0, None))
    assert tuple(zero[4 + 40:4 + 43]) == (1, 0, 0xFF)


# --- the session file --------------------------------------------------------

def _frame(lg, lap, t=10.0, last=0.0, invalid=False):
    lg.update(TelemetryData(game="f1_25", session_type="practice",
                            lap_number=lap, lap_time=t, last_lap=last,
                            lap_invalid=invalid))


def _drive(lg, laps, invalid_laps=()):
    """Complete laps 1..laps, each 90 s; invalid_laps flagged by the game."""
    for n in range(1, laps + 1):
        _frame(lg, n, 30.0, last=90.0 if n > 1 else 0.0, invalid=n in invalid_laps)
    _frame(lg, laps + 1, 0.5, last=90.0)


def _close(lg):
    path = lg.close()
    with open(path) as f:
        return path, f.read()


def test_invalidating_the_running_lap_marks_its_row(tmp_path):
    lg = SessionLogger(str(tmp_path))
    _frame(lg, 1, 5.0)
    _frame(lg, 2, 0.5, last=88.0)
    assert lg.set_lap_invalid(2)                 # lap 2 is running
    _frame(lg, 3, 0.5, last=91.0)
    path, text = _close(lg)
    rows = list(csv.reader(text.splitlines()))
    assert ["V", "2", "1", "next"] in rows
    l2 = [r for r in rows if r[:2] == ["L", "2"]][0]
    hh = [r for r in rows if r[0] == "H"][0][1:]
    assert dict(zip(hh, l2[1:]))["invalid"] == "1"
    assert ["Z", "invalid_laps", "1"] in rows
    lap = [l for l in parser.parse(text)["laps"] if l["num"] == 2][0]
    assert not lap["valid"] and lap["driver_invalid"]


def test_invalidating_the_last_lap_after_it_was_written(tmp_path):
    lg = SessionLogger(str(tmp_path))
    _frame(lg, 1, 5.0)
    _frame(lg, 2, 0.5, last=88.0)                # lap 1 written
    assert lg.set_lap_invalid(1)
    _frame(lg, 3, 0.5, last=91.0)
    path, text = _close(lg)
    rows = list(csv.reader(text.splitlines()))
    assert ["V", "1", "1", "last"] in rows
    assert ["Z", "invalid_laps", "1"] in rows
    laps = {l["num"]: l for l in parser.parse(text)["laps"]}
    assert not laps[1]["valid"] and laps[2]["valid"]
    s = parser.scan_session(path)
    assert s["best_lap_time"] == 91.0             # lap 1 no longer counts


def test_undo_restores_the_lap(tmp_path):
    lg = SessionLogger(str(tmp_path))
    _frame(lg, 1, 5.0)
    _frame(lg, 2, 0.5, last=88.0)
    lg.set_lap_invalid(1)
    lg.set_lap_invalid(1, False)
    _frame(lg, 3, 0.5, last=91.0)
    path, text = _close(lg)
    assert ["Z", "invalid_laps", "0"] in list(csv.reader(text.splitlines()))
    assert all(l["valid"] for l in parser.parse(text)["laps"])
    assert parser.scan_session(path)["best_lap_time"] == 88.0


def test_undo_never_validates_a_lap_the_game_invalidated():
    text = "\n".join([
        "S,version,1", "S,game,f1_25", "S,session_type,practice",
        "H,lap_num,lap_time,invalid,rewinds",
        "L,1,88.0,1,0",
        "V,1,1,last", "V,1,0,last",
        "L,2,90.0,0,0",
    ])
    laps = {l["num"]: l for l in parser.parse(text)["laps"]}
    assert not laps[1]["valid"] and not laps[1]["driver_invalid"]


def test_a_repeated_lap_number_is_told_apart_by_scope():
    # F1 qualifying restarts the count each run: two lap 2s in one file.
    text = "\n".join([
        "S,version,1", "S,game,f1_25", "S,session_type,qualifying",
        "H,lap_num,lap_time,invalid,rewinds",
        "L,1,90.0,0,0", "L,2,89.0,0,0",            # run 1
        "L,1,91.0,0,0",                            # run 2, lap 1
        "V,2,1,next",                              # flagged while run 2's lap 2 ran
        "L,2,88.0,0,0",
    ])
    laps = parser.parse(text)["laps"]
    twos = [l for l in laps if l["num"] == 2]
    assert twos[0]["valid"] and not twos[1]["valid"]


def test_no_open_file_writes_nothing(tmp_path):
    assert not SessionLogger(str(tmp_path)).set_lap_invalid(3)


# --- the live lap list -------------------------------------------------------

def _hist_frame(h, lap, t, last=0.0):
    h.update(TelemetryData(lap_number=lap, lap_time=t, last_lap=last))


def test_live_list_takes_a_verdict_on_the_running_lap():
    h = SessionHistory()
    _hist_frame(h, 1, 5.0)
    h.set_lap_invalid(1)
    _hist_frame(h, 2, 0.5, last=88.0)
    assert h.laps[0]["invalid"] and h.laps[0]["driver_invalid"]
    assert h.best_lap == 0.0


def test_live_best_follows_a_withdrawn_last_lap():
    h = SessionHistory()
    _hist_frame(h, 1, 5.0)
    _hist_frame(h, 2, 0.5, last=91.0)
    _hist_frame(h, 3, 0.5, last=88.0)
    assert h.best_lap == 88.0
    h.set_lap_invalid(2)                          # lap 2 is the 88.0
    assert h.best_lap == 91.0
    h.set_lap_invalid(2, False)
    assert h.best_lap == 88.0


# --- the App's handling ------------------------------------------------------

def _app(tmp_path, laps=()):
    from core.app import App
    lg = SessionLogger(str(tmp_path))
    _frame(lg, 1, 5.0)
    session = SessionHistory()
    for lap in laps:
        session.laps.insert(0, {"num": lap, "time": 90.0, "invalid": False})
    session._current_lap = (laps[-1] + 1) if laps else 1
    calls = []
    fake = types.SimpleNamespace(
        _session_logger=lg, _summary_view=None, _lap_menu=LapMenu(),
        _double_tap=DoubleTap(),
        _telemetry=types.SimpleNamespace(
            lap_invalidated=lambda n, inv: calls.append((n, inv))),
        _rim=None)
    manager = types.SimpleNamespace(session=session)
    bind = lambda name: (lambda *a, **k: getattr(App, name)(fake, *a, **k))
    for name in ("_open_lap_menu", "_lap_menu_action", "_set_lap_invalid",
                 "_lap_menu_on_screen", "_handle_rim_events"):
        setattr(fake, name, bind(name))
    return fake, manager, calls


def test_app_opens_the_menu_with_this_and_last_lap(tmp_path):
    fake, manager, _ = _app(tmp_path, laps=(1, 2))
    fake._open_lap_menu(SCREEN, manager)
    assert (fake._lap_menu.this_lap, fake._lap_menu.last_lap) == (3, 2)


def test_app_does_not_offer_a_lap_already_invalid(tmp_path):
    fake, manager, _ = _app(tmp_path, laps=(1, 2))
    manager.session.laps[0]["invalid"] = True
    fake._open_lap_menu(SCREEN, manager)
    assert fake._lap_menu.last_lap is None


def test_app_never_opens_without_a_session_or_over_a_card(tmp_path):
    fake, manager, _ = _app(tmp_path, laps=(1,))
    fake._summary_view = object()
    fake._open_lap_menu(SCREEN, manager)
    assert not fake._lap_menu.open
    fake._summary_view = None
    fake._session_logger = None                  # record mode
    fake._open_lap_menu(SCREEN, manager)
    assert not fake._lap_menu.open


def test_app_records_the_verdict_everywhere(tmp_path):
    fake, manager, calls = _app(tmp_path, laps=(1, 2))
    fake._open_lap_menu(SCREEN, manager)
    fake._lap_menu_action(INVALIDATE_LAST, manager)
    assert calls == [(2, True)]
    assert manager.session.laps[0]["invalid"]
    fake._lap_menu_action(UNDO, manager)
    assert calls[-1] == (2, False)
    assert not manager.session.laps[0]["invalid"]


def test_rim_events_drive_a_menu_opened_on_the_rim(tmp_path):
    fake, manager, calls = _app(tmp_path, laps=(1, 2))
    events = [[RL.EVT_LAP_MENU], [RL.EVT_INVALIDATE_THIS], []]
    fake._rim = types.SimpleNamespace(poll_events=lambda: events.pop(0))
    fake._handle_rim_events(manager)
    assert fake._lap_menu.where == RIM
    fake._handle_rim_events(manager)
    assert calls == [(3, True)]


def test_rim_buttons_do_nothing_to_a_menu_on_the_screen(tmp_path):
    fake, manager, calls = _app(tmp_path, laps=(1, 2))
    fake._open_lap_menu(SCREEN, manager)
    fake._rim = types.SimpleNamespace(poll_events=lambda: [RL.EVT_INVALIDATE_THIS])
    fake._handle_rim_events(manager)
    assert calls == [] and fake._lap_menu.state == CHOOSE


# --- Forza's delta reference -------------------------------------------------

def test_forza_drops_a_reference_the_driver_withdrew():
    from telemetry.fm import FMTelemetry
    src = FMTelemetry()
    src._ref_lap_num = 4
    src._delta._ref_lap = [(0.0, 0.0), (100.0, 10.0)]
    src.lap_invalidated(4, True)
    src._update_delta(TelemetryData(), 0.0, [])
    assert not src._delta.has_reference and src._ref_lap_num is None


# --- the running lap goes red; an abandoned attempt keeps no verdict ---------

def test_the_running_lap_time_turns_red_when_invalidated():
    pygame.font.init()
    from dashboard.widgets.lap_info import LapInfoWidget
    h = SessionHistory()
    _hist_frame(h, 3, 20.0)
    w = LapInfoWidget(0, 0, 228, 64, columns=["best", "lap_time"])
    w.set_session(h)
    w.update(TelemetryData(lap_number=3, lap_time=20.0))
    assert not w.lap_invalid
    h.set_lap_invalid(3)
    w.update(TelemetryData(lap_number=3, lap_time=21.0))
    assert w.lap_invalid
    # The next lap starts clean.
    _hist_frame(h, 4, 0.5, last=90.0)
    w.update(TelemetryData(lap_number=4, lap_time=0.5, last_lap=90.0))
    assert not w.lap_invalid and h.laps[0]["invalid"]


def _forza_frame(target, lap, t, x, last=0.0):
    target.update(TelemetryData(lap_number=lap, lap_time=t, last_lap=last,
                                pos_valid=True, pos_x=x, pos_z=0.0,
                                game="fm", session_type="hotlap"))


def test_a_restart_drops_the_verdict_from_the_live_list():
    h = SessionHistory()
    _forza_frame(h, 5, 30.0, 500.0)
    h.set_lap_invalid(5)
    assert h.running_lap_invalid
    _forza_frame(h, 5, 0.0, -200.0)              # restart: clock to 0, run-up
    assert not h.running_lap_invalid
    _forza_frame(h, 5, 10.0, 100.0)
    _forza_frame(h, 6, 0.5, 120.0, last=80.0)    # the fresh attempt completes
    assert not h.laps[0]["invalid"]


def test_a_restart_withdraws_the_verdict_in_the_file(tmp_path):
    lg = SessionLogger(str(tmp_path))
    _forza_frame(lg, 5, 30.0, 500.0)
    lg.set_lap_invalid(5)
    _forza_frame(lg, 5, 0.0, -200.0)             # restart
    _forza_frame(lg, 5, 10.0, 100.0)
    _forza_frame(lg, 6, 0.5, 120.0, last=80.0)
    path, text = _close(lg)
    rows = list(csv.reader(text.splitlines()))
    assert ["V", "5", "1", "next"] in rows and ["V", "5", "0", "next"] in rows
    assert ["Z", "invalid_laps", "0"] in rows
    assert all(l["valid"] for l in parser.parse(text)["laps"])
