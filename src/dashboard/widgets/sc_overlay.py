"""Safety car / VSC readout — the delta, big, while the field is neutralised.

Drawn full-screen by `DashboardManager` while the game reports a safety car or
VSC, in the same slot as the pit readout and for the same reason. The flag
edge's argument against a takeover is that a flag flies while the car is
*racing*, so blanking the instruments would hide them when they matter. Under
an SC or VSC nobody is racing: overtaking is forbidden, the gaps no longer
mean anything, and the one number that can earn a penalty is the delta. So
the delta is the headline, coloured green within it and red too fast, with
the word beside it — a word and a colour read faster than a sign.

The bottom band carries the one message a driver must not miss: the game's
"SC in this lap" / "VSC ending", i.e. racing is about to restart. It pulses
green, because the news is "get ready to race", not another restriction.

The amber flag edge still pulses round the outside (drawn by the manager
with its banner off), so the screen reads as a neutralisation from the corner
of the eye before any of the text is read.
"""

import pygame

from . import design_system as DS
from . import units
from .fonts import load_display, load_ui

_CAPTIONS = {"sc": "SAFETY CAR", "vsc": "VIRTUAL SAFETY CAR"}
_ENDING = {"sc": "SAFETY CAR IN THIS LAP", "vsc": "VSC ENDING"}

TOP_H = 64
FOOT_H = 72
SIDE_W = 236


def _font(kind: str, size: int):
    # fonts.py caches by (family, role, size), so this is a dict lookup.
    return (load_display if kind == "display" else load_ui)(size)


def sc_delta_reading(delta: float) -> tuple:
    """(value text, word, within) for an SC delta in seconds.

    Positive = slower than the delta = within it. The colour is decided on the
    *shown* tenth, so the screen never reads "-0.0" in green or "+0.0" in red.
    """
    shown = round(delta, 1)
    if shown == 0:
        shown = 0.0               # drop the sign of -0.0
    within = shown >= 0
    return f"{shown:+.1f}", ("IN DELTA" if within else "TOO FAST"), within


def _pulse(ticks_ms: int) -> bool:
    return (ticks_ms // 400) % 2 == 0


def _fit(surf: pygame.Surface, max_w: int) -> pygame.Surface:
    if surf.get_width() <= max_w:
        return surf
    scale = max_w / surf.get_width()
    return pygame.transform.smoothscale(
        surf, (int(surf.get_width() * scale), int(surf.get_height() * scale)))


def _cell(surface, rect, label, value, colour=None):
    pygame.draw.rect(surface, DS.PANEL, rect, border_radius=8)
    lt = _font("ui", 18).render(label, True, DS.TEXT3)
    surface.blit(lt, (rect.x + 14, rect.y + 8))
    vt = _fit(_font("display", 40).render(value, True, colour or DS.TEXT),
              rect.width - 28)
    surface.blit(vt, vt.get_rect(bottomright=(rect.right - 14, rect.bottom - 6)))


def race_cells(position: int, total_cars: int, lap: int, total_laps: int,
               gap_ahead: float, speed_kmh: float) -> list:
    """The side column: (label, value) pairs. Split out to test without pygame
    drawing. Unknowns read "--" rather than a confident zero."""
    pos = f"P{position}" if position else "--"
    if position and total_cars:
        pos += f"/{total_cars}"
    lap_txt = str(lap) if lap else "--"
    if lap and total_laps:
        lap_txt += f"/{total_laps}"
    if position == 1:
        gap = "LEADER"
    elif gap_ahead and gap_ahead > 0:
        gap = f"+{gap_ahead:.1f}"
    else:
        gap = "--"
    speed = f"{int(round(units.convert_speed(max(0.0, speed_kmh))))}"
    return [("POSITION", pos), ("LAP", lap_txt), ("GAP AHEAD", gap),
            (f"SPEED {units.speed_label().upper()}", speed)]


GEAR_W = 150


def draw_sc_overlay(surface: pygame.Surface, kind: str, delta, phase: str,
                    cells: list, ticks_ms: int = 0, gear: str = None) -> bool:
    """Draw the readout for an "sc"/"vsc" period. Returns whether it drew.

    `delta` is seconds to the SC delta (+ = within), or None when the game
    does not report one. `phase` is "deployed" or "ending". `gear` adds a
    gear panel left of the delta — you still change gear behind a safety
    car — and None leaves it out, for when the rim display is showing it.
    """
    caption = _CAPTIONS.get(kind)
    if not caption:
        return False

    w, h = surface.get_size()
    surface.fill(DS.BG)

    # ── Top band: what this is ───────────────────────────────────────────
    top = pygame.Rect(0, 0, w, TOP_H)
    pygame.draw.rect(surface, DS.AMBER, top)
    ct = _font("ui", 40).render(caption, True, DS.INK)
    surface.blit(ct, ct.get_rect(midleft=(24, top.centery)))
    nt = _font("ui", 24).render("NO OVERTAKING", True, DS.INK)
    surface.blit(nt, nt.get_rect(midright=(w - 24, top.centery)))

    # ── Bottom band: is it ending? ───────────────────────────────────────
    foot = pygame.Rect(0, h - FOOT_H, w, FOOT_H)
    if phase == "ending":
        label = _ENDING[kind]
        if _pulse(ticks_ms):
            bg, fg = DS.GREEN, DS.INK
        else:
            bg, fg = DS.PANEL, DS.GREEN
    else:
        label = "HOLD THE DELTA" if kind == "vsc" else "FOLLOW THE SAFETY CAR"
        bg, fg = DS.PANEL, DS.AMBER
    pygame.draw.rect(surface, bg, foot)
    ft = _font("ui", 40).render(label, True, fg)
    surface.blit(ft, ft.get_rect(center=foot.center))

    body = pygame.Rect(0, TOP_H, w, h - TOP_H - FOOT_H)

    # ── Race data, right column ──────────────────────────────────────────
    col = pygame.Rect(w - SIDE_W - 16, body.y + 12, SIDE_W, body.height - 24)
    n = max(1, len(cells))
    gap = 8
    ch = (col.height - gap * (n - 1)) // n
    for i, (label_txt, value) in enumerate(cells):
        _cell(surface, pygame.Rect(col.x, col.y + i * (ch + gap), col.width, ch),
              label_txt, value)

    # ── Gear, left (unless the rim has it) ───────────────────────────────
    left = 16
    if gear is not None:
        gr = pygame.Rect(left, body.y + 12, GEAR_W, body.height - 24)
        pygame.draw.rect(surface, DS.PANEL, gr, border_radius=8)
        gl = _font("ui", 22).render("GEAR", True, DS.TEXT3)
        surface.blit(gl, (gr.x + 16, gr.y + 10))
        gt = _fit(_font("display", 180).render(str(gear or "N")[:1], True,
                                               DS.TEXT), gr.width - 24)
        surface.blit(gt, gt.get_rect(center=(gr.centerx, gr.centery + 12)))
        left = gr.right + 16

    # ── The delta, the headline ──────────────────────────────────────────
    area = pygame.Rect(left, body.y + 12, col.x - 16 - left, body.height - 24)
    pygame.draw.rect(surface, DS.PANEL, area, border_radius=8)
    dl = _font("ui", 22).render("SC DELTA" if kind == "sc" else "VSC DELTA",
                                True, DS.TEXT3)
    surface.blit(dl, (area.x + 16, area.y + 10))
    if delta is None:
        value, word, colour = "--", "NOT REPORTED", DS.TEXT3
    else:
        value, word, within = sc_delta_reading(delta)
        colour = DS.GREEN if within else DS.RED
    vt = _fit(_font("display", 190).render(value, True, colour), area.width - 40)
    vr = vt.get_rect(center=(area.centerx, area.centery - 14))
    surface.blit(vt, vr)
    wt = _font("ui", 40).render(word, True, colour)
    surface.blit(wt, wt.get_rect(midbottom=(area.centerx, area.bottom - 12)))
    return True
