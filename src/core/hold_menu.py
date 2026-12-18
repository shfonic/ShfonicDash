"""The in-session hold menu — what a 2-second press on the dashboard opens.

It used to open SETTINGS directly, with ending the session tucked into the
settings card as a MENU button beside DISMISS. That made "end this session"
a setting, which is the wrong place for the one thing most people hold the
screen to do. So the hold now asks what you want, in three big buttons:

    SETTINGS     — the settings card (DISPLAY / UNITS), back to the session
    END SESSION  — back to the hub, through the normal exit path, so the log
                   is closed, the summary shown and the debrief asked exactly
                   as before
    END + NEXT   — the same exit path, then the NEXT SESSION holding screen
                   (`core/session_picker.py`) for the same game instead of the
                   hub: nothing listens until the driver says the next session
                   has started, because the game may still be showing the last
    CANCEL       — straight back to the session (so does a tap outside the
                   card, or ESC)

**The finger that opened it is still down.** The menu opens the moment the
hold completes, so the release that follows lands wherever the finger
happens to be — quite possibly on a button. A choice therefore needs a press
*and* a release on the same button, both inside this menu; the opening
release, with no press of its own, is ignored.
"""

import pygame

from core.flip import flip_pos, flip_surface

SETTINGS, END, NEXT, CANCEL, QUIT = "settings", "end", "next", "cancel", "quit"

_CARD_W = 380
_BTN_H = 62
_GAP = 12
_TITLE_H = 54
_PAD = 20

_LABELS = {SETTINGS: "SETTINGS", END: "END SESSION",
           NEXT: "END + NEXT SESSION", CANCEL: "CANCEL"}


def _buttons(allow_next: bool = True) -> tuple:
    if allow_next:
        return (SETTINGS, END, NEXT, CANCEL)
    return (SETTINGS, END, CANCEL)


def card_rect(w: int = 800, h: int = 480, allow_next: bool = True) -> pygame.Rect:
    ch = _TITLE_H + len(_buttons(allow_next)) * (_BTN_H + _GAP) - _GAP + _PAD
    return pygame.Rect((w - _CARD_W) // 2, (h - ch) // 2, _CARD_W, ch)


def button_rects(w: int = 800, h: int = 480, allow_next: bool = True) -> list:
    """[(action, rect)] in screen order."""
    card = card_rect(w, h, allow_next)
    out, y = [], card.y + _TITLE_H
    for action in _buttons(allow_next):
        out.append((action, pygame.Rect(card.x + _PAD, y,
                                        card.width - _PAD * 2, _BTN_H)))
        y += _BTN_H + _GAP
    return out


class HoldMenu:
    """Blocking menu over a frozen frame of the dashboard. `allow_next`
    offers END + NEXT SESSION (off in record mode, which is not a session)."""

    def __init__(self, allow_next: bool = True):
        from dashboard.widgets.fonts import load_ui
        self._allow_next = allow_next
        self._f_title = load_ui(13)
        self._f_btn = load_ui(20)
        self._pressed = None        # action whose button the finger went down on

    def handle(self, event, flip: bool = False) -> str | None:
        """Feed one event; returns the chosen action, or None to keep going.

        Split out of `run` so the press/release rule can be tested with
        synthetic events.
        """
        if event.type == pygame.QUIT:
            return QUIT
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            return CANCEL
        if event.type == pygame.MOUSEBUTTONDOWN:
            pos = flip_pos(event.pos, flip)
            self._pressed = self._hit(pos)
            if self._pressed is None and not self._card().collidepoint(pos):
                self._pressed = "_outside"
            return None
        if event.type == pygame.MOUSEBUTTONUP:
            pressed, self._pressed = self._pressed, None
            if pressed is None:
                return None          # the release of the hold that opened us
            pos = flip_pos(event.pos, flip)
            if pressed == "_outside":
                return CANCEL if not self._card().collidepoint(pos) else None
            return pressed if self._hit(pos) == pressed else None
        return None

    def run(self, screen: pygame.Surface, flip: bool = False) -> str:
        frozen = screen.copy()
        clock = pygame.time.Clock()
        while True:
            for event in pygame.event.get():
                action = self.handle(event, flip)
                if action is not None:
                    return action
            self.draw(screen, frozen)
            flip_surface(screen, flip)
            pygame.display.flip()
            clock.tick(30)

    def _card(self):
        return card_rect(allow_next=self._allow_next)

    def _hit(self, pos):
        for action, rect in button_rects(allow_next=self._allow_next):
            if rect.collidepoint(pos):
                return action
        return None

    def draw(self, screen: pygame.Surface, frozen: pygame.Surface) -> None:
        from dashboard.widgets import design_system as DS
        screen.blit(frozen, (0, 0))
        veil = pygame.Surface(screen.get_size())
        veil.set_alpha(190)
        veil.fill(DS.BG)
        screen.blit(veil, (0, 0))

        card = card_rect(*screen.get_size(), self._allow_next)
        DS.draw_chamfered(screen, card, DS.BORDER2, (0, 22, 0, 22),
                          fill=DS.PANEL)
        t = self._f_title.render("SESSION", True, DS.TEXT3)
        screen.blit(t, t.get_rect(midtop=(card.centerx, card.y + 20)))

        styles = {SETTINGS: (DS.BORDER2, DS.TEXT),
                  END: (DS.AMBER, DS.AMBER),
                  NEXT: (DS.AMBER, DS.TEXT),
                  CANCEL: (DS.BORDER, DS.TEXT2)}
        for action, rect in button_rects(*screen.get_size(), self._allow_next):
            stroke, ink = styles[action]
            held = action == self._pressed
            DS.draw_chamfered(screen, rect, stroke, (0, 14, 0, 14),
                              width=2 if held or action == END else 1,
                              glass=held)
            label = _LABELS[action]
            lb = self._f_btn.render(label, True, ink)
            screen.blit(lb, lb.get_rect(center=rect.center))
