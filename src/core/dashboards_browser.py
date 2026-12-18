"""
Dashboards screen — which **theme** each car uses (DASHBOARDS button on the
game menu).

A theme is a family of layouts — Cockpit, Tiles — with one for every
session; the session picks the layout within it, so a race can never open
on a hotlap screen. Laid out as the question is asked — *for this game*,
then *for this car*:

  * game chips across the top (the enabled games; the last one driven first);
  * one section per car class the game can report, holding
      - THEME, for a class with layouts in more than one family, and
      - RACE VIEW, when the theme has more than one race screen (Race,
        Race + Spotter, Track Map, Endurance…).

The rim needs no choice of its own: with the rim connected a theme uses its
rim versions. Each cell names what is in use; an unchosen cell says
AUTOMATIC with what will load. Tapping a cell opens a grid of preview cards,
AUTOMATIC first. Swiping in the car still reaches every layout — this only
sets where a session starts.

Choices are stored by core.dashboard_prefs and read when a session starts.
Same interaction grammar as the wheel/history browsers: ScrollPane, a
‹ MENU pill, ESC to leave (closing the picker first).
"""

import logging

import pygame

from core.flip import flip_pos, flip_surface
from core.history_browser import ScrollPane, _ellipsize

log = logging.getLogger(__name__)


def options(car_class: str, rim: bool = False) -> list:
    """Config paths of this class (and set) — the swipe set: session
    layouts plus alternate views, the lender's for a borrowing class."""
    from core.dashboard_manager import _CONFIGS_DIR, _RIM_DIR, _scan_class
    return _scan_class(car_class, _RIM_DIR if rim else _CONFIGS_DIR)


def automatic(car_class: str, session_type: str, rim: bool = False) -> str | None:
    """The layout auto-resolution would load with no choice in place."""
    from core.dashboard_manager import _resolve_config
    return _resolve_config(car_class, session_type, rim)


def effective_theme(config: dict, car_class: str) -> str:
    """The theme in use: the chosen one, else the automatic race layout's."""
    from core import dashboard_prefs as prefs
    chosen = prefs.entry(prefs.picks(config), car_class)["theme"]
    if chosen:
        return chosen
    auto = automatic(car_class, "race")
    return prefs.layout_family(auto) if auto else ""


def build_rows(game_id: str, config: dict = None) -> list:
    """`[('section', label) | ('row', {...}), ...]` for one game.

    Pure apart from reading the configs directory, so the list the screen
    draws can be tested without a display. A class with nothing to choose —
    one theme and one race screen — is left out.
    """
    from core import dashboard_prefs as prefs
    spec = prefs.GAMES.get(game_id)
    if not spec:
        return []
    rows = []
    for car_class, label in spec["classes"]:
        items = []
        if len(prefs.themes(car_class)) > 1:
            items.append({"car_class": car_class, "kind": "theme"})
        theme = effective_theme(config or {}, car_class)
        if "race" in spec["sessions"] and len(prefs.race_views(car_class, theme)) > 1:
            items.append({"car_class": car_class, "kind": "race_view"})
        if items:
            rows.append(("section", label))
            rows += [("row", i) for i in items]
    return rows


class DashboardsBrowser:
    """Blocking loop over one game's per-class, per-session layout picks."""

    W, H     = 800, 480
    HDR_H    = 64
    CHIP_Y   = 74
    CHIP_H   = 32
    NOTE_Y   = 114           # the line about the rim
    LIST_TOP = 136
    PAD      = 16
    ROW_H    = 48
    ROW_GAP  = 6
    SEC_H    = 34
    # The picker: a full-screen grid of preview cards, three across.
    PICK_TOP  = 60
    CARD_W, CARD_H, CARD_GAP = 256, 214, 8
    THUMB_W, THUMB_H = 240, 144
    HEAD_H    = 28

    def __init__(self, screen: pygame.Surface, config: dict, games: list,
                 start_game: str = "", flip: bool = False):
        """`games` — [{"id", "name", "color"}] in menu order (enabled only)."""
        from dashboard.widgets.fonts import load_ui
        self._screen = screen
        self._config = config
        self._flip   = flip
        from core import dashboard_prefs as prefs
        self._games  = [g for g in games if g["id"] in prefs.GAMES]
        ids = [g["id"] for g in self._games]
        self._game   = start_game if start_game in ids else (ids[0] if ids else "")
        self._f_hdr  = load_ui(16)
        self._f_val  = load_ui(14)
        self._f_sub  = load_ui(12)
        self._rows   = []
        self._picker = None      # {"row": row} while open
        self._pane   = ScrollPane(self.H - self.LIST_TOP)
        self._pick_pane = ScrollPane(self.H - self.PICK_TOP)
        self._thumbs: dict = {}  # preview path → Surface | None

    # ── data ─────────────────────────────────────────────────────────────

    def _load(self) -> None:
        self._rows = build_rows(self._game, self._config)
        h = self.ROW_GAP + sum(self.SEC_H if k == "section"
                               else self.ROW_H + self.ROW_GAP
                               for k, _ in self._rows) + 16
        self._pane.set_content_height(h)

    def _cell(self, row: dict) -> tuple:
        """(text, chosen) for a row — what is in use and whether the driver
        chose it."""
        from core import dashboard_prefs as prefs
        e = prefs.entry(prefs.picks(self._config), row["car_class"])
        if row["kind"] == "theme":
            if e["theme"]:
                return e["theme"], True
            return f"AUTOMATIC · {effective_theme(self._config, row['car_class'])}", False
        path = self._race_view_path(row["car_class"])
        title = prefs.layout_title(path) if path else "Race"
        theme = effective_theme(self._config, row["car_class"])
        views = [prefs.stem(p) for p in prefs.race_views(row["car_class"], theme)]
        if e["race_view"] in views:
            return title, True
        return f"AUTOMATIC · {title}", False

    def _race_view_path(self, car_class: str):
        """The race layout the class opens with now."""
        from core import dashboard_prefs as prefs
        theme = effective_theme(self._config, car_class)
        return (prefs.theme_path(prefs.picks(self._config), car_class, "race",
                                 theme=theme)
                or automatic(car_class, "race"))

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
                        self._picker = None
                        continue
                    return "menu"
                if self._picker is not None:
                    # The picker takes the pointer: a drag scrolls its own
                    # grid, never the list behind it.
                    pos = flip_pos(getattr(event, "pos", (0, 0)), self._flip)
                    if event.type == pygame.MOUSEBUTTONDOWN:
                        if pos[1] >= self.PICK_TOP:
                            self._pick_pane.press(pos)
                    elif event.type == pygame.MOUSEMOTION:
                        self._pick_pane.motion(pos)
                    elif event.type == pygame.MOUSEBUTTONUP:
                        if pos[1] < self.PICK_TOP:
                            self._pick_pane.release(pos)
                            if self._cancel_rect().collidepoint(pos):
                                self._picker = None
                            continue
                        tap = self._pick_pane.release(pos)
                        if tap is not None:
                            self._on_picker_tap(tap)
                    continue
                if event.type == pygame.MOUSEBUTTONDOWN:
                    pos = flip_pos(event.pos, self._flip)
                    if pos[1] >= self.LIST_TOP:
                        self._pane.press(pos)
                elif event.type == pygame.MOUSEMOTION:
                    self._pane.motion(flip_pos(event.pos, self._flip))
                elif event.type == pygame.MOUSEBUTTONUP:
                    pos = flip_pos(event.pos, self._flip)
                    if pos[1] < self.LIST_TOP:
                        # Ends any drag that began in the list, so the pane
                        # isn't left thinking a finger is still down.
                        self._pane.release(pos)
                        action = self._on_top_tap(pos)
                        if action is not None:
                            return action
                        continue
                    tap = self._pane.release(pos)
                    if tap is not None:
                        self._on_list_tap(tap)
            self._draw()
            if self._picker is not None:
                self._draw_picker()
            flip_surface(self._screen, self._flip)
            pygame.display.flip()
            clock.tick(30)

    def _on_top_tap(self, pos) -> str | None:
        if self._back_rect().collidepoint(pos):
            return "menu"
        for game_id, rect in self._chip_rects():
            if rect.collidepoint(pos) and game_id != self._game:
                self._game = game_id
                self._pane = ScrollPane(self.H - self.LIST_TOP)
                self._load()
        return None

    def _on_list_tap(self, pos) -> None:
        hit = self._cell_at(pos)
        if hit is not None:
            self._open_picker(hit)

    def _open_picker(self, row: dict) -> None:
        self._picker = {"row": row}
        self._pick_pane = ScrollPane(self.H - self.PICK_TOP)
        items = self._picker_layout()
        bottom = max((r.bottom for _, _, r in items), default=0)
        self._pick_pane.set_content_height(bottom - self.PICK_TOP + 12)

    def _on_picker_tap(self, pos) -> None:
        from core import dashboard_prefs as prefs
        row = self._picker["row"]
        off = self._pick_pane.offset
        for kind, value, rect in self._picker_layout():
            if kind == "card" and rect.move(0, -off).collidepoint(pos):
                if row["kind"] == "theme":
                    prefs.set_theme(self._config, row["car_class"], value)
                else:
                    prefs.set_race_view(self._config, row["car_class"],
                                        prefs.stem(value) if value else None)
                self._picker = None
                # A new theme can add or remove the RACE VIEW row.
                self._load()
                return

    # ── geometry ─────────────────────────────────────────────────────────

    def _back_rect(self) -> pygame.Rect:
        return pygame.Rect(16, 14, 104, 36)

    def _chip_rects(self) -> list:
        if not self._games:
            return []
        gap = 8
        widths = [self._f_sub.size(g["name"].upper())[0] + 28
                  for g in self._games]
        x = self.PAD
        out = []
        for g, w in zip(self._games, widths):
            out.append((g["id"], pygame.Rect(x, self.CHIP_Y, w, self.CHIP_H)))
            x += w + gap
        return out

    def _cell_rect(self, y: int) -> pygame.Rect:
        return pygame.Rect(210, y + 4, self.W - self.PAD - 210, self.ROW_H - 8)

    def _cell_at(self, pos):
        y = self.LIST_TOP + self.ROW_GAP - self._pane.offset
        for kind, item in self._rows:
            if kind == "section":
                y += self.SEC_H
                continue
            if self._cell_rect(y).collidepoint(pos):
                return item
            y += self.ROW_H + self.ROW_GAP
        return None

    def _choices(self) -> list:
        """(value, preview path, title, description) per card after
        AUTOMATIC, for the open picker."""
        from core import dashboard_prefs as prefs
        row = self._picker["row"]
        cls = row["car_class"]
        if row["kind"] == "theme":
            out = []
            for theme in prefs.themes(cls):
                race = prefs.theme_path({}, cls, "race", theme=theme)
                out.append((theme, race, theme,
                            prefs.FAMILY_DESCRIPTIONS.get(theme, "")))
            return out
        theme = effective_theme(self._config, cls)
        return [(p, p, prefs.layout_title(p), prefs.layout_description(p))
                for p in prefs.race_views(cls, theme)]

    def _cancel_rect(self) -> pygame.Rect:
        return pygame.Rect(self.W - 16 - 112, 12, 112, 36)

    def _picker_layout(self) -> list:
        """[(kind, value, rect)] in content coordinates (before scrolling):
        a ``card`` for AUTOMATIC (value None) and each choice."""
        out = []
        x0 = (self.W - 3 * self.CARD_W - 2 * self.CARD_GAP) // 2
        y = self.PICK_TOP + 8
        values = [None] + [c[0] for c in self._choices()]
        for k, value in enumerate(values):
            col = k % 3
            if col == 0 and k:
                y += self.CARD_H + self.CARD_GAP
            out.append(("card", value, pygame.Rect(
                x0 + col * (self.CARD_W + self.CARD_GAP), y,
                self.CARD_W, self.CARD_H)))
        return out

    # ── drawing ──────────────────────────────────────────────────────────

    def _draw(self) -> None:
        from dashboard.widgets import design_system as DS
        s = self._screen
        s.fill(DS.BG)
        self._draw_header()
        self._draw_chips()

        note = self._f_sub.render(
            "Each session opens the theme's own layout. With the rim connected, "
            "the theme's rim versions.", True, DS.TEXT4)
        s.blit(note, (self.PAD + 4, self.NOTE_Y))

        clip = s.get_clip()
        top = self.LIST_TOP
        s.set_clip(pygame.Rect(0, top, self.W, self.H - top))
        y = top + self.ROW_GAP - self._pane.offset
        for kind, item in self._rows:
            if kind == "section":
                if top - self.SEC_H < y < self.H:
                    sec = self._f_sub.render(item, True, DS.TEXT3)
                    s.blit(sec, (self.PAD + 4, y + 14))
                y += self.SEC_H
            else:
                if top - self.ROW_H < y < self.H:
                    self._draw_row(item, y)
                y += self.ROW_H + self.ROW_GAP
        if not self._rows:
            msg = self._f_val.render("Nothing to choose between for this game's cars.",
                                     True, DS.TEXT3)
            s.blit(msg, msg.get_rect(center=(self.W // 2, top + 80)))
        s.set_clip(clip)

    def _draw_row(self, row: dict, y: int) -> None:
        from dashboard.widgets import design_system as DS
        s = self._screen
        rect = pygame.Rect(self.PAD, y, self.W - self.PAD * 2, self.ROW_H)
        pygame.draw.line(s, DS.BORDER, (rect.x, rect.bottom + self.ROW_GAP // 2),
                         (rect.right, rect.bottom + self.ROW_GAP // 2))
        lbl = self._f_val.render("THEME" if row["kind"] == "theme" else "RACE VIEW",
                                 True, DS.TEXT2)
        s.blit(lbl, (rect.x + 4, rect.centery - lbl.get_height() // 2))
        cell = self._cell_rect(y)
        text, chosen = self._cell(row)
        DS.draw_chamfered(s, cell, DS.GREEN if chosen else DS.BORDER,
                          (0, 10, 0, 10), width=2 if chosen else 1, glass=chosen)
        t = self._f_val.render(_ellipsize(self._f_val, text, cell.width - 24),
                               True, DS.TEXT if chosen else DS.TEXT3)
        s.blit(t, (cell.x + 12, cell.centery - t.get_height() // 2))

    def _draw_chips(self) -> None:
        from dashboard.widgets import design_system as DS
        s = self._screen
        colours = {g["id"]: g.get("color") or DS.CYAN for g in self._games}
        names = {g["id"]: g["name"].upper() for g in self._games}
        for game_id, rect in self._chip_rects():
            on = game_id == self._game
            accent = colours[game_id] if on else DS.BORDER
            pygame.draw.rect(s, accent, rect, width=2 if on else 1,
                             border_radius=rect.height // 2)
            t = self._f_sub.render(names[game_id], True,
                                   DS.TEXT if on else DS.TEXT3)
            s.blit(t, t.get_rect(center=rect.center))

    def _draw_header(self) -> None:
        from dashboard.widgets import design_system as DS
        s = self._screen
        back = self._back_rect()
        pygame.draw.rect(s, DS.BORDER, back, width=1,
                         border_radius=back.height // 2)
        lbl = self._f_sub.render("‹  MENU", True, DS.TEXT3)
        s.blit(lbl, lbl.get_rect(center=back.center))
        t = self._f_hdr.render("DASHBOARDS", True, DS.TEXT)
        s.blit(t, (back.right + 16, back.centery - t.get_height() // 2))
        r = self._f_sub.render("THE THEME EACH CAR USES", True,
                               DS.TEXT3)
        s.blit(r, r.get_rect(midright=(self.W - 16, back.centery)))
        pygame.draw.line(s, DS.BORDER, (0, self.HDR_H - 1),
                         (self.W, self.HDR_H - 1))

    def _thumb(self, path):
        """The layout's preview, loaded once; None when it has none."""
        from core import dashboard_prefs as prefs
        if path is None:
            return None
        key = prefs.preview_path(path)
        if key not in self._thumbs:
            try:
                img = pygame.image.load(key)
                self._thumbs[key] = (img.convert() if pygame.display.get_surface()
                                     else img)
            except (pygame.error, FileNotFoundError, OSError):
                self._thumbs[key] = None
        return self._thumbs[key]

    def _draw_picker(self) -> None:
        from core import dashboard_prefs as prefs
        from dashboard.widgets import design_system as DS
        s = self._screen
        s.fill(DS.BG)
        row = self._picker["row"]
        cls = row["car_class"]

        # ── Header: what is being chosen, and the way out ───────────────
        section = next((label for c, label in prefs.GAMES[self._game]["classes"]
                        if c == cls), cls)
        what = "THEME" if row["kind"] == "theme" else "RACE VIEW"
        t = self._f_hdr.render(_ellipsize(self._f_hdr, f"{section} · {what}", 520),
                               True, DS.TEXT)
        s.blit(t, (16, 12))
        cap = self._f_sub.render(
            "THE LAYOUTS EVERY SESSION OPENS WITH" if row["kind"] == "theme"
            else f"THE RACE SCREEN IN {effective_theme(self._config, cls).upper()}",
            True, DS.TEXT3)
        s.blit(cap, (16, 36))
        cancel = self._cancel_rect()
        pygame.draw.rect(s, DS.BORDER, cancel, width=1,
                         border_radius=cancel.height // 2)
        c = self._f_sub.render("CANCEL", True, DS.TEXT3)
        s.blit(c, c.get_rect(center=cancel.center))
        pygame.draw.line(s, DS.BORDER, (0, self.PICK_TOP - 1),
                         (self.W, self.PICK_TOP - 1))

        e = prefs.entry(prefs.picks(self._config), cls)
        choices = {c[0]: c for c in self._choices()}
        if row["kind"] == "theme":
            current = e["theme"]
            auto_value = effective_theme({}, cls)
            auto_preview = automatic(cls, "race")
            auto_desc = f"The usual layouts — now {auto_value}"
        else:
            views = {prefs.stem(p): p for p in choices}
            current = views.get(e["race_view"])
            auto_value = next(iter(choices), None)
            auto_preview = auto_value
            auto_desc = ("The theme's own race screen — now "
                         f"{prefs.layout_title(auto_value)}" if auto_value
                         else "The theme's own race screen")
        off = self._pick_pane.offset
        clip = s.get_clip()
        s.set_clip(pygame.Rect(0, self.PICK_TOP, self.W, self.H - self.PICK_TOP))
        for kind, value, rect in self._picker_layout():
            r = rect.move(0, -off)
            if r.bottom < self.PICK_TOP or r.top > self.H:
                continue
            if value is None:
                self._draw_card(r, "AUTOMATIC", auto_desc, auto_preview,
                                chosen=current is None, veiled=True)
            else:
                _, preview, title, desc = choices[value]
                self._draw_card(r, title, desc, preview, chosen=value == current,
                                is_auto=current is None and value == auto_value)
        s.set_clip(clip)

    def _draw_card(self, r: pygame.Rect, name: str, desc: str, preview,
                   chosen: bool, is_auto: bool = False, veiled: bool = False) -> None:
        from dashboard.widgets import design_system as DS
        s = self._screen
        DS.draw_chamfered(s, r, DS.GREEN if chosen else DS.BORDER, (0, 12, 0, 12),
                          width=2 if chosen else 1, glass=chosen)
        thumb_rect = pygame.Rect(r.x + 8, r.y + 8, self.THUMB_W, self.THUMB_H)
        img = self._thumb(preview)
        if img is not None:
            s.blit(img, thumb_rect)
            if veiled:
                # The automatic card shows what it currently picks, dimmed,
                # so it does not read as that choice's own card.
                veil = pygame.Surface(thumb_rect.size)
                veil.set_alpha(110)
                veil.fill(DS.BG)
                s.blit(veil, thumb_rect)
        else:
            pygame.draw.rect(s, DS.PANEL, thumb_rect)
            np = self._f_sub.render("NO PREVIEW", True, DS.TEXT4)
            s.blit(np, np.get_rect(center=thumb_rect.center))
        pygame.draw.rect(s, DS.BORDER, thumb_rect, width=1)
        if is_auto:
            tag = self._f_sub.render("AUTOMATIC CHOICE", True, DS.BG)
            tr = tag.get_rect(topright=(thumb_rect.right - 6, thumb_rect.y + 6))
            pygame.draw.rect(s, DS.TEXT2, tr.inflate(10, 4), border_radius=3)
            s.blit(tag, tr)
        y = thumb_rect.bottom + 8
        nm = self._f_val.render(_ellipsize(self._f_val, name, r.width - 20), True,
                                DS.TEXT if chosen else DS.TEXT2)
        s.blit(nm, (r.x + 10, y))
        y += nm.get_height() + 3
        for line in _wrap(self._f_sub, desc, r.width - 20, 2):
            d = self._f_sub.render(line, True, DS.TEXT4)
            s.blit(d, (r.x + 10, y))
            y += d.get_height() + 1


def _wrap(font, text: str, width: int, max_lines: int) -> list:
    """Word-wrap `text` to `width`; the last allowed line is ellipsized."""
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if font.size(trial)[0] <= width:
            cur = trial
            continue
        if cur:
            lines.append(cur)
        cur = w
        if len(lines) == max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and " ".join(lines) != " ".join(words):
        lines[-1] = _ellipsize(font, lines[-1] + " …", width)
    return lines
