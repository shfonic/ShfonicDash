"""Tyre temperatures laid out on a car, not in a grid.

The 2×2 grid (`TyreWidget`) makes the driver map "top-left cell" onto "front
left tyre" every time they glance at it. Placing the four readings around a
plan view of the car removes that step: the reading *is* where the tyre is.
Each corner carries a curved heat bar whose colour runs cold-blue → green →
amber → hot-red, so an overheating corner is visible without reading digits.

The car outline is drawn, not an image asset: it has to re-colour with the
skin, and at this size a few rounded rectangles read better than a scaled PNG.

Shares `design_system.temp_color` and the compound palette with `TyreWidget`,
so the two never disagree about what 102 °C looks like.
"""
import math

import pygame

from .base import Widget
from .fonts import load_ui
from .tyres import _compound_color
from . import design_system as DS
from . import units

_LABELS = ('FL', 'FR', 'RL', 'RR')
# Corner placement as a fraction of the widget box: (x, y) of each tyre block.
_CORNERS = ((0.16, 0.26), (0.84, 0.26), (0.16, 0.74), (0.84, 0.74))


def heat_fraction(temp: float, cold: float, hot: float) -> float:
    """Where `temp` sits on the cold→hot span, clamped to 0–1."""
    if hot <= cold:
        return 0.0
    return max(0.0, min(1.0, (temp - cold) / (hot - cold)))


class TyreCarWidget(Widget):
    """
    Tyre temperatures arranged around a plan view of the car.

    Options:
        cold_temp / hot_temp  the span the heat arcs and colours run over.
        show_compound         compound pill beneath the car (default true).
        show_pressure         pressure under each temperature (default false —
                              four extra numbers crowd the corners badly).
        show_brake_temps      brake temperature under each corner's heat arc,
                              coloured over brake_cold / brake_hot. Hidden per
                              corner while the source reports 0 (not provided).
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 cold_temp: float = 70.0, hot_temp: float = 115.0,
                 show_compound: bool = True, show_pressure: bool = False,
                 show_brake_temps: bool = False,
                 brake_cold: float = 300.0, brake_hot: float = 1000.0):
        super().__init__(x, y, width, height)
        self._cold = float(cold_temp)
        self._hot = float(hot_temp)
        self._show_compound = bool(show_compound)
        self._show_pressure = bool(show_pressure)
        self._show_brakes = bool(show_brake_temps)
        self._brake_cold = float(brake_cold)
        self._brake_hot = float(brake_hot)
        self._brakes = [0.0] * 4

        self._temps = [0.0] * 4
        self._pressures = [0.0] * 4
        self._compound = ''

        scale = min(width, height)
        self._val_font = load_ui(max(11, int(scale * 0.11)))
        self._lbl_font = load_ui(max(8, int(scale * 0.070)))

    def update(self, telemetry) -> None:
        temps = getattr(telemetry, 'tyre_temp', None) or (0.0,) * 4
        press = getattr(telemetry, 'tyre_pressure', None) or (0.0,) * 4
        self._temps = [float(t) for t in temps[:4]]
        self._pressures = [float(p) for p in press[:4]]
        brakes = getattr(telemetry, 'brake_temp', None) or (0.0,) * 4
        self._brakes = [float(b) for b in brakes[:4]]
        self._compound = str(getattr(telemetry, 'tyre_compound', '') or '')

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        compound_h = int(self.height * 0.16) if self._show_compound else 0
        body = pygame.Rect(self.x, self.y, self.width, self.height - compound_h)

        self._draw_car(surface, body)
        for i in range(4):
            self._draw_corner(surface, body, i)
        if self._show_compound:
            self._draw_compound(surface, compound_h)

        surface.set_clip(None)

    # ------------------------------------------------------------------

    def _draw_car(self, surface, body) -> None:
        """A faint plan view — tapered body, cabin and four wheels.

        Deliberately low contrast: it is a positional guide, not information.
        The wheels matter more than the body, because they are what tie each
        reading to a physical corner; they are drawn at the same fractions as
        `_CORNERS` so a reading always sits beside its own wheel.
        """
        cx = body.x + body.width // 2
        car_h = int(body.height * 0.66)
        top = body.y + (body.height - car_h) // 2
        half = max(7, int(body.width * 0.085))

        # Body: narrower at the nose so the car reads as facing up.
        nose = int(half * 0.62)
        outline = [
            (cx - nose, top),
            (cx + nose, top),
            (cx + half, top + int(car_h * 0.30)),
            (cx + half, top + car_h),
            (cx - half, top + car_h),
            (cx - half, top + int(car_h * 0.30)),
        ]
        pygame.draw.polygon(surface, DS.BORDER, outline, 1)

        cabin = pygame.Rect(cx - int(half * 0.55), top + int(car_h * 0.36),
                            max(5, int(half * 1.1)), int(car_h * 0.30))
        pygame.draw.rect(surface, DS.BORDER, cabin, width=1, border_radius=3)

        # Derived from BORDER rather than using BORDER2 directly: BORDER2 is
        # the *bezel* colour in some skins (bright chrome on the classic
        # binnacle), which made four small wheels the loudest thing on screen.
        wheel_colour = DS._lerp(DS.BORDER, DS.TEXT4, 0.5)
        wheel_w = max(3, int(half * 0.42))
        wheel_h = max(6, int(car_h * 0.17))
        for fx, fy in _CORNERS:
            wx = cx + (half if fx > 0.5 else -half - wheel_w)
            wy = int(body.y + body.height * fy) - wheel_h // 2
            pygame.draw.rect(surface, wheel_colour,
                             pygame.Rect(wx, wy, wheel_w, wheel_h),
                             border_radius=2)

    def _draw_corner(self, surface, body, index: int) -> None:
        fx, fy = _CORNERS[index]
        cx = int(body.x + body.width * fx)
        cy = int(body.y + body.height * fy)

        temp = self._temps[index]
        colour = DS.temp_color(temp, self._cold, self._hot)

        lbl = self._lbl_font.render(_LABELS[index], True, DS.TEXT3)
        surface.blit(lbl, lbl.get_rect(center=(cx, cy - int(body.height * 0.13))))

        value = self._val_font.render(f'{units.convert_temp(temp):.0f}°',
                                      True, colour)
        surface.blit(value, value.get_rect(center=(cx, cy)))

        if self._show_pressure:
            psi = self._val_font.render(
                f'{units.convert_pressure(self._pressures[index]):.1f}',
                True, DS.TEXT4)
            surface.blit(psi, psi.get_rect(
                center=(cx, cy + int(body.height * 0.12))))

        self._draw_heat_arc(surface, cx, cy + int(body.height * 0.11),
                            int(body.width * 0.085), temp, colour)

        brake = self._brakes[index]
        if self._show_brakes and brake > 0:
            # "B" prefix: a second bare number per corner would be read as a
            # second tyre reading. Brake discs live at a different scale
            # (hundreds of degrees), so they get their own thresholds.
            b_colour = DS.temp_color(brake, self._brake_cold, self._brake_hot)
            txt = self._lbl_font.render(
                f'B {units.convert_temp(brake):.0f}°', True, b_colour)
            surface.blit(txt, txt.get_rect(
                center=(cx, cy + int(body.height * 0.215))))

    def _draw_heat_arc(self, surface, cx, cy, radius, temp, colour) -> None:
        """A shallow arc under the reading, filling left→right with heat.

        Drawn as short chords rather than pygame.draw.arc: arc ignores width
        beyond a couple of pixels on some SDL builds, which made the indicator
        vanish on the Pi while looking correct on the Mac.
        """
        if radius < 4:
            return
        span, start = 120.0, 30.0        # degrees, measured from +x, opening up
        filled = heat_fraction(temp, self._cold, self._hot)
        steps = 14
        for i in range(steps):
            t0 = i / steps
            t1 = (i + 1) / steps
            lit = t0 < filled
            a0 = math.radians(start + span * t0)
            a1 = math.radians(start + span * t1)
            p0 = (cx - radius * math.cos(a0), cy - radius * math.sin(a0) + radius)
            p1 = (cx - radius * math.cos(a1), cy - radius * math.sin(a1) + radius)
            pygame.draw.line(surface, colour if lit else DS.PANEL3, p0, p1, 2)

    def _draw_compound(self, surface, compound_h: int) -> None:
        if not self._compound:
            return
        colour = _compound_color(self._compound)
        text = self._lbl_font.render(self._compound.upper(), True, colour)

        pad_x, pad_y = 12, 4
        pill = pygame.Rect(0, 0, text.get_width() + pad_x * 2,
                           text.get_height() + pad_y * 2)
        pill.center = (self.x + self.width // 2,
                       self.y + self.height - compound_h // 2)
        pygame.draw.rect(surface, colour, pill, width=1,
                         border_radius=pill.height // 2)
        surface.blit(text, text.get_rect(center=pill.center))
