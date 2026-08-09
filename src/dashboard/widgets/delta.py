"""Delta to the reference lap, as the headline number.

`LapInfoWidget` puts the delta in a third of a shared strip, at the same weight
as lap time and best. On a flying lap it is the *only* number that matters, so
this gives it the whole box: a large signed value, a direction triangle, and
the word FASTER or SLOWER — because a driver at 250 km/h reads a word and a
colour far faster than they parse a minus sign.

The triangle is drawn rather than typed: the UI font has no ▲/▼ glyph and
renders a tofu box on the Pi (the same trap `GapWidget` fell into).
"""
import pygame

from .base import Widget
from .fonts import load_display, load_ui
from . import design_system as DS

# Deltas inside this band are treated as level — the games' delta fields
# jitter by a few thousandths, and a word that flickers is worse than no word.
DEADBAND = 0.02


def delta_state(delta: float, deadband: float = DEADBAND) -> str:
    """'faster' | 'slower' | 'level'."""
    if delta < -deadband:
        return 'faster'
    if delta > deadband:
        return 'slower'
    return 'level'


class DeltaWidget(Widget):
    """
    Large delta readout with a direction cue.

    Options:
        label       caption above the value (default "DELTA").
        show_word   draw FASTER / SLOWER beneath (default true).
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 label: str = 'DELTA', show_word: bool = True,
                 valign: str = 'center'):
        super().__init__(x, y, width, height)
        self._label = str(label)
        self._show_word = bool(show_word)
        # `valign='bottom'` pins the block to the foot of the widget. Sitting
        # directly above a round instrument, a vertically-centred block leaves
        # a slack gap that makes the delta read as a separate thing rather than
        # the top of one instrument.
        self._valign = valign if valign in ('center', 'bottom', 'top') else 'center'
        self.delta = 0.0

        # An empty label drops the caption row entirely, which buys the value
        # a much larger size — the point of a hero delta is that it is the
        # biggest thing on the screen after the gear, and "DELTA" above a
        # signed number in green or red is not telling anyone anything.
        scale = 0.34 if self._label else 0.46
        self._val_font = load_display(max(18, int(height * scale)))
        self._lbl_font = load_ui(max(9, int(height * 0.13)))
        # The word is a confirmation of the sign, not a second headline, so it
        # is set smaller than the value. It keeps the accent colour, though:
        # drawn in muted grey it fell below the threshold of being noticed at
        # all, which is a different failure from being too loud.
        self._word_font = load_ui(max(9, int(height * 0.13)))

    def update(self, telemetry) -> None:
        self.delta = float(getattr(telemetry, 'delta', 0.0))

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        state = delta_state(self.delta)
        colour = {'faster': DS.GREEN, 'slower': DS.RED}.get(state, DS.TEXT2)
        cx = self.x + self.width // 2

        sign = '+' if self.delta >= 0 else '−'
        value = self._val_font.render(f'{sign}{abs(self.delta):.3f}', True, colour)
        label = (self._lbl_font.render(self._label, True, DS.TEXT3)
                 if self._label else None)

        word = None
        if self._show_word and state != 'level':
            word = self._word_font.render(state.upper(), True, colour)

        gap = 4
        # The triangle sits *beside* the word on one row rather than above it:
        # stacked, the pair needs ~20 px more than a header-strip cell has, and
        # the word gets clipped off the bottom of the widget.
        row_h = word.get_height() if word is not None else 0
        block_h = value.get_height()
        if label is not None:
            block_h += label.get_height() + gap
        if word is not None:
            block_h += gap + row_h
        if self._valign == 'bottom':
            top = self.y + self.height - block_h
        elif self._valign == 'top':
            top = self.y
        else:
            top = self.y + (self.height - block_h) // 2

        if label is not None:
            surface.blit(label, label.get_rect(midtop=(cx, top)))
            top += label.get_height() + gap
        surface.blit(value, value.get_rect(midtop=(cx, top)))
        top += value.get_height() + gap

        if word is not None:
            size = max(4, row_h // 3)
            row_w = size * 2 + 6 + word.get_width()
            left = cx - row_w // 2
            self._draw_triangle(surface, left + size, top + row_h // 2, size,
                                state == 'faster', colour)
            surface.blit(word, (left + size * 2 + 6, top))

        surface.set_clip(None)

    @staticmethod
    def _draw_triangle(surface, cx: int, cy: int, size: int,
                       points_down: bool, colour: tuple) -> None:
        """Down = gaining (delta falling), up = losing — matching the value's
        direction of travel rather than 'up is good'."""
        half = size
        if points_down:
            pts = [(cx, cy + half), (cx - half, cy - half), (cx + half, cy - half)]
        else:
            pts = [(cx, cy - half), (cx - half, cy + half), (cx + half, cy + half)]
        pygame.draw.polygon(surface, colour, pts)
