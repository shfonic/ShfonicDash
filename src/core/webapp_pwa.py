"""Offline PWA entry point — the browser-side router over web_app.

Runs inside Pyodide (ROADMAP Phase 12). The offline web companion boots the
canonical pure-stdlib engine in the browser and renders pages with the *same*
web_app.render_* functions the Pi server uses — this module is the single
dispatch that maps a URL path to the right renderer, mirroring
core.log_server._serve_app but returning strings instead of doing HTTP.

Keeping the routing here (not duplicated in JavaScript) means the offline app
and the Pi server can never drift. Pure standard library — no pygame, no
network, no HTTP; app.js calls route() and injects the returned HTML.
"""
import json
from urllib.parse import unquote, urlsplit, parse_qs

from core import web_app

# Set once by init() from the JS side — virtual FS paths inside Pyodide (backed
# by OPFS) that the imported sessions and track maps live under.
_LOGS_DIR = "/logs"
_TRACKS_DIR = "/tracks"


def init(logs_dir, tracks_dir):
    """Point the engine at the on-device (OPFS-backed) data directories."""
    global _LOGS_DIR, _TRACKS_DIR
    _LOGS_DIR, _TRACKS_DIR = logs_dir, tracks_dir


def _one(query, key):
    v = query.get(key)
    return v[0] if v else None


def route(url):
    """Render the page for an in-app URL.

    Returns a JSON string {"html": ..., "full": bool} — `full` marks the
    self-contained HTML viewers (session line viewer / track map editor) that
    the shell shows in an isolated frame rather than injecting inline.
    """
    split = urlsplit(url)
    path = split.path
    query = parse_qs(split.query)
    logs, tracks = _LOGS_DIR, _TRACKS_DIR

    html, full = None, False
    try:
        if path in ("/app", "/app/", "", "/"):
            html = web_app.render_home(logs)
        elif path == "/app/sessions":
            html = web_app.render_sessions(logs, _one(query, "game"),
                                           _one(query, "page") or 1)
        elif path == "/app/browse":
            sel = {k: _one(query, k) for k in ("g", "c", "t", "s")}
            html = web_app.render_browse(logs, sel)
        elif path == "/app/favourites":
            html = web_app.render_favourites(logs, _one(query, "page") or 1)
        elif path == "/app/wheel":
            html = web_app.render_wheel()
        elif path == "/app/trophies":
            html = web_app.render_trophies(logs)
        elif path.startswith("/app/trophy/"):
            html = web_app.render_trophy(logs, unquote(path[len("/app/trophy/"):]))
        elif path == "/app/journal":
            html = web_app.render_journal(logs, _one(query, "m"))
        elif path == "/app/settings":
            html = web_app.render_settings()
        elif path == "/app/driver":
            html = web_app.render_driver(logs, saved=_one(query, "saved") == "1")
        elif path == "/app/tracks":
            html = web_app.render_tracks(tracks)
        elif path.startswith("/app/tracks/"):
            html = web_app.render_track_group(tracks, unquote(path[len("/app/tracks/"):]))
        elif path.startswith("/app/track/") and path.endswith("/map"):
            fname = unquote(path[len("/app/track/"):-len("/map")])
            html = web_app.render_track_viewer(tracks, fname)
            full = True
        elif path.startswith("/app/session/") and path.endswith("/lines"):
            fname = unquote(path[len("/app/session/"):-len("/lines")])
            html = web_app.render_line_viewer(logs, fname)
            full = True
        elif path.startswith("/app/session/"):
            fname = unquote(path[len("/app/session/"):])
            html = web_app.render_session(logs, fname,
                                          saved=_one(query, "saved") == "1")
    except Exception as e:                       # never crash the shell
        import logging
        logging.getLogger("webapp_pwa").exception("route failed")
        html = web_app.render_shell(
            "Error", f'<p class="empty">Could not render this page: '
            f'{web_app._esc(str(e))}</p>')

    if html is None:
        html = web_app.render_shell(
            "Not found", '<p class="empty">Page not found.</p>')
    return json.dumps({"html": html, "full": full})
