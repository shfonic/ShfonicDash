import pygame
from .base import Widget
from .fonts import load_ui
from . import design_system as DS


class AeroWidget(Widget):
    """
    F1 2026 Active Aero (S mode) + Manual Override (BOOST).

    The 2026 car has no DRS. In its place are two driver-operated systems, and
    both are **three-state** — the thing a driver needs to read at a glance is
    not "is it on" but *which of the three* it is:

        unavailable  (corner zone / no car ahead)   idle chip   "OFF"
        available, not engaged                      amber chip  "AVAIL"
        engaged                                     blue chip   "ON"

    So each system gets its own captioned cell and the two never overlap. An
    earlier version stacked a conditional BOOST chip on top of the S-mode chip
    at the heights the configs actually use, which drew the amber BOOST over
    the S-mode chip and left only its glow showing round the edge — the three
    S-mode states read as one permanently-lit button with a moving shadow.

    Cells sit side by side in a short widget and stack in a tall one, so the
    same widget serves a 54 px strip and the full-height slot the 2026 configs
    freed by dropping DRS.
    """

    # Below this the two cells sit side by side rather than stacked.
    _STACK_MIN_H = 86

    _PAD = 6
    _GAP = 8

    def __init__(self, x: int, y: int, width: int, height: int,
                 layout: str = "auto"):
        super().__init__(x, y, width, height)
        self._aero_mode       = ""
        self._aero_available  = False
        self._boost_active    = False
        self._boost_available = False

        pad, gap = self._PAD, self._GAP
        if layout == "auto":
            stacked = height >= self._STACK_MIN_H
        else:
            stacked = (layout == "stack")

        if stacked:
            cell_h = (height - pad * 2 - gap) // 2
            cell_w = width - pad * 2
            self._cells = (
                pygame.Rect(x + pad, y + pad, cell_w, cell_h),
                pygame.Rect(x + pad, y + pad + cell_h + gap, cell_w, cell_h),
            )
        else:
            cell_w = (width - pad * 2 - gap) // 2
            cell_h = height - pad * 2
            self._cells = (
                pygame.Rect(x + pad, y + pad, cell_w, cell_h),
                pygame.Rect(x + pad + cell_w + gap, y + pad, cell_w, cell_h),
            )

        cell_h = self._cells[0].height
        self._cap_font  = load_ui(max(8,  int(cell_h * 0.26)))
        self._chip_font = load_ui(max(11, int(cell_h * 0.40)))

    def update(self, telemetry) -> None:
        self._aero_mode       = getattr(telemetry, 'active_aero_mode',      "")
        self._aero_available  = bool(getattr(telemetry, 'active_aero_available', False))
        self._boost_active    = bool(getattr(telemetry, 'boost_active',     False))
        self._boost_available = bool(getattr(telemetry, 'boost_available',  False))

    # ── State → chip ─────────────────────────────────────────────────────────

    def _s_mode_chip(self) -> tuple:
        if self._aero_mode == "straight":
            return "ON", DS.CHIP_BLUE
        if self._aero_available:
            return "AVAIL", DS.CHIP_AMBER
        return "OFF", None

    def _boost_chip(self) -> tuple:
        if self._boost_active:
            return "ON", DS.CHIP_BLUE
        if self._boost_available:
            return "AVAIL", DS.CHIP_AMBER
        return "OFF", None

    # ── Drawing ──────────────────────────────────────────────────────────────

    def _draw_cell(self, surface: pygame.Surface, rect: pygame.Rect,
                   caption: str, text: str, state) -> None:
        cap = self._cap_font.render(caption, True, DS.TEXT3)
        surface.blit(cap, cap.get_rect(midtop=(rect.centerx, rect.top)))

        chip_top = rect.top + cap.get_height() + 3
        chip_h   = max(16, rect.bottom - chip_top)
        chip     = pygame.Rect(rect.left, chip_top, rect.width, chip_h)
        DS.draw_chip(surface, chip, text, self._chip_font, state=state)

    def draw(self, surface: pygame.Surface) -> None:
        self._draw_bg(surface)
        self._draw_cell(surface, self._cells[0], "S MODE", *self._s_mode_chip())
        self._draw_cell(surface, self._cells[1], "BOOST",  *self._boost_chip())
