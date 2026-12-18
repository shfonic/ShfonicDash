"""HTTP server that serves session CSV logs over LAN for the Pythonista companion app."""
import csv
import hashlib
import json
import logging
import os
import re
import socket
import ssl
import threading
from datetime import datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

_PORT     = 8765
# The offline PWA needs an HTTPS origin (iOS won't register a service worker
# otherwise). A second server binds here with a self-signed cert; the plain HTTP
# server on _PORT is left untouched for the Pythonista companion sync.
_TLS_PORT = 8766
# Type label may contain underscores (sprint_qualifying); an optional numeric
# suffix disambiguates same-minute collisions (session_..._race_2.csv).
_FILE_RE = re.compile(r'^session_(\d{8})_(\d{4})_([a-z_]+?)(?:_(\d+))?\.csv$')

# Track map filenames are slugged as "<game>_<track>.json" (letters, digits,
# hyphen, underscore). No path separators — a flat tracks/ directory.
_TRACK_FILE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]*\.json$')

# Filenames that have been served to a client at least once are recorded here so
# the menu can show how many sessions are still waiting to be downloaded.
_SYNCED_FILE = ".synced.json"


def _synced_path(logs_dir: str) -> str:
    return os.path.join(logs_dir, _SYNCED_FILE)


def _load_synced(logs_dir: str) -> set:
    try:
        with open(_synced_path(logs_dir)) as f:
            return set(json.load(f))
    except Exception:
        return set()


def _save_synced(logs_dir: str, synced: set) -> None:
    try:
        with open(_synced_path(logs_dir), "w") as f:
            json.dump(sorted(synced), f)
    except Exception:
        pass


def _in_share_window(filename: str, window_days: int) -> bool:
    """True when the session's date (from the filename) falls within the
    share window. window_days=-1 means no window (share everything).
    Non-session filenames are never shareable."""
    m = _FILE_RE.match(filename)
    if not m:
        return False
    if window_days < 0:
        return True
    try:
        stamp = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M")
    except ValueError:
        return False
    return (datetime.now() - stamp).days < window_days


def count_waiting(logs_dir: str, window_days: int = -1) -> int:
    """Number of shareable session CSVs never served to a client.

    Works whether or not the server is running — it reads the served set that
    the server persists on each successful CSV download. Sessions outside the
    share window aren't waiting: they will never be listed for download.
    """
    synced = _load_synced(logs_dir)
    try:
        names = [f for f in os.listdir(logs_dir) if _FILE_RE.match(f)]
    except Exception:
        return 0
    return sum(1 for f in names
               if f not in synced and _in_share_window(f, window_days))


def _lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _session_meta(logs_dir: str, filename: str,
                  known_hash: str | None = None) -> dict | None:
    m = _FILE_RE.match(filename)
    if not m:
        return None
    d, t, session_type_fallback = m.group(1), m.group(2), m.group(3)
    iso_fallback = f"{d[:4]}-{d[4:6]}-{d[6:]}T{t[:2]}:{t[2:]}:00"

    path      = os.path.join(logs_dir, filename)
    meta      = {}
    lap_count = 0
    try:
        with open(path, newline="") as f:
            reader = csv.reader(f)
            first = next(reader, None)
            if first is None:
                return None
            if first[0] == "S":
                # New typed format: S rows are key-value metadata, L rows are laps
                if len(first) >= 3:
                    meta[first[1]] = first[2]
                for row in reader:
                    if not row:
                        continue
                    if row[0] == "S" and len(row) >= 3:
                        meta[row[1]] = row[2]
                    elif row[0] == "L":
                        lap_count += 1
            else:
                # Legacy flat format: first row is the CSV header
                headers = first
                for i, row in enumerate(reader):
                    if not row:
                        continue
                    if i == 0:
                        d2 = dict(zip(headers, row))
                        meta["car_class"]    = d2.get("car_class", "")
                        meta["car_name"]     = d2.get("car_name", "")
                        meta["track"]        = d2.get("track", "")
                        meta["session_type"] = d2.get("session_type", "")
                    lap_count += 1
    except Exception:
        pass

    # Content hash so the offline app can tell when a session was edited in
    # place (e.g. an OCR-corrected ACC import, a lap toggled valid/invalid) and
    # re-pull it — the file keeps its name, so a name check alone never would.
    # `known_hash` is the sync journal's, for a file whose stat has not moved
    # since it was last hashed — saving the second full read of every CSV
    # that made a big archive slow to list.
    file_hash = known_hash or ""
    if not file_hash:
        try:
            with open(path, "rb") as f:
                file_hash = hashlib.sha256(f.read()).hexdigest()[:16]
        except OSError:
            pass

    return {
        "filename":     filename,
        "url":          f"/{filename}",
        "hash":         file_hash,
        "version":      int(meta.get("version", 0)),
        "session_type": meta.get("session_type", session_type_fallback),
        "session_subtype": meta.get("session_subtype", ""),
        "car_class":    meta.get("car_class", ""),
        "car_name":     meta.get("car_name", ""),
        "driver_name":  meta.get("driver_name", ""),
        "track":        meta.get("track", ""),
        "weather":      meta.get("weather", ""),
        "air_temp":     meta.get("air_temp", ""),
        "track_temp":   meta.get("track_temp", ""),
        "date":         meta.get("started_at", iso_fallback),
        "lap_count":    lap_count,
    }


def _track_meta(tracks_dir: str, filename: str) -> dict | None:
    """One-line summary of a saved track map for the /tracks index."""
    path = os.path.join(tracks_dir, filename)
    try:
        with open(path, "rb") as f:
            raw = f.read()
        obj = json.loads(raw)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    lines = obj.get("lines")
    car_classes = sorted(lines.keys()) if isinstance(lines, dict) else []
    return {
        "filename":            filename,
        "url":                 f"/tracks/{filename}",
        "game":                obj.get("game", ""),
        "track":               obj.get("track", ""),
        "car_classes":         car_classes,
        "game_track_length_m": obj.get("game_track_length_m", 0),
        "has_pit":             bool(obj.get("pit_lane")),
        "section_count":       len(obj.get("sections") or []),
        "has_notes":           bool(obj.get("notes")),
        "author":              obj.get("author", ""),
        "updated":             obj.get("updated", ""),
        "sha":                 hashlib.sha256(raw).hexdigest(),
        "bytes":               len(raw),
    }


class _Handler(BaseHTTPRequestHandler):

    def log_message(self, *args):
        pass  # suppress request logging to stdout

    # ── auth ─────────────────────────────────────────────────────────────
    # Every endpoint requires the pairing token (config_store.api_token,
    # shown on the DATA tab). The API is read/write from v0.7.0, so an
    # unauthenticated LAN client must get nothing at all.

    def _authorised(self) -> bool:
        import hmac
        expected = getattr(self.server, "api_token", "") or ""
        if not expected:
            return False   # server misconfigured — fail closed
        auth = self.headers.get("Authorization", "")
        supplied = auth[7:] if auth.startswith("Bearer ") else \
            self.headers.get("X-Api-Key", "")
        return hmac.compare_digest(supplied.strip().upper(),
                                   expected.strip().upper())

    def _reject(self, code: int, reason: str = ""):
        body = json.dumps({"error": reason}).encode() if reason else b""
        self.send_response(code)
        if code == 401:
            self.send_header("WWW-Authenticate", "Bearer")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # The offline PWA (/pwa/...) is a static app shell + self-hosted Pyodide
        # runtime + Python bundle. It is not sensitive (the session data it reads
        # still comes from the Bearer-gated API below, same origin), so it is
        # served publicly — before the auth gate.
        if self.path == "/pwa" or self.path.startswith("/pwa/") \
                or self.path.startswith("/pwa?"):
            self._serve_pwa()
            return
        # The web companion (/app/...) is browser-facing and cannot send a
        # Bearer header on a navigation, so it authorises off a session cookie
        # instead — handled entirely in _serve_app, before the API's Bearer
        # gate below. The JSON/CSV API is unchanged.
        if self.path == "/app" or self.path.startswith("/app/") \
                or self.path.startswith("/app?"):
            self._serve_app()
            return
        # Device-pairing setup wizard + gated CA-cert download. Reachable only
        # while a setup session is active (one-time token from the on-Pi QR),
        # so the cert is never a standing public endpoint. Before the auth gate
        # (it authorises on its own token, not the Bearer API token).
        if self.path == "/setup" or self.path.startswith("/setup/") \
                or self.path.startswith("/setup?"):
            self._serve_setup()
            return
        if not self._authorised():
            self._reject(401, "pairing code required")
            return
        if self.path.startswith("/changes.json"):
            q = parse_qs(urlsplit(self.path).query)
            self._serve_changes(q)
        elif self.path == "/index.json" or self.path.startswith("/index.json?"):
            # ?all=1 bypasses the share window — the offline PWA pulls the whole
            # personal archive, not just what the Pythonista window exposes.
            q = parse_qs(urlsplit(self.path).query)
            self._serve_index(all_sessions="all" in q)
        elif self.path == "/profile.json":
            self._serve_profile()
        elif self.path == "/wheel.json":
            self._serve_wheel()
        elif self.path == "/tracks/index.json":
            self._serve_tracks_index()
        elif self.path.startswith("/tracks/") and self.path.endswith(".json"):
            self._serve_track(self.path[len("/tracks/"):])
        elif self.path.endswith(".csv") and "/" not in self.path.lstrip("/"):
            self._serve_csv(self.path.lstrip("/"))
        elif self.path.startswith("/backup.zip"):
            q = parse_qs(urlsplit(self.path).query)
            self._serve_backup((q.get("scope") or ["all"])[0])
        elif self.path == "/applog.txt" or self.path.startswith("/applog.txt?"):
            self._serve_applog()
        else:
            self.send_response(404)
            self.end_headers()

    # ── upload (v0.7.0) ──────────────────────────────────────────────────
    # PUT /<filename>.csv — the companion pushes sessions the Pi never
    # logged itself (AC/ACC screenshot imports). Same-named files are the
    # same session; overwriting is harmless (mirrors the manual copy-back).

    _MAX_UPLOAD       = 2 * 1024 * 1024   # 2 MB — sessions are tens of KB
    _MAX_TRACK_UPLOAD = 1 * 1024 * 1024   # 1 MB — track maps are ~tens of KB

    def do_PUT(self):
        if not self._authorised():
            self._reject(401, "pairing code required")
            return
        if self.path == "/restore" or self.path.startswith("/restore?"):
            q = parse_qs(urlsplit(self.path).query)
            self._restore((q.get("scope") or ["all"])[0])
            return
        if self.path == "/profile.json":
            self._put_profile()
            return
        if self.path.startswith("/tracks/"):
            self._put_track(self.path[len("/tracks/"):])
            return
        filename = self.path.lstrip("/")
        if "/" in filename or not _FILE_RE.match(filename):
            self._reject(400, "filename must be session_*.csv")
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        if not 0 < length <= self._MAX_UPLOAD:
            self._reject(413, "bad content length")
            return
        body = self.rfile.read(length)
        if not body.startswith(b"S,"):
            self._reject(400, "not a typed-row session CSV")
            return
        path = os.path.join(self.server.logs_dir, filename)
        try:
            with open(path, "wb") as f:
                f.write(body)
        except OSError:
            self._reject(500, "could not write file")
            return
        # Pushed BY the companion — never list it as waiting to sync.
        self._mark_synced(filename)
        out = json.dumps({"ok": True, "filename": filename}).encode()
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def _journal(self):
        """The sync journal for this server's logs, created on first use and
        brought up to date (sessions and track maps) before it is read."""
        from core.sync_journal import SESSIONS, TRACKS, SyncJournal, DB_NAME
        logs_dir = self.server.logs_dir
        j = getattr(self.server, "journal", None)
        if j is None:
            j = self.server.journal = SyncJournal(os.path.join(logs_dir, DB_NAME))
        j.scan(SESSIONS, logs_dir, lambda n: bool(_FILE_RE.match(n)))
        tracks_dir = self._tracks_dir()
        if tracks_dir:
            j.scan(TRACKS, tracks_dir,
                   lambda n: n != "index.json" and bool(_TRACK_FILE_RE.match(n)))
        return j

    def _serve_changes(self, q):
        """GET /changes.json?since=<seq>&epoch=<id> — what changed since a
        cursor (core/sync_journal.py). Added alongside /index.json, never in
        place of it: an app that predates this keeps syncing exactly as
        before, and a newer app falls back to the index whenever this says
        `reset` or is missing (an older Pi)."""
        try:
            since = int((q.get("since") or ["0"])[0])
        except ValueError:
            since = -1
        epoch = (q.get("epoch") or [""])[0]
        try:
            out = self._journal().changes(since, epoch)
        except Exception:
            logging.getLogger("log_server").exception("changes: journal failed")
            self.send_response(500)
            self.end_headers()
            return
        out["server_time"] = datetime.now().isoformat(timespec="seconds")
        body = json.dumps(out).encode()
        self.send_response(200)
        # Never cached by anything between here and the app: the same URL
        # asks the same question with a different answer once the Pi has
        # something new — a cached reply is a sync that silently stops.
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_index(self, all_sessions: bool = False):
        logs_dir = self.server.logs_dir
        window   = -1 if all_sessions else self.server.window_days
        sessions = []
        try:
            from core.sync_journal import SESSIONS
            known_hashes = self._journal().hashes(SESSIONS)
        except Exception:
            logging.getLogger("log_server").exception("index: journal unavailable")
            known_hashes = {}
        try:
            names = sorted(os.listdir(logs_dir), reverse=True)
        except Exception:
            names = []
        # Per-file guard: one unreadable/corrupt CSV must not truncate the index.
        # The PWA's delete-reconcile trusts ?all=1 as the complete Pi archive, so
        # a short list would make it delete good offline sessions.
        for fname in names:
            if not _in_share_window(fname, window):
                continue
            try:
                meta = _session_meta(logs_dir, fname, known_hashes.get(fname))
            except Exception:
                logging.getLogger("log_server").exception(
                    "index: skipping unreadable %s", fname)
                continue
            if meta:
                sessions.append(meta)
        body = json.dumps({
            "sessions":    sessions,
            "server_time": datetime.now().isoformat(timespec="seconds"),
        }).encode()
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ── backup / restore / diagnostics (v0.89.0) ─────────────────────────
    # The Pi is the archive now (no Pythonista companion). GET /backup.zip
    # downloads a scoped zip of the session CSVs and/or track maps to save
    # off-device (iCloud/Files); PUT /restore unpacks one back. GET /applog.txt
    # streams the rotating app log for troubleshooting. All Bearer-authed.

    _MAX_RESTORE = 64 * 1024 * 1024   # 64 MB — a whole archive is a few MB

    def _serve_backup(self, scope):
        import io
        import zipfile
        scope = scope if scope in ("all", "sessions", "tracks") else "all"
        logs_dir = self.server.logs_dir
        tracks_dir = self._tracks_dir()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            if scope in ("all", "sessions"):
                for f in sorted(os.listdir(logs_dir)):
                    if _FILE_RE.match(f):
                        z.write(os.path.join(logs_dir, f), "logs/" + f)
            if scope in ("all", "tracks") and tracks_dir and os.path.isdir(tracks_dir):
                for f in sorted(os.listdir(tracks_dir)):
                    if _TRACK_FILE_RE.match(f):
                        z.write(os.path.join(tracks_dir, f), "tracks/" + f)
        data = buf.getvalue()
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        name = f"shfonic-{scope}-{stamp}.zip"
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _restore(self, scope):
        import io
        import zipfile
        scope = scope if scope in ("all", "sessions", "tracks") else "all"
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        if not 0 < length <= self._MAX_RESTORE:
            self._reject(413, "bad content length")
            return
        body = self.rfile.read(length)
        logs_dir = self.server.logs_dir
        tracks_dir = self._tracks_dir()
        restored = 0
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                for entry in z.namelist():
                    base = os.path.basename(entry)     # ignore any path prefix
                    is_session = (entry.startswith("logs/") or "/" not in entry) \
                        and _FILE_RE.match(base)
                    is_track = entry.startswith("tracks/") and _TRACK_FILE_RE.match(base)
                    if is_session and scope in ("all", "sessions"):
                        with open(os.path.join(logs_dir, base), "wb") as f:
                            f.write(z.read(entry))
                        restored += 1
                    elif is_track and scope in ("all", "tracks") and tracks_dir:
                        os.makedirs(tracks_dir, exist_ok=True)
                        with open(os.path.join(tracks_dir, base), "wb") as f:
                            f.write(z.read(entry))
                        restored += 1
        except (zipfile.BadZipFile, OSError) as e:
            self._reject(400, f"could not read backup: {e}")
            return
        try:                                            # re-index restored sessions
            from sessionlog import records
            records.set_cache_dir(logs_dir)
            records.sync()
        except Exception:
            pass
        out = json.dumps({"ok": True, "restored": restored, "scope": scope}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def _serve_applog(self):
        """The rotating app log (logs/dashboard.log*), oldest→newest, as text."""
        logs_dir = self.server.logs_dir
        parts = []
        for name in ("dashboard.log.3", "dashboard.log.2", "dashboard.log.1",
                     "dashboard.log"):
            p = os.path.join(logs_dir, name)
            if os.path.isfile(p):
                try:
                    with open(p, encoding="utf-8", errors="replace") as f:
                        parts.append(f.read())
                except OSError:
                    pass
        data = ("".join(parts) or "(no log yet)").encode("utf-8", "replace")
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Disposition",
                         f'attachment; filename="shfonic-log-{stamp}.txt"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ── web companion (v0.63.0) ──────────────────────────────────────────
    # Mobile HTML mirror of the Pythonista companion, served under /app on the
    # same port/token. Browsers can't send the Bearer header on a navigation,
    # so the QR carries ?key=<token> once: we validate it, set a session cookie
    # (HMAC of the token) and 302 to strip the key from the URL/history; all
    # later navigation authorises off the cookie. Fail-closed like the API —
    # no token configured, no access.

    def _send_html(self, status: int, html: str, extra=()):
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _cookie_token(self):
        raw = self.headers.get("Cookie", "")
        if not raw:
            return ""
        try:
            jar = SimpleCookie()
            jar.load(raw)
        except Exception:
            return ""
        from core import web_app
        morsel = jar.get(web_app.COOKIE_NAME)
        return morsel.value if morsel else ""

    def do_POST(self):
        """Cookie-authed web-companion actions: favourite toggle, driver
        notes/exclude, driver profile + track-map save. (The JSON/CSV sync API
        uses PUT with Bearer auth, unchanged.) Non-/app POST isn't used;
        reject it."""
        from core import web_app
        path = urlsplit(self.path).path
        token = getattr(self.server, "api_token", "") or ""
        authed = (getattr(self.server, "web_enabled", True) and token
                  and web_app.cookie_valid(self._cookie_token(), token))
        if not (path.startswith("/app/") and authed):
            self._reject(403, "forbidden")
            return
        fav = re.match(r"^/app/session/(session_[^/]+\.csv)/favourite$", path)
        notes = re.match(r"^/app/session/(session_[^/]+\.csv)/notes$", path)
        save = re.match(r"^/app/track/([A-Za-z0-9][A-Za-z0-9_-]*\.json)/save$", path)
        if fav:
            self._web_toggle_favourite(fav.group(1))
        elif notes:
            self._web_save_notes(notes.group(1))
        elif save:
            self._web_save_track(save.group(1))
        elif path == "/app/driver/save":
            self._web_save_driver()
        else:
            self._reject(404, "not found")

    def _web_save_driver(self):
        """Save the driver profile edited in the web form (URL-encoded body)."""
        from urllib.parse import parse_qs
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        body = self.rfile.read(length) if 0 < length <= 65536 else b""
        form = parse_qs(body.decode("utf-8", "replace"))

        def g(k):
            return (form.get(k) or [""])[0]
        incoming = {
            "name": g("name"), "experience": g("experience"),
            "discipline": g("discipline"), "goal": g("goal"),
            "avatar_kind": g("avatar_kind"),
            "avatar_helmet": {"base": g("helmet_base"), "visor": g("helmet_visor"),
                              "accent": g("helmet_accent"), "pattern": g("helmet_pattern")},
        }
        try:
            from core import config_store
            config_store.set_profile(config_store.load(), incoming)
        except Exception:
            import logging
            logging.getLogger("log_server").exception("driver save failed")
        self.send_response(303)
        self.send_header("Location", "/app/driver?saved=1")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _web_save_notes(self, filename: str):
        """Save the driver's reflection + the exclude-from-calculations flag,
        edited on the web session page (URL-encoded body).

        This is the sync back to the Pi: the browser is talking to the Pi's own
        server, so "apply" and "sync" are the same act — the rows land in the
        session CSV (the archive's source of truth) and the index row is
        refreshed, so the next page load already reflects it."""
        from urllib.parse import parse_qs
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        body = self.rfile.read(length) if 0 < length <= 65536 else b""
        form = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
        text = (form.get("notes") or [""])[0]
        excluded = bool((form.get("excluded") or [""])[0])

        path = os.path.join(self.server.logs_dir, filename)
        if os.path.isfile(path):
            try:
                from core import session_notes
                from sessionlog.parser import parse
                with open(path, encoding="utf-8") as f:
                    session = parse(f.read(), filename)
                session_notes.save(path, text, excluded, session=session)
            except Exception:
                import logging
                logging.getLogger("log_server").exception("notes save failed")
        self.send_response(303)
        self.send_header("Location", f"/app/session/{filename}?saved=1")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _web_toggle_favourite(self, filename: str):
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        if length:
            self.rfile.read(length)
        try:
            from sessionlog import records
            records.set_cache_dir(self.server.logs_dir)
            records.set_favourite(filename, not records.is_favourite(filename))
        except Exception:
            import logging
            logging.getLogger("log_server").exception("favourite toggle failed")
        self.send_response(303)
        self.send_header("Location", f"/app/session/{filename}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _web_save_track(self, filename: str):
        """Write an edited track map from the web editor. Same validation as the
        Bearer PUT /tracks/ path, but cookie-authed for the browser."""
        tracks_dir = self._tracks_dir()
        if not tracks_dir:
            self._reject(500, "tracks not configured")
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        if not 0 < length <= self._MAX_TRACK_UPLOAD:
            self._reject(413, "bad content length")
            return
        body = self.rfile.read(length)
        try:
            obj = json.loads(body)
        except ValueError:
            self._reject(400, "body is not valid JSON")
            return
        if (not isinstance(obj, dict) or "format_version" not in obj
                or not any(obj.get(k) for k in
                           ("left_edge", "right_edge", "lines", "sections"))):
            self._reject(400, "not a track map")
            return
        try:
            os.makedirs(tracks_dir, exist_ok=True)
            with open(os.path.join(tracks_dir, filename), "wb") as f:
                f.write(body)
        except OSError:
            self._reject(500, "could not write file")
            return
        out = json.dumps({"ok": True, "filename": filename}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def _serve_app(self):
        from core import web_app
        if not getattr(self.server, "web_enabled", True):
            self._send_html(200, web_app.render_shell(
                "Web companion off",
                '<div class=card><p class=label>Web companion is off</p>'
                '<p class=muted>Enable it under SETTINGS → DATA on the '
                'dashboard.</p></div>'))
            return
        token = getattr(self.server, "api_token", "") or ""
        split = urlsplit(self.path)
        path  = split.path
        query = parse_qs(split.query)

        # Home-screen assets are public: the browser fetches the manifest (and the
        # icons it names) without credentials, so they sit outside the cookie
        # gate. Both are non-sensitive brand assets.
        if path == "/app/manifest.webmanifest":
            body = web_app.APP_MANIFEST.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=86400")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/app/img/app-icon.png":
            self._serve_app_image("app-icon.png")
            return

        # Pairing: a valid ?key= sets the cookie and redirects to the clean URL.
        key = (query.get("key") or [""])[0]
        if token and web_app.key_valid(key, token):
            cookie = (f"{web_app.COOKIE_NAME}={web_app.session_cookie(token)}; "
                      "Path=/app; HttpOnly; SameSite=Strict; Max-Age=31536000")
            self.send_response(302)
            self.send_header("Location", path)      # same path, key stripped
            self.send_header("Set-Cookie", cookie)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if not (token and web_app.cookie_valid(self._cookie_token(), token)):
            # Friendly gate (200, no data) rather than a raw 401 — a stale
            # bookmark should invite a re-scan, not look broken.
            self._send_html(200, web_app.render_shell(
                "Pair", '<div class=card><p class=label>Not paired</p>'
                '<p class=muted>Open this page by scanning the QR code on the '
                'dashboard’s SETTINGS → DATA screen.</p></div>'))
            return

        logs_dir = self.server.logs_dir
        try:
            if path in ("/app", "/app/"):
                self._send_html(200, web_app.render_home(logs_dir))
            elif path == "/app/app.css":
                body = web_app.APP_CSS.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/css; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "max-age=3600")
                self.end_headers()
                self.wfile.write(body)
            elif path == "/app/sessions":
                game = (query.get("game") or [None])[0]
                page = (query.get("page") or ["1"])[0]
                self._send_html(200, web_app.render_sessions(logs_dir, game, page))
            elif path == "/app/browse":
                sel = {k: (query.get(k) or [None])[0] for k in ("g", "c", "t", "s")}
                self._send_html(200, web_app.render_browse(logs_dir, sel))
            elif path == "/app/favourites":
                page = (query.get("page") or ["1"])[0]
                self._send_html(200, web_app.render_favourites(logs_dir, page))
            elif path == "/app/wheel":
                self._send_html(200, web_app.render_wheel())
            elif path == "/app/trophies":
                self._send_html(200, web_app.render_trophies(logs_dir))
            elif path.startswith("/app/trophy/"):
                bid = unquote(path[len("/app/trophy/"):])
                self._send_html(200, web_app.render_trophy(logs_dir, bid))
            elif path == "/app/journal":
                m = (query.get("m") or [None])[0]
                self._send_html(200, web_app.render_journal(logs_dir, m))
            elif path == "/app/status.json":
                body = web_app.render_status(logs_dir).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            elif path == "/app/settings":
                self._send_html(200, web_app.render_settings())
            elif path == "/app/driver":
                saved = (query.get("saved") or [""])[0] == "1"
                self._send_html(200, web_app.render_driver(logs_dir, saved=saved))
            elif path.startswith("/app/img/"):
                self._serve_app_image(path[len("/app/img/"):])
            elif path == "/app/tracks":
                self._send_html(200, web_app.render_tracks(self._tracks_dir()))
            elif path.startswith("/app/tracks/"):
                circuit = unquote(path[len("/app/tracks/"):])
                page = web_app.render_track_group(self._tracks_dir(), circuit)
                if page is None:
                    self._send_html(404, web_app.render_shell(
                        "Not found", '<p class="empty">Unknown circuit.</p>'))
                else:
                    self._send_html(200, page)
            elif path.startswith("/app/track/") and path.endswith("/map"):
                fname = unquote(path[len("/app/track/"):-len("/map")])
                page = web_app.render_track_viewer(self._tracks_dir(), fname)
                if page is None:
                    self._send_html(404, web_app.render_shell(
                        "Not found", '<p class="empty">Unknown track map.</p>'))
                else:
                    self._send_html(200, page)
            elif path.startswith("/app/session/") and path.endswith("/lines"):
                filename = unquote(path[len("/app/session/"):-len("/lines")])
                if not _FILE_RE.match(filename):
                    self._send_html(404, web_app.render_shell(
                        "Not found", '<p class="empty">Unknown session.</p>'))
                    return
                page = web_app.render_line_viewer(logs_dir, filename)
                if page is None:
                    self._send_html(404, web_app.render_shell(
                        "No map", '<p class="empty">No racing-line data recorded '
                        'for this session.</p>'))
                else:
                    self._send_html(200, page)
            elif path.startswith("/app/session/"):
                filename = unquote(path[len("/app/session/"):])
                if not _FILE_RE.match(filename):
                    self._send_html(404, web_app.render_shell(
                        "Not found", '<p class="empty">Unknown session.</p>'))
                else:
                    saved = (query.get("saved") or [""])[0] == "1"
                    self._send_html(200,
                                    web_app.render_session(logs_dir, filename,
                                                           saved=saved))
            else:
                self._send_html(404, web_app.render_shell(
                    "Not found", '<p class="empty">Page not found.</p>'))
        except Exception:
            import logging
            logging.getLogger("log_server").exception("web app render failed")
            self._send_html(500, web_app.render_shell(
                "Error", '<p class="empty">Something went wrong rendering '
                'this page.</p>'))

    # Helmet avatar mask PNGs (shared with the Pi dashboard + companion) — the
    # web avatar composites these in-browser via CSS masks + the profile tints.
    _APP_IMAGES = {"helmet.png", "helmet_visor.png", "helmet_trim.png",
                   "logo-dark.png", "logo-light.png",
                   "logo-dark-header.png", "logo-light-header.png",
                   "app-icon.png"}

    # Static file types the offline PWA is built from (build_pwa.py output).
    _PWA_TYPES = {
        ".html": "text/html; charset=utf-8",
        ".js":   "text/javascript; charset=utf-8",
        ".mjs":  "text/javascript; charset=utf-8",
        ".css":  "text/css; charset=utf-8",
        ".json": "application/json",
        ".webmanifest": "application/manifest+json",
        ".wasm": "application/wasm",
        ".zip":  "application/zip",
        ".png":  "image/png",
        ".svg":  "image/svg+xml",
        ".woff2": "font/woff2",
        ".ttf":  "font/ttf",
        ".map":  "application/json",
        ".data": "application/octet-stream",
        # The public cert, so iOS/Android offer to install it as a profile.
        ".pem":  "application/x-x509-ca-cert",
    }

    def _setup_ok(self, token: str) -> bool:
        """A setup session is live and `token` matches it (constant-time) and it
        hasn't expired. Fail-closed: no active session → everything 404s."""
        import hmac
        import time
        want = getattr(self.server, "setup_token", "") or ""
        exp  = getattr(self.server, "setup_expiry", 0.0) or 0.0
        if not want or time.time() > exp:
            return False
        return hmac.compare_digest(want, token or "")

    def _serve_setup(self):
        """Device-pairing setup wizard (over HTTP, since the phone can't do the
        Pi's HTTPS before it trusts the cert) + the gated CA-cert download.

        Both require the one-time token from the on-Pi QR AND an active setup
        session; anything else 404s so the cert is never a standing endpoint."""
        split = urlsplit(self.path)
        token = (parse_qs(split.query).get("token") or [""])[0]
        if not self._setup_ok(token):
            self.send_response(404)
            self.end_headers()
            return
        # Gated CA cert — MIME triggers the iOS "install profile" flow.
        if split.path == "/setup/cert.pem":
            ca = getattr(self.server, "ca_cert", "") or ""
            try:
                with open(ca, "rb") as f:
                    data = f.read()
            except OSError:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/x-x509-ca-cert")
            self.send_header("Content-Disposition",
                             'attachment; filename="ShfonicDash.pem"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        # The wizard page itself.
        from core import config_store, web_app
        api = getattr(self.server, "api_token", "") or ""
        app_url  = config_store.pwa_url(config_store.load(), api)
        cert_url = "/setup/cert.pem?token=" + token
        body = web_app.render_setup_wizard(app_url, cert_url).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_pwa(self):
        """Serve the offline PWA tree (build_pwa.py's pwa/dist) from pwa_dir.

        Public, same-origin with the Bearer API so the app can auto-pull
        sessions without CORS. Path-traversal-safe; unknown roots 404.
        """
        pwa_dir = getattr(self.server, "pwa_dir", "") or ""
        if not pwa_dir:
            self.send_response(404)
            self.end_headers()
            return
        rel = urlsplit(self.path).path[len("/pwa"):].lstrip("/")
        if rel in ("", "/"):
            rel = "index.html"
        # The CA cert is never served from the public PWA tree — only through the
        # gated /setup wizard. Refuse it here even if an old bundle still carries
        # it (belt-and-braces after build_pwa stopped shipping it).
        if os.path.basename(rel) == "cert.pem":
            self.send_response(404)
            self.end_headers()
            return
        base = os.path.realpath(pwa_dir)
        target = os.path.realpath(os.path.join(base, rel))
        # Contain within pwa_dir (no ../ escape).
        if target != base and not target.startswith(base + os.sep):
            self.send_response(403)
            self.end_headers()
            return
        if not os.path.isfile(target):
            self.send_response(404)
            self.end_headers()
            return
        ctype = self._PWA_TYPES.get(os.path.splitext(target)[1].lower(),
                                    "application/octet-stream")
        try:
            with open(target, "rb") as f:
                data = f.read()
        except OSError:
            self.send_response(404)
            self.end_headers()
            return
        # Auto-pair: inject the pairing token into the app shell so an installed
        # Home-Screen app (which has its own storage, separate from Safari, and
        # launches with no ?key= in the URL) is always paired for the same-origin
        # data API — no QR needed. The token is only as exposed as the LAN itself.
        if os.path.basename(target) == "index.html":
            token = getattr(self.server, "api_token", "") or ""
            inject = f"<script>window.PI_TOKEN={json.dumps(token)};</script>"
            data = data.replace(b"<head>", b"<head>" + inject.encode(), 1)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # The service worker owns cache invalidation (build.json hash); let the
        # HTTP layer revalidate so a rebuilt file is picked up on next load.
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _serve_app_image(self, name: str):
        if name not in self._APP_IMAGES:
            self.send_response(404)
            self.end_headers()
            return
        path = os.path.join(os.path.dirname(__file__), "..",
                            "dashboard", "images", name)
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=86400")
        self.end_headers()
        self.wfile.write(data)

    def _serve_csv(self, filename: str):
        if not _FILE_RE.match(filename):
            self.send_response(404)
            self.end_headers()
            return
        path = os.path.join(self.server.logs_dir, filename)
        if not os.path.isfile(path):
            self.send_response(404)
            self.end_headers()
            return
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        self._mark_synced(filename)

    # ── driver profile ───────────────────────────────────────────────────
    # GET returns the declared profile the companion pushes (name + avatar +
    # experience/discipline/goal), or a sensible default for a Pi-only driver.
    # PUT stores a companion push (phone is the only editor).

    def _serve_profile(self):
        from core import config_store
        payload = config_store.profile(config_store.load())
        payload["server_time"] = datetime.now().isoformat(timespec="seconds")
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_wheel(self):
        """The wheel crib sheet's PERSONAL layer, for the offline companion.

        Only the driver's half travels: the flag, the slot assignments and any
        overrides/added games. The manufacturer's table ships inside the PWA
        bundle, so sending it here would just be a second copy to disagree with.
        """
        from core import config_store, wheel_settings
        cfg = config_store.load()
        payload = {
            "enabled": bool(cfg.get("show_wheel_settings", False)),
            "wheel": cfg.get("wheel") if isinstance(cfg.get("wheel"), dict) else {},
            "slots": wheel_settings.slots(cfg),
            "favourites": wheel_settings.favourites(cfg),
            "server_time": datetime.now().isoformat(timespec="seconds"),
        }
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _put_profile(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        if not 0 < length <= self._MAX_TRACK_UPLOAD:
            self._reject(413, "bad content length")
            return
        try:
            incoming = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._reject(400, "invalid JSON")
            return
        if not isinstance(incoming, dict):
            self._reject(400, "expected a profile object")
            return
        from core import config_store
        clean = config_store.set_profile(config_store.load(), incoming)
        out = json.dumps({"ok": True, "profile": clean}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    # ── tracks (v0.19.0) ─────────────────────────────────────────────────
    # Recorded circuit maps under tracks/. GET the index / a file to pull;
    # PUT <name>.json to push companion edits (labelled sections, tweaks).

    def _tracks_dir(self) -> str:
        return getattr(self.server, "tracks_dir", "") or ""

    def _serve_tracks_index(self):
        tracks_dir = self._tracks_dir()
        tracks = []
        try:
            for fname in (sorted(os.listdir(tracks_dir)) if tracks_dir else []):
                if fname == "index.json" or not _TRACK_FILE_RE.match(fname):
                    continue
                meta = _track_meta(tracks_dir, fname)
                if meta:
                    tracks.append(meta)
        except Exception:
            pass
        body = json.dumps({
            "tracks":      tracks,
            "server_time": datetime.now().isoformat(timespec="seconds"),
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_track(self, filename: str):
        tracks_dir = self._tracks_dir()
        if not tracks_dir or not _TRACK_FILE_RE.match(filename):
            self.send_response(404)
            self.end_headers()
            return
        path = os.path.join(tracks_dir, filename)
        if not os.path.isfile(path):
            self.send_response(404)
            self.end_headers()
            return
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _put_track(self, filename: str):
        if not _TRACK_FILE_RE.match(filename):
            self._reject(400, "filename must be <name>.json")
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        if not 0 < length <= self._MAX_TRACK_UPLOAD:
            self._reject(413, "bad content length")
            return
        body = self.rfile.read(length)
        try:
            obj = json.loads(body)
        except ValueError:
            self._reject(400, "body is not valid JSON")
            return
        if (not isinstance(obj, dict) or "format_version" not in obj
                or not any(obj.get(k) for k in
                           ("left_edge", "right_edge", "lines", "sections"))):
            self._reject(400, "not a track map")
            return
        tracks_dir = self._tracks_dir()
        if not tracks_dir:
            self._reject(500, "tracks not configured")
            return
        try:
            os.makedirs(tracks_dir, exist_ok=True)
            with open(os.path.join(tracks_dir, filename), "wb") as f:
                f.write(body)
        except OSError:
            self._reject(500, "could not write file")
            return
        out = json.dumps({"ok": True, "filename": filename}).encode()
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def _mark_synced(self, filename: str):
        logs_dir = self.server.logs_dir
        with self.server.synced_lock:
            synced = _load_synced(logs_dir)
            if filename not in synced:
                synced.add(filename)
                _save_synced(logs_dir, synced)


class LogServer:

    def __init__(self):
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._tls_server: ThreadingHTTPServer | None = None
        self._tls_thread: threading.Thread | None = None
        self._ip    = ""
        self._port  = _PORT
        self._tls_port = _TLS_PORT
        self._window_days = -1
        self._api_token   = ""
        self._tracks_dir  = ""
        self._pwa_dir     = ""
        self._certfile    = ""
        self._keyfile     = ""
        self._web_enabled = True
        # Device-pairing setup mode: the CA cert + setup wizard are reachable
        # ONLY while a setup session is active (a one-time token from the on-Pi
        # QR, short TTL). Outside it, both 404 — the cert is never a standing
        # public endpoint.
        self._ca_cert      = ""
        self._setup_token  = ""
        self._setup_expiry = 0.0

    def _apply(self, attr: str, value) -> None:
        """Push a setting onto whichever server instances are running."""
        for srv in (self._server, self._tls_server):
            if srv is not None:
                setattr(srv, attr, value)

    def set_pwa_dir(self, pwa_dir: str) -> None:
        """Directory of the built offline PWA (build_pwa.py's pwa/dist) served
        under /pwa/. Applies to running servers immediately."""
        self._pwa_dir = pwa_dir or ""
        self._apply("pwa_dir", self._pwa_dir)

    def set_tls(self, certfile: str, keyfile: str) -> None:
        """Self-signed cert/key for the HTTPS PWA server. Must be set before
        start_secure()."""
        self._certfile = certfile or ""
        self._keyfile  = keyfile or ""

    def set_setup_cert(self, ca_certfile: str) -> None:
        """Path to the PUBLIC CA cert (certs/ca.pem) the phone must trust. Served
        only through the gated /setup wizard, never as a standing endpoint."""
        self._ca_cert = ca_certfile or ""
        self._apply("ca_cert", self._ca_cert)

    def start_setup(self, ttl: float = 600.0) -> str:
        """Open a device-pairing setup session: mint a one-time token and make
        the /setup wizard + cert download reachable for `ttl` seconds. Returns
        the token (embed it in the on-Pi QR). Call end_setup() when the QR closes."""
        import secrets
        import time
        self._setup_token  = secrets.token_hex(8)
        self._setup_expiry = time.time() + ttl
        self._apply("setup_token", self._setup_token)
        self._apply("setup_expiry", self._setup_expiry)
        return self._setup_token

    def end_setup(self) -> None:
        """Close the setup session immediately — /setup and the cert 404 again."""
        self._setup_token  = ""
        self._setup_expiry = 0.0
        self._apply("setup_token", "")
        self._apply("setup_expiry", 0.0)

    def set_web_enabled(self, enabled: bool) -> None:
        """Whether the browser web companion (/app) is served. False disables
        the HTML routes even while the server runs for Share Logs sync.
        Applies to a running server immediately."""
        self._web_enabled = bool(enabled)
        if self._server:
            self._server.web_enabled = self._web_enabled

    def set_tracks_dir(self, tracks_dir: str) -> None:
        """Directory of recorded track maps served/accepted under /tracks/.
        Applies to a running server immediately."""
        self._tracks_dir = tracks_dir or ""
        if self._server:
            self._server.tracks_dir = self._tracks_dir

    def set_window(self, window_days: int) -> None:
        """Set the share window (days; -1 = everything). Applies to the
        running server immediately — the DATA tab changes it live."""
        self._window_days = window_days
        if self._server:
            self._server.window_days = window_days

    def set_token(self, token: str) -> None:
        """Set the pairing token every request must carry (fail-closed:
        an empty token rejects everything)."""
        self._api_token = token or ""
        if self._server:
            self._server.api_token = self._api_token

    def _make_server(self, logs_dir: str, port: int) -> ThreadingHTTPServer:
        server             = ThreadingHTTPServer(("", port), _Handler)
        server.logs_dir    = logs_dir
        server.tracks_dir  = self._tracks_dir
        server.window_days = self._window_days
        server.api_token   = self._api_token
        server.web_enabled = self._web_enabled
        server.pwa_dir     = self._pwa_dir
        server.ca_cert     = self._ca_cert
        server.setup_token = self._setup_token
        server.setup_expiry = self._setup_expiry
        server.synced_lock = threading.Lock()
        return server

    def start(self, logs_dir: str, port: int = _PORT) -> None:
        if self._server:
            return
        self._port = port
        self._ip   = _lan_ip()
        self._server = self._make_server(logs_dir, port)
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        daemon=True)
        self._thread.start()
        # Bring up the HTTPS PWA origin alongside, if a cert + built PWA exist.
        if self._certfile and self._pwa_dir:
            self.start_secure(logs_dir)

    def ensure_pwa_secure(self, logs_dir: str) -> bool:
        """Pick up the built PWA + TLS cert from their default locations and
        bring the HTTPS server up if it isn't already. Lets the companion QR
        start HTTPS *without a dashboard restart* once setup_offline.py has
        produced the cert (the cert may not have existed at dashboard launch,
        when main._configure_pwa first ran). Returns True if HTTPS is up."""
        root = os.path.join(os.path.dirname(__file__), "..", "..")
        pwa  = os.path.join(root, "pwa", "dist")
        cert = os.path.join(root, "certs", "server.pem")
        key  = os.path.join(root, "certs", "server.key")
        if os.path.isdir(pwa):
            self.set_pwa_dir(pwa)
        if os.path.isfile(cert) and os.path.isfile(key):
            self.set_tls(cert, key)
        if (self._server and self._certfile and self._pwa_dir
                and not self._tls_server):
            return self.start_secure(logs_dir)
        return self._tls_server is not None

    def reload_secure(self, logs_dir: str) -> bool:
        """Restart the HTTPS server so it presents a freshly regenerated cert
        (the running server holds the old cert in memory). Used after the in-app
        setup rebuilds the cert. Returns True if HTTPS is up afterwards."""
        if self._tls_server is not None:
            self._tls_server.shutdown()
            self._tls_server = None
            self._tls_thread = None
        return self.ensure_pwa_secure(logs_dir)

    def start_secure(self, logs_dir: str, port: int = _TLS_PORT) -> bool:
        """Start the HTTPS PWA server alongside the plain HTTP one, using the
        self-signed cert from set_tls(). Returns True if it came up. The offline
        PWA needs this origin; the Pythonista sync keeps using plain HTTP."""
        if self._tls_server:
            return True
        if not (self._certfile and self._keyfile
                and os.path.isfile(self._certfile)
                and os.path.isfile(self._keyfile)):
            return False
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(self._certfile, self._keyfile)
            server = self._make_server(logs_dir, port)
            server.socket = ctx.wrap_socket(server.socket, server_side=True)
            self._tls_port   = port
            self._tls_server = server
            self._tls_thread = threading.Thread(target=server.serve_forever,
                                                daemon=True)
            self._tls_thread.start()
            return True
        except (OSError, ssl.SSLError) as e:
            import logging
            logging.getLogger("log_server").warning(f"HTTPS server failed: {e}")
            self._tls_server = None
            return False

    def stop(self) -> None:
        for srv in (self._server, self._tls_server):
            if srv is not None:
                srv.shutdown()
        self._server = self._tls_server = None
        self._thread = self._tls_thread = None
        self._ip     = ""

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def url(self) -> str:
        """Returns 'IP:PORT' when running, empty string otherwise."""
        return f"{self._ip}:{self._port}" if self._server else ""

    @property
    def secure_url(self) -> str:
        """'IP:TLS_PORT' when the HTTPS PWA server is running, else ''."""
        return f"{self._ip}:{self._tls_port}" if self._tls_server else ""
