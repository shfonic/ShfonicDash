"""Tests for ending a session from the pause card (App._handle_summary_tap).

The pause-edge summary is shown over a live session; its END SESSION button
is the only on-screen way out of a stint (the alternative is the long-press
settings gesture, which is nowhere on screen). Two taps arm and fire it; the
App then leaves its loop for the menu, where the existing exit path closes
the log and runs the debrief.
"""
import os

import pygame
import pytest

from core.app import App
from core.session_summary import SessionSummaryView


class _FakeSource:
    port = 0
    def connect(self): pass
    def disconnect(self): pass


class _FakeManager:
    def __init__(self):
        self.touch_resets = 0
    def reset_touch(self):
        self.touch_resets += 1


class _FakeLogger:
    def __init__(self, laps=3, active="session_x.csv"):
        self.lap_count = laps
        self.active_file = active

    def update(self, data):
        pass

    def finish(self):
        """Seal the race log, as the final classification does."""
        path, self.active_file = self.active_file, None
        return path

    def close(self):
        path, self.active_file = self.active_file, None
        return path


@pytest.fixture(autouse=True)
def _pygame():
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    pygame.init()
    from dashboard.widgets import fonts
    fonts.clear_cache()
    yield
    pygame.quit()


@pytest.fixture
def app():
    a = App(_FakeSource(), show_session_summary=True)
    a._session_logger = _FakeLogger()
    return a


def _summary(allow_end=False):
    # The view only needs the keys render()/tap() touch; tap() never reads
    # the dict, so a minimal stub keeps the test about the routing.
    return SessionSummaryView({}, allow_end=allow_end)


class TestSummaryTapRouting:
    def test_plain_tap_dismisses(self, app):
        app._summary_view = _summary()
        assert app._handle_summary_tap((400, 300), _FakeManager()) is False
        assert app._summary_view is None
        assert app._ended_from_summary is False

    def test_first_end_tap_keeps_the_card_up(self, app):
        view = _summary(allow_end=True)
        app._summary_view = view
        assert app._handle_summary_tap(view._end_rect().center,
                                       _FakeManager()) is False
        assert app._summary_view is view      # armed, still showing
        assert app._ended_from_summary is False

    def test_a_missed_confirm_keeps_the_card_up(self, app):
        view = _summary(allow_end=True)
        app._summary_view = view
        mgr = _FakeManager()
        app._handle_summary_tap(view._end_rect().center, mgr)       # arm
        assert app._handle_summary_tap((400, 300), mgr) is False    # miss
        assert app._summary_view is view         # not back on the dashboard
        assert app._ended_from_summary is False

    def test_second_end_tap_ends_the_session(self, app):
        view = _summary(allow_end=True)
        app._summary_view = view
        mgr = _FakeManager()
        centre = view._end_rect().center
        app._handle_summary_tap(centre, mgr)
        assert app._handle_summary_tap(centre, mgr) is True
        assert app._ended_from_summary is True
        assert app._summary_view is None

    def test_race_result_card_offers_the_button(self, app, monkeypatch):
        """The classification is the end of the race — the card that
        announces it is where the way out belongs."""
        monkeypatch.setattr(app, "_build_summary", lambda path: {})
        app._show_race_result()
        assert app._summary_view._allow_end is True
        assert app._summary_view._caption == "RACE RESULT"
        assert app._debrief_after == "session_x.csv"   # queued for the end

    def test_ending_a_race_keeps_its_debrief_queued(self, app, monkeypatch):
        """The race log is already sealed by finish(), so close() will return
        nothing at exit: `_debrief_after` is the only name left for the file,
        and ending must not consume it on an in-loop debrief overlay that the
        loop is about to abandon."""
        monkeypatch.setattr(app, "_build_summary", lambda path: {})
        app._show_race_result()
        view, mgr = app._summary_view, _FakeManager()
        app._handle_summary_tap(view._end_rect().center, mgr)
        assert app._handle_summary_tap(view._end_rect().center, mgr) is True
        assert app._ended_from_summary is True
        assert app._summary_view is None
        assert app._debrief_after == "session_x.csv"

    def test_pause_card_offers_the_button(self, app, monkeypatch):
        monkeypatch.setattr(app, "_build_summary", lambda path: {})
        app._show_summary_for("session_x.csv", allow_end=True)
        assert app._summary_view._allow_end is True
        # Every other card (rotation, race result, pit) keeps the plain
        # tap-anywhere-to-dismiss behaviour.
        app._show_summary_for("session_x.csv")
        assert app._summary_view._allow_end is False


class TestDebriefStillChains:
    """Regression: the summary grew a tap() for END SESSION, and the debrief
    chain used to key off `not hasattr(view, "tap")`."""

    _Q = [{"id": "feeling", "title": "How did that feel?",
           "options": [("good", "GOOD"), ("rough", "ROUGH")]}]

    def test_rotated_summary_chains_into_the_debrief(self, app, monkeypatch):
        from core import debrief as debrief_mod
        monkeypatch.setattr(debrief_mod, "build_debrief",
                            lambda path: (self._Q, "sub"))
        app._summary_view  = _summary()
        app._debrief_after = "session_x.csv"
        app._handle_summary_tap((400, 300), _FakeManager())
        assert isinstance(app._summary_view, debrief_mod.DebriefOverlay)
        assert app._debrief_after is None      # consumed, not repeatable

    def test_finished_debrief_does_not_chain_into_another(self, app):
        from core.debrief import DebriefOverlay
        view = DebriefOverlay("session_x.csv", list(self._Q), "sub")
        app._summary_view  = view
        app._debrief_after = "session_x.csv"   # stale: never re-read here
        # SKIP finishes the overlay — the modal must simply close.
        app._handle_summary_tap(view._view.skip_rect().center, _FakeManager())
        assert app._summary_view is None
        assert app._debrief_after is None


_RACE_CSV = """S,version,1
S,started_at,2026-09-19T19:30:00
S,game,f1_25
S,session_type,race
S,car_class,formula1
S,car_name,McLaren
S,track,Silverstone
H,lap_num,lap_time,s1,s2,s3,tyre_fl,tyre_fr,tyre_rl,tyre_rr,tyre_compound,fuel_remaining,fuel_per_lap,position,delta,invalid,rewinds
L,1,92.104,28.5,30.4,33.204,,,,,Soft,,,4,,0,0
L,2,90.512,28.0,29.9,32.612,,,,,Soft,,,3,,0,0
L,3,90.887,28.1,30.0,32.787,,,,,Medium,,,3,,0,0
"""


class TestRaceEndWorkflow:
    """End to end: classification lands → RACE RESULT card → END SESSION →
    the loop returns to the menu and the debrief runs on the sealed file.

    The log is closed by `finish()` on the classification edge, so the exit
    path's `close()` has nothing to hand back — the debrief has to follow the
    file the loop queued instead, or the race that most deserves questions is
    the one session type that never gets them.
    """

    def test_end_from_the_race_card_debriefs_and_returns_to_the_menu(
            self, tmp_path, monkeypatch):
        from core import app as app_mod
        from core import debrief as debrief_mod
        from core.telemetry_model import TelemetryData

        path = tmp_path / "session_20260919_1930_race.csv"
        path.write_text(_RACE_CSV, encoding="utf-8")

        class _Src:
            port = 0
            # Real sources inherit this from TelemetrySource; a hand-rolled
            # fake has to carry it or App's rim path trips over it — and it
            # only runs at all when the developer happens to have
            # `rim_display` set in config.json, which is a nasty way to find
            # out. 0.0 reads as "no telemetry", which is right here.
            last_packet_time = 0.0
            def connect(self): pass
            def read(self): return TelemetryData()
            def disconnect(self): pass

        class _Session:
            top_speed = 0.0

        class _Mgr:
            """Reports the race classified on frame 1, then taps END SESSION
            twice — the only way to drive App.run()'s event loop from here —
            and then taps the same corner once more, as a driver does when
            the screen seems not to have reacted."""
            results_state = "saved"
            session = _Session()
            renders = 0
            def __init__(self, *a, **kw): self.frame = 0
            def update(self, data):
                self.frame += 1
                if self.frame in (2, 3, 4):
                    pygame.event.post(pygame.event.Event(
                        pygame.MOUSEBUTTONUP, pos=self._end_centre))
            def render(self, surface): _Mgr.renders += 1
            def handle_event(self, event): pass
            def reset_touch(self): pass

        asked = []

        def _run_debrief(screen, q, sub, **kw):
            # The impatient third tap sits in the same corner as SKIP; it
            # must be gone before the questions start listening.
            asked.append(pygame.event.peek(pygame.MOUSEBUTTONUP))
            return {}

        monkeypatch.setattr(app_mod, "DashboardManager", _Mgr)
        monkeypatch.setattr(debrief_mod, "build_debrief",
                            lambda p: ([{"id": "feeling", "title": "?",
                                         "options": [("good", "GOOD")]}], "sub"))
        monkeypatch.setattr(debrief_mod, "run_debrief_screen", _run_debrief)

        screen = pygame.display.set_mode((800, 480))
        app = App(_Src(), flip_display=False, show_session_summary=True,
                  debrief_enabled=True)
        app._session_logger = _FakeLogger(active=str(path))
        # The tap target: wherever the card puts its button.
        from core.session_summary import SessionSummaryView
        _Mgr._end_centre = SessionSummaryView({}, allow_end=True)._end_rect().center

        assert app.run(screen) == "menu"
        assert app._ended_from_summary is True
        assert asked == [False]         # ran once, with no stale tap queued
        # The last frame — the one left up while the log closes — is the
        # ENDING SESSION hold, never the (paused) dashboard: that frame read
        # as "END didn't work" and drew the extra tap in the first place.
        assert _Mgr.renders == 0


class TestDebriefTapGuard:
    """run_debrief_screen ignores taps in the first moment of each question."""

    def test_a_tap_at_once_is_not_an_answer(self, monkeypatch):
        from core import debrief as debrief_mod
        pygame.display.set_mode((800, 480))
        question = {"id": "feeling", "text": "How did that feel?",
                    "options": [("good", "GOOD"), ("rough", "ROUGH")]}
        view = debrief_mod.DebriefScreen(question, 1, 1)

        # Two taps queued before the screen appears: SKIP (the stray one, in
        # END SESSION's corner) and then an answer after the guard has passed.
        pygame.event.post(pygame.event.Event(
            pygame.MOUSEBUTTONUP, pos=view.skip_rect().center))
        pygame.event.post(pygame.event.Event(
            pygame.MOUSEBUTTONUP, pos=view._rects[0][2].center))
        # A clock that reads 0.0 as the question appears, then just inside
        # the guard for the first tap, then past it for the second.
        ticks = [0.0, 0.1, debrief_mod._TAP_GUARD_S + 0.1]
        import time
        monkeypatch.setattr(time, "monotonic",
                            lambda: ticks.pop(0) if len(ticks) > 1 else ticks[0])

        answers = debrief_mod.run_debrief_screen(
            pygame.display.get_surface(), [question], "sub")
        assert answers == {"feeling": "good"}   # SKIP would have returned {}
