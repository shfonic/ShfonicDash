"""Car damage — the parts that change how the car drives, and what is worn.

A plan view of the car with the aero parts shaded where they are, plus the
two drivetrain figures as bars. The question it answers mid-race is "do I
need a new front wing", so the wing halves are drawn as their own shapes on
the nose rather than as a row of numbers to decode.

A clean car is quiet: everything at 0 draws only a faint outline and NO
DAMAGE, so the panel only asks for attention when something has happened.
Faults (DRS, ERS) are words in red — a failed system is not a percentage.
"""
import pygame

from .base import Widget
from .fonts import load_ui
from . import design_system as DS

# Damage at or above this reads red; anything above zero is at least amber.
SEVERE = 30


def colour(pct: int) -> tuple:
    """Fill for a part at `pct` % damage: outline-only when undamaged."""
    if pct <= 0:
        return DS.BORDER
    if pct >= SEVERE:
        return DS.RED
    return DS._lerp(DS.AMBER, DS.RED, pct / SEVERE * 0.5)


def damage_rows(telemetry) -> list:
    """`[(label, pct), ...]` for the damaged parts, worst first.

    Pure, like `car_setup.cells`, so the decision of what is listed can be
    tested without a display.
    """
    wing = tuple(getattr(telemetry, 'wing_damage', (0, 0, 0)) or (0, 0, 0))
    parts = [
        ('FL WING', wing[0]), ('FR WING', wing[1]), ('REAR WING', wing[2]),
        ('FLOOR', getattr(telemetry, 'floor_damage', 0)),
        ('DIFFUSER', getattr(telemetry, 'diffuser_damage', 0)),
        ('SIDEPODS', getattr(telemetry, 'sidepod_damage', 0)),
        ('GEARBOX', getattr(telemetry, 'gearbox_damage', 0)),
        ('ENGINE', getattr(telemetry, 'engine_damage', 0)),
    ]
    rows = [(label, int(p or 0)) for label, p in parts if (p or 0) > 0]
    return sorted(rows, key=lambda r: -r[1])


class DamageWidget(Widget):
    """Plan-view car with damaged aero parts shaded, plus a worst-first list."""

    def __init__(self, x: int, y: int, width: int, height: int):
        super().__init__(x, y, width, height)
        self._wing = (0, 0, 0)
        self._floor = self._diffuser = self._sidepod = 0
        self._rows: list = []
        self._faults: list = []
        self._lbl_font = load_ui(max(9, int(min(width, height) * 0.075)))
        self._row_font = load_ui(max(10, int(min(width, height) * 0.085)))

    def update(self, telemetry) -> None:
        self._wing = tuple(getattr(telemetry, 'wing_damage', (0, 0, 0))
                           or (0, 0, 0))
        self._floor = int(getattr(telemetry, 'floor_damage', 0) or 0)
        self._diffuser = int(getattr(telemetry, 'diffuser_damage', 0) or 0)
        self._sidepod = int(getattr(telemetry, 'sidepod_damage', 0) or 0)
        self._rows = damage_rows(telemetry)
        self._faults = [name for name, attr in (('DRS FAULT', 'drs_fault'),
                                                 ('ERS FAULT', 'ers_fault'))
                        if getattr(telemetry, attr, False)]

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        title = self._lbl_font.render('DAMAGE', True, DS.TEXT3)
        surface.blit(title, (self.x + 8, self.y + 6))

        car_w = int(self.width * 0.40)
        car = pygame.Rect(self.x + 8, self.y + 10 + title.get_height(),
                          car_w, self.height - 18 - title.get_height())
        self._draw_car(surface, car)

        lx = car.right + 10
        ly = car.y
        line_h = self._row_font.get_height() + 4
        if not self._rows and not self._faults:
            ok = self._row_font.render('NO DAMAGE', True, DS.TEXT4)
            surface.blit(ok, (lx, car.centery - ok.get_height() // 2))
        for name in self._faults:
            txt = self._row_font.render(name, True, DS.RED)
            surface.blit(txt, (lx, ly))
            ly += line_h
        right = self.x + self.width - 8
        for label, pct in self._rows:
            if ly + line_h > self.y + self.height:
                break
            c = colour(pct)
            name = self._row_font.render(label, True, DS.TEXT2)
            val = self._row_font.render(f'{pct}%', True, c)
            surface.blit(name, (lx, ly))
            surface.blit(val, val.get_rect(topright=(right, ly)))
            ly += line_h

        surface.set_clip(None)

    def _draw_car(self, surface, r: pygame.Rect) -> None:
        """Nose up. Each aero part is its own shape, filled by its damage."""
        cx = r.centerx
        bw = max(8, int(r.width * 0.22))          # body half-width

        def part(rect, pct):
            if pct > 0:
                # Fill strength follows the damage: a 6 % floor scratch is a
                # tint, a missing wing is solid. A solid block for any
                # non-zero value made the biggest part the loudest thing on
                # screen however little was wrong with it.
                c = colour(pct)
                fill = DS._lerp(DS.PANEL3, c,
                                0.30 + 0.70 * min(1.0, pct / SEVERE))
                pygame.draw.rect(surface, fill, rect, border_radius=2)
                pygame.draw.rect(surface, c, rect, width=1, border_radius=2)
            else:
                pygame.draw.rect(surface, DS.BORDER, rect, width=1,
                                 border_radius=2)

        wing_h = max(4, int(r.height * 0.07))
        half = int(r.width * 0.46)
        # Front wing, as two halves — they are damaged separately.
        part(pygame.Rect(cx - half, r.y, half - 1, wing_h), self._wing[0])
        part(pygame.Rect(cx + 1, r.y, half - 1, wing_h), self._wing[1])
        # Body / floor.
        body = pygame.Rect(cx - bw, r.y + wing_h + 3, bw * 2,
                           int(r.height * 0.70))
        part(body, self._floor)
        # Sidepods either side of the body's middle.
        pod_w = max(4, int(bw * 0.7))
        pod = pygame.Rect(0, body.y + int(body.height * 0.35), pod_w,
                          int(body.height * 0.35))
        part(pod.move(body.x - pod_w - 2, 0), self._sidepod)
        part(pod.move(body.right + 2, 0), self._sidepod)
        # Diffuser under the tail, rear wing behind it.
        diff = pygame.Rect(cx - bw, body.bottom + 2, bw * 2, wing_h)
        part(diff, self._diffuser)
        rear = pygame.Rect(cx - int(half * 0.7), diff.bottom + 3,
                           int(half * 1.4), wing_h)
        part(rear, self._wing[2])
