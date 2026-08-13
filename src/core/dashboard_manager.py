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
import pygame

from dashboard.config_dashboard import ConfigDashboard, find_config
from dashboard.text_dashboard import TextDashboard
from core.telemetry_model import TelemetryData
from core.session_history import SessionHistory

log = logging.getLogger("dashboard")

_CONFIGS_DIR = os.path.join(os.path.dirname(__file__), '..', 'dashboard', 'configs')

# How many pixels of horizontal travel counts as a swipe
_SWIPE_THRESHOLD = 60


def _config_path(name: str) -> str | None:
    path = os.path.join(_CONFIGS_DIR, f"{name}.json")
    return path if os.path.isfile(path) else None


def _resolve_config(car_class: str, session_type: str) -> str | None:
    """Return the config file path for the given car/session, or None."""
    candidates = [
        f"{car_class}_{session_type}",
        f"{car_class}_default",
        "default",
    ]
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


def _configs_for_class(car_class: str) -> list[str]:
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
    """
    if not os.path.isdir(_CONFIGS_DIR):
        return []
    prefix = f"{car_class}_"
    results = []
    for fname in sorted(os.listdir(_CONFIGS_DIR)):
        if fname.endswith(".json") and fname.startswith(prefix):
            suffix = fname[len(prefix):-5]  # strip prefix and ".json"
            if suffix in _SESSION_SUFFIXES or "_" not in suffix:
                results.append(os.path.join(_CONFIGS_DIR, fname))
    return results


class DashboardManager:
    """
    Owns the active dashboard. Automatically switches when car_class or
    session_type changes. Supports manual cycling via swipe.
    """

    def __init__(self, width: int, height: int, force_config: str = None,
                 game_label: str = "", game_color: tuple = None,
                 telemetry_port: int = None):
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
        from dashboard.widgets.flag import FlagAlert
        self._flag_alert = FlagAlert()
        self._results_font = None
        self._results_fonts = None

        # Last config load failure — shown as an on-screen banner until a
        # config loads successfully (a log line is invisible on the Pi).
        self._load_error: str | None = None
        self._error_font = None

        self._session = SessionHistory()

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
        self._session.update(data)
        # A forced config pins the dashboard for the whole run — without this
        # the first frame's car_class/session_type resolves a config and
        # replaces it, so forcing an *alternate* view for a class (one that
        # auto-resolution never picks, e.g. gt3_endurance) silently failed.
        if not self._manual_override and not self._force_config:
            self._auto_switch(data)
        if self._current_dashboard:
            self._current_dashboard.update(data)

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

        # Flags ring the whole screen rather than sitting in a corner chip —
        # drawn here, over the finished dashboard, so every layout and every
        # game gets it without a widget in its config. The raw fields go
        # through FlagAlert first, which is what makes the green flag an event
        # (waved on the way out of a restriction) rather than a permanent ring.
        from dashboard.widgets.flag import draw_flag_edge
        ticks = pygame.time.get_ticks()
        draw_flag_edge(surface,
                       self._flag_alert.update(self._flag, self._safety_car,
                                               ticks),
                       ticks_ms=ticks)

        if self._load_error:
            self._render_error_banner(surface)
        if self._results_state:
            self._render_results_banner(surface)
        if self._paused:
            self._render_pause_overlay(surface)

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

        path = _resolve_config(data.car_class, data.session_type)
        if path is None:
            return  # No config yet — keep existing dashboard

        if path == self._current_path:
            # Same file — just update tracking vars
            self._current_car_class = data.car_class
            self._current_session_type = data.session_type
            return

        self._current_car_class = data.car_class
        self._current_session_type = data.session_type
        self._cycle_paths = _configs_for_class(data.car_class)
        self._cycle_index = self._cycle_paths.index(path) if path in self._cycle_paths else 0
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

        return ConfigDashboard(path, self._width, self._height)
