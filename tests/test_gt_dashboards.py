"""The GT boards (tools/build_gt_layouts.py, dashboard/widgets/gt_tiles.py).

The layouts serve Forza Motorsport and Project CARS 2 under one car class, so
the rules that decide what a tile shows when a game does not report its
first choice are the part worth pinning down.
"""

import json
import os
import subprocess
import sys

import pygame
import pytest

from core.session_history import SessionHistory
from core.telemetry_model import TelemetryData
from dashboard.widgets import tile_sources as TS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIGS = os.path.join(ROOT, "src", "dashboard", "configs")


def _tick(session, **kw):
    session.update(TelemetryData(**kw))


# ── Source selection ────────────────────────────────────────────────────────

def test_first_reported_source_wins():
    pc2 = TelemetryData(gap_ahead=1.284, last_lap=91.0)
    fm = TelemetryData(gap_ahead=0.0, last_lap=91.0)
    assert TS.resolve(["gap_ahead", "last_lap"], pc2, None).caption == "AHEAD"
    # Forza sends no gaps: the tile reads the next source rather than a zero.
    assert TS.resolve(["gap_ahead", "last_lap"], fm, None).caption == "LAST LAP"


def test_no_reported_source_draws_the_first_caption_over_a_dash():
    r = TS.resolve(["gap_behind", "theoretical"], TelemetryData(), SessionHistory())
    assert r.caption == "BEHIND" and r.value == TS.DASH


def test_forza_fuel_is_a_percentage():
    d = TelemetryData(game="fm", fuel_remaining=48.0, fuel_capacity=100.0)
    assert TS.resolve(["fuel"], d, None).caption == "FUEL %"
    assert TS.resolve(["fuel"], TelemetryData(game="pcars2", fuel_remaining=42.7,
                                               fuel_capacity=100.0), None).caption == "FUEL L"


def test_fuel_laps_are_derived_where_the_game_reports_none():
    s = SessionHistory()
    s._fuel_burns = [3.0, 3.2, 3.1]
    d = TelemetryData(fuel_remaining=31.0, fuel_capacity=100.0)
    assert TS.fuel_laps_left(d, s) == pytest.approx(10.0)
    assert TS.resolve(["fuel"], d, s).foot_value == "10.0"


def test_pit_window_says_no_stop_when_the_fuel_reaches_the_flag():
    s = SessionHistory()
    s._fuel_burns = [3.0]
    d = TelemetryData(fuel_remaining=40.0, fuel_capacity=100.0, total_laps=15,
                      lap_number=6)
    assert TS.resolve(["pit_window"], d, s).value == "NO STOP"


def test_pit_window_closes_to_its_last_lap_when_one_tank_cannot_reach_the_flag():
    s = SessionHistory()
    s._fuel_burns = [3.0]
    # 30 L left = 10 laps; 40 to go; a full 60 L tank = 20 laps.
    d = TelemetryData(fuel_remaining=30.0, fuel_capacity=60.0, total_laps=45,
                      lap_number=6)
    r = TS.resolve(["pit_window"], d, s)
    assert r.value == "Lap 15–15"[:6] + "15" or r.value.startswith("Lap")
    assert r.value == "Lap 15"     # run the tank dry, then go

    assert r.foot_label == "ADD AT STOP"


def test_gap_trend_words_follow_whose_gap_it_is():
    s = SessionHistory()
    s.gap_ahead_change, s.gap_behind_change = -0.12, -0.08
    d = TelemetryData(gap_ahead=1.2, gap_behind=0.4)
    ahead = TS.resolve(["gap_ahead"], d, s)
    behind = TS.resolve(["gap_behind"], d, s)
    assert "closing" in ahead.foot_value and ahead.foot_colour == "green"
    # The car behind closing on you is bad news.
    assert "losing" in behind.foot_value and behind.foot_colour == "red"
    assert behind.colour == "amber"           # under a second


def test_lap_time_turns_red_on_the_drivers_verdict_too():
    s = SessionHistory()
    _tick(s, lap_number=3, lap_time=10.0)
    s.set_lap_invalid(3)
    r = TS.resolve(["lap_time"], TelemetryData(lap_number=3, lap_time=12.0), s)
    assert r.caption == "LAP INVALID" and r.border == "red"


@pytest.mark.parametrize("t, band", [(0, "none"), (40, "cold"), (86, "ok"),
                                     (94, "warm"), (106, "hot")])
def test_tyre_bands_match_the_design(t, band):
    assert TS.tyre_band(t, 60, 105) == band


def test_speed_caption_names_the_unit():
    from dashboard.widgets import units
    try:
        units.set_unit_system("imperial")
        r = TS.resolve(["speed"], TelemetryData(speed=160.9), None)
        assert (r.caption, r.value) == ("SPEED MPH", "100")
        units.set_unit_system("metric")
        assert TS.resolve(["speed"], TelemetryData(), None).caption == "SPEED KM/H"
    finally:
        units.set_unit_system(units.DEFAULT_UNITS)


def test_alerts_most_urgent_first():
    assert TS.alert_state(TelemetryData(flag="red", pit_limiter=True)).kind == "red"
    assert TS.alert_state(TelemetryData(flag="yellow", pit_limiter=True)).kind == "pit"
    assert TS.alert_state(TelemetryData(flag="yellow", safety_car="sc")).kind == "sc"
    assert TS.alert_state(TelemetryData(flag="green")) is None


def test_pit_limiter_banner_reads_speed_against_the_limit():
    a = TS.alert_state(TelemetryData(pit_limiter=True, speed=59.0, pit_speed_limit=60.0))
    assert a.sub == "59 / 60"


def test_header_time_left_falls_back_to_position():
    d = TelemetryData(position=3, total_cars=20)
    assert TS.header_slot("time_left", d, None) is None
    assert TS.header_slot("pos", d, None) == ("POS", "P3", "/ 20")


def test_lap_label_shows_the_total_only_in_a_race():
    assert TS.lap_label(TelemetryData(lap_number=6, total_laps=15,
                                      session_type="race")) == "6 / 15"
    assert TS.lap_label(TelemetryData(lap_number=6, total_laps=15,
                                      session_type="practice")) == "6"


def test_aids_are_reported_only_when_set():
    assert TS.aid_cells(TelemetryData()) == []
    assert [c[0] for c in TS.aid_cells(TelemetryData(tc_level=2, abs_level=3))] == ["TC", "ABS"]


# ── SessionHistory derivations ──────────────────────────────────────────────

def test_fuel_per_lap_is_the_median_burn_and_ignores_a_refuel():
    s = SessionHistory()
    _tick(s, lap_number=1, lap_time=5.0, fuel_remaining=50.0)
    _tick(s, lap_number=2, lap_time=0.2, last_lap=90.0, fuel_remaining=47.0)
    _tick(s, lap_number=3, lap_time=0.2, last_lap=90.0, fuel_remaining=44.2)
    _tick(s, lap_number=4, lap_time=0.2, last_lap=90.0, fuel_remaining=80.0)  # stop
    assert s.fuel_per_lap == pytest.approx(2.9)


def test_gap_change_needs_the_same_place_twice():
    s = SessionHistory()
    _tick(s, lap_number=1, lap_time=5.0)
    _tick(s, lap_number=2, lap_time=0.2, last_lap=90.0, position=4, gap_ahead=1.5)
    assert s.gap_ahead_change is None
    _tick(s, lap_number=3, lap_time=0.2, last_lap=90.0, position=4, gap_ahead=1.3)
    assert s.gap_ahead_change == pytest.approx(-0.2)
    _tick(s, lap_number=4, lap_time=0.2, last_lap=90.0, position=3, gap_ahead=2.0)
    assert s.gap_ahead_change is None          # a different car ahead now


def test_valid_lap_count_and_best_lap_number_follow_the_driver():
    s = SessionHistory()
    _tick(s, lap_number=1, lap_time=5.0)
    _tick(s, lap_number=2, lap_time=0.2, last_lap=90.0)
    _tick(s, lap_number=3, lap_time=0.2, last_lap=89.0)
    assert (s.laps_valid, s.laps_done, s.best_lap_num) == (2, 2, 2)
    s.set_lap_invalid(2)
    assert (s.laps_valid, s.best_lap_num) == (1, 1)


def test_stint_is_timed_on_one_clock():
    s = SessionHistory()
    _tick(s, speed=100.0)                          # wall clock: no game clock yet
    _tick(s, speed=100.0, session_elapsed=600.0)   # the game's clock appears
    _tick(s, speed=100.0, session_elapsed=630.0)
    assert s.stint_time == pytest.approx(30.0)


def test_leaving_the_pits_starts_a_new_stint():
    s = SessionHistory()
    _tick(s, speed=100.0, session_elapsed=100.0)
    _tick(s, speed=60.0, session_elapsed=500.0, in_pits=True)
    _tick(s, speed=80.0, session_elapsed=530.0)
    _tick(s, speed=80.0, session_elapsed=545.0)
    assert s.stint_time == pytest.approx(15.0)


# ── Layouts ─────────────────────────────────────────────────────────────────

def test_gt_layouts_are_up_to_date_with_the_generator():
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_gt_layouts.py"),
                        "--check"], capture_output=True, text=True)
    assert r.returncode == 0, ("GT layouts are stale — run "
                               "tools/build_gt_layouts.py\n" + r.stdout)


def _gt_configs():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import build_gt_layouts
    # The rim set (rim/…) has its own rules — see the rim-board test.
    return sorted(k for k in build_gt_layouts.layouts() if not k.startswith("rim/"))


@pytest.fixture
def _pygame():
    pygame.init()
    screen = pygame.display.set_mode((800, 480))
    from dashboard.widgets import fonts
    fonts.clear_cache()
    yield screen
    pygame.quit()


@pytest.mark.parametrize("stem", _gt_configs())
@pytest.mark.parametrize("shift_lights", [True, False])
def test_every_gt_layout_renders_for_every_game(_pygame, stem, shift_lights):
    from core.dashboard_manager import DashboardManager
    for game, extra in (("fm", dict(fuel_capacity=100.0, fuel_remaining=48.0)),
                        ("pcars2", dict(gap_ahead=1.2, gap_behind=0.4,
                                        tyre_pressure=(27.0,) * 4, total_laps=15,
                                        brake_temp=(400.0,) * 4, water_temp=90.0)),
                        ("gt7", {})):
        mgr = DashboardManager(800, 480, force_config=os.path.join(CONFIGS, f"{stem}.json"),
                               show_shift_lights=shift_lights)
        mgr.update(TelemetryData(game=game, car_class="gt3", gear="4", speed=180.0,
                                 rpm=7000, max_rpm=9000, lap_number=3, lap_time=40.0,
                                 tyre_temp=(85.0,) * 4, session_type="race",
                                 flag="yellow", **extra))
        mgr.render(_pygame)


def test_hidden_shift_lights_reflow_the_layout(tmp_path, _pygame):
    from dashboard.config_dashboard import ConfigDashboard
    path = os.path.join(CONFIGS, "gt3_race.json")
    shown = ConfigDashboard(path, 800, 480)
    hidden = ConfigDashboard(path, 800, 480, hide_types={"ShiftLightsWidget"})
    gear = lambda d: next(w for w in d._widgets if type(w).__name__ == "GearTileWidget")
    assert gear(hidden).y < gear(shown).y
    # The wheel shows the revs: switching the strip off must not bring them
    # back as a bar in the gear tile.
    assert not gear(hidden)._rev_bar and not gear(shown)._rev_bar
    assert shown.own_flag_banner


def test_gt_configs_declare_the_skin_and_header_banner():
    for stem in _gt_configs():
        with open(os.path.join(CONFIGS, f"{stem}.json")) as f:
            cfg = json.load(f)
        assert cfg["skin"] == "gt" and cfg["flag_banner"] == "header"


def test_pit_window_spans_first_to_last_possible_lap():
    s = SessionHistory()
    s._fuel_burns = [3.0]
    # 30 L left = 10 laps; 20 to go; a full 60 L tank = 20 laps.
    d = TelemetryData(fuel_remaining=30.0, fuel_capacity=60.0, total_laps=25,
                      lap_number=6)
    assert TS.resolve(["pit_window"], d, s).value == "Lap 6\u201315"


# ── F1 / F2 boards ──────────────────────────────────────────────────────────

def test_drs_footer_says_available_ahead_and_under_threat_behind():
    d = TelemetryData(gap_ahead=0.684, gap_behind=0.812, number_ahead=16,
                      number_behind=44, drs_available=True)
    ahead = TS.resolve(["gap_ahead_drs"], d, None)
    behind = TS.resolve(["gap_behind_drs"], d, None)
    assert (ahead.caption, ahead.foot_label, ahead.foot_value) == ("AHEAD #16", "DRS", "Available")
    assert (behind.caption, behind.foot_label, behind.foot_value) == (
        "BEHIND #44", "DRS RANGE", "Under threat")
    assert behind.foot_colour == "red"


def test_out_of_drs_range_the_gap_tiles_read_the_trend():
    s = SessionHistory()
    s.gap_behind_change = 0.15
    r = TS.resolve(["gap_behind_drs"], TelemetryData(gap_behind=1.42), s)
    assert r.foot_label == "PER LAP" and "pulling away" in r.foot_value


def test_boost_footer_follows_the_2026_car():
    d = TelemetryData(gap_ahead=0.6, boost_active=True)
    r = TS.resolve(["gap_ahead_boost"], d, None)
    assert (r.foot_label, r.foot_value, r.foot_colour) == ("BOOST", "Active", "blue")


def test_fuel_margin_is_signed_and_names_the_mix():
    r = TS.resolve(["fuel_margin"], TelemetryData(fuel_delta_laps=0.4, fuel_mix=1), None)
    assert (r.value, r.colour, r.foot_value) == ("+0.4", "green", "Standard")
    short = TS.resolve(["fuel_margin"], TelemetryData(fuel_delta_laps=-0.3), None)
    assert short.colour == "red" and short.foot_label == "LAPS"
    # A game with no margin falls through to the plain fuel tile.
    assert TS.resolve(["fuel_margin", "fuel"], TelemetryData(fuel_remaining=40.0,
                      fuel_capacity=100.0), None).caption.startswith("FUEL")


def test_an_f1_margin_is_never_read_as_laps_of_fuel():
    s = SessionHistory()
    s._fuel_burns = [2.0]
    d = TelemetryData(fuel_remaining=20.0, fuel_laps_remaining=0.4, fuel_delta_laps=0.4)
    assert TS.fuel_laps_left(d, s) == pytest.approx(10.0)


def test_laps_to_go_excludes_the_lap_under_way():
    r = TS.resolve(["laps_to_go"], TelemetryData(lap_number=18, total_laps=58), None)
    assert r.value == "40"


def test_gap_to_pole_from_the_field():
    parts = [{"best_lap": 77.253}, {"best_lap": 77.441}]
    s = SessionHistory()
    s.best_lap = 77.441
    r = TS.resolve(["gap_to_pole"], TelemetryData(participants=parts, position=2), s)
    assert (r.value, r.foot_value) == ("+0.188", "P2")
    s.best_lap = 77.253
    assert TS.resolve(["gap_to_pole"], TelemetryData(participants=parts), s).value == "POLE"
    # No field (not an F1 source): the next source answers.
    assert TS.resolve(["gap_to_pole", "theoretical"], TelemetryData(), s).caption \
        == "GAP TO POLE"


def test_bias_and_diff_only_when_reported():
    assert TS.resolve(["brake_bias"], TelemetryData(brake_bias=56), None).value == "56"
    assert TS.resolve(["diff"], TelemetryData(), None).value == TS.DASH
    assert TS.resolve(["diff"], TelemetryData(diff_on_throttle=55), None).value == "55"


def test_ers_tile_reads_deploy_left_and_harvest():
    d = TelemetryData(ers_stored_energy=0.62, ers_deploy_mode=1,
                      ers_deployed_lap=1.6e6, ers_harvested_lap=2.1e6)
    ers = TS.ers_reading(d, "ers")
    assert (ers["caption"], ers["foot_value"]) == ("ERS · MEDIUM", "2.4 MJ")
    bat = TS.ers_reading(d, "battery")
    assert (bat["caption"], bat["foot_value"]) == ("BATTERY", "2.1 MJ")


@pytest.mark.parametrize("kw, expected", [
    ({}, ("DRS", "dim")), ({"drs_available": True}, ("DRS", "out")),
    ({"drs_active": True}, ("DRS OPEN", "fill")),
])
def test_drs_chip(kw, expected):
    assert TS.chip_state("drs", TelemetryData(**kw))[:2] == expected


@pytest.mark.parametrize("kw, style", [
    ({}, "dim"), ({"active_aero_available": True}, "out"),
    ({"active_aero_mode": "straight"}, "fill"),
])
def test_s_mode_chip_reads_like_drs(kw, style):
    # Straight mode is what the driver opens; corner mode is the car's
    # normal state and gets no label of its own.
    assert TS.chip_state("aero", TelemetryData(**kw))[:2] == ("S MODE", style)


def test_boost_chip():
    assert TS.chip_state("boost", TelemetryData(boost_available=True))[:2] == ("BOOST", "out")
    assert TS.chip_state("boost", TelemetryData(boost_active=True))[:2] == ("BOOST", "fill")


def test_compound_badges():
    assert TS.compound_badge("Medium") == ("M", "amber")
    assert TS.compound_badge("") is None


def test_f1_boards_are_views_of_their_own_class_only():
    from core.dashboard_manager import _configs_for_class
    names = lambda c: {os.path.basename(p) for p in _configs_for_class(c)}
    assert {"formula1_raceboard.json", "formula1_qualiboard.json"} <= names("formula1")
    assert "formula1_2026_raceboard.json" not in names("formula1")
    assert {"formula1_2026_raceboard.json", "f2_raceboard.json"}.isdisjoint(
        names("formula1")) and "f2_raceboard.json" in names("f2")


def test_f1_boards_are_the_default_until_another_theme_is_chosen():
    from core.dashboard_manager import _resolve_config
    for cls in ("formula1", "formula1_2026", "f2"):
        for session in ("race", "qualifying", "practice", "hotlap"):
            assert "board" in os.path.basename(_resolve_config(cls, session, False))
            cockpit = _resolve_config(cls, session, False,
                                      {cls: {"theme": "Cockpit"}})
            assert "board" not in os.path.basename(cockpit)


# ── The pit takeover in the board look ─────────────────────────────────────

def test_board_pit_limiter_states():
    from core.pit_approach import PIT_APPROACH, PIT_LANE
    from dashboard.widgets import board_pit
    assert board_pit.limiter_state(PIT_LANE, True, 0)[:2] == ("PIT LIMITER ON", "fill")
    assert board_pit.limiter_state(PIT_APPROACH, False, 0)[1] == "out"
    # Off in the lane pulses between filled and outlined.
    assert {board_pit.limiter_state(PIT_LANE, False, t)[1] for t in (0, 400)} == {"fill", "out"}


@pytest.mark.parametrize("cfg, board", [("formula1_raceboard", True),
                                        ("gt3_race", True),
                                        ("formula1_race", False)])
def test_pit_takeover_follows_the_board(_pygame, monkeypatch, cfg, board):
    from core.dashboard_manager import DashboardManager
    from dashboard.widgets import board_pit, pit_overlay
    calls = []
    monkeypatch.setattr(board_pit, "draw_board_pit_overlay",
                        lambda *a, **k: calls.append("board"))
    monkeypatch.setattr(pit_overlay, "draw_pit_overlay",
                        lambda *a, **k: calls.append("theme"))
    mgr = DashboardManager(800, 480, force_config=os.path.join(CONFIGS, f"{cfg}.json"))
    mgr.update(TelemetryData(game="f1_25", car_class="formula1", pit_limiter=True,
                             in_pits=True, speed=58.0, gear="2", pit_speed_limit=60.0))
    mgr.render(_pygame)
    assert calls == ["board" if board else "theme"]


def test_board_pit_overlay_draws_in_the_board_look_and_restores_the_theme(_pygame):
    from core.pit_approach import PIT_LANE
    from dashboard.widgets import board_pit, design_system as DS, fonts
    before = (DS.BG, fonts.current_family())
    assert board_pit.draw_board_pit_overlay(_pygame, PIT_LANE, 58.0, "2", 60.0, True)
    assert (DS.BG, fonts.current_family()) == before


# ── Standings (qualifying board) ───────────────────────────────────────────

def _field(n):
    return [{"position": i, "name": f"D{i}", "best_lap": 77.0 + i / 10} for i in range(1, n + 1)]


def test_standings_keep_p1_and_the_cars_around_you():
    rows = TS.standings_rows(_field(20), 12, 6)
    assert [p for p, _, _ in rows] == [1, 10, 11, 12, 13, 14]
    # The skipped positions are marked once, on the row after the gap.
    assert [g for _, _, g in rows] == [False, True, False, False, False, False]


def test_standings_near_the_top_need_no_gap_marker():
    rows = TS.standings_rows(_field(20), 2, 6)
    assert [p for p, _, _ in rows] == [1, 2, 3, 4, 5, 6]
    assert not any(g for _, _, g in rows)


def test_standings_without_a_position_show_the_top():
    assert [p for p, _, _ in TS.standings_rows(_field(4), 0, 6)] == [1, 2, 3, 4]
    assert TS.standings_rows([], 5, 6) == []


def test_gap_to_pole_uses_your_row_in_the_field():
    s = SessionHistory()
    s.best_lap = 79.0                # the session's own figure disagrees
    d = TelemetryData(participants=_field(10), position=4)
    assert TS.resolve(["gap_to_pole"], d, s).value == "+0.300"


def test_qualifying_board_shows_standings_and_the_hotlap_board_the_laps():
    for cls in ("formula1", "formula1_2026", "f2"):
        with open(os.path.join(CONFIGS, f"{cls}_qualiboard.json")) as f:
            q = {w["type"] for w in json.load(f)["widgets"]}
        with open(os.path.join(CONFIGS, f"{cls}_hotlapboard.json")) as f:
            h = {w["type"] for w in json.load(f)["widgets"]}
        assert "StandingsTileWidget" in q and "LapHistoryTileWidget" not in q
        assert "LapHistoryTileWidget" in h and "StandingsTileWidget" not in h


def test_f1_boards_show_revs_as_a_number_not_a_bar():
    for stem in ("formula1_raceboard", "formula1_2026_qualiboard", "f2_hotlapboard"):
        with open(os.path.join(CONFIGS, f"{stem}.json")) as f:
            gear = next(w for w in json.load(f)["widgets"] if w["type"] == "GearTileWidget")
        assert gear.get("rpm") is True and not gear.get("rev_bar")


def test_every_board_but_endurance_carries_the_pedals():
    for stem in _gt_configs():
        with open(os.path.join(CONFIGS, f"{stem}.json")) as f:
            types = [w["type"] for w in json.load(f)["widgets"]]
        assert ("PedalsTileWidget" in types) == ("endurance" not in stem), stem


def _board_configs():
    stems = list(_gt_configs())
    for cls in ("formula1", "formula1_2026", "f2"):
        stems += [f"{cls}_{v}" for v in ("raceboard", "qualiboard", "hotlapboard")]
    return stems


def _best_sources(w):
    srcs = list(w.get("sources", [])) + list(w.get("fallback", []))
    return [s for s in srcs if s.startswith("best_lap")]


def test_every_board_starts_its_bottom_row_with_the_timing_block():
    # Sectors, lap time, best lap — together and in the same place on every
    # tile board; the best lap appears nowhere else.
    for stem in _board_configs():
        with open(os.path.join(CONFIGS, f"{stem}.json")) as f:
            widgets = json.load(f)["widgets"]
        row_y = next(w["y"] for w in widgets if w["type"] == "SectorTileWidget")
        row = sorted((w for w in widgets if w["y"] == row_y
                      and w["type"] != "BatteryTileWidget"), key=lambda w: w["x"])
        assert row[0]["type"] == "SectorTileWidget", stem
        assert row[1]["sources"][0].startswith("lap_time"), stem
        assert row[2]["sources"][0].startswith("best_lap"), stem
        assert [w["x"] for w in row[:3]] == [8, 184, 352], stem
        holders = [w for w in widgets if _best_sources(w)]
        assert holders == [row[2]], stem


def test_the_delta_tile_carries_no_footer():
    s = SessionHistory()
    s.best_lap = 80.0
    for name in ("delta", "delta_best", "delta_last", "delta_predicted"):
        r = TS.resolve([name], TelemetryData(delta=-0.2), s)
        assert r.value == "−0.200" and not r.foot_label and not r.foot_value


def test_qualifying_best_lap_reads_against_pole():
    s = SessionHistory()
    d = TelemetryData(participants=_field(10), position=4)
    r = TS.resolve(["best_lap_pole", "best_lap_pos"], d, s)
    assert r.caption == "BEST LAP" and r.foot_label == "TO POLE"
    assert r.foot_value == "+0.300"
    # No field (GT games): the plain best lap with its position stands in.
    r = TS.resolve(["best_lap_pole", "best_lap_pos"], TelemetryData(position=4), s)
    assert r.foot_label == "POSITION"


def test_only_the_f1_hotlap_boards_trade_the_tyres_for_the_corner_ahead():
    # Over a run of hot laps the tyres hold one temperature; F1 time trial
    # spends the column on the map and the record. Forza / GT keep tyres.
    for stem in _board_configs():
        with open(os.path.join(CONFIGS, f"{stem}.json")) as f:
            widgets = json.load(f)["widgets"]
        types = {w["type"] for w in widgets}
        f1_hotlap = (stem.endswith("_hotlapboard")
                     and stem.split("_hotlapboard")[0] in ("formula1", "formula1_2026", "f2"))
        assert ("MiniMapTileWidget" in types) == f1_hotlap, stem
        assert ("TyreTileWidget" not in types) == f1_hotlap, stem
        if f1_hotlap:
            assert any(w.get("sources") == ["to_beat"] for w in widgets), stem


def test_to_beat_reads_this_session_against_the_best_here():
    s = SessionHistory()
    r = TS.resolve(["to_beat"], TelemetryData(), s)
    assert r.value == TS.DASH and r.foot_label == "NO EARLIER SESSION HERE"
    s.to_beat = 80.0
    r = TS.resolve(["to_beat"], TelemetryData(), s)
    assert r.value == "1:20.000" and r.foot_value == TS.DASH
    s.best_lap = 80.4
    r = TS.resolve(["to_beat"], TelemetryData(), s)
    assert r.foot_label == "TODAY" and r.foot_value == "+0.400"
    s.best_lap = 79.7
    r = TS.resolve(["to_beat"], TelemetryData(), s)
    # Still the target as the figure — today's best has its own tile.
    assert r.value == "1:20.000" and r.foot_label == "BEATEN"
    assert r.foot_value == "−0.300" and r.foot_colour == "green"


def test_hybrid_f1_boards_carry_a_battery_tile_across_the_foot():
    for cls, hybrid in (("formula1", True), ("formula1_2026", True), ("f2", False)):
        for view in ("raceboard", "qualiboard", "hotlapboard"):
            with open(os.path.join(CONFIGS, f"{cls}_{view}.json")) as f:
                widgets = json.load(f)["widgets"]
            bats = [w for w in widgets if w["type"] == "BatteryTileWidget"]
            assert len(bats) == (1 if hybrid else 0), (cls, view)
            # One home for the charge.
            assert not any(w["type"] == "ERSTileWidget" for w in widgets), (cls, view)
            gear = next(w for w in widgets if w["type"] == "GearTileWidget")
            assert "battery" not in gear
            if hybrid:
                bat = bats[0]
                assert bat["width"] == 784 and bat["y"] + bat["height"] <= 476
                assert "no_shift_lights" not in bat
                others = [w for w in widgets if w is not bat]
                # Nothing overlaps it, with or without the shift lights.
                assert all(w["y"] + w["height"] < bat["y"] for w in others
                           if w["type"] != "ShiftLightsWidget"), (cls, view)
                assert all(w["no_shift_lights"].get("y", w["y"])
                           + w["no_shift_lights"].get("height", w["height"]) < bat["y"]
                           for w in others if "no_shift_lights" in w), (cls, view)


def test_battery_colour_is_the_level_not_the_flow(_pygame):
    from dashboard.widgets import gt_tiles
    from dashboard.widgets import design_system as DS
    B = gt_tiles.BatteryTileWidget
    assert B.level_colour(0.62) == DS.GREEN
    assert B.level_colour(0.20) == DS.AMBER
    assert B.level_colour(0.10) == DS.RED
    surf = pygame.Surface((784, 28))
    w = B(0, 0, 784, 28)
    w.update(TelemetryData(ers_stored_energy=0.62, ers_flow="deploy"))
    w.draw(surf)
    deploying = pygame.image.tostring(surf, "RGB")
    # Deploying adds the word at the right end; the cells stay green.
    w.update(TelemetryData(ers_stored_energy=0.62, ers_flow=""))
    surf.fill((0, 0, 0))
    w.draw(surf)
    idle = pygame.image.tostring(surf, "RGB")
    assert deploying != idle
    green = tuple(DS.GREEN[:3])
    assert green in {tuple(surf.get_at((x, 14))[:3]) for x in range(0, 700)}


def test_ers_mode_tile_reads_the_mode_and_what_is_left_to_deploy():
    d = TelemetryData(ers_deploy_mode=3, ers_deployed_lap=1.6e6)
    r = TS.resolve(["ers_mode"], d, SessionHistory())
    assert (r.value, r.colour, r.foot_label, r.foot_value) == \
        ("OVERTAKE", "amber", "DEPLOY", "2.4 MJ")


def test_gear_tile_draws_rpm_without_a_comma(_pygame, monkeypatch):
    from dashboard.widgets import gt_tiles
    seen = []
    real = gt_tiles.text
    monkeypatch.setattr(gt_tiles, "text", lambda f, s, *a, **k: (seen.append(s), real(f, s, *a, **k))[1])
    w = gt_tiles.GearTileWidget(0, 0, 224, 212, rpm=True, chips=["drs"])
    w.update(TelemetryData(gear="5", rpm=11200, max_rpm=13000))
    w.draw(pygame.Surface((224, 212)))
    assert "11200" in seen and "11,200" not in seen


def test_board_pit_header_places_the_stop():
    from core.pit_approach import PIT_APPROACH, PIT_LANE
    from dashboard.widgets.board_pit import header_items
    race = TelemetryData(session_type="race", lap_number=18, total_laps=58,
                         position=5, total_cars=20, pit_lane_time=18.4)
    assert header_items(race, PIT_LANE) == [("LAP", "18/58"), ("POS", "P5/20"),
                                           ("IN LANE", "18.4s")]
    # On the entry road the lane timer has not started.
    assert ("IN LANE", "18.4s") not in header_items(race, PIT_APPROACH)
    quali = TelemetryData(session_type="qualifying", lap_number=6, position=3,
                          session_time_remaining=462.0, pit_lane_time=-1.0)
    # Time left in place of a provisional position; a game with no lane
    # timer (-1) shows none.
    assert header_items(quali, PIT_LANE) == [("LAP", "6"), ("LEFT", "7:42")]
    assert header_items(None, PIT_LANE) == []


def test_setting_watch_reports_changes_not_first_values():
    from dashboard.widgets.setting_change import HOLD_MS, SettingWatch
    w = SettingWatch()
    d = TelemetryData(brake_bias=56, fuel_mix=1, diff_on_throttle=-1)
    assert w.update(d, 0) is None                 # baseline, not a change
    # A value that has not settled is still arriving, not a click: F1's
    # ERS mode reads 0 until the first Car Status packet lands.
    d.ers_deploy_mode = 1
    assert w.update(d, 50) is None
    d.brake_bias = 57
    assert w.update(d, 100) is None               # 56 held only 100 ms
    d.brake_bias = 56
    w.update(d, 200)
    d.brake_bias = 57
    c = w.update(d, 1300)
    assert (c.caption, c.old, c.new, c.step) == ("BRAKE BIAS", "56", "57", "+1")
    # A run of clicks reads from where it began, and restarts the hold.
    d.brake_bias = 58
    c = w.update(d, 1500)
    assert (c.old, c.new, c.step) == ("56", "58", "+2")
    assert w.update(d, 1500 + HOLD_MS - 1) is not None
    assert w.update(d, 1500 + HOLD_MS) is None
    d.fuel_mix = 2
    c = w.update(d, 5000)
    assert (c.caption, c.old, c.new, c.step) == ("FUEL MIX", "STANDARD", "RICH", "")
    # An unreported field (-1) never raises anything.
    w.reset()
    d2 = TelemetryData(diff_on_throttle=-1)
    w.update(d2, 0)
    d2.diff_on_throttle = -1
    assert w.update(d2, 10) is None


def test_rim_boards_hand_speed_gear_and_pedals_to_the_wheel():
    rim_dir = os.path.join(CONFIGS, "rim")
    for cls in ("formula1", "formula1_2026", "f2"):
        for view, centre in (("raceboard", "SpotterTileWidget"),
                             ("qualiboard", "MiniMapTileWidget"),
                             ("hotlapboard", "MiniMapTileWidget")):
            with open(os.path.join(rim_dir, f"{cls}_{view}.json")) as f:
                cfg = json.load(f)
            types = [w["type"] for w in cfg["widgets"]]
            assert centre in types, (cls, view)
            for gone in ("GearTileWidget", "PedalsTileWidget"):
                assert gone not in types, (cls, view)
            assert not any(w.get("sources") == ["speed"] for w in cfg["widgets"])
            assert cfg["name"].endswith(" · Rim")


def test_battery_turns_blue_while_boost_is_earned(_pygame):
    from dashboard.widgets import gt_tiles
    from dashboard.widgets import design_system as DS
    w = gt_tiles.BatteryTileWidget(0, 0, 784, 38)
    colours = lambda: {tuple(surf.get_at((x, 20))[:3]) for x in range(100, 600)}
    surf = pygame.Surface((784, 38))
    w.update(TelemetryData(ers_stored_energy=0.6))
    w.draw(surf)
    assert tuple(DS.GREEN[:3]) in colours() and tuple(DS.BLUE[:3]) not in colours()
    surf.fill((0, 0, 0))
    w.update(TelemetryData(ers_stored_energy=0.6, boost_available=True))
    w.draw(surf)
    assert tuple(DS.BLUE[:3]) in colours() and tuple(DS.GREEN[:3]) not in colours()


def test_laps_read_as_the_games_hud_shows_them():
    """Forza and F1 2017 count the first lap as 0; their HUDs say lap 1.
    The data keeps the game's counter; the display adds the offset."""
    from core.telemetry_model import shown_lap
    fm = TelemetryData(game="fm", lap_number=0, session_type="hotlap")
    assert shown_lap(fm) == 1 and TS.lap_label(fm) == "1"
    f1 = TelemetryData(game="f1_25", lap_number=0)
    assert shown_lap(f1) == 0 and TS.lap_label(f1) == TS.DASH
    race = TelemetryData(game="f1_17", lap_number=17, total_laps=20,
                         session_type="race")
    assert TS.lap_label(race) == "18 / 20"
    assert TS.resolve(["laps_to_go"], race, SessionHistory()).value == "2"
    s = SessionHistory()
    s.best_lap, s.best_lap_num = 80.0, 0
    r = TS.resolve(["best_lap"], TelemetryData(game="fm"), s)
    assert r.foot_value == "1"
