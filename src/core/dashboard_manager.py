"""
DashboardManager — auto-selects and loads dashboard configs based on the
car class and session type reported in TelemetryData.

Config resolution order (first found wins):
  {car_class}_{session_type}.json   e.g. gt3_race.json
  {car_class}_default.json          e.g. gt3_default.json
  default.json

Touch swipe left/right cycles through available configs for the current
car class (manual override).
"""

import logging
import math
import os
import time
import pygame

from dashboard.config_dashboard import ConfigDashboard, find_config
from dashboard.text_dashboard import TextDashboard
from core.telemetry_model import TelemetryData, shown_lap
from core.session_history import SessionHistory
from core.pit_approach import PitApproach, PIT_NONE

log = logging.getLogger("dashboard")

_CONFIGS_DIR = os.path.join(os.path.dirname(__file__), '..', 'dashboard', 'configs')

# Layouts for when the steering-wheel rim display is live. Same file names as
# the normal set — a subdirectory rather than a `_rim` suffix, because a
# multi-token suffix already means "a different car class" to
# _configs_for_class (formula1_2026_race is not a formula1 view).
_RIM_DIR = os.path.join(_CONFIGS_DIR, 'rim')

# How many pixels of horizontal travel counts as a swipe
_SWIPE_THRESHOLD = 60

# How long the rim must have been continuously live before the Pi hands
# speed/gear/revs/pedals over to it. One-directional, like App._rim_status:
# a rim that drops gives the full layout back on the very next frame, because
# that gap is the driver with no speedometer anywhere. The engage delay only
# stops a board that browns out and re-enumerates from flapping the screen.
_RIM_ENGAGE_S = 3.0


def _config_path(name: str, base: str = None) -> str | None:
    path = os.path.join(base or _CONFIGS_DIR, f"{name}.json")
    return path if os.path.isfile(path) else None


# Car classes that have no layouts of their own and borrow another class's.
#
# A class exists to separate *data* — its own racing line, its own gears, its
# own records, its own name in the history — and that is a finer distinction
# than the dashboard needs: an F1 2017 car and an F1 2025 car read the same
# instruments in the same places. Mapping the class here is the alternative to
# copying six large JSON files per class, which would then quietly rot every
# time the F1 layouts are improved. A class with its OWN config always wins:
# the alias is only consulted when nothing matches directly.
_LAYOUT_ALIAS = {
    "formula1_2017":   "formula1",
    "formula1_classic": "formula1",
    # Forza Motorsport race classes (telemetry/forza_classes.py) that have no
    # layouts of their own read Forza's. GT3, GT4 and GTE have the GT set.
    "prototype": "fm",
    "touring":   "fm",
    "supercars": "fm",
    "trans_am":  "fm",
    "nascar":    "fm",
    "indycar":   "fm",
}


# Nearest session first: a lap session borrows another lap session's layout
# (lap times and sectors) before a race one (gaps and position).
_SESSION_FALLBACK = {
    "hotlap":     ("practice", "qualifying", "race"),
    "qualifying": ("practice", "hotlap", "race"),
    "practice":   ("hotlap", "qualifying", "race"),
    "race":       ("practice", "qualifying", "hotlap"),
}


def _resolve_config(car_class: str, session_type: str,
                    rim: bool = False, picks: dict = None) -> str | None:
    """Return the config file path for the given car/session, or None.

    `picks` is the driver's per-class choices (config.json `dashboards`, see
    core.dashboard_prefs): a **theme** and a race view. The theme's layout
    for the session is tried before the automatic candidates of the same set,
    and a stale choice falls through rather than failing. Theme's rim layout
    → rim set → theme's layout → normal set: a class with a rim set never
    lands on a normal layout while the rim is live, and one without keeps
    its theme.

    With `rim`, the rim set is tried first with the same candidate order; a
    class with no rim layouts keeps its normal one. `default.json` is never
    taken from the rim set — a generic rim layout would drop readouts a
    class-specific screen carries.
    """
    candidates = [
        f"{car_class}_{session_type}",
        f"{car_class}_default",
    ]
    alias = _LAYOUT_ALIAS.get(car_class)
    if alias:
        candidates += [f"{alias}_{session_type}", f"{alias}_default"]
    # A class with layouts, just not one for this session, borrows its
    # nearest session's rather than holding the waiting screen over a live
    # feed. Forza Motorsport ships race + practice only; once the driver could
    # pick HOTLAP (v0.146.0) that session resolved nothing and the screen sat
    # on "Waiting for telemetry" while the rim drew the car.
    for sibling in _SESSION_FALLBACK.get(session_type, ()):
        candidates.append(f"{car_class}_{sibling}")
        if alias:
            candidates.append(f"{alias}_{sibling}")
    from core.dashboard_prefs import theme_path
    if rim:
        path = theme_path(picks or {}, car_class, session_type, rim=True)
        if path:
            return path
        for name in candidates:
            path = _config_path(name, _RIM_DIR)
            if path:
                return path
    path = theme_path(picks or {}, car_class, session_type)
    if path:
        return path
    candidates.append("default")
    for name in candidates:
        path = _config_path(name)
        if path:
            return path
    return None


_SESSION_SUFFIXES = {"race", "practice", "qualifying", "hotlap", "default"}


def _results_state(data: TelemetryData) -> str | None:
    """Race-end state: None | "pending" | "saved".

    Once the player's race result is decided (finished, DNF, ...), the final
    classification packet — sent only at the official results screen — is the
    last thing worth waiting for: it carries race times and the classified
    order. `pending` holds the screen until it lands; `saved` means the race
    is complete.
    """
    if data.session_type != "race" or not data.finish_status:
        return None
    return "saved" if data.classification_received else "pending"


# Headline for the holding screen, by finish status. The race is over either
# way — what differs is whether there is a result to be proud of, so the
# wording never says "finished" over a DNF.
_FINISH_HEADLINES = {
    "finished":       "RACE FINISHED",
    "dnf":            "DID NOT FINISH",
    "dsq":            "DISQUALIFIED",
    "not_classified": "NOT CLASSIFIED",
    "retired":        "RETIRED",
}


def _draw_wait_dots(surface: pygame.Surface, cx: int, cy: int,
                    accent: tuple, dim: tuple = None) -> None:
    """Three dots pulsing a third of a cycle apart — the app's "we are waiting
    on something outside us" idiom, shared by the telemetry-wait and the
    race-classification hold so the two read as the same kind of screen."""
    from dashboard.widgets.design_system import TEXT4

    base = dim or TEXT4
    ticks = pygame.time.get_ticks()
    for i in range(3):
        phase  = ((ticks / 1800) - i / 3) % 1.0
        bright = max(0.12, (math.cos(phase * 2 * math.pi) + 1) / 2)
        colour = tuple(int(base[c] + (accent[c] - base[c]) * bright)
                       for c in range(3))
        pygame.draw.circle(surface, colour, (cx + (i - 1) * 26, cy), 5)


def _build_pit_detector(game: str, track: str, car_class: str) -> PitApproach:
    """A pit detector for this circuit + class, map-less when none is recorded.

    Map-less still works from the game's own `in_pits` / limiter signals; the
    map only adds the warning before the pit entry line.
    """
    if not game or not track:
        return PitApproach()
    try:
        from dashboard.widgets.track_map import load_map
        from sessionlog import trackmap
        tmap = load_map(game, track)
        if not tmap:
            return PitApproach()
        line = trackmap.resolve_line(tmap, game, car_class).get("racing_line")
        return PitApproach(tmap.get("pit_lane"), line)
    except Exception:
        log.exception("pit detector: could not load the map for %s/%s",
                      game, track)
        return PitApproach()


def _configs_for_class(car_class: str, rim: bool = False) -> list[str]:
    """Config paths belonging to `car_class` — the swipe cycle.

    Includes both the session configs (`gt3_race`) and **alternate views**
    (`gt3_endurance`, `formula1_overview`): a view is never auto-selected, so
    swiping is the only way to reach it, and a whitelist of session names would
    silently hide every one.

    A *sub-namespace* must still be excluded — `formula1_2026_race.json` starts
    with `formula1_` but belongs to a different car class. Those always leave a
    multi-token suffix (`2026_race`), where a session or view name is a single
    token, so that is the discriminator. No registry to keep in step: adding a
    new view is just a new file.

    With `rim`, the cycle is the class's rim set — swiping while the rim is
    live should not land on a layout that repeats what the wheel shows — or
    the normal set when the class has no rim layouts.
    """
    if rim:
        return (_scan_class(car_class, _RIM_DIR)
                or _scan_class(car_class, _CONFIGS_DIR))
    return _scan_class(car_class, _CONFIGS_DIR)


def _scan_class(car_class: str, base: str) -> list[str]:
    """Configs in `base` belonging to `car_class` (see _configs_for_class)."""
    if not os.path.isdir(base):
        return []
    prefix = f"{car_class}_"
    results = []
    for fname in sorted(os.listdir(base)):
        if fname.endswith(".json") and fname.startswith(prefix):
            suffix = fname[len(prefix):-5]  # strip prefix and ".json"
            if suffix in _SESSION_SUFFIXES or "_" not in suffix:
                results.append(os.path.join(base, fname))
    # A class that borrows its layouts swipes through the lender's set too,
    # otherwise the alternate views (overview, spotter) would be unreachable
    # for it even though _resolve_config happily hands it the race layout.
    if not results:
        alias = _LAYOUT_ALIAS.get(car_class)
        if alias:
            return _scan_class(alias, base)
    return results


class DashboardManager:
    """
    Owns the active dashboard. Automatically switches when car_class or
    session_type changes. Supports manual cycling via swipe.
    """

    def __init__(self, width: int, height: int, force_config: str = None,
                 game_label: str = "", game_color: tuple = None,
                 telemetry_port: int = None, show_shift_lights: bool = True,
                 layout_picks: dict = None):
        self._width = width
        self._height = height
        self._force_config = force_config  # None = auto-manage
        self._game_label = game_label
        self._game_color = game_color
        self._game_id = ""            # from telemetry (data.game) — for the format hint
        self._telemetry_port = telemetry_port
        self._local_ip = None

        self._current_dashboard = None
        self._current_car_class = None
        self._current_session_type = None
        self._current_path = None

        # The driver's per-class layout choices (DASHBOARDS screen).
        self._picks = layout_picks or {}

        # Widget types the driver has switched off for every layout.
        self._hide_types = (frozenset() if show_shift_lights
                            else frozenset({"ShiftLightsWidget"}))

        # Rim layouts: `_rim_layouts` is the effective state the configs are
        # resolved against; `_rim_live_since` is when the link last came up
        # (None while it is down) — see set_rim_active.
        self._rim_layouts: bool = False
        self._rim_live_since: float | None = None

        # Manual cycling state
        self._cycle_paths: list[str] = []
        self._cycle_index: int = 0
        self._manual_override: bool = False

        # Swipe tracking
        self._touch_down_x: int | None = None

        # Lazy-loaded fonts for waiting screen and pause overlay
        self._wait_fonts = None
        self._pause_fonts = None

        # Pause overlay state
        self._paused: bool = False
        self._pause_surface: pygame.Surface | None = None

        # Race-end results state: None | "pending" | "saved"
        self._results_state: str | None = None
        self._finish_status: str = ""
        self._total_cars: int = 0
        self._flag: str = ""
        self._safety_car: str = ""
        self._sc_delta = None
        self._sc_phase = ""
        self._sc_cells: list = []
        self._sc_gear = "N"
        from dashboard.widgets.flag import FlagAlert
        self._flag_alert = FlagAlert()
        # The flag the alert settled on last frame, kept so the rim can show
        # the same one. Read rather than recomputed: FlagAlert.update() has
        # side effects — it owns the "green is waved, not held" timer — so a
        # second caller would give the two displays different answers.
        self._flag_now = ""
        self._results_font = None
        self._results_fonts = None

        # Last config load failure — shown as an on-screen banner until a
        # config loads successfully (a log line is invisible on the Pi).
        self._load_error: str | None = None
        self._error_font = None

        self._session = SessionHistory()

        # Pit-entry readout. The detector is rebuilt when the circuit or car
        # class changes (the racing line it measures against is per class);
        # the snapshot fields are what the overlay draws.
        self._pit_key = None
        self._pit = PitApproach()
        self._pit_phase = PIT_NONE
        self._pit_speed = 0.0
        self._pit_gear = "N"
        self._pit_limit = 0.0
        self._pit_limiter = False
        self._pit_data = None       # the frame, for the board readout's header
        # A setting changed from the wheel, shown big on the tile boards for
        # a moment (setting_change). Baselines restart with the session.
        from dashboard.widgets.setting_change import SettingWatch
        self._setting_watch = SettingWatch()
        self._setting_change = None
        self._show_shift_lights = show_shift_lights

        if force_config:
            self._load_path(force_config)

    # ------------------------------------------------------------------
    # Main interface
    # ------------------------------------------------------------------

    def update(self, data: TelemetryData) -> None:
        if data.game:
            self._game_id = data.game
        self._paused = data.game_paused
        self._results_state = _results_state(data)
        self._finish_status = data.finish_status
        self._total_cars = int(data.total_cars)
        self._flag = data.flag
        self._safety_car = data.safety_car
        self._sc_delta = data.safety_car_delta
        self._sc_phase = data.safety_car_phase
        if data.safety_car in ("sc", "vsc"):
            from dashboard.widgets.sc_overlay import race_cells
            self._sc_gear = data.gear
            self._sc_cells = race_cells(
                data.position, data.total_cars, shown_lap(data),
                data.total_laps, data.gap_ahead, data.speed)
        self._session.update(data)
        self._update_pit(data)
        # A forced config pins the dashboard for the whole run — without this
        # the first frame's car_class/session_type resolves a config and
        # replaces it, so forcing an *alternate* view for a class (one that
        # auto-resolution never picks, e.g. gt3_endurance) silently failed.
        if not self._manual_override and not self._force_config:
            self._auto_switch(data)
        # After the switch, so a new session's first values are a baseline
        # rather than a "change" from the last session's.
        self._setting_change = self._setting_watch.update(
            data, pygame.time.get_ticks())
        if self._current_dashboard:
            self._current_dashboard.update(data)

    def set_rim_active(self, live: bool, now: float = None) -> None:
        """Tell the manager whether the rim display is live this frame.

        Engages the rim layouts only after the link has been up for
        `_RIM_ENGAGE_S`; drops them the instant it goes down. On a change the
        layout is re-resolved for the current class and session — without
        resetting SessionHistory, since it is the same session on a different
        screen — and any swipe override is dropped, as it pointed into the
        other set.
        """
        now = time.monotonic() if now is None else now
        if not live:
            self._rim_live_since = None
            want = False
        else:
            if self._rim_live_since is None:
                self._rim_live_since = now
            want = (self._rim_layouts
                    or now - self._rim_live_since >= _RIM_ENGAGE_S)
        if want == self._rim_layouts:
            return
        self._rim_layouts = want
        log.info("Rim display %s — %s layouts", "live" if want else "gone",
                 "rim" if want else "full")
        if self._force_config or self._current_car_class is None:
            return
        self._manual_override = False
        self._select_layout(self._current_car_class,
                            self._current_session_type)

    @property
    def rim_layouts(self) -> bool:
        """Whether the rim layouts are in effect (after the engage dwell)."""
        return self._rim_layouts

    @property
    def active_flag(self) -> str:
        """The flag being shown this frame, or "" — what the rim mirrors.

        Settled by `render()`, not recomputed on demand: `FlagAlert.update`
        is a state machine that owns the "green is waved, not held" timer,
        so asking it twice a frame would give the two displays different
        answers and halve the green hold.
        """
        return self._flag_now

    @property
    def pit_phase(self) -> int:
        """`core.pit_approach` phase this frame — what the rim mirrors."""
        return self._pit_phase

    @property
    def pit_speed_limit(self) -> float:
        """The circuit's pit limit in km/h, 0.0 when the game does not say."""
        return self._pit_limit

    def _update_pit(self, data: TelemetryData) -> None:
        key = (data.game, data.track, data.car_class)
        if key != self._pit_key:
            self._pit_key = key
            self._pit = _build_pit_detector(*key)
        self._pit_phase = self._pit.update(data)
        self._pit_speed = float(data.speed or 0.0)
        self._pit_gear = data.gear
        self._pit_limit = float(getattr(data, "pit_speed_limit", 0.0) or 0.0)
        self._pit_limiter = bool(data.pit_limiter)
        self._pit_data = data

    @property
    def session(self) -> SessionHistory:
        """The accumulated session state (see core.session_history). App reads
        it for signals that only make sense over time, e.g. whether the car
        has turned a wheel yet."""
        return self._session

    @property
    def results_state(self) -> str | None:
        """Race-end state — None | "pending" | "saved". App watches this to
        hand over to the session summary the moment the result is final."""
        return self._results_state

    @property
    def sc_takeover(self) -> bool:
        """Whether the SC/VSC readout owns the screen this frame."""
        return (self._safety_car in ("sc", "vsc")
                and self._sc_phase != "formation"
                and self._pit_phase == PIT_NONE
                and not self._paused)

    def render(self, surface: pygame.Surface) -> None:
        # Waiting for the classification is a *hold*, not a caveat on a live
        # dashboard: the car is parked, every gauge reads zero and the one
        # thing that matters is not leaving before the result lands. A banner
        # over a dead dashboard was easy to drive past, so the whole screen
        # says what is happening — and the pause overlay is skipped, since
        # "paused" is not news while the results screen is up.
        if self._results_state == "pending":
            self._render_results_wait(surface)
            return

        if self._current_dashboard:
            self._current_dashboard.render(surface)
        else:
            self._render_waiting(surface)

        # Pit entry: speed against the limit replaces the dashboard from the
        # moment the car commits to the slip road — the braking zone before
        # the line, where the game's own pit flag has not been raised yet.
        # Under the flag edge, so a flag shown in the pit lane still frames it.
        if self._pit_phase != PIT_NONE and not self._paused:
            # A tile board (GT, F1/F2) gets the same readout in its own look,
            # so the pit lane does not swap the board for another family.
            if getattr(self._current_dashboard, 'skin', None) == 'gt':
                from dashboard.widgets.board_pit import draw_board_pit_overlay
                draw_board_pit_overlay(surface, self._pit_phase, self._pit_speed,
                                       self._pit_gear, self._pit_limit,
                                       self._pit_limiter, pygame.time.get_ticks(),
                                       data=self._pit_data)
            else:
                from dashboard.widgets.pit_overlay import draw_pit_overlay
                draw_pit_overlay(surface, self._pit_phase, self._pit_speed,
                                 self._pit_gear, self._pit_limit,
                                 self._pit_limiter, pygame.time.get_ticks())

        # Safety car / VSC: nobody is racing, so the delta that can earn a
        # penalty replaces the dashboard (see sc_overlay). The pit readout
        # wins — in the lane the limit is the more urgent number.
        sc_takeover = self.sc_takeover
        if sc_takeover:
            from dashboard.widgets.sc_overlay import draw_sc_overlay
            # Gear only while the rim is not showing it — the same switch
            # that hands speed and gear to the wheel on the rim layouts.
            draw_sc_overlay(surface, self._safety_car, self._sc_delta,
                            self._sc_phase, self._sc_cells,
                            pygame.time.get_ticks(),
                            gear=None if self._rim_layouts else self._sc_gear)

        # A setting just changed from the wheel: the tile boards bring it up
        # big over the left and centre columns, as a real F1 dash does — the
        # header (flags), tyres and battery stay in view. Any takeover wins.
        if (self._setting_change is not None and not sc_takeover
                and self._pit_phase == PIT_NONE and not self._paused
                and getattr(self._current_dashboard, 'skin', None) == 'gt'):
            from dashboard.widgets.setting_change import draw_setting_change
            draw_setting_change(surface, self._setting_change,
                                self._setting_change_rect())

        # Flags ring the whole screen rather than sitting in a corner chip —
        # drawn here, over the finished dashboard, so every layout and every
        # game gets it without a widget in its config. The raw fields go
        # through FlagAlert first, which is what makes the green flag an event
        # (waved on the way out of a restriction) rather than a permanent ring.
        from dashboard.widgets.flag import draw_flag_edge
        ticks = pygame.time.get_ticks()
        self._flag_now = self._flag_alert.update(self._flag, self._safety_car,
                                                 ticks)
        # A layout that announces flags in its own header (the GT boards)
        # keeps the frame but not the bottom banner — the word would be said
        # twice, and the bottom row is still wanted there.
        own_banner = getattr(self._current_dashboard, 'own_flag_banner', False)
        draw_flag_edge(surface, self._flag_now, ticks_ms=ticks,
                       banner=not (sc_takeover or own_banner))

        if self._load_error:
            self._render_error_banner(surface)
        if self._results_state:
            self._render_results_banner(surface)
        if self._paused:
            self._render_pause_overlay(surface)

    def _setting_change_rect(self) -> pygame.Rect:
        """The left and centre columns of the tile board on screen — exactly
        the tiles the setting readout covers, so none peeks out round it."""
        cols = [w for w in getattr(self._current_dashboard, '_widgets', ())
                if w.x < 520 and 40 <= w.y < 330 and w.width < 400]
        if not cols:
            top = 80 if self._show_shift_lights else 48
            return pygame.Rect(8, top, 504, 260)
        top = min(w.y for w in cols)
        bottom = max(w.y + w.height for w in cols)
        left = min(w.x for w in cols)
        right = max(w.x + w.width for w in cols)
        return pygame.Rect(left, top, right - left, bottom - top)

    def _render_results_wait(self, surface: pygame.Surface) -> None:
        """Full-screen hold between crossing the line and the classification.

        Leads with the **result** — the position on the road is known the
        moment the flag falls, and a screen that only says "waiting" throws
        away the one thing the driver just earned. The wait is demoted to a
        footnote under it, which is also the honest reading: the classification
        adds penalties and confirms, it does not decide where you crossed.

        Kept in the manager rather than App's modal slot because it is not a
        modal — there is nothing to dismiss and nothing to answer. It ends by
        itself when the packet arrives, and App turns that into the summary.
        """
        from dashboard.widgets.design_system import (AMBER, BG, GREEN, RED,
                                                     TEXT, TEXT3, TEXT4)
        from dashboard.widgets.fonts import load_display, load_ui

        if self._results_fonts is None:
            self._results_fonts = {
                'hdr':    load_ui(13),
                'pos':    load_display(96),
                'title':  load_ui(30),
                'caption': load_ui(15),
                'label':  load_ui(16),
                'hint':   load_ui(12),
            }
        fonts = self._results_fonts

        surface.fill(BG)
        w, h = surface.get_size()
        cx = w // 2

        hdr = fonts['hdr'].render("SHFONIC DASH", True, TEXT4)
        surface.blit(hdr, hdr.get_rect(center=(cx, 26)))

        position = self._session.position_at_finish
        classified = self._finish_status == "finished" and position > 0

        if classified:
            caption = fonts['caption'].render("FINISHED ON TRACK", True, TEXT3)
            surface.blit(caption, caption.get_rect(center=(cx, 84)))

            pos = fonts['pos'].render(f"P{position}", True, AMBER)
            surface.blit(pos, pos.get_rect(center=(cx, 152)))

            if self._total_cars > 0:
                of = fonts['hint'].render(f"of {self._total_cars}", True, TEXT4)
                surface.blit(of, of.get_rect(center=(cx, 208)))

            gained = self._session.start_position - position
            if self._session.start_position > 0 and gained != 0:
                colour = GREEN if gained > 0 else RED
                verb   = "UP" if gained > 0 else "DOWN"
                places = "PLACE" if abs(gained) == 1 else "PLACES"
                move = fonts['caption'].render(
                    f"{verb} {abs(gained)} {places} FROM P{self._session.start_position}",
                    True, colour)
                surface.blit(move, move.get_rect(center=(cx, 236)))
            elif self._session.start_position > 0:
                held = fonts['caption'].render(
                    f"HELD P{self._session.start_position}", True, TEXT3)
                surface.blit(held, held.get_rect(center=(cx, 236)))
        else:
            # No place to celebrate — a DNF, a DSQ, or a source that never
            # reported a position. Say what happened instead.
            headline = _FINISH_HEADLINES.get(self._finish_status, "RACE OVER")
            title = fonts['title'].render(headline, True, AMBER)
            surface.blit(title, title.get_rect(center=(cx, 160)))

        dim = tuple(max(0, int(c * 0.30)) for c in AMBER)
        pygame.draw.line(surface, dim, (cx - 150, 276), (cx + 150, 276), 1)

        dot_y = 306
        _draw_wait_dots(surface, cx, dot_y, AMBER)

        lbl = fonts['label'].render(
            "Confirming the final classification", True, TEXT)
        surface.blit(lbl, lbl.get_rect(center=(cx, dot_y + 44)))

        for i, line in enumerate((
                "Penalties can still change this result."
                if classified else
                "Stay on the game's results screen until it arrives.",
                "Your summary opens here as soon as it does.")):
            hint = fonts['hint'].render(line, True, TEXT3 if i == 0 else TEXT4)
            surface.blit(hint, hint.get_rect(center=(cx, dot_y + 76 + i * 22)))

    def _render_results_banner(self, surface: pygame.Surface) -> None:
        from dashboard.widgets.fonts import load_ui

        if self._results_font is None:
            self._results_font = load_ui(14)

        # Only the "saved" confirmation reaches here — the wait is a full
        # screen of its own (see render).
        bg, fg = (14, 82, 45), (190, 255, 215)
        text = "RESULTS SAVED — SAFE TO EXIT"

        w = surface.get_width()
        h = self._results_font.get_height() + 12
        banner = pygame.Surface((w, h), pygame.SRCALPHA)
        banner.fill((*bg, 235))
        lbl = self._results_font.render(text, True, fg)
        banner.blit(lbl, lbl.get_rect(center=(w // 2, h // 2)))
        surface.blit(banner, (0, 0))

    def _render_error_banner(self, surface: pygame.Surface) -> None:
        from dashboard.widgets.fonts import load_ui

        if self._error_font is None:
            self._error_font = load_ui(12)

        w = surface.get_width()
        pad, line_h = 6, self._error_font.get_height() + 2

        # Naive greedy wrap into at most 3 lines
        words, lines, cur = self._load_error.split(), [], ""
        for word in words:
            trial = f"{cur} {word}".strip()
            if self._error_font.size(trial)[0] > w - pad * 2 and cur:
                lines.append(cur)
                cur = word
                if len(lines) == 3:
                    cur += " …"
                    break
            else:
                cur = trial
        lines.append(cur)

        banner = pygame.Surface((w, pad * 2 + line_h * len(lines)), pygame.SRCALPHA)
        banner.fill((120, 20, 20, 230))
        for i, line in enumerate(lines):
            banner.blit(self._error_font.render(line, True, (255, 220, 220)),
                        (pad, pad + i * line_h))
        surface.blit(banner, (0, 0))

    def _render_pause_overlay(self, surface: pygame.Surface) -> None:
        from dashboard.widgets.design_system import TEXT2, TEXT4
        from dashboard.widgets.fonts import load_ui

        if self._pause_fonts is None:
            self._pause_fonts = {
                'label': load_ui(22),
                'hint':  load_ui(12),
            }

        w, h = surface.get_size()

        # Semi-transparent veil — created once, reused every frame
        if self._pause_surface is None or self._pause_surface.get_size() != (w, h):
            self._pause_surface = pygame.Surface((w, h), pygame.SRCALPHA)
            self._pause_surface.fill((0, 0, 0, 160))

        surface.blit(self._pause_surface, (0, 0))

        cx, cy = w // 2, h // 2
        lbl = self._pause_fonts['label'].render("PAUSED", True, TEXT2)
        surface.blit(lbl, lbl.get_rect(center=(cx, cy)))
        hint = self._pause_fonts['hint'].render("Hold to return to menu", True, TEXT4)
        surface.blit(hint, hint.get_rect(center=(cx, cy + 28)))

    def _render_waiting(self, surface: pygame.Surface) -> None:
        from dashboard.widgets.design_system import BG, TEXT3, TEXT4, CYAN
        from dashboard.widgets.fonts import load_ui

        if self._wait_fonts is None:
            self._wait_fonts = {
                'hdr':   load_ui(13),
                'title': load_ui(30),
                'label': load_ui(16),
                'hint':  load_ui(12),
            }

        fonts  = self._wait_fonts
        accent = self._game_color or CYAN
        surface.fill(BG)
        w, h = surface.get_size()
        cx, cy = w // 2, h // 2

        # Subtle app header — matches the game menu header
        hdr = fonts['hdr'].render("SHFONIC DASH", True, TEXT4)
        surface.blit(hdr, hdr.get_rect(center=(cx, 28)))

        if self._game_label:
            # Game name in accent colour
            name_surf = fonts['title'].render(self._game_label.upper(), True, accent)
            surface.blit(name_surf, name_surf.get_rect(center=(cx, cy - 55)))

            # Thin separator
            dim = tuple(max(0, int(c * 0.30)) for c in accent)
            pygame.draw.line(surface, dim, (cx - 120, cy - 22), (cx + 120, cy - 22), 1)

        dot_y = cy + (8 if self._game_label else 0)
        _draw_wait_dots(surface, cx, dot_y, accent)

        # Status label
        offset = 52 if self._game_label else 44
        lbl = fonts['label'].render("Waiting for telemetry data", True, TEXT3)
        surface.blit(lbl, lbl.get_rect(center=(cx, dot_y + offset)))

        # Game-specific hint
        _HINTS = {
            "F1 2025":          "Settings  →  Telemetry Settings  →  UDP Telemetry  On",
            "Project CARS 2":   "Options  →  Visual  →  UDP Telemetry  On",
            "Forza Horizon":    "Settings  →  HUD and Gameplay  →  Data Out  On",
            "Forza Motorsport": "Settings  →  Gameplay and HUD  →  Data Out  On",
        }
        next_y = dot_y + offset + 34
        hint = _HINTS.get(self._game_label, "")
        if hint:
            hint_surf = fonts['hint'].render(hint, True, TEXT4)
            surface.blit(hint_surf, hint_surf.get_rect(center=(cx, next_y)))
            next_y += 22

        # Expected telemetry format the game must be set to output (e.g. F1's UDP
        # Format year) — so a mismatched/unsupported format is diagnosable.
        from core.telemetry_formats import TELEMETRY_INFO
        _info = TELEMETRY_INFO.get(self._game_id)
        if _info:
            fmt_surf = fonts['hint'].render(_info['format'], True, TEXT3)
            surface.blit(fmt_surf, fmt_surf.get_rect(center=(cx, next_y)))
            next_y += 22

        # Device IP / listening port — the address to enter in the game's
        # telemetry/Data Out settings.
        if self._telemetry_port is not None:
            if self._local_ip is None:
                from core.network import get_local_ip
                self._local_ip = get_local_ip()
            addr_surf = fonts['hint'].render(
                f"Listening on {self._local_ip} : {self._telemetry_port}", True, TEXT3,
            )
            surface.blit(addr_surf, addr_surf.get_rect(center=(cx, next_y)))

    def handle_event(self, event: pygame.event.Event) -> None:
        if self._current_dashboard:
            self._current_dashboard.handle_event(event)

        # Swipe detection for manual cycle
        if event.type == pygame.MOUSEBUTTONDOWN:
            self._touch_down_x = event.pos[0]
        elif event.type == pygame.MOUSEBUTTONUP and self._touch_down_x is not None:
            dx = event.pos[0] - self._touch_down_x
            self._touch_down_x = None
            if abs(dx) >= _SWIPE_THRESHOLD:
                direction = 1 if dx > 0 else -1
                self._cycle(direction)

    def reset_touch(self) -> None:
        """Clear in-progress swipe tracking (e.g. after a settings overlay closes)."""
        self._touch_down_x = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _auto_switch(self, data: TelemetryData) -> None:
        if data.car_class == self._current_car_class and data.session_type == self._current_session_type:
            return
        # Car or session changed — start a fresh session and drop any manual override.
        self._manual_override = False
        self._session.reset()
        self._setting_watch.reset()
        self._select_layout(data.car_class, data.session_type)

    def _select_layout(self, car_class: str, session_type: str) -> None:
        """Resolve and load the layout for this class + session (and rim
        state). Separate from _auto_switch so a rim change can re-pick the
        layout without restarting the session underneath it."""
        path = _resolve_config(car_class, session_type, self._rim_layouts,
                               self._picks)
        if path is None:
            return  # No config yet — keep existing dashboard

        self._current_car_class = car_class
        self._current_session_type = session_type
        self._cycle_paths = _configs_for_class(car_class, self._rim_layouts)
        self._cycle_index = self._cycle_paths.index(path) if path in self._cycle_paths else 0
        if path == self._current_path:
            return  # Same file — nothing to reload
        self._load_path(path)

    def _cycle(self, direction: int) -> None:
        if not self._cycle_paths:
            return
        self._manual_override = True
        self._cycle_index = (self._cycle_index + direction) % len(self._cycle_paths)
        self._load_path(self._cycle_paths[self._cycle_index])

    def _load_path(self, path: str) -> None:
        try:
            dashboard = self._instantiate(path)
            dashboard.set_session(self._session)
            self._current_dashboard = dashboard
            self._current_path = path
            self._load_error = None
            log.info(f"Dashboard loaded: {os.path.basename(path)}")
        except Exception as e:
            log.error(f"Failed to load dashboard {path!r}: {e}")
            self._load_error = f"Dashboard config error — {e}"
            if self._current_dashboard is None:
                self._current_dashboard = TextDashboard(self._width, self._height)

    def _instantiate(self, path: str):
        """Return a Dashboard instance for the given config path.

        If the JSON contains a ``python_class`` key the named class is imported
        and instantiated directly (bypassing the widget config system).
        Otherwise a standard ConfigDashboard is returned.
        """
        import json
        import importlib

        with open(path) as f:
            cfg = json.load(f)

        python_class = cfg.get('python_class')
        if python_class:
            module_name, class_name = python_class.rsplit('.', 1)
            mod = importlib.import_module(module_name)
            cls = getattr(mod, class_name)
            return cls(self._width, self._height)

        return ConfigDashboard(path, self._width, self._height,
                               hide_types=self._hide_types)
