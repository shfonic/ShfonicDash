"""Analogue dial gauge — a swept needle over a tick-marked arc.

Nothing else in the widget set is round, so this is what lets a config look
like a road car's instrument binnacle rather than a race data screen. It is
deliberately generic: `source` picks which telemetry value drives the needle
and everything else (range, ticks, redline, sweep) has a sensible default per
source that a config can override.

Like the spotter, the geometry is module-level pure functions so the sweep and
tick placement can be unit-tested without pygame.
"""
import math

import pygame

from .base import Widget
from .fonts import load_display, load_ui
from . import design_system as DS
from . import units

# Default dial geometry: a 270° sweep from the 7-o'clock position clockwise to
# 5 o'clock, leaving the dead zone at the bottom where every real tachometer
# puts it. That gap is also where the unit caption goes.
START_ANGLE = 225.0   # degrees clockwise from 12 o'clock, where the scale begins
SWEEP_ANGLE = 270.0

# Per-source defaults. `max: None` means "read it from telemetry each frame"
# (a car's own rev limit / tank size). `scale` divides the tick *labels* only —
# a tacho is marked 1–8, not 1000–8000 — while the readout stays true.
SOURCES = {
    'rpm':      {'label': 'RPM',   'unit': '',      'max': None, 'step': 1000,
                 'redline': 0.90, 'scale': 0.001},
    'speed':    {'label': 'SPEED', 'unit': None,    'max': 320.0, 'step': 40,
                 'redline': None},
    'fuel':     {'label': 'FUEL',  'unit': '',      'max': None, 'step': None,
                 'redline': None, 'low': 0.15},
    'ers':      {'label': 'ERS',   'unit': '%',     'max': 100.0, 'step': 25,
                 'redline': None},
    'throttle': {'label': 'THR',   'unit': '%',     'max': 100.0, 'step': 25,
                 'redline': None},
    'brake':    {'label': 'BRAKE', 'unit': '%',     'max': 100.0, 'step': 25,
                 'redline': None},
}


def needle_angle(value: float, lo: float, hi: float,
                 start: float = START_ANGLE, sweep: float = SWEEP_ANGLE) -> float:
    """Degrees clockwise from 12 o'clock for `value` on a [lo, hi] scale.

    Clamped to the ends of the sweep — a needle that wrapped past its stop
    on an over-range value would read as the opposite extreme.
    """
    span = hi - lo
    frac = 0.0 if span <= 0 else (value - lo) / span
    return start + max(0.0, min(1.0, frac)) * sweep


def polar(cx: float, cy: float, radius: float, angle_deg: float) -> tuple:
    """Point at `radius` from (cx, cy), `angle_deg` clockwise from 12 o'clock."""
    rad = math.radians(angle_deg - 90.0)
    return (cx + radius * math.cos(rad), cy + radius * math.sin(rad))


def tick_values(lo: float, hi: float, step: float) -> list:
    """Major tick values from `lo` to `hi` inclusive, at `step` intervals."""
    if step <= 0 or hi <= lo:
        return [lo, hi]
    out, value = [], lo
    # Guard against a tiny step over a wide range producing thousands of ticks.
    limit = 64
    while value <= hi + step * 0.001 and len(out) < limit:
        out.append(value)
        value += step
    return out


class DialGaugeWidget(Widget):
    """
    Round needle gauge.

    Options:
        source        one of SOURCES (default 'rpm').
        label / unit  override the source's caption and unit suffix.
        min_value     scale start (default 0).
        max_value     scale end; omit to use the source default, which for
                      rpm/fuel tracks the car's own maximum each frame.
        step          major tick interval.
        redline       fraction of the scale (0–1) where the red arc starts;
                      null for none.
        start_angle / sweep_angle   dial geometry, in degrees.
        show_value    draw the numeric readout inside the dial (default true).
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 source: str = 'rpm', label: str | None = None,
                 unit: str | None = None, min_value: float = 0.0,
                 max_value: float | None = None, step: float | None = None,
                 redline: float | None = -1.0,
                 start_angle: float = START_ANGLE,
                 sweep_angle: float = SWEEP_ANGLE,
                 show_value: bool = True):
        super().__init__(x, y, width, height)

        spec = SOURCES.get(source) or SOURCES['rpm']
        self.source      = source if source in SOURCES else 'rpm'
        self._spec       = spec
        self._label      = spec['label'] if label is None else label
        self._unit       = spec['unit'] if unit is None else unit
        self._min        = float(min_value)
        self._max_cfg    = max_value if max_value is not None else spec['max']
        self._step_cfg   = step if step is not None else spec['step']
        # -1.0 is the "not given" sentinel, so a config can pass null to mean
        # "no redline" and still be distinguishable from an omitted key.
        self._redline    = spec['redline'] if redline == -1.0 else redline
        self._start      = float(start_angle)
        self._sweep      = float(sweep_angle)
        self._show_value = bool(show_value)

        self._value = 0.0
        self._max   = float(self._max_cfg or 1.0)

        radius = min(width, height) / 2.0
        self._val_font  = load_display(max(14, int(radius * 0.30)))
        self._lbl_font  = load_ui(max(8, int(radius * 0.12)))
        self._tick_font = load_ui(max(8, int(radius * 0.14)))

    # ------------------------------------------------------------------

    def update(self, telemetry) -> None:
        if self.source == 'rpm':
            self._value = float(getattr(telemetry, 'rpm', 0) or 0)
            self._max = float(self._max_cfg
                              or getattr(telemetry, 'max_rpm', 8000) or 8000)
        elif self.source == 'speed':
            self._value = units.convert_speed(float(getattr(telemetry, 'speed', 0.0)))
            self._max = units.convert_speed(float(self._max_cfg or 320.0))
        elif self.source == 'fuel':
            self._value = float(getattr(telemetry, 'fuel_remaining', 0.0))
            self._max = float(self._max_cfg
                              or getattr(telemetry, 'fuel_capacity', 0.0) or 1.0)
        elif self.source == 'ers':
            self._value = float(getattr(telemetry, 'ers_stored_energy', 0.0)) * 100.0
            self._max = float(self._max_cfg or 100.0)
        else:   # throttle / brake — 0–1 in the model, shown as a percentage
            self._value = float(getattr(telemetry, self.source, 0.0)) * 100.0
            self._max = float(self._max_cfg or 100.0)

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        cx = self.x + self.width / 2.0
        cy = self.y + self.height / 2.0
        radius = min(self.width, self.height) / 2.0 - 6.0
        if radius <= 4:
            surface.set_clip(None)
            return

        self._draw_face(surface, cx, cy, radius)
        self._draw_ticks(surface, cx, cy, radius)
        if self._redline is not None:
            self._draw_redline(surface, cx, cy, radius)
        self._draw_needle(surface, cx, cy, radius)
        if self._show_value:
            self._draw_readout(surface, cx, cy, radius)

        surface.set_clip(None)

    # ------------------------------------------------------------------

    def _draw_face(self, surface, cx, cy, radius) -> None:
        """Dial face + outer ring. The face reads as the panel colour so the
        gauge inherits the skin (ivory on a classic car, black on a race
        display) without needing a colour of its own."""
        pygame.draw.circle(surface, DS.PANEL2, (int(cx), int(cy)), int(radius))
        pygame.draw.circle(surface, DS.BORDER2, (int(cx), int(cy)), int(radius), width=2)

    def _draw_ticks(self, surface, cx, cy, radius) -> None:
        scale = self._spec.get('scale', 1.0)
        step = self._step_cfg
        if not step:
            # No natural interval (fuel varies by car) — quarter the scale.
            step = (self._max - self._min) / 4.0 or 1.0

        for value in tick_values(self._min, self._max, step):
            angle = needle_angle(value, self._min, self._max, self._start, self._sweep)
            outer = polar(cx, cy, radius - 3, angle)
            inner = polar(cx, cy, radius - radius * 0.14, angle)
            pygame.draw.line(surface, DS.TEXT2, outer, inner, 2)

            text = f'{value * scale:g}'
            label = self._tick_font.render(text, True, DS.TEXT3)
            # Kept close to the rim: the centre of the face belongs to the
            # readout, and the two lowest labels sit either side of it.
            pos = polar(cx, cy, radius * 0.78, angle)
            surface.blit(label, label.get_rect(center=(int(pos[0]), int(pos[1]))))

        # Minor ticks at the midpoint of each major interval.
        for value in tick_values(self._min + step / 2.0, self._max, step):
            if value > self._max:
                break
            angle = needle_angle(value, self._min, self._max, self._start, self._sweep)
            pygame.draw.line(surface, DS.TEXT4,
                             polar(cx, cy, radius - 3, angle),
                             polar(cx, cy, radius - radius * 0.09, angle), 1)

    def _draw_redline(self, surface, cx, cy, radius) -> None:
        """Red band from the redline fraction to the end of the sweep, drawn
        as a run of short radial strokes — pygame has no thick-arc primitive
        that respects a colour and width cleanly at this size."""
        start_value = self._min + (self._max - self._min) * self._redline
        a0 = needle_angle(start_value, self._min, self._max, self._start, self._sweep)
        a1 = self._start + self._sweep
        # One stroke per degree — sparser than that and the band reads as
        # hatching rather than a solid arc.
        steps = max(2, int(a1 - a0))
        for i in range(steps + 1):
            angle = a0 + (a1 - a0) * i / steps
            pygame.draw.line(surface, DS.RED,
                             polar(cx, cy, radius - 2, angle),
                             polar(cx, cy, radius - radius * 0.10, angle), 3)

    def _draw_needle(self, surface, cx, cy, radius) -> None:
        angle = needle_angle(self._value, self._min, self._max,
                             self._start, self._sweep)
        tip = polar(cx, cy, radius - radius * 0.12, angle)
        # A tapered needle: two base corners either side of the hub, so it
        # reads as a pointer rather than a stick.
        half = max(2.0, radius * 0.045)
        left = polar(cx, cy, half, angle - 90.0)
        right = polar(cx, cy, half, angle + 90.0)
        tail = polar(cx, cy, radius * 0.16, angle + 180.0)

        colour = DS.RED if self._over_redline() else DS.TEXT
        pygame.draw.polygon(surface, colour, [tip, left, tail, right])
        hub = max(3, int(radius * 0.10))
        pygame.draw.circle(surface, DS.BORDER2, (int(cx), int(cy)), hub)
        pygame.draw.circle(surface, DS.PANEL3, (int(cx), int(cy)), max(1, hub - 2))

    def _over_redline(self) -> bool:
        if self._redline is None:
            return False
        span = self._max - self._min
        if span <= 0:
            return False
        return (self._value - self._min) / span >= self._redline

    def _draw_readout(self, surface, cx, cy, radius) -> None:
        """Label above the hub, value below it, unit in the sweep's dead zone.

        All three sit well inside the tick-label ring: a caption wide enough
        to reach it would collide with the numbers on a dial this small.
        """
        if self.source == 'speed':
            text = str(int(self._value))
            unit = units.speed_label().upper()
        elif self.source == 'fuel':
            text = f'{self._value:.1f}'
            unit = self._unit
        else:
            text = str(int(self._value))
            unit = self._unit

        lbl = self._lbl_font.render(self._label, True, DS.TEXT3)
        surface.blit(lbl, lbl.get_rect(center=(int(cx), int(cy - radius * 0.34))))

        val = self._val_font.render(text, True, DS.TEXT)
        surface.blit(val, val.get_rect(center=(int(cx), int(cy + radius * 0.32))))

        if unit:
            # The bottom of the face is empty — the 270° sweep opens there.
            u = self._lbl_font.render(unit, True, DS.TEXT3)
            surface.blit(u, u.get_rect(center=(int(cx), int(cy + radius * 0.68))))
