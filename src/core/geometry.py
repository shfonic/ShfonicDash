"""Shared 2-D polyline geometry — projection of a point onto a line.

Factored out of ``track_recorder`` so the track recorder and the racing-line
adherence tracker (``core/line_tracker``) share one projection implementation
rather than each carrying a copy. Coordinates are the recorder's game-agnostic
horizontal plane (X / Z, metres); ``pt`` and every vertex are ``(x, z)`` pairs.

**Sign convention** (``signed_offset``): the perpendicular offset is *positive to
the right of the direction of travel* and negative to the left, where "right" is
the tangent rotated by −90° in the (x, z) plane — ``right = (tangent_z,
-tangent_x)``. ``sessionlog.lines`` reconstructs the driven line from a stored
offset profile using the *same* convention, so a positive offset always lands on
the same side in both the capture (here) and the render (there). The label
left/right is only as trustworthy as the game's world handedness, but the
reconstruction is self-consistent regardless, which is what the mini-map needs.
"""

import math


def pt_dist(a: tuple, b: tuple) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def project_to_line(pt: tuple, line: list):
    """Perpendicular projection of ``pt`` onto the nearest *segment* of ``line``,
    as ``(foot_point, segment_start_index, distance)``. Segment distance (not
    vertex distance) is what makes a tight "on the track" band meaningful — with
    ~15 m vertex spacing a car dead on the line can still be 7 m from any vertex.
    Returns ``(None, -1, inf)`` for a degenerate line."""
    best = (None, -1, float("inf"))
    for i in range(len(line) - 1):
        foot, _t, d = project_segment(pt, line, i)
        if d < best[2]:
            best = (foot, i, d)
    return best


def project_segment(pt: tuple, line: list, i: int):
    """Projection of ``pt`` onto the one segment ``line[i] → line[i + 1]``, as
    ``(foot_point, t, distance)`` with ``t`` in [0, 1] along the segment."""
    ax, az = line[i]
    bx, bz = line[i + 1]
    dx, dz = bx - ax, bz - az
    l2 = dx * dx + dz * dz
    if l2 == 0.0:
        return line[i], 0.0, pt_dist(pt, line[i])
    t = max(0.0, min(1.0, ((pt[0] - ax) * dx + (pt[1] - az) * dz) / l2))
    foot = (ax + t * dx, az + t * dz)
    return foot, t, pt_dist(pt, foot)


def side_of(pt: tuple, foot: tuple, line: list, i: int) -> float:
    """``+1`` when ``pt`` is right of travel along segment ``i`` (the module's
    sign convention), ``-1`` when left."""
    tx, tz = line[i + 1][0] - line[i][0], line[i + 1][1] - line[i][1]
    dot = (pt[0] - foot[0]) * tz + (pt[1] - foot[1]) * (-tx)
    return 1.0 if dot >= 0 else -1.0


def signed_offset(pt: tuple, line: list) -> float:
    """Signed perpendicular distance of ``pt`` from ``line`` (metres), positive to
    the right of travel (see module sign convention), 0.0 for a degenerate line.

    Used per-frame by the line tracker to record how far off the racing line the
    player drove; the sign lets ``sessionlog.lines`` put the driven line back on
    the correct side when it reconstructs the mini-map overlay."""
    foot, i, d = project_to_line(pt, line)
    if i < 0 or foot is None:
        return 0.0
    # Right-hand normal = tangent rotated -90°; positive dot ⇒ pt is to the right.
    return d * side_of(pt, foot, line, i)


# Segments either side of the last fix searched by LineLocator. A recorded
# line has ~400 vertices, so 25 is ~6 % of a lap — several frames' driving at
# any speed, and far short of the other leg of a crossover.
SEARCH_SEGMENTS = 25

# Further than this from the windowed foot and the window has lost the car
# (a teleport nothing reported) — search the whole line instead.
SEARCH_LOST_M = 40.0


class LineLocator:
    """Where along a closed recorded line a car is, frame after frame.

    For a source with no lap distance (Forza): each fix projects the car onto
    the segments near the previous fix's, so a circuit that crosses itself
    cannot hop the car to the other leg; it falls back to the whole line when
    it has no previous fix or the window has lost the car. Shared by the line
    tracker (racing-line offsets) and the sector timer.
    """

    def __init__(self, line: list):
        self.line = [tuple(p) for p in line]
        self.hint = None              # segment of the last fix; None = unknown
        self.cum = [0.0]              # arc length at each vertex
        for a, b in zip(self.line, self.line[1:]):
            self.cum.append(self.cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))

    @property
    def usable(self) -> bool:
        return len(self.line) >= 2

    def locate(self, pt: tuple):
        """``(segment, t, foot, distance)`` for ``pt``, and remembers it."""
        nseg = len(self.line) - 1
        if self.hint is None:
            segs = range(nseg)
        else:
            segs = [(self.hint + k) % nseg
                    for k in range(-SEARCH_SEGMENTS, SEARCH_SEGMENTS + 1)]
        best = self._nearest(pt, segs)
        if self.hint is not None and best[3] > SEARCH_LOST_M:
            best = self._nearest(pt, range(nseg))
        self.hint = best[0]
        return best

    def index_fraction(self, seg: int, t: float) -> float:
        """Position as a fraction of the line's vertices — the scale the map
        editor places things by (``posAtDistance``)."""
        return (seg + t) / (len(self.line) - 1)

    def arc_fraction(self, seg: int, t: float) -> float:
        """Position as a fraction of the line's arc length."""
        if not self.cum[-1]:
            return 0.0
        along = self.cum[seg] + t * (self.cum[seg + 1] - self.cum[seg])
        return along / self.cum[-1]

    def _nearest(self, pt: tuple, segs) -> tuple:
        best = (0, 0.0, self.line[0], float("inf"))
        for i in segs:
            foot, t, d = project_segment(pt, self.line, i)
            if d < best[3]:
                best = (i, t, foot, d)
        return best
