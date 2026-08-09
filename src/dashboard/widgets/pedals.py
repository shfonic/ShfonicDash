import pygame
from .base import Widget
from .fonts import load_ui
from . import design_system as DS

_SEGMENTS = 20
_SEG_GAP  = 2


class PedalsWidget(Widget):
    """
    Throttle / brake vertical segmented bar pair.

    `show_handbrake` adds a third bar — off by default, so every existing
    config keeps the two-bar layout it was measured for. Only Forza reports a
    handbrake axis; other sources leave it at 0.0 and the bar simply sits
    empty.

    Note the bars need roughly 110 px of height to read as segments: below
    that the 20 segments collapse to their 2 px minimum and pack into what
    looks like one solid block.
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 show_handbrake: bool = False, show_values: bool = False,
                 colour_labels: bool = False, full_labels: bool = False,
                 orientation: str = 'vertical'):
        super().__init__(x, y, width, height)
        self.throttle    = 0.0
        self.brake       = 0.0
        self.handbrake   = 0.0
        self._show_handbrake = bool(show_handbrake)
        self._show_values = bool(show_values)
        self._colour_labels = bool(colour_labels)
        self._full_labels = bool(full_labels)
        # Horizontal stacks the bars and fills left-to-right, for wide, short
        # slots where 20 vertical segments collapse into a solid block.
        self._horizontal = (orientation == 'horizontal')
        # Sized off the row height either way. Taking it from the widget width
        # in horizontal mode gave a font far wider than the label column.
        rows = 3 if show_handbrake else 2
        self._label_font = load_ui(
            max(9, int(height / rows * 0.28)) if self._horizontal
            else max(9, int(height * 0.09)))

    def update(self, telemetry) -> None:
        self.throttle  = float(getattr(telemetry, 'throttle',  0.0))
        self.brake     = float(getattr(telemetry, 'brake',     0.0))
        self.handbrake = float(getattr(telemetry, 'handbrake', 0.0))

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        if self._full_labels:
            bars = [('THROTTLE', self.throttle, DS.GREEN),
                    ('BRAKE', self.brake, DS.RED)]
        else:
            bars = [('THR', self.throttle, DS.GREEN), ('BRK', self.brake, DS.RED)]
        if self._show_handbrake:
            bars.append(('HANDBRAKE' if self._full_labels else 'HBK',
                         self.handbrake, DS.AMBER))

        if self._horizontal:
            self._draw_horizontal(surface, bars)
            surface.set_clip(None)
            return

        pad     = 8
        lbl_h   = self._label_font.get_height() + 3
        val_h   = lbl_h if self._show_values else 0
        bar_top = self.y + pad + lbl_h
        bar_h   = self.height - pad * 2 - lbl_h - val_h
        n       = len(bars)
        bar_w   = max(8, (self.width - pad * (n + 1)) // n)

        for i, (label, value, colour) in enumerate(bars):
            bar_x = self.x + pad * (i + 1) + bar_w * i
            cx = bar_x + bar_w // 2
            self._draw_bar(surface, bar_x, bar_top, bar_w, bar_h, value, colour)

            lbl = self._label_font.render(
                label, True, colour if self._colour_labels else DS.TEXT3)
            surface.blit(lbl, lbl.get_rect(midbottom=(cx, bar_top - 2)))

            if self._show_values:
                pct = self._label_font.render(
                    f'{int(round(max(0.0, min(1.0, value)) * 100))}%', True, colour)
                surface.blit(pct, pct.get_rect(midtop=(cx, bar_top + bar_h + 3)))

        surface.set_clip(None)

    def _draw_bar(self, surface, x, y, w, h, value, on_color):
        active = int(max(0.0, min(1.0, value)) * _SEGMENTS)
        seg_h  = max(2, int((h - (_SEGMENTS - 1) * _SEG_GAP) / _SEGMENTS))
        # When seg_h is clamped to minimum, reduce gap so segments don't overflow bar_h
        gap    = _SEG_GAP if seg_h > 2 else max(0, (h - _SEGMENTS * seg_h) // max(1, _SEGMENTS - 1))
        for i in range(_SEGMENTS):
            sy   = y + h - (i + 1) * seg_h - i * gap
            rect = pygame.Rect(x, sy, w, seg_h)
            color = on_color if i < active else DS.INSET
            pygame.draw.rect(surface, color, rect, border_radius=1)

    def _draw_horizontal(self, surface, bars) -> None:
        """Stacked left-to-right bars: label, track, then the percentage."""
        pad = 8
        n = len(bars)
        gap = 6
        row_h = max(8, (self.height - pad * 2 - gap * (n - 1)) // n)
        # Measured, not guessed: the column has to fit the widest label. The
        # font is kept small precisely so this does not eat the track — the bar
        # is the thing being read, the word is just what it belongs to.
        label_w = max(self._label_font.size(b[0])[0] for b in bars) + 8
        value_w = (self._label_font.size('100%')[0] + 8) if self._show_values else 0
        track_x = self.x + pad + label_w
        track_w = self.width - pad * 2 - label_w - value_w

        for i, (label, value, colour) in enumerate(bars):
            y = self.y + pad + i * (row_h + gap)
            mid = y + row_h // 2

            lbl = self._label_font.render(
                label, True, colour if self._colour_labels else DS.TEXT3)
            surface.blit(lbl, lbl.get_rect(midleft=(self.x + pad, mid)))

            self._draw_bar_h(surface, track_x, y, track_w, row_h, value, colour)

            if self._show_values:
                pct = self._label_font.render(
                    f'{int(round(max(0.0, min(1.0, value)) * 100))}%', True, colour)
                surface.blit(pct, pct.get_rect(
                    midright=(self.x + self.width - pad, mid)))

    def _draw_bar_h(self, surface, x, y, w, h, value, on_color):
        """Segmented like the vertical bar, so the two read as one family."""
        active = int(max(0.0, min(1.0, value)) * _SEGMENTS)
        seg_w = max(2, int((w - (_SEGMENTS - 1) * _SEG_GAP) / _SEGMENTS))
        gap = _SEG_GAP if seg_w > 2 else max(
            0, (w - _SEGMENTS * seg_w) // max(1, _SEGMENTS - 1))
        for i in range(_SEGMENTS):
            sx = x + i * (seg_w + gap)
            colour = on_color if i < active else DS.INSET
            pygame.draw.rect(surface, colour, pygame.Rect(sx, y, seg_w, h),
                             border_radius=1)
