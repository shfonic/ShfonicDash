"""GT dashboard widgets — the Claude Design GT boards, drawn in pygame.

Design source: ``ideas/ShfonicDash GT dashboards.html``. Every readout is an
outlined tile with its caption knocked out of the top border, a big figure,
and a small ``LABEL ……… value`` footer; a header strip carries the session
chip, the lap and the position, and turns into the alert banner when a flag
or the pit limiter is up.

What each tile *says* lives in ``tile_sources`` (pure, unit-tested); this
module only draws it. Pair these widgets with the ``gt`` skin, whose
``PANEL_STYLE`` is ``none`` — the tiles draw their own frame.
"""

from __future__ import annotations

import math

import pygame

from . import design_system as DS
from . import fonts
from . import tile_sources as TS
from . import units
from .base import Widget

# Fixed colours from the design that are not roles in the palette.
_CHIP_BG = (233, 237, 241)
_CHIP_FG = (11, 13, 16)
_CAR_LINE = (138, 148, 159)
_CAR_WHEEL = (38, 45, 54)
_MAP_ORANGE = (255, 138, 30)

_ROLE = {
    "text": "TEXT", "text2": "TEXT2", "dim": "TEXT4", "green": "GREEN",
    "amber": "AMBER", "red": "RED", "purple": "PURPLE", "blue": "BLUE",
    "border": "BORDER",
}
# Colours the design gives a meaning of their own (the 2026 car's straight
# mode and boost) — not palette roles, so no skin rebinds them.
_FIXED = {"orange": (255, 138, 30), "cyan": (46, 230, 255)}
_SEG_OFF = (38, 44, 51)
_DIM_BORDER, _DIM_TEXT = (58, 67, 78), (107, 116, 128)


def role(name: str) -> tuple:
    if name in _FIXED:
        return _FIXED[name]
    return getattr(DS, _ROLE.get(name, "TEXT"))


# ── Text ────────────────────────────────────────────────────────────────────
# Rendered text is cached: most of a tile is the same from one frame to the
# next, and on a Pi 3 font rendering is the expensive part of a frame.

_text_cache: dict = {}


def text(font: pygame.font.Font, s: str, colour, tracking: float = 0.0) -> pygame.Surface:
    key = (id(font), s, tuple(colour), tracking)
    surf = _text_cache.get(key)
    if surf is None:
        if len(_text_cache) > 1500:
            _text_cache.clear()
        if tracking and len(s) > 1:
            glyphs = [font.render(c, True, colour) for c in s]
            w = sum(g.get_width() for g in glyphs) + int(tracking * (len(s) - 1))
            surf = pygame.Surface((max(1, w), font.get_height()), pygame.SRCALPHA)
            x = 0.0
            for g in glyphs:
                surf.blit(g, (int(x), 0))
                x += g.get_width() + tracking
        else:
            surf = font.render(s, True, colour)
        _text_cache[key] = surf
    return surf


def fit_font(loader, size: int, s: str, max_w: int, min_size: int = 10):
    """The loader's font at `size`, shrunk until `s` fits in `max_w`."""
    while size > min_size:
        f = loader(size)
        if f.size(s)[0] <= max_w:
            return f
        size -= 2
    return loader(min_size)


def _ink_rect(surf: pygame.Surface) -> pygame.Rect:
    """Bounding box of the drawn pixels — a figure is centred on its ink,
    not on the font's line box, which carries ascender/descender room."""
    try:
        return surf.get_bounding_rect()
    except Exception:  # pragma: no cover
        return surf.get_rect()


def draw_legend_frame(surface, rect: pygame.Rect, caption: pygame.Surface | None,
                      border=None, width: int = 2, radius: int = 10) -> None:
    """An outlined tile with its caption knocked out of the top edge."""
    colour = border if border is not None else DS.BORDER
    pygame.draw.rect(surface, colour, rect, width=width, border_radius=radius)
    if caption is not None:
        cw = caption.get_width() + 12
        ch = caption.get_height()
        knock = pygame.Rect(0, 0, cw, ch)
        knock.center = (rect.centerx, rect.top + width // 2)
        pygame.draw.rect(surface, DS.BG, knock)
        surface.blit(caption, (knock.x + 6, knock.y))


class _GTWidget(Widget):
    """Shared state: the session and the alert of the frame."""

    def __init__(self, x, y, width, height):
        super().__init__(x, y, width, height)
        self._session = None
        self._data = None
        self.rect = pygame.Rect(x, y, width, height)
        self._cap_font = fonts.load_ui(14)

    def set_session(self, session) -> None:
        self._session = session

    def update(self, telemetry) -> None:
        self._data = telemetry

    def caption(self, s: str, colour=None) -> pygame.Surface:
        return text(self._cap_font, s.upper(), colour or DS.TEXT2, 1.0)


# ── Generic tile ────────────────────────────────────────────────────────────

class TileWidget(_GTWidget):
    """One figure with a caption and a footer, from a priority list of
    sources (see tile_sources). `size` is the headline height in px."""

    def __init__(self, x, y, width, height, sources=None, source=None,
                 size: int = 40, caption: str = "", align: str = "left"):
        super().__init__(x, y, width, height)
        self._sources = list(sources or ([source] if source else []))
        self._size = int(size)
        self._caption = caption
        self._align = align
        self._foot = fonts.load_display(14)
        self._foot_label = fonts.load_ui(14)
        self._suffix = fonts.load_light(max(14, self._size // 2 - 2))

    def draw(self, surface) -> None:
        if self._data is None:
            draw_legend_frame(surface, self.rect, self.caption(self._caption or ""))
            return
        r = TS.resolve(self._sources, self._data, self._session)
        border = role(r.border) if r.border else None
        cap_col = role("red") if r.border == "red" else None
        draw_legend_frame(surface, self.rect,
                          self.caption(self._caption or r.caption, cap_col), border)
        self._draw_body(surface, r)

    def _draw_body(self, surface, r: TS.Reading) -> None:
        pad = 14
        inner_w = self.width - 2 * pad
        suffix = (text(self._suffix, r.suffix, DS.TEXT2, 0.4) if r.suffix else None)
        sfx_w = suffix.get_width() + 6 if suffix else 0
        big_font = fit_font(fonts.load_display, self._size, r.value, inner_w - sfx_w)
        big = text(big_font, r.value, role(r.colour))
        ink = _ink_rect(big)
        has_foot = bool(r.foot_label or r.foot_value)
        foot_h = 14 if has_foot else 0
        gap = 8 if has_foot else 0
        block_h = ink.height + gap + foot_h
        top = self.y + 4 + (self.height - 4 - block_h) // 2
        if self._align == "center" or not has_foot:
            bx = self.rect.centerx - (big.get_width() + sfx_w) // 2
        else:
            bx = self.x + pad
        surface.blit(big, (bx, top - ink.y))
        if suffix:
            sy = top + ink.height - _ink_rect(suffix).bottom
            surface.blit(suffix, (bx + big.get_width() + 6, sy))
        if has_foot:
            fy = top + ink.height + gap
            lab = text(self._foot_label, r.foot_label.upper(), DS.TEXT2, 1.0)
            val = text(self._foot, r.foot_value, role(r.foot_colour))
            lab_ink = _ink_rect(lab)
            val_ink = _ink_rect(val)
            surface.blit(lab, (self.x + pad, fy - lab_ink.y + (foot_h - lab_ink.height)))
            surface.blit(val, (self.right_x(pad) - val.get_width(),
                               fy - val_ink.y + (foot_h - val_ink.height)))

    def right_x(self, pad: int) -> int:
        return self.x + self.width - pad


# ── Header / alert banner ───────────────────────────────────────────────────

_SESSION_CHIP = {"race": "RACE", "qualifying": "QUALIFYING",
                 "hotlap": "TIME TRIAL", "practice": "PRACTICE"}


class GTHeaderWidget(_GTWidget):
    """Session chip · LAP · (rule) · POS — or the alert banner.

    `right` is the right-hand slot's priority list (``pos`` / ``time_left`` /
    ``valid``). `label` fixes the chip (``ENDURANCE``); otherwise it follows
    the session type. `side` is the width of the two outer columns, matching
    the tile columns below so the rules line up with them.
    """

    def __init__(self, x, y, width, height, right=("pos",), label: str = "",
                 side: int = 272, banner: bool = True):
        super().__init__(x, y, width, height)
        self._right = [right] if isinstance(right, str) else list(right)
        self._label = label
        self._side = int(side)
        self._banner = bool(banner)
        self._chip_font = fonts.load_ui(16)
        self._lab_font = fonts.load_ui(14)
        self._val_font = fonts.load_display(20)
        self._sfx_font = fonts.load_light(15)
        self._ban_font = fonts.load_heavy(20)
        self._ban_sub = fonts.load_display(20)

    def draw(self, surface) -> None:
        d = self._data
        if d is None:
            return
        alert = TS.alert_state(d) if self._banner else None
        if alert is not None:
            self._draw_banner(surface, alert)
            return
        cy = self.rect.centery
        rule = DS.BORDER2

        # Left: chip, LAP n, rule to the end of the column.
        label = self._label or _SESSION_CHIP.get(d.session_type, "SESSION")
        chip_txt = text(self._chip_font, label, _CHIP_FG, 1.2)
        cw = chip_txt.get_width() + 38
        ch = min(self.height, 28)
        cx0, cy0 = self.x, cy - ch // 2
        pygame.draw.polygon(surface, _CHIP_BG, [
            (cx0, cy0), (cx0 + cw - 14, cy0), (cx0 + cw, cy0 + ch), (cx0, cy0 + ch)])
        ink = _ink_rect(chip_txt)
        surface.blit(chip_txt, (cx0 + 12, cy - ink.centery))
        x = cx0 + cw + 10
        x = self._label_value(surface, x, cy, "LAP", TS.lap_label(d), "")
        left_end = self.x + self._side
        if x + 10 < left_end:
            pygame.draw.line(surface, rule, (x + 10, cy), (left_end, cy))

        # Middle rule.
        mid0 = self.x + self._side + 8
        mid1 = self.x + self.width - self._side - 8
        pygame.draw.line(surface, rule, (mid0, cy), (mid1, cy))

        # Right: rule, LABEL value / suffix, flush right.
        slot = None
        for kind in self._right:
            slot = TS.header_slot(kind, d, self._session)
            if slot:
                break
        right_start = self.x + self.width - self._side
        if slot:
            w = self._slot_width(*slot)
            sx = self.x + self.width - w
            self._label_value(surface, sx, cy, *slot)
            if sx - 10 > right_start:
                pygame.draw.line(surface, rule, (right_start, cy), (sx - 10, cy))
        else:
            pygame.draw.line(surface, rule, (right_start, cy), (self.x + self.width, cy))

    def _slot_width(self, label, value, suffix) -> int:
        w = text(self._lab_font, label, DS.TEXT2, 1.0).get_width() + 10
        w += text(self._val_font, value, DS.TEXT).get_width()
        if suffix:
            w += 4 + text(self._sfx_font, suffix, DS.TEXT2, 0.4).get_width()
        return w

    def _label_value(self, surface, x, cy, label, value, suffix) -> int:
        lab = text(self._lab_font, label, DS.TEXT2, 1.0)
        val = text(self._val_font, value, DS.TEXT)
        vink = _ink_rect(val)
        base = cy + vink.height // 2          # baseline the row sits on
        lab_ink = _ink_rect(lab)
        surface.blit(lab, (x, base - lab_ink.bottom))
        x += lab.get_width() + 10
        surface.blit(val, (x, base - vink.bottom))
        x += val.get_width()
        if suffix:
            sfx = text(self._sfx_font, suffix, DS.TEXT2, 0.4)
            surface.blit(sfx, (x + 4, base - _ink_rect(sfx).bottom))
            x += 4 + sfx.get_width()
        return x

    def _draw_banner(self, surface, alert: TS.Alert) -> None:
        pygame.draw.rect(surface, alert.bg, self.rect, border_radius=6)
        main = text(self._ban_font, alert.text, alert.fg, 2.0)
        sub = text(self._ban_sub, alert.sub, alert.fg) if alert.sub else None
        w = main.get_width() + (16 + sub.get_width() if sub else 0)
        x = self.rect.centerx - w // 2
        mink = _ink_rect(main)
        base = self.rect.centery + mink.height // 2
        surface.blit(main, (x, base - mink.bottom))
        if sub:
            surface.blit(sub, (x + main.get_width() + 16, base - _ink_rect(sub).bottom))


# ── Gear ────────────────────────────────────────────────────────────────────

def _rev_colour(i: int, n: int) -> tuple:
    """The design's ramp: green → amber over the first half, amber → red over
    the next quarter, red after."""
    g, a, r = (34, 197, 94), (255, 197, 30), (255, 48, 48)
    f = i / max(1, n - 1)
    if f < 0.54:
        return DS._lerp(g, a, f / 0.54)
    if f < 0.80:
        return DS._lerp(a, r, (f - 0.54) / 0.26)
    return r


class GearTileWidget(_GTWidget):
    """The gear, large, between two corner brackets that take the alert's
    colour. `rev_bar` adds the segmented rev bar under it — the layout's
    shift lights when the strip at the top is switched off."""

    def __init__(self, x, y, width, height, size: int = 176, rev_bar: bool = False,
                 segments: int = 28, caption: str = "GEAR", chips=(), rpm: bool = False):
        super().__init__(x, y, width, height)
        self._size = int(size)
        self._rev_bar = bool(rev_bar)
        self._segments = int(segments)
        self._caption = caption
        # Overtaking/aero state under the digit (F1 boards): "drs", "aero",
        # "boost" — see tile_sources.chip_state.
        self._chips = list(chips or ())
        # The engine speed as a bare figure under the digit ("11200").
        self._rpm = bool(rpm)
        self._rpm_font = fonts.load_display(26)
        self._num_font = fonts.load_display(14)
        self._chip_font = fonts.load_heavy(17)
        self._gear_cache: dict = {}

    def _gear_surface(self, gear: str, h: int):
        key = (gear, h, DS.TEXT)
        surf = self._gear_cache.get(key)
        if surf is None:
            size = self._size
            while size > 20:
                f = fonts.load_heavy(size)
                s = f.render(gear, True, DS.TEXT)
                if _ink_rect(s).height <= h:
                    break
                size -= 8
            surf = (s, _ink_rect(s))
            self._gear_cache[key] = surf
        return surf

    def draw(self, surface) -> None:
        d = self._data
        draw_legend_frame(surface, self.rect, self.caption(self._caption), width=3)
        if d is None:
            return
        alert = TS.alert_state(d)
        bracket = alert.led if alert else DS.TEXT4
        for mirror in (False, True):
            ox = self.x + self.width - 10 - 30 if mirror else self.x + 10
            oy = self.y + 14
            pts = [(27, 78), (27, 24), (6, 3)] if mirror else [(3, 78), (3, 24), (24, 3)]
            pygame.draw.lines(surface, bracket, False,
                              [(ox + px, oy + py) for px, py in pts], 3)

        bar_h = 26 + 5 + 14 if self._rev_bar else 0
        chip_h = 34 if self._chips else 0
        rpm_h = 22 if self._rpm else 0
        below = ((bar_h + 8 if bar_h else 0) + (chip_h + 8 if chip_h else 0)
                 + (rpm_h + 10 if rpm_h else 0))
        # Clear of the notched caption at the top.
        area = pygame.Rect(self.x + 12, self.y + 18, self.width - 24,
                           self.height - 30 - below)
        gear = d.gear or "N"
        surf, ink = self._gear_surface(gear, area.height)
        surface.blit(surf, (area.centerx - ink.centerx, area.centery - ink.centery))
        y = self.y + self.height - 12
        if self._chips:
            y -= chip_h
            self._draw_chips(surface, pygame.Rect(self.x + 12, y, self.width - 24, chip_h), d)
            y -= 8
        if self._rpm:
            self._draw_rpm(surface, self.rect.centerx, y - 2, d)
            y -= rpm_h + 10
        if self._rev_bar:
            self._draw_rev_bar(surface, pygame.Rect(
                self.x + 16, y - bar_h, self.width - 32, bar_h), d)

    def _draw_rpm(self, surface, cx: int, base: int, d) -> None:
        """The bare figure ('11200') sitting on `base`, centred — red from
        97 % of the rev limit, where the next gear is due."""
        near = d.max_rpm > 0 and d.rpm >= 0.97 * d.max_rpm
        val = text(self._rpm_font, f"{max(0, int(d.rpm))}", DS.RED if near else DS.TEXT)
        vi = _ink_rect(val)
        surface.blit(val, (cx - val.get_width() // 2, base - vi.bottom))

    def _draw_chips(self, surface, r: pygame.Rect, d) -> None:
        gap = 8
        n = len(self._chips)
        w = (r.width - gap * (n - 1)) / n
        for k, kind in enumerate(self._chips):
            label, style, colour = TS.chip_state(kind, d)
            c = role(colour)
            cell = pygame.Rect(int(r.x + k * (w + gap)), r.y, int(w), r.height)
            if style == "fill":
                pygame.draw.rect(surface, c, cell, border_radius=6)
                fg = (0, 0, 0)
            elif style == "out":
                pygame.draw.rect(surface, c, cell, width=2, border_radius=6)
                fg = c
            else:
                pygame.draw.rect(surface, _DIM_BORDER, cell, width=2, border_radius=6)
                fg = _DIM_TEXT
            s = text(self._chip_font, label, fg, 1.2)
            ink = _ink_rect(s)
            surface.blit(s, (cell.centerx - ink.centerx, cell.centery - ink.centery))

    def _draw_rev_bar(self, surface, r: pygame.Rect, d) -> None:
        n = self._segments
        frac = max(0.0, min(1.0, d.rpm / d.max_rpm)) if d.max_rpm > 0 else 0.0
        lit = int(round(frac * n))
        gap = 2
        seg_w = (r.width - gap * (n - 1)) / n
        h = 26
        skew = math.tan(math.radians(14)) * h
        for i in range(n):
            c = _rev_colour(i, n)
            if i >= lit:
                c = DS._lerp(DS.BG, c, 0.16)
            x0 = r.x + i * (seg_w + gap)
            pts = [(x0 + skew, r.y), (x0 + seg_w + skew, r.y),
                   (x0 + seg_w, r.y + h), (x0, r.y + h)]
            pygame.draw.polygon(surface, c, pts)
        # Thousands of rpm, at their true place on the bar.
        top = d.max_rpm / 1000.0
        if top >= 1:
            # Every thousand fits a road or GT engine; an F1 engine's twelve
            # run together, so above nine it is every other thousand.
            step = 2 if top > 9 else 1
            for k in range(step, int(top) + 1, step):
                lab = text(self._num_font, str(k), DS.TEXT2)
                lx = r.x + (k / top) * r.width - lab.get_width()
                if k == step:
                    lx = max(r.x, lx)
                surface.blit(lab, (int(lx), r.y + h + 5))


# ── Tyres ───────────────────────────────────────────────────────────────────

def _cubic(p0, p1, p2, p3, steps=10):
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1 - t
        out.append((mt ** 3 * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t ** 3 * p3[0],
                    mt ** 3 * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def svg_path(d: str) -> list:
    """Polylines from a subset of SVG path syntax (absolute M, L, C, Z) —
    enough for the design's car outline, kept as its own source of truth."""
    import re
    tokens = re.findall(r"[MLCZ]|-?\d+(?:\.\d+)?", d)
    paths, cur, i, start = [], [], 0, None
    nums = lambda k: [float(t) for t in tokens[i + 1:i + 1 + k]]
    while i < len(tokens):
        cmd = tokens[i]
        if cmd == "M":
            if cur:
                paths.append(cur)
            x, y = nums(2)
            cur, start = [(x, y)], (x, y)
            i += 3
        elif cmd == "L":
            cur.append(tuple(nums(2)))
            i += 3
        elif cmd == "C":
            v = nums(6)
            cur += _cubic(cur[-1], (v[0], v[1]), (v[2], v[3]), (v[4], v[5]))
            i += 7
        elif cmd == "Z":
            if start:
                cur.append(start)
            i += 1
        else:  # implicit repeat of the previous command is not used here
            i += 1
    if cur:
        paths.append(cur)
    return paths


_CAR_PATHS = (
    "M32 4 C46 4 54 9 55 22 L56 54 C56 62 58 70 58 80 L58 118 C58 130 50 136 32 136 "
    "C14 136 6 130 6 118 L6 80 C6 70 8 62 8 54 L9 22 C10 9 18 4 32 4 Z",
    "M14 52 C20 47 44 47 50 52 L47 68 C38 65 26 65 17 68 Z",
    "M17 106 C26 103 38 103 47 106 L49 118 C40 121 24 121 15 118 Z",
    "M17 70 L17 102 M47 70 L47 102",
)
_CAR_WHEELS = ((0, 22, 7, 22), (57, 22, 7, 22), (0, 96, 7, 24), (57, 96, 7, 24))


class TyreTileWidget(_GTWidget):
    """Tyre temperatures placed around a plan view of the car — FL/FR above,
    RL/RR below — each with a three-step heat bar and, where the game reports
    them, pressure and brake temperature. Every game reports one temperature
    per tyre, so the bar is a heat gauge, not inner/middle/outer."""

    def __init__(self, x, y, width, height, cold_temp: float = 60.0,
                 hot_temp: float = 105.0, show_pressure: bool = True,
                 show_brake_temps: bool = False, brake_warn: float = 450.0,
                 brake_hot: float = 600.0, compact: bool = False, size: int = 40,
                 style: str = "heat"):
        super().__init__(x, y, width, height)
        # "heat": the GT boards' three-step heat bar around a car outline.
        # "wear": the F1 boards' wear bar + WEAR n% per corner, with the
        # compound and the laps on the set in the middle.
        self._style = style
        self._cold, self._hot = float(cold_temp), float(hot_temp)
        self._show_p = bool(show_pressure)
        self._show_b = bool(show_brake_temps)
        self._b_warn, self._b_hot = float(brake_warn), float(brake_hot)
        self._compact = bool(compact)
        self._temp_font = fonts.load_display(int(size) if not compact else 28)
        self._sub_font = fonts.load_display(20 if not compact else 14)
        self._lab_font = fonts.load_ui(14)
        self._badge_font = fonts.load_heavy(24)
        self._car = self._build_car()

    def _build_car(self):
        scale = 128 / 140
        polys = [[(px * scale, py * scale) for px, py in path]
                 for d in _CAR_PATHS for path in svg_path(d)]
        wheels = [pygame.Rect(round(wx * scale), round(wy * scale),
                              max(1, round(ww * scale)), round(wh * scale))
                  for wx, wy, ww, wh in _CAR_WHEELS]
        return polys, wheels, (round(64 * scale), 128)

    def draw(self, surface) -> None:
        d = self._data
        cap = f"TYRES {units.temp_label()}"
        if self._style == "wear" and d is not None and d.tyre_compound:
            cap += f" · {d.tyre_compound}"
        draw_legend_frame(surface, self.rect, self.caption(cap))
        if d is None:
            return
        if self._compact:
            self._draw_compact(surface, d)
            return
        if self._style == "wear":
            cw = 64
            ox = self.rect.centerx - cw // 2
            self._draw_badge(surface, self.rect.centerx, self.rect.centery + 3, d)
        else:
            polys, wheels, (cw, chh) = self._car
            ox = self.rect.centerx - cw // 2
            oy = self.y + 6 + (self.height - 6 - chh) // 2
            for w in wheels:
                pygame.draw.rect(surface, _CAR_WHEEL, w.move(ox, oy), border_radius=2)
            for poly in polys:
                pts = [(ox + px, oy + py) for px, py in poly]
                if len(pts) > 1:
                    pygame.draw.aalines(surface, _CAR_LINE, False, pts)

        top = self.y + 12
        row_h = (self.height - 18) // 2
        left_x0, left_x1 = self.x + 12, ox - 10
        right_x0, right_x1 = ox + cw + 10, self.x + self.width - 12
        for i in range(4):
            right = i % 2 == 1
            x0, x1 = (right_x0, right_x1) if right else (left_x0, left_x1)
            cell = pygame.Rect(x0, top + (i // 2) * row_h, x1 - x0, row_h)
            self._draw_corner(surface, cell, i, d, align_right=not right)

    def _draw_badge(self, surface, cx: int, cy: int, d) -> None:
        """The compound as a coloured ring with its letter, laps on the set
        beneath. Nothing is drawn for a compound the game did not name."""
        badge = TS.compound_badge(d.tyre_compound)
        age = (text(self._lab_font, f"{d.tyre_age_laps} LAP" + ("" if d.tyre_age_laps == 1 else "S"),
                    DS.TEXT2, 1.0) if d.tyre_age_laps >= 0 else None)
        h = (52 if badge else 0) + (8 + _ink_rect(age).height if age and badge else
                                    (_ink_rect(age).height if age else 0))
        y = cy - h // 2
        if badge:
            letter, colour = badge
            pygame.draw.circle(surface, role(colour), (cx, y + 26), 26, width=5)
            s = text(self._badge_font, letter, DS.TEXT)
            ink = _ink_rect(s)
            surface.blit(s, (cx - ink.centerx, y + 26 - ink.centery))
            y += 52 + 8
        if age:
            ink = _ink_rect(age)
            surface.blit(age, (cx - ink.centerx, y - ink.y))

    def _pressure(self, d, i) -> str | None:
        p = d.tyre_pressure[i] if self._show_p else 0.0
        if p <= 0:
            return None
        v = units.convert_pressure(p)
        return f"{v:.2f}" if units.pressure_label() == "bar" else f"{v:.1f}"

    def _draw_corner(self, surface, cell, i, d, align_right: bool) -> None:
        names = ("FL", "FR", "RL", "RR")
        t = d.tyre_temp[i]
        band = TS.tyre_band(t, self._cold, self._hot)
        lines = [text(self._lab_font, names[i], DS.TEXT2, 1.0),
                 text(self._temp_font, f"{units.convert_temp(t):.0f}" if t > 0 else TS.DASH,
                      role(TS.TYRE_TEXT[band]))]
        bar_h, gap = 6, 7
        if self._style == "wear":
            self._draw_wear_corner(surface, cell, i, d, lines, align_right)
            return
        pres = self._pressure(d, i)
        p_surf = None
        if pres:
            p_val = text(self._sub_font, pres, DS.TEXT)
            p_lab = text(self._lab_font, units.pressure_label().upper(), DS.TEXT2, 1.0)
            p_surf = (p_val, p_lab)
        brk = None
        if self._show_b and d.brake_temp[i] > 0:
            b = d.brake_temp[i]
            bcol = "red" if b >= self._b_hot else ("amber" if b >= self._b_warn else "text")
            brk = (text(self._lab_font, "BRK", DS.TEXT2, 1.0),
                   text(self._sub_font, f"{units.convert_temp(b):.0f}", role(bcol)))
        inks = [_ink_rect(s) for s in lines]
        h = inks[0].height + gap + inks[1].height + gap + bar_h
        if p_surf:
            h += gap + _ink_rect(p_surf[0]).height
        if brk:
            h += gap + _ink_rect(brk[1]).height
        y = cell.y + (cell.height - h) // 2

        def place(w):
            return cell.right - w if align_right else cell.x

        for s, ink in zip(lines, inks):
            surface.blit(s, (place(ink.right), y - ink.y))
            y += ink.height + gap
        # Heat bar: three steps.
        bw = min(76, cell.width)
        bx = place(bw)
        segs = TS.TYRE_BARS[band]
        sw = (bw - 6) / 3
        for k, seg in enumerate(segs):
            c = role(seg) if seg != "off" else DS.PANEL3
            pygame.draw.rect(surface, c, pygame.Rect(int(bx + k * (sw + 3)), y, int(sw), bar_h),
                             border_radius=2)
        y += bar_h + gap
        for pair in (p_surf, brk):
            if not pair:
                continue
            a, b = pair
            if pair is p_surf:            # value then unit
                first, second = a, b
            else:                         # label then value
                first, second = a, b
            ia, ib = _ink_rect(first), _ink_rect(second)
            w = first.get_width() + 4 + second.get_width()
            x = place(w)
            base = y + max(ia.height, ib.height)
            surface.blit(first, (x, base - ia.bottom))
            surface.blit(second, (x + first.get_width() + 4, base - ib.bottom))
            y = base + gap

    def _draw_wear_corner(self, surface, cell, i, d, lines, align_right) -> None:
        w = d.tyre_wear[i]
        reported = any(x > 0 for x in d.tyre_wear)
        wear = None
        if reported:
            wear = (text(self._lab_font, "WEAR", DS.TEXT2, 1.0),
                    text(self._sub_font, f"{w * 100:.0f}%", DS.TEXT))
        inks = [_ink_rect(s) for s in lines]
        bar_h, gap = 6, 7
        h = inks[0].height + gap + inks[1].height
        if wear:
            h += gap + bar_h + gap + max(_ink_rect(wear[0]).height, _ink_rect(wear[1]).height)
        y = cell.y + (cell.height - h) // 2

        def place(width):
            return cell.right - width if align_right else cell.x

        for s, ink in zip(lines, inks):
            surface.blit(s, (place(ink.right), y - ink.y))
            y += ink.height + gap
        if not wear:
            return
        bw = min(76, cell.width)
        bx = place(bw)
        pygame.draw.rect(surface, _SEG_OFF, (bx, y, bw, bar_h), border_radius=3)
        fill = int(round(bw * max(0.0, min(1.0, w))))
        if fill > 0:
            pygame.draw.rect(surface, role(TS.wear_role(w)), (bx, y, fill, bar_h),
                             border_radius=3)
        y += bar_h + gap
        a, b = wear
        ia, ib = _ink_rect(a), _ink_rect(b)
        width = a.get_width() + 4 + b.get_width()
        x = place(width)
        base = y + max(ia.height, ib.height)
        surface.blit(a, (x, base - ia.bottom))
        surface.blit(b, (x + a.get_width() + 4, base - ib.bottom))

    def _draw_compact(self, surface, d) -> None:
        names = ("FL", "FR", "RL", "RR")
        w = (self.width - 20) // 4
        for i in range(4):
            cx = self.x + 10 + w * i + w // 2
            t = d.tyre_temp[i]
            band = TS.tyre_band(t, self._cold, self._hot)
            parts = [text(self._lab_font, names[i], DS.TEXT2, 1.0),
                     text(self._temp_font, f"{units.convert_temp(t):.0f}" if t > 0 else TS.DASH,
                          role(TS.TYRE_TEXT[band]))]
            pres = self._pressure(d, i)
            y = self.y + 14
            for s in parts:
                ink = _ink_rect(s)
                surface.blit(s, (cx - ink.centerx, y - ink.y))
                y += ink.height + 6
            sw = 14
            for k, seg in enumerate(TS.TYRE_BARS[band]):
                c = role(seg) if seg != "off" else DS.PANEL3
                pygame.draw.rect(surface, c, (cx - 23 + k * (sw + 2), y, sw, 5),
                                 border_radius=2)
            y += 11
            if pres:
                s = text(self._sub_font, pres, DS.TEXT)
                ink = _ink_rect(s)
                surface.blit(s, (cx - ink.centerx, y - ink.y))


# ── Pedals ──────────────────────────────────────────────────────────────────

class PedalsTileWidget(_GTWidget):
    """Throttle and brake as two horizontal bars — THR green, BRK red —
    each with its percentage. Read in peripheral vision for a lift or a
    trailing brake, so the bars are the point and the numbers are small."""

    def __init__(self, x, y, width, height, caption: str = "PEDALS"):
        super().__init__(x, y, width, height)
        self._caption = caption
        self._lab = fonts.load_ui(14)
        self._num = fonts.load_display(14)

    def draw(self, surface) -> None:
        draw_legend_frame(surface, self.rect, self.caption(self._caption))
        d = self._data
        if d is None:
            return
        rows = (("THR", d.throttle, DS.GREEN), ("BRK", d.brake, DS.RED))
        pad, lab_w, num_w = 12, 34, 40
        top = self.y + 12
        row_h = (self.height - 18) / 2
        for k, (name, value, colour) in enumerate(rows):
            cy = int(top + row_h * k + row_h / 2)
            lab = text(self._lab, name, DS.TEXT2, 1.0)
            surface.blit(lab, (self.x + pad, cy - _ink_rect(lab).centery))
            v = max(0.0, min(1.0, value or 0.0))
            num = text(self._num, f"{v * 100:.0f}%", DS.TEXT)
            surface.blit(num, (self.x + self.width - pad - num.get_width(),
                               cy - _ink_rect(num).centery))
            bar = pygame.Rect(self.x + pad + lab_w, cy - 5,
                              self.width - 2 * pad - lab_w - num_w, 10)
            pygame.draw.rect(surface, _SEG_OFF, bar, border_radius=3)
            if v > 0:
                pygame.draw.rect(surface, colour, (bar.x, bar.y, max(2, int(bar.width * v)),
                                                   bar.height), border_radius=3)


# ── Corner ahead (F1 hotlap board) ──────────────────────────────────────────

class MiniMapTileWidget(_GTWidget):
    """The track around the car, rotated so the car points up, in a tile
    frame — the corner-ahead aid for learning a circuit in time trial.
    The drawing is ``MiniMapWidget``'s; this only frames it."""

    def __init__(self, x, y, width, height, caption: str = "CORNER AHEAD",
                 range_m: float = 220.0, car_offset: float = 0.75):
        super().__init__(x, y, width, height)
        from .track_map import MiniMapWidget
        self._caption = caption
        self._map = MiniMapWidget(x + 8, y + 14, width - 16, height - 22,
                                  range_m=range_m, car_offset=car_offset,
                                  road=True)

    def update(self, telemetry) -> None:
        super().update(telemetry)
        self._map.update(telemetry)

    def draw(self, surface) -> None:
        self._map.draw(surface)
        draw_legend_frame(surface, self.rect, self.caption(self._caption))


# ── Cars around (F1 boards, rim) ────────────────────────────────────────────

class SpotterTileWidget(_GTWidget):
    """The spotter radar in a tile frame — the race board's centre while the
    rim carries speed and gear. The drawing is ``SpotterWidget``'s."""

    def __init__(self, x, y, width, height, caption: str = "CARS AROUND",
                 range_m: float = 28.0):
        super().__init__(x, y, width, height)
        from .spotter import SpotterWidget
        self._caption = caption
        self._radar = SpotterWidget(x + 8, y + 14, width - 16, height - 22,
                                    range_m=range_m)

    def set_session(self, session) -> None:
        super().set_session(session)
        self._radar.set_session(session)

    def update(self, telemetry) -> None:
        super().update(telemetry)
        self._radar.update(telemetry)

    def draw(self, surface) -> None:
        self._radar.draw(surface)
        draw_legend_frame(surface, self.rect, self.caption(self._caption))


# ── Battery (F1 boards) ─────────────────────────────────────────────────────

class BatteryTileWidget(_GTWidget):
    """The hybrid charge drawn as a battery: an outlined body with a
    terminal nub, captioned like every tile, holding the charge as a figure
    and 20 framed cells of 5 % — the Ferrari dash's bar — grouped in four
    blocks of five so the level reads without counting.

    Colour is the charge level only (green; amber under 25 %, red under
    15 %, the Ferrari threshold): a car deploys for most of a lap, so
    tinting the cells by flow would leave the battery amber — this board's
    caution colour — most of the time. Flow has its own indicator at the
    right end instead (▼ DEPLOY amber / ▲ HARVEST green — charging), as
    McLaren's 2026 wheel shows the MGU-K apart from the charge bar.

    The one exception is the 2026 overtake boost: within a second of the
    car ahead at the detection point the car earns extra energy, and the
    game draws the battery blue. So do we — the cells go blue and the
    caption reads BATTERY · BOOST while it is earned, and the frame turns
    blue too while it is being used."""

    NUB_W = 8

    def __init__(self, x, y, width, height, segments: int = 20, low: float = 0.15,
                 warn: float = 0.25, caption: str = "BATTERY"):
        super().__init__(x, y, width, height)
        self._segments = int(segments)
        self._low, self._warn = float(low), float(warn)
        self._caption = caption
        self._fig = fonts.load_display(max(14, min(28, height - 10)))
        self._flow_font = fonts.load_ui(14)

    @staticmethod
    def level_colour(pct: float, low: float = 0.15, warn: float = 0.25):
        return DS.RED if pct < low else (DS.AMBER if pct < warn else DS.GREEN)

    def draw(self, surface) -> None:
        body = pygame.Rect(self.x, self.y, self.width - self.NUB_W - 2, self.height)
        nub_h = max(6, int(self.height * 0.42))
        pygame.draw.rect(surface, DS.BORDER,
                         (body.right + 1, body.centery - nub_h // 2, self.NUB_W, nub_h),
                         border_top_right_radius=3, border_bottom_right_radius=3)
        d = self._data
        boost = d is not None and (d.boost_available or d.boost_active)
        active = d is not None and d.boost_active
        caption = f"{self._caption} · BOOST" if boost else self._caption
        draw_legend_frame(surface, body,
                          self.caption(caption, DS.BLUE if boost else None),
                          DS.BLUE if active else None, width=3 if active else 2,
                          radius=6)
        if d is None:
            return
        pct = max(0.0, min(1.0, d.ers_stored_energy))
        level = self.level_colour(pct, self._low, self._warn)
        colour = DS.BLUE if boost else level
        inner_top = body.y + 9
        inner_h = body.height - 9 - 5
        cy = inner_top + inner_h // 2

        fig = text(self._fig, f"{pct * 100:.0f}%", DS.TEXT if level == DS.GREEN else level)
        fi = _ink_rect(fig)
        x = body.x + 12
        surface.blit(fig, (x, cy - fi.centery))
        cells_x = x + max(fig.get_width(), self._fig.size("100%")[0]) + 10

        # Flow at the right end; its space is kept whether shown or not, so
        # the cells do not jump as the car switches between the two.
        flow_w = self._flow_font.size("HARVEST")[0] + 22
        cells_r = body.right - 10 - flow_w
        if d.ers_flow in ("deploy", "harvest"):
            # Harvesting is charging: green, which also keeps blue for boost.
            fc = DS.AMBER if d.ers_flow == "deploy" else DS.GREEN
            word = text(self._flow_font, d.ers_flow.upper(), fc, 1.0)
            wi = _ink_rect(word)
            wx = body.right - 10 - word.get_width()
            surface.blit(word, (wx, cy - wi.centery))
            s_, tx = 5, wx - 16
            tri = ([(tx, cy - s_ + 1), (tx + 2 * s_, cy - s_ + 1), (tx + s_, cy + s_)]
                   if d.ers_flow == "deploy" else
                   [(tx, cy + s_ - 1), (tx + 2 * s_, cy + s_ - 1), (tx + s_, cy - s_)])
            pygame.draw.polygon(surface, fc, tri)

        n = self._segments
        lit = int(round(pct * n))
        zone = int(round(self._low * n))
        # Four blocks of five: a wider gap at a quarter, a half and three
        # quarters marks the level without drawing anything over the cells.
        gap, block_gap = 3, 10
        quarters = {n // 4, n // 2, 3 * n // 4} if n % 4 == 0 else set()
        gaps = [block_gap if k in quarters else gap for k in range(1, n)]
        w = (cells_r - cells_x - sum(gaps)) / n
        if w < 3:
            return
        cell_h = max(6, inner_h - 4)
        top = cy - cell_h // 2
        x0 = float(cells_x)
        for k in range(n):
            r = pygame.Rect(int(x0), top, int(round(x0 + w)) - int(x0), cell_h)
            if k < lit:
                pygame.draw.rect(surface, colour, r, border_radius=2)
            else:
                edge = DS._lerp(DS.BG, DS.RED, 0.55) if k < zone else DS.BORDER2
                pygame.draw.rect(surface, edge, r, width=1, border_radius=2)
            x0 += w + (gaps[k] if k < n - 1 else 0)


# ── Energy (F1 boards) ──────────────────────────────────────────────────────

class ERSTileWidget(_GTWidget):
    """Hybrid charge as a percentage and ten segments. `kind` ``ers`` (the
    2025 car: deploy mode in the caption, deployment left this lap) or
    ``battery`` (2026: harvested this lap). `compact` drops the footer and
    puts the segments under the figure, for the bottom row."""

    def __init__(self, x, y, width, height, kind: str = "ers", compact: bool = False,
                 size: int = 40, segments: int = 10):
        super().__init__(x, y, width, height)
        self._kind = kind
        self._compact = bool(compact)
        self._segments = int(segments)
        self._big = fonts.load_display(int(size) if not compact else 28)
        self._foot = fonts.load_display(14)
        self._foot_label = fonts.load_ui(14)

    def draw(self, surface) -> None:
        d = self._data
        if d is None:
            draw_legend_frame(surface, self.rect, self.caption("ERS"))
            return
        r = TS.ers_reading(d, self._kind)
        draw_legend_frame(surface, self.rect, self.caption(r["caption"]))
        pct = r["pct"]
        colour = DS.RED if pct < 0.1 else (DS.AMBER if pct < 0.25 else DS.TEXT)
        big = text(self._big, f"{pct * 100:.0f}%", colour)
        ink = _ink_rect(big)
        pad = 14
        lit = int(round(pct * self._segments))
        if self._compact:
            seg_h = 10
            block = ink.height + 10 + seg_h
            top = self.y + 4 + (self.height - 4 - block) // 2
            surface.blit(big, (self.x + pad, top - ink.y))
            self._draw_flow(surface, d.ers_flow, self.x + pad + big.get_width() + 8,
                            top + ink.height // 2)
            self._draw_segments(surface, pygame.Rect(
                self.x + pad, top + ink.height + 10, self.width - 2 * pad, seg_h), lit,
                d.ers_flow)
            return
        foot_h, gap = 14, 8
        block = ink.height + gap + foot_h
        top = self.y + 4 + (self.height - 4 - block) // 2
        surface.blit(big, (self.x + pad, top - ink.y))
        seg_h = min(24, ink.height)
        flow_x = self.x + pad + big.get_width() + 8
        self._draw_flow(surface, d.ers_flow, flow_x, top + ink.height - seg_h // 2)
        seg_x = flow_x + 18
        self._draw_segments(surface, pygame.Rect(
            seg_x, top + ink.height - seg_h, self.x + self.width - pad - seg_x, seg_h), lit,
            d.ers_flow)
        fy = top + ink.height + gap
        lab = text(self._foot_label, r["foot_label"], DS.TEXT2, 1.0)
        val = text(self._foot, r["foot_value"], DS.TEXT)
        li, vi = _ink_rect(lab), _ink_rect(val)
        surface.blit(lab, (self.x + pad, fy - li.y + (foot_h - li.height)))
        surface.blit(val, (self.x + self.width - pad - val.get_width(),
                           fy - vi.y + (foot_h - vi.height)))

    @staticmethod
    def _flow_colour(flow: str):
        return {"deploy": DS.AMBER, "harvest": DS.BLUE}.get(flow)

    def _draw_flow(self, surface, flow: str, x: int, cy: int) -> None:
        """▼ amber while deploying, ▲ blue while harvesting — drawn, since
        the Pi UI font has no arrow glyphs. Nothing when neither."""
        colour = self._flow_colour(flow)
        if colour is None:
            return
        s = 5
        tri = ([(x, cy - s + 1), (x + 2 * s, cy - s + 1), (x + s, cy + s)]
               if flow == "deploy" else
               [(x, cy + s - 1), (x + 2 * s, cy + s - 1), (x + s, cy - s)])
        pygame.draw.polygon(surface, colour, tri)

    def _draw_segments(self, surface, r: pygame.Rect, lit: int, flow: str = "") -> None:
        n = self._segments
        on = self._flow_colour(flow) or DS.GREEN
        gap = 4
        w = (r.width - gap * (n - 1)) / n
        if w < 2:
            return
        for k in range(n):
            c = on if k < lit else _SEG_OFF
            pygame.draw.rect(surface, c, (int(r.x + k * (w + gap)), r.y, int(w), r.height),
                             border_radius=3 if w >= 12 else 1)


# ── Sectors ─────────────────────────────────────────────────────────────────

class SectorTileWidget(_GTWidget):
    """S1–S3 of the lap under way, each against the best of the session."""

    def __init__(self, x, y, width, height):
        super().__init__(x, y, width, height)
        # Three rows share the height; the hybrid F1 boards' shorter bottom
        # row (it gives way to the battery strip) gets a smaller figure so
        # the rows do not run into each other.
        row_h = (height - 20) / 3
        self._time_font = fonts.load_display(20 if row_h >= 21 else 17)
        self._delta_font = fonts.load_display(14 if row_h >= 21 else 13)
        self._lab_font = fonts.load_ui(14 if row_h >= 21 else 13)

    def draw(self, surface) -> None:
        draw_legend_frame(surface, self.rect, self.caption("SECTORS"))
        d = self._data
        if d is None:
            return
        rows = TS.sector_rows(d, self._session)
        pad_top, pad_bot = 12, 8
        row_h = (self.height - pad_top - pad_bot) / 3
        for k, (t, delta, colour) in enumerate(rows):
            cy = self.y + pad_top + row_h * k + row_h / 2
            lab = text(self._lab_font, f"S{k + 1}", DS.TEXT2, 1.0)
            val = text(self._time_font, f"{t:.3f}" if t else TS.DASH,
                       role(colour) if t else DS.TEXT2)
            vink = _ink_rect(val)
            base = int(cy + vink.height / 2)
            surface.blit(lab, (self.x + 12, base - _ink_rect(lab).bottom))
            surface.blit(val, (self.x + 40, base - vink.bottom))
            if t and delta is not None:
                ds = text(self._delta_font, TS.fmt_signed(delta, 2), role(colour))
                surface.blit(ds, (self.x + self.width - 12 - ds.get_width(),
                                  base - _ink_rect(ds).bottom))


# ── Driver aids ─────────────────────────────────────────────────────────────

class AidsTileWidget(_GTWidget):
    """TC · ABS · MAP as three small framed cells. None of the GT games
    reports them yet (Forza and PC2 send no assist levels), so a game with
    none shows `fallback` — an ordinary tile — instead of three dashes."""

    _BORDERS = {"TC": "BLUE", "ABS": "AMBER", "MAP": None}

    def __init__(self, x, y, width, height, fallback=("tyre_wear", "top_speed"),
                 fallback_size: int = 28):
        super().__init__(x, y, width, height)
        self._fallback = TileWidget(x, y, width, height, sources=list(fallback),
                                    size=fallback_size)
        self._val_font = fonts.load_display(32)

    def set_session(self, session) -> None:
        super().set_session(session)
        self._fallback.set_session(session)

    def update(self, telemetry) -> None:
        super().update(telemetry)
        self._fallback.update(telemetry)

    def draw(self, surface) -> None:
        d = self._data
        cells = TS.aid_cells(d) if d is not None else []
        if not cells:
            self._fallback.draw(surface)
            return
        gap = 6
        w = (self.width - gap * (len(cells) - 1)) / len(cells)
        for k, (name, value) in enumerate(cells):
            r = pygame.Rect(int(self.x + k * (w + gap)), self.y, int(w), self.height)
            border_name = self._BORDERS.get(name)
            border = getattr(DS, border_name) if border_name else _MAP_ORANGE
            draw_legend_frame(surface, r, self.caption(name), border)
            v = text(self._val_font, value, DS.TEXT)
            ink = _ink_rect(v)
            surface.blit(v, (r.centerx - ink.centerx, r.centery + 3 - ink.centery))


# ── Standings ───────────────────────────────────────────────────────────────

class StandingsTileWidget(_GTWidget):
    """The qualifying order around you: P1, then the cars either side of
    your position, each with team colour, race number, name and best lap.
    P1's time is purple, your row is highlighted, and a gap marker shows
    where positions are skipped. Needs a game that sends the field (F1)."""

    _SEP_H = 8

    def __init__(self, x, y, width, height, caption: str = "STANDINGS"):
        super().__init__(x, y, width, height)
        self._caption = caption
        self._row_font = fonts.load_display(15)
        self._lab_font = fonts.load_ui(14)

    def draw(self, surface) -> None:
        draw_legend_frame(surface, self.rect, self.caption(self._caption))
        d = self._data
        if d is None:
            return
        parts = (getattr(self._session, "participants", None) or d.participants or [])
        x0, x1 = self.x + 10, self.x + self.width - 10
        y = self.y + 16
        pos_w = text(self._row_font, "P22", DS.TEXT).get_width()
        name_x = x0 + 4 + pos_w + 8
        for label, x, right in (("POS", x0 + 4, False), ("DRIVER", name_x, False),
                                ("BEST", x1, True)):
            s = text(self._lab_font, label, DS.TEXT2, 1.0)
            surface.blit(s, (x - s.get_width() if right else x, y))
        y += 20
        pygame.draw.line(surface, DS.BORDER2, (x0, y), (x1, y))
        y += 5
        row_h = 22
        avail = self.y + self.height - 8 - y
        max_rows = max(1, (avail - self._SEP_H) // row_h)
        rows = TS.standings_rows(parts, d.position, max_rows)
        if not rows:
            s = text(self._lab_font, "NO TIMES YET", DS.TEXT2, 1.0)
            ink = _ink_rect(s)
            surface.blit(s, (self.rect.centerx - ink.centerx, y + avail // 2 - ink.centery))
            return
        time_w = text(self._row_font, "1:47.655", DS.TEXT).get_width()
        for pos, entry, gap_before in rows:
            if gap_before:
                for k in range(3):
                    pygame.draw.circle(surface, DS.TEXT4, (name_x + 4 + k * 8, y + 3), 1)
                y += self._SEP_H
            me = pos == d.position
            mid = y + row_h // 2
            if me:
                pygame.draw.rect(surface, DS.PANEL3,
                                 (self.x + 5, y, self.width - 10, row_h), border_radius=4)
            pc = DS.PURPLE if pos == 1 else (DS.AMBER if me else DS.TEXT2)
            ps = text(self._row_font, f"P{pos}", pc)
            surface.blit(ps, (x0 + 4, mid - _ink_rect(ps).centery))
            x = name_x
            colour = (entry or {}).get("team_colour")
            if colour:
                pygame.draw.circle(surface, colour, (x + 4, mid), 4)
                x += 13
            num = (entry or {}).get("race_number", 0)
            if num:
                ns = text(self._row_font, str(num), DS.AMBER if me else DS.TEXT2)
                surface.blit(ns, (x, mid - _ink_rect(ns).centery))
                x += ns.get_width() + 5
            name = ((entry or {}).get("name") or "---").upper()
            room = x1 - time_w - 8 - x
            while name and self._row_font.size(name)[0] > room:
                name = name[:-1]
            nm = text(self._row_font, name, DS.TEXT)
            surface.blit(nm, (x, mid - _ink_rect(nm).centery))
            best = (entry or {}).get("best_lap", 0.0) or 0.0
            tc = DS.PURPLE if pos == 1 and best else (DS.AMBER if me else
                                                      (DS.TEXT if best else DS.TEXT2))
            ts = text(self._row_font, TS.fmt_lap(best), tc)
            surface.blit(ts, (x1 - ts.get_width(), mid - _ink_rect(ts).centery))
            y += row_h


# ── Lap history ─────────────────────────────────────────────────────────────

class LapHistoryTileWidget(_GTWidget):
    """The last few laps with their sectors, newest first; invalid laps red,
    the session's best lap and best sectors purple, the theoretical best
    underneath."""

    def __init__(self, x, y, width, height, rows: int = 5):
        super().__init__(x, y, width, height)
        self._rows = int(rows)
        self._lab_font = fonts.load_ui(14)
        self._row_font, self._cols = self._fit_columns()

    # The narrowest gap between two columns worth having; below it the
    # figures read as one string, so the font steps down instead.
    _MIN_GAP = 16

    def _fit_columns(self):
        """The row font and the column anchors (# left edge, then the right
        edges of S1, S2, S3 and TIME), from the widest figure each column
        holds in that font, with the spare width shared out evenly between
        the columns rather than left to the lap-number column."""
        x0, x1 = self.x + 10, self.x + self.width - 10
        for size in (16, 15, 14, 13):
            f = fonts.load_display(size)
            w_num, w_sec, w_time = (f.size(s)[0] for s in ("99", "47.655", "1:47.655"))
            gap = (x1 - x0 - 4 - w_num - 3 * w_sec - w_time) / 4
            if gap >= self._MIN_GAP:
                break
        gap = max(4.0, gap)
        r1 = x0 + 4 + w_num + gap + w_sec
        cols = [x0 + 4, r1, r1 + gap + w_sec, r1 + 2 * (gap + w_sec),
                r1 + 2 * (gap + w_sec) + gap + w_time]
        return f, [int(round(c)) for c in cols]

    def draw(self, surface) -> None:
        draw_legend_frame(surface, self.rect, self.caption(f"LAST {self._rows} LAPS"))
        d = self._data
        if d is None:
            return
        table = TS.lap_table(self._session, self._rows,
                             getattr(self._data, "game", "") if self._data else "")
        x0, x1 = self.x + 10, self.x + self.width - 10
        cols = self._cols
        y = self.y + 16
        for k, h in enumerate(("#", "S1", "S2", "S3", "TIME")):
            s = text(self._lab_font, h, DS.TEXT2, 1.0)
            surface.blit(s, (cols[k] - (0 if k == 0 else s.get_width()), y))
        y += 20
        pygame.draw.line(surface, DS.BORDER2, (x0, y), (x1, y))
        y += 6
        foot_h = 26
        row_h = max(14, min(24, (self.y + self.height - foot_h - 6 - y) // max(1, self._rows)))
        for row in table["rows"]:
            for k, (value, colour) in enumerate(row):
                s = text(self._row_font, value, role(colour))
                surface.blit(s, (cols[k] - (0 if k == 0 else s.get_width()), y))
            y += row_h
        fy = self.y + self.height - foot_h
        pygame.draw.line(surface, DS.BORDER2, (x0, fy), (x1, fy))
        lab = text(self._lab_font, "THEORETICAL BEST", DS.TEXT2, 1.0)
        surface.blit(lab, (x0, fy + 6))
        theo = table["theoretical"]
        v = text(self._row_font, TS.fmt_lap(theo), role("purple") if theo else DS.TEXT2)
        surface.blit(v, (x1 - v.get_width(), fy + 5))
