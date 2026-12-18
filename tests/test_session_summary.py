"""Tests for core.session_summary — the end-of-session summary screen.

Pi-repo only (drives core/ code, not the shared sessionlog package).
build_summary() is exercised against real CSVs in a tmp logs dir, so the
records index (.sessions.db) is created there and prior-best lookups run
for real. Rendering is smoke-tested onto a plain Surface.
"""
import os

import pygame
import pytest

from core.session_summary import (
    DriveAwayDetector,
    SessionSummaryView,
    build_summary,
)

LAP_HEADER = ('H,lap_num,lap_time,s1,s2,s3,tyre_fl,tyre_fr,tyre_rl,tyre_rr,'
              'tyre_compound,fuel_remaining,fuel_per_lap,position,delta,invalid,rewinds')


def _session_csv(times, track='Monaco', session_type='practice',
                 started='2026-07-07T10:00:00', invalid=None, focus=None):
    invalid = invalid or set()
    rows = [
        'S,version,1',
        f'S,started_at,{started}',
        'S,game,f1_25',
        f'S,session_type,{session_type}',
        'S,car_class,formula1',
        'S,car_name,McLaren',
        f'S,track,{track}',
    ]
    if focus:
        rows.append(f'F,{focus}')
    rows.append(LAP_HEADER)
    for i, t in enumerate(times, start=1):
        inv = 1 if i in invalid else 0
        s1, s2, s3 = round(t * 0.31, 3), round(t * 0.33, 3), round(t * 0.36, 3)
        rows.append(f'L,{i},{t},{s1},{s2},{s3},,,,,,,,,,{inv},0')
    return '\n'.join(rows) + '\n'


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding='utf-8')
    return str(path)


class TestBuildSummary:

    def test_stints_from_compound_column(self, tmp_path):
        rows = [
            'S,version,1', 'S,started_at,2026-07-07T10:00:00',
            'S,game,f1_25', 'S,session_type,practice',
            'S,car_class,formula1', 'S,track,Monaco', LAP_HEADER,
        ]
        for i, (t, cmp_) in enumerate([(91.2, 'Soft'), (90.5, 'Soft'),
                                       (90.9, 'Medium'), (91.4, 'Medium')],
                                      start=1):
            rows.append(f'L,{i},{t},28.0,30.0,{t - 58.0},,,,,{cmp_},,,,,0,0')
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      '\n'.join(rows) + '\n')

        s = build_summary(path)

        assert s['stints'] == [('Soft', 2), ('Medium', 2)]

    def test_no_compounds_means_no_stints(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4]))
        assert build_summary(path)['stints'] == []

    def test_full_summary_from_csv(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4]))
        s = build_summary(path)
        assert s is not None
        assert s['label'] == 'PRACTICE'
        assert s['track'] == 'Monaco'
        assert s['car'] == 'McLaren'
        assert s['laps_total'] == 4
        assert s['laps_clean'] == 4
        assert s['fastest'] == 90.5
        assert s['theo'] is not None
        assert s['grade'] is not None
        assert isinstance(s['notes'], list)
        # The finished session was indexed next to its CSV
        assert os.path.exists(tmp_path / '.sessions.db')

    def test_no_laps_returns_none(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([]))
        assert build_summary(path) is None

    def test_unreadable_file_returns_none(self, tmp_path):
        assert build_summary(str(tmp_path / 'missing.csv')) is None

    def test_prior_best_comes_from_earlier_session_only(self, tmp_path):
        _write(tmp_path, 'session_20260701_1000_practice.csv',
               _session_csv([90.0, 89.5], started='2026-07-01T10:00:00'))
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9]))
        s = build_summary(path)
        assert s['prior_best'] == 89.5
        # The older session holds the combo record
        assert s['overall_best'] == 89.5
        assert s['overall_holds'] is False

    def test_only_session_holds_the_overall_record(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9]))
        s = build_summary(path)
        assert s['overall_best'] == 90.5
        assert s['overall_holds'] is True

    def test_no_history_means_no_prior_best(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9]))
        assert build_summary(path)['prior_best'] is None

    def test_too_few_laps_is_ungraded_but_still_summarised(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2]))
        s = build_summary(path)
        assert s is not None
        assert s['grade'] is None


class TestFocusVerdict:
    def test_clean_focus_met_on_clean_session(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4], focus='clean'))
        v = build_summary(path)['focus_verdict']
        assert v is not None
        assert v['title'] == 'CLEAN LAPS'
        assert v['met'] is True

    def test_clean_focus_missed_with_invalids(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4], invalid={3},
                                   focus='clean'))
        v = build_summary(path)['focus_verdict']
        assert v['met'] is False
        assert '1 invalid' in v['headline']

    def test_faster_focus_beats_prior(self, tmp_path):
        _write(tmp_path, 'session_20260701_1000_practice.csv',
               _session_csv([90.0, 90.2], started='2026-07-01T10:00:00'))
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([89.4, 89.8], focus='faster'))
        v = build_summary(path)['focus_verdict']
        assert v['met'] is True                      # 89.4 < prior 90.0
        assert 'New best' in v['headline']

    def test_just_drive_has_no_verdict(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5], focus='just_drive'))
        assert build_summary(path)['focus_verdict'] is None

    def test_no_focus_no_verdict(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5]))
        assert build_summary(path)['focus_verdict'] is None

    def test_clean_focus_compares_against_previous_session_rate(self, tmp_path):
        # Previous session: laps 3 and 4 invalid → 2/4 clean = 50%.
        _write(tmp_path, 'session_20260701_1000_practice.csv',
               _session_csv([91.2, 90.5, 90.9, 91.4], invalid={3, 4},
                            started='2026-07-01T10:00:00'))
        # This session: all clean → 4/4 = 100%.
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4], focus='clean'))
        v = build_summary(path)['focus_verdict']
        assert v['met'] is True
        assert 'Better than your previous 50% clean' in v['detail']

    def test_focus_verdict_note_leads_race_engineer_notes(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4], focus='clean'))
        s = build_summary(path)
        assert s['notes'][0].startswith('CLEAN LAPS —')


class TestTrackLimitHotspotComparison:
    """Phase C: the corner that dominated the PREVIOUS session's track-limit
    warnings compared against this session's count at that same corner —
    the follow-up to sessionlog.goals' "watch your line" mission.

    build_summary() looks for tracks/ as a SIBLING of the CSV's directory
    (logs/../tracks — see main.py's real layout), so these tests use their
    own logs/ + tracks/ pair nested under tmp_path rather than the plain
    _write(tmp_path, ...) helper the rest of this file uses directly.
    """

    def _setup(self, tmp_path):
        import json
        logs_dir = tmp_path / 'logs'
        tracks_dir = tmp_path / 'tracks'
        logs_dir.mkdir()
        tracks_dir.mkdir()
        (tracks_dir / 'f1_25_monaco.json').write_text(json.dumps({
            'game': 'f1_25', 'track': 'Monaco', 'game_track_length_m': 3337,
            'sections': [{'turn': '1', 'name': 'Sainte Devote', 'type': 'corner',
                         'start_m': 0, 'end_m': 100, 'apex_m': 50}],
        }))
        return logs_dir

    def _session_with_warnings(self, logs_dir, filename, started, n_warnings):
        rows = [
            'S,version,1', f'S,started_at,{started}',
            'S,game,f1_25', 'S,session_type,practice',
            'S,car_class,formula1', 'S,track,Monaco', LAP_HEADER,
            'L,1,91.2,,,,,,,,,,,,,0,0',
            'EH,lap_num,lap_time,type,distance,t,detail',
        ]
        for i in range(n_warnings):
            rows.append(f'E,1,{10.0 + i * 5},track_limit_warning,50,{5.0 + i * 5},')
        (logs_dir / filename).write_text('\n'.join(rows) + '\n')

    def test_fewer_warnings_at_the_hotspot_corner_this_session(self, tmp_path):
        logs_dir = self._setup(tmp_path)
        self._session_with_warnings(logs_dir, 'session_20260701_1000_practice.csv',
                                    '2026-07-01T10:00:00', 3)
        self._session_with_warnings(logs_dir, 'session_20260707_1000_practice.csv',
                                    '2026-07-07T10:00:00', 1)
        path = str(logs_dir / 'session_20260707_1000_practice.csv')

        s = build_summary(path)
        note = next(n for n in s['notes']
                    if 'Sainte Devote' in n and 'down from' in n)
        assert 'down from 3' in note

    def test_clean_this_time_when_previous_had_a_hotspot(self, tmp_path):
        logs_dir = self._setup(tmp_path)
        self._session_with_warnings(logs_dir, 'session_20260701_1000_practice.csv',
                                    '2026-07-01T10:00:00', 3)
        self._session_with_warnings(logs_dir, 'session_20260707_1000_practice.csv',
                                    '2026-07-07T10:00:00', 0)
        path = str(logs_dir / 'session_20260707_1000_practice.csv')

        s = build_summary(path)
        note = next(n for n in s['notes'] if 'Sainte Devote' in n)
        assert 'clean there this time' in note

    def test_no_comparison_without_a_prior_hotspot(self, tmp_path):
        logs_dir = self._setup(tmp_path)
        # Previous session: only 1 warning — below the n>=2 hotspot threshold.
        self._session_with_warnings(logs_dir, 'session_20260701_1000_practice.csv',
                                    '2026-07-01T10:00:00', 1)
        self._session_with_warnings(logs_dir, 'session_20260707_1000_practice.csv',
                                    '2026-07-07T10:00:00', 1)
        path = str(logs_dir / 'session_20260707_1000_practice.csv')

        s = build_summary(path)
        assert not any('down from' in n or 'clean there this time' in n
                       or 'still catching' in n for n in s['notes'])


class TestDriveAwayDetector:

    def test_sustained_speed_triggers(self):
        d = DriveAwayDetector(speed_kmh=30, frames=3)
        assert d.update(80) is False
        assert d.update(80) is False
        assert d.update(80) is True

    def test_blip_resets_the_count(self):
        d = DriveAwayDetector(speed_kmh=30, frames=3)
        d.update(80)
        d.update(80)
        assert d.update(0) is False      # stopped again — reset
        assert d.update(80) is False
        assert d.update(80) is False
        assert d.update(80) is True

    def test_garage_crawl_never_triggers(self):
        d = DriveAwayDetector(speed_kmh=30, frames=3)
        assert not any(d.update(15) for _ in range(20))

    def test_a_paused_game_is_never_driving_away(self):
        """Ending a hotlap from the in-game menu freezes the last packet, so
        the speed field keeps reporting whatever the car was doing. That
        dismissed the summary — and cancelled the queued debrief — about half
        a second after the session closed, leaving the paused dashboard up."""
        d = DriveAwayDetector(speed_kmh=30, frames=3)
        assert not any(d.update(210, True) for _ in range(50))

    def test_resuming_still_dismisses(self):
        """The pause gate must not strand the summary: once the driver is
        actually moving again it dismisses as before."""
        d = DriveAwayDetector(speed_kmh=30, frames=3)
        for _ in range(10):
            d.update(210, True)
        assert d.update(80) is False     # counting starts from the resume
        assert d.update(80) is False
        assert d.update(80) is True


class TestRender:

    @pytest.fixture(autouse=True)
    def _pygame(self):
        pygame.init()
        # Earlier test files cycle pygame.init()/quit(); fonts cached
        # under a previous init are dead and segfault on render.
        from dashboard.widgets import fonts
        fonts.clear_cache()
        yield
        pygame.quit()

    def _surface_has_content(self, surface):
        from dashboard.widgets import design_system as DS
        return any(surface.get_at((x, y))[:3] != DS.BG
                   for x, y in ((40, 30), (40, 140), (400, 140)))

    def test_render_smoke(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4], invalid={4}))
        summary = build_summary(path)
        surface = pygame.Surface((800, 480))
        SessionSummaryView(summary).render(surface)
        assert self._surface_has_content(surface)

    def test_render_ungraded_session(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2]))
        summary = build_summary(path)
        surface = pygame.Surface((800, 480))
        SessionSummaryView(summary).render(surface)
        assert self._surface_has_content(surface)

    def test_render_with_focus_banner(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4], focus='clean'))
        summary = build_summary(path)
        assert summary['focus_verdict'] is not None
        surface = pygame.Surface((800, 480))
        SessionSummaryView(summary).render(surface)   # banner must not raise
        assert self._surface_has_content(surface)


class TestAwardBanner:
    def test_summary_carries_awards(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4]))
        summary = build_summary(path)
        assert isinstance(summary.get("awards"), list)

    def test_banner_lines(self):
        from core.session_summary import _award_banner
        assert _award_banner([]) is None
        assert _award_banner(
            [{"name": "First Blood", "kind": "unlocked",
              "count": 1, "tier": None}]) == "NEW BADGE — FIRST BLOOD"
        assert _award_banner(
            [{"name": "Clean Sweep", "kind": "upgraded",
              "count": 5, "tier": "silver"}]) == "CLEAN SWEEP ×5 — SILVER"
        assert _award_banner(
            [{"name": "Winner", "kind": "repeat", "count": 3, "tier": None},
             {"name": "Podium", "kind": "repeat", "count": 4, "tier": None}]
        ) == "WINNER ×3  (+1 MORE)"


class TestEndSessionButton:
    """The pause card's END SESSION button (allow_end=True).

    Two taps, like the history browser's DELETE: the whole card is a
    dismiss target, so one stray tap near the corner must not end a stint.
    """

    @pytest.fixture(autouse=True)
    def _pygame(self):
        pygame.init()
        from dashboard.widgets import fonts
        fonts.clear_cache()
        yield
        pygame.quit()

    @pytest.fixture
    def summary(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4]))
        return build_summary(path)

    def test_hidden_by_default(self, summary):
        view = SessionSummaryView(summary)
        centre = view._end_rect().center
        assert view.tap(centre) is True          # just a dismiss tap
        assert view.end_requested is False

    def test_two_taps_request_the_end(self, summary):
        view = SessionSummaryView(summary, allow_end=True)
        centre = view._end_rect().center
        assert view.tap(centre) is False         # armed — card stays up
        assert view.end_requested is False
        assert view.tap(centre) is True
        assert view.end_requested is True

    def test_a_missed_confirm_cancels_rather_than_dismisses(self, summary):
        """The confirming tap is the one likeliest to land a few pixels off;
        a miss used to drop the driver onto the paused dashboard."""
        view = SessionSummaryView(summary, allow_end=True)
        assert view.tap(view._end_rect().center) is False    # armed
        rect = view._end_rect()
        assert view.tap((rect.centerx, rect.bottom + 4)) is False  # just off
        assert view.end_requested is False
        assert view._end_armed is False          # cancelled, card still up
        assert view.tap((400, 300)) is True      # a plain tap dismisses again

    def test_rearming_starts_from_scratch(self, summary):
        view = SessionSummaryView(summary, allow_end=True)
        view.tap(view._end_rect().center)
        view.tap((400, 300))                     # cancel
        assert view.tap(view._end_rect().center) is False
        assert view.end_requested is False

    def test_button_is_inside_the_card(self, summary):
        rect = SessionSummaryView(summary, allow_end=True)._end_rect()
        assert rect.right <= 800 and rect.top >= 0
        assert rect.height >= 30                 # a cockpit touch target

    def test_renders_both_states(self, summary):
        view = SessionSummaryView(summary, allow_end=True)
        surface = pygame.Surface((800, 480))
        view.render(surface)
        view.tap(view._end_rect().center)        # armed
        view.render(surface)                     # must not raise


def _race_csv(times, positions=None, grid=True, standings=True,
              driver='PIASTRI'):
    """A race CSV with an optional grid (G rows) and classification (R rows)."""
    rows = [
        'S,version,1',
        'S,started_at,2026-09-19T19:30:00',
        'S,game,f1_25',
        'S,session_type,race',
        'S,car_class,formula1',
        'S,car_name,McLaren',
        f'S,driver_name,{driver}',
        'S,track,Silverstone',
    ]
    if grid:
        rows += ['GH,position,race_num,name',
                 'G,1,1,VERSTAPPEN', 'G,2,16,LECLERC', 'G,3,81,PIASTRI']
    rows.append(LAP_HEADER)
    for i, t in enumerate(times, start=1):
        pos = positions[i - 1] if positions else ''
        s1, s2, s3 = round(t * 0.31, 3), round(t * 0.33, 3), round(t * 0.36, 3)
        rows.append(f'L,{i},{t},{s1},{s2},{s3},,,,,,,,{pos},,0,0')
    if standings:
        rows += ['RH,position,race_num,name,best_lap,race_time',
                 'R,1,1,VERSTAPPEN,90.100,1852.441',
                 'R,2,81,PIASTRI,90.512,1856.882',
                 'R,3,16,LECLERC,90.900,1861.204']
    return '\n'.join(rows) + '\n'


class TestRaceResult:
    """The classification a race summary leads with (build_summary["result"])."""

    def _result(self, tmp_path, **kw):
        path = _write(tmp_path, 'session_20260919_1930_race.csv',
                      _race_csv([91.2, 90.512, 90.9, 91.4], **kw))
        return build_summary(path)["result"]

    def test_position_grid_and_field_from_the_classification(self, tmp_path):
        r = self._result(tmp_path)
        assert r["position"] == 2
        assert r["start_position"] == 3
        assert r["places"] == 1          # P3 on the grid → P2 at the flag
        assert r["field"] == 3
        assert r["race_time"] == pytest.approx(1856.882)

    def test_no_grid_means_no_places(self, tmp_path):
        r = self._result(tmp_path, grid=False)
        assert r["position"] == 2 and r["start_position"] is None
        assert r["places"] is None

    def test_falls_back_to_the_last_lap_position(self, tmp_path):
        # ACC imports and files cut short carry no R rows.
        r = self._result(tmp_path, standings=False, positions=[8, 7, 6, 4])
        assert r["position"] == 4
        assert r["field"] == 0 and r["race_time"] is None

    def test_unclassified_race_has_no_result(self, tmp_path):
        assert self._result(tmp_path, standings=False) is None

    def test_practice_has_no_result(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9]))
        assert build_summary(path)["result"] is None


class TestStatTiles:
    """A race is read on its result; every other session on its lap times."""

    @pytest.fixture(autouse=True)
    def _pygame(self):
        pygame.init()
        from dashboard.widgets import fonts
        fonts.clear_cache()
        yield
        pygame.quit()

    def _labels(self, summary):
        return [t[0] for t in SessionSummaryView(summary)._stat_tiles()]

    def test_lap_session_keeps_the_lap_times(self, tmp_path):
        path = _write(tmp_path, 'session_20260707_1000_practice.csv',
                      _session_csv([91.2, 90.5, 90.9, 91.4]))
        assert self._labels(build_summary(path)) == [
            "FASTEST", "THEORETICAL", "AVG CLEAN", "CONSISTENCY"]

    def test_classified_race_leads_with_the_result(self, tmp_path):
        path = _write(tmp_path, 'session_20260919_1930_race.csv',
                      _race_csv([91.2, 90.512, 90.9, 91.4]))
        summary = build_summary(path)
        labels = self._labels(summary)
        assert labels == ["POSITION", "FROM P3", "RACE TIME", "FASTEST"]
        values = {t[0]: t[1] for t in SessionSummaryView(summary)._stat_tiles()}
        assert values["POSITION"] == "P2/3"
        assert values["FROM P3"] == "+1"

    def test_a_thin_classification_is_backfilled_to_four(self, tmp_path):
        path = _write(tmp_path, 'session_20260919_1930_race.csv',
                      _race_csv([91.2, 90.512, 90.9], standings=False,
                                positions=[8, 7, 6]))
        labels = self._labels(build_summary(path))
        assert labels[0] == "POSITION"
        assert len(labels) == 4          # never a short row of tiles

    def test_places_lost_and_held(self, tmp_path):
        path = _write(tmp_path, 'session_20260919_1930_race.csv',
                      _race_csv([91.2, 90.512, 90.9, 91.4]))
        summary = build_summary(path)
        summary["result"]["places"] = -2
        assert SessionSummaryView(summary)._stat_tiles()[1][1] == "-2"
        summary["result"]["places"] = 0
        assert SessionSummaryView(summary)._stat_tiles()[1][1] == "HELD"

    def test_race_time_drops_the_milliseconds(self):
        from core.session_summary import _fmt_race_time
        assert _fmt_race_time(1871.93) == "31:11.9"
        assert _fmt_race_time(3731.0) == "1:02:11"

    def test_tiles_fit_their_column(self, tmp_path):
        """Four tiles share the width beside the grade panel — a value that
        overflows collides with its neighbour."""
        from dashboard.widgets.fonts import load_ui
        path = _write(tmp_path, 'session_20260919_1930_race.csv',
                      _race_csv([91.2, 90.512, 90.9, 91.4]))
        view = SessionSummaryView(build_summary(path))
        tile_w = (800 - 28 * 2 - 258 - 12 * 4) // 4
        f_stat, f_label = load_ui(24), load_ui(12)
        for label, value, _c in view._stat_tiles():
            assert f_stat.size(value)[0] <= tile_w - 20, value
            assert f_label.size(label)[0] <= tile_w - 20, label

    def test_race_card_renders(self, tmp_path):
        path = _write(tmp_path, 'session_20260919_1930_race.csv',
                      _race_csv([91.2, 90.512, 90.9, 91.4]))
        surface = pygame.Surface((800, 480))
        SessionSummaryView(build_summary(path), caption="RACE RESULT",
                           allow_end=True,
                           dismiss_hint="TAP TO CONTINUE").render(surface)
