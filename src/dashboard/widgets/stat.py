"""A single labelled number.

The road/performance dashboards are mostly a grid of these — power, torque,
boost, distance, top speed. Writing a widget per figure would be five near
identical files, so this one takes a `source` and knows how to format each.

Deliberately not a general "show me any field" widget: every source here
carries a unit and a sensible precision, which is the part that would
otherwise be duplicated into each config as magic numbers.
"""
import pygame

from .base import Widget
from .fonts import load_display, load_ui
from . import design_system as DS
from . import units

_W_PER_HP = 745.699872          # mechanical horsepower


def format_stat(source: str, value: float, metric: bool = True) -> tuple:
    """`(text, unit)` for a stat value. Pure, so the formatting is testable."""
    if source == 'power':
        return (f'{value / _W_PER_HP:.0f}', 'HP')
    if source == 'torque':
        return (f'{value:.0f}', 'NM')
    if source == 'boost':
        # Stored in PSI like tyre pressure, so it converts with the same helper.
        return (f'{units.convert_pressure(value):.1f}', units.pressure_label().upper())
    if source == 'distance':
        if metric:
            return ((f'{value / 1000.0:.1f}', 'KM') if value >= 1000
                    else (f'{value:.0f}', 'M'))
        miles = value / 1609.344
        return ((f'{miles:.1f}', 'MI') if miles >= 1.0
                else (f'{value * 1.09361:.0f}', 'YD'))
    if source in ('speed', 'top_speed'):
        return (f'{units.convert_speed(value):.0f}', units.speed_label().upper())
    if source == 'g_lat':
        return (f'{abs(value):.2f}', 'G')
    return (f'{value:.0f}', '')


class StatWidget(Widget):
    """
    One labelled figure with a unit.

    Options:
        source   `power` | `torque` | `boost` | `distance` | `top_speed` |
                 `g_lat` | `speed`.
        label    caption above it; defaults to the source's own name.
        align    `center` (default) | `left`.
    """

    _LABELS = {
        'power': 'POWER', 'torque': 'TORQUE', 'boost': 'BOOST',
        'distance': 'DISTANCE', 'top_speed': 'TOP SPEED',
        'g_lat': 'LATERAL G', 'speed': 'SPEED',
    }
    _FIELDS = {
        'power': 'power_w', 'torque': 'torque_nm', 'boost': 'boost',
        'distance': 'distance_travelled', 'g_lat': 'g_lat', 'speed': 'speed',
    }

    def __init__(self, x: int, y: int, width: int, height: int,
                 source: str = 'power', label: str | None = None,
                 align: str = 'center'):
        super().__init__(x, y, width, height)
        self.source = source if source in self._LABELS else 'power'
        self._label = self._LABELS[self.source] if label is None else label
        self._align = 'left' if align == 'left' else 'center'
        self._value = 0.0
        self._session = None

        # Three stacked lines: caption, value, unit. Saira renders ~1.35x its
        # point size, so anything above ~0.34 overflows and clips the caption
        # off the top and the unit off the bottom.
        self._val_font = load_display(max(14, int(height * 0.34)))
        self._lbl_font = load_ui(max(8, int(height * 0.13)))
        self._unit_font = load_ui(max(8, int(height * 0.12)))

    def set_session(self, session) -> None:
        # Top speed is accumulated across the session, so it lives on
        # SessionHistory rather than the per-frame snapshot.
        self._session = session

    def update(self, telemetry) -> None:
        if self.source == 'top_speed':
            self._value = getattr(self._session, 'top_speed', 0.0) if self._session \
                else float(getattr(telemetry, 'speed', 0.0))
        else:
            self._value = float(getattr(telemetry, self._FIELDS[self.source], 0.0))

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        metric = units.get_unit_system() == 'metric'
        text, unit = format_stat(self.source, self._value, metric)

        lbl = self._lbl_font.render(self._label, True, DS.TEXT3)
        val = self._val_font.render(text, True, DS.TEXT)
        uni = self._unit_font.render(unit, True, DS.TEXT3) if unit else None

        gap = 2
        block_h = lbl.get_height() + gap + val.get_height()
        if uni is not None:
            block_h += gap + uni.get_height()
        top = self.y + (self.height - block_h) // 2

        if self._align == 'left':
            place = lambda s, y: surface.blit(s, (self.x + 8, y))
        else:
            cx = self.x + self.width // 2
            place = lambda s, y: surface.blit(s, s.get_rect(midtop=(cx, y)))

        place(lbl, top)
        top += lbl.get_height() + gap
        place(val, top)
        if uni is not None:
            top += val.get_height() + gap
            place(uni, top)

        surface.set_clip(None)
