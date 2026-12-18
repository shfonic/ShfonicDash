"""The driver-adjustable car settings — brake bias, fuel mix, TC, ABS.

These are rotaries and buttons on the wheel. The game confirms a click with a
brief overlay the driver is usually too busy to read, and the setting then
stays wherever it was left for the rest of the stint. So the widget does two
jobs: it is the standing record of where each one sits, and — the reason it
exists on the rim layouts — it **highlights a cell for a moment when its value
changes**, so a click made without looking down is confirmed in peripheral
vision.

A setting the source does not report (brake bias 0, fuel mix −1) is left out
rather than drawn as a dash: a cell that is always empty on one game is noise.
"""
import pygame

from .base import Widget
from .fonts import load_ui
from . import design_system as DS
from . import units

# How long a changed value stays highlighted.
CHANGE_HOLD_MS = 1500

_MIX = {0: 'LEAN', 1: 'STD', 2: 'RICH', 3: 'MAX'}
_TC = {0: 'OFF', 1: 'MED', 2: 'FULL'}
_ABS = {0: 'OFF', 1: 'ON'}


# Cells whose value drifts on its own rather than being set by the driver —
# highlighting those would flash constantly and mean nothing.
_NO_HIGHLIGHT = {'eng'}

# Engine-temperature colour span (°C): normal running sits low in it.
ENGINE_COLD, ENGINE_HOT = 90.0, 125.0


def cells(telemetry, engine: bool = False) -> list:
    """`[(key, label, text), ...]` for what this source reports, in order.

    Pure — the widget's whole decision about what to show, kept out of the
    draw path so it can be tested without a display.
    """
    out = []
    bias = int(getattr(telemetry, 'brake_bias', 0) or 0)
    if bias > 0:
        out.append(('bias', 'BIAS', f'{bias}%'))
    mix = int(getattr(telemetry, 'fuel_mix', -1))
    if mix in _MIX:
        out.append(('mix', 'MIX', _MIX[mix]))
    # TC/ABS are only meaningful beside the others — every source has the
    # fields, most never set them — so they ride along with bias.
    if bias > 0:
        tc = int(getattr(telemetry, 'tc_level', 0) or 0)
        out.append(('tc', 'TC', _TC.get(tc, str(tc))))
        abs_lvl = int(getattr(telemetry, 'abs_level', 0) or 0)
        out.append(('abs', 'ABS', _ABS.get(abs_lvl, str(abs_lvl))))
    eng = float(getattr(telemetry, 'engine_temp', 0.0) or 0.0)
    if engine and eng > 0:
        out.append(('eng', 'ENG', f'{units.convert_temp(eng):.0f}°'))
    return out


class CarSetupWidget(Widget):
    """
    Brake bias · fuel mix · TC · ABS, as labelled cells in a row (or a 2×2
    grid when the box is taller than it is wide).

    Options:
        show_engine_temp  append an ENG cell with the engine temperature,
                          coloured over ENGINE_COLD–ENGINE_HOT. Never
                          highlighted — it moves by itself.
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 show_engine_temp: bool = False):
        super().__init__(x, y, width, height)
        self._engine = bool(show_engine_temp)
        self._engine_temp = 0.0
        self._cells: list = []
        self._last: dict = {}
        self._changed_at: dict = {}
        self._grid = height > width * 0.6
        self._fonts: dict = {}      # (cell_w, cell_h) → (label, value) fonts

    def update(self, telemetry, now_ms: int = None) -> None:
        now = pygame.time.get_ticks() if now_ms is None else now_ms
        self._cells = cells(telemetry, self._engine)
        self._engine_temp = float(getattr(telemetry, 'engine_temp', 0.0) or 0.0)
        for key, _label, text in self._cells:
            if key in _NO_HIGHLIGHT:
                continue
            prev = self._last.get(key)
            if prev is not None and prev != text:
                self._changed_at[key] = now
            self._last[key] = text

    def highlighted(self, key: str, now_ms: int = None) -> bool:
        now = pygame.time.get_ticks() if now_ms is None else now_ms
        at = self._changed_at.get(key)
        return at is not None and now - at < CHANGE_HOLD_MS

    def draw(self, surface: pygame.Surface) -> None:
        self._draw_bg(surface)
        if not self._cells:
            return
        n = len(self._cells)
        cols = 2 if (self._grid and n > 2) else n
        rows = (n + cols - 1) // cols
        gap = 4
        cw = (self.width - gap * (cols + 1)) // cols
        ch = (self.height - gap * (rows + 1)) // rows
        now = pygame.time.get_ticks()
        lbl_font, val_font = self._fonts_for(cw, ch)
        for i, (key, label, text) in enumerate(self._cells):
            r, c = divmod(i, cols)
            rect = pygame.Rect(self.x + gap + c * (cw + gap),
                               self.y + gap + r * (ch + gap), cw, ch)
            hot = self.highlighted(key, now)
            if hot:
                pygame.draw.rect(surface, DS.CHIP_AMBER[1], rect,
                                 border_radius=6)
                pygame.draw.rect(surface, DS.AMBER, rect, width=1,
                                 border_radius=6)
            lbl = lbl_font.render(label, True,
                                        DS.AMBER if hot else DS.TEXT3)
            surface.blit(lbl, lbl.get_rect(
                midtop=(rect.centerx, rect.y + int(ch * 0.10))))
            if key == 'eng':
                ink = DS.temp_color(self._engine_temp, ENGINE_COLD, ENGINE_HOT)
            else:
                ink = DS.AMBER if hot else DS.TEXT
            val = val_font.render(text, True, ink)
            surface.blit(val, val.get_rect(
                center=(rect.centerx, rect.y + int(ch * 0.62))))

    def _fonts_for(self, cw: int, ch: int):
        """Fonts sized to the cell — by height, then shrunk until the widest
        value fits its width. Five cells in a 234 px column are narrower than
        they are tall, and height alone ran the values into each other."""
        key = (cw, ch)
        if key not in self._fonts:
            size = max(11, int(ch * 0.40))
            val = load_ui(size)
            while size > 11 and max(val.size(t)[0] for t in
                                    ('FULL', 'RICH', '100%', '120°')) > cw - 6:
                size -= 1
                val = load_ui(size)
            lbl = load_ui(max(8, min(int(ch * 0.20), size - 3)))
            self._fonts[key] = (lbl, val)
        return self._fonts[key]
