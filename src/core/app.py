import logging
import math
import sys
import time
import pygame

from core.dashboard_manager import DashboardManager
from core.flip import flip_pos, flip_surface

# Long-press starts showing the indicator after this many seconds of holding
_INDICATOR_DELAY = 0.2

# Below this speed (km/h) a zero-lap car counts as sitting in the garage —
# the pre-session card's "in the garage" signal when the game isn't paused
# (F1 Time Trial reports neither game_paused nor in_pits there).
_GARAGE_SPEED_KMH = 5.0

# Throttle fraction that counts as "getting ready to launch" — enough to be a
# deliberate build against the clutch, not a twitch. See _launch_imminent.
_LAUNCH_THROTTLE = 0.15

# Rim display status timing. Silence longer than this means the game stopped
# sending — generous enough to ride out a dropped packet at 30 Hz, short
# enough that quitting to the game's menu shows on the wheel almost at once.
_RIM_STALE_S = 2.0
# How long a non-LIVE status must hold before the rim is told. See
# App._rim_status for why this is one-directional.
_RIM_DWELL_S = 0.5


class App:
    WIDTH, HEIGHT = 800, 480
    QUIT_HOLD_SECONDS = 2.0

    def __init__(
        self,
        telemetry_source,
        fps: int = 30,
        flip_display: bool = True,
        force_config: str = None,
        game_label: str = "",
        game_color: tuple = None,
        theme: str = "charcoal",
        accent_mode: str = "standard",
        units: str = "metric",
        show_cursor: bool = False,
        session_logger=None,
        log_server=None,
        share_logs: bool = False,
        share_window_days: int = 7,
        logs_dir: str = "",
        show_session_summary: bool = True,
        debrief_enabled: bool = True,
        record_track: bool = False,
        tracks_dir: str = "",
        rim_link=None,
    ):
        self._telemetry          = telemetry_source
        self._fps                = fps
        self._flip               = flip_display
        self._force_config       = force_config
        self._game_label         = game_label
        self._game_color         = game_color
        self._current_theme      = theme
        self._current_accent     = accent_mode
        self._current_units      = units
        self._show_cursor        = show_cursor
        self._session_logger     = session_logger
        self._log_server         = log_server
        # Owned by main, not here: it has to outlive the dashboard so the
        # rim stays lit at the menu and through the post-session screens.
        self._rim                = rim_link
        self._rim_status_shown   = 0      # RIM_LIVE — what the rim was last told
        self._rim_status_want    = 0      # a candidate serving its dwell
        self._rim_status_since   = 0.0    # monotonic when that candidate began
        self._rim_to_beat        = 0.0    # best lap here from history
        self._rim_to_beat_combo  = None   # what that figure was looked up for
        self._share_logs         = share_logs
        self._share_window       = share_window_days
        self._logs_dir           = logs_dir
        self._show_summary       = show_session_summary
        self._debrief_enabled    = debrief_enabled
        self._record_track       = record_track
        self._tracks_dir         = tracks_dir
        # Recording a track is not a driven session — never log it as an attempt.
        if record_track:
            self._session_logger = None
        # End-of-session summary overlay state (set on session rotation)
        self._summary_view       = None
        self._pit_card_shown     = False
        # Set while the SESSION SO FAR card is up in an F1 garage: tapping
        # past it opens the live garage view (core/garage_view.py). Driving
        # away does not — the field is no use to a car already rolling.
        self._garage_after_card  = False
        self._pre_session_shown  = False   # per-session latch for the
                                           # zero-lap garage NEXT GOAL card
        self._pre_session_diag   = False   # one-shot "why not shown" log
        self._debrief_after      = None   # csv path to debrief once its
                                          # rotation summary is dismissed
        self._drive_detector     = None
        # "What kind of car is this?" (core/car_class_card.py): armed again
        # each time the car is driven, so a card driven away from unanswered
        # comes back at the next stop; NOT NOW silences a car for the run.
        self._class_card_armed   = True
        self._class_not_now      = set()
        # The double-tap lap menu (core/lap_menu.py) — invalidate a lap from
        # the cockpit, on whichever screen was double-tapped.
        from core.lap_menu import DoubleTap, LapMenu
        self._lap_menu           = LapMenu()
        self._double_tap         = DoubleTap()
        self._lap_menu_strip     = None
        self._ended_from_summary = False  # driver pressed END SESSION on a
                                          # card — skip the repeat summary
                                          # on the way to the menu

    def _ensure_always_web_server(self) -> None:
        """Start the log server for the web companion when web_app_mode is
        'always' so /app is reachable during gameplay. Modes 'menu'/'off' leave
        the gameplay server down (started only while settings are open)."""
        if self._log_server is None:
            return
        from core import config_store
        mode = config_store.web_app_mode(config_store.load())
        self._log_server.set_web_enabled(mode != "off")
        if mode == "always":
            self._log_server.set_token(config_store.api_token(config_store.load()))
            self._log_server.set_window(self._share_window)
            self._log_server.set_tracks_dir(self._tracks_dir)
            if not self._log_server.running:
                self._log_server.start(self._logs_dir)

    def run(self, screen: pygame.Surface | None = None) -> str:
        """
        Run the dashboard loop.

        Pass an existing pygame Surface to reuse it (menu-flow mode).
        When screen is None, pygame is initialised here and sys.exit() is called
        on shutdown (legacy / direct-launch behaviour).

        Returns "menu" (go back to game menu), "next" (session ended from the
        hold menu's END + NEXT — main shows the NEXT SESSION holding screen)
        or "quit" (exit completely). Ctrl+Q / window-close returns "quit".
        """
        own_pygame = screen is None
        if own_pygame:
            pygame.init()
            screen = pygame.display.set_mode((self.WIDTH, self.HEIGHT), pygame.FULLSCREEN)
            pygame.mouse.set_visible(self._show_cursor)
            pygame.display.set_caption("Shfonic Dash")

        # Web companion set to "always" keeps the server up during gameplay so a
        # phone on the LAN works mid-session (opt-in — for powerful Pis).
        self._ensure_always_web_server()

        clock = pygame.time.Clock()
        if self._record_track:
            # Track-recorder mode: a full-screen live tracing view stands in for
            # the dashboard manager. No session logger, summary, pit card or
            # debrief runs (the logger is None), so recording never surfaces as
            # a driven session.
            from dashboard.track_recorder_dashboard import TrackRecorderDashboard
            from core import config_store
            manager = TrackRecorderDashboard(
                self.WIDTH, self.HEIGHT, tracks_dir=self._tracks_dir,
                author=config_store.author(config_store.load()))
        else:
            from core import config_store, dashboard_prefs
            manager = DashboardManager(
                self.WIDTH, self.HEIGHT,
                force_config=self._force_config,
                game_label=self._game_label,
                game_color=self._game_color,
                telemetry_port=self._telemetry.port,
                show_shift_lights=config_store.show_shift_lights(
                    config_store.load()),
                layout_picks=dashboard_prefs.picks(config_store.load()),
            )

        self._telemetry.connect()

        result = "menu"
        running = True
        touch_start_time = None
        touch_active = False
        prev_session_file = (self._session_logger.active_file
                             if self._session_logger else None)
        prev_paused = False
        prev_results_state = None

        while running:
            for event in pygame.event.get():
                if hasattr(event, "pos"):
                    event.pos = flip_pos(event.pos, self._flip)

                if event.type == pygame.QUIT:
                    result = "quit"
                    running = False

                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        result = "menu"
                        running = False
                    elif event.key == pygame.K_q and pygame.key.get_mods() & pygame.KMOD_CTRL:
                        result = "quit"
                        running = False

                elif event.type == pygame.MOUSEBUTTONDOWN:
                    touch_start_time = time.time()
                    touch_active = True
                    if self._summary_view is None and not self._lap_menu_on_screen():
                        self._double_tap.down(event.pos, time.monotonic())

                elif event.type == pygame.MOUSEBUTTONUP:
                    touch_start_time = None
                    touch_active = False
                    if self._summary_view is not None:
                        # Tap dismisses the summary (or answers a debrief
                        # question, or arms/fires END SESSION); don't let the
                        # release reach the dashboard as a swipe.
                        if self._handle_summary_tap(event.pos, manager):
                            result = "menu"
                            running = False
                        continue
                    if self._lap_menu_on_screen():
                        # The strip takes every release while it is up — a
                        # miss does nothing rather than reaching the
                        # dashboard as half a swipe.
                        from core.lap_menu import hit
                        action = hit(self._lap_menu, event.pos)
                        if action:
                            self._lap_menu_action(action, manager)
                        manager.reset_touch()
                        continue
                    if self._double_tap.up(event.pos, time.monotonic()):
                        self._open_lap_menu("screen", manager)

                # The summary is a full-screen modal — the dashboard
                # doesn't receive events (no accidental config swipes).
                if self._summary_view is None:
                    manager.handle_event(event)

            hold_duration = (time.time() - touch_start_time) if touch_active and touch_start_time else 0.0

            data = self._telemetry.read()
            self._lap_menu.tick(time.monotonic())
            # TO BEAT for the boards (tile_sources "to_beat"): latched per
            # combo in _to_beat, so this is a comparison, not a query.
            session_state = getattr(manager, "session", None)
            if session_state is not None:
                session_state.to_beat = self._to_beat(data)
            if self._rim is not None:
                self._handle_rim_events(manager)
            if self._rim is not None:
                # single-slot mailbox; never blocks. Theoretical comes from
                # SessionHistory rather than the snapshot because it is
                # accumulated across laps.
                target, target_label = self._rim_target(data, manager)
                # Theoretical is suppressed once a target has a label of its
                # own: the stopped screen has one secondary row, and "what
                # you need for Q2" beats "what your best sectors add up to"
                # at the moment you are deciding whether to go out again.
                # Theoretical is a hotlap idea anyway — session_summary.py
                # says so where it builds the same tile set.
                theo = (0.0 if target_label != "TO BEAT"
                        else getattr(manager.session, "theoretical_best", 0.0))
                # The flag the manager settled on last frame, not a fresh
                # decision: FlagAlert owns the green timer, so a second
                # caller would give the wheel and the screen different
                # answers about when racing resumed.
                self._rim.update(data, self._rim_status(data, manager),
                                 theo, target, manager.active_flag,
                                 manager.pit_phase,
                                 lap_menu=self._lap_menu.rim_bytes())
                # The game's name and the target's label. Sticky and
                # idempotent, so setting it every frame costs a comparison —
                # and it means a rim plugged in mid-session gets both.
                self._rim.set_ui(line1=self._game_label, line2=target_label,
                                 colour=self._game_color)
            if self._rim is not None:
                # Rim live → the Pi swaps to layouts that leave speed, gear,
                # revs and pedals to the wheel. `connected` is the link
                # thread's inbound liveness (the rim's 1 s heartbeat), not
                # "a write succeeded", which proves nothing on a reset board.
                manager.set_rim_active(self._rim.running
                                       and self._rim.connected)
            manager.update(data)
            if self._session_logger is not None:
                self._session_logger.update(data)
                new_file = self._session_logger.active_file
                if new_file != prev_session_file:
                    # A fresh session file — re-arm the pre-session card so the
                    # new session gets its own NEXT GOAL if it starts paused.
                    self._pre_session_shown = False
                    self._pre_session_diag = False
                    if prev_session_file is not None:
                        # Session rotated (e.g. practice -> qualifying): the old
                        # file just closed — summarise it over the new session,
                        # and queue its debrief for when the summary is tapped
                        # away (the only end-of-session moment an in-game switch
                        # ever gets).
                        self._show_summary_for(prev_session_file)
                        if self._debrief_enabled and self._summary_view is not None:
                            self._debrief_after = prev_session_file
                prev_session_file = new_file

            # Race classified: the result is final, so the race is genuinely
            # over even though the game still reports the session. Seal the
            # log and go straight to the summary — this is the moment the
            # driver wants the read, and it is what the holding screen has
            # been waiting on. Tapping it chains into the debrief exactly as a
            # rotated-away session does, on the same closed file.
            results_state = manager.results_state
            if (results_state == "saved" and prev_results_state != "saved"
                    and self._session_logger is not None
                    and self._session_logger.active_file):
                self._show_race_result()
                # The logger has no active file now; without this the rotation
                # branch above would see None != prev and replay the summary.
                prev_session_file = None
            prev_results_state = results_state

            # Pre-session goals card (see _pre_session_due): latched, not
            # edge-triggered, because the combo metadata arrives after pause.
            if self._pre_session_due(
                    data,
                    pre_session_shown=self._pre_session_shown,
                    summary_active=self._summary_view is not None,
                    active_file=(self._session_logger.active_file
                                 if self._session_logger else None),
                    lap_count=(self._session_logger.lap_count
                               if self._session_logger else 0),
                    top_speed=manager.session.top_speed):
                self._pre_session_shown = True
                self._show_pre_session_for(data)

            # Pause-screen summary: sessions that never rotate (hotlap/TT has
            # no "next session") and are never exited to the menu would
            # otherwise never show one. On the pause rising edge, summarise
            # the session so far from the still-open file (writes are
            # flushed per row; Z-row stats fall back to computed values).
            # Resuming and driving auto-dismisses; the next pause shows a
            # fresh summary including the new laps.
            # A race awaiting its classification is excluded: the game's own
            # results screen often reads as paused, and a summary built before
            # the final packet would both cover the holding screen and report
            # a race whose result isn't in yet.
            elif (data.game_paused and not prev_paused
                    and results_state != "pending"
                    and self._summary_view is None
                    and self._session_logger is not None
                    and self._session_logger.active_file
                    and self._session_logger.lap_count > 0):
                # allow_end: the pause menu is where a stint ends for a
                # session that never rotates, so the card offers END SESSION
                # alongside the tap-to-resume (the race result is the other
                # such moment — see _show_race_result).
                self._show_summary_for(self._session_logger.active_file,
                                       caption="SESSION PAUSED",
                                       allow_end=True,
                                       dismiss_hint="TAP TO RESUME")
            prev_paused = data.game_paused

            # Diagnostic (once per session): we're in a garage-like state
            # (paused or in the pits) with no card up and the trigger hasn't
            # fired — log exactly which precondition is missing so a "card not
            # showing" report is traceable without a capture. _pre_session_due
            # needs game_paused AND a track AND an open file AND zero laps.
            if (not self._pre_session_shown and not self._pre_session_diag
                    and self._summary_view is None
                    and self._session_logger is not None
                    and (data.game_paused or data.in_pits)):
                self._pre_session_diag = True
                import logging
                logging.getLogger("pre_session").info(
                    "pre-session not triggered yet: paused=%s in_pits=%s "
                    "track=%r active_file=%s laps=%s",
                    data.game_paused, data.in_pits, data.track,
                    bool(self._session_logger.active_file),
                    self._session_logger.lap_count)

            # Forza car the dashboard cannot classify: ask, while stopped.
            self._maybe_ask_car_class(data)

            # Mid-session pit card: stopped in the box during practice or
            # qualifying with laps banked → "how you're tracking" (the
            # session so far, same screen as the summary). Once per pit
            # visit; the pause path above covers menu-based garage returns.
            self._maybe_show_pit_card(data)

            # Auto-dismiss once the player is clearly driving the new session.
            # A pending or active debrief is abandoned (answers given so far
            # are kept) — never hold questions over a moving car.
            if (self._summary_view is not None and self._drive_detector is not None
                    and (self._drive_detector.update(data.speed, data.game_paused)
                         or self._launch_imminent(data, self._summary_view))):
                self._debrief_after = None
                if hasattr(self._summary_view, "finish"):
                    self._summary_view.finish()
                self._dismiss_summary(manager)

            if self._summary_view is not None:
                if hasattr(self._summary_view, "live_update"):
                    self._summary_view.live_update(data, manager.session)
                self._summary_view.render(screen)
            elif self._ended_from_summary:
                # END SESSION just fired and this is the loop's last frame —
                # it stays up through the log close and the debrief build.
                _draw_ending_screen(screen)
            else:
                manager.render(screen)
                if self._lap_menu_on_screen():
                    if self._lap_menu_strip is None:
                        from core.lap_menu import StripRenderer
                        self._lap_menu_strip = StripRenderer()
                    self._lap_menu_strip.draw(screen, self._lap_menu,
                                              time.monotonic())

            if hold_duration >= _INDICATOR_DELAY:
                _draw_hold_indicator(screen, hold_duration, self.QUIT_HOLD_SECONDS)

            if hold_duration >= self.QUIT_HOLD_SECONDS:
                action = self._open_hold_menu(screen)
                if action in ("menu", "next", "quit"):
                    result = action
                    running = False
                touch_start_time = None
                touch_active = False
                # Discard any leftover button-up from dismissing the overlay
                # and clear swipe tracking — otherwise it can be misread as
                # a swipe gesture and switch to a different dashboard config.
                pygame.event.clear()
                manager.reset_touch()

            flip_surface(screen, self._flip)

            pygame.display.flip()
            clock.tick(self._fps)

        closed_file = None
        if self._session_logger is not None:
            closed_file = self._session_logger.close()
        # The rim is NOT stopped here — main owns it. Teardown runs before
        # the exit summary and the debrief, which still happen inside this
        # method, so stopping it here is what left the rim dark through
        # both. It is parked instead, so it stops showing a car that is no
        # longer moving.
        if self._rim is not None:
            from core.rim_link import RIM_MENU
            self._rim.set_idle(RIM_MENU)
            self._rim.set_ui()
        self._telemetry.disconnect()

        # A race sealed by its own final classification is already closed, so
        # close() has nothing to return — but its debrief is still owed, and
        # `_debrief_after` is the only name we have for that file. (It is
        # cleared the moment the in-loop overlay takes the questions, so this
        # can never ask them twice.)
        debrief_file = closed_file or self._debrief_after

        # Exit-to-menu summary: the session that just closed gets its
        # summary screen before the menu appears (skipped on quit, and
        # skipped when the driver reached the menu *by* ending the session
        # from that same card — re-showing it would only cost another tap).
        ends_session = result in ("menu", "next")
        if (closed_file and ends_session and self._show_summary
                and not self._ended_from_summary):
            summary = self._build_summary(closed_file)
            if summary is not None:
                from core.session_summary import run_summary_screen
                run_summary_screen(screen, summary, flip=self._flip, fps=self._fps)

        # Driver debrief: 2–3 tap questions after the summary, appended to
        # the closed CSV as D rows. Own toggle; never blocks the menu.
        if debrief_file and ends_session and self._debrief_enabled:
            try:
                from core.debrief import (append_debrief, build_debrief,
                                          run_debrief_screen)
                built = build_debrief(debrief_file)
                if built:
                    questions, sub = built
                    # Taps made while the log was closing are not answers.
                    # The wait is long enough on a Pi 3 for an impatient
                    # second tap, and END SESSION shares its corner with SKIP.
                    pygame.event.clear()
                    answers = run_debrief_screen(screen, questions, sub,
                                                 flip=self._flip, fps=self._fps)
                    if answers:
                        append_debrief(debrief_file, answers)
            except Exception:
                import logging
                logging.getLogger("debrief").exception("debrief failed")

        if own_pygame:
            pygame.quit()
            sys.exit()

        return result

    # ── End-of-session summary ────────────────────────────────────────────────

    def _build_summary(self, csv_path: str):
        """build_summary() that never raises — a summary failure must not
        take the dashboard down."""
        from core.session_summary import build_summary
        try:
            return build_summary(csv_path)
        except Exception:
            import logging
            logging.getLogger("summary").exception(
                f"failed to build session summary for {csv_path}")
            return None

    def _show_summary_for(self, csv_path: str,
                          caption: str = "SESSION SUMMARY",
                          allow_end: bool = False,
                          dismiss_hint: str = "TAP TO DISMISS") -> None:
        if not self._show_summary:
            return
        summary = self._build_summary(csv_path)
        if summary is None:
            self._summary_view = None
            self._drive_detector = None
            return
        from core.session_summary import DriveAwayDetector, SessionSummaryView
        self._summary_view   = SessionSummaryView(summary, self.WIDTH, self.HEIGHT,
                                                  caption=caption,
                                                  allow_end=allow_end,
                                                  dismiss_hint=dismiss_hint)
        self._drive_detector = DriveAwayDetector()

    def _show_race_result(self) -> None:
        """Race classified: seal the log and raise the RACE RESULT card.

        The card offers END SESSION (`allow_end`) because the classification
        is the true end of the race — the holding screen the driver has been
        watching exists precisely because leaving before it would lose the
        result, so this is the moment to put the way out on screen. Tapping
        past the card still chains into the in-loop debrief; ENDing runs the
        same questions as a blocking screen on the way to the menu (see
        `_handle_summary_tap`).
        """
        finished_file = self._session_logger.finish()
        if not finished_file:
            return
        self._show_summary_for(finished_file, caption="RACE RESULT",
                               allow_end=True, dismiss_hint="TAP TO CONTINUE")
        if self._debrief_enabled:
            # Queued even when no card went up (summaries switched off): this
            # file is sealed, so `_debrief_after` is the only way the exit
            # path can still ask the race's questions — and the debrief has a
            # toggle of its own.
            self._debrief_after = finished_file

    _PIT_CARD_SESSIONS = ("practice", "qualifying")
    # The garage view needs per-car status, positions and best laps — only
    # the F1 25/26 source provides all three.
    _GARAGE_GAMES = ("f1_25",)
    _PIT_CARD_MAX_KMH  = 5.0   # only when stopped — never over a live dash
                               # while driving the pit lane

    # ── The double-tap lap menu (core/lap_menu.py) ─────────────────────────

    def _lap_menu_on_screen(self) -> bool:
        from core.lap_menu import SCREEN
        return self._lap_menu.open and self._lap_menu.where == SCREEN

    def _open_lap_menu(self, where: str, manager) -> None:
        """Open the menu on the screen that was double-tapped — only in a
        driven session (never record mode) with its log open, and never over
        a card."""
        logger = self._session_logger
        if (logger is None or not logger.active_file
                or self._summary_view is not None):
            return
        session = manager.session
        this_lap = getattr(session, "_current_lap", None)
        if this_lap is None:
            return
        last = session.laps[0] if session.laps else None
        # The last lap is offered only while there is one to withdraw.
        last_lap = last["num"] if last and not last["invalid"] else None
        from core.telemetry_model import lap_offset
        # The menu keeps the game's own lap numbers (what the logger
        # records) and shows them as the game's HUD does.
        self._lap_menu.open_on(where, this_lap, last_lap, time.monotonic(),
                               lap_offset(getattr(manager, "_game_id", "")))
        self._double_tap.reset()

    def _lap_menu_action(self, action: str, manager) -> None:
        verdict = self._lap_menu.choose(action, time.monotonic())
        if verdict is not None:
            self._set_lap_invalid(*verdict, manager=manager)

    def _set_lap_invalid(self, lap_num: int, invalid: bool, manager) -> None:
        """One verdict, everywhere it matters: the session file (V row),
        the live lap list and best, and the source's own delta reference."""
        import logging
        if self._session_logger is not None:
            self._session_logger.set_lap_invalid(lap_num, invalid)
        manager.session.set_lap_invalid(lap_num, invalid)
        if hasattr(self._telemetry, "lap_invalidated"):
            self._telemetry.lap_invalidated(lap_num, invalid)
        logging.getLogger("lap_menu").info(
            "lap %s %s by the driver", lap_num,
            "invalidated" if invalid else "restored")

    def _handle_rim_events(self, manager) -> None:
        """Gestures from the rim during a session: the lap menu's. Anything
        else the rim says is for the hub and means nothing here."""
        from core import rim_link as RL
        from core.lap_menu import CANCEL, INVALIDATE_LAST, INVALIDATE_THIS, RIM, UNDO
        actions = {RL.EVT_INVALIDATE_THIS: INVALIDATE_THIS,
                   RL.EVT_INVALIDATE_LAST: INVALIDATE_LAST,
                   RL.EVT_MENU_CANCEL: CANCEL, RL.EVT_UNDO: UNDO}
        for event in self._rim.poll_events():
            if event == RL.EVT_LAP_MENU:
                self._open_lap_menu(RIM, manager)
            elif event in actions and self._lap_menu.where == RIM:
                self._lap_menu_action(actions[event], manager)

    def _maybe_ask_car_class(self, data) -> None:
        """Raise "what kind of car is this?" for a car the source could not
        classify — only with the car stopped or the game paused, never over a
        moving car. Runs in record mode too: that is when a racing line gets
        its class."""
        if data.speed > 30.0 and not data.game_paused:
            self._class_card_armed = True
        if (not data.car_class_unknown or not self._class_card_armed
                or self._summary_view is not None
                or data.car_ordinal in self._class_not_now
                or not (data.game_paused or data.speed < 5.0)):
            return
        self._class_card_armed = False
        ordinal = data.car_ordinal

        def choose(car_class: str) -> None:
            import logging
            from core import config_store
            config_store.set_fm_car_class(config_store.load(), ordinal, car_class)
            if hasattr(self._telemetry, "set_car_class"):
                self._telemetry.set_car_class(ordinal, car_class)
            logging.getLogger("car_class").info(
                "car %s (%s) filed as %s", ordinal, data.car_name, car_class)

        from core.car_class_card import CarClassCard
        from core.session_summary import DriveAwayDetector
        card = CarClassCard(data.car_name or f"car {ordinal}", choose)
        card.ordinal = ordinal
        self._summary_view = card
        self._drive_detector = DriveAwayDetector()

    def _maybe_show_pit_card(self, data) -> None:
        if not data.in_pits:
            self._pit_card_shown = False   # left the pits — re-arm
            return
        if self._summary_view is not None:
            # A card is already up this pit visit (e.g. the pause-path
            # summary after a menu garage return) — don't re-show the same
            # content the moment it's dismissed.
            self._pit_card_shown = True
            return
        if (self._pit_card_shown
                or data.game_paused          # pause path owns menu returns
                or data.session_type not in self._PIT_CARD_SESSIONS
                or data.speed > self._PIT_CARD_MAX_KMH
                or self._session_logger is None
                or self._session_logger.lap_count == 0
                or not self._session_logger.active_file):
            return
        self._pit_card_shown = True
        self._show_summary_for(self._session_logger.active_file,
                               caption="SESSION SO FAR")
        self._garage_after_card = (self._summary_view is not None
                                   and data.game in self._GARAGE_GAMES)

    @staticmethod
    def _pre_session_due(data, *, pre_session_shown: bool,
                         summary_active: bool, active_file, lap_count: int,
                         top_speed: float = 0.0) -> bool:
        """Whether to show the zero-lap NEXT GOAL card this frame.

        The card belongs in the garage, before the first lap. It is latched
        (`pre_session_shown`, reset on session open) and gated on an open
        session file, zero laps and a resolved track — build_pre_session
        needs the track and re-syncs the records DB, too costly to retry per
        frame, so the caller latches on the first genuine attempt.

        The "not driving yet" signal depends on the game state:
          * a **paused** menu (practice/qualifying often load paused), OR
          * a **stationary** car that hasn't started a lap — the Time-Trial
            / hotlap case. The F1 TT garage reports neither `game_paused`
            nor `in_pits` (v0.36.1 diagnostics confirmed both false there),
            so the old pause-only trigger never fired at the start and
            instead fired on quit-to-menu.

        **Races (v0.111.0).** A race starts on the grid and never pauses on
        the way there, so the pause-only rule meant races never got a goal —
        the one session type where a driver most wants one. They now take the
        stationary path too, with one extra condition: the car must not have
        moved *at all* this session (`top_speed`). Stationary-and-zero-laps
        alone would also be true of a first-lap spin that stopped the car,
        and a full-screen card over a live race is exactly the failure the
        old exclusion was guarding against. A car that has never turned a
        wheel is unambiguously pre-start.

        That still leaves the card up on the grid, so it is dismissed on
        throttle as well as on movement — see `_launch_imminent`, which
        clears the screen before the lights rather than at them.
        """
        if (pre_session_shown or summary_active or not active_file
                or lap_count != 0 or not data.track):
            return False
        if data.game_paused:
            return True
        return App._in_garage(data, lap_count=lap_count, top_speed=top_speed)

    @staticmethod
    def _in_garage(data, *, lap_count: int, top_speed: float = 0.0) -> bool:
        """Stationary, before the first lap of the session — the garage.

        Factored out of `_pre_session_due` so the rim's status byte and the
        NEXT GOAL card cannot drift apart: two definitions of "in the garage"
        in one codebase is one too many, and the rim would have been the copy
        that rots.

        Two ways to be in the garage, and the second is why the screen has
        anything on it:

          * **before the first lap** — the pre-session box, any session type
          * **stopped in the pits between runs** — practice and qualifying
            only, which is where a best lap and a lap count exist to show

        A race pit stop is also stationary and in the pits, and is
        deliberately excluded: blanking the rim there would hide speed, gear
        and the limiter chip at exactly the moment of the release.
        `_maybe_show_pit_card` draws on a 7" screen and can afford to be
        looser; a 32 mm panel that goes blank cannot.
        """
        if data.speed >= _GARAGE_SPEED_KMH:
            return False
        if lap_count != 0:
            # Stopped with laps banked is the box between runs, which is the
            # garage in every way that matters — and the only state where
            # the best lap and lap count the screen shows actually exist.
            # Gated on `in_pits` and on the session type, because the same
            # description fits a race pit stop, where blanking the rim would
            # hide speed, gear and the limiter at the moment of the release.
            # Same session set as `_maybe_show_pit_card`, for the same reason.
            return bool(data.in_pits) and data.session_type in ("practice",
                                                                "qualifying")
        # A race is stationary with zero laps on the grid, so the plain rule
        # would hold a splash over the rev ring through the formation lap and
        # the lights. `top_speed` says the car has never turned a wheel, and
        # throttle says the start is coming — both the same escape
        # `_launch_imminent` already uses for the pre-session card.
        if data.throttle >= _LAUNCH_THROTTLE:
            return False
        return (data.session_type != "race"
                or top_speed < _GARAGE_SPEED_KMH)

    def _to_beat(self, data) -> float:
        """Best lap at this combo from history — the TO BEAT on the rim's
        garage screen and on the F1 hotlap board.

        Latched on the combo, because this is a SQLite read and the answer
        cannot change within a session. `build_pre_session` latches the same
        query for the same reason; doing it per frame would put a database
        round trip in the render loop.

        Deliberately the same figure the NEXT GOAL card shows as BEST HERE
        (`goals.pre_session_goal()['prior_best']`, which is the minimum best
        lap over `combo_history`), so the 7" screen and the rim cannot
        disagree about what the driver is chasing.

        Any failure is silently 0.0: a missing, locked or half-built index
        must cost the driver a row on a status screen, never the dashboard.
        """
        combo = (data.game, data.car_class, data.track, data.session_type)
        if combo == self._rim_to_beat_combo:
            return self._rim_to_beat
        self._rim_to_beat_combo = combo
        self._rim_to_beat = 0.0
        if not all(combo) or not self._logs_dir:
            return 0.0
        try:
            from sessionlog import records
            records.set_cache_dir(self._logs_dir)
            # combo_history returns dicts (records._to_record). Reading them
            # as attributes raised on every lookup from v0.129.0 to v0.166.2,
            # and the debug-level log hid it: TO BEAT never had a figure.
            bests = [h.get("best_lap_time")
                     for h in records.combo_history(*combo)
                     if h.get("best_lap_time")]
            self._rim_to_beat = min(bests) if bests else 0.0
        except Exception as e:                  # noqa: BLE001 — optional read
            # Latched per combo, so this logs once per track/car/session —
            # loud enough to be seen in dashboard.log, never a flood.
            logging.getLogger("rim").warning("to-beat lookup failed: %s", e)
        return self._rim_to_beat

    def _rim_target(self, data, manager):
        """`(seconds, label)` for the rim's secondary time row.

        Qualifying picks its own target and names it — the cutoff when the
        driver is in the drop zone, the car ahead when they are through.
        Everywhere else it is the previous best at this combo, which is
        only worth a row before a lap has been set this session.
        """
        if data.session_type == "qualifying":
            from core.rim_target import qualifying_target
            secs, label = qualifying_target(
                data, getattr(manager.session, "participants", ()))
            if secs:
                return secs, label
        return self._to_beat(data), "TO BEAT"

    def _rim_status(self, data, manager) -> int:
        """Which screen the rim should be on this frame.

        Asymmetric dwell, and the asymmetry is the point: a non-LIVE status
        has to be continuously true for `_RIM_DWELL_S` before it applies,
        but a return to LIVE applies instantly.

        Two things force that. A car creeping at 4.9 km/h would otherwise
        flicker a splash on and off as it crosses the garage threshold, which
        on a 240 px panel is very visible. And Forza and GT7 report a stale
        or race-off packet as `game_paused`, so a single dropped frame would
        flash PAUSED mid-corner. Delaying the *arrival* of a splash costs
        half a second of a screen nobody is reading; delaying its departure
        would hide the car from the driver, so leaving is never delayed.
        """
        from core.rim_link import (RIM_GARAGE, RIM_LIVE, RIM_NO_TELEMETRY,
                                   RIM_PAUSED)
        # `last_packet_time` is monotonic, so this must compare against
        # monotonic too — a wall clock that steps (NTP, a Pi finding the
        # network) would otherwise read as minutes of silence.
        last = self._telemetry.last_packet_time
        now = time.monotonic()
        if not last or now - last > _RIM_STALE_S:
            want = RIM_NO_TELEMETRY
        elif data.game_paused:
            want = RIM_PAUSED
        elif self._in_garage(
                data,
                lap_count=(self._session_logger.lap_count
                           if self._session_logger is not None else 0),
                top_speed=getattr(manager.session, "top_speed", 0.0)):
            want = RIM_GARAGE
        else:
            want = RIM_LIVE

        # LIVE and NO_TELEMETRY both apply at once. LIVE because leaving a
        # splash must never be delayed — that half second is the driver's
        # instruments missing. NO_TELEMETRY because `_RIM_STALE_S` is already
        # two seconds of hysteresis, and dwelling on top of it would just be
        # counting the same silence twice.
        if (want in (RIM_LIVE, RIM_NO_TELEMETRY)
                or want == self._rim_status_shown):
            self._rim_status_shown = want
            self._rim_status_since = 0.0
            return want
        if self._rim_status_since == 0.0 or want != self._rim_status_want:
            self._rim_status_want = want
            self._rim_status_since = now
        if now - self._rim_status_since >= _RIM_DWELL_S:
            self._rim_status_shown = want
            return want
        return self._rim_status_shown

    @staticmethod
    def _launch_imminent(data, view) -> bool:
        """Whether to clear a pre-session card because a start is coming.

        A driver builds revs against the clutch before the lights go out, so
        the throttle moves seconds before the car does. Waiting for movement
        would hold the card over precisely the moment the rev counter is
        being read. Only applies to the NEXT GOAL card on a stationary race
        car — a summary is never up at a start line.
        """
        from core.pre_session import PreSessionView
        return (isinstance(view, PreSessionView)
                and data.session_type == "race"
                and data.throttle > _LAUNCH_THROTTLE)

    def _show_pre_session_for(self, data) -> None:
        """Zero-lap pause: show NEXT GOAL goals for the upcoming session.
        Hosted in the summary modal slot — same dismissal semantics.

        Everything (goal build AND view construction) is inside one guard so
        a failure never crashes the loop or silently blanks with no trace —
        the outcome is always logged so the Pi's dashboard.log explains why
        the card did or didn't appear."""
        import logging
        log = logging.getLogger("pre_session")
        if not self._show_summary:
            return
        try:
            from core.pre_session import PreSessionView, build_pre_session
            goal = build_pre_session(self._logs_dir, data)
            if goal is None:
                log.info("pre-session card skipped — no goal for "
                         "%s/%s/%s/%s (first visit or no track)",
                         data.game, data.car_class, data.track,
                         data.session_type)
                return   # no history at this combo (or no track name)
            on_focus = (self._session_logger.set_focus
                        if self._session_logger is not None else None)
            # Auto-commit the data-backed objectives (O rows) as the card is
            # shown — they need no tap, so they're captured even if the driver
            # just drives away. The summary reports how each one went.
            if self._session_logger is not None:
                try:
                    from sessionlog.goals import objectives_for
                    self._session_logger.set_objectives(
                        objectives_for(goal.get("missions")))
                except Exception:
                    log.exception("failed to record session objectives")
            self._summary_view = PreSessionView(goal, self.WIDTH, self.HEIGHT,
                                                on_focus=on_focus)
            from core.session_summary import DriveAwayDetector
            self._drive_detector = DriveAwayDetector()
            log.info("pre-session card shown for %s at %s",
                     data.session_type, data.track)
        except Exception:
            log.exception("failed to build/show pre-session card")

    def _handle_summary_tap(self, pos, manager) -> bool:
        """Route a tap to the modal card. Returns True when the driver asked
        to END SESSION — the host then leaves the loop for the menu, where
        the normal exit path closes the log and runs the debrief, exactly as
        a long-press exit does.
        """
        view = self._summary_view
        dismiss = view.tap(pos) if hasattr(view, "tap") else True
        if dismiss and getattr(view, "not_now", False):
            self._class_not_now.add(view.ordinal)
        if getattr(view, "end_requested", False):
            # Close the card *without* chaining into the in-loop debrief
            # overlay: the loop is about to end, so the questions belong to
            # the blocking exit flow instead. `_debrief_after` is left set on
            # purpose — after a race the log was already sealed by its final
            # classification, and it is the only name we have for that file.
            self._ended_from_summary = True
            self._close_summary(manager)
            return True
        if dismiss:
            garage_next = self._garage_after_card
            self._garage_after_card = False
            self._dismiss_summary(manager)
            if garage_next and self._summary_view is None:
                self._show_garage_view()
        return False

    def _show_garage_view(self) -> None:
        """The live field, in the modal slot the garage card just left."""
        try:
            from core.garage_view import GarageView
            from core.session_summary import DriveAwayDetector
            self._summary_view = GarageView(self.WIDTH, self.HEIGHT)
            self._drive_detector = DriveAwayDetector()
        except Exception:
            import logging
            logging.getLogger("garage").exception("failed to open the garage view")
            self._summary_view = None
            self._drive_detector = None

    def _dismiss_summary(self, manager) -> None:
        # A rotated-away session's summary chains into its debrief: the
        # questions take over the modal slot instead of closing it. Only a
        # summary card chains — the debrief overlay dismissing itself at the
        # end must not start another one. (This was a `hasattr(view, "tap")`
        # check until the summary grew a tap() of its own for END SESSION.)
        from core.session_summary import SessionSummaryView
        if self._debrief_after and isinstance(self._summary_view, SessionSummaryView):
            path, self._debrief_after = self._debrief_after, None
            try:
                from core.debrief import DebriefOverlay, build_debrief
                built = build_debrief(path)
            except Exception:
                import logging
                logging.getLogger("debrief").exception("debrief overlay failed")
                built = None
            if built is not None:
                questions, sub = built
                self._summary_view = DebriefOverlay(path, questions, sub,
                                                    self.WIDTH, self.HEIGHT)
                pygame.event.clear()
                manager.reset_touch()
                return
        self._debrief_after = None
        self._close_summary(manager)

    def _close_summary(self, manager) -> None:
        """Tear the modal card down. Nothing follows it — the debrief chain
        lives in `_dismiss_summary`, which calls this last."""
        self._summary_view = None
        self._drive_detector = None
        # Whatever closed the card, the garage view only follows a tap on it
        # (`_handle_summary_tap` reads this before calling here). Left set, a
        # drive-away would arm it for the next card — a pause summary, say.
        self._garage_after_card = False
        # Discard leftover touch state so the dismissing tap can't be
        # misread as a dashboard swipe.
        pygame.event.clear()
        manager.reset_touch()

    def _open_hold_menu(self, screen: pygame.Surface) -> str:
        """The long-press menu: SETTINGS / END SESSION / END + NEXT / CANCEL.

        Returns "menu" to end the session (the loop's normal exit path —
        log close, summary, debrief), "next" to end it the same way and then
        wait for the next one (main shows the NEXT SESSION screen instead of
        the hub), "quit" on window close, or "dismiss" to carry on driving.
        """
        from core.hold_menu import HoldMenu, SETTINGS, END, NEXT, QUIT
        record = getattr(self, "_record_track", False)
        choice = HoldMenu(allow_next=not record).run(screen, self._flip)
        if choice == QUIT:
            return "quit"
        if choice in (END, NEXT):
            # The log close and debrief build take a moment; without this the
            # frozen dashboard under the menu stays up and reads as "END
            # didn't work" — the same reason the summary card's END draws it.
            _draw_ending_screen(screen)
            flip_surface(screen, self._flip)
            pygame.display.flip()
            return "next" if choice == NEXT else "menu"
        if choice == SETTINGS:
            # Ending lives in the hold menu now, so the card is DISMISS-only.
            action = self._open_settings(screen, show_menu_action=False)
            return "quit" if action == "quit" else "dismiss"
        return "dismiss"

    def _open_settings(self, screen: pygame.Surface,
                       show_menu_action: bool = True) -> str:
        """Open the settings overlay; apply and persist any changes. Returns action string.

        The log server (if any) is started before opening and always stopped on close —
        it only runs while the overlay is visible so it never impacts gameplay.
        """
        from core.settings_overlay import SettingsOverlay
        from core import config_store
        from dashboard.widgets.themes import apply_theme
        from dashboard.widgets.accents import apply_accent_mode
        from dashboard.widgets.units import set_unit_system

        # Start the server if the preference is ON (share-on-demand), or if the
        # web companion is enabled (menu/always) so its pages are reachable
        # while settings are open.
        _web_mode = config_store.web_app_mode(config_store.load())
        if self._log_server is not None:
            self._log_server.set_window(self._share_window)
            self._log_server.set_token(config_store.api_token(config_store.load()))
            self._log_server.set_tracks_dir(self._tracks_dir)
            self._log_server.set_web_enabled(_web_mode != "off")
            if (self._share_logs or _web_mode != "off") \
                    and not self._log_server.running:
                self._log_server.start(self._logs_dir)

        def _on_toggle(enabled: bool):
            if self._log_server is None:
                return
            if enabled and not self._log_server.running:
                self._log_server.start(self._logs_dir)
            elif not enabled and self._log_server.running:
                self._log_server.stop()

        def _get_url() -> str:
            return self._log_server.url if self._log_server else ""

        def _on_window(days: int) -> None:
            self._share_window = days
            if self._log_server is not None:
                self._log_server.set_window(days)

        def _rebuild_index() -> int:
            from sessionlog import records
            records.set_cache_dir(self._logs_dir)
            _, _, total = records.rebuild()
            return total

        result = SettingsOverlay().run(
            screen,
            show_menu_action=show_menu_action,
            current_flip=self._flip,
            current_theme=self._current_theme,
            current_accent_mode=self._current_accent,
            current_units=self._current_units,
            share_logs_active=self._share_logs,
            log_server_url=_get_url(),
            on_share_logs_toggle=_on_toggle,
            get_server_url=_get_url,
            share_window_days=self._share_window,
            on_window_change=_on_window,
            on_rebuild_index=_rebuild_index if self._logs_dir else None,
            show_session_summary=self._show_summary,
            debrief_enabled=self._debrief_enabled,
            pairing_code=config_store.api_token(config_store.load()),
        )

        # Server stops when settings close — never runs during gameplay UNLESS
        # the web companion is set to "always" (for powerful Pis that can serve
        # the browser dashboard mid-session).
        if self._log_server is not None and self._log_server.running \
                and config_store.web_app_mode(config_store.load()) != "always":
            self._log_server.stop()

        new_theme     = result["theme"]
        new_flip      = result["flip"]
        new_accent    = result["accent_mode"]
        new_units     = result["units"]
        new_share     = result["share_logs"]
        new_window    = result["share_window_days"]
        new_summary   = result["show_session_summary"]
        new_debrief   = result["debrief_enabled"]

        if new_theme != self._current_theme:
            apply_theme(new_theme)
            self._current_theme = new_theme
        if new_accent != self._current_accent:
            apply_accent_mode(new_accent)
            self._current_accent = new_accent
        if new_units != self._current_units:
            set_unit_system(new_units)
            self._current_units = new_units
        self._flip               = new_flip
        self._share_logs         = new_share
        self._share_window       = new_window
        self._show_summary       = new_summary
        self._debrief_enabled    = new_debrief

        cfg = config_store.load()
        cfg["theme"]               = new_theme
        cfg["flip"]                = new_flip
        cfg["accent_mode"]         = new_accent
        cfg["units"]               = new_units
        # Set live by the TEMPERATURE row as it was tapped; saved here.
        from dashboard.widgets.units import get_temp_unit
        cfg["temp_unit"]           = get_temp_unit()
        cfg["share_logs"]          = new_share
        cfg["share_window_days"]   = new_window
        cfg.pop("log_retention_days", None)   # migrated to share_window_days
        cfg["show_session_summary"] = new_summary
        cfg["debrief_enabled"]      = new_debrief
        config_store.save(cfg)

        return result["action"]


def _draw_ending_screen(surface: pygame.Surface) -> None:
    """Full-screen hold drawn the moment END SESSION fires.

    Closing the log, stopping the UDP reader and building the debrief take a
    second or more on a Pi 3, and whatever was drawn last stays up meanwhile.
    That used to be the paused dashboard, which reads as "END didn't work" —
    so the driver taps again, and the tap lands on the debrief's SKIP (same
    corner as END) the moment the questions appear.
    """
    from dashboard.widgets import design_system as DS
    from dashboard.widgets.fonts import load_ui
    surface.fill(DS.BG)
    w, h = surface.get_size()
    title = load_ui(30).render("ENDING SESSION", True, DS.TEXT)
    sub = load_ui(14).render("Saving your laps", True, DS.TEXT3)
    surface.blit(title, title.get_rect(center=(w // 2, h // 2 - 14)))
    surface.blit(sub, sub.get_rect(center=(w // 2, h // 2 + 22)))


def _draw_hold_indicator(surface: pygame.Surface, held: float, total: float) -> None:
    """
    Draw a circular progress arc in the bottom-left corner.
    Appears after _INDICATOR_DELAY seconds and fills to 100% at `total` seconds.
    """
    progress = min(1.0, (held - _INDICATOR_DELAY) / (total - _INDICATOR_DELAY))

    cx, cy = 36, surface.get_height() - 36
    outer_r = 22
    inner_r = 14
    start_angle = -math.pi / 2  # 12 o'clock

    # Dark background disc
    pygame.draw.circle(surface, (22, 25, 31), (cx, cy), outer_r)

    # Arc drawn as a filled polygon
    if progress > 0:
        sweep = 2 * math.pi * progress
        steps = max(3, int(steps_for_arc(sweep)))
        points = [(cx, cy)]
        for i in range(steps + 1):
            angle = start_angle + sweep * i / steps
            points.append((
                cx + outer_r * math.cos(angle),
                cy + outer_r * math.sin(angle),
            ))
        if len(points) >= 3:
            color = _arc_color(progress)
            pygame.draw.polygon(surface, color, points)

    # Punch out the inner circle to make it a ring
    pygame.draw.circle(surface, (12, 13, 16), (cx, cy), inner_r)

    # Subtle border ring
    pygame.draw.circle(surface, (37, 40, 46), (cx, cy), outer_r, 1)

    # "⟵" home hint — only show once the ring is mostly full
    if progress > 0.7:
        font = pygame.font.SysFont(None, 14)
        label = font.render("MENU", True, (174, 180, 190))
        surface.blit(label, label.get_rect(center=(cx, cy)))


def steps_for_arc(sweep_radians: float) -> int:
    return max(4, int(sweep_radians / (2 * math.pi) * 48))


def _arc_color(progress: float) -> tuple:
    """Green → amber → red as progress approaches 1."""
    if progress < 0.5:
        t = progress / 0.5
        return (
            int(47 + (255 - 47) * t),
            int(224 + (179 - 224) * t),
            int(122 + (0 - 122) * t),
        )
    t = (progress - 0.5) / 0.5
    return (
        255,
        int(179 + (59 - 179) * t),
        0,
    )
