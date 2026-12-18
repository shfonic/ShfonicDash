"""Invalidate a lap from the cockpit — the double-tap lap menu.

The game's verdict on a lap is not always the driver's: a lap can be legal
and still not be one they want counted (a moment, an off the game forgave,
a lap driven to a plan rather than at pace), and in a 30-lap session that is
remembered at the time or not at all. So a **double tap** on either screen —
the 7" dashboard or the rim — opens a small menu on *that* screen only:

    INVALIDATE LAP 8   (the lap running)
    INVALIDATE LAP 7   (the lap just finished; offered while it is valid)
    CANCEL

It closes by itself after ``CHOOSE_S`` untouched. A choice is confirmed for
``DONE_S`` with an UNDO, because a mis-tap at speed must be cheap to take back.

**Nothing here is modal.** The 2-second hold menu stops the dashboard while
it is open, which is fine in the garage and wrong at 200 km/h. This menu is a
strip over the bottom band (the 7" screen) or a face on the rim, and the
dashboard keeps running underneath.

The verdict is written as a ``V`` row (``SessionLogger.set_lap_invalid``) and
applied live to ``SessionHistory``; the parser treats the lap as invalid
everywhere, exactly as a lap the game invalidated. This module owns the
gesture and the state only — no files, no telemetry.
"""

import math

import pygame

SCREEN, RIM = "screen", "rim"
CHOOSE, DONE = "choose", "done"
INVALIDATE_THIS, INVALIDATE_LAST, CANCEL, UNDO = "this", "last", "cancel", "undo"

CHOOSE_S = 4.0         # the menu closes untouched after this
DONE_S = 4.0           # the "invalidated — UNDO" confirmation lasts this long


class DoubleTap:
    """Two short taps close together in time and place.

    Short (``MAX_PRESS_S``) so a hold or a swipe never counts; close in place
    (``MAX_DIST_PX``) so two unrelated touches — a swipe's end and a tap —
    don't either. A third tap starts a new pair rather than completing
    another, so a triple tap opens the menu once.
    """
    MAX_PRESS_S = 0.30
    MAX_GAP_S = 0.40
    MAX_DIST_PX = 60

    def __init__(self):
        self._down = None
        self._tap = None

    def down(self, pos, now: float) -> None:
        self._down = (pos, now)

    def up(self, pos, now: float) -> bool:
        if self._down is None:
            return False
        (p0, t0), self._down = self._down, None
        if now - t0 > self.MAX_PRESS_S or _dist(p0, pos) > self.MAX_DIST_PX:
            self._tap = None                      # a hold or a swipe
            return False
        if (self._tap is not None and now - self._tap[1] <= self.MAX_GAP_S
                and _dist(self._tap[0], pos) <= self.MAX_DIST_PX):
            self._tap = None
            return True
        self._tap = (pos, now)
        return False

    def reset(self) -> None:
        self._down = self._tap = None


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class LapMenu:
    """The menu's state: closed, choosing, or confirming a choice.

    ``where`` is the screen it was opened on; the other screen shows nothing.
    """

    def __init__(self):
        self.state = None
        self.where = None
        self.this_lap = None
        self.last_lap = None
        self.done_lap = None
        self.shown_offset = 0
        self._until = 0.0

    @property
    def open(self) -> bool:
        return self.state is not None

    def open_on(self, where: str, this_lap, last_lap, now: float,
                shown_offset: int = 0) -> None:
        """Open on ``where``. ``last_lap`` is None when there is no completed
        lap to offer, or it is already invalid. Laps are the game's own
        numbers (what the logger records); ``shown_offset`` is added only
        where they are drawn, so a Forza lap reads as its HUD says
        (core.telemetry_model.lap_offset)."""
        self.shown_offset = shown_offset
        self.state, self.where = CHOOSE, where
        self.this_lap, self.last_lap = this_lap, last_lap
        self.done_lap = None
        self._until = now + CHOOSE_S

    def choose(self, action: str, now: float):
        """Apply a button. Returns ``(lap, invalid)`` for the caller to
        record — ``invalid`` False is an undo — or None for nothing to do."""
        if self.state == CHOOSE and action in (INVALIDATE_THIS, INVALIDATE_LAST):
            lap = self.this_lap if action == INVALIDATE_THIS else self.last_lap
            if lap is None:
                return None
            self.state, self.done_lap = DONE, lap
            self._until = now + DONE_S
            return lap, True
        if self.state == DONE and action == UNDO:
            lap = self.done_lap
            self.close()
            return lap, False
        if action == CANCEL:
            self.close()
        return None

    def tick(self, now: float) -> None:
        if self.state is not None and now >= self._until:
            self.close()

    def close(self) -> None:
        self.state = self.where = None
        self.this_lap = self.last_lap = self.done_lap = None

    def rim_bytes(self) -> tuple:
        """(state, lap_a, lap_b) for the rim's SR frame — closed unless the
        menu is open on the rim."""
        from core.rim_link import (LAP_MENU_CHOOSE, LAP_MENU_DONE,
                                   LAP_MENU_NONE, LAP_NONE)
        off = getattr(self, "shown_offset", 0)
        none = lambda v: LAP_NONE if v is None else v + off
        if self.where != RIM:
            return LAP_MENU_NONE, LAP_NONE, LAP_NONE
        if self.state == CHOOSE:
            return LAP_MENU_CHOOSE, none(self.this_lap), none(self.last_lap)
        if self.state == DONE:
            return LAP_MENU_DONE, none(self.done_lap), LAP_NONE
        return LAP_MENU_NONE, LAP_NONE, LAP_NONE


# ── The 7" strip ────────────────────────────────────────────────────────────

# Below the speed readout's unit label on the race layouts (it sits at
# ~y 360), over the bottom band — gaps or sectors — which is the readout a
# driver mid-decision about a lap can spare for four seconds.
_STRIP = pygame.Rect(0, 380, 800, 100)
_BTN_H = 76
_GAP = 12


def screen_buttons(menu: LapMenu) -> list:
    """[(action, rect, label)] for the menu as it stands on the 7" screen."""
    if menu.where != SCREEN or menu.state is None:
        return []
    y = _STRIP.y + (_STRIP.h - _BTN_H) // 2
    if menu.state == DONE:
        return [(UNDO, pygame.Rect(800 - 16 - 220, y, 220, _BTN_H), "UNDO")]
    off = getattr(menu, "shown_offset", 0)
    items = [(INVALIDATE_THIS, f"INVALIDATE LAP {menu.this_lap + off}")]
    if menu.last_lap is not None:
        items.append((INVALIDATE_LAST, f"INVALIDATE LAP {menu.last_lap + off}"))
    items.append((CANCEL, "CANCEL"))
    widths = [300] * (len(items) - 1) + [160]
    x = (800 - (sum(widths) + _GAP * (len(items) - 1))) // 2
    out = []
    for (action, label), w in zip(items, widths):
        out.append((action, pygame.Rect(x, y, w, _BTN_H), label))
        x += w + _GAP
    return out


def hit(menu: LapMenu, pos):
    for action, rect, _label in screen_buttons(menu):
        if rect.collidepoint(pos):
            return action
    return None


class StripRenderer:
    """Draws the menu as a strip across the bottom of the 7" screen."""

    def __init__(self):
        from dashboard.widgets.fonts import load_ui
        self._f_btn = load_ui(20)
        self._f_msg = load_ui(24)

    def draw(self, surface: pygame.Surface, menu: LapMenu, now: float) -> None:
        if menu.where != SCREEN or menu.state is None:
            return
        from dashboard.widgets import design_system as DS
        # Opaque: a translucent strip leaves the band underneath legible
        # behind the buttons, which reads as a rendering fault.
        surface.fill(DS.BG, _STRIP)
        pygame.draw.line(surface, DS.AMBER, _STRIP.topleft, _STRIP.topright, 2)

        if menu.state == DONE:
            msg = self._f_msg.render(
                f"LAP {menu.done_lap + getattr(menu, 'shown_offset', 0)} INVALIDATED",
                True, DS.AMBER)
            surface.blit(msg, msg.get_rect(midleft=(28, _STRIP.centery)))
        for action, rect, label in screen_buttons(menu):
            stroke = DS.AMBER if action in (INVALIDATE_THIS, INVALIDATE_LAST) else DS.BORDER2
            DS.draw_chamfered(surface, rect, stroke, (0, 14, 0, 14), width=2,
                              fill=DS.PANEL)
            ink = DS.TEXT if action != CANCEL else DS.TEXT2
            lb = self._f_btn.render(label, True, ink)
            surface.blit(lb, lb.get_rect(center=rect.center))
