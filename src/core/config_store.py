"""Persistent JSON config — stores user preferences across sessions."""
import json
import os

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), '..', 'config.json')


def load() -> dict:
    try:
        with open(_CONFIG_PATH) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save(config: dict) -> None:
    with open(_CONFIG_PATH, 'w') as f:
        json.dump(config, f, indent=2)


# The offline PWA's HTTPS port — must match core.log_server._TLS_PORT.
_PWA_TLS_PORT = 8766
# The plain-HTTP port — must match core.log_server._PORT. The setup wizard is
# served here (the phone can't reach the HTTPS origin until it trusts the cert).
_HTTP_PORT = 8765


def pwa_host(config: dict) -> str:
    """Hostname the offline-PWA URL + its TLS cert use. Defaults to the Pi's own
    mDNS name (<hostname>.local) so the self-signed cert (tools/gen_cert.py uses
    the same default) and the pairing QR agree with zero config on any Pi name.
    Override with a "pwa_host" config key (e.g. a fixed IP, or a custom name)."""
    host = (config or {}).get("pwa_host")
    if host:
        return host
    try:
        import socket
        name = socket.gethostname().split(".")[0] or "shfonicdash"
    except Exception:
        name = "shfonicdash"
    return f"{name}.local"


def pwa_url(config: dict, token: str) -> str:
    """Full pairing URL for the offline PWA: https://<host>:8766/pwa/?key=..."""
    return f"https://{pwa_host(config)}:{_PWA_TLS_PORT}/pwa/?key={token}"


def setup_url(config: dict, token: str) -> str:
    """Device-pairing setup-wizard URL (plain HTTP, pre-cert):
    http://<host>:8765/setup?token=... — the token gates the wizard + the CA
    cert download, and is only live while the on-Pi pairing QR is displayed."""
    return f"http://{pwa_host(config)}:{_HTTP_PORT}/setup?token={token}"


def last_game(config: dict) -> str:
    """The game id the driver last selected from the menu (empty if none).
    Persisted so the home "CONTINUE WITH" tile reflects the last game *chosen*
    rather than the last game that happened to produce a lap-based session
    record (Forza free-roam, for instance, logs no laps)."""
    return (config.get("last_game") or "").strip()


def set_last_game(config: dict, game_id: str) -> None:
    """Persist the last selected game id (see ``last_game``)."""
    config["last_game"] = game_id
    save(config)


SESSION_CHOICES = ("race", "qualifying", "practice", "hotlap")


def session_choice(config: dict, game_id: str) -> str:
    """The session type the driver last picked for a game that does not
    report one (Forza Motorsport), defaulting to race. Remembered so the
    picker starts on it and a START from the rim — which has no room for a
    picker — has something to use."""
    choice = (config.get("session_choice") or {}).get(game_id, "")
    return choice if choice in SESSION_CHOICES else "race"


def set_session_choice(config: dict, game_id: str, session_type: str) -> None:
    """Persist the picked session type for `game_id` (see ``session_choice``)."""
    if session_type not in SESSION_CHOICES:
        return
    config.setdefault("session_choice", {})[game_id] = session_type
    save(config)


def temp_unit(config: dict) -> str:
    """The temperature display unit, "C" or "F". Its own setting since
    v0.157.0; before that it came with the Metric/Imperial preset, so a
    config that has never set it keeps what that preset gave it."""
    v = config.get("temp_unit")
    if v in ("C", "F"):
        return v
    return "F" if config.get("units") == "imperial" else "C"


def fm_car_classes(config: dict) -> dict:
    """The driver's answers to "what kind of car is this?" for Forza
    Motorsport cars missing from telemetry/forza_classes.py: ordinal (as a
    string, JSON keys are) → class id."""
    v = config.get("fm_car_classes")
    return dict(v) if isinstance(v, dict) else {}


def set_fm_car_class(config: dict, ordinal: int, car_class: str) -> None:
    from telemetry.forza_classes import CLASS_IDS
    if car_class not in CLASS_IDS or ordinal <= 0:
        return
    classes = fm_car_classes(config)
    classes[str(ordinal)] = car_class
    config["fm_car_classes"] = classes
    save(config)


_WINDOW_CHOICES = (1, 7, 30, -1)


def share_window_days(config: dict) -> int:
    """Share window (days; -1 = everything) with migration from the
    pre-v0.1.140 `log_retention_days` key. Retention used to DELETE old
    session files; the window only limits what the Share Logs API lists —
    files are always kept (they are the dashboard's history database).
    Unmapped legacy values (e.g. 90 days) fall back to the 7-day default.
    """
    value = config.get("share_window_days",
                       config.get("log_retention_days", 7))
    return value if value in _WINDOW_CHOICES else 7


_WEB_APP_MODES = ("off", "menu", "always")


def web_app_mode(config: dict) -> str:
    """When the browser-based web companion (served under /app on the log
    server) is reachable:

      "off"    — never; the /app routes are disabled.
      "menu"   — only while the game menu / settings are on screen (default) —
                 same lifetime as Share Logs, so a Pi 3 never runs the HTTP
                 server during 60fps gameplay.
      "always" — kept up during gameplay too, so a phone works mid-session.
                 For more powerful Pis; measure idle cost before relying on it.

    Unknown values fall back to the safe "menu" default."""
    value = (config.get("web_app_mode") or "menu").strip().lower()
    return value if value in _WEB_APP_MODES else "menu"


def rim_display(config: dict) -> bool:
    """Whether to stream car state to the steering-wheel rim display.

    Off by default, and switchable from SETTINGS -> DATA. It began as
    config-only on the argument that a switch for a device you do not own is
    noise; that argument lost to the first time the feature had to be
    enabled on the Pi, where `config.json` is gitignored and therefore a
    different file from the one on the development machine. Editing JSON
    over SSH to turn on a display bolted to your steering wheel is a worse
    cost than one more row on a tab most drivers never open.

    When it is on, the link costs nothing if nothing is plugged in: the
    sender simply fails to find a port and retries in the background.

    `"rim_port"` is still config-only, and pins the device rather than
    autodetecting it. That one really is for a situation almost nobody has.
    """
    return bool(config.get("rim_display", False))


def show_shift_lights(config: dict) -> bool:
    """Whether layouts draw the top shift-light strip (default on).

    Off for a wheel with LEDs of its own (the RS50 has a strip built in), so
    the Pi is not a second, slightly-out-of-step copy of the same lights.
    Hides the widget on every layout; the strip's space is left empty rather
    than reflowed. Read when a session starts — the switch lives on the
    menu-only DATA tab.
    """
    return bool(config.get("show_shift_lights", True))


def rim_port(config: dict) -> str:
    """Serial port for the rim, or "" to autodetect."""
    return str(config.get("rim_port") or "").strip()


def author(config: dict) -> str:
    """Who to credit as the author of recorded track maps. Set the "author"
    key in config.json (there is no on-screen editor — the Pi has no keyboard);
    the companion can also stamp its own author on maps it edits. Empty by
    default, in which case saved maps carry no author."""
    return (config.get("author") or "").strip()


def api_token(config: dict) -> str:
    """The Share Logs API pairing token, generating and persisting one on
    first use. Shown as the pairing code on the DATA tab; the companion
    sends it as a Bearer token. Regenerate by deleting `api_token` from
    config.json (re-pairs every client)."""
    token = (config.get("api_token") or "").strip()
    if not token:
        import secrets
        token = secrets.token_hex(4).upper()   # 8 chars — typable pairing code
        config["api_token"] = token
        save(config)
    return token


# ── Driver profile (synced from the companion) ───────────────────────────────
# The companion is the only editor (the Pi has no keyboard); it pushes the
# declared profile on Session Sync. Stored under config["profile"]. The avatar
# is structured data (initials, or a helmet with base/visor/accent colours +
# pattern) — see sessionlog.avatar — so phone and Pi render it identically.

_PROFILE_FIELDS = ("name", "experience", "discipline", "goal",
                   "avatar_kind", "avatar_helmet", "updated")


def profile(config: dict) -> dict:
    """The declared driver profile, always complete.

    When nothing has been synced (a Pi-only driver who never uses the
    companion), returns a sensible default — the ``author`` name (or "Driver")
    and a visible default *helmet* avatar — so the profile card/screen always
    renders. Computed on read, not persisted; a later companion push (see
    ``set_profile``) replaces it.
    """
    from sessionlog import avatar
    stored = config.get("profile")
    has = isinstance(stored, dict) and bool(stored)
    p = stored if has else {}
    return {
        "name":          (p.get("name") or author(config) or "Driver"),
        "experience":    p.get("experience", ""),
        "discipline":    p.get("discipline", ""),
        "goal":          p.get("goal", ""),
        # A never-synced Pi defaults to a helmet (visible); a synced profile
        # keeps its own choice (initials or helmet).
        "avatar_kind":   avatar.normalise_kind(p.get("avatar_kind")) if has
                         else "helmet",
        "avatar_helmet": avatar.normalise_helmet(p.get("avatar_helmet")),
        "updated":       p.get("updated", ""),
    }


def set_profile(config: dict, incoming: dict) -> dict:
    """Store a companion-pushed profile (whitelisting known fields) and keep
    ``author`` in step with the name. Returns the cleaned profile."""
    from sessionlog import avatar
    src = incoming if isinstance(incoming, dict) else {}
    clean = {
        "name":          (src.get("name") or "").strip(),
        "experience":    (src.get("experience") or ""),
        "discipline":    (src.get("discipline") or ""),
        "goal":          (src.get("goal") or ""),
        "avatar_kind":   avatar.normalise_kind(src.get("avatar_kind")),
        "avatar_helmet": avatar.normalise_helmet(src.get("avatar_helmet")),
        "updated":       (src.get("updated") or ""),
    }
    config["profile"] = clean
    if clean["name"]:
        config["author"] = clean["name"]
    save(config)
    return clean
