"""The garage view: its figures (core/garage_data.py), its screen
(core/garage_view.py) and how App reaches it.

The notes are held to the Race Engineer Notes' rule — evidence only — so the
tests that matter say what each line claims and that nothing is claimed when
the timing cannot back it up.
"""
import os

import pygame
import pytest

from core.app import App
from core.garage_data import build_garage, field_counts, fmt_lap
from core.telemetry_model import TelemetryData


def _field(n=20, player=15, status=None, start=87.2, step=0.1):
    status = status or {}
    return [{"position": i + 1, "name": f"DRIVER{i + 1}",
             "best_lap": start + i * step, "idx": i,
             "driver_status": status.get(i, 0)} for i in range(n)]


# ---------------------------------------------------------------- figures

class TestNotes:
    def test_gap_to_p1(self):
        g = build_garage(_field(), player_idx=5, position=6)
        assert g["notes"][0] == "P6 — 0.500 s off P1 (DRIVER1)."

    def test_provisional_pole_says_by_how_much(self):
        g = build_garage(_field(), player_idx=0, position=1)
        assert g["notes"][0] == "Provisional P1 — 0.100 s clear of DRIVER2."

    def test_drop_zone_in_q1(self):
        g = build_garage(_field(), player_idx=15, position=16, total_cars=20,
                         session_type_raw=5)
        assert g["cutoff"] == 15 and g["segment"] == "Q2"
        assert "In the drop zone — 0.100 s short of P15 (DRIVER15) to make Q2." \
            in g["notes"]

    def test_through_in_q2_names_the_car_on_the_bubble(self):
        g = build_garage(_field(15), player_idx=8, position=9, total_cars=15,
                         session_type_raw=6)
        assert g["cutoff"] == 10
        assert "Through to Q3 for now — 0.200 s clear of P11 (DRIVER11)." \
            in g["notes"]

    def test_practice_has_no_cutoff_and_names_the_car_ahead(self):
        g = build_garage(_field(), player_idx=5, position=6, session_type_raw=1)
        assert g["cutoff"] == 0
        assert "P5 is 0.100 s up the road (DRIVER5)." in g["notes"]

    def test_theoretical_rank_only_when_it_beats_where_you_are(self):
        g = build_garage(_field(), player_idx=15, position=16,
                         theoretical=87.75)
        assert any("that would be P7" in n for n in g["notes"])
        # Inside the margin of the real best: not worth a line.
        g = build_garage(_field(), player_idx=15, position=16,
                         theoretical=88.69)
        assert not any("best sectors" in n for n in g["notes"])

    def test_no_lap_yet_claims_nothing_about_gaps(self):
        rows = _field()
        rows[15]["best_lap"] = 0.0
        g = build_garage(rows, player_idx=15, position=16, total_cars=20,
                         session_type_raw=5)
        assert g["notes"][0] == "No lap time set yet."
        assert not any("drop zone" in n or "off P1" in n for n in g["notes"])

    def test_field_state(self):
        g = build_garage(_field(status={0: 1, 1: 1, 2: 3, 3: 2}),
                         player_idx=15, position=16)
        assert g["notes"][-1] == ("On track: 2 on flying laps, 1 on an out-lap, "
                                  "1 on an in-lap.")

    def test_quiet_track(self):
        g = build_garage(_field(), player_idx=15, position=16)
        assert g["notes"][-1] == "Nobody on a timed lap right now."


def test_field_counts_leave_the_player_out():
    rows = _field(status={0: 1, 15: 1})
    assert field_counts(rows, player_idx=15)["flying"] == 1


def test_gaps_are_to_p1_and_unset_laps_have_none():
    rows = _field()
    rows[3]["best_lap"] = 0.0
    g = build_garage(rows, player_idx=15, position=16)
    assert g["rows"][1]["gap"] == pytest.approx(0.1)
    assert g["rows"][3]["gap"] == 0.0


def test_fmt_lap():
    assert fmt_lap(87.812) == "1:27.812"
    assert fmt_lap(0.0) == "--"


# ---------------------------------------------------------------- screen

@pytest.fixture
def _pygame():
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    pygame.init()
    from dashboard.widgets import fonts
    fonts.clear_cache()
    yield
    pygame.quit()


def test_the_view_renders_without_a_map_or_timing(_pygame):
    from core.garage_view import GarageView
    v = GarageView(800, 480)
    v.live_update(TelemetryData(session_type="practice"), None)
    surf = pygame.Surface((800, 480))
    v.render(surf)
    assert v.tap((10, 10)) is True


# ---------------------------------------------------------------- App

class _FakeSource:
    def connect(self): pass
    def read(self): return TelemetryData()
    def disconnect(self): pass


class _FakeLogger:
    lap_count = 3
    active_file = "session_x.csv"


class _Card:
    """Stands in for the SESSION SO FAR card: any tap dismisses it."""
    def tap(self, pos): return True


class _Manager:
    def reset_touch(self): pass


@pytest.fixture
def app(_pygame, monkeypatch):
    a = App(_FakeSource(), show_session_summary=True)
    a._session_logger = _FakeLogger()
    monkeypatch.setattr(a, "_show_summary_for",
                        lambda path, caption="": setattr(a, "_summary_view",
                                                         _Card()))
    return a


def _garage(game="f1_25"):
    return TelemetryData(session_type="qualifying", in_pits=True, speed=0.0,
                         game=game)


def test_tapping_past_the_card_opens_the_garage_view(app):
    from core.garage_view import GarageView
    app._maybe_show_pit_card(_garage())
    app._handle_summary_tap((400, 240), _Manager())
    assert isinstance(app._summary_view, GarageView)


def test_tapping_the_garage_view_closes_it(app):
    app._maybe_show_pit_card(_garage())
    app._handle_summary_tap((400, 240), _Manager())
    app._handle_summary_tap((400, 240), _Manager())
    assert app._summary_view is None


def test_driving_away_from_the_card_does_not_open_it(app):
    app._maybe_show_pit_card(_garage())
    app._dismiss_summary(_Manager())       # the drive-away path
    assert app._summary_view is None
    # …and does not leave it armed for the next card, e.g. a pause summary.
    app._summary_view = _Card()
    app._handle_summary_tap((400, 240), _Manager())
    assert app._summary_view is None


def test_other_games_keep_the_card_alone(app):
    app._maybe_show_pit_card(_garage(game="pcars2"))
    app._handle_summary_tap((400, 240), _Manager())
    assert app._summary_view is None
