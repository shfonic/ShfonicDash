#!/usr/bin/env python3
"""Preview the steering-wheel rim display (ESP32-2424S012, 240x240) on the Mac.

A desktop mirror of the firmware face in the ShfonicDashRim repo, kept in the
same geometry so a layout idea can be tried here — in a second — rather than
through a 25-second build-and-flash cycle. **The firmware is the source of
truth**; when the two disagree, this is the drawing and that is the drawn.

The panel is a 1.28" circle: 240 px across 32.5 mm of glass, about 7.4 px/mm.
That constraint is impossible to judge from a mockup rendered at 480 px, so
this draws at *true* 240 px beside a magnified copy, supersampled 4x and
scaled down so the curves are genuinely anti-aliased rather than polygon
staircases — which is also what LVGL does on the device.

Four things here were decided on the real glass and are not up for redesign
in this file without changing the firmware too:

  * No rev or shift display. The wheel already carries a rev bar in hardware,
    and the rim earns its place by showing what the wheel and the 7" screen
    cannot.
  * No gear takeover. A full-panel redraw at every shift is six flushes
    through a partial buffer, and at one shift a second it reads as a fault.
    The digit flashes amber in place instead.
  * No flag takeover. A flag flies for minutes, so a full-panel flag blanks
    speed and gear for the whole period — exactly when you are being asked to
    drive carefully past an incident. The cockpit screen already frames its
    edge in the flag colour.
  * No printed speed scale. At 3 and 9 o'clock an upright numeral's width
    runs radially, across a 17 px band, so "300" needs 21 px of a 17 px ring
    at any legible size. Rotated text fixes it and costs half the device's
    frame rate. The ring fills with speed instead, so arc length is the
    peripheral read and the digit is the precise one.

    python3 tools/rim_preview.py                       # windowed, live
    python3 tools/rim_preview.py --preset f1_26        # 2026: aero + boost
    python3 tools/rim_preview.py --still               # -> screenshots/
    python3 tools/rim_preview.py --states              # the five link states
    python3 tools/rim_preview.py --lap-menu            # the double-tap lap menu

    SPACE  pause      S  save png
"""
import argparse
import math
import os
import sys
import time
from dataclasses import replace

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "src"))

import pygame                                        # noqa: E402

from dashboard.widgets import fonts                  # noqa: E402
from telemetry.mock import MockTelemetry             # noqa: E402

SIZE = 240
PX_PER_MM = SIZE / 32.5
# Two thresholds, both established on the real panel rather than from a rule
# of thumb. The first estimate was a single 22 px floor and it was wrong by
# about 3x — 8 px text turned out to be legible, just not glanceable.
GLANCEABLE_PX = 22   # read without thinking, mid-corner: speed, gear
REFERENCE_PX  = 12   # findable if you choose to look: captions, chip labels

BEZEL   = (18, 18, 20)
BLACK   = (0, 0, 0)
WHITE   = (255, 255, 255)
GREY    = (122, 126, 132)
DIM     = (40, 42, 47)
BLUE    = (0, 148, 255)
GREEN   = (0, 220, 70)
AMBER   = (255, 176, 0)
RED     = (255, 42, 42)
CYAN    = (0, 214, 230)
MAGENTA = (232, 62, 200)
CHIP_ARMED = (150, 104, 0)   # amber, dimmed: armed but not taken
AMBER_HI   = (255, 176, 0)   # shift flash
SPEED_FULL_KMH = 360         # what a full ring means
CHIP_OFF   = (30, 32, 36)
# Small type gets LIGHTER, not dimmer. A caption at 10-12 px has a tenth of
# the ink of the figure it labels, so carrying it at the same grey makes it
# vanish — and DIM (the unlit-ring colour) as a text colour is very nearly
# black on black. Labels use this; only ring tracks and dead chips use DIM.
LABEL      = (178, 182, 188)

# Ring geometry, in degrees clockwise from 12 o'clock. The gap is at the
# bottom: it is where the mode chips live, so the ring stops short of it
# rather than the chips being laid over a ring that runs behind them.
# The gap is 85 deg, not the 60 it looks like in the mockup: the chips have
# to sit inside it, and at 60 the top corner of a 48 px chip fouled the brake
# arc. Sized from the chip rather than by eye, so the two cannot disagree.
RING_A0, RING_A1 = 222.5, 497.5          # 275 deg of scale, 85 deg gap
# Throttle gets more arc than brake, as drawn: you modulate the throttle over
# a much longer stretch of a lap than you modulate the brake.
THR_SWEEP, BRK_SWEEP = 165.0, 105.0

_FONT_CACHE = {}


def _font(role, px):
    key = (role, max(5, int(round(px))))
    if key not in _FONT_CACHE:
        loader = fonts.load_display if role == "display" else fonts.load_ui
        _FONT_CACHE[key] = loader(key[1])
    return _FONT_CACHE[key]


# ------------------------------------------------------------------- canvas

class Canvas:
    """Draws in 240-space onto a supersampled surface, then scales down.

    Keeping every coordinate in real panel pixels means the numbers here are
    the numbers the LVGL port will use; the supersampling is invisible to the
    layout code.
    """

    def __init__(self, ss=4):
        self.ss = ss
        self.n = SIZE * ss
        self.surf = pygame.Surface((self.n, self.n))
        self.c = self.n / 2
        self.reset()

    def reset(self, disc=BLACK):
        # The bezel behind the glass. Drawing the disc here rather than
        # masking later means the rim is anti-aliased by the downscale and
        # needs no alpha handling, which also keeps --still working headless.
        self.surf.fill(BEZEL)
        pygame.draw.circle(self.surf, disc, (int(self.c), int(self.c)), self.n // 2)

    def _pt(self, r, deg):
        a = math.radians(deg - 90.0)
        return (self.c + r * self.ss * math.cos(a), self.c + r * self.ss * math.sin(a))

    def ring(self, r_out, r_in, a0, a1, colour):
        """Filled annular sector, a0 -> a1 clockwise."""
        if a1 - a0 < 0.05 or r_out <= r_in:
            return
        steps = max(3, int(abs(a1 - a0) / 1.5) + 2)
        pts = [self._pt(r_out, a0 + (a1 - a0) * i / steps) for i in range(steps + 1)]
        pts += [self._pt(r_in, a0 + (a1 - a0) * i / steps) for i in range(steps, -1, -1)]
        pygame.draw.polygon(self.surf, colour,
                            [(int(round(x)), int(round(y))) for x, y in pts])

    def text(self, s, role, size, colour, x, y):
        img = _font(role, size * self.ss).render(str(s), True, colour)
        self.surf.blit(img, img.get_rect(center=(int(x * self.ss), int(y * self.ss))))

    def arc_text(self, s, size, colour, r, deg):
        """Text set along the arc, rotated per character to follow the curve."""
        f = _font("ui", size * self.ss)
        widths = [f.size(ch)[0] for ch in s]
        a = deg - math.degrees(sum(widths) / (r * self.ss)) / 2.0
        for ch, w in zip(s, widths):
            step = math.degrees(w / (r * self.ss))
            mid = a + step / 2.0
            img = pygame.transform.rotozoom(f.render(ch, True, colour), -mid, 1.0)
            self.surf.blit(img, img.get_rect(center=self._pt(r, mid)))
            a += step

    def rule(self, cx, cy, w, h, colour):
        r = pygame.Rect(0, 0, max(1, int(w * self.ss)), int(h * self.ss))
        r.center = (int(cx * self.ss), int(cy * self.ss))
        pygame.draw.rect(self.surf, colour, r, border_radius=max(1, self.ss // 2))

    def chip(self, cx, cy, w, h, label, fill, fg, outline=None):
        r = pygame.Rect(0, 0, int(w * self.ss), int(h * self.ss))
        r.center = (int(cx * self.ss), int(cy * self.ss))
        pygame.draw.rect(self.surf, fill, r, border_radius=int(4 * self.ss))
        if outline:
            pygame.draw.rect(self.surf, outline, r, max(1, int(1.5 * self.ss)),
                             border_radius=int(4 * self.ss))
        self.text(label, "ui", h * 0.62, fg, cx, cy)

    def finish(self):
        """Downscale to the true panel resolution. depth=24 deliberately —
        32-bit offscreen surfaces carry garbage alpha that corrupts PNG saves."""
        # Put the bezel back over anything that overflowed the glass. The
        # panel is physically round, so the device simply has nowhere to
        # show it; here it would paint over the bezel and read as a design
        # that spills off the screen. The splash mark is 167 px tall on a
        # 240 px panel and does overflow — on the device, invisibly.
        r = self.n // 2
        pygame.draw.circle(self.surf, BEZEL, (int(self.c), int(self.c)),
                           self.n, self.n - r)
        out = pygame.Surface((SIZE, SIZE), depth=24)
        out.blit(pygame.transform.smoothscale(self.surf, (SIZE, SIZE)), (0, 0))
        return out


# -------------------------------------------------------------- the layouts

def tyre_colour(c):
    """Same thresholds as the cockpit screen's TyreWidget: cold is something
    to act on, hot is a warning, and most of a lap is neither."""
    if not c:        return DIM
    if c < 80:       return BLUE
    if c > 110:      return RED
    if c > 100:      return AMBER_HI
    return WHITE


def draw_footer(cv, d, dy=86):
    """Gear and speed at the foot of every page that is not MAIN — a page you
    cannot stay on is a page you will not use.

    Two numbers with nothing between them read as one number with a gap, so
    a hairline divides them, and speed is larger than gear to keep the same
    hierarchy MAIN establishes rather than inventing a second one.
    """
    c = SIZE / 2
    cv.text(d.gear, "display", 28, GREY, c - 48, c + dy)
    cv.rule(c - 26, c + dy, 2, 24, DIM)
    cv.text(int(d.speed), "display", 36, WHITE, c + 16, c + dy)


def draw_tyres(cv, d):
    """Laid out where the tyres are, not as a list — the reading IS the
    position, and a 2x2 table makes you decode which corner is which."""
    cv.reset()
    c = SIZE / 2
    cv.text("TYRES", "ui", 12, GREY, c, c - 96)
    temps = (tuple(d.tyre_temp or ()) + (0, 0, 0, 0))[:4]
    for i, (dx, dy) in enumerate(((-46, -44), (46, -44), (-46, 44), (46, 44))):
        cv.text(int(temps[i]), "display", 36, tyre_colour(int(temps[i])), c + dx, c + dy)
    letter = {"soft": "S", "medium": "M", "hard": "H",
              "inter": "I", "wet": "W"}.get(str(d.tyre_compound).lower(), "-")
    cv.text(letter, "display", 28, AMBER_HI, c, c)
    draw_footer(cv, d)


def draw_lap(cv, d):
    """Delta leads: it is the one number you act on every corner. Five rows
    on a 32 mm circle is the practical limit, so the race line gives up size
    to make room for the footer rather than the delta giving up anything."""
    cv.reset()
    c = SIZE / 2
    ms = int(d.delta * 1000)
    cv.text("DELTA", "ui", 12, GREY, c, c - 72)
    colour = GREEN if ms < -20 else (RED if ms > 20 else WHITE)
    cv.text(f"{'-' if ms < 0 else '+'}{abs(ms) // 1000}.{abs(ms) % 1000 // 10:02d}",
            "display", 48, colour, c, c - 38)
    lap = d.last_lap
    cv.text("--:--" if not lap else
            f"{int(lap // 60)}:{int(lap % 60):02d}.{int(lap * 100) % 100:02d}",
            "display", 20, WHITE, c, c + 2)
    cv.text(f"LAP {d.lap_number}   P{d.position}/{d.total_cars}"
            if d.position and d.total_cars else f"LAP {d.lap_number}",
            "display", 14, GREY, c, c + 32)
    draw_footer(cv, d, dy=76)


_LOGO = {}


def logo_surface(height):
    """The real brand mark, in the firmware's own lockup.

    Two mistakes have been made here, and the second is the instructive
    one. First the preview drew the word "SHFONIC" as a stand-in, which
    made the status screens look far worse here than on the glass. Then it
    loaded the artwork — but the **horizontal** header lockup, where the
    firmware compiles in a *stacked* one (roundel over wordmark, 185x167,
    built by the rim repo's `tools/make_logo.py`). A mirror that draws a
    4:1 mark where the device draws a 1.1:1 one cannot answer the question
    this tool exists for: it said the hold ring cleared the logo when on
    the device it came within 0.8 px of it.

    So this composes the same lockup from the same crops `make_logo.py`
    uses, and the screens below place it at the firmware's own sizes.
    """
    if height not in _LOGO:
        path = os.path.join(_ROOT, "src", "dashboard", "images",
                            "logo-dark-header.png")
        hdr = pygame.image.load(path)
        # Ink bounds measured in the rim repo's tools/make_logo.py.
        ROUNDEL, WORD = (22, 16, 128, 126), (173, 16, 376, 126)

        def fit(src, maxw, maxh):
            iw, ih = src.get_size()
            k = min(maxw / iw, maxh / ih)
            return pygame.transform.smoothscale(
                src, (max(1, int(iw * k)), max(1, int(ih * k))))

        surf = pygame.Surface((240, 240), depth=24)
        surf.fill((0, 0, 0))
        a = fit(hdr.subsurface(pygame.Rect(*ROUNDEL)).copy(), 104, 104)
        surf.blit(a, a.get_rect(center=(120, 78)))
        w = fit(hdr.subsurface(pygame.Rect(*WORD)).copy(), 186, 62)
        surf.blit(w, w.get_rect(center=(120, 166)))
        crop = surf.subsurface(surf.get_bounding_rect()).copy()
        k = height / crop.get_height()
        _LOGO[height] = pygame.transform.smoothscale(
            crop, (max(1, int(crop.get_width() * k)), height))
    return _LOGO[height]


# The firmware's own figures, so the two cannot drift apart silently:
# face.cpp draws the 167 px mark at dy 0 / -22 / -36 as lines appear under
# it, and the card's at 135/256 scale (88 px) at dy -58.
LOGO_SPLASH_PX = 167
LOGO_CARD_PX   = 88


def draw_stint(cv, d, caption):
    """The stopped-car screen, shared by IN THE GARAGE and PAUSED.

    One layout for both because they are one question: the car is not
    moving, so what has this stint produced and what is on it?

    **Only numbers that survive being stopped.** Two were tried and cut:

    `delta` is a live reading against a lap you are not currently driving.

    `last_lap` is worse, and less obviously so. The usual way to end up
    stopped is to have just driven an IN-LAP — you lifted, took the pit
    entry and came to a stop, and the game logged that as your last lap. It
    is several seconds off your pace and it is the first thing the eye
    lands on. Presenting it as "LAST" offers your slowest lap of the stint
    as your most recent form.

    So best leads alone, with the two facts that cannot lie when the car is
    still: how many laps are banked, and what is on the car.
    """
    cv.reset()
    c = SIZE / 2

    # In the garage the session clock takes the caption's place: it is the
    # number you keep checking, and "IN THE GARAGE" is the one thing you
    # already know. PAUSED keeps its word. Mirrors faceStint.
    left = int(getattr(d, "session_time_remaining", 0) or 0)
    if left and caption == "IN THE GARAGE":
        clock = (f"{left // 3600}:{left // 60 % 60:02d}:{left % 60:02d}"
                 if left >= 3600 else f"{left // 60}:{left % 60:02d}")
        cv.text(f"{clock} LEFT", "display", 20, AMBER_HI, c, c - 88)
    else:
        cv.text(caption, "ui", 12, AMBER_HI, c, c - 92)
    cv.text("SESSION BEST", "ui", 12, LABEL, c, c - 60)
    best = d.best_lap
    cv.text("--:--" if not best else
            f"{int(best // 60)}:{int(best % 60):02d}.{int(best * 100) % 100:02d}",
            "display", 40, MAGENTA, c, c - 26)

    # Theoretical sits under best because it only means anything beside it:
    # alone it is a lap nobody drove, and the pair is the reading — what the
    # stint produced, and what is still on the table.
    theo = getattr(d, "_theoretical", 0.0)
    if theo:
        cv.text("THEORETICAL", "ui", 12, LABEL, c - 38, c + 18)
        cv.text(f"{int(theo // 60)}:{int(theo % 60):02d}.{int(theo * 100) % 100:02d}",
                "display", 19, WHITE, c + 42, c + 18)

    cv.rule(c, c + 40, 132, 2, DIM)

    laps = d.lap_number
    compound = {"soft": "SOFT", "medium": "MEDIUM", "hard": "HARD",
                "inter": "INTER", "wet": "WET"}.get(
                    str(d.tyre_compound).lower(), "--")
    cv.text(f"{laps} LAP{'' if laps == 1 else 'S'}", "ui", 15, WHITE, c - 42, c + 64)
    cv.rule(c, c + 64, 2, 18, DIM)
    cv.text(compound, "ui", 15, AMBER_HI, c + 44, c + 64)

    # Position only when the game reports one — it is a race reading, and a
    # blank "P0/0" in a hotlap would be worse than the space it fills.
    if d.position and d.total_cars:
        cv.text(f"P{d.position} / {d.total_cars}", "ui", 13, LABEL, c, c + 90)


def draw_status(cv, d, caption, colour=AMBER_HI, sub=""):
    """The two states with no car data behind them: no link, and a hub that
    is talking while the game is not.

    The real brand mark, not a word standing in for it — and a sub-line when
    the Pi can say something concrete, which for "waiting" means naming the
    game it is waiting for. Without that the caption is the whole screen,
    and a screen that only restates its own title has not earned the glass.
    """
    cv.reset()
    c, k = SIZE / 2, cv.ss
    # The mark lifts as lines appear beneath it so the group stays optically
    # centred, rather than sitting dead centre with text hung off the glass.
    dy = -36 if sub else (-22 if caption else 0)
    logo = logo_surface(LOGO_SPLASH_PX)
    big = pygame.transform.smoothscale(
        logo, (logo.get_width() * k, logo.get_height() * k))
    cv.surf.blit(big, big.get_rect(center=(int(c * k), int((c + dy) * k))))
    if caption:
        cv.text(caption, "ui", 14, colour, c, c + (56 if sub else 70))
    if sub:
        cv.text(sub, "display", 20, WHITE, c, c + 100)


# The lap menu, mirroring faceLapMenu / buildLapMenu in face.cpp: three bands
# stacked down the face, centres and heights in panel pixels from the middle,
# with a DEAD band (20 px, ~2.7 mm) between each where a tap does nothing —
# the two INVALIDATE buttons name different laps. This sheet found the first
# layout's zones touching (8 px apart, 4 px of slop each side).
LAP_MENU_Y = (-58, 6, 65)
LAP_MENU_H = (44, 44, 34)
LAP_MENU_W = (172, 172, 130)
LAP_MENU_HIT_SLOP = 0        # faceLapMenuHit: the button and nothing more


def draw_lap_menu(cv, state, lap_a, lap_b=None, zones=False):
    """The double-tap lap menu: CHOOSING offers INVALIDATE LAP a, INVALIDATE
    LAP b (only when there is a last lap to offer) and CANCEL; DONE confirms
    LAP a INVALIDATED with TAP TO UNDO anywhere.

    The bands are chosen on the device by HEIGHT alone — up and down were
    verified on the rig, left and right were not — so `zones` outlines the
    full-width strip each one answers to, which is what a gloved thumb
    actually has to hit."""
    cv.reset()
    c, k = SIZE / 2, cv.ss
    if state == "done":
        cv.text(f"LAP {lap_a}", "ui", 20, AMBER_HI, c, c - 14 - 12)
        cv.text("INVALIDATED", "ui", 20, AMBER_HI, c, c - 14 + 12)
        cv.text("TAP TO UNDO", "ui", 14, LABEL, c, c + 44)
        return
    labels = (f"INVALIDATE LAP {lap_a}",
              f"INVALIDATE LAP {lap_b}" if lap_b is not None else None,
              "CANCEL")
    for i, label in enumerate(labels):
        if label is None:
            continue
        cy, h, w = c + LAP_MENU_Y[i], LAP_MENU_H[i], LAP_MENU_W[i]
        if zones:
            band = pygame.Rect(0, int((cy - h / 2 - LAP_MENU_HIT_SLOP) * k),
                               int(SIZE * k), int((h + 2 * LAP_MENU_HIT_SLOP) * k))
            pygame.draw.rect(cv.surf, (36, 52, 70), band)
        r = pygame.Rect(0, 0, int(w * k), int(h * k))
        r.center = (int(c * k), int(cy * k))
        pygame.draw.rect(cv.surf, DIM, r, border_radius=int(10 * k))
        pygame.draw.rect(cv.surf, GREY if i == 2 else AMBER_HI, r, int(2 * k),
                         border_radius=int(10 * k))
        cv.text(label, "ui", 14, LABEL if i == 2 else WHITE, c, cy)


def draw_card(cv, name, prompt, colour, hold=0.0):
    """The hub's menu card: the game START would launch, and the prompt.

    Mirrors `buildCardPage` in the firmware — mark at -58, the game name at
    +6 in its own colour, the prompt in a pill at +60, and the hold ring at
    the rim. The colour is doing real work: it is the fastest way to know
    the wheel is about to start the thing you think it is, before you have
    read the name.
    """
    cv.reset()
    c, k = SIZE / 2, cv.ss
    logo = logo_surface(LOGO_CARD_PX)
    big = pygame.transform.smoothscale(
        logo, (logo.get_width() * k, logo.get_height() * k))
    cv.surf.blit(big, big.get_rect(center=(int(c * k), int((c - 58) * k))))
    if hold > 0:
        # At the very rim: in peripheral vision while the eye is on the game
        # name, and clear of the three things stacked down the middle. The
        # clearance is only 10 px, so this is drawn here at the firmware's
        # own radius rather than a convenient one.
        r, w = 115 * k, 7 * k
        box = pygame.Rect(int(c * k - r), int(c * k - r), int(r * 2), int(r * 2))
        pygame.draw.arc(cv.surf, DIM, box, 0, math.tau, int(w))
        pygame.draw.arc(cv.surf, AMBER_HI, box,
                        math.pi / 2 - math.tau * min(1.0, hold), math.pi / 2,
                        int(w))
    cv.text(name, "display", 28, colour, c, c + 6)
    if prompt:
        # The pill is drawn whatever the prompt says, but withdrawn with it:
        # a BUSY card has no prompt because a prompt that does nothing for
        # thirty seconds is worse than no prompt.
        pill = pygame.Rect(int((c - 75) * k), int((c + 45) * k), 150 * k, 30 * k)
        pygame.draw.rect(cv.surf, DIM, pill, border_radius=6 * k)
        cv.text(prompt, "ui", 14, WHITE, c, c + 60)


# Car classes the rim knows by name. Everything else — Forza, Project CARS,
# GT7, the road-car archetypes — is "generic", which is not a fallback so
# much as the honest answer: those cars have no DRS, no ERS and no hybrid
# to deploy. Mirrors `_CAR_BY_CLASS` in core/rim_link.py.
_F1_CLASSES = ("formula1", "formula1_2017", "formula1_classic")


# Flag colours, taken from the cockpit screen's _EDGE_COLOURS so the two
# displays in the same car cannot disagree about what a colour means. SC and
# VSC are amber like a yellow, because they are a yellow with an instruction
# attached — the word belongs on the 7" screen, which has room for it.
FLAG_COLOURS = {"yellow": AMBER_HI, "sc": AMBER_HI, "vsc": AMBER_HI,
                "red": RED, "green": GREEN, "blue": BLUE, "chequered": WHITE}

# The ones that pulse. A pulse costs attention, so it is spent only on the
# flags that demand something of you right now. Mirrors _PULSE_FLAGS.
FLAG_PULSE = {"yellow", "red", "sc", "vsc"}


def draw_flag_arcs(cv, key, phase=1.0, ending=False):
    """The flag, either side of the centre stack, in its own colour.

    Deliberately not a full-screen takeover: a flag flies for minutes, and
    blanking speed and gear for all of it is worst exactly when you are
    being asked to drive carefully past an incident. These sit in the dead
    space inside the pedal arcs, where nothing is drawn anyway — the same
    argument as the cockpit screen framing its edge rather than covering
    itself.

    Concentric, because the obvious shape does not fit. A straight bar is a
    rectangle inside a circle, so at its top and bottom the pedal arc has
    curved inward to meet it; the clearance can only be bought by
    shortening it to about 68 px, which costs most of its presence. An arc
    cannot collide at any length.
    """
    colour = FLAG_COLOURS.get(key)
    if not colour:
        return
    if ending and key in ("sc", "vsc"):
        # "SC in this lap" / "VSC ending": the pulse alternates amber with
        # green instead of dim amber. Mirrors faceUpdate in the firmware.
        colour = AMBER_HI if phase >= 0.5 else GREEN
    elif key in FLAG_PULSE:
        # Never blinks fully dark: a gap reads as a fault, not a flag.
        colour = tuple(int(c * (0.55 + 0.45 * phase)) for c in colour)
    # The pedal band is r79-r90. An lv_arc is drawn INSET from its bounding
    # box, so makeArc(180, 11) is r79-r90 and not the r84-r95 a centreline
    # reading suggests — getting that wrong put two earlier attempts
    # straight through the throttle arc. The dark surround reaches r76,
    # leaving three pixels of black, and separates a yellow from the amber
    # ERS ring further out.
    for mid in (90, 270):
        cv.ring(76, 58, mid - 44, mid + 44, BLACK)
        cv.ring(73, 61, mid - 40, mid + 40, colour)


def mode_chips(d):
    """The bottom chips, by car. The differences are not cosmetic: the 2026
    regulations deleted DRS, so a 2026 car showing a DRS chip would be
    showing a system it does not have — and a Forza car showing either
    would be inventing two.

    The generic branch is the one this file got wrong: it fell through to
    the F1 pair for any class it did not recognise, so the preview drew DRS
    and ERS chips on a Forza car that the firmware correctly leaves blank.
    """
    if d.car_class not in _F1_CLASSES + ("formula1_2026", "f2"):
        return []
    if d.car_class == "formula1_2026":
        return [("S MODE", d.active_aero_mode == "straight", d.active_aero_available),
                ("BOOST", d.boost_active, d.boost_available)]
    if d.car_class == "f2":
        return [("DRS", d.drs_active, d.drs_available)]      # no hybrid to deploy
    mode = ("ERS", "MED", "HOT", "O/T")[max(0, min(3, d.ers_deploy_mode))]
    return [("DRS", d.drs_active, d.drs_available),
            (mode, d.ers_deploy_mode >= 2, d.ers_deploy_mode >= 1)]


def draw_face(cv, d, shift_flash=False):
    """The face: speed ring, input arcs, centre stack, mode chips."""
    cv.reset()
    c = SIZE / 2

    # Outer ring is REVS, as a fraction of the limit.
    #
    # It carried speed first, on the argument that the wheel already has a
    # rev bar in hardware. The argument was sound and the result was not: a
    # filling outer ring on a round gauge simply reads as a tachometer, and
    # fighting that convention costs more than the duplication does.
    #
    # rpm/max_rpm rather than the game's shift-light percentage, because
    # this ring sits around a printed rpm figure and has to agree with it.
    #
    # On a pit approach it becomes speed as a fraction of the pit limit —
    # full and red while still too fast, green once under — and the speed
    # and rpm line follow. Mirrors faceUpdate's pit block in the firmware.
    pit = getattr(d, "_pit", 0)
    limit = int(getattr(d, "pit_speed_limit", 0) or 0) if pit else 0
    over = bool(limit) and d.speed > limit
    pit_col = RED if over else GREEN
    if limit:
        rev, ring_col = min(1.0, d.speed / limit), pit_col
    else:
        rev, ring_col = ((d.rpm / d.max_rpm) if d.max_rpm else 0.0), BLUE
    cv.ring(118, 107, RING_A0, RING_A1, DIM)
    cv.ring(118, 107, RING_A0, RING_A0 + (RING_A1 - RING_A0) * min(1.0, max(0.0, rev)), ring_col)

    # ERS battery, amber because that is what the cockpit screen's ERS widget
    # uses for charge — two displays in the same car must not disagree about
    # what a colour means. F2 is a spec series with no hybrid, so the ring is
    # absent rather than empty: an empty ring would read as a flat battery.
    #
    # All three rings are the same width: r79-r118 takes exactly 3 x 11 px
    # of ring plus 2 x 3 px of gap.
    #
    # Equal width is not equal presence, which is why this does not flatten
    # the hierarchy. Each ring sits at a larger radius than the one inside
    # it, so at the same width it covers more area and subtends a longer
    # arc — the speed ring still dominates without being drawn thicker, and
    # giving it extra pixels was paying twice for the same emphasis.
    # The middle ring is charge on a hybrid and fuel on everything else:
    # one slot, two meanings, which is safe because a car has one or the
    # other and never both. Amber for both — the cockpit's own fuel bar is
    # amber, and two displays disagreeing about a colour is worse than
    # either choice. Mirrors the firmware's updateMain.
    hybrid = d.car_class in ("formula1", "formula1_2026")
    cap = getattr(d, "fuel_capacity", 0.0) or 0.0
    mid = (d.ers_stored_energy if hybrid
           else ((d.fuel_remaining or 0.0) / cap if cap > 0 else None))
    if mid is not None:
        cv.ring(104, 93, RING_A0, RING_A1, DIM)
        cv.ring(104, 93, RING_A0,
                RING_A0 + (RING_A1 - RING_A0) * max(0.0, min(1.0, mid)),
                AMBER_HI)

    # Throttle sweeps up the left from the gap, brake up the right.
    cv.ring(90, 79, RING_A0, RING_A0 + THR_SWEEP, DIM)
    cv.ring(90, 79, RING_A1 - BRK_SWEEP, RING_A1, DIM)
    cv.ring(90, 79, RING_A0, RING_A0 + THR_SWEEP * d.throttle, GREEN)
    cv.ring(90, 79, RING_A1 - BRK_SWEEP * d.brake, RING_A1, RED)

    cv.text(d.gear, "display", 36, AMBER_HI if shift_flash else WHITE, c, c - 50)
    cv.text("GEAR", "ui", 12, GREY, c, c - 26)
    cv.text(int(d.speed), "display", 48, pit_col if limit else WHITE, c, c + 8)
    cv.text("KMH", "ui", 12, GREY, c, c + 36)
    # Under a safety car the rpm line carries the SC delta, green within it
    # and red too fast — not a takeover, since speed and gear still matter.
    # The pit readout outranks it. Mirrors faceUpdate's SC block.
    sc = (not pit and getattr(d, "safety_car", "") in ("sc", "vsc")
          and getattr(d, "safety_car_phase", "") != "formation")
    if pit:
        cv.text(f"LIMIT {limit}" if limit else "PIT", "display", 20, GREY, c, c + 60)
    elif sc:
        delta = getattr(d, "safety_car_delta", None)
        if delta is None:
            cv.text(d.safety_car.upper(), "display", 20, AMBER_HI, c, c + 60)
        else:
            ds = round(delta * 10)
            cv.text(f"{'-' if ds < 0 else '+'}{abs(ds) // 10}.{abs(ds) % 10}",
                    "display", 20, GREEN if ds >= 0 else RED, c, c + 60)
    else:
        cv.text(int(d.rpm) // 100 * 100, "display", 20, GREY, c, c + 60)

    # Three states by fill brightness, never by outline weight: a 1.5 px
    # border is 0.2 mm on this glass and simply disappears.
    draw_flag_arcs(cv, getattr(d, "_flag_key", ""),
                   getattr(d, "_flag_phase", 1.0),
                   getattr(d, "safety_car_phase", "") == "ending")
    chips = mode_chips(d)
    if (d.pit_limiter or pit) and chips:
        chips = [("PIT", d.pit_limiter, True)] + ([] if len(chips) == 1 else [("", False, False)])
    for i, (label, on, avail) in enumerate(chips):
        x = c + (0 if len(chips) == 1 else (-27 if i == 0 else 27))
        fill = BLUE if on else (CHIP_ARMED if avail else CHIP_OFF)
        cv.chip(x, c + 86, 48, 20, label, fill, WHITE if (on or avail) else GREY)


# -------------------------------------------------------------- composition

class Rim:
    """Renders the face, and tracks the shift so the gear digit can flash."""

    GEAR_FLASH_S = 0.16

    def __init__(self, ss=4):
        self.cv = Canvas(ss)
        self._gear = None
        self._shift_at = -99.0

    def render(self, d, now, flash=None, page="main", **kw):
        if page == "tyres":
            draw_tyres(self.cv, d)
            return self.cv.finish()
        if page == "lap":
            draw_lap(self.cv, d)
            return self.cv.finish()
        if page == "stint":
            draw_stint(self.cv, d, kw.get("caption", "PAUSED"))
            return self.cv.finish()
        if page == "status":
            draw_status(self.cv, d, kw.get("caption", ""),
                        kw.get("colour", AMBER_HI), kw.get("sub", ""))
            return self.cv.finish()
        if page == "lap_menu":
            draw_lap_menu(self.cv, kw.get("state", "choose"), kw.get("lap_a", 8),
                          kw.get("lap_b"), kw.get("zones", False))
            return self.cv.finish()
        if page == "card":
            draw_card(self.cv, kw.get("name", ""), kw.get("prompt", ""),
                      kw.get("colour", AMBER_HI), kw.get("hold", 0.0))
            return self.cv.finish()
        if flash is None:
            if self._gear is not None and d.gear != self._gear:
                self._shift_at = now
            self._gear = d.gear
            flash = now - self._shift_at < self.GEAR_FLASH_S
        draw_face(self.cv, d, shift_flash=flash)
        return self.cv.finish()


def _states(d):
    """One cell per page, plus the two car variants the chips differ on."""
    f1 = dict(car_class="formula1", drs_available=True, ers_deploy_mode=1,
              ers_stored_energy=0.72)
    return [
        ("MAIN — F1", replace(d, **f1), False, "main"),
        ("TYRES  (tap to peek)", replace(d, tyre_temp=(78, 96, 104, 113),
                                         tyre_compound="Soft"), False, "tyres"),
        ("LAP  (swipe)", replace(d, delta=-0.34, last_lap=81.45, lap_number=12,
                                 position=3, total_cars=20), False, "lap"),
        ("MAIN — FORZA / PC2 (fuel, no chips)",
         replace(d, car_class="fm", ers_stored_energy=0.0,
                 fuel_remaining=38.0, fuel_capacity=60.0), False, "main"),
        ("MAIN — F1 2026", replace(d, car_class="formula1_2026",
                                   active_aero_mode="straight",
                                   active_aero_available=True,
                                   boost_available=True, boost_active=True,
                                   ers_stored_energy=0.88), False, "main"),
    ]


def _state_cells(d, game, card):
    """The five things the rim can be doing, as the hub drives them.

    Not a second set of screens but the same four renderers under the five
    `status` values, so the sheet shows what a driver actually meets:
    nothing plugged in, a hub with no game data, a car in the box, a car
    paused, and a hub offering to start one.
    """
    stint = replace(d, best_lap=81.233, lap_number=6, tyre_compound="Soft",
                    position=0, total_cars=0, session_time_remaining=0)
    stint._theoretical = 80.918
    clocked = replace(stint, session_time_remaining=412)
    clocked._theoretical = stint._theoretical
    return [
        ("NO LINK TO HUB", d, "status",
         dict(caption="NO LINK TO HUB", colour=RED)),
        ("WAITING FOR DATA", d, "status",
         dict(caption="WAITING FOR DATA", sub=game)),
        ("IN THE GARAGE — no clock", stint, "stint",
         dict(caption="IN THE GARAGE")),
        ("IN THE GARAGE — session clock", clocked, "stint",
         dict(caption="IN THE GARAGE")),
        ("PAUSED", stint, "stint", dict(caption="PAUSED")),
        ("MENU — the card", d, "card",
         dict(name=card, prompt="HOLD TO START", colour=RED)),
        ("HOLDING TO START", d, "card",
         dict(name=card, prompt="HOLD TO START", colour=RED, hold=0.62)),
    ]


def _flag_cells(d):
    """The flag states, on the F1 face where flags actually occur."""
    base = dict(car_class="formula1", drs_available=True, ers_deploy_mode=1,
                ers_stored_energy=0.72)
    out = []
    for label, key, phase in (("NO FLAG", "", 1.0),
                              ("YELLOW", "yellow", 1.0),
                              ("YELLOW — pulse low", "yellow", 0.0),
                              ("SAFETY CAR (amber, as a yellow is)", "sc", 1.0),
                              ("SC — within the delta", "sc+", 1.0),
                              ("VSC — too fast", "vsc-", 1.0),
                              ("SC IN THIS LAP — amber/green", "sc_end", 0.0),
                              ("RED", "red", 1.0),
                              ("GREEN — waved, 5s then gone", "green", 1.0)):
        cell = replace(d, **base)
        sc_cells = {"sc+": ("sc", 1.3, "deployed"),
                    "vsc-": ("vsc", -0.6, "deployed"),
                    "sc_end": ("sc", 0.8, "ending")}
        if key in sc_cells:
            key, delta, sc_phase = sc_cells[key]
            cell = replace(cell, safety_car=key, safety_car_delta=delta,
                           safety_car_phase=sc_phase)
        cell._flag_key, cell._flag_phase = key, phase
        out.append((label, cell, "main", {}))
    return out


def _pit_cells(d):
    """The pit face, over a braking approach and into the lane."""
    base = dict(car_class="formula1", drs_available=False, ers_deploy_mode=1,
                ers_stored_energy=0.72, throttle=0.0, gear="3",
                pit_speed_limit=60.0)
    out = []
    for label, pit, speed, brake, limiter, limit in (
            ("APPROACH — still too fast", 1, 142.0, 0.8, False, 60.0),
            ("APPROACH — under, limiter not on", 1, 58.0, 0.1, False, 60.0),
            ("PIT LANE — limiter on", 2, 59.0, 0.0, True, 60.0),
            ("LIMIT NOT REPORTED", 1, 92.0, 0.5, False, 0.0)):
        cell = replace(d, **dict(base, speed=speed, brake=brake,
                                 pit_limiter=limiter, pit_speed_limit=limit))
        cell._pit = pit
        out.append((label, cell, "main", {}))
    return out


def _lap_menu_cells(d):
    """The lap menu's three faces, plus the strips the taps answer to."""
    return [
        ("CHOOSING — this lap or the last", d, "lap_menu",
         dict(state="choose", lap_a=8, lap_b=7)),
        ("CHOOSING — first lap, no last lap", d, "lap_menu",
         dict(state="choose", lap_a=1, lap_b=None)),
        ("DONE — tap anywhere to undo", d, "lap_menu",
         dict(state="done", lap_a=7)),
        ("TAP ZONES — height only, dead between", d, "lap_menu",
         dict(state="choose", lap_a=8, lap_b=7, zones=True)),
    ]


def compose_lap_menu(rim, data, ui):
    return _sheet(rim, ui, _lap_menu_cells(data), "rim lap menu — ACTUAL SIZE")


def compose_pit(rim, data, ui):
    return _sheet(rim, ui, _pit_cells(data), "rim pit entry — ACTUAL SIZE")


def compose_flags(rim, data, ui):
    return _sheet(rim, ui, _flag_cells(data), "rim flags — ACTUAL SIZE")


def compose_states(rim, data, ui, game, card):
    """A contact sheet of the five states, at true size beside their names."""
    return _sheet(rim, ui, _state_cells(data, game, card),
                  "rim states — ACTUAL SIZE, 32.5 mm across")


def _sheet(rim, ui, cells, title):
    pad, gap = 24, 30
    cols = 3
    rows = (len(cells) + cols - 1) // cols
    w = pad * 2 + cols * SIZE + (cols - 1) * gap
    h = pad + 28 + rows * (SIZE + 34)
    frame = pygame.Surface((w, h), depth=24)
    frame.fill((16, 17, 19))
    frame.blit(ui["h1"].render(title, True, WHITE), (pad, pad))
    for i, (label, d, page, kw) in enumerate(cells):
        cx = pad + (i % cols) * (SIZE + gap)
        cy = pad + 28 + (i // cols) * (SIZE + 34)
        frame.blit(rim.render(d, 0.0, page=page, **kw), (cx, cy))
        pygame.draw.rect(frame, DIM,
                         pygame.Rect(cx - 1, cy - 1, SIZE + 2, SIZE + 2), 1)
        frame.blit(ui["sm"].render(label, True, GREY), (cx, cy + SIZE + 6))
    return frame


def compose(rim, data, ui, now):
    pad, gap, scale = 24, 28, 3
    big = SIZE * scale
    cells = _states(data)
    # Sized from the cell count rather than hard-coded at two-by-two: adding
    # the generic car as a fifth cell silently ran the grid off the bottom
    # of the sheet and through the notes.
    cols = 2
    rows = (len(cells) + cols - 1) // cols
    grid_w = SIZE * cols + 30 * (cols - 1)
    grid_h = (SIZE + 34) * rows
    w = pad + big + gap + grid_w + pad
    h = pad + 28 + max(big, grid_h + 40) + pad
    frame = pygame.Surface((w, h), depth=24)
    frame.fill((16, 17, 19))

    hero = rim.render(data, now)
    frame.blit(ui["h1"].render("rim face  —  magnified 3x (true pixels)",
                               True, WHITE), (pad, pad))
    frame.blit(pygame.transform.scale(hero, (big, big)), (pad, pad + 28))

    x0, y0 = pad + big + gap, pad + 28
    frame.blit(ui["h2"].render("ACTUAL SIZE — 32.5 mm", True, AMBER), (x0, y0 - 19))
    for i, (label, d, flash, pg) in enumerate(cells):
        cx = x0 + (i % cols) * (SIZE + 30)
        cy = y0 + (i // cols) * (SIZE + 34)
        frame.blit(rim.render(d, now, flash=flash, page=pg), (cx, cy))
        pygame.draw.rect(frame, DIM, pygame.Rect(cx - 1, cy - 1, SIZE + 2, SIZE + 2), 1)
        frame.blit(ui["sm"].render(label, True, GREY), (cx, cy + SIZE + 6))

    notes = [
        f"{PX_PER_MM:.1f} px/mm   glanceable 22px+, reference 12px+",
        f"speed {int(data.speed)}   rpm {data.rpm}   "
        f"thr {data.throttle:.0%}  brk {data.brake:.0%}  "
        f"ers {data.ers_stored_energy:.0%}",
    ]
    ny = y0 + grid_h + 4
    for line in notes:
        frame.blit(ui["sm"].render(line, True, GREY), (x0, ny))
        ny += 18
    rim.render(data, now)          # leave the live face as the cached state
    return frame


def _save(frame, name="rim_preview.png"):
    out = os.path.join(_ROOT, "screenshots", name)
    pygame.image.save(frame, out)
    return out


def _wait_for_representative(source, timeout=25.0):
    """Hold until the mock is actually driving — a still of a 7 km/h pit exit
    says nothing about whether the layout works at racing speed."""
    deadline = time.time() + timeout
    best = source.read()
    while time.time() < deadline:
        d = source.read()
        if d.speed > best.speed:
            best = d
        if d.speed > 200 and d.throttle > 0.5:
            return d
        time.sleep(0.05)
    return best


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preset", default="f1", help="mock preset (default: f1)")
    ap.add_argument("--still", action="store_true",
                    help="render one frame to screenshots/rim_preview.png and exit")
    ap.add_argument("--flags", action="store_true",
                    help="render the flag states to screenshots/rim_flags.png")
    ap.add_argument("--pit", action="store_true",
                    help="render the pit-entry face to screenshots/rim_pit.png")
    ap.add_argument("--lap-menu", action="store_true",
                    help="render the double-tap lap menu to screenshots/rim_lap_menu.png")
    ap.add_argument("--states", action="store_true",
                    help="render the five link states to screenshots/rim_states.png")
    ap.add_argument("--game", default="F1 2025",
                    help="game named under WAITING FOR DATA (--states)")
    ap.add_argument("--card", default="F1 25",
                    help="game on the menu card (--states)")
    ap.add_argument("--ss", type=int, default=4, help="supersample factor (default: 4)")
    args = ap.parse_args()

    if args.still or args.states or args.flags or args.pit or args.lap_menu:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

    pygame.init()
    pygame.font.init()

    source = MockTelemetry(preset=args.preset)
    source.connect()
    rim = Rim(ss=args.ss)
    ui = {"h1": fonts.load_ui(17), "h2": fonts.load_ui(12), "sm": fonts.load_ui(12)}

    if args.lap_menu:
        out = _save(compose_lap_menu(rim, source.read(), ui), "rim_lap_menu.png")
        source.disconnect(); pygame.quit(); print(f"wrote {out}"); return

    if args.pit:
        out = _save(compose_pit(rim, source.read(), ui), "rim_pit.png")
        source.disconnect(); pygame.quit(); print(f"wrote {out}"); return

    if args.flags:
        out = _save(compose_flags(rim, _wait_for_representative(source), ui),
                    "rim_flags.png")
        source.disconnect(); pygame.quit(); print(f"wrote {out}"); return

    if args.states:
        out = _save(compose_states(rim, source.read(), ui, args.game,
                                   args.card), "rim_states.png")
        source.disconnect()
        pygame.quit()
        print(f"wrote {out}")
        return

    if args.still:
        data = _wait_for_representative(source)
        out = _save(compose(rim, data, ui, 0.35))
        source.disconnect()
        pygame.quit()
        print(f"wrote {out}")
        return

    screen = pygame.display.set_mode(compose(rim, source.read(), ui, 0).get_size())
    pygame.display.set_caption("Shfonic rim display — 240x240 preview")
    clock = pygame.time.Clock()
    paused, frame_data, running = False, source.read(), True

    while running:
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                running = False
            elif ev.type == pygame.KEYDOWN:
                if ev.key in (pygame.K_ESCAPE, pygame.K_q):
                    running = False
                elif ev.key == pygame.K_SPACE:
                    paused = not paused
                elif ev.key == pygame.K_s:
                    print(f"wrote {_save(compose(rim, frame_data, ui, time.time()))}")

        if not paused:
            frame_data = source.read()
        screen.blit(compose(rim, frame_data, ui, time.time()), (0, 0))
        pygame.display.flip()
        clock.tick(30)

    source.disconnect()
    pygame.quit()


if __name__ == "__main__":
    main()
