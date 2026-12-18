"""RawWorldLineTracker — records the player's actual driven path as world
coordinates, independent of any recorded racing line.

Where :class:`core.line_tracker.LineTracker` stores the player's *offset from the
racing line* (a ``P`` row — meaningless without that line, and distorted if the
line is ever re-recorded), this tracker stores the **raw driven path** in the
game's own world coordinates (a ``W`` row): "the car was here, then here, …"
around the lap, resampled onto an even distance grid.

Because the path is in world space — the same space a track map is recorded in —
it:

* **works with no track map at all** (nothing to measure an offset against), and
* **survives a racing-line re-record** — the stored path never changes, so an
  old session still draws its true line when a fresh line is laid on top.

Design mirrors ``LineTracker`` exactly: fed the same ``TelemetryData`` frames and
``LapTracker`` events as the session logger, it buffers each on-track frame's
``(lap_distance, x, z)`` and, on lap completion, resamples the buffer onto
``n_stations`` evenly-spaced stations. Pit-lane frames (``in_pits``) are skipped
for the same reason the line tracker skips them. Pure logic + stdlib only, so it
is unit-testable and runs on the Mac against the mock circuit.

A source with no lap distance (Forza) is measured by its own odometer instead
— arc length from position since the lap began, the same thing the track
recorder does — with steps over ``_ODO_MAX_STEP_M`` (a teleport) ignored. The
lap also starts afresh on ``LineCrossed``, so a hotlap's run-up is not drawn as
part of the first lap.

Coordinates are stored as integer **decimetres** (metres × 10) — the unit written
to the ``W`` row — matching the ``P`` row's decimetre convention.
"""

import bisect
import math

from core.lap_tracker import LapCompleted, LineCrossed, Restart, Rewind
from core.telemetry_model import TelemetryData

# A larger step between frames is a teleport, not driving (as the recorder's).
_ODO_MAX_STEP_M = 60.0


def _resample_path(samples: list, n: int, length: float) -> list:
    """Resample ``samples`` — ``(station_m, x, z)`` triples taken around one lap —
    onto ``n`` evenly-spaced stations, returning ``(x_dm, z_dm)`` integer
    decimetre pairs. Mirrors ``line_tracker._resample_offsets`` but interpolates
    world x/z instead of a scalar offset. Returns ``None`` when there is nothing
    usable to resample.

    When ``length`` is unknown (``<= 0``) the lap's own last station is used as
    the track length — the point is a self-contained driven path that never
    needs a track map, so it must not depend on one for its distance grid."""
    pts = sorted((s, x, z) for s, x, z in samples)
    if len(pts) < 2:
        return None
    length = length if length and length > 0 else pts[-1][0]
    if length <= 0:
        return None
    # Fold onto [0, length) and re-sort, so a stray lap_distance past the line
    # (out-lap overrun) doesn't stretch the grid.
    pts = sorted(((s % length), x, z) for s, x, z in pts)
    stations = [p[0] for p in pts]
    xs = [p[1] for p in pts]
    zs = [p[2] for p in pts]
    first_s = stations[0]
    last_s = stations[-1]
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
            x = xs[-1] + (xs[0] - xs[-1]) * frac
            z = zs[-1] + (zs[0] - zs[-1]) * frac
        else:
            s0, s1 = stations[k - 1], stations[k]
            frac = 0.0 if s1 == s0 else (s - s0) / (s1 - s0)
            x = xs[k - 1] + (xs[k] - xs[k - 1]) * frac
            z = zs[k - 1] + (zs[k] - zs[k - 1]) * frac
        out.append((int(round(x * 10.0)), int(round(z * 10.0))))
    return out


class RawWorldLineTracker:

    def __init__(self, track_length_m: float = 0.0, n_stations: int = 200):
        self._length = float(track_length_m) if track_length_m else 0.0
        self._n = n_stations
        self._buf: list = []          # (station_m, x, z) for the in-progress lap
        self._completed: dict = {}    # lap_num -> [(x_dm, z_dm), …]
        self._src_has_dist = False    # see module notes: odometer until it does
        self._odo = 0.0
        self._odo_prev = None

    @property
    def active(self) -> bool:
        """Always able to record — unlike the offset tracker it needs no racing
        line. (It still only buffers frames that carry a valid world position.)"""
        return self._n > 1

    def update(self, data: TelemetryData, events: list) -> None:
        """Feed one frame plus the LapTracker events already computed for it —
        same contract as ``LineTracker.update`` (events first, then this frame's
        sample, so the frame that opens a new lap seeds the next buffer)."""
        if not self.active:
            return
        for ev in events:
            if isinstance(ev, LapCompleted):
                # An odometer lap scales to its own length: driving a wider
                # line than the map's makes it a few metres longer, and folding
                # it onto the map length would wrap its end onto its start.
                length = self._length if self._src_has_dist else 0.0
                path = _resample_path(self._buf, self._n, length)
                if path is not None:
                    self._completed[ev.num] = path
                self._new_lap()
            elif isinstance(ev, (Rewind, Restart, LineCrossed)):
                self._new_lap()
        if data.lap_distance != 0.0:
            self._src_has_dist = True
        # Skip pit-lane frames (see line_tracker) — the pit lane is not the
        # driven racing line and would drag the resampled path off the circuit.
        if not data.pos_valid or data.in_pits:
            self._odo_prev = None
            return
        if not self._src_has_dist:
            here = (data.pos_x, data.pos_z)
            if self._odo_prev is not None:
                step = math.hypot(here[0] - self._odo_prev[0],
                                  here[1] - self._odo_prev[1])
                if step <= _ODO_MAX_STEP_M:
                    self._odo += step
            self._odo_prev = here
            self._buf.append((self._odo, data.pos_x, data.pos_z))
        elif data.lap_distance >= 0.0:
            self._buf.append((data.lap_distance, data.pos_x, data.pos_z))

    def _new_lap(self) -> None:
        self._buf = []
        self._odo = 0.0
        self._odo_prev = None

    def take(self, lap_num: int):
        """The finalised driven path (``(x_dm, z_dm)`` decimetre pairs) for
        ``lap_num``, or ``None`` if the lap produced none. Removes it once taken."""
        return self._completed.pop(lap_num, None)

    def reset(self) -> None:
        self._new_lap()
        self._completed = {}
