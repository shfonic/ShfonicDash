""""What kind of car is this?" — asked once per Forza Motorsport car.

A racing line belongs to a kind of car (a GT3 carries more speed through a
fast corner than a road car; a powerful car wants a later apex), and so do
records. Forza's Data Out never says what kind of car it is, so
``telemetry/forza_classes.py`` tags the race cars it knows, and this card asks
about the rest. The answer is remembered per car (``config.json``
``fm_car_classes``) and applied from the next packet, so each car is asked
about once, ever.

Hosted in the App's modal slot like the summary and NEXT GOAL cards, and only
raised while the car is stopped or the game is paused (``App._maybe_ask_car_
class``); driving away dismisses it unanswered, to be asked again at the next
stop. Taps on the background do nothing — unlike a summary there is nothing to
"dismiss to", and a stray tap must not file a car as ROAD by accident. NOT NOW
puts it away for the rest of the session.
"""

import pygame

from telemetry.forza_classes import CLASSES

_W, _H = 800, 480
_COLS = 5
_BTN_W, _BTN_H = 140, 84
_GAP = 12
_GRID_TOP = 150
NOT_NOW = "_not_now"
_NOT_NOW_RECT = pygame.Rect(_W // 2 - 90, _H - 72, 180, 44)


def button_rects() -> list:
    """[(class_id, rect)] for every class, in two rows."""
    x0 = (_W - (_COLS * _BTN_W + (_COLS - 1) * _GAP)) // 2
    out = []
    for i, (cls, _label) in enumerate(CLASSES):
        r, c = divmod(i, _COLS)
        out.append((cls, pygame.Rect(x0 + c * (_BTN_W + _GAP),
                                     _GRID_TOP + r * (_BTN_H + _GAP),
                                     _BTN_W, _BTN_H)))
    return out


class CarClassCard:

    def __init__(self, car_name: str, on_choose):
        from dashboard.widgets.fonts import load_ui
        self.car_name = car_name
        self._on_choose = on_choose          # on_choose(class_id)
        self.choice = None                   # class id once answered
        self.not_now = False
        self._f_title = load_ui(26)
        self._f_sub = load_ui(15)
        self._f_btn = load_ui(15)
        self._f_hint = load_ui(12)

    def tap(self, pos) -> bool:
        """True when the card should close: a class was chosen, or NOT NOW."""
        if _NOT_NOW_RECT.collidepoint(pos):
            self.not_now = True
            return True
        for cls, rect in button_rects():
            if rect.collidepoint(pos):
                self.choice = cls
                self._on_choose(cls)
                return True
        return False

    def render(self, screen: pygame.Surface) -> None:
        from dashboard.widgets import design_system as DS
        screen.fill(DS.BG)
        cx = _W // 2
        t = self._f_title.render("WHAT KIND OF CAR IS THIS?", True, DS.TEXT)
        screen.blit(t, t.get_rect(midtop=(cx, 40)))
        name = self._f_sub.render(self.car_name.upper(), True, DS.AMBER)
        screen.blit(name, name.get_rect(midtop=(cx, 84)))
        why = self._f_hint.render(
            "Its racing line and records go with this kind of car. "
            "Asked once per car.", True, DS.TEXT3)
        screen.blit(why, why.get_rect(midtop=(cx, 112)))

        labels = dict(CLASSES)
        for cls, rect in button_rects():
            DS.draw_chamfered(screen, rect, DS.BORDER2, (0, 12, 0, 12),
                              width=1, fill=DS.PANEL)
            # One line where it fits; split at the slash only where not.
            label = labels[cls]
            lines = [label]
            if self._f_btn.size(label)[0] > rect.w - 16 and " / " in label:
                a, b = label.split(" / ", 1)
                lines = [a, f"/ {b}"]
            y = rect.centery - (len(lines) - 1) * 10
            for line in lines:
                lb = self._f_btn.render(line, True, DS.TEXT)
                screen.blit(lb, lb.get_rect(center=(rect.centerx, y)))
                y += 20

        DS.draw_chamfered(screen, _NOT_NOW_RECT, DS.BORDER, (0, 10, 0, 10),
                          width=1)
        nn = self._f_btn.render("NOT NOW", True, DS.TEXT2)
        screen.blit(nn, nn.get_rect(center=_NOT_NOW_RECT.center))
