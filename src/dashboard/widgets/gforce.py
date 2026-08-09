"""G-force meter — a dot on crosshairs, plus the current magnitude.

The dot's position is the whole point: where the load is going is spatial
information, and a pair of numbers makes the driver reconstruct it. Lateral
runs left/right and longitudinal up/down, so braking pulls the dot toward the
driver and cornering pushes it the way the car is loaded.

Forza reports acceleration in the car's own frame, so no rotation is needed —
`g_lat` and `g_lon` arrive ready to plot. Sources without it sit at the origin,
which reads as "no load" rather than as a fault.
"""
import math

import pygame

from .base import Widget
from .fonts import load_display, load_ui
from . import design_system as DS


def clamp_to_dial(g_lat: float, g_lon: float, limit: float) -> tuple:
    """Scale a (lat, lon) pair into the unit dial, preserving direction.

    Clamped by *magnitude* rather than per-axis: clipping the axes separately
    would drag a 45° load toward the corner of a square and misreport which way
    the car is actually loaded.
    """
    if limit <= 0:
        return (0.0, 0.0)
    mag = math.hypot(g_lat, g_lon)
    if mag <= limit:
        return (g_lat / limit, g_lon / limit)
    scale = limit / mag
    return (g_lat * scale / limit, g_lon * scale / limit)


class GForceWidget(Widget):
    """
    Lateral/longitudinal g on a crosshair dial.

    Options:
        limit_g     the dial's edge, in g (default 2.0).
        show_value  magnitude readout under the dial (default true).
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 limit_g: float = 2.0, show_value: bool = True):
        super().__init__(x, y, width, height)
        self.limit_g = float(limit_g)
        self._show_value = bool(show_value)
        self._lat = 0.0
        self._lon = 0.0

        scale = min(width, height)
        self._val_font = load_display(max(14, int(scale * 0.24)))
        self._lbl_font = load_ui(max(8, int(scale * 0.11)))

    def update(self, telemetry) -> None:
        self._lat = float(getattr(telemetry, 'g_lat', 0.0))
        self._lon = float(getattr(telemetry, 'g_lon', 0.0))

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        label = self._lbl_font.render('G-FORCE', True, DS.TEXT3)
        surface.blit(label, label.get_rect(midtop=(self.x + self.width // 2,
                                                   self.y + 4)))

        value_h = self._val_font.get_height() if self._show_value else 0
        top = self.y + label.get_height() + 6
        avail_h = self.height - (top - self.y) - value_h - 4
        radius = max(8, min(self.width, avail_h) // 2 - 2)
        cx = self.x + self.width // 2
        cy = top + avail_h // 2

        pygame.draw.circle(surface, DS.BORDER, (cx, cy), radius, 1)
        pygame.draw.circle(surface, DS.BORDER, (cx, cy), max(2, radius // 2), 1)
        pygame.draw.line(surface, DS.BORDER, (cx - radius, cy), (cx + radius, cy))
        pygame.draw.line(surface, DS.BORDER, (cx, cy - radius), (cx, cy + radius))

        nx, ny = clamp_to_dial(self._lat, self._lon, self.limit_g)
        # Longitudinal is negated for the screen: braking is negative g and
        # should pull the dot downward, toward the driver.
        dot = (int(cx + nx * radius), int(cy - ny * radius))
        pygame.draw.line(surface, DS.BORDER2, (cx, cy), dot, 2)
        pygame.draw.circle(surface, DS.AMBER, dot, max(3, radius // 7))

        if self._show_value:
            mag = math.hypot(self._lat, self._lon)
            val = self._val_font.render(f'{mag:.2f}', True, DS.TEXT)
            surface.blit(val, val.get_rect(
                midbottom=(cx, self.y + self.height - 2)))

        surface.set_clip(None)
