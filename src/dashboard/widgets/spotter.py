"""
Spotter radar — top-down proximity view centred on the player's car.

Opponent cars (TelemetryData.opponents_pos) are drawn as rectangles around
the player, coloured by threat: subtle grey when merely nearby, AMBER when
close, RED when alongside. Unlike the ahead/behind gap strip
(ProximityWidget), this widget is spatial — it is the only cue that a car
is alongside in cockpit views with no mirrors.

The projection and threat maths live in module-level functions so they can
be unit-tested without pygame; every forward/right expression is inside
`to_local`, so a chirality fix verified against a real game is a one-line
change.
"""
import math

import pygame
from .base import Widget
from . import design_system as DS

CAR_LENGTH_M = 5.6       # modern F1 car
CAR_WIDTH_M = 2.0
ALONGSIDE_LONG_M = 5.6   # |ahead| within one car length → overlapping
ALONGSIDE_LAT_M = 4.0    # ≈2 car widths — "alongside" lateral window
CLOSE_RADIUS_M = 12.0    # amber zone radius


def to_local(dx: float, dz: float, heading: float) -> tuple:
    """
    World-frame offset (dx, dz) from the player → player-local (right, ahead)
    in metres. Heading is the shared model convention (F1 yaw: 0 faces +Z,
    increasing toward +X), so forward = (sin h, cos h) in (x, z).

    **Chirality verified on the rig, 2026-08-08.** The right vector was
    originally derived as (cos h, −sin h) — correct for a *right-handed* x-z
    plane — and the radar came out mirrored: a car passing on the right
    appeared on the left. F1 reports world position in a **left-handed** frame
    (x right, y up, z forward, as DirectX and Unity do), which flips the sense
    of "right" about the forward axis. Hence (−cos h, sin h).

    Everything about the radar's handedness is this one expression, so if a
    future source turns out to be right-handed it is negated here and nowhere
    else.
    """
    sin_h, cos_h = math.sin(heading), math.cos(heading)
    ahead = dx * sin_h + dz * cos_h
    right = dz * sin_h - dx * cos_h
    return right, ahead


def threat_level(right: float, ahead: float) -> int:
    """0 = clear-ish, 1 = close (amber), 2 = alongside (red)."""
    if abs(ahead) <= ALONGSIDE_LONG_M and abs(right) <= ALONGSIDE_LAT_M:
        return 2
    if math.hypot(right, ahead) <= CLOSE_RADIUS_M:
        return 1
    return 0


def car_corners(right: float, ahead: float, rel_yaw: float,
                length: float = CAR_LENGTH_M, width: float = CAR_WIDTH_M) -> list:
    """
    Corners of a car rectangle centred at (right, ahead) in player-local
    metres, rotated by rel_yaw (opponent yaw − player heading; 0 = pointing
    the same way as the player). Returns [(right, ahead), …] × 4.

    **Direction of rotation follows `to_local`'s handedness.** Projecting an
    opponent's nose (sin y, cos y) onto that local basis gives
    (−sin(y − h), cos(y − h)): because yaw increases toward world +X and local
    "right" points along −X, a rising rel_yaw swings the nose toward *negative*
    right. So the rotation here runs the opposite way to the textbook
    right-handed matrix — with +sin the cars steered visibly the wrong way, a
    car turning left leaning right, while sitting in the correct place.
    """
    sin_r, cos_r = math.sin(rel_yaw), math.cos(rel_yaw)
    half_l, half_w = length / 2.0, width / 2.0
    corners = []
    for cw, cl in ((-half_w, half_l), (half_w, half_l),
                   (half_w, -half_l), (-half_w, -half_l)):
        # Local car axes: +cl towards its own nose (−sin_r, cos_r),
        # +cw to its own right (cos_r, sin_r).
        corners.append((right + cw * cos_r - cl * sin_r,
                        ahead + cw * sin_r + cl * cos_r))
    return corners


_THREAT_COLORS = (DS.TEXT4, DS.AMBER, DS.RED)

# Side-glow geometry. Drawn as bands rather than one line per pixel — 28 rects
# per side is a cost the Pi will not notice on a 60 fps frame. Strength is
# deliberately low: at 0.55 the glow stopped reading as light bleeding in and
# became a solid coloured block sitting beside the radar.
GLOW_DEPTH = 0.26        # fraction of the widget width the glow reaches in
GLOW_BANDS = 28
GLOW_STRENGTH = 0.38     # peak blend toward the threat colour, at the edge


def side_threats(opponents, pos, heading) -> tuple:
    """Worst threat level on each side of the car: `(left, right)`.

    Kept module-level and pygame-free, like the rest of the radar's maths, so
    the thing that decides whether a warning fires can be tested directly.
    """
    px, pz = pos
    left = right = 0
    for opp in opponents or ():
        r, a = to_local(opp['x'] - px, opp['z'] - pz, heading)
        level = threat_level(r, a)
        if not level:
            continue
        if r < 0:
            left = max(left, level)
        else:
            right = max(right, level)
    return left, right


class SpotterWidget(Widget):
    """
    Radar view of the cars around the player. `range_m` is the distance in
    metres from the player to the top edge of the widget; the horizontal
    coverage follows from the widget's aspect ratio (uniform scale). Shows
    in any session type — gated only on pos_valid.
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 range_m: float = 25.0, side_glow: bool = True):
        super().__init__(x, y, width, height)
        self.range_m = float(range_m)
        # The threat colour bleeding in from the threatened edge. Peripheral
        # vision is close to blind to shape and detail but very sensitive to a
        # brightness change at the edge of view — which is the only kind of
        # glance available mid-corner, when knowing a car is there matters most.
        self._side_glow = bool(side_glow)
        self._pos = (0.0, 0.0)      # (x, z)
        self._heading = 0.0
        self._valid = False
        self._opponents = []

    def update(self, telemetry) -> None:
        self._pos = (float(getattr(telemetry, 'pos_x', 0.0)),
                     float(getattr(telemetry, 'pos_z', 0.0)))
        self._heading = float(getattr(telemetry, 'heading', 0.0))
        self._valid = bool(getattr(telemetry, 'pos_valid', False))
        self._opponents = getattr(telemetry, 'opponents_pos', []) or []

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        # Behind everything, so the cars and the reference ring stay crisp on
        # top of it — the glow is ambient, not another object to read.
        if self._side_glow and self._valid:
            left, right = side_threats(self._opponents, self._pos, self._heading)
            self._draw_side_glow(surface, left, right)

        cx = self.x + self.width // 2
        cy = self.y + self.height // 2
        scale = (self.height / 2.0 - 6.0) / self.range_m

        # Reference geometry: amber-zone ring + centre cross.
        pygame.draw.circle(surface, DS.BORDER, (cx, cy),
                           int(CLOSE_RADIUS_M * scale), width=1)
        pygame.draw.line(surface, DS.BORDER,
                         (self.x + 4, cy), (self.x + self.width - 5, cy))
        pygame.draw.line(surface, DS.BORDER,
                         (cx, self.y + 4), (cx, self.y + self.height - 5))

        if self._valid:
            self._draw_opponents(surface, cx, cy, scale)

        # Player last, on top — always points up by construction.
        player_color = DS.TEXT if self._valid else DS.TEXT4
        pw = max(2, int(CAR_WIDTH_M * scale))
        pl = max(4, int(CAR_LENGTH_M * scale))
        pygame.draw.rect(surface, player_color,
                         pygame.Rect(cx - pw // 2, cy - pl // 2, pw, pl),
                         border_radius=3)

        surface.set_clip(None)

    def _draw_side_glow(self, surface, left: int, right: int) -> None:
        """Threat colour fading inward from whichever edge the car is on.

        Blended against the widget's own background rather than drawn with
        per-pixel alpha: SRCALPHA in a 60 fps loop is the one thing the design
        system avoids everywhere else, and a pre-blended band is identical here.
        """
        depth = max(4, int(self.width * GLOW_DEPTH))
        band_w = max(1, depth // GLOW_BANDS)

        for level, from_left in ((left, True), (right, False)):
            if not level:
                continue
            colour = _THREAT_COLORS[level]
            for i in range(GLOW_BANDS):
                t = 1.0 - i / GLOW_BANDS
                blend = DS._lerp(DS.PANEL, colour, t * t * GLOW_STRENGTH)
                offset = i * band_w
                bx = (self.x + offset if from_left
                      else self.x + self.width - offset - band_w)
                pygame.draw.rect(surface, blend,
                                 pygame.Rect(bx, self.y + 1, band_w,
                                             self.height - 2))

    def _draw_opponents(self, surface, cx: int, cy: int, scale: float) -> None:
        px, pz = self._pos
        half_w_m = (self.width / 2.0) / scale
        cars = []
        for opp in self._opponents:
            right, ahead = to_local(opp['x'] - px, opp['z'] - pz, self._heading)
            if abs(ahead) > self.range_m + CAR_LENGTH_M:
                continue
            if abs(right) > half_w_m + CAR_LENGTH_M:
                continue
            cars.append((threat_level(right, ahead), right, ahead,
                         opp['yaw'] - self._heading))

        # Grey first, red last, so the dangerous car is never occluded.
        cars.sort(key=lambda c: c[0])
        for threat, right, ahead, rel_yaw in cars:
            points = [(cx + r * scale, cy - a * scale)
                      for r, a in car_corners(right, ahead, rel_yaw)]
            pygame.draw.polygon(surface, _THREAT_COLORS[threat], points)
            pygame.draw.polygon(surface, DS.BORDER2, points, width=1)
