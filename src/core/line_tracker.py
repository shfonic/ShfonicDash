"""LineTracker — records how far the player drove from the recorded racing line.

Fed the same ``TelemetryData`` frames and the same ``LapTracker`` events as the
session logger, it buffers the per-frame perpendicular offset from the class
racing line and, on each completed lap, resamples that buffer onto the racing
line's station grid to produce one **offset profile** — a signed metre value per
station (see ``core.geometry`` for the sign convention). The logger writes the
profile as a ``P`` row; ``sessionlog.lines`` derives all coaching numbers (corner
adherence, notes, the player-vs-line mini-map) from it, so the Pi and the
companion always agree.

Design notes
------------
* **Lap / rewind detection is delegated to ``LapTracker``** (the project's single
  source of truth) — this tracker never re-detects them. It reacts to the
  ``LapCompleted`` / ``Rewind`` / ``Restart`` events the logger already computes,
  finalising a lap's buffer on completion and discarding it on a rewind/restart.
* **Pure logic + stdlib only** (no pygame), so it is unit-testable and mirrors
  ``LapTracker`` / ``LapDeltaTracker``.
* Only on-track frames with valid world position and a non-negative lap
  distance are buffered — the Time-Trial run-up before the S/F line and
  pit-lane frames (``in_pits``) are skipped (the pit lane sits ~20 m off the
  racing line and would alias into the pit-straight stations).

* **A source with no lap distance** (Forza) is placed along the lap by
  projecting the car onto the racing line itself: the station is the foot's
  share of the line's arc length, scaled to the map's length. The search runs
  over the segments near the last frame's (``core.geometry.LineLocator``) so a circuit
  that crosses itself cannot hop the car to the other leg, falling back to the
  whole line after a gap or when the window has lost the car. A lap starts
  afresh on ``LineCrossed`` as well (Forza's clock restarting at the line
  after a run-up), so the run-up is not mixed into the first lap.

Offsets are stored as integer **decimetres** (metres × 10) — the unit written to
the CSV — bounded to a sane range so a projection glitch can't emit a wild value.
"""

import bisect

from core.geometry import LineLocator, side_of, signed_offset
from core.lap_tracker import LapCompleted, LineCrossed, Restart, Rewind
from core.telemetry_model import TelemetryData

# Clamp a single station's offset to ±200 m in decimetres — beyond this the
# projection has gone wrong (wrong lap, teleport) and the value is meaningless.
_MAX_OFFSET_DM = 2000



def _resample_offsets(samples: list, n: int, length: float) -> list:
    """Resample ``samples`` — ``(station_m, offset_m)`` pairs taken around one lap
    — onto ``n`` evenly-spaced stations, returning integer decimetres per station.

    The car's lap distance increases monotonically, so the samples are ordered by
    station; each grid station's value is linearly interpolated between the two
    bracketing samples, wrapping across the start/finish line. Returns ``None``
    when there is nothing usable to resample."""
    pts = sorted((s % length, o) for s, o in samples if length > 0)
    if len(pts) < 2:
        return None
    stations = [p[0] for p in pts]
    offs = [p[1] for p in pts]
    first_s, first_o = stations[0], offs[0]
    last_s, last_o = stations[-1], offs[-1]
    out = []
    for i in range(n):
        s = i * length / n
        k = bisect.bisect_left(stations, s)
        if k == 0 or k >= len(stations):
            # Before the first / after the last sample: bridge the S/F gap
            # between the last and first samples (a wrap of `length`).
            span = (first_s + length) - last_s
            frac = 0.0 if span <= 0 else (
                ((s - last_s) if s >= last_s else (s + length - last_s)) / span)
            val = last_o + (first_o - last_o) * frac
        else:
            s0, s1 = stations[k - 1], stations[k]
            o0, o1 = offs[k - 1], offs[k]
            frac = 0.0 if s1 == s0 else (s - s0) / (s1 - s0)
            val = o0 + (o1 - o0) * frac
        dm = int(round(val * 10.0))
        out.append(max(-_MAX_OFFSET_DM, min(_MAX_OFFSET_DM, dm)))
    return out


class LineTracker:

    def __init__(self, racing_line: list, track_length_m: float,
                 n_stations: int = 0):
        self._line = [tuple(p) for p in racing_line]
        self._length = float(track_length_m) if track_length_m else 0.0
        self._n = n_stations or len(self._line)
        self._buf: list = []          # (station_m, offset_m) for the in-progress lap
        self._completed: dict = {}    # lap_num -> [offset decimetres]
        # Whether the source has ever reported a lap distance. Until it does,
        # frames are placed by projection onto the line (see module notes).
        self._src_has_dist = False
        self._locator = LineLocator(self._line)

    @property
    def active(self) -> bool:
        """True when a usable racing line and track length are present."""
        return len(self._line) >= 2 and self._length > 0 and self._n > 1

    def update(self, data: TelemetryData, events: list) -> None:
        """Feed one frame plus the LapTracker events already computed for it.

        Events are handled first (a completed lap finalises the buffer built from
        the *previous* frames; a rewind/restart discards it), then this frame's
        offset is buffered — so the frame that opens a new lap seeds the next
        buffer instead of contaminating the lap that just closed."""
        if not self.active:
            return
        for ev in events:
            if isinstance(ev, LapCompleted):
                profile = _resample_offsets(self._buf, self._n, self._length)
                if profile is not None:
                    self._completed[ev.num] = profile
                self._buf = []
            elif isinstance(ev, LineCrossed):
                # The car is at the start/finish line, which is where the
                # recorded line begins: search from there, not the whole line
                # (a first search of everything can land on a crossover's
                # other leg and follow it). A completed lap needs nothing —
                # the window already wraps from the line's end to its start.
                self._buf = []
                self._locator.hint = 0
            elif isinstance(ev, (Rewind, Restart)):
                self._buf = []
                self._locator.hint = None    # landed somewhere unknown
        if data.lap_distance != 0.0:
            self._src_has_dist = True
        # Skip pit-lane frames: the pit lane runs parallel to the pit straight
        # at the same lap distance, so a car in the pits sits ~20 m off the
        # racing line. Buffering those frames aliases the on-track and pit-lane
        # samples that share a station near S/F, producing a violent squiggle in
        # the reconstructed line on out-/in-laps (practice & qualifying). The
        # track recorder and session logger exclude pit frames for the same
        # reason; the resampler bridges straight across the un-driven S/F gap.
        if not data.pos_valid or data.in_pits:
            self._locator.hint = None
            return
        if not self._src_has_dist:
            self._buf.append(self._place((data.pos_x, data.pos_z)))
        elif data.lap_distance >= 0.0:
            off = signed_offset((data.pos_x, data.pos_z), self._line)
            self._buf.append((data.lap_distance, off))

    def _place(self, pt: tuple) -> tuple:
        """``(station_m, offset_m)`` for a frame with no lap distance, by
        projection onto the racing line near the previous frame's segment."""
        i, t, foot, d = self._locator.locate(pt)
        station = self._locator.arc_fraction(i, t) * self._length
        return station, d * side_of(pt, foot, self._line, i)

    def take(self, lap_num: int):
        """The finalised offset profile (decimetres per station) for ``lap_num``,
        or ``None`` if the lap produced none. Removes it once taken."""
        return self._completed.pop(lap_num, None)

    def reset(self) -> None:
        self._buf = []
        self._completed = {}
        self._locator.hint = None
