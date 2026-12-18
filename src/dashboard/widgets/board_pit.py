"""Pit-entry takeover in the tile boards' look — the GT and F1/F2 boards.

The same readout as ``pit_overlay`` (speed against the limit, gear, limiter
state) and the same rules, drawn in the boards' grammar instead of the
driver's theme: a header strip, outlined tiles with their captions notched
into the border, Barlow figures on black. ``DashboardManager`` uses it while
the layout on screen is a ``gt``-skinned board, so arriving at the pit lane
does not swap the board for a screen from another family.

Everything that decides *what* is shown stays in ``pit_overlay`` (captions,
``speed_colour``, the limiter pulse), so the two cannot disagree.
"""

import contextlib

import pygame

from core.pit_approach import PIT_LANE

from . import design_system as DS
from . import fonts, skins, units
from .gt_tiles import _CHIP_BG, _CHIP_FG, _ink_rect, draw_legend_frame, text
from .pit_overlay import _CAPTIONS, _pulse, speed_colour

SKIN = "gt"


@contextlib.contextmanager
def _board_look():
    """The board's palette and font family for one draw, then back."""
    previous = fonts.current_family()
    fonts.set_family(skins.font_family(SKIN))
    try:
        with skins.applied(SKIN):
            yield
    finally:
        fonts.set_family(previous)


def limiter_state(phase: int, limiter_on: bool, ticks_ms: int) -> tuple:
    """(label, style, colour) of the limiter bar — style ``fill`` or ``out``.

    The same reading as the theme takeover's bottom band: on is green; off in
    the lane is a penalty waiting to happen, so it pulses red; off on the
    entry road is a reminder in amber.
    """
    if limiter_on:
        return "PIT LIMITER ON", "fill", DS.GREEN
    if phase == PIT_LANE:
        return "PIT LIMITER OFF", ("fill" if _pulse(ticks_ms) else "out"), DS.RED
    return "PIT LIMITER OFF", "out", DS.AMBER


def header_items(data, phase: int) -> list:
    """The header's small readings, left to right, as (label, value).

    Only what places the stop: in a race the lap and the position you will
    rejoin in; elsewhere the lap and the time left to get back out (a
    provisional position means little from the pits). The time in the pit
    lane once the game's timer runs. Anything not reported is left out.
    """
    if data is None:
        return []
    out = []
    from core.telemetry_model import shown_lap
    lap = shown_lap(data)
    total = int(getattr(data, "total_laps", 0) or 0)
    race = getattr(data, "session_type", "") == "race"
    if lap > 0:
        out.append(("LAP", f"{lap}/{total}" if race and total > 0 else str(lap)))
    if race:
        pos = int(getattr(data, "position", 0) or 0)
        cars = int(getattr(data, "total_cars", 0) or 0)
        if pos > 0:
            out.append(("POS", f"P{pos}/{cars}" if cars > 0 else f"P{pos}"))
    else:
        left = float(getattr(data, "session_time_remaining", 0.0) or 0.0)
        if left > 0:
            m, sec = divmod(int(left), 60)
            out.append(("LEFT", f"{m}:{sec:02d}"))
    lane = float(getattr(data, "pit_lane_time", -1.0) or 0.0)
    if phase == PIT_LANE and lane > 0:
        out.append(("IN LANE", f"{lane:.1f}s"))
    return out


def draw_board_pit_overlay(surface: pygame.Surface, phase: int, speed_kmh: float,
                           gear: str, limit_kmh: float, limiter_on: bool,
                           ticks_ms: int = 0, data=None) -> bool:
    """Draw the readout for `phase`. Returns whether anything was drawn.
    `data` (the frame) adds lap, position / time left and time in the lane
    to the header."""
    caption = _CAPTIONS.get(phase)
    if not caption:
        return False
    with _board_look():
        _draw(surface, phase, caption, speed_kmh, gear, limit_kmh, limiter_on, ticks_ms,
              header_items(data, phase))
    return True


def _draw(surface, phase, caption, speed_kmh, gear, limit_kmh, limiter_on, ticks_ms,
          items=()):
    w, h = surface.get_size()
    surface.fill(DS.BG)
    known = bool(limit_kmh) and limit_kmh > 0
    colour = speed_colour(speed_kmh, limit_kmh)
    unit = units.speed_label().upper()

    # ── Header: chip, rule, LIMIT n UNIT ────────────────────────────────────
    hy, hh = 12, 32
    chip_font = fonts.load_ui(20)
    chip_txt = text(chip_font, caption, _CHIP_FG, 1.4)
    cw = chip_txt.get_width() + 42
    pygame.draw.polygon(surface, _CHIP_BG if phase == PIT_LANE else DS.AMBER, [
        (8, hy), (8 + cw - 16, hy), (8 + cw, hy + hh), (8, hy + hh)])
    ink = _ink_rect(chip_txt)
    surface.blit(chip_txt, (22, hy + hh // 2 - ink.centery))
    cy = hy + hh // 2
    rule_end = w - 8
    if known:
        lab = text(fonts.load_ui(18), "LIMIT", DS.TEXT2, 1.0)
        lim = int(round(units.convert_speed(limit_kmh)))
        val = text(fonts.load_display(28), f"{lim}", DS.TEXT)
        sfx = text(fonts.load_light(20), unit, DS.TEXT2, 0.4)
        vink = _ink_rect(val)
        base = cy + vink.height // 2
        x = w - 8 - sfx.get_width()
        surface.blit(sfx, (x, base - _ink_rect(sfx).bottom))
        x -= 6 + val.get_width()
        surface.blit(val, (x, base - vink.bottom))
        x -= 10 + lab.get_width()
        surface.blit(lab, (x, base - _ink_rect(lab).bottom))
        rule_end = x - 12
    # Lap, position / time left, time in the lane — after the chip, in the
    # boards' header grammar (small label, figure), each closed by a rule.
    x = 8 + cw + 14
    lab_font, val_font = fonts.load_ui(18), fonts.load_display(24)
    for label, value in items:
        lab = text(lab_font, label, DS.TEXT2, 1.0)
        val = text(val_font, value, DS.TEXT)
        vink = _ink_rect(val)
        base = cy + vink.height // 2
        if x + lab.get_width() + 8 + val.get_width() > rule_end - 12:
            break
        surface.blit(lab, (x, base - _ink_rect(lab).bottom))
        x += lab.get_width() + 8
        surface.blit(val, (x, base - vink.bottom))
        x += val.get_width() + 22
    pygame.draw.line(surface, DS.BORDER2, (x - 8, cy), (rule_end, cy))

    top, bottom = 64, h - 8 - 88 - 12
    # ── Gear, left ──────────────────────────────────────────────────────────
    cap_font = fonts.load_ui(14)
    gear_rect = pygame.Rect(8, top, 224, bottom - top)
    draw_legend_frame(surface, gear_rect, text(cap_font, "GEAR", DS.TEXT2, 1.0), width=3)
    g = str(gear or "N")[:1]
    size = 200
    while size > 40:
        gs = fonts.load_heavy(size).render(g, True, DS.TEXT)
        gi = _ink_rect(gs)
        if gi.height <= gear_rect.height - 48 and gi.width <= gear_rect.width - 40:
            break
        size -= 10
    surface.blit(gs, (gear_rect.centerx - gi.centerx, gear_rect.centery + 4 - gi.centery))

    # ── Speed, the headline ─────────────────────────────────────────────────
    sp_rect = pygame.Rect(gear_rect.right + 16, top, w - 8 - gear_rect.right - 16,
                          bottom - top)
    border = colour if known else None
    draw_legend_frame(surface, sp_rect, text(cap_font, f"SPEED {unit}", DS.TEXT2, 1.0),
                      border, width=3)
    shown = int(round(units.convert_speed(max(0.0, speed_kmh))))
    if known:
        diff = int(round(units.convert_speed(abs(speed_kmh - limit_kmh))))
        over = speed_kmh > limit_kmh
        sub = f"+{diff} OVER" if over else ("AT LIMIT" if diff == 0 else f"{diff} UNDER")
    else:
        sub = ""
    sub_s = text(fonts.load_heavy(34), sub, colour, 2.0) if sub else None
    sub_h = _ink_rect(sub_s).height + 18 if sub_s else 0
    room = sp_rect.height - 40 - sub_h
    size = 240
    while size > 40:
        ss = fonts.load_display(size).render(str(shown), True, colour)
        si = _ink_rect(ss)
        if si.height <= room and si.width <= sp_rect.width - 40:
            break
        size -= 10
    block = si.height + sub_h
    y0 = sp_rect.y + 6 + (sp_rect.height - 6 - block) // 2
    surface.blit(ss, (sp_rect.centerx - si.centerx, y0 - si.y))
    if sub_s:
        sk = _ink_rect(sub_s)
        surface.blit(sub_s, (sp_rect.centerx - sk.centerx, y0 + si.height + 18 - sk.y))

    # ── Limiter bar ─────────────────────────────────────────────────────────
    bar = pygame.Rect(8, h - 8 - 88, w - 16, 88)
    label, style, c = limiter_state(phase, limiter_on, ticks_ms)
    if style == "fill":
        pygame.draw.rect(surface, c, bar, border_radius=10)
        fg = (0, 0, 0) if c == DS.GREEN else (255, 255, 255)
    else:
        pygame.draw.rect(surface, c, bar, width=3, border_radius=10)
        fg = c
    ls = text(fonts.load_heavy(36), label, fg, 3.0)
    li = _ink_rect(ls)
    surface.blit(ls, (bar.centerx - li.centerx, bar.centery - li.centery))
