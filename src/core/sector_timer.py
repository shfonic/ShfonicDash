"""SectorTimer — sector times from a track map's sector lines.

For a source that reports no sectors (Forza Motorsport). The lines come from
the map: captured by the recorder where the game has a sector field, placed
by hand in the map editor where it has not (docs/track-format.md). Each line
is a position along the recorded line, as a fraction of its vertices — the
scale the editor places them by — so a line here is exactly where it was put.

Each frame the car is located along the line (``core.geometry.LineLocator``,
windowed so a crossover cannot hop it) and a split is taken when it passes the
next line, the time interpolated between the two packets either side. Laps,
flashbacks, restarts and Forza's start/finish clock reset come from the
caller's ``LapTracker`` events — never re-detected here.

Output matches the F1 source, so everything downstream (``LapTracker``'s
S1/S2/S3, the session file, SessionHistory, the sector widget) works as it
does for F1: ``sector`` 0/1/2, ``sector1_time`` = S1, ``sector2_time`` =
S1 + S2 (cumulative), and a ``purple`` flag for a session-best sector,
``green`` otherwise, set as each sector completes. Exactly two lines (three
sectors) are timed; the model has three sectors and a different count is
logged and left untimed rather than half-filled.

Pure logic + stdlib, unit-tested.
"""

import logging

from core.geometry import LineLocator
from core.lap_tracker import LapCompleted, LineCrossed, Restart, Rewind
from core.telemetry_model import TelemetryData

log = logging.getLogger("sector_timer")

# A car moves well under this fraction of a lap between packets; a larger
# jump is a teleport, and a line "crossed" across it was never driven.
_MAX_STEP_FRACTION = 0.05


def sector_fractions(track_map: dict) -> list:
    """The map's sector lines as fractions of the lap, in lap order."""
    length = track_map.get("game_track_length_m") or 0.0
    if length <= 0:
        return []
    return sorted(s["lap_dist_m"] / length for s in track_map.get("sectors") or []
                  if 0 < s.get("lap_dist_m", 0) < length)


class SectorTimer:

    def __init__(self, line: list, boundaries: list):
        self._loc = LineLocator(line)
        self._b = sorted(boundaries)
        self.best = [0.0, 0.0, 0.0]
        self.flags = ["", "", ""]
        self._new_lap(known_start=False)
        if len(self._b) != 2:
            log.info("%d sector line(s) on this map — three sectors need two; "
                     "sector times are off", len(self._b))

    @property
    def active(self) -> bool:
        return len(self._b) == 2 and self._loc.usable

    def _new_lap(self, known_start: bool) -> None:
        # `known_start`: the lap began at the line, so every split is real.
        # Joined part-way, the sector is placed from position and the splits
        # already passed are unknown.
        self.sector = 0 if known_start else None
        self.splits = [0.0, 0.0]          # S1 end, S2 end (lap time)
        self._prev = None                 # (fraction, lap_time) last frame

    def _sector_at(self, f: float) -> int:
        return sum(1 for b in self._b if b < f)

    def update(self, data: TelemetryData, events: list) -> None:
        """Feed one frame and the LapTracker events already computed for it,
        then write the sector fields onto ``data``."""
        if not self.active:
            return
        rewound = False
        for ev in events:
            if isinstance(ev, LapCompleted):
                if self.sector == 2 and self.splits[1] > 0 and ev.time > self.splits[1]:
                    self._complete(2, ev.time - self.splits[1])
                self._new_lap(known_start=True)
                self._loc.hint = 0
            elif isinstance(ev, (LineCrossed, Restart)):
                self._new_lap(known_start=isinstance(ev, LineCrossed))
                if isinstance(ev, LineCrossed):
                    self._loc.hint = 0
            elif isinstance(ev, Rewind):
                rewound = True

        if data.pos_valid:
            i, t, _foot, _d = self._loc.locate((data.pos_x, data.pos_z))
            f = self._loc.index_fraction(i, t)
            if rewound or self.sector is None:
                self._resume_at(f)
            elif self._prev is not None:
                self._check_crossing(f, data.lap_time)
            self._prev = (f, data.lap_time)
        else:
            self._prev = None

        data.sector = self.sector or 0
        data.sector1_time = round(self.splits[0], 3)
        data.sector2_time = round(self.splits[1], 3)
        data.sector1_flag, data.sector2_flag, data.sector3_flag = self.flags
        data.best_sector1, data.best_sector2, data.best_sector3 = (
            round(b, 3) for b in self.best)

    def _resume_at(self, f: float) -> None:
        """After a flashback, or on joining part-way: the sector is wherever
        the car now is, and any split past it is undone."""
        self.sector = self._sector_at(f)
        for k in range(self.sector, 2):
            self.splits[k] = 0.0

    def _check_crossing(self, f: float, lap_time: float) -> None:
        if self.sector >= 2:
            return
        f0, t0 = self._prev
        b = self._b[self.sector]
        if not (f0 < b <= f) or f - f0 > _MAX_STEP_FRACTION:
            return
        at = t0 + (lap_time - t0) * (b - f0) / (f - f0)
        k = self.sector
        # S1 is the time at the line; S2 the time since S1's line (and the
        # split stored for it is cumulative, as F1 reports sector2_time).
        if k == 0:
            self.splits[0] = at
            self._complete(0, at)
        elif self.splits[0] > 0:
            self.splits[1] = at
            self._complete(1, at - self.splits[0])
        self.sector = k + 1

    def _complete(self, k: int, time_s: float) -> None:
        is_best = self.best[k] == 0.0 or time_s < self.best[k]
        self.flags[k] = "purple" if is_best else "green"
        if is_best:
            self.best[k] = time_s
