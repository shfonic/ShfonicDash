"""Choose the session before listening — the menu's picker and the NEXT
SESSION holding screen are one screen.

**Why the driver chooses.** Forza Motorsport's Data Out has no session type
(``IsRaceOn`` only says the car is live), so every FM session used to be filed
as a race — a hotlap included. Nothing in the packet separates a hotlap from
a race you happen to lead, so the type is asked rather than guessed. Games
that do report it (`asks_session_type` absent in the menu's game table) get
the same screen with a single START LISTENING button when it is used as the
holding screen, and never see it from the menu.

**Why a holding screen.** END + NEXT SESSION on the hold menu ends the
session the normal way (log closed, summary, debrief) and lands here instead
of on the hub. The game may still be on the old session's results or menus,
so nothing is listening yet: telemetry starts only once the driver taps, by
which time the game has moved on. That is what stops the tail of the last
session being read as the start of the next one.

Taps follow the hold menu's rule — a press *and* a release on the same
button — and nothing is taken for `_TAP_GUARD_S` after the screen appears:
it is reached straight from the debrief, whose last answer is a tap.
"""

import time

import pygame

from core.flip import flip_pos, flip_surface

BACK = "_back"
START = ""                    # a game that reports its own session type

_LABELS = {"race": "RACE", "qualifying": "QUALIFYING",
           "practice": "PRACTICE", "hotlap": "HOTLAP"}
_TAP_GUARD_S = 0.6

_W, _H = 800, 480
_BTN_W, _BTN_H = 300, 96
_GAP = 16
_GRID_TOP = 176
_BACK_RECT = pygame.Rect(20, _H - 64, 190, 44)


def button_rects(choose_type: bool) -> list:
    """[(value, rect)] — four session types in a 2×2 grid, or one START."""
    if not choose_type:
        rect = pygame.Rect(0, 0, 2 * _BTN_W + _GAP, _BTN_H)
        rect.midtop = (_W // 2, _GRID_TOP + (_BTN_H + _GAP) // 2)
        return [(START, rect)]
    x0 = (_W - (2 * _BTN_W + _GAP)) // 2
    out = []
    for i, value in enumerate(("race", "qualifying", "practice", "hotlap")):
        r, c = divmod(i, 2)
        out.append((value, pygame.Rect(x0 + c * (_BTN_W + _GAP),
                                       _GRID_TOP + r * (_BTN_H + _GAP),
                                       _BTN_W, _BTN_H)))
    return out


class SessionPicker:
    """Blocking. `run` returns the chosen session type (``START`` for a game
    that reports its own), or None for BACK TO MENU / window close."""

    def __init__(self, game_name: str, game_color=None, *,
                 choose_type: bool = True, default: str = "race",
                 holding: bool = False):
        from dashboard.widgets.fonts import load_ui
        self._name = game_name
        self._color = game_color
        self._choose = choose_type
        self._default = default
        self._holding = holding
        self._pressed = None
        self._opened = time.monotonic()
        self._f_cap = load_ui(13)
        self._f_title = load_ui(30)
        self._f_hint = load_ui(14)
        self._f_btn = load_ui(22)
        self._f_tag = load_ui(11)
        self._f_back = load_ui(14)

    def _targets(self) -> list:
        return button_rects(self._choose) + [(BACK, _BACK_RECT)]

    def _hit(self, pos):
        for value, rect in self._targets():
            if rect.collidepoint(pos):
                return value
        return None

    def handle(self, event, flip: bool = False, now: float | None = None):
        """One event → a choice (a session value, ``BACK``, or ``"quit"``),
        or None to keep going. Split out of `run` so it can be tested."""
        if event.type == pygame.QUIT:
            return "quit"
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            return BACK
        now = time.monotonic() if now is None else now
        if now - self._opened < _TAP_GUARD_S:
            self._pressed = None
            return None
        if event.type == pygame.MOUSEBUTTONDOWN:
            self._pressed = self._hit(flip_pos(event.pos, flip))
            return None
        if event.type == pygame.MOUSEBUTTONUP:
            pressed, self._pressed = self._pressed, None
            if pressed is None:
                return None
            return pressed if self._hit(flip_pos(event.pos, flip)) == pressed else None
        return None

    def run(self, screen: pygame.Surface, flip: bool = False, fps: int = 30):
        pygame.event.clear()
        self._opened = time.monotonic()
        clock = pygame.time.Clock()
        while True:
            for event in pygame.event.get():
                choice = self.handle(event, flip)
                if choice == "quit" or choice == BACK:
                    return None
                if choice is not None:
                    return choice
            self.draw(screen)
            flip_surface(screen, flip)
            pygame.display.flip()
            clock.tick(fps)

    def draw(self, screen: pygame.Surface) -> None:
        from dashboard.widgets import design_system as DS
        screen.fill(DS.BG)
        accent = self._color or DS.AMBER
        cx = _W // 2

        cap = "NEXT SESSION" if self._holding else "CHOOSE SESSION"
        t = self._f_cap.render(cap, True, DS.TEXT3)
        screen.blit(t, t.get_rect(midtop=(cx, 34)))
        t = self._f_title.render(self._name.upper(), True, accent)
        screen.blit(t, t.get_rect(midtop=(cx, 56)))

        if self._holding:
            hints = ("Not listening yet.",
                     "Start the next session in the game, then choose it here."
                     if self._choose else
                     "Start the next session in the game, then tap below.")
        else:
            hints = ("This game doesn't report the session type —",
                     "choose what you're about to drive.")
        for i, line in enumerate(hints):
            t = self._f_hint.render(line, True, DS.TEXT2)
            screen.blit(t, t.get_rect(midtop=(cx, 106 + i * 22)))

        for value, rect in button_rects(self._choose):
            held = value == self._pressed
            last = self._choose and value == self._default
            DS.draw_chamfered(screen, rect, accent if (last or not self._choose)
                              else DS.BORDER2, (0, 16, 0, 16),
                              fill=DS.PANEL, width=2 if (held or last) else 1,
                              glass=held)
            label = _LABELS.get(value, "START LISTENING")
            t = self._f_btn.render(label, True, DS.TEXT)
            screen.blit(t, t.get_rect(center=rect.center))
            if last:
                tag = self._f_tag.render("LAST TIME", True, DS.TEXT3)
                screen.blit(tag, tag.get_rect(midbottom=(rect.centerx,
                                                         rect.bottom - 8)))

        held = self._pressed == BACK
        DS.draw_chamfered(screen, _BACK_RECT, DS.BORDER, (0, 10, 0, 10),
                          width=2 if held else 1, glass=held)
        t = self._f_back.render("BACK TO MENU", True, DS.TEXT2)
        screen.blit(t, t.get_rect(center=_BACK_RECT.center))


def choose_session(screen, game: dict, config: dict, *, holding: bool,
                   flip: bool = False, fps: int = 30):
    """Show the picker for `game` (a menu game dict) and remember the choice.

    Returns the session type to force on the source, ``START`` for a game
    that reports its own, or None to go back to the menu.
    """
    from core import config_store
    asks = bool(game.get("asks_session_type"))
    picked = SessionPicker(
        game.get("name", ""), game.get("color"), choose_type=asks,
        default=config_store.session_choice(config, game["id"]),
        holding=holding,
    ).run(screen, flip=flip, fps=fps)
    if picked and asks:
        config_store.set_session_choice(config, game["id"], picked)
    return picked
