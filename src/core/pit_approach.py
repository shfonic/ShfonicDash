"""Pit-entry detection — knowing the car is heading for the pits *before* the
game does.

The game's own pit flag (F1's ``pitStatus`` → ``TelemetryData.in_pits``) is
raised at the pit entry line — which is exactly where the speeding penalty is
handed out. The moment a driver needs speed and gear to stand out is the
braking zone on the slip road *before* that line, and the game says nothing
there.

The recorded track map does. Its ``pit_lane`` is the whole driven trip — entry
road → pit lane → exit road — starting where the slip road leaves the racing
line (see the track recorder's pit pass). So "the car is on the entry road" is
a geometric question: close to the first part of the pit polyline, *and*
clearly off the racing line, *and* travelling the way the pit lane runs.

Each of the three guards closes a specific false positive:

* **Off the racing line** — the first 15–80 m of every recorded entry road
  sits on the racing line, so a car simply driving the lap is within a few
  metres of the pit polyline there. Requiring the car to be well clear of the
  line means the readout comes up once the driver has *committed* to the slip
  road, not on every lap.
* **The entry half only** — the exit road rejoins the circuit too, and a car
  passing its merge is just as close to the pit polyline. The polyline runs
  entry → exit, so the position along it says which end the car is near.
* **Travelling the way the lane runs** — measured from the car's own frame-
  to-frame movement rather than ``heading``, so it does not depend on each
  game's yaw convention.

Phases, in the order a pit stop meets them:

``PIT_APPROACH``  on the entry road, before the line — the map's verdict.
``PIT_LANE``      the game says the car is in the pit lane (``in_pits``), or
                  the driver has the pit limiter on.

Leaving the lane (``in_pits`` clearing at the exit line) ends it at once; the
exit road has no speed limit.

Pure standard library and stateful only in the latch, so it is unit-tested
with synthetic polylines.
"""

import math

from core.geometry import project_to_line

PIT_NONE, PIT_APPROACH, PIT_LANE = 0, 1, 2

# Close enough to the pit polyline to be on the entry road. The polyline is the
# driven centreline of a road a car or two wide, so 4 m is "on it" without
# reaching across to the circuit beside it.
ENTER_PIT_M = 4.0

# Far enough off the racing line that the driver has committed. Every recorded
# entry road in tracks/ reaches 6 m within 15–81 m of where it leaves the line.
ENTER_LINE_M = 6.0

# Once latched, the phase holds until the car is this far from the polyline —
# looser than the entry test so a car swinging across a wide slip road under
# braking does not flicker the readout on and off.
HOLD_PIT_M = 10.0

# Back this close to the racing line and the car has rejoined the circuit —
# whatever latched the readout, it was not a pit entry.
RELEASE_LINE_M = 4.0

# Frames the entry test must pass in a row before latching: a car running wide
# past the slip road can brush the geometry for a frame or two.
ENTER_FRAMES = 3

# Movement shorter than this between frames is too noisy to give a direction
# (a stationary car jitters by centimetres).
_MIN_STEP_M = 0.3

# The fraction of the pit polyline treated as "the entry end". The lane itself
# sits roughly in the middle, so half keeps the exit road out.
ENTRY_FRACTION = 0.5


def _arc_lengths(line: list) -> list:
    out = [0.0]
    for i in range(1, len(line)):
        out.append(out[-1] + math.hypot(line[i][0] - line[i - 1][0],
                                        line[i][1] - line[i - 1][1]))
    return out


class PitApproach:
    """Per-frame pit phase for one circuit + car class.

    `pit_lane` and `racing_line` are lists of ``(x, z)`` in the track map's
    frame. Either may be empty, in which case only the game's own signals
    (``in_pits`` / ``pit_limiter``) can raise a phase.
    """

    def __init__(self, pit_lane=None, racing_line=None):
        self._pit = [tuple(p[:2]) for p in (pit_lane or [])]
        self._line = [tuple(p[:2]) for p in (racing_line or [])]
        self._cum = _arc_lengths(self._pit) if len(self._pit) >= 2 else []
        self._entry_len = (self._cum[-1] * ENTRY_FRACTION) if self._cum else 0.0
        self._bbox = None
        if self._cum:
            entry = [p for p, s in zip(self._pit, self._cum)
                     if s <= self._entry_len]
            # Include the vertex that closes the entry window, so the last
            # segment is inside the box too.
            if len(entry) < len(self._pit):
                entry.append(self._pit[len(entry)])
            xs = [p[0] for p in entry]
            zs = [p[1] for p in entry]
            m = HOLD_PIT_M
            self._bbox = (min(xs) - m, min(zs) - m, max(xs) + m, max(zs) + m)
        self.reset()

    @property
    def has_map(self) -> bool:
        return bool(self._cum) and len(self._line) >= 2

    def reset(self) -> None:
        self._latched = False
        self._streak = 0
        self._prev_pos = None
        self.phase = PIT_NONE

    def update(self, data) -> int:
        """Feed one TelemetryData snapshot; returns the phase for this frame."""
        if getattr(data, "game_paused", False):
            self._prev_pos = None
            self._streak = 0
            self.phase = PIT_NONE
            return self.phase

        # The game's word is final once it has one. Garage (driver_status 0)
        # is excluded: a car parked in the garage is "in the pits" to the game,
        # but there is no speed to manage there and the dashboard is what the
        # driver wants to see while waiting.
        in_garage = getattr(data, "driver_status", 4) == 0
        if (getattr(data, "in_pits", False) and not in_garage) \
                or getattr(data, "pit_limiter", False):
            self._latched = False
            self._streak = 0
            self._remember(data)
            self.phase = PIT_LANE
            return self.phase

        self.phase = PIT_APPROACH if self._map_approach(data) else PIT_NONE
        return self.phase

    # ------------------------------------------------------------------

    def _remember(self, data) -> None:
        if getattr(data, "pos_valid", False):
            self._prev_pos = (float(data.pos_x), float(data.pos_z))

    def _map_approach(self, data) -> bool:
        if not self.has_map or not getattr(data, "pos_valid", False):
            self._latched = False
            self._streak = 0
            self._prev_pos = None
            return False

        pos = (float(data.pos_x), float(data.pos_z))
        prev, self._prev_pos = self._prev_pos, pos

        x0, z0, x1, z1 = self._bbox
        if not (x0 <= pos[0] <= x1 and z0 <= pos[1] <= z1):
            # Nowhere near the entry road — the cheap exit that keeps this off
            # the Pi's frame budget for all but a few seconds of every lap.
            self._latched = False
            self._streak = 0
            return False

        foot, i, d_pit = project_to_line(pos, self._pit)
        if i < 0:
            return False
        along = self._cum[i] + math.hypot(foot[0] - self._pit[i][0],
                                          foot[1] - self._pit[i][1])

        if self._latched:
            # Released by drifting off the pit road, or by rejoining the
            # racing line. A real pit entry never comes back near the line
            # before the exit (every recorded pit road stays >= 6 m clear of
            # it until the merge), so the second test costs a genuine entry
            # nothing — and it is what stops a car that ran wide on the pit
            # side from carrying the readout down a straight the pit lane
            # runs beside.
            if d_pit <= HOLD_PIT_M and \
                    project_to_line(pos, self._line)[2] >= RELEASE_LINE_M:
                return True
            self._latched = False
            self._streak = 0
            return False

        if d_pit > ENTER_PIT_M or along > self._entry_len:
            self._streak = 0
            return False

        d_line = project_to_line(pos, self._line)[2]
        if d_line < ENTER_LINE_M or d_line <= d_pit:
            self._streak = 0
            return False

        if prev is not None:
            mx, mz = pos[0] - prev[0], pos[1] - prev[1]
            if math.hypot(mx, mz) >= _MIN_STEP_M:
                tx = self._pit[i + 1][0] - self._pit[i][0]
                tz = self._pit[i + 1][1] - self._pit[i][1]
                if mx * tx + mz * tz <= 0:
                    self._streak = 0
                    return False
            else:
                # Too slow to tell a direction — neither confirms nor denies.
                return False
        else:
            return False

        self._streak += 1
        if self._streak >= ENTER_FRAMES:
            self._latched = True
            return True
        return False
