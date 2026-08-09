"""Fine-tick rev sweep — a scale with a marker, not a bar that fills.

Distinct from `RevArcWidget`, and deliberately so. The race ring fills with
colour so shift timing reads from the *shape* of the lit arc. This one is a
printed scale: a shallow ~200° sweep of many thin ticks, white through the
usable range and red over the limit, with a single bright marker riding it.

That difference is the point. On a road car the rev counter is a reference you
glance at, not a shift light — nothing is "used up" as the needle climbs, so a
filling bar tells the wrong story. The redline is a property of the engine and
is printed on the dial, present whether you are near it or not.

Geometry is shared with the other round widgets (`dial_gauge.polar`), so all
three sweep from the same origin.
"""
import pygame

from .base import Widget
from .dial_gauge import polar
from .fonts import load_display, load_ui
from . import design_system as DS

# A shallow arc opening downward — wider and flatter than the race ring, which
# leaves the middle free for the readout and the ends free for the scale.
START_ANGLE = 260.0
SWEEP_ANGLE = 200.0

REDLINE_AT = 0.82        # fraction of the rev range printed red
# 121, not 120: majors are every 15th tick, and (121-1) divides by 15 exactly,
# so a major lands on both the first and the last tick. With 120 the scale ran
# out before the top and the highest number was never printed.
MINOR_TICKS = 121
MAJOR_EVERY = 15


def tick_angle(index: int, count: int,
               start: float = START_ANGLE, sweep: float = SWEEP_ANGLE) -> float:
    """Degrees clockwise from 12 o'clock for tick `index` of `count`."""
    if count <= 1:
        return start
    return start + sweep * index / (count - 1)


def marker_fraction(rpm: float, max_rpm: float) -> float:
    """Where the marker sits on the scale, 0–1 and clamped."""
    if max_rpm <= 0:
        return 0.0
    return max(0.0, min(1.0, rpm / max_rpm))


class RevSweepWidget(Widget):
    """
    Fine-tick rev scale with a travelling marker.

    Options:
        ticks        minor tick count (default 121).
        redline      fraction of the range printed red (default 0.82).
        major_every  ticks between numbered majors (default 15).
        show_rpm     numeric readout in the middle (default true).
        marker_colour  `accent` (default, the skin's CYAN) | `text`.
        start_angle / sweep_angle   arc geometry, degrees.
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 ticks: int = MINOR_TICKS, redline: float = REDLINE_AT,
                 major_every: int = MAJOR_EVERY, show_rpm: bool = True,
                 marker_colour: str = 'accent',
                 start_angle: float = START_ANGLE,
                 sweep_angle: float = SWEEP_ANGLE):
        super().__init__(x, y, width, height)
        self.ticks = max(12, int(ticks))
        self.redline = float(redline)
        self.major_every = max(2, int(major_every))
        self._show_rpm = bool(show_rpm)
        self._marker_accent = marker_colour != 'text'
        self._start = float(start_angle)
        self._sweep = float(sweep_angle)

        self.rpm = 0
        self.max_rpm = 8000

        # The arc is shallow, so its usable radius comes from the width; the
        # box is wider than it is tall and half the height is below the sweep.
        radius = min(width / 2.0, height / 1.15)
        self._rpm_font = load_display(max(18, int(radius * 0.30)))
        self._lbl_font = load_ui(max(9, int(radius * 0.11)))
        self._num_font = load_ui(max(10, int(radius * 0.15)))

    def update(self, telemetry) -> None:
        self.rpm = int(getattr(telemetry, 'rpm', 0) or 0)
        self.max_rpm = int(getattr(telemetry, 'max_rpm', 8000) or 8000)

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        cx = self.x + self.width / 2.0
        outer = min(self.width / 2.0, self.height / 1.15) - 6.0
        if outer <= 12:
            surface.set_clip(None)
            return
        # Sat low in the box: the sweep opens downward, so its centre of
        # curvature belongs below the middle of the widget.
        cy = self.y + outer + 10

        self._draw_ticks(surface, cx, cy, outer)
        self._draw_numbers(surface, cx, cy, outer)
        self._draw_marker(surface, cx, cy, outer)
        if self._show_rpm:
            self._draw_readout(surface, cx, cy, outer)

        surface.set_clip(None)

    # ------------------------------------------------------------------

    def _draw_ticks(self, surface, cx, cy, outer) -> None:
        """Many thin radial ticks. Majors run longer and brighter, and the
        stretch past the redline is red whatever the revs are doing — it is
        printed on the dial, not lit by the engine."""
        inner_minor = outer - max(5, outer * 0.10)
        inner_major = outer - max(9, outer * 0.17)

        for i in range(self.ticks):
            frac = i / (self.ticks - 1)
            angle = tick_angle(i, self.ticks, self._start, self._sweep)
            major = (i % self.major_every) == 0

            if frac >= self.redline:
                colour = DS.RED
            else:
                colour = DS.TEXT2 if major else DS.TEXT4
            inner = inner_major if major else inner_minor

            p0 = polar(cx, cy, inner, angle)
            p1 = polar(cx, cy, outer, angle)
            if major:
                pygame.draw.line(surface, colour, p0, p1, 2)
            else:
                pygame.draw.aaline(surface, colour, p0, p1)

    def _draw_numbers(self, surface, cx, cy, outer) -> None:
        """Majors numbered in thousands, printed inside the tick ring."""
        radius = outer - max(16, outer * 0.26)
        for i in range(0, self.ticks, self.major_every):
            frac = i / (self.ticks - 1)
            value = self.max_rpm * frac / 1000.0
            angle = tick_angle(i, self.ticks, self._start, self._sweep)
            colour = DS.RED if frac >= self.redline else DS.TEXT2
            surf = self._num_font.render(f'{value:.0f}', True, colour)
            pos = polar(cx, cy, radius, angle)
            surface.blit(surf, surf.get_rect(center=(int(pos[0]), int(pos[1]))))

    def _draw_marker(self, surface, cx, cy, outer) -> None:
        """One bright blade at the current revs, overhanging both ends of the
        tick band so it stays findable against a dense scale."""
        angle = self._start + self._sweep * marker_fraction(self.rpm, self.max_rpm)
        colour = DS.CYAN if self._marker_accent else DS.TEXT
        p0 = polar(cx, cy, outer - max(12, outer * 0.22), angle)
        p1 = polar(cx, cy, outer + 3, angle)
        pygame.draw.line(surface, colour, p0, p1, 3)

    def _draw_readout(self, surface, cx, cy, outer) -> None:
        val = self._rpm_font.render(f'{self.rpm:,}', True, DS.TEXT)
        surface.blit(val, val.get_rect(center=(int(cx), int(cy - outer * 0.22))))
        lbl = self._lbl_font.render('RPM', True, DS.TEXT3)
        surface.blit(lbl, lbl.get_rect(center=(int(cx), int(cy - outer * 0.04))))
