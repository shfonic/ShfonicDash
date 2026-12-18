"""Trying, and adopting, a track map another game already recorded.

The cockpit half of ROADMAP Phase 14. A trial lap is captured exactly like any
recording lap — the recorder's existing arm → cross → drive → cross machinery
does all of it — and the only thing that differs is what REVIEW means: the lap
is scored against the map rather than accepted into a phase.
"""
import json
import math
import os

import pytest

from core.telemetry_model import TelemetryData
from core.track_recorder import State, TrackMap, TrackRecorder

R = 500.0
LEN = 2 * math.pi * R


def _ring(radius=R, n=400):
    return [[radius * math.cos(2 * math.pi * i / n),
             radius * math.sin(2 * math.pi * i / n)] for i in range(n)]


def _map_dict(game="f1_25", track="Ring"):
    return {
        "format_version": 1, "game": game, "track": track,
        "game_track_length_m": LEN,
        "left_edge": _ring(R - 6), "right_edge": _ring(R + 6),
        "sections": [{"type": "corner", "name": "Turn 1",
                      "start_m": 0.0, "end_m": LEN / 2},
                     {"type": "corner", "name": "Turn 2",
                      "start_m": LEN / 2, "end_m": LEN}],
        "pit_lane": [[0.0, 0.0], [10.0, 0.0]],
        "sf_line": {"pos": [R, 0.0], "heading": 1.57},
        "sectors": [{"index": 1, "pos": [0, 0], "lap_dist_m": LEN / 3}],
        "orientation": 30.0,
        "lines": {"formula1": {"racing_line": _ring(), "racing_attempts": 3,
                               "gears": None, "notes": ""}},
    }


def _frame(lap, i, radius=R, n=400):
    return TelemetryData(
        game="f1_17", track="Ring", car_class="formula1_2017", pos_valid=True,
        lap_number=lap, lap_distance=LEN * i / n,
        pos_x=radius * math.cos(2 * math.pi * i / n),
        pos_z=radius * math.sin(2 * math.pi * i / n))


def _drive_trial(rec, radius_at=lambda i: R, n=400):
    """Arm, then drive two laps so one complete lap is captured between
    crossings — the same shape as any recording phase."""
    rec.arm()
    for lap in (1, 2):
        for i in range(n):
            rec.update(_frame(lap, i, radius_at(i), n))
        rec.update(_frame(lap + 1, 0, radius_at(0), n))


@pytest.fixture
def rec():
    r = TrackRecorder()
    r.update(_frame(1, 0))
    return r


# ── Trial lap ────────────────────────────────────────────────────────────────

def test_a_trial_lap_scores_the_map_at_review(rec):
    rec.start_trial(TrackMap.from_dict(_map_dict()))
    assert rec.is_trial
    assert rec.trial_result is None
    _drive_trial(rec)
    assert rec.state == State.REVIEW
    assert rec.trial_result["verdict"] == "match"
    assert len(rec.trial_line) == 400


def test_a_moved_corner_comes_back_partial_and_names_itself(rec):
    rec.start_trial(TrackMap.from_dict(_map_dict()))
    _drive_trial(rec, radius_at=lambda i: R - 60 if 50 <= i < 80 else R)
    res = rec.trial_result
    assert res["verdict"] == "partial"
    assert res["worst"][0]["label"] == "Turn 1"
    assert res["worst"][0]["offset_m"] > 50


def test_a_trial_does_not_look_like_an_untouched_recording(rec):
    """`is_untouched` gates the existing-map prompt — a trial in progress must
    not re-offer it every frame."""
    assert rec.is_untouched
    rec.start_trial(TrackMap.from_dict(_map_dict()))
    assert rec.is_untouched is False
    assert rec.phase_label == "TRY EXISTING MAP"


def test_a_trial_lap_is_never_accepted_into_a_phase(rec):
    rec.start_trial(TrackMap.from_dict(_map_dict()))
    _drive_trial(rec)
    rec.accept()                       # the phase button, pressed anyway
    assert rec.state == State.REVIEW   # still awaiting adopt / reject
    assert rec.left_edge == []


# ── Adopting ─────────────────────────────────────────────────────────────────

def test_adopting_lands_on_the_done_screen_as_this_games_own_map(rec):
    rec.start_trial(TrackMap.from_dict(_map_dict()))
    _drive_trial(rec)
    rec.adopt_trial(source_name="f1-25_ring.json")

    assert rec.is_trial is False
    assert rec.state == State.DONE
    out = rec.build_map()
    assert out.game == "f1_17"            # the live game, not the source's
    assert out.track == "Ring"
    assert list(out.lines) == ["formula1_2017"]
    assert out.orientation == 30.0        # cosmetic rotation travels
    assert out.pit_lane and out.sf_line
    assert len(out.sections) == 2
    assert "f1-25_ring.json" in out.notes


def test_the_adopted_line_is_marked_as_not_driven_here(rec):
    rec.start_trial(TrackMap.from_dict(_map_dict()))
    _drive_trial(rec)
    rec.adopt_trial()
    entry = rec.build_map().lines["formula1_2017"]
    assert len(entry["racing_line"]) == 400
    assert entry["racing_attempts"] == 0   # copied, not driven here
    assert entry["gears"] is None          # gears are never recorded live


def test_adopting_writes_under_the_adopting_games_name(rec, tmp_path):
    rec.start_trial(TrackMap.from_dict(_map_dict()))
    _drive_trial(rec)
    rec.adopt_trial()
    path = rec.save(str(tmp_path))
    assert os.path.basename(path) == "f1-17_ring.json"
    written = json.load(open(path))
    assert written["game"] == "f1_17"


def test_rejecting_starts_a_normal_recording(rec):
    rec.start_trial(TrackMap.from_dict(_map_dict()))
    _drive_trial(rec)
    rec.reject_trial()
    assert rec.is_trial is False
    assert rec.state == State.ARMING
    assert rec.phase_label == "LEFT EDGE"
    assert rec.is_untouched


def test_adopt_without_a_trial_is_a_no_op(rec):
    rec.adopt_trial()
    assert rec.state != State.DONE


# ── The cockpit prompt ───────────────────────────────────────────────────────

@pytest.fixture
def dash_env(tmp_path):
    import pygame
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((800, 480))
    yield tmp_path


def _dash(tracks_dir):
    from dashboard.track_recorder_dashboard import TrackRecorderDashboard
    d = TrackRecorderDashboard(800, 480, tracks_dir=str(tracks_dir))
    d.update(_frame(1, 0))
    return d


def test_another_games_map_is_offered(dash_env):
    (dash_env / "f1-25_ring.json").write_text(json.dumps(_map_dict()))
    d = _dash(dash_env)
    assert d._show_try_prompt() is True
    assert d._foreign_name == "f1-25_ring.json"


def test_this_games_own_map_wins_over_another_games(dash_env):
    """With a map of its own there is nothing to try — the existing EDIT /
    RE-RECORD prompt is the right one."""
    (dash_env / "f1-25_ring.json").write_text(json.dumps(_map_dict()))
    (dash_env / "f1-17_ring.json").write_text(
        json.dumps(_map_dict(game="f1_17")))
    d = _dash(dash_env)
    assert d._show_try_prompt() is False
    assert d._show_prompt() is True


def test_a_different_circuit_is_not_offered(dash_env):
    (dash_env / "f1-25_other.json").write_text(
        json.dumps(_map_dict(track="Somewhere Else")))
    d = _dash(dash_env)
    assert d._show_try_prompt() is False
    assert d._foreign_map is None


def test_record_new_dismisses_the_offer_for_good(dash_env):
    (dash_env / "f1-25_ring.json").write_text(json.dumps(_map_dict()))
    d = _dash(dash_env)
    d._do("record_new")
    d.update(_frame(1, 1))
    assert d._show_try_prompt() is False


def test_the_offer_leads_to_a_verdict_and_an_adoption(dash_env):
    (dash_env / "f1-25_ring.json").write_text(json.dumps(_map_dict()))
    d = _dash(dash_env)
    d._do("try_existing")
    assert d.recorder.is_trial
    _drive_trial(d.recorder)
    assert d._show_verdict() is True
    d._do("adopt_trial")
    assert d.recorder.state == State.DONE
    assert d.recorder.build_map().game == "f1_17"


def test_a_broken_map_file_is_skipped_not_fatal(dash_env):
    (dash_env / "broken.json").write_text("{not json")
    (dash_env / "f1-25_ring.json").write_text(json.dumps(_map_dict()))
    d = _dash(dash_env)
    assert d._show_try_prompt() is True
