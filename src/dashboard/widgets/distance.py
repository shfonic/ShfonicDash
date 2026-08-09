"""Distance covered — the co-driver's readout.

A lap dashboard asks "how far around the lap"; point-to-point driving asks
"how far have we come", which is `TelemetryData.distance_travelled` (Forza's
cumulative DistanceTraveled). No other widget surfaces it.

Modelled on a rally trip meter: a large primary distance, and optionally the
running average speed beneath it — the two numbers a co-driver actually calls.
Both respect the unit system, so an imperial driver gets miles and mph.

The formatting is a module-level pure function so the km/m and mile/yard
thresholds can be unit-tested without pygame.
"""
import pygame

from .base import Widget
from .fonts import load_display, load_ui
from . import design_system as DS
from . import units

_M_PER_MILE = 1609.344
_YARDS_PER_M = 1.09361


def format_distance(metres: float, metric: bool = True) -> tuple:
    """`metres` → (value string, unit label).

    Short distances read in metres/yards and long ones in km/miles: "820 m"
    is legible at a glance where "0.82 km" is not, and "128.4 km" beats
    "128400 m". The switch is at 1 km / 1 mile, so the big unit always starts
    at 1.0 rather than at some fraction.
    """
    metres = max(0.0, float(metres))
    if metric:
        if metres < 1000.0:
            return (f'{metres:.0f}', 'm')
        return (f'{metres / 1000.0:.2f}', 'km')
    if metres < _M_PER_MILE:
        return (f'{metres * _YARDS_PER_M:.0f}', 'yd')
    return (f'{metres / _M_PER_MILE:.2f}', 'mi')


def average_speed(metres: float, seconds: float) -> float:
    """Mean km/h over the run. 0.0 until there is a real elapsed time —
    dividing by a near-zero clock gives a nonsense number in the first
    frames, which on a big readout looks like a fault."""
    if seconds < 1.0 or metres <= 0.0:
        return 0.0
    return (metres / seconds) * 3.6


class DistanceWidget(Widget):
    """
    Distance covered, with optional running average speed.

    Options:
        label        caption above the value (default "DISTANCE").
        show_average draw the average-speed line beneath (default true).
        source       "travelled" (default, cumulative) or "lap" to read
                     `lap_distance` instead — the position around the current
                     lap, for circuit dashboards that want a stage-style
                     readout.
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 label: str = 'DISTANCE', show_average: bool = True,
                 source: str = 'travelled'):
        super().__init__(x, y, width, height)
        self._label = str(label)
        self._show_average = bool(show_average)
        self._source = 'lap' if source == 'lap' else 'travelled'
        self._metres = 0.0
        self._elapsed = 0.0

        # Saira renders ~1.6x its point size, and this widget stacks three
        # lines — anything larger than ~0.30 overflows the panel and clips the
        # caption off the top.
        self._val_font  = load_display(max(18, int(height * 0.30)))
        self._unit_font = load_ui(max(10, int(height * 0.13)))
        self._lbl_font  = load_ui(max(9, int(height * 0.11)))

    def update(self, telemetry) -> None:
        # Each distance is paired with the clock that measures the same span:
        # cumulative distance over session time, lap distance over lap time.
        # Crossing them (total distance ÷ current lap time) reports an average
        # several times the car's actual speed.
        if self._source == 'lap':
            # Negative before the S/F line (F1 grid run-up) — clamp so the
            # readout never counts backwards from a nonsense start.
            self._metres = max(0.0, float(getattr(telemetry, 'lap_distance', 0.0)))
            self._elapsed = float(getattr(telemetry, 'lap_time', 0.0))
        else:
            self._metres = float(getattr(telemetry, 'distance_travelled', 0.0))
            self._elapsed = float(getattr(telemetry, 'session_elapsed', 0.0))

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        metric = units.get_unit_system() == 'metric'
        value, unit = format_distance(self._metres, metric)
        cx = self.x + self.width // 2

        lbl_s  = self._lbl_font.render(self._label, True, DS.TEXT3)
        val_s  = self._val_font.render(value, True, DS.TEXT)
        unit_s = self._unit_font.render(unit.upper(), True, DS.TEXT2)

        avg_s = None
        if self._show_average:
            avg = average_speed(self._metres, self._elapsed)
            avg_s = self._lbl_font.render(
                f'AVG {units.convert_speed(avg):.0f} {units.speed_label().upper()}',
                True, DS.TEXT3)

        gap = 3
        block_h = lbl_s.get_height() + gap + val_s.get_height()
        if avg_s is not None:
            block_h += gap + avg_s.get_height()
        top = self.y + (self.height - block_h) // 2

        surface.blit(lbl_s, lbl_s.get_rect(midtop=(cx, top)))
        top += lbl_s.get_height() + gap

        # Value and unit sit on one baseline, the unit trailing the number.
        total_w = val_s.get_width() + 5 + unit_s.get_width()
        left = cx - total_w // 2
        surface.blit(val_s, (left, top))
        surface.blit(unit_s, (left + val_s.get_width() + 5,
                              top + val_s.get_height() - unit_s.get_height() - 2))
        top += val_s.get_height() + gap

        if avg_s is not None:
            surface.blit(avg_s, avg_s.get_rect(midtop=(cx, top)))

        surface.set_clip(None)
