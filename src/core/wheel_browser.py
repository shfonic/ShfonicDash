"""
Wheel settings browser — the force-feedback crib sheet (WHEEL button on the
game menu, hidden unless `show_wheel_settings` is on).

The wheel holds five on-board profiles and the driver plays more games than
that, so anything outside those five is dialled in by hand at the start of
every session. This is the sheet you read while doing it, on the screen that
is already in front of you in the cockpit.

Two things follow from that, and shape the screen:

  * **It is not tied to the games the dashboard supports.** The games you need
    it for are precisely the ones NOT in your five slots — mostly the
    occasional ones, which are mostly games the Dash has no telemetry source
    for at all. So this lists every game on the sheet, whether or not the Dash
    can see it.
  * **Games that need typing in come first.** "Do I have to set this one up?"
    is the question being asked, so the unassigned games sort to the top and
    the five on the wheel sit below them wearing their slot number.
  * **Your own games come first of all.** The list is the manufacturer's, so
    most of it is games you don't own — and a game you don't own never needs
    dialling in. Starring one (MY GAMES in the slot picker) lifts it into a
    section of its own at the top; the rest of the table stays below as the
    reference it is, for the day you do buy one.

Tapping a row opens a **slot picker** — the five slots listed with whatever is
in each — and tapping a slot puts the game there. Two taps, and the slot number
comes from you, because it comes from the wheel: you know it's slot 3 because
that is where you saved it.

(It cycled through the slots on a tap in v0.114.0. That fought the main job it
exists for. Recording a wheel that is *already* set up meant tapping the second
game twice and the fifth five times, and every pass through an occupied number
silently evicted whatever held it — so filling five slots knocked out four
games on the way. A slot still holds exactly one game, but the eviction is now
something you can see coming: the picker names the current occupant.)

Everything else — values, notes, games the manufacturer never listed — is
edited in config.json; see core/wheel_settings.py for the shape.

Same interaction grammar as the history/trophies browsers: ScrollPane, a
‹ MENU pill, ESC to leave.
"""

import logging
import math

import pygame

from core.flip import flip_pos, flip_surface
from core.history_browser import ScrollPane, _ellipsize

log = logging.getLogger(__name__)


def _star_points(cx: float, cy: float, r: float) -> list:
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    return pts


def _draw_star(surface: pygame.Surface, cx: float, cy: float, r: float,
               colour, filled: bool = True) -> None:
    """A five-point star, drawn rather than typed.

    The Pi's UI font has no U+2605 — an unsubstituted star is a tofu box — and
    this is the one mark on the screen that has to read at a glance, so it is
    geometry. Anti-aliased through gfxdraw where available, like the chamfers.
    """
    from dashboard.widgets import design_system as DS
    pts = [(int(round(x)), int(round(y))) for x, y in _star_points(cx, cy, r)]
    gfx = getattr(DS, "_gfx", None)
    if filled:
        if gfx is not None:
            gfx.filled_polygon(surface, pts, colour)
            gfx.aapolygon(surface, pts, colour)
        else:
            pygame.draw.polygon(surface, colour, pts)
    else:
        if gfx is not None:
            gfx.aapolygon(surface, pts, colour)
        else:
            pygame.draw.polygon(surface, colour, pts, 1)


class WheelBrowser:
    """Blocking reference-sheet loop over the wheel settings table."""

    W, H    = 800, 480
    HDR_H   = 64
    PAD     = 16
    ROW_H   = 52
    ROW_GAP = 6
    SEC_H   = 34

    def __init__(self, screen: pygame.Surface, config: dict,
                 flip: bool = False):
        from dashboard.widgets.fonts import load_ui
        self._screen = screen
        self._config = config
        self._flip   = flip
        self._f_hdr  = load_ui(16)
        self._f_name = load_ui(15)
        self._f_val  = load_ui(15)
        self._f_sub  = load_ui(12)
        self._picker  = None   # game row whose slot picker is open, or None
        self._rows    = []     # ('section', label) | ('game', row)
        self._fields  = []
        self._meta    = {}
        self._pane    = ScrollPane(self.H - self._list_top())

    def _list_top(self) -> int:
        """First scrollable pixel — below the header AND the pinned column
        headings, which are drawn in their own band and never scroll."""
        return self.HDR_H + self.SEC_H

    # ── data ─────────────────────────────────────────────────────────────

    def _load(self) -> None:
        from core import wheel_settings
        self._fields = wheel_settings.fields()
        self._meta   = wheel_settings.meta()
        games = wheel_settings.games(self._config)

        self._rows = []
        mine       = [g for g in games if g["favourite"] and not g["slot"]]
        others     = [g for g in games if not g["favourite"] and not g["slot"]]
        on_wheel   = [g for g in games if g["slot"]]
        if mine:
            self._rows.append(("section", "MY GAMES — SET UP BY HAND"))
            self._rows += [("game", g) for g in mine]
        if others:
            # Without any starred games this is simply the old single list, so
            # a driver who never uses favourites sees exactly what they did.
            self._rows.append(("section",
                               "EVERY OTHER GAME" if mine else "SET UP BY HAND"))
            self._rows += [("game", g) for g in others]
        if on_wheel:
            self._rows.append(("section",
                               f"ON THE WHEEL — {len(on_wheel)} OF "
                               f"{wheel_settings.SLOTS} SLOTS"))
            self._rows += [("game", g) for g in on_wheel]
        self._pane.set_content_height(self._content_height())

    def _content_height(self) -> int:
        h = self.ROW_GAP
        for kind, _ in ((r[0], r[1]) for r in self._rows):
            h += self.SEC_H if kind == "section" else self.ROW_H + self.ROW_GAP
        return h + 16

    # ── loop ─────────────────────────────────────────────────────────────

    def run(self) -> str:
        """Blocking loop. Returns "menu" (back) or "quit"."""
        self._load()
        clock = pygame.time.Clock()
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return "quit"
                if event.type == pygame.KEYDOWN \
                        and event.key == pygame.K_ESCAPE:
                    if self._picker is not None:
                        self._picker = None      # ESC closes the modal first
                        continue
                    return "menu"
                # While the picker is open it takes the pointer outright — a
                # drag must not scroll the list behind it.
                if self._picker is not None:
                    if event.type == pygame.MOUSEBUTTONUP:
                        self._on_picker_tap(flip_pos(event.pos, self._flip))
                    continue
                if event.type == pygame.MOUSEBUTTONDOWN:
                    self._pane.press(flip_pos(event.pos, self._flip))
                elif event.type == pygame.MOUSEMOTION:
                    self._pane.motion(flip_pos(event.pos, self._flip))
                elif event.type == pygame.MOUSEBUTTONUP:
                    tap = self._pane.release(flip_pos(event.pos, self._flip))
                    if tap is not None:
                        action = self._on_tap(tap)
                        if action is not None:
                            return action
            self._draw()
            if self._picker is not None:
                self._draw_picker()
            flip_surface(self._screen, self._flip)
            pygame.display.flip()
            clock.tick(30)

    def _on_tap(self, pos) -> str | None:
        if self._back_rect().collidepoint(pos):
            return "menu"
        row = self._row_at(pos)
        if row is not None:
            self._picker = row
        return None

    def _on_picker_tap(self, pos) -> None:
        """A tap while the slot picker is open: choose a slot, star the game,
        or dismiss."""
        from core import wheel_settings
        if self._fav_rect().collidepoint(pos):
            # Owning a game and having it on the wheel are separate facts, so
            # this toggles in place and leaves the picker open — star it, then
            # say which slot it's in, in one visit.
            name = self._picker["name"]
            wheel_settings.set_favourite(self._config, name,
                                         not self._picker["favourite"])
            self._load()
            self._picker = next((i for k, i in self._rows
                                 if k == "game" and i["name"] == name), None)
            return
        for slot, rect in self._picker_rects():
            if rect.collidepoint(pos):
                wheel_settings.set_slot(self._config, self._picker["name"], slot)
                self._picker = None
                self._load()      # re-sorts: the row moves to its new group
                return
        if not self._picker_panel().collidepoint(pos):
            self._picker = None   # tap outside the panel dismisses, changing nothing

    def _row_at(self, pos):
        """The game row under a tap, or None (sections and gaps aren't rows)."""
        y = self._list_top() + self.ROW_GAP - self._pane.offset
        for kind, item in self._rows:
            if kind == "section":
                y += self.SEC_H
                continue
            if y <= pos[1] <= y + self.ROW_H:
                return item
            y += self.ROW_H + self.ROW_GAP
        return None

    def _back_rect(self) -> pygame.Rect:
        return pygame.Rect(16, 14, 104, 36)

    # ── slot picker ──────────────────────────────────────────────────────

    PICK_W, PICK_ROW, FAV_GAP = 460, 46, 12

    def _picker_panel(self) -> pygame.Rect:
        from core import wheel_settings
        rows = wheel_settings.SLOTS + 1          # five slots + "not on the wheel"
        h = 58 + rows * self.PICK_ROW + self.FAV_GAP + self.PICK_ROW + 16
        return pygame.Rect((self.W - self.PICK_W) // 2, (self.H - h) // 2,
                           self.PICK_W, h)

    def _fav_rect(self) -> pygame.Rect:
        """The MY GAMES toggle, set apart under the slot choices — it answers
        a different question from the five above it."""
        if self._picker is None:
            return pygame.Rect(0, 0, 0, 0)
        panel = self._picker_panel()
        last = self._picker_rects()[-1][1]
        return pygame.Rect(panel.x + 12, last.bottom + self.FAV_GAP,
                           panel.width - 24, self.PICK_ROW - 4)

    def _picker_rects(self) -> list:
        """[(slot, rect)] for the choices — slots 1..N then 0 (= remove)."""
        from core import wheel_settings
        panel = self._picker_panel()
        out, y = [], panel.y + 58
        for slot in list(range(1, wheel_settings.SLOTS + 1)) + [0]:
            out.append((slot, pygame.Rect(panel.x + 12, y,
                                          panel.width - 24, self.PICK_ROW - 4)))
            y += self.PICK_ROW
        return out

    def _draw_picker(self) -> None:
        from dashboard.widgets import design_system as DS
        from core import wheel_settings
        s = self._screen
        # Dim what's behind: the choice is modal, and the list underneath is
        # about to re-sort itself around whatever is picked.
        veil = pygame.Surface((self.W, self.H))
        veil.set_alpha(190)
        veil.fill(DS.BG)
        s.blit(veil, (0, 0))

        panel = self._picker_panel()
        DS.draw_chamfered(s, panel, DS.BORDER, (0, 18, 0, 18), glass=True)

        title = _ellipsize(self._f_name, self._picker["name"], panel.width - 32)
        t = self._f_name.render(title, True, DS.TEXT)
        s.blit(t, (panel.x + 16, panel.y + 14))
        cap = self._f_sub.render("PUT IT IN WHICH WHEEL SLOT?", True, DS.TEXT3)
        s.blit(cap, (panel.x + 16, panel.y + 36))

        # Who holds each slot right now, so replacing one is a visible choice
        # rather than something you discover afterwards.
        holder = {v: k for k, v in wheel_settings.slots(self._config).items()}
        mine = self._picker["slot"]
        for slot, rect in self._picker_rects():
            current = slot and slot == mine
            accent = DS.GREEN if current else DS.BORDER
            DS.draw_chamfered(s, rect, accent, (0, 12, 0, 12),
                              width=2 if current else 1, glass=current)
            if slot:
                label = f"SLOT {slot}"
                who = holder.get(slot, "")
                if current:
                    sub = "currently here"
                elif who:
                    sub = f"replaces {who}"
                else:
                    sub = "empty"
            else:
                label = "NOT ON THE WHEEL"
                sub = "dial it in by hand" if mine else "where it is now"
            lb = self._f_val.render(label, True,
                                    DS.TEXT if slot or not mine else DS.TEXT2)
            s.blit(lb, (rect.x + 14, rect.centery - lb.get_height() // 2))
            sb = self._f_sub.render(_ellipsize(self._f_sub, sub, 230), True,
                                    DS.AMBER if sub.startswith("replaces")
                                    else DS.TEXT4)
            s.blit(sb, sb.get_rect(midright=(rect.right - 14, rect.centery)))

        # Owning the game is a separate fact from having it on the wheel — most
        # of the sheet is games you don't own — so its toggle sits apart below
        # the five, and tapping it leaves the picker open.
        fav = self._fav_rect()
        pygame.draw.line(s, DS.BORDER, (fav.x, fav.y - self.FAV_GAP // 2),
                         (fav.right, fav.y - self.FAV_GAP // 2))
        on = bool(self._picker["favourite"])
        DS.draw_chamfered(s, fav, DS.AMBER if on else DS.BORDER, (0, 12, 0, 12),
                          width=2 if on else 1, glass=on)
        _draw_star(s, fav.x + 26, fav.centery, 9,
                   DS.AMBER if on else DS.TEXT4, filled=on)
        lb = self._f_val.render("ONE OF MY GAMES" if on else "NOT ONE OF MY GAMES",
                                True, DS.TEXT if on else DS.TEXT2)
        s.blit(lb, (fav.x + 44, fav.centery - lb.get_height() // 2))
        note = "top of the sheet" if on else "tap to lift it to the top"
        nb = self._f_sub.render(note, True, DS.TEXT4)
        s.blit(nb, nb.get_rect(midright=(fav.right - 14, fav.centery)))

    # ── drawing ──────────────────────────────────────────────────────────

    def _col_x(self) -> list:
        """Left edge of each value column, right-aligned block on the row."""
        n = len(self._fields)
        right = self.W - self.PAD - 12
        width = 92
        start = right - n * width
        return [start + i * width for i in range(n)]

    def _draw(self) -> None:
        from dashboard.widgets import design_system as DS
        s = self._screen
        s.fill(DS.BG)
        m = self._meta
        right = " · ".join(b for b in (m.get("wheel"), m.get("platform")) if b)
        self._draw_header("WHEEL SETTINGS", right)
        self._draw_columns()

        clip = s.get_clip()
        top = self._list_top()
        s.set_clip(pygame.Rect(0, top, self.W, self.H - top))
        y = top + self.ROW_GAP - self._pane.offset
        for kind, item in self._rows:
            if kind == "section":
                if top - self.SEC_H < y < self.H:
                    sec = self._f_sub.render(item, True, DS.TEXT3)
                    s.blit(sec, (self.PAD + 12, y + 12))
                y += self.SEC_H
            else:
                if top - self.ROW_H < y < self.H:
                    self._draw_row(item, y)
                y += self.ROW_H + self.ROW_GAP
        s.set_clip(clip)

    def _draw_columns(self) -> None:
        """Column headings, pinned under the header — the values are a table
        of five unlabelled numbers otherwise, which is unreadable."""
        from dashboard.widgets import design_system as DS
        s = self._screen
        y = self.HDR_H + 10
        for x, (_, label) in zip(self._col_x(), self._fields):
            lbl = self._f_sub.render(label, True, DS.TEXT4)
            s.blit(lbl, lbl.get_rect(midright=(x + 84, y + 8)))

    def _draw_row(self, row: dict, y: int) -> None:
        from dashboard.widgets import design_system as DS
        s = self._screen
        on_wheel = bool(row["slot"])
        accent = DS.GREEN if on_wheel else DS.BORDER
        rect = pygame.Rect(self.PAD, y, self.W - self.PAD * 2, self.ROW_H)
        DS.draw_chamfered(s, rect, accent, (0, 14, 0, 14),
                          width=2 if on_wheel else 1, glass=on_wheel)

        # Slot chip — the whole point of the sheet at a glance: a number means
        # it's already on the wheel, a dash means you're typing it in.
        chip = pygame.Rect(rect.x + 10, rect.centery - 13, 30, 26)
        if on_wheel:
            pygame.draw.rect(s, DS.GREEN, chip, border_radius=4)
            n = self._f_val.render(str(row["slot"]), True, DS.BG)
        else:
            pygame.draw.rect(s, DS.BORDER, chip, width=1, border_radius=4)
            n = self._f_sub.render("—", True, DS.TEXT4)
        s.blit(n, n.get_rect(center=chip.center))

        cols = self._col_x()
        name_x = chip.right + 12
        if row["favourite"]:
            # One of the driver's own. It carries into the ON THE WHEEL section
            # too, where the grouping no longer says it.
            _draw_star(s, name_x + 7, rect.y + 17, 7, DS.AMBER)
            name_x += 22
        name_limit = cols[0] - name_x - 12
        name = _ellipsize(self._f_name, row["name"], name_limit)
        nm = self._f_name.render(name, True,
                                 DS.TEXT if on_wheel or row["favourite"]
                                 else DS.TEXT2)
        s.blit(nm, (name_x, rect.y + 8))

        # A note (or the marks for a personal value) goes under the name — the
        # published numbers are a starting point, and which of these are yours
        # rather than the manufacturer's is exactly what you want to know.
        marks = []
        if row["custom"]:
            marks.append("MINE")
        elif row["overridden"]:
            marks.append("EDITED")
        sub = "  ·  ".join(marks + ([row["note"]] if row["note"] else []))
        if sub:
            sub = _ellipsize(self._f_sub, sub, name_limit)
            sb = self._f_sub.render(sub, True,
                                    DS.AMBER if marks else DS.TEXT4)
            s.blit(sb, (name_x, rect.y + 30))

        for x, (key, _) in zip(cols, self._fields):
            value = row.get(key) or "—"
            colour = DS.TEXT if value != "—" else DS.TEXT4
            v = self._f_val.render(_ellipsize(self._f_val, value, 84), True,
                                   colour)
            s.blit(v, v.get_rect(midright=(x + 84, rect.centery)))

    def _draw_header(self, title: str, right: str = "") -> None:
        from dashboard.widgets import design_system as DS
        s = self._screen
        back = self._back_rect()
        pygame.draw.rect(s, DS.BORDER, back, width=1,
                         border_radius=back.height // 2)
        lbl = self._f_sub.render("‹  MENU", True, DS.TEXT3)
        s.blit(lbl, lbl.get_rect(center=back.center))
        limit = self.W - 16 - (self._f_sub.size(right)[0] + 24 if right else 0)
        title = _ellipsize(self._f_hdr, title, limit - (back.right + 16))
        t = self._f_hdr.render(title, True, DS.TEXT)
        s.blit(t, (back.right + 16, back.centery - t.get_height() // 2))
        if right:
            r = self._f_sub.render(right, True, DS.TEXT3)
            s.blit(r, r.get_rect(midright=(self.W - 16, back.centery)))
        pygame.draw.line(s, DS.BORDER, (0, self.HDR_H - 1),
                         (self.W, self.HDR_H - 1))
