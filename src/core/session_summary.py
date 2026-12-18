"""End-of-session summary screen — key stats, grade and Race Engineer Notes.

Shown when a session file closes (session-type rotation in-app, or exit
back to the menu), gated by the `show_session_summary` setting. The data
path deliberately re-parses the just-written CSV through the shared
sessionlog library instead of reading live state: the numbers on this
screen are then guaranteed to match what the companion app computes from
the same file.

build_summary() is the pure data step (parse -> records index ->
pace facts -> grade -> Race Engineer Notes); SessionSummaryView renders it;
DriveAwayDetector implements the "player started driving the next
session" auto-dismiss; run_summary_screen() is a small blocking loop for
showing the summary on the way back to the game menu, where there is no
telemetry loop to piggyback on.
"""
import logging

import pygame

from core.flip import flip_surface
# build_summary is the pure data step (parse -> records index -> pace facts ->
# grade -> notes); it lives in the pygame-free core.summary_data so the web
# companion (and Pyodide) can build a summary without importing pygame.
# Re-exported here so this module's callers (history browser, app) are
# unchanged.
from core.summary_data import build_summary  # noqa: F401  (re-exported)

log = logging.getLogger("summary")

# Auto-dismiss when the car is clearly moving in the next session:
# sustained speed above walking-out-of-the-garage pace.
_DRIVE_SPEED_KMH = 30.0
_DRIVE_FRAMES    = 15          # consecutive frames (~0.5 s at 30 fps)

# END SESSION button (allow_end cards only) — two-tap, like the history
# browser's DELETE: the whole card is a dismiss target, so a single tap here
# would end a session every time a cockpit bump landed near the corner.
_END_LABEL   = "END SESSION"
_END_CONFIRM = "CONFIRM END?"


class DriveAwayDetector:
    """Dismiss trigger: the player is driving the next session.

    update() returns True once speed has stayed above the threshold for
    `frames` consecutive updates — brief blips (grid teleports, replay
    scrubbing) don't dismiss the summary.

    A **paused** game is never driving away, whatever the speed field says.
    F1 freezes the last packet while its menu is open, so a hotlap ended at
    speed keeps reporting that speed indefinitely: the summary appeared when
    the session closed and this dismissed it — along with the queued debrief
    — about half a second later, leaving the paused dashboard on screen.
    """

    def __init__(self, speed_kmh: float = _DRIVE_SPEED_KMH,
                 frames: int = _DRIVE_FRAMES):
        self._speed_kmh = speed_kmh
        self._frames    = frames
        self._count     = 0

    def update(self, speed_kmh: float, paused: bool = False) -> bool:
        if paused or speed_kmh <= self._speed_kmh:
            self._count = 0
        else:
            self._count += 1
        return self._count >= self._frames


def _fmt_race_time(seconds: float) -> str:
    """Race duration for a stat tile: 32:14.5 / 1:02:11. A lap time's three
    decimals don't fit the tile at this size and say nothing about a race."""
    m, s = divmod(int(seconds), 60)
    if m >= 60:
        return f"{m // 60}:{m % 60:02d}:{s:02d}"
    return f"{m}:{s:02d}.{int((seconds % 1) * 10)}"


def _award_banner(awards) -> str | None:
    """One-line badge celebration from session_awards(): the most notable
    award (they arrive sorted), with a count of any others."""
    if not awards:
        return None
    a = awards[0]
    name = a["name"].upper()
    if a["kind"] == "unlocked":
        line = f"NEW BADGE — {name}"
    elif a["kind"] == "upgraded":
        line = f"{name} ×{a['count']} — {(a['tier'] or '').upper()}"
    else:
        line = f"{name} ×{a['count']}"
    if len(awards) > 1:
        line += f"  (+{len(awards) - 1} MORE)"
    return line


class SessionSummaryView:
    """Full-screen 800x480 renderer for a build_summary() dict.

    `allow_end` adds a two-tap **END SESSION** button to the header. It is for
    the cards shown while the game is still running and the driver may be
    finished — the pause card over a live session, and the race result once
    the classification has landed. Without it the only way out is the
    long-press settings overlay, a gesture that is nowhere on screen. The view
    itself only records the request (`end_requested`); closing the log,
    running the debrief and returning to the menu belong to the host
    (`App.run`).

    `dismiss_hint` says what a tap *away* from that button does, which only
    the host knows: resume a paused session, continue to the debrief after a
    race, or simply dismiss.
    """

    _PAD = 28

    def __init__(self, summary: dict, width: int = 800, height: int = 480,
                 caption: str = "SESSION SUMMARY", allow_end: bool = False,
                 dismiss_hint: str = "TAP TO DISMISS"):
        from dashboard.widgets.fonts import load_display, load_ui
        self._s = summary
        self._w, self._h = width, height
        self._caption = caption
        self._allow_end = allow_end
        self._hint = dismiss_hint
        self._end_armed = False
        self.end_requested = False
        self._f_caption = load_ui(12)
        self._f_label   = load_ui(12)
        self._f_title   = load_ui(22)
        self._f_sub     = load_ui(14)
        self._f_stat    = load_ui(24)
        self._f_body    = load_ui(14)
        self._f_letter  = load_display(56)
        self._f_letter2 = load_ui(20)

    # ── drawing ──────────────────────────────────────────────────────────

    def render(self, screen: pygame.Surface) -> None:
        from dashboard.widgets import design_system as DS
        s  = self._s
        px = self._PAD
        pw = self._w - px * 2
        fmt = s["fmt"]

        screen.fill(DS.BG)

        # Header: caption + session badge left, dismiss hint right
        y = 20
        cap = self._f_caption.render(self._caption, True, DS.TEXT3)
        screen.blit(cap, (px, y))
        badge = self._f_caption.render(s["label"], True, DS.on_panel(DS.CYAN))
        screen.blit(badge, (px + cap.get_width() + 16, y))
        hint = self._f_caption.render(self._hint, True, DS.TEXT3)
        if self._allow_end:
            # Two choices, side by side: carry on, or end the session here.
            rect = self._draw_end_button(screen)
            screen.blit(hint, hint.get_rect(midright=(rect.left - 14,
                                                      rect.centery)))
        else:
            screen.blit(hint, hint.get_rect(topright=(self._w - px, y)))

        # Session card: track / car / date / laps
        y = 44
        title_bits = [b for b in (s["track"], s["car"]) if b]
        title = self._f_title.render("  ·  ".join(title_bits) or s["game_name"]
                                     or "Session", True, DS.TEXT)
        screen.blit(title, (px, y))
        when = s["date"].strftime("%d %b %Y  %H:%M") if s["date"] else ""
        sub  = (f"{when}    {s['laps_total']} laps"
                f" ({s['laps_clean']} clean)")
        sub_y = y + title.get_height() + 6
        sub_s = self._f_sub.render(sub.strip(), True, DS.TEXT3)
        screen.blit(sub_s, (px, sub_y))
        # Tracks the lowest thing in the header. The blocks below used to start
        # at a fixed y, so a second right-aligned line — the badge banner — was
        # drawn straight over the top of them.
        header_bottom = sub_y + sub_s.get_height()

        # Tyres used, in running order — chip + lap count per stint
        if s.get("stints"):
            from dashboard.widgets.tyre_chip import draw_chip
            cx = px + sub_s.get_width() + 20
            cy = sub_y + sub_s.get_height() // 2
            for compound, n in s["stints"][:6]:
                cx += draw_chip(screen, self._f_caption, compound, cx, cy) + 4
                cnt = self._f_sub.render(f"×{n}", True, DS.TEXT3)
                screen.blit(cnt, (cx, sub_y))
                cx += cnt.get_width() + 12

        # All-time record at this combo (companion parity), right-aligned
        if s.get("overall_best") is not None:
            if s.get("overall_holds"):
                txt, color = "OVERALL BEST — THIS SESSION", DS.on_panel(DS.MAGENTA)
            else:
                gap = (f"  +{s['fastest'] - s['overall_best']:.3f}"
                       if s["fastest"] is not None else "")
                txt   = f"OVERALL  {fmt(s['overall_best'])}{gap}"
                color = DS.on_panel(DS.PURPLE)
            ob = self._f_sub.render(txt, True, color)
            screen.blit(ob, ob.get_rect(topright=(self._w - px, sub_y)))
            header_bottom = max(header_bottom, sub_y + ob.get_height())

        # Career badge earned this session — the cockpit's moment.
        # Most notable award only; the full gallery lives on the phone.
        line = _award_banner(s.get("awards"))
        if line:
            aw = self._f_sub.render(line, True, DS.on_panel(DS.AMBER))
            screen.blit(aw, aw.get_rect(topright=(self._w - px, sub_y + 22)))
            header_bottom = max(header_bottom, sub_y + 22 + aw.get_height())

        # Focus verdict banner — how the session tracked against the driver's
        # chosen focus. Shifts the blocks below down only when present, so a
        # focus-less session keeps the original layout exactly.
        fv = s.get("focus_verdict")
        # 122 stays the floor, so a session with no badge and no focus keeps
        # exactly the layout it had; a badge pushes everything down instead of
        # being overdrawn.
        panel_top = max(122, header_bottom + 10)
        if fv:
            self._draw_focus_banner(screen, px, panel_top + 2, pw, fv)
            panel_top += 38

        # Grade panel (left) + stat tiles (right)
        y = panel_top
        panel_h = 108
        grade_w = 258   # wide enough for the RACE DISCIPLINE label
        self._draw_grade_panel(screen, pygame.Rect(px, y, grade_w, panel_h))
        stats  = self._stat_tiles()
        gap    = 12
        tile_w = (pw - grade_w - gap * len(stats)) // len(stats)
        tx     = px + grade_w + gap
        for label, value, color in stats:
            self._draw_stat_tile(screen, pygame.Rect(tx, y, tile_w, panel_h),
                                 label, value, color)
            tx += tile_w + gap

        # Explanation + focus (from grading), then Race Engineer Notes
        y = panel_top + panel_h + 18
        g = s["grade"]
        if g:
            y = self._draw_wrapped(screen, g.get("explanation", ""),
                                   px, y, pw, DS.TEXT2, max_lines=3)
            focus = g.get("focus")
            if focus:
                y = self._draw_wrapped(screen, f"FOCUS:  {focus}",
                                       px, y + 4, pw, DS.on_panel(DS.AMBER), max_lines=2)
            y += 10

        # Compact goals strip — how the session's tracked objectives turned
        # out, one glanceable row. Sits just above the notes so it only eats
        # into the flexible bottom region (a note or two), not the layout.
        y = self._draw_objectives_strip(screen, px, y, pw)

        notes = (s.get("notes_detailed")
                 or [{"text": t, "locations": []} for t in s["notes"]])[:3]
        if notes:
            from core import track_thumb
            from sessionlog import trackmap
            track_map = s.get("track_map")

            def _geom(loc):
                return trackmap.crop_geometry(track_map, loc.get("distance"))

            lbl = self._f_label.render("RACE ENGINEER NOTES", True, DS.TEXT3)
            screen.blit(lbl, (px, y))
            y += lbl.get_height() + 8
            for note in notes:
                if y > self._h - 40:
                    break
                bullet = self._f_body.render("·", True, DS.on_panel(DS.CYAN))
                screen.blit(bullet, (px, y))
                y = self._draw_wrapped(screen, note["text"], px + 16, y,
                                       pw - 16, DS.TEXT2, max_lines=3) + 6
                # Mini-map thumbnails for located notes — only when there is
                # vertical room (the summary never scrolls).
                locs = note.get("locations") or []
                if locs and track_map and y < self._h - (
                        track_thumb.THUMB_H + track_thumb.LABEL_H + 8):
                    # Summary never scrolls — keep to a single row that fits.
                    y = track_thumb.draw_row(screen, px + 16, y, locs, _geom,
                                             font=self._f_label,
                                             avail_w=pw - 16, max_rows=1) + 6

    def _stat_tiles(self) -> list:
        """The four figures beside the grade panel: [(label, value, colour)].

        A race is read on its **result** — where you finished, where you
        started, how long it took — so a classified race swaps the lap-time
        set for it. The theoretical best in particular is a hotlap idea: a
        race rarely offers the free laps to chase one, so on a race card it
        is a number nobody asked about sitting where the finishing position
        should be. Anything the file can't supply is backfilled from the
        lap-time set, so a race without standings looks exactly as it did.

        Value colours follow the companion's flag language: magenta =
        session best, green = theoretical best.

        Shared with the history browser's detail view, which draws the same
        tiles onto its scroll surface — one definition, so the two screens
        can never disagree about what a session's headline figures are.
        """
        from dashboard.widgets import design_system as DS
        s   = self._s
        fmt = s["fmt"]
        lap_tiles = [
            ("FASTEST",     fmt(s["fastest"]) if s["fastest"] else "—",
             DS.on_panel(DS.MAGENTA) if s["fastest"] else DS.TEXT),
            ("THEORETICAL", fmt(s["theo"]) if s["theo"] else "—",
             DS.on_panel(DS.GREEN) if s["theo"] else DS.TEXT),
            ("AVG CLEAN",   fmt(s["avg_clean"]) if s["avg_clean"] else "—",
             DS.TEXT),
            ("CONSISTENCY", f"±{s['std_dev']:.3f}s" if s["std_dev"] else "—",
             DS.TEXT),
        ]
        r = s.get("result")
        if not r:
            return lap_tiles

        # "POSITION", not "FINISHED": the log carries no DNF/DSQ flag, and a
        # retirement still appears in the classification.
        field = f"/{r['field']}" if r.get("field") else ""
        tiles = [("POSITION", f"P{r['position']}{field}",
                  DS.on_panel(DS.AMBER) if r["position"] <= 3 else DS.TEXT)]
        if r.get("places") is not None:
            n = r["places"]
            tiles.append((f"FROM P{r['start_position']}",
                          f"+{n}" if n > 0 else str(n) if n < 0 else "HELD",
                          DS.on_panel(DS.GREEN) if n > 0
                          else DS.on_panel(DS.RED) if n < 0 else DS.TEXT))
        if r.get("race_time"):
            tiles.append(("RACE TIME", _fmt_race_time(r["race_time"]), DS.TEXT))
        tiles.append(lap_tiles[0])          # your best lap is still the pace
        for t in lap_tiles[1:]:             # backfill a thin classification
            if len(tiles) >= 4:
                break
            tiles.append(t)
        return tiles[:4]

    # ── END SESSION (allow_end cards only) ───────────────────────────────

    def _end_rect(self) -> pygame.Rect:
        w = max(self._f_sub.size(_END_LABEL)[0],
                self._f_sub.size(_END_CONFIRM)[0]) + 32
        # 40 px tall, like the debrief's SKIP: a cockpit touch target, and
        # this corner sits against the bezel on the flipped Pi display.
        return pygame.Rect(self._w - self._PAD - w, 8, w, 40)

    def _draw_end_button(self, screen) -> pygame.Rect:
        """Draw the pill and return its rect so the hint can sit beside it."""
        from dashboard.widgets import design_system as DS
        rect = self._end_rect()
        armed = self._end_armed
        # Amber, not red: ending a session saves and closes it — it is a
        # caution, not the destruction the history browser's DELETE is.
        pygame.draw.rect(screen, DS.AMBER if armed else DS.BORDER, rect,
                         width=2 if armed else 1,
                         border_radius=rect.height // 2)
        label = self._f_sub.render(_END_CONFIRM if armed else _END_LABEL, True,
                                   DS.on_panel(DS.AMBER) if armed else DS.TEXT3)
        screen.blit(label, label.get_rect(center=rect.center))
        return rect

    def tap(self, pos) -> bool:
        """Handle a tap; returns True when the card should be dismissed.

        The button arms on the first tap and sets `end_requested` on the
        second — the host reads that flag after tap(). Anywhere else dismisses
        as before, **except while armed**: then a tap elsewhere only cancels.
        The confirming tap is the one most likely to land a few pixels off
        (same small corner, against the bezel on the flipped Pi), and a miss
        used to throw the driver back onto the paused dashboard instead of
        ending the session they had just asked to end.
        """
        if self._allow_end and self._end_rect().collidepoint(pos):
            if not self._end_armed:
                self._end_armed = True
                return False      # stay up, asking for the confirming tap
            self.end_requested = True
            return True
        if self._end_armed:
            self._end_armed = False
            return False          # cancelled; the card stays up
        return True

    # ── drawing helpers ──────────────────────────────────────────────────

    def _draw_grade_panel(self, screen, rect):
        from dashboard.widgets import design_system as DS
        s = self._s
        g = s["grade"]
        DS.draw_chamfered(screen, rect, DS.BORDER2, (0, 0, 26, 0), glass=True)

        lbl = self._f_label.render("OVERALL", True, DS.TEXT3)
        screen.blit(lbl, (rect.x + 16, rect.y + 12))

        if not g:
            # Ungraded: no letter / right column — just say why, wrapped
            # inside the panel so nothing overlaps or clips.
            self._draw_wrapped(screen, "Not graded — too few timed laps",
                               rect.x + 16, rect.y + 44,
                               rect.width - 32, DS.TEXT3, max_lines=3)
            return

        let_s = self._f_letter.render(g["letter"], True, DS.on_panel(DS.CYAN))
        screen.blit(let_s, (rect.x + 16, rect.y + 26))

        # Right column: secondary grade (session-aware label) + pace rating,
        # two evenly spaced blocks inside the 108px panel.
        rx = rect.x + 116
        ry = rect.y + 10
        if g.get("cleanliness"):
            c = g["cleanliness"]
            l1 = self._f_label.render(c.get("label", "Cleanliness").upper(),
                                      True, DS.TEXT3)
            v1 = self._f_letter2.render(c["letter"], True, DS.TEXT)
            screen.blit(l1, (rx, ry))
            screen.blit(v1, (rx, ry + 15))
        if g.get("pace_rating") is not None:
            pl = "RACE PACE" if g.get("pace_kind") == "race" else "PACE RATING"
            l2 = self._f_label.render(pl, True, DS.TEXT3)
            v2 = self._f_letter2.render(f"{g['pace_rating']}", True, DS.TEXT)
            screen.blit(l2, (rx, ry + 44))
            screen.blit(v2, (rx, ry + 59))

    def _draw_stat_tile(self, screen, rect, label, value, color=None):
        from dashboard.widgets import design_system as DS
        DS.draw_chamfered(screen, rect, DS.BORDER, (0, 14, 0, 14), glass=True)
        lbl = self._f_label.render(label, True, DS.TEXT3)
        val = self._f_stat.render(value, True, color or DS.TEXT)
        screen.blit(lbl, (rect.x + 14, rect.y + 14))
        screen.blit(val, (rect.x + 14, rect.centery + 2))

    def _draw_focus_banner(self, screen, x, y, w, verdict) -> None:
        """One-line strip: "YOU CHOSE {title} — {headline}" with a left accent
        bar coloured by outcome (green met / amber missed / cyan neutral)."""
        from dashboard.widgets import design_system as DS
        met    = verdict.get("met")
        accent = (DS.GREEN if met is True
                  else DS.AMBER if met is False else DS.CYAN)
        h = 30
        rect = pygame.Rect(x, y, w, h)
        DS.draw_chamfered(screen, rect, DS.BORDER, (0, 12, 0, 0), glass=True)
        pygame.draw.rect(screen, accent, pygame.Rect(x, y, 5, h))
        cap = self._f_label.render(
            "YOU CHOSE  " + (verdict.get("title") or ""), True, DS.TEXT3)
        cy = y + (h - cap.get_height()) // 2
        screen.blit(cap, (x + 16, cy))
        hx = x + 16 + cap.get_width() + 14
        head = self._f_sub.render(
            self._fit(verdict.get("headline") or "", self._f_sub,
                      x + w - 14 - hx), True, DS.on_panel(accent))
        screen.blit(head, (hx, y + (h - head.get_height()) // 2))

    def _draw_objectives_strip(self, screen, x, y, w) -> int:
        """One compact row — "GOALS  ✓ clean run  ✗ no flashbacks  · beat time"
        — for the fixed end-of-session summary, where there's no room for the
        full per-goal block the scrollable history detail shows. A no-op
        (returns y unchanged) when the session had no objectives. Pills that
        would overflow the width are dropped rather than wrapped."""
        from dashboard.widgets import design_system as DS
        from sessionlog import objectives as _obj
        outcomes = self._s.get("objectives") or []
        if not outcomes:
            return y
        lbl = self._f_label.render("GOALS", True, DS.TEXT3)
        screen.blit(lbl, (x, y + 2))
        cx = x + lbl.get_width() + 14
        limit = x + w
        for o in outcomes:
            met = o.get("met")
            accent = (DS.GREEN if met is True
                      else DS.AMBER if met is False else DS.CYAN)
            cap = self._f_sub.render(_obj.short_label(o), True, DS.on_panel(accent))
            pill_w = 20 + cap.get_width() + 16
            if cx + pill_w > limit:
                break
            gy = y + self._f_label.get_height() // 2 + 1
            if met is True:
                pygame.draw.lines(screen, accent, False,
                                  [(cx, gy), (cx + 4, gy + 4), (cx + 11, gy - 5)], 2)
            elif met is False:
                pygame.draw.line(screen, accent, (cx, gy - 4), (cx + 10, gy + 5), 2)
                pygame.draw.line(screen, accent, (cx + 10, gy - 4), (cx, gy + 5), 2)
            else:
                pygame.draw.circle(screen, accent, (cx + 5, gy), 3)
            screen.blit(cap, (cx + 18, y))
            cx += pill_w
        return y + lbl.get_height() + 10

    def _draw_objectives(self, screen, x, y, w) -> int:
        """The session's tracked objectives (O rows) and how each turned out —
        a ✓ met / ✗ missed / · still-open glyph, the headline, and the detail.
        Returns the new y. A no-op (returns y unchanged) when the session had
        no objectives. Used by the scrollable history detail view; the fixed
        end-of-session summary shows only the headline focus banner for space.
        """
        from dashboard.widgets import design_system as DS
        outcomes = self._s.get("objectives") or []
        if not outcomes:
            return y
        lbl = self._f_label.render("SESSION GOALS", True, DS.TEXT3)
        screen.blit(lbl, (x, y))
        y += lbl.get_height() + 8
        for o in outcomes:
            met = o.get("met")
            accent = (DS.GREEN if met is True
                      else DS.AMBER if met is False else DS.CYAN)
            gy = y + self._f_sub.get_height() // 2
            if met is True:                       # check
                pygame.draw.lines(screen, accent, False,
                                  [(x + 2, gy), (x + 7, gy + 5), (x + 15, gy - 6)], 3)
            elif met is False:                    # cross
                pygame.draw.line(screen, accent, (x + 2, gy - 6), (x + 14, gy + 6), 3)
                pygame.draw.line(screen, accent, (x + 14, gy - 6), (x + 2, gy + 6), 3)
            else:                                 # neutral dot
                pygame.draw.circle(screen, accent, (x + 8, gy), 4)
            head = self._f_sub.render(o.get("headline") or "", True,
                                      DS.on_panel(accent))
            screen.blit(head, (x + 26, y))
            yy = y + head.get_height() + 2
            detail = o.get("detail") or ""
            if detail:
                yy = self._draw_wrapped(screen, detail, x + 26, yy,
                                        w - 26, DS.TEXT2, max_lines=2)
            y = yy + 8
        return y + 4

    def _fit(self, text: str, font, width: int) -> str:
        """Truncate text with an ellipsis to fit within width px."""
        if font.size(text)[0] <= width:
            return text
        while text and font.size(text + "…")[0] > width:
            text = text[:-1]
        return text + "…"

    def _draw_wrapped(self, screen, text, x, y, width, color,
                      max_lines: int = 3) -> int:
        """Render word-wrapped text; returns the y below the last line."""
        words, lines, cur = text.split(), [], ""
        for w in words:
            trial = f"{cur} {w}".strip()
            if self._f_body.size(trial)[0] <= width:
                cur = trial
            else:
                lines.append(cur)
                cur = w
                if len(lines) == max_lines:
                    lines[-1] = lines[-1].rstrip(".") + "…"
                    cur = ""
                    break
        if cur:
            lines.append(cur)
        for line in lines:
            surf = self._f_body.render(line, True, color)
            screen.blit(surf, (x, y))
            y += surf.get_height() + 3
        return y


def run_summary_screen(screen: pygame.Surface, summary: dict,
                       flip: bool = False, fps: int = 30) -> None:
    """Blocking summary display for the exit-to-menu path.

    Returns on tap / ESC / window close. There is no telemetry here, so
    the drive-away auto-dismiss does not apply — the next thing the user
    sees is the game menu they asked for.
    """
    view  = SessionSummaryView(summary, screen.get_width(), screen.get_height())
    clock = pygame.time.Clock()
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return
            if event.type == pygame.MOUSEBUTTONUP:
                return
        view.render(screen)
        flip_surface(screen, flip)
        pygame.display.flip()
        clock.tick(fps)
