"""Garage view — the field while you sit in the box (F1 25/26, practice and
qualifying).

Comes up when the driver taps past the SESSION SO FAR card, in the same modal
slot, and stays live: a map of where everyone is, the timing order with your
row and the qualifying cutoff marked, and a few evidence-only engineering
notes (`core.garage_data`). Dismissed by a tap or by driving away, exactly
like the card before it.

Cars on the map are coloured by team and dimmed by what they are doing — a
flying lap is bright, an out- or in-lap is dim, a car in its garage is not
drawn at all — so the traffic picture reads before any number does.

Redrawn at 4 Hz into a cached frame. The Pi 3 renders the dashboard at 60 fps,
and a garage screen that re-rendered sixty lines of text every frame would
spend most of that budget on a picture that changes a few times a second.
"""

import pygame

from core.garage_data import (STATUS_FLYING, STATUS_GARAGE, STATUS_IN_LAP,
                              STATUS_OUT_LAP, build_garage, fmt_gap, fmt_lap)
from dashboard.widgets import design_system as DS
from dashboard.widgets.fonts import load_ui
from dashboard.widgets.track_map import bounds_of, fit, load_map, project
from sessionlog import trackmap

_REDRAW_MS = 250

_SEGMENT_NAMES = {5: "Q1", 6: "Q2", 7: "Q3", 10: "SQ1", 11: "SQ2", 12: "SQ3"}


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60}:{s % 60:02d}"


class GarageView:
    """Modal garage screen. Same surface as the summary card — `render`,
    `tap` (True = dismiss) — plus `live_update`, which the App loop feeds
    each frame because, unlike the cards, this screen is live."""

    def __init__(self, width: int, height: int):
        self.w, self.h = width, height
        self._frame = pygame.Surface((width, height), depth=24)
        self._next_draw = 0
        self._data = None
        self._session = None
        self._map_key = None
        self._map_fit = None
        self._edges: list = []
        self._pit: list = []
        self._orientation = 0.0
        self._f_cap = load_ui(22)
        self._f_row = load_ui(17)
        self._f_hdr = load_ui(12)
        self._f_note = load_ui(18)
        self._f_hint = load_ui(13)

        self._map_rect = pygame.Rect(12, 52, 364, 262)
        self._table_rect = pygame.Rect(388, 52, 400, 262)
        self._notes_rect = pygame.Rect(16, 324, width - 32, height - 324 - 28)

    # ── modal interface ──────────────────────────────────────────────────

    def live_update(self, data, session=None) -> None:
        self._data = data
        self._session = session

    def tap(self, pos) -> bool:
        return True

    def render(self, surface: pygame.Surface) -> None:
        now = pygame.time.get_ticks()
        if self._data is not None and now >= self._next_draw:
            self._next_draw = now + _REDRAW_MS
            self._draw(self._frame)
        surface.blit(self._frame, (0, 0))

    # ── drawing ──────────────────────────────────────────────────────────

    def _draw(self, s: pygame.Surface) -> None:
        d = self._data
        sess = self._session
        s.fill(DS.BG)

        g = build_garage(
            getattr(d, "participants", None)
            or (sess.participants if sess is not None else []),
            player_idx=int(getattr(d, "player_idx", -1)),
            position=int(getattr(d, "position", 0) or 0),
            total_cars=int(getattr(d, "total_cars", 0) or 0),
            session_type_raw=int(getattr(d, "session_type_raw", -1)),
            own_best=float(getattr(sess, "best_lap", 0.0) or 0.0) if sess else 0.0,
            theoretical=float(getattr(sess, "theoretical_best", 0.0) or 0.0)
            if sess else 0.0,
        )

        self._draw_header(s, d)
        self._draw_map(s, d, g)
        self._draw_table(s, g)
        self._draw_notes(s, g["notes"])
        hint = self._f_hint.render("TAP TO RETURN  ·  DRIVE AWAY TO CLOSE",
                                   True, DS.TEXT3)
        s.blit(hint, hint.get_rect(midbottom=(self.w // 2, self.h - 8)))

    def _draw_header(self, s, d) -> None:
        pygame.draw.rect(s, DS.PANEL, (0, 0, self.w, 44))
        kind = (getattr(d, "session_type", "") or "").upper()
        seg = _SEGMENT_NAMES.get(int(getattr(d, "session_type_raw", -1)), "")
        cap = "GARAGE  ·  " + (f"QUALIFYING {seg}" if kind == "QUALIFYING" and seg
                               else kind or "SESSION")
        t = self._f_cap.render(cap, True, DS.AMBER)
        s.blit(t, (16, (44 - t.get_height()) // 2))
        left = float(getattr(d, "session_time_remaining", 0.0) or 0.0)
        if left > 0:
            r = self._f_cap.render(f"{_clock(left)} LEFT", True, DS.TEXT)
            s.blit(r, r.get_rect(midright=(self.w - 16, 22)))

    # map

    def _load_map(self, d) -> None:
        key = (getattr(d, "game", ""), getattr(d, "track", ""),
               getattr(d, "car_class", ""))
        if key == self._map_key:
            return
        self._map_key = key
        self._map_fit, self._edges, self._pit = None, [], []
        tmap = load_map(key[0], key[1])
        if not tmap:
            return
        self._orientation = trackmap.orientation_deg(tmap)
        rot = lambda pts: trackmap.rotate_xz(pts or [], self._orientation)
        left, right = rot(tmap.get("left_edge")), rot(tmap.get("right_edge"))
        line = rot(trackmap.resolve_line(tmap, key[0], key[2]).get("racing_line"))
        pit = rot(tmap.get("pit_lane"))
        bounds = bounds_of(left, right, line, pit)
        if bounds is None:
            return
        self._map_fit = fit(self._map_rect.inflate(-16, -16), bounds)
        self._edges = [[project(self._map_fit, *p) for p in e]
                       for e in (left, right) if len(e) >= 2]
        if not self._edges and len(line) >= 2:
            self._edges = [[project(self._map_fit, *p) for p in line]]
        self._pit = [project(self._map_fit, *p) for p in pit]

    def _draw_map(self, s, d, g) -> None:
        r = self._map_rect
        pygame.draw.rect(s, DS.PANEL, r, border_radius=6)
        self._load_map(d)
        if self._map_fit is None:
            t = self._f_hdr.render("NO TRACK MAP", True, DS.TEXT4)
            s.blit(t, t.get_rect(center=r.center))
            return
        for e in self._edges:
            pygame.draw.lines(s, DS.BORDER2, True, e, 1)
        if len(self._pit) >= 2:
            pygame.draw.lines(s, DS.BORDER, False, self._pit, 1)

        by_idx = {row.get("idx"): row for row in g["rows"] if "idx" in row}
        dots = []
        for o in getattr(d, "opponents_pos", None) or ():
            row = by_idx.get(o.get("idx"))
            status = row.get("driver_status", 4) if row else 4
            if status == STATUS_GARAGE:
                continue
            colour = tuple((row or {}).get("team_colour") or DS.TEXT2)[:3]
            dim = status in (STATUS_OUT_LAP, STATUS_IN_LAP)
            x, z = trackmap.rotate_xz([[o["x"], o["z"]]], self._orientation)[0]
            dots.append((not dim, project(self._map_fit, x, z),
                         _mix(colour, DS.BG, 0.55) if dim else colour,
                         4 if dim else 6))
        # Flying laps on top: they are the cars the driver is looking for.
        for _, pt, colour, rad in sorted(dots, key=lambda t: t[0]):
            pygame.draw.circle(s, colour, pt, rad)
            if rad == 6:
                pygame.draw.circle(s, DS.INK, pt, rad, 1)

        # Legend, bottom-left of the map.
        y = r.bottom - 18
        x = r.x + 10
        for label, colour, rad in (("FLYING", DS.TEXT, 5),
                                   ("OUT / IN", _mix(DS.TEXT, DS.BG, 0.55), 4)):
            pygame.draw.circle(s, colour, (x + 5, y + 6), rad)
            t = self._f_hdr.render(label, True, DS.TEXT3)
            s.blit(t, (x + 14, y))
            x += 14 + t.get_width() + 14

    # table

    def _select(self, rows, max_rows) -> list:
        """P1, then outward from the player, then the cutoff pair — the same
        rule as the qualifying table, plus the line that decides Q1/Q2."""
        if len(rows) <= max_rows:
            return rows
        me = next((i for i, r in enumerate(rows) if r["is_player"]), 0)
        keep = {0, me}
        radius = 0
        while len(keep) < max_rows and radius < len(rows):
            radius += 1
            for i in (me - radius, me + radius):
                if 0 <= i < len(rows) and len(keep) < max_rows:
                    keep.add(i)
        return [rows[i] for i in sorted(keep)]

    def _draw_table(self, s, g) -> None:
        r = self._table_rect
        pygame.draw.rect(s, DS.PANEL, r, border_radius=6)
        pad = 10
        y = r.y + 8
        cols = (("POS", r.x + pad, "l"), ("DRIVER", r.x + pad + 56, "l"),
                ("BEST", r.right - pad - 82, "r"), ("GAP", r.right - pad, "r"))
        for text, x, align in cols:
            t = self._f_hdr.render(text, True, DS.TEXT3)
            s.blit(t, (x, y) if align == "l" else t.get_rect(topright=(x, y)))
        y += 18
        pygame.draw.line(s, DS.BORDER, (r.x + pad, y), (r.right - pad, y))
        y += 4

        row_h = 22
        max_rows = max(1, (r.bottom - 6 - y) // row_h)
        rows = self._select(g["rows"], max_rows)
        if not rows:
            t = self._f_row.render("Waiting for timing…", True, DS.TEXT3)
            s.blit(t, t.get_rect(center=(r.centerx, r.centery)))
            return

        prev = None
        cutoff = g["cutoff"]
        cut_y = None
        for row in rows:
            pos = int(row.get("position") or 0)
            if prev is not None and pos > prev + 1:
                pygame.draw.line(s, DS.BORDER, (r.x + pad + 56, y + 1),
                                 (r.right - pad, y + 1))
            mid = y + row_h // 2
            if row["is_player"]:
                pygame.draw.rect(s, DS.PANEL2,
                                 (r.x + 4, y, r.width - 8, row_h), border_radius=4)
            pc = (DS.MAGENTA if pos == 1 else DS.AMBER if row["is_player"]
                  else DS.TEXT3)
            t = self._f_row.render(f"P{pos}", True, pc)
            s.blit(t, t.get_rect(midleft=(r.x + pad, mid)))

            # Status pip: bright for a flying lap, dim for out/in, none in
            # the garage — the same reading as the map.
            st = row.get("driver_status", 4)
            if st == STATUS_FLYING:
                pygame.draw.circle(s, DS.GREEN, (r.x + pad + 40, mid), 4)
            elif st in (STATUS_OUT_LAP, STATUS_IN_LAP):
                pygame.draw.circle(s, DS.TEXT4, (r.x + pad + 40, mid), 3)

            colour = row.get("team_colour")
            x = r.x + pad + 56
            if colour:
                pygame.draw.rect(s, tuple(colour)[:3], (x, mid - 7, 4, 14))
            x += 9
            name = row.get("name") or "?"
            avail = (r.right - pad - 82 - 74) - x
            while name and self._f_row.size(name)[0] > avail:
                name = name[:-1]
            t = self._f_row.render(name, True, DS.AMBER if row["is_player"] else DS.TEXT)
            s.blit(t, t.get_rect(midleft=(x, mid)))

            best = float(row.get("best_lap") or 0.0)
            t = self._f_row.render(fmt_lap(best), True,
                                   DS.MAGENTA if pos == 1 and best else DS.TEXT)
            s.blit(t, t.get_rect(midright=(r.right - pad - 82, mid)))
            gap = row.get("gap") or 0.0
            gtxt = "" if pos == 1 or not gap else f"+{fmt_gap(gap)}"
            t = self._f_row.render(gtxt, True, DS.TEXT2)
            s.blit(t, t.get_rect(midright=(r.right - pad, mid)))

            y += row_h
            if cutoff and pos == cutoff:
                cut_y = y
            prev = pos

        # The cutoff line, under the last car that goes through. Drawn after
        # every row, or the player's highlight — usually right next to it,
        # since that is where a driver checking the cutoff sits — paints
        # over it.
        if cut_y is not None:
            pygame.draw.line(s, DS.RED, (r.x + 4, cut_y), (r.right - 4, cut_y), 2)

    # notes

    def _draw_notes(self, s, notes) -> None:
        r = self._notes_rect
        t = self._f_hdr.render("ENGINEER", True, DS.TEXT3)
        s.blit(t, (r.x, r.y))
        y = r.y + 18
        for line in notes[:4]:
            words, cur = line.split(), ""
            for w in words:
                trial = (cur + " " + w).strip()
                if self._f_note.size(trial)[0] > r.width and cur:
                    s.blit(self._f_note.render(cur, True, DS.TEXT), (r.x, y))
                    y += 22
                    cur = w
                else:
                    cur = trial
            if cur:
                s.blit(self._f_note.render(cur, True, DS.TEXT), (r.x, y))
                y += 24
            if y > r.bottom - 18:
                break
