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

# Which colour each flag rings the screen in.
_EDGE_COLOURS = {
    "yellow":    "AMBER",
    "red":       "RED",
    "blue":      "BLUE",
    "sc":        "AMBER",
    "vsc":       "AMBER",
    "chequered": "TEXT",
    "green":     "GREEN",
}

# Flags that pulse rather than sit steady. A pulse costs attention, so it is
# spent only on the flags that demand an action right now — slow down, stop,
# no overtaking. Blue ("a faster car is lapping you") and chequered are
# information, and sit still.
_PULSE_FLAGS = {"yellow", "red", "sc", "vsc"}
_PULSE_DEPTH = {"yellow": 0.40, "sc": 0.45, "vsc": 0.45, "red": 0.60}

# Flags that also get the word written across the screen. These four are
# instructions — slow down, no overtaking, hold a delta, stop — and an
# instruction deserves to be read, not decoded from a colour. Blue, chequered
# and green are information and keep to the frame.
_BANNER_FLAGS = {"yellow", "red", "sc", "vsc"}

# How long the green glow holds after a restriction clears, in ms.
GREEN_HOLD_MS = 5000

# The solid core is kept narrow on purpose: widgets in several configs start
# within a few pixels of the edge, and a thick opaque band eats the first
# characters of their labels ("FUEL" → "UEL"). 8 px is still an unbroken
# saturated line all the way round — the noticeability comes from that line
# plus the banner, not from smothering the layout.
EDGE_CORE  = 8       # px of solid, full-strength colour at the very edge
EDGE_FADE  = 30      # px of falloff inside that
# The banner runs along the BOTTOM. A full-width band has to cover something,
# so it should cover whatever the flag has already made irrelevant — and every
# flag that gets a banner is one that forbids overtaking. The bottom row is the
# gap to the cars ahead and behind, which is exactly the readout you have no
# use for when you are not allowed to race them; the top is the shift lights,
# which you still want. (Transparency was tried first and does not resolve
# this: amber is a *light* colour, so thinning it over a near-black dashboard
# drags it toward olive-grey rather than toward white, and by the opacity where
# the lights are genuinely visible the flag has lost the colour that made it
# recognisable at a glance.)
BANNER_H   = 44
_PULSE_HZ  = 1.6

# One cached frame per (colour, banner, size): building it is the expensive
# part and the pulse only changes the *level*, which set_alpha applies to the
# whole surface for free. Keyed on all three so a theme change, a different
# display size or a flag with no banner cannot serve a stale frame.
_edge_cache: dict = {}


def _text_on(colour) -> tuple:
    """Black or white, whichever the flag colour can actually carry.

    Amber is a light colour and red is a dark one, so a single fixed text
    colour is unreadable on one of them.
    """
    r, g, b = colour[:3]
    luma = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return (10, 10, 12) if luma > 0.55 else (255, 255, 255)


def _edge_surface(colour, size, banner_label=None) -> pygame.Surface:
    key = (tuple(colour), size, banner_label)
    cached = _edge_cache.get(key)
    if cached is not None:
        return cached

    w, h = size
    surf = pygame.Surface(size, pygame.SRCALPHA)

    # A solid core first. The previous version was a pure gradient peaking at
    # one outermost row, so nearly all of it was faint and the whole thing
    # read as a soft vignette rather than an alert — reported as still not
    # noticeable. A frame has to actually be a frame.
    pygame.draw.rect(surf, (*colour, 255), pygame.Rect(0, 0, w, h),
                     width=EDGE_CORE)

    # Then the falloff inside it, so the frame sits on the dashboard instead
    # of being stuck on top of it as a hard-edged box.
    for i in range(EDGE_FADE):
        t = 1.0 - i / EDGE_FADE
        alpha = int(230 * t * t)
        if alpha <= 0:
            continue
        j = EDGE_CORE + i
        pygame.draw.rect(surf, (*colour, alpha),
                         pygame.Rect(j, j, w - 2 * j, h - 2 * j), width=1)

    if banner_label:
        band = pygame.Rect(0, h - BANNER_H, w, BANNER_H)
        pygame.draw.rect(surf, (*colour, 255), band)
        font = load_ui(26)
        text = font.render(banner_label, True, _text_on(colour))
        surf.blit(text, text.get_rect(center=band.center))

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


class FlagAlert:
    """Turns the per-frame flag fields into the alert to draw.

    Exists for one reason: **green is an event, not a state**. F1 reports its
    per-car FIA flag as "green" for the whole time nothing is wrong, so a
    green ring driven off the raw field would be lit almost permanently and
    the ring would stop meaning anything. What is worth showing is the moment
    racing resumes — the green flag being *waved* — so green is held for a few
    seconds on the edge out of a restriction and then goes dark.

    Only the restriction flags arm it (`_BANNER_FLAGS`): those are exactly the
    ones that forbid racing, so their clearance is the news. Blue and chequered
    lift into nothing worth announcing.

    Pure state machine over a millisecond clock — no pygame, so the timing is
    testable directly.
    """

    def __init__(self):
        self._restricted = False
        self._green_until = None

    def update(self, flag: str, safety_car: str, ticks_ms: int) -> str:
        """The flag key to draw this frame, or "" for nothing."""
        key = safety_car or flag
        if key in _EDGE_COLOURS and key != "green":
            self._restricted = key in _BANNER_FLAGS
            self._green_until = None
            return key

        # Nothing restricting any more. If something was, wave the green.
        if self._restricted:
            self._restricted = False
            self._green_until = ticks_ms + GREEN_HOLD_MS
        if self._green_until is not None:
            if ticks_ms < self._green_until:
                return "green"
            self._green_until = None
        return ""


def draw_flag_edge(surface: pygame.Surface, flag: str, safety_car: str = "",
                   ticks_ms: int = None, banner: bool = True) -> bool:
    """Frame the screen in the active flag's colour. Returns whether it drew.

    Safety car outranks the flag: a yellow is shown alongside an SC, and the
    SC is the more specific instruction. `banner=False` keeps to the frame —
    for when a full-screen readout already says what the flag is.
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
    label = _FLAGS[key][1] if banner and key in _BANNER_FLAGS else None
    ring = _edge_surface(tuple(colour)[:3], surface.get_size(), label)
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
