"""
LapTracker — single source of truth for lap completion and rewind detection.

SessionHistory (on-screen lap list / best lap) and SessionLogger (session CSVs)
previously each implemented their own copy of this logic and the copies drifted
apart (e.g. only the logger detected mid-lap rewinds). Both now feed every
telemetry snapshot into their own LapTracker instance and react to the events
it returns — one instance per consumer because they reset at different times.

Rewind detection:
  * S/F-crossing rewind — lap_number goes backwards.
  * Mid-lap rewind — lap_number unchanged but the streamed lap_time jumps
    back by more than `_REWIND_MIN_JUMP_S` while the car did not go forwards
    (`_REWIND_FORWARD_M`) — or, for a source with no lap distance, while the
    car was teleported rather than driven on (`_REWIND_TELEPORT_M`; Forza's
    lap clock restarts at the line without a lap-number change).

Restart detection:
  * "Restart lap" (F1 Time Trial) also jumps lap_time backwards on the same
    lap, but places the car on the run-up *before* the S/F line: lap_distance
    is negative and the lap clock sits at 0 until the line is crossed. A
    flashback lands mid-lap (positive distance, non-zero time). Restarts are
    reported as Restart events and do not count towards the lap's rewinds —
    the attempt that eventually completes is a clean full lap.

Pit stops / garage visits:
  * Entering the pits (practice tyre change, return to garage) teleports the
    car, so lap_time and lap_number jump around exactly like a rewind. While
    `data.in_pits` is set — and on the first tick after it clears, which
    carries the exit teleport — backwards jumps are swallowed silently: they
    are game housekeeping, not player rewinds. Lap completions still fire so
    racing pit stops (where the lap continues through the pit lane) count.
"""

import logging
import math
from dataclasses import dataclass

from core.telemetry_model import TelemetryData

log = logging.getLogger("lap_tracker")

# Tolerance for lap_time moving backwards within the same lap before the frame
# is worth examining at all — absorbs float rounding in sources that derive
# lap_time from packet timestamps.
_REWIND_EPSILON_S = 0.05

# How far the lap clock must actually go back before it can be a flashback.
#
# Evidence (Imola race, 2026-08-13, session_20260813_1904_race.csv): six
# rewinds logged on lap 1 and none used. Three of them fired within 300 ms of
# each other, and between two consecutive ones the clock moved back 0.050 s
# while the car moved back 2.3 m — with lap_time otherwise tracking wall-clock
# 1:1 and distance climbing at racing speed either side. That is the game's lap
# clock jittering after a session restart, not a driver pressing flashback.
# _REWIND_EPSILON_S was only ever meant to absorb float noise and was doing
# double duty as "is this a flashback", which it is far too small for: a real
# flashback rewinds seconds, so 1 s is twenty times the observed jitter and
# well under anything the game does deliberately.
_REWIND_MIN_JUMP_S = 1.0

# A flashback also puts the car back on *track*. If the clock went backwards
# while the car demonstrably went forwards, the clock moved and the car did
# not — impossible for a flashback. Only rejects on clear forward motion, so a
# source that leaves lap_distance at 0 (Forza, PC2) is unaffected and keeps
# relying on the time test alone. A car at 250 km/h covers ~1.2 m per frame at
# 60 fps, so 5 m is well clear of ordinary per-frame movement.
_REWIND_FORWARD_M = 5.0

# A flashback also *moves the car*: it lands back where the car was seconds
# ago. For a source with no lap distance (Forza) the forward-motion test above
# cannot run, and Forza has a lap clock that falls back to ~0 at the start/
# finish line with no change of lap number — after the run-up of a hotlap and
# after a restart (session_20261213_2126_race.csv: both logged as rewinds,
# neither driven as one). The car's position separates the two: at the line it
# moves on by one frame's driving, after a flashback it is somewhere else.
# Consecutive snapshots are one dashboard frame apart — under 3 m at 300 km/h
# and 30 fps, and still under 6 m if a Pi 3 drops to 15 fps — while a
# flashback of the 1 s minimum at 54 km/h is 15 m.
#
# Only used where neither frame reports a lap distance: F1 has the distance
# test already, and its position arrives in a different packet from its lap
# clock, so a real flashback's position can land a frame late.
_REWIND_TELEPORT_M = 15.0

# Two logged laps whose times match to within this are treated as the same lap.
# Used by the race-finish flush to skip games that DO tick the counter at the
# line (the final lap is then already logged; last_lap still equals it).
_LAP_TIME_EPSILON_S = 0.01


@dataclass
class LapCompleted:
    num: int          # lap number that finished
    time: float       # final lap time in seconds
    invalid: bool     # lap was flagged invalid at any point
    s1: float         # sector splits in seconds (0.0 = unknown)
    s2: float
    s3: float
    rewinds: int      # rewinds used during this lap (restarts excluded)


@dataclass
class Rewind:
    lap_num: int         # lap the player was on when the rewind happened
    lap_time: float      # lap time immediately before the rewind
    lap_distance: float  # metres around the lap at that same instant —
                         # locates the rewind on a track map
    crossed_sf: bool     # True when the rewind crossed the start/finish line
                         # (lap_number went backwards)


@dataclass
class Restart:
    lap_num: int         # lap that was abandoned and restarted
    lap_time: float      # lap time immediately before the restart
    lap_distance: float  # metres around the lap at that same instant


@dataclass
class LineCrossed:
    """The car crossed the start/finish line without the lap number changing:
    Forza's lap clock restarts there after a hotlap run-up or a restart. Only
    reported for a source with no lap distance (the position test that tells
    it from a flashback). A consumer that buffers a lap begins a fresh one."""
    lap_num: int      # lap number reported on both sides of the line
    lap_time: float   # lap time immediately before the clock restarted


@dataclass
class LapInvalidated:
    lap_num: int      # lap that just became invalid
    lap_time: float   # elapsed lap time at the moment of invalidation


class LapTracker:

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self._prev_lap_num      = 0
        # Whether any frame has been seen yet. Distinct from `_prev_lap_num ==
        # 0`, which is also a real lap number in a game that counts from zero —
        # see the completion guard below.
        self._seen_a_frame      = False
        self._prev_lap_time     = 0.0
        self._prev_lap_distance = 0.0
        self._prev_pos = None    # (x, z) of the last frame with a position
        self._line_reset = False # set by _is_flashback: the clock reset at the line
        self._pending_s1 = 0.0   # latest non-zero sector1_time seen
        self._pending_s2 = 0.0   # latest non-zero sector2_time seen (cumulative)
        self._pending_invalid = False
        self._lap_rewinds = 0    # rewinds during the in-progress lap
        self._prev_in_pits = False
        # Frames since the car was last in the pits. Diagnostic only: the pit
        # teleport is forgiven for exactly one frame after `in_pits` clears, so
        # if the exit teleport ever lands later than that it shows up as a
        # rewind a handful of frames after a pit exit — a pattern this number
        # makes obvious in the log and nothing else would.
        self._frames_since_pits = None   # None = not been in the pits yet
        self._finished_flushed = False   # final-lap flush already emitted
        self._last_completed_time = 0.0  # time of the last logged completion

    def _clear_lap_progress(self) -> None:
        """Discard sector splits banked before a teleport — the part of the lap
        they measured is being driven again."""
        self._pending_s1 = 0.0
        self._pending_s2 = 0.0

    def _is_flashback(self, data: TelemetryData) -> bool:
        """Whether a backwards lap clock is a flashback rather than jitter.

        Two independent tests, both of which the false positives on
        2026-08-13 failed: the clock has to go back by more than any jitter
        (`_REWIND_MIN_JUMP_S`), and the car must not have gone *forwards* while
        it did (`_REWIND_FORWARD_M`). Either one alone would have caught that
        race; requiring both means a source with no lap distance still gets the
        time test, and a source with a well-behaved clock still gets the
        physical one.
        """
        if self._prev_lap_time - data.lap_time < _REWIND_MIN_JUMP_S:
            return False
        if (data.lap_distance == 0.0 and self._prev_lap_distance == 0.0
                and data.pos_valid and self._prev_pos is not None):
            moved = math.hypot(data.pos_x - self._prev_pos[0],
                               data.pos_z - self._prev_pos[1])
            if moved < _REWIND_TELEPORT_M:
                self._line_reset = True
                log.info("lap clock reset with the car moving on %.1f m "
                         "(lap %s, %.3f→%.3f s) — the line, not a flashback",
                         moved, data.lap_number, self._prev_lap_time,
                         data.lap_time)
                return False
        return data.lap_distance <= self._prev_lap_distance + _REWIND_FORWARD_M

    def _log_rewind(self, kind: str, data: TelemetryData, lap_num: int) -> None:
        """Record the frame that produced a rewind, so a false positive can be
        classified from `logs/dashboard.log` without a packet capture.

        A race was reported (2026-08-13) as logging six flashbacks when none
        were used. Rewind detection is inference — no game broadcasts "the
        driver pressed flashback" — so the only way to tell a real one from a
        teleport we failed to recognise is to see the state at the instant it
        fired. Every field here exists to rule something out: the size and
        landing point of the jump separate a flashback from a lap-clock reset,
        `in_pits`/`pit_limiter`/`driver_status` cover the teleports that are
        meant to be swallowed, and `safety_car`/`flag`/`finish_status` cover
        the race-control states a race has and a hotlap does not.

        Rewinds are rare, so this is INFO rather than DEBUG — it has to be
        present in the log of a session nobody thought to run with --debug,
        which is exactly how this was reported.
        """
        log.info(
            "REWIND (%s) lap=%s time %.3f→%.3f dist %.1f→%.1f | "
            "in_pits=%s frames_since_pits=%s limiter=%s driver_status=%s "
            "speed=%.1f sc=%r flag=%r finish=%r session=%r",
            kind, lap_num, self._prev_lap_time, data.lap_time,
            self._prev_lap_distance, data.lap_distance,
            data.in_pits,
            "never" if self._frames_since_pits is None else self._frames_since_pits,
            data.pit_limiter,
            data.driver_status, data.speed, data.safety_car, data.flag,
            data.finish_status, data.session_type,
        )

    def update(self, data: TelemetryData) -> list:
        """Feed one telemetry snapshot; return events
        (Rewind / Restart / LineCrossed / LapInvalidated / LapCompleted)."""
        events = []
        self._line_reset = False

        # The pit/garage teleport spans the in_pits window plus the first tick
        # after it clears (the exit teleport arrives with pit status already 0).
        in_pits = data.in_pits or self._prev_in_pits
        self._prev_in_pits = data.in_pits
        if data.in_pits:
            self._frames_since_pits = 0
        elif self._frames_since_pits is not None:
            self._frames_since_pits += 1

        if data.sector1_time > 0:
            self._pending_s1 = data.sector1_time
        if data.sector2_time > 0:
            self._pending_s2 = data.sector2_time

        lap_num = data.lap_number

        # Latch the invalid flag — but not while the car is still before the
        # S/F line (negative lap_distance: the Time Trial run-up / out-lap).
        # An off there doesn't belong to the timed lap; if the game carries
        # the invalidation across the line, the flag is still set on the
        # first tick past it and is latched then.
        if (lap_num == self._prev_lap_num and data.lap_invalid
                and not self._pending_invalid
                and data.lap_distance >= 0.0):
            self._pending_invalid = True
            events.append(LapInvalidated(lap_num, data.lap_time))

        # Race finish. At the chequered flag the game marks the driver
        # "finished" but does NOT advance the lap counter past the final lap,
        # so the increment-based completion below never fires for it and the
        # last lap — the one that decided the result — would be lost. Flush it
        # once here, before the backwards-jump logic below (the finish line
        # crossing resets lap_time, which that logic would otherwise read as a
        # rewind and zero the pending sectors this flush needs). Time comes from
        # last_lap; the logger reads the final position off the same frame. The
        # last_lap-differs guard skips games that DO tick the counter at the
        # line — the lap is already logged normally and last_lap still equals
        # it — so nothing is double-counted.
        finished = (data.finish_status == "finished")
        if not finished:
            self._finished_flushed = False
        elif (not self._finished_flushed
                and data.last_lap > 0
                and self._prev_lap_num > 0
                and lap_num == self._prev_lap_num   # no normal tick this frame
                and abs(data.last_lap - self._last_completed_time)
                    > _LAP_TIME_EPSILON_S):
            ps1, ps2 = self._pending_s1, self._pending_s2
            s2 = ps2 - ps1 if ps2 > ps1 else 0.0
            s3 = data.last_lap - ps2 if ps2 > 0 and data.last_lap > ps2 else 0.0
            events.append(LapCompleted(
                num=lap_num,
                time=data.last_lap,
                invalid=self._pending_invalid,
                s1=ps1, s2=s2, s3=s3,
                rewinds=self._lap_rewinds,
            ))
            self._last_completed_time = data.last_lap
            self._finished_flushed = True
            self._lap_rewinds = 0

        # Mid-lap backwards jump: same lap, but the streamed lap time dropped.
        # Suppressed while finished — the line crossing and any cool-down
        # teleport are not player rewinds.
        if (lap_num == self._prev_lap_num
                and not finished
                and self._prev_lap_time > 0.0
                and data.lap_time < self._prev_lap_time - _REWIND_EPSILON_S):
            if in_pits:
                # Pit/garage teleport — a fresh attempt begins, nothing to report.
                self._clear_lap_progress()
                self._pending_invalid = False
            # Restart lap: car placed before the S/F line (negative distance)
            # with the lap clock reset — a fresh attempt, not a rewind.
            elif data.lap_distance < 0.0 or data.lap_time == 0.0:
                self._clear_lap_progress()
                self._pending_invalid = False
                events.append(Restart(lap_num, self._prev_lap_time,
                                      self._prev_lap_distance))
            elif self._is_flashback(data):
                self._clear_lap_progress()
                self._lap_rewinds += 1
                self._log_rewind("mid-lap", data, lap_num)
                events.append(Rewind(lap_num, self._prev_lap_time,
                                     self._prev_lap_distance, crossed_sf=False))
            elif self._line_reset:
                events.append(LineCrossed(lap_num, self._prev_lap_time))
            else:
                # Lap-clock jitter. Deliberately falls through without touching
                # the pending sectors: the old code cleared them on any 50 ms
                # wobble, so a jittery lap silently lost its sector splits too.
                log.debug(
                    "ignored backwards lap clock: %.3f→%.3f s, dist %.1f→%.1f m",
                    self._prev_lap_time, data.lap_time,
                    self._prev_lap_distance, data.lap_distance)

        # S/F-crossing rewind: lap number went backwards.
        if lap_num < self._prev_lap_num:
            self._pending_s1 = 0.0
            self._pending_s2 = 0.0
            self._pending_invalid = False
            if not in_pits:
                self._lap_rewinds += 1
                self._log_rewind("crossed-S/F", data, self._prev_lap_num)
                events.append(Rewind(self._prev_lap_num, self._prev_lap_time,
                                     self._prev_lap_distance, crossed_sf=True))
            self._prev_lap_num      = lap_num
            self._prev_lap_time     = data.lap_time
            self._prev_lap_distance = data.lap_distance
            self._seen_a_frame      = True
            self._remember_pos(data)
            return events

        # A lap completes when the number ticks up. The second clause is about
        # *having a previous frame to compare with*, not about the lap number
        # being positive: joining a session already at lap 5 must not report a
        # phantom completion of laps 1–4. It used to be `_prev_lap_num > 0`,
        # which conflates the two and silently drops the first completed lap in
        # any game that numbers laps from zero — F1 2017 does, so three laps
        # driven were logged as two.
        if (lap_num > self._prev_lap_num and self._seen_a_frame
                and data.last_lap > 0):
            ps1, ps2 = self._pending_s1, self._pending_s2
            s2 = ps2 - ps1 if ps2 > ps1 else 0.0
            s3 = data.last_lap - ps2 if ps2 > 0 and data.last_lap > ps2 else 0.0
            events.append(LapCompleted(
                num=self._prev_lap_num,
                time=data.last_lap,
                invalid=self._pending_invalid,
                s1=ps1, s2=s2, s3=s3,
                rewinds=self._lap_rewinds,
            ))
            self._last_completed_time = data.last_lap
            # The invalid flag on this tick already belongs to the new lap.
            self._pending_invalid = bool(data.lap_invalid)
            self._lap_rewinds = 0

        self._prev_lap_num      = lap_num
        self._seen_a_frame      = True
        self._prev_lap_time     = data.lap_time
        self._prev_lap_distance = data.lap_distance
        self._remember_pos(data)
        return events

    def _remember_pos(self, data: TelemetryData) -> None:
        # A frame without a position forgets the last one rather than keeping
        # it: comparing across a gap would measure the gap, not one frame.
        self._prev_pos = (data.pos_x, data.pos_z) if data.pos_valid else None
