import pytest

from core.lap_tracker import (LapCompleted, LapInvalidated, LapTracker, LineCrossed,
                              Restart, Rewind)
from core.telemetry_model import TelemetryData


def _tick(tracker, lap_number=1, lap_time=0.0, last_lap=0.0,
          sector1_time=0.0, sector2_time=0.0, lap_invalid=False,
          lap_distance=0.0, finish_status=""):
    return tracker.update(TelemetryData(
        lap_number=lap_number, lap_time=lap_time, last_lap=last_lap,
        sector1_time=sector1_time, sector2_time=sector2_time,
        lap_invalid=lap_invalid, lap_distance=lap_distance,
        finish_status=finish_status,
    ))


def test_no_events_during_normal_lap():
    t = LapTracker()
    assert _tick(t, lap_number=1, lap_time=5.0) == []
    assert _tick(t, lap_number=1, lap_time=10.0) == []


def test_lap_completion_with_sectors():
    t = LapTracker()
    _tick(t, lap_number=1, lap_time=10.0, sector1_time=28.5)
    _tick(t, lap_number=1, lap_time=60.0, sector1_time=28.5, sector2_time=59.0)
    events = _tick(t, lap_number=2, lap_time=0.2, last_lap=90.0)

    assert len(events) == 1
    lap = events[0]
    assert isinstance(lap, LapCompleted)
    assert lap.num == 1
    assert lap.time == 90.0
    assert lap.s1 == pytest.approx(28.5)
    assert lap.s2 == pytest.approx(30.5)   # 59.0 cumulative − 28.5
    assert lap.s3 == pytest.approx(31.0)   # 90.0 − 59.0
    assert lap.invalid is False
    assert lap.rewinds == 0


def test_no_completion_on_first_lap_seen():
    # Connecting mid-session: lap_number jumps 0 → 3 must not commit a lap
    t = LapTracker()
    assert _tick(t, lap_number=3, lap_time=12.0, last_lap=88.0) == []


def test_invalid_flag_sticks_until_completion():
    t = LapTracker()
    _tick(t, lap_number=1, lap_time=5.0)
    _tick(t, lap_number=1, lap_time=10.0, lap_invalid=True)
    _tick(t, lap_number=1, lap_time=20.0)          # flag cleared in telemetry
    events = _tick(t, lap_number=2, lap_time=0.2, last_lap=90.0)
    assert events[0].invalid is True

    # Next lap starts clean
    events = _tick(t, lap_number=3, lap_time=0.2, last_lap=85.0)
    assert events[0].invalid is False


def test_invalid_on_completion_tick_belongs_to_new_lap():
    t = LapTracker()
    _tick(t, lap_number=1, lap_time=5.0)
    events = _tick(t, lap_number=2, lap_time=0.2, last_lap=90.0, lap_invalid=True)
    assert events[0].invalid is False   # completed lap was clean
    events = _tick(t, lap_number=3, lap_time=0.1, last_lap=91.0)
    assert events[0].invalid is True    # carried into the lap that was running


def test_mid_lap_rewind_detected_from_lap_time_jump_back():
    t = LapTracker()
    _tick(t, lap_number=2, lap_time=5.0)
    _tick(t, lap_number=2, lap_time=45.0, sector1_time=28.0)
    events = _tick(t, lap_number=2, lap_time=38.0)   # rewound 7 s

    assert len(events) == 1
    rw = events[0]
    assert isinstance(rw, Rewind)
    assert rw.crossed_sf is False
    assert rw.lap_num == 2
    assert rw.lap_time == pytest.approx(45.0)


def test_small_lap_time_jitter_is_not_a_rewind():
    t = LapTracker()
    _tick(t, lap_number=2, lap_time=45.0)
    assert _tick(t, lap_number=2, lap_time=44.99) == []


def test_sf_crossing_rewind():
    t = LapTracker()
    _tick(t, lap_number=3, lap_time=2.0)
    events = _tick(t, lap_number=2, lap_time=80.0)

    assert len(events) == 1
    rw = events[0]
    assert isinstance(rw, Rewind)
    assert rw.crossed_sf is True
    assert rw.lap_num == 3


def test_rewind_count_reported_on_completion():
    t = LapTracker()
    _tick(t, lap_number=1, lap_time=5.0)
    _tick(t, lap_number=1, lap_time=40.0)
    _tick(t, lap_number=1, lap_time=30.0)   # rewind 1
    _tick(t, lap_number=1, lap_time=50.0)
    _tick(t, lap_number=1, lap_time=42.0)   # rewind 2
    events = _tick(t, lap_number=2, lap_time=0.2, last_lap=95.0)
    assert events[0].rewinds == 2

    events = _tick(t, lap_number=3, lap_time=0.2, last_lap=94.0)
    assert events[0].rewinds == 0


def test_rewind_resets_pending_sectors():
    t = LapTracker()
    _tick(t, lap_number=1, lap_time=30.0, sector1_time=28.0)
    _tick(t, lap_number=1, lap_time=10.0)   # mid-lap rewind to before S1
    events = _tick(t, lap_number=2, lap_time=0.2, last_lap=90.0)
    assert events[0].s1 == 0.0              # stale sector was discarded


def test_restart_lap_detected_by_negative_distance():
    """F1 Time Trial 'restart lap': lap_time jumps back but the car lands on
    the run-up before the S/F line (negative lap_distance, clock at 0)."""
    t = LapTracker()
    _tick(t, lap_number=3, lap_time=20.0, lap_distance=1200.0)
    events = _tick(t, lap_number=3, lap_time=0.0, lap_distance=-150.0)

    assert len(events) == 1
    rs = events[0]
    assert isinstance(rs, Restart)
    assert rs.lap_num == 3
    assert rs.lap_time == pytest.approx(20.0)


def test_restart_not_counted_as_rewind_on_completion():
    t = LapTracker()
    _tick(t, lap_number=3, lap_time=20.0, lap_distance=1200.0)
    _tick(t, lap_number=3, lap_time=0.0, lap_distance=-150.0)   # restart
    _tick(t, lap_number=3, lap_time=45.0, lap_distance=2400.0)
    events = _tick(t, lap_number=4, lap_time=0.2, last_lap=93.0)
    assert isinstance(events[0], LapCompleted)
    assert events[0].rewinds == 0


def test_restart_clears_pending_invalid():
    # The abandoned attempt was invalid; the restarted attempt starts clean
    t = LapTracker()
    _tick(t, lap_number=3, lap_time=20.0, lap_invalid=True, lap_distance=1200.0)
    _tick(t, lap_number=3, lap_time=0.0, lap_distance=-150.0)   # restart
    _tick(t, lap_number=3, lap_time=45.0, lap_distance=2400.0)
    events = _tick(t, lap_number=4, lap_time=0.2, last_lap=93.0)
    assert events[0].invalid is False


def test_flashback_with_positive_distance_is_still_a_rewind():
    t = LapTracker()
    _tick(t, lap_number=2, lap_time=45.0, lap_distance=2400.0)
    events = _tick(t, lap_number=2, lap_time=38.0, lap_distance=2100.0)
    assert isinstance(events[0], Rewind)


def test_lap_invalidated_event_emitted_once_at_transition():
    t = LapTracker()
    _tick(t, lap_number=2, lap_time=5.0)
    events = _tick(t, lap_number=2, lap_time=31.2, lap_invalid=True)
    assert len(events) == 1
    inv = events[0]
    assert isinstance(inv, LapInvalidated)
    assert inv.lap_num == 2
    assert inv.lap_time == pytest.approx(31.2)

    # Still invalid on later ticks — no repeat event
    assert _tick(t, lap_number=2, lap_time=40.0, lap_invalid=True) == []


def test_invalid_on_outlap_runup_is_ignored():
    """TT sessions start a few corners before the S/F line (negative distance).
    An off there is not part of the timed lap: no event, and the lap that
    then crosses the line must not inherit the invalid flag."""
    t = LapTracker()
    _tick(t, lap_number=1, lap_time=0.0, lap_distance=-400.0)
    events = _tick(t, lap_number=1, lap_time=0.0, lap_invalid=True,
                   lap_distance=-295.7)
    assert events == []

    # Game clears the flag as the timed lap starts; lap completes clean
    _tick(t, lap_number=1, lap_time=30.0, lap_distance=1800.0)
    events = _tick(t, lap_number=2, lap_time=0.2, last_lap=92.9, lap_distance=5.0)
    assert isinstance(events[0], LapCompleted)
    assert events[0].invalid is False


def test_invalid_carried_across_line_is_latched_after_it():
    # If the game keeps the flag set past the S/F line, follow the game
    t = LapTracker()
    _tick(t, lap_number=1, lap_time=0.0, lap_invalid=True, lap_distance=-295.7)
    events = _tick(t, lap_number=1, lap_time=0.5, lap_invalid=True, lap_distance=12.0)
    assert isinstance(events[0], LapInvalidated)


def test_reset_clears_state():
    t = LapTracker()
    _tick(t, lap_number=5, lap_time=20.0)
    t.reset()
    # Lap 5 → 6 after reset must not commit (no known previous lap)
    assert _tick(t, lap_number=6, lap_time=0.2, last_lap=90.0) == []


def test_final_lap_flushed_on_race_finish():
    # A race finish marks the driver "finished" WITHOUT ticking the lap counter
    # past the final lap, so the increment path never completes it. The finish
    # flush must emit it once, using last_lap for the time.
    t = LapTracker()
    # Lap 1 completes normally on the tick to lap 2.
    _tick(t, lap_number=1, lap_time=10.0, sector1_time=28.5)
    _tick(t, lap_number=1, lap_time=60.0, sector1_time=28.5, sector2_time=59.0)
    assert len(_tick(t, lap_number=2, lap_time=0.2, last_lap=90.0)) == 1
    # Driving lap 2 (the final lap) — sectors stream in.
    _tick(t, lap_number=2, lap_time=30.0, sector1_time=29.0)
    _tick(t, lap_number=2, lap_time=60.0, sector1_time=29.0, sector2_time=60.0)
    # Cross the line to finish: counter stays on 2, last_lap = the final time,
    # finish_status flips to "finished".
    events = _tick(t, lap_number=2, lap_time=0.1, last_lap=91.5,
                   sector1_time=29.0, sector2_time=60.0,
                   finish_status="finished")
    laps = [e for e in events if isinstance(e, LapCompleted)]
    assert len(laps) == 1
    assert laps[0].num == 2
    assert laps[0].time == pytest.approx(91.5)
    assert laps[0].s1 == pytest.approx(29.0)
    assert laps[0].s2 == pytest.approx(31.0)   # 60.0 cumulative − 29.0
    assert laps[0].s3 == pytest.approx(31.5)   # 91.5 − 60.0


def test_finish_flush_fires_only_once():
    t = LapTracker()
    _tick(t, lap_number=1, lap_time=10.0)
    _tick(t, lap_number=2, lap_time=0.2, last_lap=90.0)   # completes lap 1
    _tick(t, lap_number=2, lap_time=60.0)
    first = _tick(t, lap_number=2, lap_time=0.1, last_lap=91.5,
                  finish_status="finished")
    assert len([e for e in first if isinstance(e, LapCompleted)]) == 1
    # Subsequent finished frames (cool-down) must not re-emit the final lap.
    again = _tick(t, lap_number=2, lap_time=5.0, last_lap=91.5,
                  finish_status="finished")
    assert [e for e in again if isinstance(e, LapCompleted)] == []


def test_no_finish_flush_when_counter_ticks_at_line():
    # A game that DOES advance the counter at the flag completes the final lap
    # via the normal increment path; the finish flush must not double-log it
    # (last_lap still equals the just-completed lap).
    t = LapTracker()
    _tick(t, lap_number=1, lap_time=10.0)
    _tick(t, lap_number=2, lap_time=0.2, last_lap=90.0)   # completes lap 1
    _tick(t, lap_number=2, lap_time=60.0)
    # Line crossing ticks 2 → 3 AND flags finished on the same frame.
    events = _tick(t, lap_number=3, lap_time=0.1, last_lap=91.5,
                   finish_status="finished")
    laps = [e for e in events if isinstance(e, LapCompleted)]
    assert len(laps) == 1 and laps[0].num == 2   # normal completion only
    # The next finished frame carries the same last_lap — no phantom lap.
    again = _tick(t, lap_number=3, lap_time=5.0, last_lap=91.5,
                  finish_status="finished")
    assert [e for e in again if isinstance(e, LapCompleted)] == []


def test_finish_status_reset_allows_next_race_flush():
    # finish_status clearing (new race) re-arms the flush.
    t = LapTracker()
    _tick(t, lap_number=1, lap_time=10.0)
    _tick(t, lap_number=2, lap_time=0.2, last_lap=90.0)
    _tick(t, lap_number=2, lap_time=60.0)
    _tick(t, lap_number=2, lap_time=0.1, last_lap=91.5, finish_status="finished")
    # Back to racing clears the flag; a fresh finish flushes again.
    _tick(t, lap_number=3, lap_time=30.0, last_lap=91.5)
    _tick(t, lap_number=3, lap_time=60.0, last_lap=91.5)
    events = _tick(t, lap_number=3, lap_time=0.1, last_lap=88.0,
                   finish_status="finished")
    laps = [e for e in events if isinstance(e, LapCompleted)]
    assert len(laps) == 1 and laps[0].num == 3 and laps[0].time == pytest.approx(88.0)


# ── rewind diagnostics ───────────────────────────────────────────────────────

class TestRewindLogging:
    """Rewind detection is inference — no game broadcasts "the driver pressed
    flashback" — so when it fires wrongly (a race was reported on 2026-08-13
    logging six with none used) the only way to classify it is the state at the
    instant it fired. These pin that the record is actually written.
    """

    def _lines(self, caplog):
        return [r.getMessage() for r in caplog.records if "REWIND" in r.getMessage()]

    def test_a_mid_lap_rewind_records_the_jump(self, caplog):
        import logging
        caplog.set_level(logging.INFO, logger="lap_tracker")
        t = LapTracker()
        t.update(TelemetryData(session_type="race", lap_number=3, lap_time=40.0,
                       lap_distance=2000.0))
        t.update(TelemetryData(session_type="race", lap_number=3, lap_time=25.0,
                       lap_distance=1200.0))
        line, = self._lines(caplog)
        assert "mid-lap" in line
        assert "40.000" in line and "25.000" in line     # where it jumped from/to
        assert "session='race'" in line

    def test_it_counts_frames_since_the_pits(self, caplog):
        """The pit teleport is forgiven for exactly one frame after in_pits
        clears. If an exit teleport ever lands later, it shows up as a rewind a
        few frames after a pit exit — a pattern only this number reveals."""
        import logging
        caplog.set_level(logging.INFO, logger="lap_tracker")
        t = LapTracker()
        t.update(TelemetryData(session_type="race", lap_number=5, lap_time=10.0,
                       in_pits=True))
        for lt, dist in ((20.0, 800.0), (30.0, 1500.0)):
            t.update(TelemetryData(session_type="race", lap_number=5, lap_time=lt,
                           lap_distance=dist))
        t.update(TelemetryData(session_type="race", lap_number=5, lap_time=12.0,
                       lap_distance=600.0))
        line, = self._lines(caplog)
        assert "frames_since_pits=3" in line

    def test_a_car_that_never_pitted_says_so(self, caplog):
        import logging
        caplog.set_level(logging.INFO, logger="lap_tracker")
        t = LapTracker()
        t.update(TelemetryData(session_type="hotlap", lap_number=2, lap_time=40.0,
                       lap_distance=2000.0))
        t.update(TelemetryData(session_type="hotlap", lap_number=2, lap_time=25.0,
                       lap_distance=1200.0))
        assert "frames_since_pits=never" in self._lines(caplog)[0]

    def test_swallowed_teleports_are_not_recorded(self, caplog):
        """Only actual Rewind events log — a pit teleport is not a rewind, and
        a log full of non-events would be worse than no log."""
        import logging
        caplog.set_level(logging.INFO, logger="lap_tracker")
        t = LapTracker()
        t.update(TelemetryData(session_type="race", lap_number=5, lap_time=40.0,
                       lap_distance=2000.0, in_pits=True))
        t.update(TelemetryData(session_type="race", lap_number=5, lap_time=5.0,
                       lap_distance=100.0, in_pits=True))
        assert self._lines(caplog) == []


# ── false flashbacks (Imola race, 2026-08-13) ────────────────────────────────

class TestLapClockJitter:
    """A race logged six flashbacks with none used.

    From `session_20260813_1904_race.csv`: all six on lap 1, in the 38 s after
    a restart, three of them within 300 ms of each other. Between two
    consecutive firings the clock moved back 0.050 s while the car moved back
    2.3 m — with lap_time tracking wall-clock 1:1 and distance climbing at
    racing speed either side. The lap clock was jittering, not the driver
    pressing flashback.
    """

    def _drive(self, tracker, frames, lap=1):
        events = []
        for lap_time, dist in frames:
            events += tracker.update(TelemetryData(
                session_type="race", lap_number=lap,
                lap_time=lap_time, lap_distance=dist))
        return events

    def test_a_jittering_lap_clock_is_not_six_flashbacks(self):
        frames, t, d = [], 4.0, 280.0
        for i in range(40):
            t, d = t + 0.10, d + 6.5
            frames.append((t, d))
            if i % 6 == 5:
                frames.append((t - 0.12, d - 2.3))   # the observed dip
        events = self._drive(LapTracker(), frames)
        assert [e for e in events if isinstance(e, Rewind)] == []

    def test_a_real_flashback_still_registers(self):
        """Back 8 s and 400 m — the thing the detector exists to catch."""
        t = LapTracker()
        events = self._drive(t, [(45.0, 2400.0), (37.0, 2000.0)], lap=2)
        assert len(events) == 1
        assert isinstance(events[0], Rewind)

    def test_the_clock_moving_back_while_the_car_moves_on_is_not_one(self):
        """The physical test: a flashback puts the car back on track. If the
        clock went back but the car went forward, the clock moved and the car
        did not."""
        t = LapTracker()
        events = self._drive(t, [(45.0, 2400.0), (40.0, 2480.0)], lap=2)
        assert events == []

    def test_a_source_with_no_lap_distance_still_detects_rewinds(self):
        """Forza and PC2 leave lap_distance at 0, so the physical test can
        never fire for them — they must keep the time test alone."""
        t = LapTracker()
        events = self._drive(t, [(45.0, 0.0), (37.0, 0.0)], lap=2)
        assert len(events) == 1 and isinstance(events[0], Rewind)

    def test_jitter_no_longer_eats_the_lap_s_sector_times(self):
        """A quieter half of the same bug: any 50 ms wobble used to clear the
        pending sectors, so a jittery lap lost its splits as well as gaining a
        phantom flashback."""
        t = LapTracker()
        _tick(t, lap_number=1, lap_time=30.0, lap_distance=1500.0,
              sector1_time=28.0)
        _tick(t, lap_number=1, lap_time=29.95, lap_distance=1502.0)  # jitter
        _tick(t, lap_number=1, lap_time=60.0, lap_distance=3000.0,
              sector1_time=28.0, sector2_time=59.0)
        events = _tick(t, lap_number=2, lap_time=0.2, last_lap=90.0)
        assert events[0].s1 == pytest.approx(28.0)
        assert events[0].rewinds == 0


# ── Sources with position but no lap distance (Forza Motorsport) ────────────

def _fm(tracker, lap_time, x, lap_number=0, last_lap=0.0):
    """A Forza-like frame: no lap distance, a world position along X."""
    return tracker.update(TelemetryData(
        lap_number=lap_number, lap_time=lap_time, last_lap=last_lap,
        pos_valid=True, pos_x=x, pos_z=0.0))


def test_forza_lap_clock_reset_at_the_line_is_not_a_rewind():
    """session_20261213_2126: the run-up clock fell back to ~0 at the line
    on lap 0 with the car driving on — logged as a rewind, and wasn't one."""
    t = LapTracker()
    x = 0.0
    for i in range(1, 60):          # 1.85 s of run-up at ~45 m/s
        x += 1.4
        assert _fm(t, i * 0.033, x) == []
    x += 1.4
    # Crossed the line: clock restarts. Not a rewind — reported as the line.
    assert [type(e) for e in _fm(t, 0.016, x)] == [LineCrossed]


def test_forza_flashback_still_counts():
    t = LapTracker()
    _fm(t, 30.0, 1500.0)
    events = _fm(t, 25.0, 1260.0)   # 5 s back, 240 m back down the road
    assert len(events) == 1 and isinstance(events[0], Rewind)


def test_forza_restart_then_line_crossing_is_one_restart():
    """Lap 5 of the same file: a restart, then the clock's reset at the line
    9 s later — one restart, no rewind."""
    t = LapTracker()
    _fm(t, 7.574, 900.0, lap_number=5)
    events = _fm(t, 0.0, -200.0, lap_number=5)   # restart: placed on the run-up
    assert [type(e) for e in events] == [Restart]
    x = -200.0
    for i in range(1, 280):
        x += 0.7
        assert _fm(t, i * 0.033, x, lap_number=5) == []
    assert [type(e) for e in _fm(t, 0.02, x + 0.7, lap_number=5)] == [LineCrossed]


def test_a_gap_in_position_is_not_read_as_no_movement():
    """After a frame with no position the last one is forgotten, so the
    teleport test cannot compare across the gap and the time test decides."""
    t = LapTracker()
    _fm(t, 30.0, 1500.0)
    t.update(TelemetryData(lap_number=0, lap_time=30.03))   # no position
    events = _fm(t, 25.0, 1500.5)
    assert len(events) == 1 and isinstance(events[0], Rewind)


def test_f1_flashback_with_a_late_position_still_counts():
    """F1's position comes from another packet and can lag a frame; with a
    lap distance reported, the position test is never consulted."""
    t = LapTracker()
    t.update(TelemetryData(lap_number=2, lap_time=40.0, lap_distance=2000.0,
                           pos_valid=True, pos_x=10.0, pos_z=0.0))
    events = t.update(TelemetryData(lap_number=2, lap_time=35.0,
                                    lap_distance=1700.0, pos_valid=True,
                                    pos_x=11.0, pos_z=0.0))
    assert len(events) == 1 and isinstance(events[0], Rewind)
