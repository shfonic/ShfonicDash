"""Segmented rev arc — the centre cluster: RPM, gear and speed in one dial.

A ring of discrete segments sweeps around a huge gear digit, lighting green →
amber → red as the revs climb and leaving the rest dark. It replaces the
separate RPM / gear / speed boxes with the single element a real race display
is built around: the driver reads shift timing from the *shape* of the lit arc
in peripheral vision, without focusing on a number.

Geometry is shared with the analogue dial (`dial_gauge.polar` / `needle_angle`)
so both round widgets sweep identically — 270° opening at the bottom, where
the speed readout sits.

The zone thresholds are fractions of the rev range rather than absolute RPM, so
one config works for a 6,000 rpm road car and a 12,500 rpm F1 engine.
"""
import pygame

try:                                    # pragma: no cover - availability varies
    from pygame import gfxdraw as _gfx
except ImportError:                     # pragma: no cover
    _gfx = None

from .base import Widget
from .dial_gauge import START_ANGLE, SWEEP_ANGLE, needle_angle, polar
from .fonts import load_display, load_ui
from . import design_system as DS
from . import units

# Fractions of the rev range where each colour zone begins.
AMBER_AT = 0.60
RED_AT = 0.85


def segment_colours(count: int, lit: int,
                    amber_at: float = AMBER_AT, red_at: float = RED_AT) -> list:
    """Colour for each of `count` segments, given how many are lit.

    Returns the *resolved* colours, so a caller can test the ramp without a
    display. Unlit segments read as the dark trough, which is what gives the
    arc its shape at a glance.
    """
    out = []
    for i in range(count):
        if i >= lit:
            out.append(DS.PANEL3)
            continue
        fraction = i / max(1, count - 1)
        if fraction >= red_at:
            out.append(DS.RED)
        elif fraction >= amber_at:
            out.append(DS.AMBER)
        else:
            out.append(DS.GREEN)
    return out


def lit_count(rpm: float, max_rpm: float, count: int) -> int:
    """How many segments are lit at `rpm`. Clamped — an over-limit reading
    must fill the arc, never wrap back to empty."""
    if max_rpm <= 0:
        return 0
    fraction = max(0.0, min(1.0, rpm / max_rpm))
    return int(round(fraction * count))


class RevArcWidget(Widget):
    """
    Circular segmented rev counter with the gear inside it.

    Options:
        segments      number of arc blocks (default 44).
        show_speed    speed + unit below the gear (default true).
        show_rpm      numeric RPM above the gear (default true).
        show_scale    "0" and max-rpm labels at the arc ends (default true).
        amber_at / red_at   zone starts, as fractions of the rev range.
        start_angle / sweep_angle   arc geometry, degrees.
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 segments: int = 44, show_speed: bool = True,
                 show_rpm: bool = True, show_scale: bool = True,
                 show_gear: bool = True,
                 amber_at: float = AMBER_AT, red_at: float = RED_AT,
                 start_angle: float = START_ANGLE,
                 sweep_angle: float = SWEEP_ANGLE):
        super().__init__(x, y, width, height)
        self.segments = max(8, int(segments))
        self._show_speed = bool(show_speed)
        self._show_rpm = bool(show_rpm)
        self._show_scale = bool(show_scale)
        # A layout with its own large gear readout wants the ring as a pure rev
        # counter; drawing the gear twice is worse than not drawing it at all.
        self._show_gear = bool(show_gear)
        self._amber_at = float(amber_at)
        self._red_at = float(red_at)
        self._start = float(start_angle)
        self._sweep = float(sweep_angle)

        self.rpm = 0
        self.max_rpm = 8000
        self.gear = 'N'
        self.speed = 0.0
        self.pit_limiter = False

        radius = min(width, height) / 2.0
        # Saira's rendered height runs ~1.35x its point size, so the gear digit
        # has to stay near 0.6r or it swallows the RPM readout above it and the
        # speed below — both of which sit inside the ring.
        self._gear_font  = load_display(max(32, int(radius * 0.62)))
        self._speed_font = load_display(max(16, int(radius * 0.26)))
        self._rpm_font   = load_display(max(12, int(radius * 0.17)))
        # Used when the gear is hidden and RPM becomes the ring's centrepiece —
        # bigger than the corner readout, but nowhere near the gear's size.
        self._rpm_big_font = load_display(max(18, int(radius * 0.40)))
        self._lbl_font   = load_ui(max(9, int(radius * 0.10)))

    def update(self, telemetry) -> None:
        self.rpm = int(getattr(telemetry, 'rpm', 0) or 0)
        self.max_rpm = int(getattr(telemetry, 'max_rpm', 8000) or 8000)
        self.gear = str(getattr(telemetry, 'gear', 'N'))
        self.speed = float(getattr(telemetry, 'speed', 0.0))
        self.pit_limiter = bool(getattr(telemetry, 'pit_limiter', False))

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        cx = self.x + self.width / 2.0
        cy = self.y + self.height / 2.0
        outer = min(self.width, self.height) / 2.0 - 4.0
        if outer <= 12:
            surface.set_clip(None)
            return

        self._draw_arc(surface, cx, cy, outer)
        if self._show_scale:
            self._draw_scale(surface, cx, cy, outer)
        self._draw_centre(surface, cx, cy, outer)

        surface.set_clip(None)

    # ------------------------------------------------------------------

    def _draw_arc(self, surface, cx, cy, outer) -> None:
        """Radial blocks around the ring, one quad per segment.

        These were thick radial *lines* first, which looked ragged: pygame
        rasterises a wide line as an unrounded rotated rectangle, so at 44
        different angles the apparent thickness and end shape both wobble, and
        the ring reads as hand-drawn. A polygon whose corners are computed at
        the two radii is uniform by *geometry* — every segment subtends exactly
        the same angle.

        Geometry alone wasn't enough, though: `pygame.draw.polygon` does no
        anti-aliasing, so each of the four edges lands on a hard pixel
        staircase, and 44 differently-angled staircases still read as
        hand-drawn. `gfxdraw.filled_polygon` + `aapolygon` smooths the outline —
        the fill and the AA outline together, which is the standard pairing
        (filled_polygon alone is aliased; aapolygon alone is a hairline).
        Falls back to the aliased draw where gfxdraw is unavailable.
        """
        lit = lit_count(self.rpm, self.max_rpm, self.segments)
        colours = segment_colours(self.segments, lit, self._amber_at, self._red_at)

        inner = outer * 0.80
        step = self._sweep / self.segments
        # Fraction of each slot the block fills; the remainder is the gap that
        # makes them read as discrete lamps rather than a continuous band.
        half = step * 0.34

        for i, colour in enumerate(colours):
            mid = self._start + step * (i + 0.5)
            quad = (polar(cx, cy, inner, mid - half),
                    polar(cx, cy, outer, mid - half),
                    polar(cx, cy, outer, mid + half),
                    polar(cx, cy, inner, mid + half))
            if _gfx is not None:
                points = [(int(round(px)), int(round(py))) for px, py in quad]
                _gfx.filled_polygon(surface, points, colour)
                _gfx.aapolygon(surface, points, colour)
            else:
                pygame.draw.polygon(surface, colour, quad)

    def _draw_scale(self, surface, cx, cy, outer) -> None:
        """Range endpoints, tucked just inside the arc ends.

        Both are drawn in the dimmest text colour. The top of the range used to
        be red, which made a static label look like a live alert — the red
        segments at the end of the arc already say where the limit is, and they
        mean something when they light.
        """
        low = self._lbl_font.render('0', True, DS.TEXT4)
        high = self._lbl_font.render(f'{self.max_rpm / 1000:.0f}', True, DS.TEXT4)
        for surf, angle in ((low, self._start),
                            (high, self._start + self._sweep)):
            pos = polar(cx, cy, outer * 0.62, angle)
            surface.blit(surf, surf.get_rect(center=(int(pos[0]), int(pos[1]))))

    def _draw_centre(self, surface, cx, cy, outer) -> None:
        # RPM above the gear. Both sit high enough to clear the digit's cap.
        if self._show_rpm:
            rpm_y = -0.58 if self._show_gear else 0.0
            lbl_y = -0.43 if self._show_gear else 0.22
            font = self._rpm_font if self._show_gear else self._rpm_big_font
            val = font.render(f'{self.rpm:,}', True, DS.TEXT)
            surface.blit(val, val.get_rect(center=(int(cx), int(cy + outer * rpm_y))))
            lbl = self._lbl_font.render('RPM', True, DS.TEXT3)
            surface.blit(lbl, lbl.get_rect(center=(int(cx), int(cy + outer * lbl_y))))

        # The gear fills the middle. Amber "P" while the limiter is on, which
        # is the same cue GearWidget gives — a driver must not have to learn
        # two meanings for the centre of the screen.
        if self._show_gear:
            text = 'P' if self.pit_limiter else self.gear
            colour = DS.AMBER if self.pit_limiter else DS.TEXT
            gear = self._gear_font.render(text, True, colour)
            surface.blit(gear,
                         gear.get_rect(center=(int(cx), int(cy - outer * 0.02))))
            lbl = self._lbl_font.render('GEAR', True, DS.TEXT3)
            surface.blit(lbl,
                         lbl.get_rect(center=(int(cx), int(cy + outer * 0.34))))

        # Speed sits in the arc's open bottom — the 90° the sweep leaves clear.
        if self._show_speed:
            value = self._speed_font.render(
                str(int(units.convert_speed(self.speed))), True, DS.TEXT)
            surface.blit(value, value.get_rect(
                center=(int(cx), int(cy + outer * 0.60))))
            unit = self._lbl_font.render(units.speed_label().upper(), True, DS.TEXT3)
            surface.blit(unit, unit.get_rect(
                center=(int(cx), int(cy + outer * 0.80))))
