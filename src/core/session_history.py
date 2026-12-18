"""
SessionHistory — accumulates per-session state that must survive dashboard switches.

Owned by DashboardManager and updated every tick regardless of which dashboard
is currently active.  Widgets that need historical data receive a reference via
set_session() and read from here instead of maintaining their own state.

Lap completion / rewind detection lives in core.lap_tracker.LapTracker (shared
with SessionLogger).  See CLAUDE.md § "Session History".
"""

import time

from core.lap_tracker import LapCompleted, LapTracker, LineCrossed, Restart, Rewind
from core.telemetry_model import TelemetryData

_MAX_LAPS = 30
# Laps of fuel burn the per-lap figure is the median of. Short enough to follow
# a change of fuel map, long enough that one lap behind the safety car or one
# lap with a spin does not swing it.
_FUEL_LAPS = 5


class SessionHistory:

    def __init__(self):
        self._tracker = LapTracker()
        # The driver's verdict on the lap still running (set_lap_invalid),
        # applied as it completes; and the lap number of the latest frame.
        self._running_verdict: dict = {}
        self._current_lap = None
        self.laps: list = []        # completed laps, newest-first
        self.best_lap: float = 0.0  # personal best this session (valid laps only)
        # Highest speed seen this session, in km/h. Accumulated state, so it
        # belongs here rather than on the per-frame snapshot — a widget that
        # tracked its own maximum would lose it on a dashboard switch.
        self.top_speed: float = 0.0
        # Live qualifying / race leaderboard (populated by sources that broadcast it)
        self.participants: list = []
        # Where the race was started from — the first position reported this
        # session. Accumulated, and gone from the snapshot by the time it
        # matters (the finish), which is what makes "P4, up 3 from P7" sayable.
        self.start_position: int = 0
        # Position the moment the result was decided, held against later
        # frames — the race-end screen reads this rather than the live field
        # so a late shuffle behind can't rewrite what the driver just did.
        self.position_at_finish: int = 0
        self.session_type: str = ""
        self.car_class: str = ""
        # Best lap at this game/class/track/session type from earlier
        # sessions — the TO BEAT figure. Not derived here: App looks it up in
        # the records index (latched per combo) and sets it, 0.0 = no history.
        self.to_beat: float = 0.0
        self._init_derived()

    def _init_derived(self) -> None:
        """Figures derived from the laps as they complete, for the games that
        do not report them (the GT tiles read these — tile_sources.py)."""
        # Lap number the session best was set on.
        self.best_lap_num: int = 0
        # Every lap completed this session, and how many of them were valid —
        # counted rather than read off `laps`, which keeps the latest 30 only.
        self.laps_done: int = 0
        self.laps_valid: int = 0
        # Fuel burnt per lap, median of the last few green laps. 0.0 until a
        # lap has been measured. A lap whose fuel went *up* (a stop) is not one.
        self._fuel_burns: list = []
        self._fuel_at_lap_start: float = 0.0
        # How the gap to the car ahead / behind changed over the last lap, in
        # seconds; negative = it shrank. None until two laps have been sampled
        # with the same position (a place changed means a different car).
        self.gap_ahead_change: float | None = None
        self.gap_behind_change: float | None = None
        self._gap_sample: tuple | None = None   # (position, ahead, behind)
        # The stint: since the session started or the car last left the pits.
        self._stint_start: float | None = None
        self.stint_laps: int = 0
        self._was_in_pits: bool = False
        self._clock_now: float = 0.0
        self._clock_kind: str = ""

    @property
    def fuel_per_lap(self) -> float:
        if not self._fuel_burns:
            return 0.0
        burns = sorted(self._fuel_burns)
        mid = len(burns) // 2
        return burns[mid] if len(burns) % 2 else (burns[mid - 1] + burns[mid]) / 2

    @property
    def stint_time(self) -> float:
        """Seconds since the stint began, 0.0 before the first driven frame."""
        if self._stint_start is None:
            return 0.0
        return max(0.0, self._clock_now - self._stint_start)

    @staticmethod
    def _clock(data: TelemetryData) -> tuple:
        # The game's own session clock where it reports one (it stops while
        # the game is paused); the wall clock otherwise. Named, because the
        # two are on different scales and a stint must be timed on one.
        if data.session_elapsed > 0:
            return "game", data.session_elapsed
        return "wall", time.monotonic()

    @property
    def theoretical_best(self) -> float:
        """Best sector 1 + best sector 2 + best sector 3, this session.

        What the lap would be if the driver strung their best sectors
        together — the "how much is still on the table" figure. 0.0 until
        every sector has been set at least once on a valid lap, so a
        half-finished first lap cannot produce a nonsense total.

        **Clean laps only, matching `sessionlog.pace.pace_facts()['theo']`
        exactly.** The rim shows this live and the post-session summary
        shows the computed-from-CSV one; a driver who sees two different
        theoretical bests for the same session has been told one of them is
        a lie, and would be right.

        Accumulated state, so it belongs here rather than on the per-frame
        snapshot — and deriving it from `laps` rather than from
        `TelemetryData.best_sector*` is deliberate: only PC2, F1 2017 and
        the mock populate those fields, so a source-level read would work
        in three games and silently return zero in the rest, F1 25 included.
        """
        s1 = [l["s1_t"] for l in self.laps if not l["invalid"] and l.get("s1_t")]
        s2 = [l["s2_t"] for l in self.laps if not l["invalid"] and l.get("s2_t")]
        s3 = [l["s3_t"] for l in self.laps if not l["invalid"] and l.get("s3_t")]
        if not (s1 and s2 and s3):
            return 0.0
        return min(s1) + min(s2) + min(s3)

    def reset(self) -> None:
        self._tracker.reset()
        self._running_verdict = {}
        self._current_lap = None
        self.laps = []
        self.best_lap = 0.0
        self.top_speed = 0.0
        self.participants = []
        self.start_position = 0
        self.position_at_finish = 0
        self.session_type = ""
        self.car_class = ""
        self._init_derived()

    def update(self, data: TelemetryData) -> None:
        self.session_type = data.session_type
        self.car_class    = data.car_class

        if data.speed > self.top_speed:
            self.top_speed = data.speed

        # The grid slot: first non-zero position of the session. Position is 0
        # until the participant data lands, so "first frame" is not enough.
        if not self.start_position and data.position > 0:
            self.start_position = int(data.position)

        if (data.finish_status and not self.position_at_finish
                and data.position > 0):
            self.position_at_finish = int(data.position)

        if data.participants:
            self.participants = data.participants

        kind, self._clock_now = self._clock(data)
        if kind != self._clock_kind:
            # The game started (or stopped) reporting its clock: restart the
            # stint on the clock now in use rather than subtract across two.
            self._clock_kind = kind
            self._stint_start = None
        if self._stint_start is None and data.speed > 1.0:
            self._stint_start = self._clock_now
        if self._was_in_pits and not data.in_pits:
            # Leaving the pit lane starts a new stint.
            self._stint_start = self._clock_now
            self.stint_laps = 0
            self._fuel_at_lap_start = 0.0
        self._was_in_pits = data.in_pits
        if not self._fuel_at_lap_start and data.fuel_remaining > 0:
            self._fuel_at_lap_start = data.fuel_remaining

        for event in self._tracker.update(data):
            if isinstance(event, Rewind):
                if event.crossed_sf:
                    # Remove committed laps that are now in the future again
                    while self.laps and self.laps[0]['num'] >= data.lap_number:
                        gone = self.laps.pop(0)
                        self.laps_done = max(0, self.laps_done - 1)
                        if not gone["invalid"]:
                            self.laps_valid = max(0, self.laps_valid - 1)
                # The burn so far belongs to a lap that is being re-driven.
                self._fuel_at_lap_start = data.fuel_remaining
            elif isinstance(event, (Restart, LineCrossed)):
                # The attempt the verdict was given on is abandoned (a
                # restart) or was only the run-up (Forza's clock restarting
                # at the line): the attempt that follows carries the same
                # lap number and must not inherit it.
                self._running_verdict.pop(event.lap_num, None)
                self._fuel_at_lap_start = data.fuel_remaining
            elif isinstance(event, LapCompleted):
                driver = self._running_verdict.pop(event.num, False)
                self.laps.insert(0, {
                    "num":      event.num,
                    "time":     event.time,
                    "invalid":  event.invalid or driver,
                    "driver_invalid": driver,
                    "game_invalid":   event.invalid,
                    "s1_t":     event.s1,
                    "s2_t":     event.s2,
                    "s3_t":     event.s3,
                    "compound": data.tyre_compound,
                })
                if len(self.laps) > _MAX_LAPS:
                    self.laps.pop()
                if not (event.invalid or driver) and (
                        self.best_lap == 0.0 or event.time < self.best_lap):
                    self.best_lap = event.time
                    self.best_lap_num = event.num
                self._lap_completed(data, valid=not (event.invalid or driver))
        self._current_lap = data.lap_number

    def _lap_completed(self, data: TelemetryData, valid: bool) -> None:
        self.laps_done += 1
        self.laps_valid += int(valid)
        self.stint_laps += 1

        fuel = data.fuel_remaining
        if 0 < fuel < self._fuel_at_lap_start:
            self._fuel_burns.append(self._fuel_at_lap_start - fuel)
            del self._fuel_burns[:-_FUEL_LAPS]
        self._fuel_at_lap_start = fuel

        sample = (data.position, data.gap_ahead, data.gap_behind)
        prev = self._gap_sample
        if prev and prev[0] == sample[0] and sample[0] > 0:
            self.gap_ahead_change = (sample[1] - prev[1]
                                     if sample[1] > 0 and prev[1] > 0 else None)
            self.gap_behind_change = (sample[2] - prev[2]
                                      if sample[2] > 0 and prev[2] > 0 else None)
        else:
            self.gap_ahead_change = self.gap_behind_change = None
        self._gap_sample = sample

    @property
    def running_lap_invalid(self) -> bool:
        """The driver has invalidated the lap still running — drawn red like
        a lap the game invalidated. Kept off TelemetryData.lap_invalid on
        purpose: that is the game's verdict, and every LapTracker would log
        it as a track-limits `invalid` event at this point on the lap."""
        return self._running_verdict.get(self._current_lap, False)

    def set_lap_invalid(self, lap_num: int, invalid: bool = True) -> None:
        """The driver's verdict, live — the same rule as the session file's
        V row: the lap still running takes it when it completes, otherwise
        the most recent completed lap of that number. The session best is
        re-derived, since the lap withdrawn may have been it."""
        if lap_num == self._current_lap:
            self._running_verdict[lap_num] = bool(invalid)
            return
        lap = next((l for l in self.laps if l["num"] == lap_num), None)  # newest first
        if lap is None:
            return
        was_invalid = lap["invalid"]
        lap["driver_invalid"] = bool(invalid)
        lap["invalid"] = bool(invalid) or lap.get("game_invalid", False)
        if lap["invalid"] != was_invalid:
            self.laps_valid += -1 if lap["invalid"] else 1
        # Touch the best only where this lap is it, or now beats it: the list
        # holds the latest laps only, so re-deriving it from scratch could
        # forget an older, faster lap that has scrolled out.
        if lap["invalid"] and lap["time"] == self.best_lap:
            valid = [l for l in self.laps if not l["invalid"] and l["time"]]
            best = min(valid, key=lambda l: l["time"]) if valid else None
            self.best_lap = best["time"] if best else 0.0
            self.best_lap_num = best["num"] if best else 0
        elif not lap["invalid"] and (self.best_lap == 0.0 or lap["time"] < self.best_lap):
            self.best_lap = lap["time"]
            self.best_lap_num = lap["num"]
