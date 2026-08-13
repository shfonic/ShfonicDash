import math

import pygame
from .base import Widget
from .fonts import load_ui
from . import design_system as DS

# flag → (chip state attr name on DS, label)
_FLAGS = {
    "green":     ("CHIP_GREEN",  "TRACK CLEAR"),
    "yellow":    ("CHIP_AMBER",  "YELLOW"),
    "red":       ("CHIP_RED",    "RED FLAG"),
    "blue":      ("CHIP_BLUE",   "LET BY"),
    "sc":        ("CHIP_AMBER",  "SAFETY CAR"),
    "vsc":       ("CHIP_AMBER",  "VIRTUAL SC"),
    "chequered": (None,          "FINAL LAP"),
}

_FLASH_RATE  = 4
_FLASH_FLAGS = {"red", "sc"}


# ── Full-screen flag alert ───────────────────────────────────────────────────
#
# A 148×28 chip in a corner is the wrong shape for a flag. A flag is the one
# thing on the dashboard that must be noticed *without* being looked at, and
# central vision is where the driver is not looking — they are looking at the
# road. So the alert is the screen's own edge, the same reasoning (and the same
# device) as the spotter radar's side glow: peripheral vision is nearly blind
# to shape and text but very sensitive to a change of brightness at the edge of
# view. The chip stays for the wording; this is what makes you look at it.

# Which colour each flag rings the screen in. Green is deliberately absent:
# F1's per-car FIA flag reports "green" for the normal state, so a green ring
# would be lit almost continuously and the ring would stop meaning anything.
_EDGE_COLOURS = {
    "yellow":    "AMBER",
    "red":       "RED",
    "blue":      "BLUE",
    "sc":        "AMBER",
    "vsc":       "AMBER",
    "chequered": "TEXT",
}

# Flags that pulse rather than sit steady. A pulse costs attention, so it is
# spent only on the flags that demand an action right now — slow down, stop,
# no overtaking. Blue ("a faster car is lapping you") and chequered are
# information, and sit still.
_PULSE_FLAGS = {"yellow", "red", "sc", "vsc"}
_PULSE_DEPTH = {"yellow": 0.35, "sc": 0.45, "vsc": 0.45, "red": 0.75}

EDGE_DEPTH = 30      # px the glow reaches in from each edge
EDGE_PEAK  = 200     # alpha at the outermost pixel (0–255)
_PULSE_HZ  = 1.6

# One cached ring per colour: building the gradient is the expensive part and
# the pulse only changes the *level*, which set_alpha applies to the whole
# surface for free. Keyed by (colour, size) so a theme change or a different
# display size cannot serve a stale ring.
_edge_cache: dict = {}


def _edge_surface(colour, size) -> pygame.Surface:
    key = (tuple(colour), size)
    cached = _edge_cache.get(key)
    if cached is not None:
        return cached

    w, h = size
    surf = pygame.Surface(size, pygame.SRCALPHA)
    # Drawn as nested rectangle outlines, brightest outside: one 1 px ring per
    # step, so the falloff costs a few dozen thin rects rather than a
    # per-pixel loop over 380,000 pixels.
    for i in range(EDGE_DEPTH):
        t = 1.0 - i / EDGE_DEPTH
        alpha = int(EDGE_PEAK * t * t)
        if alpha <= 0:
            continue
        pygame.draw.rect(surf, (*colour, alpha),
                         pygame.Rect(i, i, w - 2 * i, h - 2 * i), width=1)
    _edge_cache[key] = surf
    return surf


def edge_level(key: str, ticks_ms: int) -> float:
    """Brightness 0.0–1.0 for the flag ring this frame.

    Split out from the drawing so the pulse can be tested without a display.
    A steady flag returns 1.0; a pulsing one rides a sine between full and
    `1 - depth`, which reads as urgent without the strobe of an on/off flash.
    """
    if key not in _PULSE_FLAGS:
        return 1.0
    depth = _PULSE_DEPTH.get(key, 0.5)
    phase = (ticks_ms / 1000.0) * _PULSE_HZ * 2 * math.pi
    return 1.0 - depth * (1.0 - (math.cos(phase) + 1.0) / 2.0)


def draw_flag_edge(surface: pygame.Surface, flag: str, safety_car: str = "",
                   ticks_ms: int = None) -> bool:
    """Ring the screen in the active flag's colour. Returns whether it drew.

    Safety car outranks the flag: a yellow is shown alongside an SC, and the
    SC is the more specific instruction.
    """
    key = safety_car or flag
    name = _EDGE_COLOURS.get(key)
    if not name:
        return False
    colour = getattr(DS, name, None)
    if colour is None:
        return False

    if ticks_ms is None:
        ticks_ms = pygame.time.get_ticks()
    ring = _edge_surface(tuple(colour)[:3], surface.get_size())
    ring.set_alpha(int(255 * edge_level(key, ticks_ms)))
    surface.blit(ring, (0, 0))
    return True


class FlagWidget(Widget):
    """
    Racing flag chip — invisible when no flag is active.
    Flashes for red flag and safety car.
    """

    def __init__(self, x: int, y: int, width: int, height: int):
        super().__init__(x, y, width, height)
        self._flag       = ""
        self._safety_car = ""
        self._tick       = 0
        self._font       = load_ui(max(11, int(height * 0.36)))

    def update(self, telemetry) -> None:
        self._flag       = getattr(telemetry, 'flag',       "")
        self._safety_car = getattr(telemetry, 'safety_car', "")

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)

        key = self._safety_car if self._safety_car else self._flag
        if not key or key not in _FLAGS:
            surface.set_clip(None)
            return

        self._tick = (self._tick + 1) % (_FLASH_RATE * 2)
        flash_visible = key not in _FLASH_FLAGS or self._tick < _FLASH_RATE

        state_attr, label = _FLAGS[key]
        state = getattr(DS, state_attr) if state_attr else None
        rect = pygame.Rect(self.x, self.y, self.width, self.height)

        if flash_visible:
            DS.draw_chip(surface, rect, label, self._font, state=state, dot=True)
        else:
            DS.draw_chip(surface, rect, label, self._font, state=None, dot=True)

        surface.set_clip(None)
