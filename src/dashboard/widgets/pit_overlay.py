"""Pit-entry readout — speed against the limit, big enough to read under braking.

Drawn full-screen by `DashboardManager` while `core.pit_approach` reports the
car on the pit entry road or in the pit lane, so every layout and every game
gets it without a widget in its config (the same reasoning as the flag edge).

A takeover is right here when it is wrong for a flag. A flag flies for minutes
while the car is racing, so blanking speed and gear for it would hide the
instruments exactly when they matter. On the pit approach the only readings
that matter *are* speed and gear: the lap is over, tyres and delta describe a
run that has ended, and the one decision left is "am I slow enough yet".

The speed is coloured against the circuit's limit — red over, green at or
under — so the answer is a colour in peripheral vision rather than a number to
compare against another number. A limit the game did not report (0) leaves the
speed white rather than guessing: limits differ by circuit (60 or 80 km/h),
and a confident wrong colour is worse than none.
"""

import pygame

from . import design_system as DS
from . import units
from .fonts import load_display, load_ui

from core.pit_approach import PIT_APPROACH, PIT_LANE

_CAPTIONS = {PIT_APPROACH: "PIT ENTRY", PIT_LANE: "PIT LANE"}

def _font(kind: str, size: int):
    # fonts.py caches by (family, role, size), so this is a dict lookup.
    return (load_display if kind == "display" else load_ui)(size)


def speed_colour(speed_kmh: float, limit_kmh: float) -> tuple:
    """Red over the limit, green at or under, text colour when unknown."""
    if not limit_kmh or limit_kmh <= 0:
        return DS.TEXT
    return DS.RED if speed_kmh > limit_kmh else DS.GREEN


def _pulse(ticks_ms: int) -> bool:
    return (ticks_ms // 350) % 2 == 0


def draw_pit_overlay(surface: pygame.Surface, phase: int, speed_kmh: float,
                     gear: str, limit_kmh: float, limiter_on: bool,
                     ticks_ms: int = 0) -> bool:
    """Draw the readout for `phase`. Returns whether anything was drawn."""
    caption = _CAPTIONS.get(phase)
    if not caption:
        return False

    w, h = surface.get_size()
    surface.fill(DS.BG)

    over = bool(limit_kmh) and speed_kmh > limit_kmh
    colour = speed_colour(speed_kmh, limit_kmh)

    # ── Top band: what this is, and the limit ────────────────────────────
    band_h = 64
    pygame.draw.rect(surface, DS.PANEL, (0, 0, w, band_h))
    cap = _font("ui", 40).render(caption, True, DS.AMBER)
    surface.blit(cap, (24, (band_h - cap.get_height()) // 2))
    if limit_kmh and limit_kmh > 0:
        lim = int(round(units.convert_speed(limit_kmh)))
        txt = _font("ui", 40).render(f"LIMIT {lim} {units.speed_label().upper()}",
                                     True, DS.TEXT)
        surface.blit(txt, (w - txt.get_width() - 24,
                           (band_h - txt.get_height()) // 2))

    # ── Bottom band: the limiter ─────────────────────────────────────────
    foot_h = 72
    foot = pygame.Rect(0, h - foot_h, w, foot_h)
    if limiter_on:
        fg, bg, label = DS.INK, DS.GREEN, "PIT LIMITER ON"
    elif phase == PIT_LANE and _pulse(ticks_ms):
        # In the lane without the limiter is a penalty waiting to happen.
        fg, bg, label = (255, 255, 255), DS.RED, "PIT LIMITER OFF"
    elif phase == PIT_LANE:
        fg, bg, label = DS.RED, DS.PANEL, "PIT LIMITER OFF"
    else:
        fg, bg, label = DS.AMBER, DS.PANEL, "PIT LIMITER OFF"
    pygame.draw.rect(surface, bg, foot)
    lt = _font("ui", 40).render(label, True, fg)
    surface.blit(lt, lt.get_rect(center=foot.center))

    body = pygame.Rect(0, band_h, w, h - band_h - foot_h)

    # ── Gear, left ───────────────────────────────────────────────────────
    gear_w = 220
    gear_rect = pygame.Rect(16, body.y + 16, gear_w, body.height - 32)
    pygame.draw.rect(surface, DS.PANEL, gear_rect, border_radius=8)
    gl = _font("ui", 22).render("GEAR", True, DS.TEXT3)
    surface.blit(gl, (gear_rect.x + 16, gear_rect.y + 10))
    gt = _font("display", 220).render(str(gear or "N")[:1], True, DS.TEXT)
    surface.blit(gt, gt.get_rect(center=(gear_rect.centerx,
                                         gear_rect.centery + 14)))

    # ── Speed, the headline ──────────────────────────────────────────────
    speed_area = pygame.Rect(gear_rect.right + 16, body.y, w - gear_rect.right - 32,
                             body.height)
    shown = int(round(units.convert_speed(max(0.0, speed_kmh))))
    st = _font("display", 250).render(str(shown), True, colour)
    if st.get_width() > speed_area.width:
        scale = speed_area.width / st.get_width()
        st = pygame.transform.smoothscale(
            st, (int(st.get_width() * scale), int(st.get_height() * scale)))
    sr = st.get_rect(center=(speed_area.centerx, speed_area.centery - 18))
    surface.blit(st, sr)

    # Beneath it: by how much, in words — "+14 OVER" reads faster under
    # braking than a second number to subtract.
    if limit_kmh and limit_kmh > 0:
        diff = int(round(units.convert_speed(abs(speed_kmh - limit_kmh))))
        sub = f"+{diff} OVER" if over else ("AT LIMIT" if diff == 0 else f"{diff} UNDER")
    else:
        sub = units.speed_label().upper()
    sub_t = _font("ui", 40).render(sub, True, colour)
    surface.blit(sub_t, sub_t.get_rect(midtop=(speed_area.centerx,
                                               min(sr.bottom - 10,
                                                   body.bottom - sub_t.get_height() - 8))))
    return True
