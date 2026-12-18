"""Settings overlay — shown when the user long-presses during a session."""
import pygame

from core.flip import flip_pos, flip_surface
from dashboard.widgets.fonts import load_ui
from dashboard.widgets.themes import THEMES, THEME_ORDER, apply_theme
from dashboard.widgets.accents import apply_accent_mode
from dashboard.widgets import units

# ── Card geometry ─────────────────────────────────────────────────────────────
_CW, _CH = 640, 444
_CX = (800 - _CW) // 2   # 80
_CY = (480 - _CH) // 2   # 18
_PAD = 24                 # horizontal inset inside card
_PW  = _CW - _PAD * 2    # 592  usable content width

# ── Tab definitions ───────────────────────────────────────────────────────────
_TABS_BASE = [("display", "DISPLAY"), ("units", "UNITS")]
_TABS_MENU = [("display", "DISPLAY"), ("units", "UNITS"),
              ("games", "GAMES"), ("companion", "COMPANION"), ("data", "DATA")]
_TAB_H    = 28
_TAB_GAP  = 10
_Y_TABS   = 4

# ── Row y-offsets from _CY ────────────────────────────────────────────────────
_Y_SEP1      = 46
_Y_THEME_LBL = 60
_Y_THEME_BTN = 78
_THEME_BTN_H = 70
_Y_SEP2      = _Y_THEME_BTN + _THEME_BTN_H + 6     # 154
_Y_DISP_LBL  = _Y_SEP2 + 10                        # 164
_Y_FLIP_ROW  = _Y_DISP_LBL + 12                    # 176
_TGL_ROW_H   = 40
_Y_CVD_ROW         = _Y_FLIP_ROW + _TGL_ROW_H          # 216
_Y_SUMMARY_ROW     = _Y_CVD_ROW + _TGL_ROW_H           # 256  end-of-session summary
_Y_DEBRIEF_ROW     = _Y_SUMMARY_ROW + _TGL_ROW_H       # 296  post-session questions
_Y_SCREENSAVER_ROW = _Y_DEBRIEF_ROW + _TGL_ROW_H       # 336  main-menu screensaver
_Y_SEP3        = _Y_SCREENSAVER_ROW + _TGL_ROW_H + 8   # 384
_Y_ACTIONS     = _Y_SEP3 + 10                           # 394
_ACTION_H      = 42

# ── DATA tab y-offsets (session-data management: index + record button) ───────
_REBUILD_BTN_H     = 42
_Y_DATA_INDEX_LBL  = 60
_Y_DATA_REBUILD    = 78                                   # rebuild btn → 120
_Y_DATA_SEP        = 140
_Y_DATA_RECORD_LBL = 152
_Y_DATA_RECORD     = 168                                  # Show RECORD toggle → 208
_Y_DATA_RIM_SEP    = 220
_Y_DATA_RIM_LBL    = 232
_Y_DATA_RIM        = 248                                  # rim display toggle → 288
_Y_DATA_SHIFT_SEP  = 300
_Y_DATA_SHIFT_LBL  = 312
_Y_DATA_SHIFT      = 328                                  # shift lights toggle → 368

# ── COMPANION tab y-offsets (web companion + Pythonista sync) ─────────────────
_WEB_BTN_H        = 28
_WEB_OPTIONS      = [("off", "OFF"), ("menu", "MENU"), ("always", "ALWAYS")]
_WEB_GAP          = 10
_WEB_BTN_W        = (_PW - _WEB_GAP * (len(_WEB_OPTIONS) - 1)) // len(_WEB_OPTIONS)
_WIN_BTN_H        = 48
_SETUP_BTN_H      = 40
_Y_COMP_WEB_LBL   = 44
_Y_COMP_WEB_BTNS  = 60                                    # off/menu/always → 88
_Y_COMP_URL       = 98                                    # URL + QR hint + pairing code
_Y_COMP_SETUP_LBL = 124                                   # OFFLINE PHONE APP label
_Y_COMP_SETUP_BTN = 140                                   # SET UP / REBUILD button → 180
_Y_COMP_SEP       = 190
_Y_COMP_SYNC_LBL  = 200                                   # PYTHONISTA SYNC label
_Y_COMP_SHOW_ROW  = 214                                   # Show SYNC button toggle → 254
_Y_COMP_SHARE_ROW = 254                                   # Share logs over Wi-Fi → 294
_Y_COMP_WIN_LBL   = 300                                   # SHARE SESSIONS FROM THE LAST
_Y_COMP_WIN_BTNS  = 316                                   # window buttons → 364

# ── GAMES tab y-offsets ───────────────────────────────────────────────────────
_Y_GAMES_LBL  = 60
_Y_GAMES_ROW0 = 76     # first game toggle row; pitch is _TGL_ROW_H + 4

# Share window options: sessions from the last N days are listed for
# download; -1 = everything. Session files themselves are always kept —
# they are the dashboard's history database.
_WIN_OPTIONS = [(1, "1 DAY"), (7, "7 DAYS"), (30, "30 DAYS"), (-1, "ALL")]
_WIN_GAP     = 12
_WIN_BTN_W   = (_PW - _WIN_GAP * (len(_WIN_OPTIONS) - 1)) // len(_WIN_OPTIONS)

# ── Theme button geometry ─────────────────────────────────────────────────────
_TBTN_GAP = 10
_TBTN_W   = (_PW - _TBTN_GAP * (len(THEME_ORDER) - 1)) // len(THEME_ORDER)

# ── Units button geometry ─────────────────────────────────────────────────────
_UBTN_GAP = 16
_UBTN_W   = (_PW - _UBTN_GAP) // 2
_Y_UNITS_BTN = _Y_SEP1 + 12
_UNITS_BTN_H = 200                                   # the Metric / Imperial cards
# Temperature is its own choice, below the preset (units.set_temp_unit).
_Y_TEMP_LBL  = _Y_UNITS_BTN + _UNITS_BTN_H + 16
_Y_TEMP_BTN  = _Y_TEMP_LBL + 18
_TEMP_BTN_H  = 52

# ── Action button geometry ────────────────────────────────────────────────────
_ABTN_GAP = 12

# ── Toggle pill geometry ──────────────────────────────────────────────────────
_FTGL_W, _FTGL_H = 90, 34


class SettingsOverlay:

    def __init__(self):
        self._font_hdr   = load_ui(17)
        self._font_label = load_ui(12)
        self._font_btn   = load_ui(14)
        self._font_url   = load_ui(11)

    # ── Public ───────────────────────────────────────────────────────────────

    def run(self, screen: pygame.Surface,
            current_flip: bool, current_theme: str, current_accent_mode: str = "standard",
            current_units: str = "metric",
            show_menu_action: bool = True,
            show_data_tabs: bool = False,
            share_logs_active: bool = False,
            log_server_url: str = "",
            on_share_logs_toggle=None,
            get_server_url=None,
            share_window_days: int = 7,
            on_window_change=None,
            on_rebuild_index=None,
            on_setup_offline=None,
            show_session_summary: bool = True,
            debrief_enabled: bool = True,
            screensaver_enabled: bool = True,
            record_button_enabled: bool = False,
            rim_display: bool = False,
            show_shift_lights: bool = True,
            show_sync_button: bool = False,
            web_app_mode: str = "menu",
            on_web_mode_change=None,
            start_setup=None,
            end_setup=None,
            pairing_code: str = "",
            games: list | None = None,
            enabled_games: dict | None = None,
            start_tab: str = "display") -> dict:
        """Run the overlay loop.

        Returns dict with keys: action, flip, theme, accent_mode, units,
        share_logs, share_window_days, show_session_summary, enabled_games,
        debrief_enabled, screensaver_enabled.

        games: [{"id", "name"}, ...] — shown on the GAMES tab (menu only)
        with per-game visibility toggles; enabled_games maps game id →
        bool (missing = enabled). The last enabled game cannot be turned
        off (an empty menu helps nobody).

        show_menu_action=False hides the MENU button (use when already on menu).
        show_data_tabs=True adds the GAMES and DATA tabs (game menu only). Quit
        and shutdown live on the menu's own power button, not in here.
        on_share_logs_toggle: optional callable(bool) invoked immediately when toggled.
        get_server_url: optional callable() → str; refreshes the displayed URL.
        on_window_change: optional callable(days) invoked immediately when the
        share window changes (applies to the running log server live).
        on_rebuild_index: optional callable() → int (sessions indexed); enables
        the REBUILD SESSION INDEX button on the DATA tab.
        """
        pending_flip      = current_flip
        pending_theme     = current_theme
        pending_accent    = current_accent_mode
        pending_units     = current_units
        pending_share     = share_logs_active
        pending_window    = share_window_days
        pending_summary   = show_session_summary
        pending_debrief   = debrief_enabled
        pending_saver     = screensaver_enabled
        pending_record    = record_button_enabled
        pending_rim       = rim_display
        pending_shift     = show_shift_lights
        pending_show_sync = show_sync_button
        pending_web_mode  = web_app_mode if web_app_mode in ("off", "menu", "always") else "menu"
        current_url       = log_server_url
        self._pairing_code = pairing_code
        self._games       = games or []
        enabled_games     = enabled_games or {}
        pending_games     = {g["id"]: bool(enabled_games.get(g["id"], True))
                             for g in self._games}
        # "data"/"games"/"companion" tabs only exist on the game menu (show_data_tabs)
        active_tab        = (start_tab if (start_tab not in ("data", "games", "companion")
                                           or show_data_tabs) else "display")
        rebuild_state     = "idle"    # idle → done
        rebuilt_count     = 0
        setup_state       = "idle"    # idle → working → done → error
        setup_msg         = ""
        frozen            = screen.copy()
        clock             = pygame.time.Clock()
        hovered           = None
        rects             = self._build_rects(show_menu_action, active_tab, show_data_tabs)

        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return _out("quit", pending_flip, pending_theme, pending_accent,
                                pending_units, pending_share, pending_window, pending_summary, pending_games, pending_debrief, pending_saver, pending_record, pending_web_mode, pending_show_sync,
                                pending_rim, pending_shift)

                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        return _out("dismiss", pending_flip, pending_theme, pending_accent,
                                    pending_units, pending_share, pending_window, pending_summary, pending_games, pending_debrief, pending_saver, pending_record, pending_web_mode, pending_show_sync,
                                pending_rim, pending_shift)

                elif event.type == pygame.MOUSEBUTTONDOWN:
                    pos = flip_pos(event.pos, pending_flip)
                    if not pygame.Rect(_CX, _CY, _CW, _CH).collidepoint(pos):
                        return _out("dismiss", pending_flip, pending_theme, pending_accent,
                                    pending_units, pending_share, pending_window, pending_summary, pending_games, pending_debrief, pending_saver, pending_record, pending_web_mode, pending_show_sync,
                                pending_rim, pending_shift)
                    hit = _hit(rects, pos)
                    if hit and hit.startswith("tab:"):
                        tab = hit[4:]
                        if tab != active_tab:
                            active_tab = tab
                            hovered = None
                            rects = self._build_rects(show_menu_action, active_tab,
                                                      show_data_tabs)
                    elif hit and hit.startswith("theme:"):
                        t = hit[6:]
                        if t != pending_theme:
                            pending_theme = t
                            apply_theme(t)
                    elif hit and hit.startswith("temp:"):
                        # Applied live, like the preset; the caller saves
                        # units.get_temp_unit() when settings closes.
                        units.set_temp_unit(hit[5:])
                    elif hit and hit.startswith("units:"):
                        u = hit[6:]
                        if u != pending_units:
                            pending_units = u
                            units.set_unit_system(u)
                    elif hit and hit.startswith("win:"):
                        pending_window = int(hit[4:])
                        if on_window_change:
                            on_window_change(pending_window)
                    elif hit and hit.startswith("game:"):
                        gid = hit[5:]
                        if pending_games.get(gid, True):
                            # Refuse to disable the last enabled game
                            if sum(pending_games.values()) > 1:
                                pending_games[gid] = False
                        else:
                            pending_games[gid] = True
                    elif hit == "flip":
                        pending_flip = not pending_flip
                    elif hit == "summary":
                        pending_summary = not pending_summary
                    elif hit == "debrief":
                        pending_debrief = not pending_debrief
                    elif hit == "screensaver":
                        pending_saver = not pending_saver
                    elif hit == "record":
                        pending_record = not pending_record
                    elif hit == "rim":
                        pending_rim = not pending_rim
                    elif hit == "shift_lights":
                        pending_shift = not pending_shift
                    elif hit == "show_sync":
                        pending_show_sync = not pending_show_sync
                    elif hit and hit.startswith("web:"):
                        pending_web_mode = hit[4:]
                        if on_web_mode_change:
                            on_web_mode_change(pending_web_mode)
                        if get_server_url:
                            current_url = get_server_url()
                    elif hit == "show_qr":
                        if self._pairing_code:
                            from core import config_store as _cs
                            if start_setup and end_setup:
                                token = start_setup()
                                qurl = _cs.setup_url(_cs.load(), token)
                                try:
                                    self._show_qr_modal(screen, qurl,
                                                        self._pairing_code, pending_flip)
                                finally:
                                    end_setup()
                            else:
                                # No server handle (unexpected) — fall back to the
                                # app URL so the QR still shows something usable.
                                qurl = _cs.pwa_url(_cs.load(), self._pairing_code)
                                self._show_qr_modal(screen, qurl,
                                                    self._pairing_code, pending_flip,
                                                    "SCAN TO OPEN THE COMPANION")
                    elif hit == "cvd":
                        pending_accent = "colourblind" if pending_accent != "colourblind" else "standard"
                        apply_accent_mode(pending_accent)
                    elif hit == "rebuild_index":
                        if rebuild_state == "idle" and on_rebuild_index:
                            rebuilt_count = on_rebuild_index()
                            rebuild_state = "done"
                    elif hit == "setup_offline":
                        if setup_state != "working" and on_setup_offline:
                            # Show a "working" frame first — the call blocks
                            # (first run downloads the Pyodide engine).
                            setup_state = "working"
                            self._setup_working_frame(screen, frozen, pending_flip)
                            try:
                                setup_msg = on_setup_offline() or ""
                            except Exception as e:                     # never crash settings
                                setup_msg = str(e)[:60]
                            setup_state = "error" if setup_msg else "done"
                    elif hit == "share_logs":
                        pending_share = not pending_share
                        if on_share_logs_toggle:
                            on_share_logs_toggle(pending_share)
                        if get_server_url:
                            current_url = get_server_url()
                    elif hit in ("dismiss", "menu"):
                        return _out(hit, pending_flip, pending_theme, pending_accent,
                                    pending_units, pending_share, pending_window, pending_summary, pending_games, pending_debrief, pending_saver, pending_record, pending_web_mode, pending_show_sync,
                                pending_rim, pending_shift)

                elif event.type == pygame.MOUSEMOTION:
                    hovered = _hit(rects, flip_pos(event.pos, pending_flip))

            self._draw(screen, frozen, pending_flip, pending_theme, pending_accent,
                       pending_units, active_tab, hovered, rects,
                       show_data_tabs, pending_share, current_url, pending_window,
                       rebuild_state, rebuilt_count, pending_summary, pending_games, pending_debrief,
                       pending_saver, pending_record, pending_web_mode, pending_show_sync,
                       setup_state, setup_msg, pending_rim, pending_shift)
            pygame.display.flip()
            clock.tick(30)

    # ── Layout ───────────────────────────────────────────────────────────────

    def _build_rects(self, show_menu_action: bool = True, active_tab: str = "display",
                     show_data_tabs: bool = False) -> dict:
        rects = {}
        px    = _CX + _PAD
        cx    = _CX + _CW // 2
        tabs  = _TABS_MENU if show_data_tabs else _TABS_BASE
        tab_w = _PW // len(tabs) - _TAB_GAP + (_TAB_GAP // len(tabs))

        # Compute a clean uniform tab width that fits
        total_gap = _TAB_GAP * (len(tabs) - 1)
        tab_w     = (_PW - total_gap) // len(tabs)

        # Tab bar — centred
        total_w = tab_w * len(tabs) + _TAB_GAP * (len(tabs) - 1)
        tx = cx - total_w // 2
        for tab_id, _ in tabs:
            rects[f"tab:{tab_id}"] = pygame.Rect(tx, _CY + _Y_TABS, tab_w, _TAB_H)
            tx += tab_w + _TAB_GAP

        if active_tab == "display":
            for i, tid in enumerate(THEME_ORDER):
                bx = px + i * (_TBTN_W + _TBTN_GAP)
                rects[f"theme:{tid}"] = pygame.Rect(bx, _CY + _Y_THEME_BTN, _TBTN_W, _THEME_BTN_H)

            rects["flip"] = pygame.Rect(
                px + _PW - _FTGL_W,
                _CY + _Y_FLIP_ROW + (_TGL_ROW_H - _FTGL_H) // 2,
                _FTGL_W, _FTGL_H,
            )
            rects["cvd"] = pygame.Rect(
                px + _PW - _FTGL_W,
                _CY + _Y_CVD_ROW + (_TGL_ROW_H - _FTGL_H) // 2,
                _FTGL_W, _FTGL_H,
            )
            rects["summary"] = pygame.Rect(
                px + _PW - _FTGL_W,
                _CY + _Y_SUMMARY_ROW + (_TGL_ROW_H - _FTGL_H) // 2,
                _FTGL_W, _FTGL_H,
            )
            rects["debrief"] = pygame.Rect(
                px + _PW - _FTGL_W,
                _CY + _Y_DEBRIEF_ROW + (_TGL_ROW_H - _FTGL_H) // 2,
                _FTGL_W, _FTGL_H,
            )
            rects["screensaver"] = pygame.Rect(
                px + _PW - _FTGL_W,
                _CY + _Y_SCREENSAVER_ROW + (_TGL_ROW_H - _FTGL_H) // 2,
                _FTGL_W, _FTGL_H,
            )

        elif active_tab == "units":
            for i, sid in enumerate(units.UNIT_ORDER):
                bx = px + i * (_UBTN_W + _UBTN_GAP)
                rects[f"units:{sid}"] = pygame.Rect(bx, _CY + _Y_UNITS_BTN, _UBTN_W, _UNITS_BTN_H)
            for i, tu in enumerate(units.TEMP_UNITS):
                bx = px + i * (_UBTN_W + _UBTN_GAP)
                rects[f"temp:{tu}"] = pygame.Rect(bx, _CY + _Y_TEMP_BTN, _UBTN_W, _TEMP_BTN_H)

        elif active_tab == "games":
            for i, game in enumerate(getattr(self, "_games", [])):
                ry = _CY + _Y_GAMES_ROW0 + i * (_TGL_ROW_H + 4)
                rects[f"game:{game['id']}"] = pygame.Rect(
                    px + _PW - _FTGL_W,
                    ry + (_TGL_ROW_H - _FTGL_H) // 2,
                    _FTGL_W, _FTGL_H,
                )

        elif active_tab == "data":
            rects["rebuild_index"] = pygame.Rect(px, _CY + _Y_DATA_REBUILD,
                                                 _PW, _REBUILD_BTN_H)
            rects["record"] = pygame.Rect(
                px + _PW - _FTGL_W,
                _CY + _Y_DATA_RECORD + (_TGL_ROW_H - _FTGL_H) // 2,
                _FTGL_W, _FTGL_H,
            )
            rects["rim"] = pygame.Rect(
                px + _PW - _FTGL_W,
                _CY + _Y_DATA_RIM + (_TGL_ROW_H - _FTGL_H) // 2,
                _FTGL_W, _FTGL_H,
            )
            rects["shift_lights"] = pygame.Rect(
                px + _PW - _FTGL_W,
                _CY + _Y_DATA_SHIFT + (_TGL_ROW_H - _FTGL_H) // 2,
                _FTGL_W, _FTGL_H,
            )

        elif active_tab == "companion":
            for i, (mode, _label) in enumerate(_WEB_OPTIONS):
                bx = px + i * (_WEB_BTN_W + _WEB_GAP)
                rects[f"web:{mode}"] = pygame.Rect(bx, _CY + _Y_COMP_WEB_BTNS,
                                                   _WEB_BTN_W, _WEB_BTN_H)
            # The server URL line doubles as the "show pairing QR" affordance.
            rects["show_qr"] = pygame.Rect(px, _CY + _Y_COMP_URL - 2, _PW, 24)
            rects["setup_offline"] = pygame.Rect(px, _CY + _Y_COMP_SETUP_BTN,
                                                 _PW, _SETUP_BTN_H)
            rects["show_sync"] = pygame.Rect(
                px + _PW - _FTGL_W,
                _CY + _Y_COMP_SHOW_ROW + (_TGL_ROW_H - _FTGL_H) // 2,
                _FTGL_W, _FTGL_H,
            )
            rects["share_logs"] = pygame.Rect(
                px + _PW - _FTGL_W,
                _CY + _Y_COMP_SHARE_ROW + (_TGL_ROW_H - _FTGL_H) // 2,
                _FTGL_W, _FTGL_H,
            )
            for i, (days, _label) in enumerate(_WIN_OPTIONS):
                bx = px + i * (_WIN_BTN_W + _WIN_GAP)
                rects[f"win:{days}"] = pygame.Rect(bx, _CY + _Y_COMP_WIN_BTNS,
                                                   _WIN_BTN_W, _WIN_BTN_H)

        # Quit / shutdown moved to the game menu's power button; settings only
        # ever closes itself (DISMISS) or returns to the menu mid-session (MENU).
        # A lone DISMISS is a normal-width button centred in the card rather than
        # a heavy full-width bar, matching the mid-session DISMISS/MENU pair.
        actions = ("dismiss", "menu") if show_menu_action else ("dismiss",)
        abw     = (_PW - _ABTN_GAP) // 2
        group_w = len(actions) * abw + _ABTN_GAP * (len(actions) - 1)
        start_x = cx - group_w // 2
        for i, key in enumerate(actions):
            rects[key] = pygame.Rect(
                start_x + i * (abw + _ABTN_GAP),
                _CY + _Y_ACTIONS,
                abw, _ACTION_H,
            )

        return rects

    # ── Rendering ────────────────────────────────────────────────────────────

    def _draw(self, screen, frozen, flip, theme_id, accent_mode, units_mode, active_tab,
              hovered, rects, in_menu: bool = False, share_logs: bool = False,
              server_url: str = "", window_days: int = 7,
              rebuild_state: str = "idle", rebuilt_count: int = 0,
              show_summary: bool = True, enabled_games: dict | None = None,
              debrief_on: bool = True, screensaver_on: bool = True,
              record_on: bool = False, web_mode: str = "menu",
              show_sync: bool = False, setup_state: str = "idle",
              setup_msg: str = "", rim_on: bool = False,
              shift_on: bool = True):
        from dashboard.widgets import design_system as DS

        screen.blit(frozen, (0, 0))

        scrim = pygame.Surface((800, 480), pygame.SRCALPHA)
        scrim.fill((0, 0, 0, 185))
        screen.blit(scrim, (0, 0))

        # Card
        card = pygame.Rect(_CX, _CY, _CW, _CH)
        DS.draw_chamfered(screen, card, DS.BORDER2, (0, 26, 0, 26), fill=DS.PANEL)

        px   = _CX + _PAD
        tabs = _TABS_MENU if in_menu else _TABS_BASE

        # Tab bar
        for tab_id, label in tabs:
            rect      = rects[f"tab:{tab_id}"]
            is_active = tab_id == active_tab
            is_hov    = hovered == f"tab:{tab_id}"
            border_c = DS.CYAN if is_active else (DS.BORDER2 if is_hov else DS.BORDER)
            DS.draw_chamfered(screen, rect, border_c, (0, 10, 0, 10),
                              width=2 if is_active else 1, glass=True)
            text_c = DS.on_panel(DS.CYAN) if is_active else DS.TEXT3
            s = self._font_btn.render(label, True, text_c)
            screen.blit(s, s.get_rect(center=rect.center))

        # Sep 1
        pygame.draw.line(screen, DS.BORDER, (px, _CY + _Y_SEP1), (px + _PW, _CY + _Y_SEP1))

        if active_tab == "display":
            lbl = self._font_label.render("THEME", True, DS.TEXT3)
            screen.blit(lbl, (px, _CY + _Y_THEME_LBL))

            for tid in THEME_ORDER:
                rect = rects[f"theme:{tid}"]
                self._draw_theme_btn(screen, rect, tid, theme_id, hovered == f"theme:{tid}")

            pygame.draw.line(screen, DS.BORDER, (px, _CY + _Y_SEP2), (px + _PW, _CY + _Y_SEP2))

            lbl = self._font_label.render("DISPLAY", True, DS.TEXT3)
            screen.blit(lbl, (px, _CY + _Y_DISP_LBL))

            fl = self._font_btn.render("Flip display  180°", True, DS.TEXT2)
            screen.blit(fl, (px, _CY + _Y_FLIP_ROW + (_TGL_ROW_H - fl.get_height()) // 2))
            self._draw_toggle(screen, rects["flip"], flip, hovered == "flip")

            cvd = self._font_btn.render("Colour-blind safe colours", True, DS.TEXT2)
            screen.blit(cvd, (px, _CY + _Y_CVD_ROW + (_TGL_ROW_H - cvd.get_height()) // 2))
            self._draw_toggle(screen, rects["cvd"], accent_mode == "colourblind", hovered == "cvd")

            sm = self._font_btn.render("End-of-session summary", True, DS.TEXT2)
            screen.blit(sm, (px, _CY + _Y_SUMMARY_ROW + (_TGL_ROW_H - sm.get_height()) // 2))
            self._draw_toggle(screen, rects["summary"], show_summary, hovered == "summary")

            db = self._font_btn.render("Post-session questions", True, DS.TEXT2)
            screen.blit(db, (px, _CY + _Y_DEBRIEF_ROW + (_TGL_ROW_H - db.get_height()) // 2))
            self._draw_toggle(screen, rects["debrief"], debrief_on, hovered == "debrief")

            ss = self._font_btn.render("Menu screensaver", True, DS.TEXT2)
            screen.blit(ss, (px, _CY + _Y_SCREENSAVER_ROW + (_TGL_ROW_H - ss.get_height()) // 2))
            self._draw_toggle(screen, rects["screensaver"], screensaver_on, hovered == "screensaver")

        elif active_tab == "units":
            for sid in units.UNIT_ORDER:
                rect = rects[f"units:{sid}"]
                self._draw_units_btn(screen, rect, sid, units_mode, hovered == f"units:{sid}")
            lbl = self._font_label.render("TEMPERATURE", True, DS.TEXT3)
            screen.blit(lbl, (px, _CY + _Y_TEMP_LBL))
            names = {"C": "°C  CELSIUS", "F": "°F  FAHRENHEIT"}
            for tu in units.TEMP_UNITS:
                rect = rects[f"temp:{tu}"]
                on = tu == units.get_temp_unit()
                hov = hovered == f"temp:{tu}"
                colour, width = ((DS.CYAN, 2) if on
                                 else (DS.BORDER2, 1) if hov else (DS.BORDER, 1))
                DS.draw_chamfered(screen, rect, colour, (0, 12, 0, 12), width=width)
                t = self._font_btn.render(names[tu], True, DS.TEXT if on else DS.TEXT3)
                screen.blit(t, t.get_rect(center=rect.center))

        elif active_tab == "games":
            lbl = self._font_label.render("GAMES SHOWN ON THE MENU", True, DS.TEXT3)
            screen.blit(lbl, (px, _CY + _Y_GAMES_LBL))
            for i, game in enumerate(getattr(self, "_games", [])):
                ry = _CY + _Y_GAMES_ROW0 + i * (_TGL_ROW_H + 4)
                name = self._font_btn.render(game["name"], True, DS.TEXT2)
                screen.blit(name, (px, ry + (_TGL_ROW_H - name.get_height()) // 2))
                key = f"game:{game['id']}"
                self._draw_toggle(screen, rects[key],
                                  (enabled_games or {}).get(game["id"], True),
                                  hovered == key)

        elif active_tab == "data":
            # Session index (records DB rebuild).
            lbl = self._font_label.render("SESSION INDEX", True, DS.TEXT3)
            screen.blit(lbl, (px, _CY + _Y_DATA_INDEX_LBL))
            self._draw_rebuild_btn(screen, rects["rebuild_index"],
                                   rebuild_state, rebuilt_count,
                                   hovered == "rebuild_index")

            pygame.draw.line(screen, DS.BORDER,
                             (px, _CY + _Y_DATA_SEP), (px + _PW, _CY + _Y_DATA_SEP))

            # Track mapping (RECORD pill on the game picker).
            tl = self._font_label.render("TRACK MAPPING", True, DS.TEXT3)
            screen.blit(tl, (px, _CY + _Y_DATA_RECORD_LBL))
            rc = self._font_btn.render("Show RECORD button", True, DS.TEXT2)
            screen.blit(rc, (px, _CY + _Y_DATA_RECORD + (_TGL_ROW_H - rc.get_height()) // 2))
            self._draw_toggle(screen, rects["record"], record_on, hovered == "record")

            # Steering-wheel rim display. Here rather than on DISPLAY, which
            # has no room left, and beside the RECORD pill because it is the
            # same kind of switch: optional hardware, off for everyone who
            # does not own any.
            pygame.draw.line(screen, DS.BORDER,
                             (px, _CY + _Y_DATA_RIM_SEP), (px + _PW, _CY + _Y_DATA_RIM_SEP))
            wl = self._font_label.render("STEERING-WHEEL RIM DISPLAY", True, DS.TEXT3)
            screen.blit(wl, (px, _CY + _Y_DATA_RIM_LBL))
            wc = self._font_btn.render("Send car state to the rim", True, DS.TEXT2)
            screen.blit(wc, (px, _CY + _Y_DATA_RIM + (_TGL_ROW_H - wc.get_height()) // 2))
            self._draw_toggle(screen, rects["rim"], rim_on, hovered == "rim")

            # The 7" screen's shift-light strip. A wheel with LEDs of its own
            # (the RS50 has a strip built in) makes this a second copy, a
            # few milliseconds out of step with the first. Hardware again,
            # hence DATA.
            pygame.draw.line(screen, DS.BORDER,
                             (px, _CY + _Y_DATA_SHIFT_SEP),
                             (px + _PW, _CY + _Y_DATA_SHIFT_SEP))
            sl = self._font_label.render("SHIFT LIGHTS", True, DS.TEXT3)
            screen.blit(sl, (px, _CY + _Y_DATA_SHIFT_LBL))
            sc = self._font_btn.render(
                "Show shift lights  (off if your wheel has its own)",
                True, DS.TEXT2)
            screen.blit(sc, (px, _CY + _Y_DATA_SHIFT
                             + (_TGL_ROW_H - sc.get_height()) // 2))
            self._draw_toggle(screen, rects["shift_lights"], shift_on,
                              hovered == "shift_lights")

        elif active_tab == "companion":
            # ── Web companion (browser) — the general-public feature, up top ──
            wl = self._font_label.render("WEB COMPANION (BROWSER)", True, DS.TEXT3)
            screen.blit(wl, (px, _CY + _Y_COMP_WEB_LBL))
            for mode, label in _WEB_OPTIONS:
                self._draw_seg_btn(screen, rects[f"web:{mode}"], label,
                                   web_mode == mode, hovered == f"web:{mode}")

            code = getattr(self, "_pairing_code", "")
            server_live = (share_logs or web_mode != "off") and server_url
            if server_live:
                url_s = self._font_url.render(server_url, True, DS.on_panel(DS.CYAN))
                screen.blit(url_s, (px, _CY + _Y_COMP_URL))
                # Tap hint — the URL row opens the scannable pairing QR.
                if code and web_mode != "off":
                    tip = self._font_url.render("· TAP FOR QR", True, DS.TEXT3)
                    screen.blit(tip, (px + url_s.get_width() + 10, _CY + _Y_COMP_URL))
            if server_live and code:
                # The companion asks for this once when pairing.
                code_s = self._font_url.render(f"PAIRING CODE  {code}",
                                               True, DS.on_panel(DS.AMBER))
                screen.blit(code_s, code_s.get_rect(
                    topright=(px + _PW, _CY + _Y_COMP_URL)))

            # ── Offline phone app (Pyodide PWA served over HTTPS) ──
            ol = self._font_label.render("OFFLINE PHONE APP", True, DS.TEXT3)
            screen.blit(ol, (px, _CY + _Y_COMP_SETUP_LBL))
            self._draw_setup_btn(screen, rects["setup_offline"], setup_state,
                                 setup_msg, hovered == "setup_offline")

            pygame.draw.line(screen, DS.BORDER,
                             (px, _CY + _Y_COMP_SEP), (px + _PW, _CY + _Y_COMP_SEP))

            # ── Pythonista companion sync (iOS app; hidden pill by default) ──
            sh = self._font_label.render("PYTHONISTA SYNC", True, DS.TEXT3)
            screen.blit(sh, (px, _CY + _Y_COMP_SYNC_LBL))

            ss = self._font_btn.render("Show SYNC button", True, DS.TEXT2)
            screen.blit(ss, (px, _CY + _Y_COMP_SHOW_ROW + (_TGL_ROW_H - ss.get_height()) // 2))
            self._draw_toggle(screen, rects["show_sync"], show_sync, hovered == "show_sync")

            sl = self._font_btn.render("Share logs over Wi-Fi", True, DS.TEXT2)
            screen.blit(sl, (px, _CY + _Y_COMP_SHARE_ROW + (_TGL_ROW_H - sl.get_height()) // 2))
            self._draw_toggle(screen, rects["share_logs"], share_logs, hovered == "share_logs")

            # Share window — what index.json lists for download. Session files
            # themselves are always kept (history database).
            wlbl = self._font_label.render("SHARE SESSIONS FROM THE LAST", True, DS.TEXT3)
            screen.blit(wlbl, (px, _CY + _Y_COMP_WIN_LBL))
            for i, (days, label) in enumerate(_WIN_OPTIONS):
                rect      = rects[f"win:{days}"]
                is_active = days == window_days
                is_hov    = hovered == f"win:{days}"
                self._draw_window_btn(screen, rect, label, is_active, is_hov)

        # Sep 3
        pygame.draw.line(screen, DS.BORDER, (px, _CY + _Y_SEP3), (px + _PW, _CY + _Y_SEP3))

        # Action buttons — only draw ones present in rects
        _ACTION_STYLES = {
            "dismiss":  (DS.TEXT,  "DISMISS"),
            "menu":     (DS.AMBER, "MENU"),
        }
        for key, (color, label) in _ACTION_STYLES.items():
            if key not in rects:
                continue
            rect   = rects[key]
            is_hov = hovered == key
            DS.draw_chamfered(screen, rect, color if is_hov else DS.BORDER,
                              (0, 12, 0, 12), glass=True)
            s = self._font_btn.render(label, True, color if is_hov else DS.TEXT3)
            screen.blit(s, s.get_rect(center=rect.center))

        flip_surface(screen, flip)

    def _draw_toggle(self, screen, rect, on, hovered):
        from dashboard.widgets import design_system as DS
        cut = (0, 12, 0, 12)
        if on:
            DS.draw_chamfered(screen, rect, DS.CYAN, cut, fill=DS.CYAN)
            ts = self._font_btn.render("ON", True, DS.INK)
        else:
            DS.draw_chamfered(screen, rect, DS.BORDER2 if hovered else DS.BORDER,
                              cut, glass=True)
            ts = self._font_btn.render("OFF", True, DS.TEXT3)
        screen.blit(ts, ts.get_rect(center=rect.center))

    def _draw_rebuild_btn(self, screen, rect, state: str, count: int, hovered: bool):
        from dashboard.widgets import design_system as DS
        if state == "done":
            border = DS.BORDER
            label = ("1 SESSION INDEXED" if count == 1
                     else f"{count} SESSIONS INDEXED")
            color = DS.TEXT3
        else:
            border = DS.CYAN if hovered else DS.BORDER
            label, color = "REBUILD SESSION INDEX", (DS.on_panel(DS.CYAN) if hovered else DS.TEXT3)
        DS.draw_chamfered(screen, rect, border, (0, 12, 0, 12), glass=True)
        s = self._font_btn.render(label, True, color)
        screen.blit(s, s.get_rect(center=rect.center))

    def _draw_setup_btn(self, screen, rect, state: str, msg: str, hovered: bool):
        """Build/rebuild the offline phone app (runs setup_offline.py)."""
        from dashboard.widgets import design_system as DS
        if state == "working":
            border, label, color = DS.CYAN, "WORKING…", DS.on_panel(DS.CYAN)
        elif state == "done":
            border, label, color = DS.GREEN, "DONE — TAP THE QR ABOVE", DS.GREEN
        elif state == "error":
            border = DS.RED
            label = (msg or "SETUP FAILED").upper()[:44]
            color = DS.RED
        else:
            border = DS.CYAN if hovered else DS.BORDER
            label = "SET UP / REBUILD OFFLINE APP"
            color = DS.on_panel(DS.CYAN) if hovered else DS.TEXT3
        DS.draw_chamfered(screen, rect, border, (0, 12, 0, 12), glass=True)
        s = self._font_btn.render(label, True, color)
        screen.blit(s, s.get_rect(center=rect.center))

    def _setup_working_frame(self, screen, frozen, flip):
        """One 'please wait' frame drawn before the (blocking) setup call, so the
        UI doesn't look frozen while the build/download runs."""
        from dashboard.widgets import design_system as DS
        screen.blit(frozen, (0, 0))
        scrim = pygame.Surface((800, 480), pygame.SRCALPHA)
        scrim.fill((0, 0, 0, 210))
        screen.blit(scrim, (0, 0))
        a = self._font_label.render("SETTING UP OFFLINE APP…", True, DS.on_panel(DS.CYAN))
        b = self._font_url.render("First run downloads the engine — this can take a minute.",
                                  True, DS.TEXT3)
        screen.blit(a, a.get_rect(center=(400, 232)))
        screen.blit(b, b.get_rect(center=(400, 258)))
        flip_surface(screen, flip)
        pygame.display.flip()

    def _draw_window_btn(self, screen, rect, label: str, is_active: bool, hovered: bool):
        from dashboard.widgets import design_system as DS
        r = 8
        colour, width = ((DS.CYAN, 2) if is_active
                         else (DS.BORDER2, 1) if hovered else (DS.BORDER, 1))
        DS.draw_chamfered(screen, rect, colour, (0, 12, 0, 12),
                          width=width, glass=True)
        text_c = DS.TEXT if is_active else DS.TEXT3
        s = self._font_btn.render(label, True, text_c)
        screen.blit(s, s.get_rect(center=rect.center))
        if is_active:
            pygame.draw.circle(screen, DS.CYAN, (rect.centerx, rect.bottom - 10), 3)
        else:
            pygame.draw.circle(screen, DS.BORDER2, (rect.centerx, rect.bottom - 10), 3, 1)

    def _draw_seg_btn(self, screen, rect, label: str, is_active: bool, hovered: bool):
        """Compact segmented-control button (web-companion off/menu/always)."""
        from dashboard.widgets import design_system as DS
        r = 7
        colour, width = ((DS.CYAN, 2) if is_active
                         else (DS.BORDER2, 1) if hovered else (DS.BORDER, 1))
        DS.draw_chamfered(screen, rect, colour, (0, 10, 0, 10),
                          width=width, glass=True)
        s = self._font_label.render(label, True, DS.TEXT if is_active else DS.TEXT3)
        screen.blit(s, s.get_rect(center=rect.center))

    def _show_qr_modal(self, screen, server_url: str, code: str, flip: bool,
                       caption: str = "SCAN TO SET UP THIS DEVICE"):
        """Full-screen scannable QR for `server_url`. Blocks until any tap / ESC,
        then returns to the settings overlay.

        Normally points at the device-pairing setup wizard (http://<host>:8765/
        setup?token=…) — walking a new phone through trusting the cert, opening
        the app and adding it to the Home Screen. The token gates the wizard + the
        cert download and is live only while this QR is shown, so the caller opens
        a setup session before and closes it after."""
        from core import qr_render
        from dashboard.widgets import design_system as DS
        url = server_url
        host_label = url.split("://", 1)[-1].split("?", 1)[0]  # host:8765/setup
        try:
            module_px = min(7, max(3, qr_render.fit_module_px(url, 320)))
            qr_surf = qr_render.to_surface(url, module_px=module_px,
                                           dark=(20, 20, 20), light=(245, 245, 245))
        except Exception:
            return
        frozen = screen.copy()
        clock  = pygame.time.Clock()
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return
                if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    return
                if event.type == pygame.MOUSEBUTTONDOWN:
                    return
            screen.blit(frozen, (0, 0))
            scrim = pygame.Surface((800, 480), pygame.SRCALPHA)
            scrim.fill((0, 0, 0, 220))
            screen.blit(scrim, (0, 0))
            qr_rect = qr_surf.get_rect(center=(400, 218))
            pad = pygame.Rect(qr_rect.x - 14, qr_rect.y - 14,
                              qr_rect.width + 28, qr_rect.height + 28)
            pygame.draw.rect(screen, (245, 245, 245), pad, border_radius=12)
            screen.blit(qr_surf, qr_rect)
            cap = self._font_label.render(caption, True, DS.TEXT2)
            screen.blit(cap, cap.get_rect(center=(400, qr_rect.bottom + 34)))
            sub = self._font_url.render(f"{host_label}   ·   TAP TO CLOSE",
                                        True, DS.TEXT3)
            screen.blit(sub, sub.get_rect(center=(400, qr_rect.bottom + 56)))
            flip_surface(screen, flip)
            pygame.display.flip()
            clock.tick(30)

    def _draw_theme_btn(self, screen, rect, theme_id, active_id, hovered):
        from dashboard.widgets import design_system as DS
        preset    = THEMES[theme_id]
        is_active = theme_id == active_id
        r         = 8

        DS.draw_chamfered(screen, rect, preset["BORDER"], (0, 12, 0, 12),
                          fill=preset["PANEL"])

        sw_rect = pygame.Rect(rect.x + 8, rect.y + 10, rect.width - 16, 16)
        pygame.draw.rect(screen, preset["BG"], sw_rect, border_radius=3)
        bw = (sw_rect.width - 8) // 3
        for i in range(3):
            br = pygame.Rect(sw_rect.x + 2 + i * (bw + 2), sw_rect.y + 3, bw, sw_rect.height - 6)
            pygame.draw.rect(screen, preset["PANEL2"], br, border_radius=2)

        name_s = self._font_btn.render(preset["name"], True, DS.TEXT if is_active else DS.TEXT3)
        screen.blit(name_s, name_s.get_rect(center=(rect.centerx, rect.y + rect.height - 22)))

        dot_y = rect.bottom - 9
        if is_active:
            pygame.draw.circle(screen, DS.CYAN, (rect.centerx, dot_y), 3)
        else:
            pygame.draw.circle(screen, preset["BORDER2"], (rect.centerx, dot_y), 3, 1)

        if is_active or hovered:
            DS.draw_chamfered(screen, rect, DS.CYAN if is_active else DS.BORDER2,
                              (0, 12, 0, 12), width=2 if is_active else 1)

    def _draw_units_btn(self, screen, rect, sys_id, active_id, hovered):
        from dashboard.widgets import design_system as DS
        preset    = units.UNIT_SYSTEMS[sys_id]
        is_active = sys_id == active_id
        r         = 10

        title_s = self._font_hdr.render(preset["name"], True, DS.TEXT if is_active else DS.TEXT3)
        screen.blit(title_s, title_s.get_rect(midtop=(rect.centerx, rect.y + 18)))

        # Temperature is chosen on its own row below, not by the preset.
        rows = [
            ("Speed",         preset["speed"]),
            ("Distance",      "km" if sys_id == "metric" else "miles"),
            ("Tyre pressure", preset["pressure"]),
        ]
        row_y = rect.y + 18 + title_s.get_height() + 18
        for label, value in rows:
            lbl_s = self._font_btn.render(label, True, DS.TEXT3)
            val_s = self._font_btn.render(value, True, DS.TEXT2)
            screen.blit(lbl_s, (rect.x + 24, row_y))
            screen.blit(val_s, val_s.get_rect(topright=(rect.right - 24, row_y)))
            row_y += lbl_s.get_height() + 12

        dot_y = rect.bottom - 14
        if is_active:
            pygame.draw.circle(screen, DS.CYAN, (rect.centerx, dot_y), 3)
        else:
            pygame.draw.circle(screen, DS.BORDER2, (rect.centerx, dot_y), 3, 1)

        colour, width = ((DS.CYAN, 2) if is_active
                         else (DS.BORDER2, 1) if hovered else (DS.BORDER, 1))
        DS.draw_chamfered(screen, rect, colour, (0, 14, 0, 14), width=width)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _out(action: str, flip: bool, theme: str, accent_mode: str, units_mode: str,
         share_logs: bool = False, share_window_days: int = 7,
         show_session_summary: bool = True,
         enabled_games: dict | None = None,
         debrief_enabled: bool = True,
         screensaver_enabled: bool = True,
         record_button_enabled: bool = False,
         web_app_mode: str = "menu",
         show_sync_button: bool = False,
         rim_display: bool = False,
         show_shift_lights: bool = True) -> dict:
    return {
        "action":               action,
        "flip":                 flip,
        "theme":                theme,
        "accent_mode":          accent_mode,
        "units":                units_mode,
        "share_logs":           share_logs,
        "share_window_days":    share_window_days,
        "show_session_summary": show_session_summary,
        "enabled_games":        enabled_games or {},
        "debrief_enabled":      debrief_enabled,
        "screensaver_enabled":  screensaver_enabled,
        "record_button_enabled": record_button_enabled,
        "web_app_mode":         web_app_mode,
        "show_sync_button":     show_sync_button,
        "rim_display":          rim_display,
        "show_shift_lights":    show_shift_lights,
    }


def _hit(rects: dict, pos) -> str | None:
    for key, rect in rects.items():
        if rect.collidepoint(pos):
            return key
    return None
