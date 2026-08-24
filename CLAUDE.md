# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Shfonic Dash is a Pygame-based telemetry dashboard for sim racing games, designed to run on a
Raspberry Pi 3 with a 7" touchscreen mounted in the cockpit. It listens
passively for UDP telemetry broadcast by the game on a console/PC and
renders a live, game-specific dashboard — gear, speed, RPM, tyres, fuel, lap
times, ERS, and more.

## Running the App

All commands must be run from `src/`:

```bash
cd src
```

### On Mac (development)

Always include `--no-flip` (display is not upside-down) and `--show-cursor` (no touchscreen on Mac — the cursor acts as the pointer). Both flags have config-file fallbacks in `src/config.json` (`"flip"`, `"show_cursor"`) used when the flag is omitted — set `"show_cursor": true` there once and the flag is no longer needed; `--hide-cursor` overrides the config in the other direction.

**With mock telemetry (no game required):**

```bash
# Show the game selection menu, mock mode
python main.py --mock --no-flip --show-cursor

# Jump straight to a specific game + preset (bypasses menu)
python main.py --mock --mock-preset gt3          --no-flip --show-cursor
python main.py --mock --mock-preset gt4          --no-flip --show-cursor
python main.py --mock --mock-preset f1           --no-flip --show-cursor
python main.py --mock --mock-preset f2           --no-flip --show-cursor
python main.py --mock --mock-preset f1_26        --no-flip --show-cursor
python main.py --mock --mock-preset formula_rookie --no-flip --show-cursor
python main.py --mock --mock-preset pcars2       --no-flip --show-cursor
python main.py --mock --mock-preset fm           --no-flip --show-cursor
python main.py --mock --mock-preset fh6          --no-flip --show-cursor
python main.py --mock --mock-preset gt7          --no-flip --show-cursor

# Skinned car archetypes (see Dashboard Skins) — car types, not games
python main.py --mock --mock-preset classic      --no-flip --show-cursor
python main.py --mock --mock-preset tuner        --no-flip --show-cursor
python main.py --mock --mock-preset hypercar     --no-flip --show-cursor
python main.py --mock --mock-preset rally        --no-flip --show-cursor

# Override the session type
python main.py --mock --mock-preset gt3 --mock-session race       --no-flip --show-cursor
python main.py --mock --mock-preset f1  --mock-session qualifying --no-flip --show-cursor
python main.py --mock --mock-preset f1  --mock-session practice   --no-flip --show-cursor
python main.py --mock --mock-preset f1  --mock-session hotlap     --no-flip --show-cursor
```

Session choices: `race`, `practice`, `qualifying`, `hotlap`.

**With a real game (live UDP):**

```bash
python main.py --game f1_25  --no-flip --show-cursor   # F1 2025, port 20777
python main.py --game pcars2 --no-flip --show-cursor   # Project CARS 2, port 5606
python main.py --game fh6    --no-flip --show-cursor   # Forza Horizon 6, port 5301
python main.py --game fm     --no-flip --show-cursor   # Forza Motorsport, port 5606
python main.py --game gt7    --no-flip --show-cursor   # Gran Turismo 7, port 33740 (BETA — untested in-house)
python main.py --game gt7 --gt7-ip 192.168.1.30 --no-flip --show-cursor   # fixed console IP (default: broadcast auto-discovery, or "gt7_ip" in config.json)
```

**Recording and replaying real sessions:**

Real-session bugs are usually impossible to reproduce with mock data. Add `--record` to any live session to dump the raw UDP packets to `logs/captures/<game>_<timestamp>.srtc`, then replay them later on the Mac — the app runs completely unmodified (packets are re-sent over real UDP to localhost):

```bash
python main.py --game pcars2 --record --no-flip --show-cursor        # record while driving
python main.py --replay ../logs/captures/pcars2_20260702_183000.srtc --no-flip --show-cursor
python main.py --replay <file> --replay-speed 5 --no-flip --show-cursor   # 5x fast-forward
```

The game is auto-detected from the capture header — no `--game` needed with `--replay`. Captures double as regression-test fixtures; the format is documented in [capture.py](src/telemetry/capture.py). **When debugging a parser bug observed in a real session, ask for a capture first.**

### On Raspberry Pi

The Pi launches automatically on boot via `.bash_profile` → `startx run_dashboard.sh` (see `SETUP.md`). **The arguments are fixed in `run_dashboard.sh` and cannot be changed per run.** The display is mounted upside-down so `--flip` is the default and `--no-flip` must not be used. `--show-cursor` is also not needed — the touchscreen is used instead.

```bash
# run_dashboard.sh on the Pi (do not modify without reading SETUP.md):
export SDL_VIDEODRIVER=x11
cd ~/SimRacingTelemetry/src
python3 main.py
```

To disable auto-start temporarily, create the lock file:
```bash
touch ~/.dashboard_disabled
```
To re-enable: `rm ~/.dashboard_disabled`.

## Architecture

### Data Flow

```
TelemetrySource (UDP / Mock)
    └── read() → TelemetryData (dataclass)  ← per-frame snapshot only
                    └── DashboardManager.update(data)
                            ├── SessionHistory.update(data)  ← always runs
                            └── ConfigDashboard / custom Dashboard
                                    └── Widget.render(surface)
                                            └── reads SessionHistory for cross-session state
```

### Core Layers

- **[src/core/telemetry_model.py](src/core/telemetry_model.py)** — `TelemetryData` dataclass; the single shared data contract between telemetry sources and dashboards. Add new fields here when extending. **This is a per-frame snapshot — do not store accumulated session state here.**
- **[src/core/app.py](src/core/app.py)** — Main Pygame loop: wires together a `TelemetrySource` and a `DashboardManager`, handles 2-second long-press exit, optional 180° display flip.
- **[src/core/dashboard_manager.py](src/core/dashboard_manager.py)** — Auto-selects the correct dashboard config based on `car_class` and `session_type` from telemetry. Supports touch swipe left/right to manually cycle through configs for the current car class.
- **[src/core/lap_tracker.py](src/core/lap_tracker.py)** — `LapTracker`; the single source of truth for lap-completion and rewind detection. Feed it `TelemetryData` snapshots, it returns `LapCompleted` / `Rewind` events. Used by both `SessionHistory` and `SessionLogger` (one instance each — they reset at different times). **Never reimplement lap/rewind detection elsewhere.**
- **[src/core/geometry.py](src/core/geometry.py)** — shared 2-D polyline geometry (`project_to_line`, `signed_offset`), factored out of the track recorder so it and the line tracker share one projection. `signed_offset` is positive to the *right* of travel (tangent rotated −90°); `sessionlog.lines` reconstructs the driven line with the same convention.
- **[src/core/line_tracker.py](src/core/line_tracker.py)** — `LineTracker`; records racing-line adherence during a driven session. Fed the same frames + `LapTracker` events as `SessionLogger` (it reacts to them, never re-detects laps), it buffers each frame's perpendicular offset from the class racing line and, on lap completion, resamples it onto the line's station grid → a per-lap **offset profile** the logger writes as a `P` row. Pure stdlib, unit-tested. **Any F1 session at a track with a recorded line for the driven class produces profiles** (all session types — race/practice are as worth reflecting on as a hotlap); `SessionLogger` arms it itself in `_open_session` via `trackmap.find_map` — never in record mode. `sessionlog.lines` derives all coaching from the `P` rows (see [session-log-format.md](docs/session-log-format.md)).
- **[src/core/resolve.py](src/core/resolve.py)** — Resolves dotted paths like `"telemetry.speed"` to actual attribute values; used by widget config.
- **[src/core/config_store.py](src/core/config_store.py)** — Persists user settings (theme, units, flip, show_cursor, share_logs, share_window_days, show_session_summary, enabled_games, show_record_button, show_sync_button, web_app_mode, etc.) to a local JSON file. `enabled_games` (settings GAMES tab) filters which games the menu shows — missing ids default to enabled; the menu grid adapts to the enabled count. `share_window_days()` reads the share window with migration from the retired `log_retention_days` key. `web_app_mode()` (COMPANION tab, `off`/`menu`/`always`, default `menu`) controls when the browser web companion is reachable — see the web-companion bullet below. `show_sync_button` (COMPANION tab, default off) gates the game-menu SYNC pill — the Pythonista-companion sharing toggle, hidden by default so the general public never sees it (mirrors `show_record_button`). **Settings tabs:** DISPLAY / UNITS always; GAMES / COMPANION / DATA on the game menu only. COMPANION holds the web-companion mode + pairing URL/QR and the Pythonista SYNC section (Show SYNC button, Share logs over Wi-Fi, share window); DATA is session-data management (REBUILD SESSION INDEX + Show RECORD button).
- **[src/core/session_summary.py](src/core/session_summary.py)** — End-of-session summary screen (stats, grades, Race Engineer Notes), shown when a session file closes, **when a race is classified** (the F1 final-classification packet is the true end of a race — the game keeps reporting the session while its results screen is up, so `App` calls `SessionLogger.finish()` on that edge to close and *seal* the file, then opens the summary and chains into the debrief exactly as a rotated-away session does; until the packet lands `DashboardManager` holds a full-screen "waiting for the final classification" screen — `_render_results_wait`, which also suppresses the pause-edge summary — rather than the old amber banner) **or on the game-pause rising edge** (hotlap/TT sessions never rotate, so pause is their only end-of-stint signal; the still-open file is parseable because every row is flushed). Gated by the `show_session_summary` setting (DISPLAY tab, default on). `build_summary()` (in the pygame-free `core/summary_data.py`, re-exported here so the offline web companion can build a summary under Pyodide) re-parses the CSV through `sessionlog` (never live state — keeps the Pi and companion numbers identical), indexes it into `logs/.sessions.db` and feeds `prior_best` into grading. Dismissed by tap or by `DriveAwayDetector` once the player is driving again; each new pause shows a fresh summary. **`DriveAwayDetector.update(speed, paused)` treats a paused game as stopped whatever the speed field says** — F1 freezes the last packet while its menu is open, so a session ended at speed keeps reporting that speed and the summary (plus any queued debrief) was dismissed half a second after appearing. The same screen doubles as the **mid-session pit card** ("SESSION SO FAR" caption): shown once per pit visit when stopped (<5 km/h) in the pits during practice/qualifying with laps banked (`App._maybe_show_pit_card`) — never in races, and the pause path owns menu-based garage returns.
- **[src/core/pre_session.py](src/core/pre_session.py)** — Pre-session "NEXT GOAL" card, shown on a **zero-lap** game-pause rising edge (hotlap/TT sessions start in the pause menu) or on a stationary zero-lap car; **races get it on the grid** (v0.111.0 — they never pause on the way there, so the pause-only rule meant the one session type a driver most wants a goal for never got one) gated on the car not having moved *at all* this session (`SessionHistory.top_speed`, exposed via `DashboardManager.session`) so a first-lap spin can't raise a modal over a live race, and dismissed on throttle (`App._launch_imminent`) so the card is gone *before* the lights rather than at them: grade step, prior best, provable sector gain and up to 3 data-backed missions from `sessionlog.goals.pre_session_goal()` over the records combo history. Hosted in the same modal slot as the summary (tap / drive-away dismisses); never shown without history or when the game has no track name (PC2/Forza). Gated by the same `show_session_summary` setting.
- **[src/core/debrief.py](src/core/debrief.py)** — Post-session driver debrief: 2–3 big-button questions **tuned to the session type** (always feeling; then the goal — the race-specific `goal_race` for races — when no focus was committed; then ≤1 reaction picked by `sessionlog.debrief.select_questions` from session facts, on a per-type ladder: races ask about contact/penalties/**flashbacks** (v0.111.0 — a *single* rewind counts in a race, where a lap session waits for two)/lost places/the start, quali about the theoretical gap or what cost the lap, hotlap/practice about the gap/rewinds/corner/invalids). **Both hosts re-plan after the feeling answer** via `revise_after_feeling` — the data ladder is chosen before the driver has said anything, so a FRUSTRATED driver gets `frustration` ("what was frustrating?") instead of being asked how they set their PB. Two hosts: the blocking flow after the exit-to-menu summary (`run_debrief_screen`), and `DebriefOverlay` in the App's modal slot when a **rotated-away** session's summary is tap-dismissed (in-game session switches — telemetry keeps flowing underneath; drive-away abandons, keeping given answers). **`frustration` and `rewind_cause` are multi-select** (v0.111.0, `"multi": True` / `debrief.is_multi`): both are asked precisely because more than one thing was going on, so their options toggle and a DONE bar commits them. Answers append to the closed CSV as `D` rows via `append_debrief()` — one row per answer, so a multi question simply repeats its id; the parser keeps `session["debrief"]` single-valued (existing consumers, including the companion, are written against a string) and adds `session["debrief_multi"]`, with `debrief.answers_for(session, qid)` as the accessor that works for both. Skippable; gated by `debrief_enabled` (DISPLAY tab, default on). The companion asks the same questions on AC/ACC import.
- **[src/core/session_notes.py](src/core/session_notes.py)** — Post-session driver metadata: the write side of the CSV's `X` and `N` rows (v0.113.0). Two things only the driver can say after the fact — **exclude from the calculations** (`X,excluded,1`) and a free-text **driver note** (`N,<written_at>,<text>`). Both are *appended* to the closed file, last-wins, exactly as `core/debrief.append_debrief` writes `D` rows, so editing a note never rewrites a file another process may be reading; note text is stored with newlines escaped so a row is always one physical line (the fast scanner in `parser._scan_typed` reads line-by-line). Reading lives in the shared `sessionlog.parser` (`session["excluded"]`, `session["driver_notes"]`), writing lives here on the Pi. **Excluded is not a soft delete**: the session keeps every lap, still lists, still grades itself, still writes a journal entry and still shares — it is only dropped from figures derived *across* sessions (`records.overall_best`/`prior_best`/`combo_history` filter it in SQL; `career.personal_records`, `achievements.evaluate`/`session_awards` and `profile_data.compute_form` skip it via `records.included`). The driver's note closes the journal entry and fills the AI brief's DRIVER SESSION REFLECTION section. Edited on the web companion's session page → `POST /app/session/<file>/notes` → the rows land in the CSV on the Pi and the index row refreshes.
- **[src/core/history_browser.py](src/core/history_browser.py)** — Session history browser (HISTORY button on the game menu): touch-scrollable list of `logs/` sessions from the records index with game filter chips (defaults to the most recently driven game), detail view with lap table (companion flag colours), standings, ACHIEVEMENTS earned, the driver's own DRIVER NOTES and an EXCLUDED marker (list row + detail header) when the session carries them (see `core/session_notes.py`), full Race Engineer Notes (contact / track-limits notes carry a row of **corner mini-map thumbnails** via `core/track_thumb.py` + `trackmap.crop_geometry`) and a two-tap DELETE that moves the CSV to `logs/.trash/`. `ScrollPane` is the reusable drag-to-scroll/tap-detection helper; `_ellipsize` truncates long titles to their column. **Offscreen surfaces must be created with `depth=24`** — default 32-bit offscreen surfaces carry garbage alpha that corrupts blits and PNG saves.
- **[src/core/trophies_browser.py](src/core/trophies_browser.py)** — Badge gallery (TROPHIES button on the game menu): every `sessionlog.achievements` badge grouped by category, tier-coloured medal rings (no emoji on the Pi). Tapping **any** badge — earned or not — opens a detail card: what the trophy is, how to earn it (with `achievements.tier_goals()` for repeatable badges), current standing, and the full list of sessions that count towards it (newest first, each tappable to open the history browser's detail view). Unearned badges open a how-to card, so the gallery doubles as a goals board.
- **[src/core/profile_browser.py](src/core/profile_browser.py)** — Driver profile (the **DRIVER PROFILE** hero card on the game-menu home, which taps through to this deep screen): the Pi's mirror of the companion's driver-profile hub. Overall recent-form grade + trend (`sessionlog.career.recent_form`), a per-game breakdown, career session/trophy counts, and a **Personal Records** grid — the "chase statistics" (`sessionlog.career.personal_records`): longest clean streak, best consistency, largest PB gain, most-driven track, favourite car, total distance. Reads the same records index as the trophies/history browsers, so all three agree. No arrow glyphs in the Pi UI font — trend is a word + a hand-drawn triangle. The summary maths live in the pygame-free `core/profile_data.py` (`compute_form` / `count_trophies` / `compute_records` / `record_tiles`, re-exported here) so the menu's home card — and the offline web companion under Pyodide — derive identical numbers.
- **Log lifecycle:** session CSVs in `logs/` are never deleted by age — they are the history/records database. Zero-lap sessions are deleted at close (noise); user deletes go to `logs/.trash/` (pruned after 30 days by `cleanup_trash`). The COMPANION tab's share window (1/7/30 days/ALL) only limits what the Share Logs API lists; the DATA tab's REBUILD SESSION INDEX re-scans `logs/` into `.sessions.db`. **The API is authenticated and read/write (v0.7.0):** every endpoint requires the PAIRING CODE (COMPANION tab; `config_store.api_token`, fail-closed) as a Bearer token, and `PUT /<filename>.csv` accepts companion uploads (ACC imports) — validated, marked synced, indexed on next scan. **The same server also syncs track maps (v0.19.0):** `GET /tracks/index.json` (lists `car_classes` per track), `GET /tracks/<file>.json`, and `PUT /tracks/<file>.json` (validated as a track map — accepts `lines`; 1 MB cap) over `tracks_dir`, set via `LogServer.set_tracks_dir`. Spec: [docs/session-log-format.md](docs/session-log-format.md), track maps: [docs/track-format.md](docs/track-format.md).
- **[src/core/web_app.py](src/core/web_app.py)** — **Web companion (v0.63.0):** a mobile browser mirror of the Pythonista companion, served under `/app` on the log server. Pure-stdlib server-rendered HTML (f-string templates, theme-matched to the apps in light + dark, near-zero JS); `core/log_server.py` owns the HTTP plumbing and delegates rendering here. It is a **third renderer over the same engine** — the home page reuses `core/profile_data.py`'s `compute_form`/`compute_records`/`record_tiles` (pygame-free, re-exported by `profile_browser`) and detail reuses `core/summary_data.build_summary` (re-exported by `session_summary`) + `parser`, so web app, Pi summary and companion show identical figures. Styled end-to-end on the **shfonic design system** (`APP_CSS`, v0.67.0): **IBM Plex Mono** everywhere (base64-embedded via `core/web_fonts.py` so the served CSS is offline-safe — no Google-Fonts `@import`, regenerate with `tools/build_web_fonts.py`), the **oklch** palette (accent amber, `--purple` = best-lap, `--magenta` = session-best), **flush/border-led** — no card boxes; sections and rows are edge-to-edge separated by hairlines (`.sec`/`.flush`), sharp 4–8 px radii, **outlined** session-type + filter chips, no shadows — matching the Claude-Design prototype in `ideas/` and the Pythonista app in light + dark. Race Engineer Notes are plain paragraphs (no `//`) each followed by **corner mini-map thumbnails** (`_corner_thumb_svg` over `trackmap.crop_geometry`, kind-coloured, blue rim for rewound), like the Pi/companion. The **combo leaf** leads with a prominent track title and its session rows drop the track name (date + grade + best + laps). A per-session **driver-notes editor** (free-text reflection + an *exclude from calculations* switch, `POST /app/session/<file>/notes` → `core/session_notes.save` writes the `N`/`X` rows into the CSV on the Pi and re-indexes it — the web app is served *by* the Pi, so applying and syncing back are the same act) sits under the Race Engineer Notes. A per-session **Share** screen (`/app/session/<file>/share`) shows the brief in a selectable textarea + a copy button that works over plain HTTP (`execCommand` fallback — the clipboard/Web-Share APIs need a secure context the LAN address lacks). Pages (companion-fidelity — per-row grade+score, condensed mono titles): `/app` (driver profile), `/app/sessions` (list + game filter chips), `/app/browse` (records-style **drill-down** Game → Class → Track → Session type → sessions, mirroring the companion `stats.py`), `/app/session/<file>` (grade·pace·trend + race position-change header, lap table with **tyre chips + per-lap delta + flag-coloured sectors**, an adaptive **position-by-lap** (races) / **lap-time-progress** (lap sessions) inline-SVG chart, the **circuit minimap** for any session at a mapped track — the driven-line-vs-racing-line via `lines.player_line_geometry` when a lap profile exists, else the racing line + `map_events` incident markers — standings, Race Engineer Notes), and `/app/session/<file>/lines` (the full zoomable **session line viewer** — the **vendored `src/core/session_viewer.html`** from the ShfonicDashTracks repo, served with `lines.session_line_export` baked in via `window.VIEWER_DATA`; keep it in sync with that repo's canonical copy). **SVG note:** emit self-closing SVG tags as `<tag ...></tag>` or with a space before `/>` and quote every attribute — an unquoted value like `opacity=0.7/>` swallows the self-close in the HTML parser and drops all following elements. **Auth:** browsers can't send the Bearer header on a navigation, so `?key=<token>` is validated once, sets an `HttpOnly` session cookie (HMAC of the token via `session_cookie()`), then 302-redirects to strip the key from the URL; later navigation authorises off the cookie (`cookie_valid()`). The JSON/CSV API stays Bearer-only — the cookie never opens it. **Lifetime** (`config_store.web_app_mode`): `off` disables `/app` (`LogServer.set_web_enabled(False)`); `menu` serves only while the menu/settings are open (the Share-Logs lifetime — never during 60fps gameplay); `always` keeps the server up mid-session for powerful Pis (`App._ensure_always_web_server`, and settings-close leaves it running). **Companion-fidelity page set (v0.65.0):** the home is the **driver hub** (avatar + OVERALL grade + stat-tile grid + RECENT + Journal/Trophies/Tracks buttons); `/app/driver` is an **editable** profile (name/experience/discipline/goal/helmet → cookie-authed `POST /app/driver/save` → `config_store.set_profile`); the **avatar reuses the Pi's own helmet mask PNGs** (`helmet.png`/`helmet_visor.png`/`helmet_trim.png`, served at `/app/img/…`) composited in-browser via CSS masks + tints — never a reinvented avatar; the Sessions screen has **SESSIONS / GAMES / FAVOURITES** sub-tabs (the GAMES drill-down **leaf** leads with the full **DRIVER PROFILE repeatability panel** — `grading.driver_profile()` over `records.combo_history()`, the browser mirror of the companion `stats.ProfileHeader`: PB, avg best, sessions, consistency stars, typical clean pace, pace trend, fast-lap repeatability %, profile confidence — then a progress chart with the clean-lap spread band, and session rows with only the fastest in magenta); plus `/app/trophies` (achievements gallery — every badge taps to **`/app/trophy/<id>`**: medal + earned status/tier, **HOW TO EARN** with `achievements.tier_goals()`, and every contributing session, each tappable; unearned badges show the how-to), `/app/journal` (`sessionlog.journal`), `/app/settings` (light/dark/size, per-browser via localStorage), `/app/tracks` + the vendored **`core/track_viewer.html`** map editor (Back bar + **Save to Pi** via `POST /app/track/<file>/save`), a per-session **Share** brief (Web Share/clipboard) and a **new-session banner** polling `/app/status.json`. **No companion Python is copied — every page renders over the shared `sessionlog` package (canonical here); the two vendored HTML editors come from ShfonicDashTracks (their canonical home).** **QR onboarding** has two entry points: a **COMPANION pill** on the game-menu home (`GameMenu._qr_rect`/`_draw_qr_pill`/`_show_companion_qr`, next to the opt-in SYNC pill, shown when `web_app_mode != "off"`), and the COMPANION tab's server-URL line — both tap to a full-screen scannable QR (`core/qr.py` vendored pure-stdlib encoder — no third-party dep, verified via the Thonky RS vector + OpenCV decode — rendered to a surface by `core/qr_render.py`). As of v0.92.0 the QR encodes the **device-pairing setup-wizard URL** `config_store.setup_url()` = `http://<pwa_host>:8765/setup?token=<one-time>` (`_show_qr_modal`, wrapped by `LogServer.start_setup`/`end_setup` so the token + cert download are live only while the QR is shown). The wizard walks a new device through trusting the CA (gated download), opening the HTTPS app (`config_store.pwa_url()` = `https://<pwa_host>:8766/pwa/?key=<token>`) and Add to Home Screen. `pwa_host` defaults to the Pi's own `<hostname>.local` (matching `tools/gen_cert.py`) and is overridable via a `pwa_host` config key. Adding devices on separate occasions is fine — all trust the same long-lived CA; only deleting `certs/` (new CA) forces a re-trust. **Never a `sessionlog/` change — the web companion is Pi-only, not vendored to the companion.** **Home-screen install (v0.72.0):** `render_shell` advertises an `apple-touch-icon` + a Web App Manifest (`/app/manifest.webmanifest`, `APP_MANIFEST` — `display: standalone`, `short_name` "Shfonic Dash") + `apple-mobile-web-app-title`, so "Add to Home Screen" installs a named, iconed, standalone app (iOS reads the apple-touch-icon/title, Android reads the manifest). The icon is `app-icon.png` (the amber-triangle **A** from the DASH wordmark, cropped from `logo-dark.png`). The manifest and `/app/img/app-icon.png` are served **outside the cookie gate** (the browser fetches a manifest without credentials) — both non-sensitive brand assets. Works over plain HTTP. **Offline PWA (v0.76.0) — served entirely by the Pi, no internet:** `build_pwa.py` packages this *same* engine to run in the browser under **Pyodide** (self-hosted via `tools/vendor_pyodide.py`, no CDN) — an installable, fully offline app (source in `pwa/`, built to `pwa/dist/`) that renders every page with these same `render_*` functions via the `core/webapp_pwa.py` router (mirrors `_serve_app`, no JS reimplementation). The Pi serves it: `log_server` serves `/pwa/*` (public static) on the HTTP `:8765` and on a **second HTTPS server `:8766`** (self-signed cert from `tools/gen_cert.py`, wired by `main.py._configure_pwa`) — iOS needs HTTPS for a service worker; you trust the Pi's CA on the phone once, downloaded through the **gated `/setup` wizard** (`LogServer.start_setup`/`_serve_setup` + `web_app.render_setup_wizard`) — a one-time token, reachable only while the pairing QR is shown on the Pi; the old standing `/pwa/cert.pem` public download was removed (v0.92.0). App + data API are then same-origin, so **Sync** auto-pulls new sessions/tracks from the Bearer API (token from `?key=`), alongside file-picker + OS share-target import → OPFS. Renderers were made pygame-free for this (pure maths in `core/profile_data.py` + `core/summary_data.py`; fonts base64-embedded in `core/web_fonts.py`). Setup: [COMPANIONSETUP.md](COMPANIONSETUP.md); design: ROADMAP **Phase 12** + [pwa/README.md](pwa/README.md). Routes/auth spec: [docs/session-log-format.md](docs/session-log-format.md).
- **[src/core/app_logging.py](src/core/app_logging.py)** — Logging setup: console + size-capped rotating file (`logs/dashboard.log`, 1 MB × 3 files max — can never fill the Pi's SD card). Use `logging.getLogger(...)`, never `print()`; `--debug` raises the level to DEBUG.

### Shared sessionlog Library (`src/sessionlog/`)

The session-log analysis layer shared with the Pythonista companion app: `parser` (CSV → session dict, lap/sector flags, `scan_session`), `pace` (pace facts + Race Engineer Notes — `race_engineer_notes()` takes an optional `track_map` to place contact incidents and track-limits warnings against labelled track sections, e.g. "at Turn 3, before the apex"; without one it reads exactly as before. `race_engineer_notes_detailed()` returns the same notes as `{text, locations:[{label, distance, kind, rewound}]}` so a renderer can draw a corner thumbnail per located note — `kind` (track_limit / contact / major, classified evidence-only from collision events + penalty infringements) is the marker fill, and `rewound` adds a blue rim so a contact and its flashback show on one marker), `trackmap` (`find_map(game, track)` loads the matching track JSON — call `trackmap.set_tracks_dir(...)` before use, same pattern as `records.set_cache_dir`; `describe_location()` / `locate_section()` do the distance → section lookup, prioritising corner/chicane > complex > straight/drs > other, and when nothing covers the point `bracket_corners()` names the corners it sits between ("between Village and The Loop"); `crop_geometry(track_map, distance)` returns the edge-slice + marker + fit box a renderer needs for a zoomed corner thumbnail — pure data, drawn per-app; `resolve_line(track_map, game, car_class)` picks a class's own racing-line profile, falling back to a sibling's line only for shared-line games when the class has no profile yet), `grading` (session grades), `goals` (pre-session "NEXT GOAL" + data-backed missions, **session-type-specific** — races get craft/position missions, lap sessions get the lap-time set), `focus` (the one headline the driver commits to pre-session; the chip set varies by session type — pace-led for hotlap/quali, consistency-led for practice, and a race-native CLEAN RACE / POSITIONS / RACE PACE / MANAGE set for races), `progression` (within-session progression read — reads the session as an ordered story rather than one flat aggregate: `progression_facts()` = early-vs-late clean rate, first clean lap, pace trend over representative clean laps, per-sector spread; `progression_notes()` = the evidence-only Race Engineer Notes those support — % clean + longest consecutive clean run, the within-session clean-up trend, the pace trend, and which sector is leaking time; skipped for races/short sessions, folded into `pace.race_engineer_notes_detailed`), `objectives` (tracked objectives — the closed-loop follow-up to the pre-session missions: each data-backed goal is written to the CSV as an `O` row when the NEXT GOAL card is shown, then `evaluate_all()` scores it against the finished session — met / missed / still-open. Types: `clean_streak`, `no_flashbacks`, `beat_time`, `convert_sectors`, `tighten_spread`, `corner_limits`, `corner_line` (line deviation at a corner — F1 mapped tracks via `lines.corner_deviations`/`line_hotspot`), `reduce_assists`, plus race-only `finish_clean` (no contacts/penalties) and `gain_positions` (finish no worse than the grid slot). `goals.objectives_for()` extracts them from the missions; the summary/history browser show the outcomes), `debrief` (post-session question bank + adaptive selection + share-text lines; `select_questions()` is only the *plan* — the reaction is picked from data before the driver has said anything, so a UI must pass the feeling answer through `revise_after_feeling()`, which swaps that reaction for `frustration` when the driver says they're frustrated), `share` (**canonical** coaching AI brief — `format_for_ai(session, *, profile, track_map, journal_entry)`, the pure-stdlib home of the companion's old `dashboard._format_for_ai`; role framing + full session debrief. Both apps supply the app-specific context as kwargs; every richer section is read from the session dict with `.get` guards so a raw parsed session degrades gracefully. The web companion Share screen renders it; the Pythonista `dashboard._format_for_ai` will call it on its next pass), `profile` (**canonical** driver-identity vocabulary — the Experience / Discipline / Goal `(value, label)` option lists + `experience_label()`/`discipline_label()`/`goal_label()`; both apps read these so synced profile values agree, and the companion's `driver.py` re-exports them), `journal` (story-driven diary entries; one badge per entry woven in via `awards`), `achievements` (career badges computed from the archive — `evaluate()` for the trophy gallery, `session_awards()` for "what did this session earn"; the CSVs are the save file, so both apps derive the same collection and history is retroactive), `records` (SQLite index over a CSV directory — call `records.set_cache_dir(...)` before use on the Pi; default is the companion's layout; carries `distance_m` per session, F1-only for now via `parser.F1_TRACK_LENGTHS_M`, plus the session's conditions (`weather`/`air_temp`/`track_temp`) and the driver's own `excluded`/`has_notes` flags as of schema 16. **Every query that derives a figure across sessions filters `excluded = 0`** — `overall_best`, `prior_best`, `combo_history`; `all_sessions()` deliberately returns everything and consumers that aggregate run it through `records.included()`), `circuits` (circuit reference data keyed by the bare telemetry track name — `display_name(game, track)` = the real circuit name ("Albert Park Circuit"), `location(game, track)` = "Melbourne, Australia" for "where we raced", both falling back safely for unknown/non-F1 tracks; also the single source of `parser.F1_TRACK_LENGTHS_M` and the session dict's `track_name`/`track_location`. F1 only for now), `career` (driver-profile aggregates over the index rows: `recent_form()` = windowed overall grade + trend + per-game; `personal_records()` = the six "chase statistics" — longest clean streak, best consistency, largest PB gain, most-driven track, favourite car, total distance — shown identically on the Pi PROFILE screen and the companion Driver Profile), `lines` (racing-line adherence from the `P`-row offset profiles: `lap_adherence` / `session_line_facts` — corner-zone deviation, weighting corners only so straights don't count against you — drive the `on_the_line` achievement and the off-line Race Engineer Notes; `player_line_geometry(track_map, offsets)` returns the racing + reconstructed-driven polylines for the player-vs-racing mini-map, pure data drawn per-app like `crop_geometry`; `session_line_export(session, track_map)` packages a whole session (track map + every profiled lap's offsets, sector times and best-lap id, plus `map_events()` — track-limits/contact/flashback markers by lap distance) for the zoomable **session line viewer** — `session_viewer.html` in the ShfonicDashTracks repo, which the companion opens with the data baked in via `SHFONIC.load()` and reconstructs each driven line in JS with the same maths. `_lap_invalid()` reads validity from either the typed parser's `valid` field or the flat parser's `invalid`).

- **This repo is the canonical home.** `sync_shared.py` (repo root) owns the one remaining vendored copy: after changing `src/sessionlog/debrief.py` or `docs/session-log-format.md`, run `python3 sync_shared.py`. `--check` reports drift without writing.
  - **ShfonicDashCapture** — deliberately *not* the whole package: it vendors `sessionlog/debrief.py` alone (flattened to `debrief.py`, because it must ask the Dash's questions with the Dash's ids) plus `docs/session-log-format.md` as the spec its tests read. It has its own drift test, but that only runs when someone runs *that* app's suite, so `CAPTURE_FILES` puts both files under `--check` here too. A missing folder is silence, not a failure. **Sync it as a matter of course** — it breaks if it drifts.
  - **ShfonicDashCompanion (Pythonista) is RETIRED** (2026-08-24) and `sync_shared.py` no longer writes to it. The Pi-served web companion + offline PWA replaced it, and they render from `core/web_app.py` directly rather than from a vendored package. `git log` has the removed sync code.
  - **The ShfonicDash public mirror** (`src/` copied wholesale) is a release step, not a build step — **only when the maintainer asks**.
  - Anything the capture app must do *with* a shared change is still its own work — vendoring `debrief.py` gives it the `frustration` question, but asking it needs the app's own `revise_after_feeling` call.
- **Pure standard library only** — no pygame, no Pythonista modules — and no Python 3.11+ syntax (floor is the companion's 3.10).
- The package's tests live in `tests/` alongside the rest (`test_parser.py`, `test_pace.py`, `test_grading.py`, …) and run here; the sample-session fixture lives in `tests/fixtures/`. They no longer travel anywhere — the companion that used to run them is retired.
- Optional `src/grading.json` (gitignored) tunes grading locally; the format spec consumed by this package is `docs/session-log-format.md`.

### Session History (`src/core/session_history.py`)

`SessionHistory` is the home for any data that must survive a dashboard switch (e.g. user swipes from practice to qualifying mid-session and back).

**Why it exists:** `TelemetryData` is a per-frame snapshot and is not suitable for accumulated state. Widgets that stored their own history (e.g. `LapListWidget`) lost it when the active dashboard changed, because `widget.update()` is only called while that dashboard is visible.

**Public state:**

```python
class SessionHistory:
    laps: list[dict]         # {num, time, invalid, s1_t, s2_t, s3_t} — all completed laps, newest first
    best_lap: float          # player personal best this session
    participants: list[dict] # {position, name, best_lap} — live qualifying leaderboard
    session_type: str
    car_class: str

    def update(self, data: TelemetryData) -> None: ...
    def reset(self) -> None: ...
```

**Ownership:** `DashboardManager` creates and owns one `SessionHistory`. It calls `session.update(data)` on every tick **before** updating the active dashboard, and calls `session.reset()` whenever `car_class` or `session_type` changes.

**Widget opt-in:** The `Widget` base class has a `set_session(session)` no-op method. `ConfigDashboard` calls it on each widget after instantiation, and `DashboardManager` calls it on each dashboard when loaded. Widgets that need session data (e.g. `LapListWidget`, `QualifyingTableWidget`) override it, store the reference, and read from it in `draw()` instead of maintaining their own state.

**Scope of `SessionHistory`:** It should store everything that is:
- accumulated over time within a single session (lap list, stint data, position history), or
- needed by multiple dashboards simultaneously (qualifying leaderboard).

It should **not** duplicate data that is already live in `TelemetryData` (speed, RPM, current lap time, etc.) — widgets read those directly from the telemetry snapshot as they do today.

### Track Recorder (`src/core/track_recorder.py`, `src/dashboard/track_recorder_dashboard.py`)

A driver-controlled mode that builds a reusable circuit map by driving the track. Armed from the **RECORD** pill on the **SELECT GAME picker** (`GameMenu._pick_game` → `GameMenu._record_armed` → `record_track` in the selection kwargs → `App(record_track=True)`); currently exercised with **F1 25/26** (the only source that populates world position — needs the Motion packet). **The RECORD pill is hidden by default** (v0.24.0) and shown only when *Show RECORD button* is enabled in SETTINGS → DATA (`show_record_button` in config.json); arming resets each time the picker is opened. (Before v0.52.0 the pill lived on the flat game-menu; the home screen is now the last-game + driver-profile card layout and the grid moved to the picker.)

- **`TrackRecorder`** is a pure-stdlib, unit-tested state machine fed `TelemetryData`. Phases: **left edge → right edge → racing line** (several attempts, median-averaged onto a common distance-station grid) → optional **pit lane**. Each phase is **armed by the driver** (`arm()` — the START button): the driver positions, presses START, and recording begins at the next start/finish crossing (so you can record from the first flying lap, and the idle-until-START gap is the repositioning lap between phases). Each lap is reviewed (`accept()` / `redo()`). **S/F crossing is detected from the raw lap-number tick** (works from lap 1, unlike `LapTracker.LapCompleted` which needs a prior completed lap); **rewind/flashback detection stays with `LapTracker`** (never re-implemented) — a mid-lap rewind discards the lap and re-arms. The S/F line and **sector-boundary positions** (not times — for later sector colourising) are captured automatically from lap tickover and the live `sector` field. Pit frames (`in_pits`) are excluded from the track edges; the optional pit-lane pass instead captures the full driven trip — **entry road → pit lane → exit road** — not just the `in_pits`-flagged middle (which alone leaves the saved lane floating ~20–90 m off the circuit at both ends). It **buffers the on-track approach** (`_buffer_approach`/`_lead_in`) and **keeps capturing the exit** until the car rejoins the line (`_pit_exiting`), capped at `_PIT_LEAD_MAX_M`. "On the track" is the **perpendicular distance to the nearest racing-line segment** (`_project_to_line`, not vertex distance — the line's ~15 m vertex spacing means a car dead on the line is still ~7 m from any vertex) within a tight `_PIT_MERGE_M` (3 m) band, so the slip-road is followed all the way down to its actual merge with the line rather than stopping while still running parallel a few metres out. The **exit** merge is additionally gated on the **pit limiter being off** (`data.pit_limiter`): where the exit road runs *under* the circuit (Abu Dhabi's pit lane crosses beneath the main straight) the 2-D point sits on the racing line even though the car is still in the pit lane below, so proximity alone would cut the capture off at the crossover — the limiter is the true "still in the lane" signal, so the driver is asked to hold it (pit assist off) until they reach the track. Sources without a limiter report it `False`, keeping the old proximity-only behaviour. `_finish_pit` then **excises the garage box** (`_excise_box`: points within `_PIT_BOX_RADIUS` of the slowest in-pit point — the box — are dropped and bridged straight, only when a genuine stop under `_PIT_BOX_SPEED` happened), **speed-gates the box stop** (frames below `_PIT_MIN_SPEED` ≈ 8 km/h dropped), **removes any doubling-back spur** (`_drop_reversals`, turns sharper than `_PIT_SPUR_ANGLE` = 135°), and **pulls each end-tip onto the racing line** (`_snap_end`: the tip's position is replaced by its perpendicular foot — since the capture already converged onto the line, this closes the small discretisation gap as a shallow merge, not a perpendicular stub) when the residual gap is under `_PIT_SNAP_MAX_M` (8 m; a larger gap means the slip-road was never driven, e.g. a garage start, and is left rather than yanked across). The pass only starts capturing on a **genuine pit entry that follows an on-track stretch** (`_pit_seen_track`): arming while parked in the box (already `in_pits`) would otherwise grab only the box→exit half, so it waits until the driver has left the pits once (`pit_arming_in_box` drives the "leave the pits first" hint). A debug overlay (`pos_valid`, raw x/z/y, heading, dist, sector, speed…) aids verifying the position feed. Saves `tracks/<game>_<track>.json` (`TrackMap`, `FORMAT_VERSION`).
- **Per-class racing lines (`FORMAT_VERSION` 1).** The circuit geometry (edges, pit, S/F, sectors, `sections`) is **shared across car classes**; the racing line **and its gears** are per class, held in a `lines` map keyed by `car_class` (`{racing_line, racing_attempts, gears, notes}`) — one profile per class. The recorder edits only the **current live class** (`_car_class`) — `load_existing` stashes every class's entry in `_loaded_lines` and `build_map` writes them all back, so re-driving one class (or adding a new one at an already-mapped track — you keep the edges/pit/sections and just record its line) never disturbs another. **F1 classes share the same line but not the same gears** (2026 super-clipping uses different corner gears than 2025 / F2), so each F1 class (`formula1`, `formula1_2026`, `f2`) is its own profile with the line copied and gears filled per class. `sessionlog.trackmap.resolve_line(game, car_class)` returns the class's own entry; only when a class has no profile yet does it fall back to a sibling's line (shared-line games in `_SHARED_LINE_GAMES` — geometry only, never another class's gears). PC2/GT7/Forza keep true per-class lines and get no fallback. **Gears are never recorded** (you drive slower to hold the line, so live gear is wrong) — the `gears` slot stays `null` until filled via the map utility. `notes` exists track-level (`TrackMap.notes`) and per class. A track-level **`orientation`** (degrees, default 0) is a **cosmetic** display rotation: every top-down map view (Pi thumbnails/history maps, web-companion minimaps, both HTML viewers) applies the same `sessionlog.trackmap.rotate_xz(points, orientation)` (the HTML viewers as an SVG `rotate()` on the scene group) so a circuit can be turned to a more legible framing without touching the recorded world coordinates — arc-length distances, `sections` lookups and gears are unaffected. The recorder never sets it (not a driven quantity) and carries it through re-drives; the map utility's **Map orientation** control edits it. `sections` gains a **`complex`** type that groups a named corner sequence (e.g. Maggots/Becketts/Chapel) via a `members` list of turn ids. The **map utility** (`track_viewer.html`) switches the displayed line by class, edits notes and orientation, and creates complexes — it now lives in the separate **ShfonicDashTracks** repo (the community track-map database) alongside the track files it edits, not in this repo. (The earlier single-line layout never shipped — there is no legacy format to migrate.) Schema: [docs/track-format.md](docs/track-format.md).
- **Editing a saved map (v0.19.0).** `load_existing(TrackMap)` jumps straight to the DONE screen; `redrive(phase)` re-drives a single line (`_single_phase` → `accept()` returns to DONE, other lines untouched); `redrive_pit()` adds/replaces the pit lane; `discard_all()` wipes it for a fresh recording. Labelled corner/straight **`sections`** live inside the track JSON (populated by the viewer/companion) and are carried through edits untouched.
- **`TrackRecorderDashboard`** stands in for `DashboardManager` while recording — a full-screen auto-fit top-down trace with the phase buttons. It holds no capture logic; it renders the recorder's exposed state. On entry, if a saved map exists for the detected game+track it offers an **EDIT / RE-RECORD** prompt; the completion screen is a 3×2 edit grid (re-drive a line, add/replace pit, discard, save). **It must answer the *whole* surface the App loop reads off the manager** — `update`/`render`/`handle_event`/`reset_touch`/`set_session` plus the `session` and `results_state` properties — because the loop reads them unconditionally; `tests/test_track_recorder_dashboard.py` scans `core/app.py` for every `manager.<attr>` and asserts the stand-in has it, so a new manager attribute fails the suite instead of crashing record mode on its first frame (as `results_state` did in v0.112.4).
- **It is never a driven session.** `App` forces `session_logger = None` in record mode, so no CSV, history entry, PB, achievement, pit card or debrief is ever produced. Recording and driving are fully separate paths.
- World position lives in `TelemetryData` as `pos_x`/`pos_y` (elevation)/`pos_z`/`heading`/`pos_valid`, in a common convention (X/Z horizontal, Y up) so map code stays game-agnostic. The mock source emits a synthetic circuit (`_track_point` in [mock.py](src/telemetry/mock.py)) so the recorder is fully testable on the Mac.

### Telemetry Sources (`src/telemetry/`)

All sources extend `TelemetrySource` (abstract: `connect()`, `read() → TelemetryData`, `disconnect()`).

- **[f1_2025.py](src/telemetry/f1_2025.py)** — Listens on UDP port 20777. Parses EA/Codemasters F1 packet format (2024/2025/2026 layouts). Sets `car_class` to `formula1` or `formula1_2026` (2026 Season Pack DLC), `f2`, etc. The **Motion packet (id 0)** populates the player's world position (`pos_x/pos_y/pos_z`) and `heading` (`_parse_motion`), consumed by the track recorder; g-force will come from the same packet.
- **[pcars2.py](src/telemetry/pcars2.py)** — Listens on UDP port 5606. Parses three PCARS2 packet types: `eCarPhysics`, `eTimings`, `eRaceDefinition`, `eGameState`, `eParticipantVehicleNames`. Car class is detected from the vehicle name string in `eParticipantVehicleNames` via `_CLASS_MAP` (substring match, lower-cased). Default class is `pcars2`; current mappings send `"formula rookie"` and `"kart"` to `lcd` (the LCD-style dashboard).
- **[fh6.py](src/telemetry/fh6.py)** — Listens on UDP port 5301. Identifies specific cars by `CarOrdinal` via `_KNOWN_CARS` dict (e.g. `1270 → delorean`). Falls back to Forza class letter (D/C/B/A/S1/S2/X) as `car_class`.
- **[fm.py](src/telemetry/fm.py)** — Forza Motorsport. Same 324-byte packet layout as FH6 but without the FH6-specific fields.
- **[gt7.py](src/telemetry/gt7.py)** — Gran Turismo 7 (**BETA — untested against a real console**; built from the community-documented layout, needs a `--record` capture from a GT7 owner to verify). Not a passive listener like the other sources: it sends heartbeat packets to the console on UDP 33739 (broadcast auto-discovery by default; fixed IP via `--gt7-ip` or the `"gt7_ip"` config key) and receives Salsa20-encrypted 296-byte packets on 33740. Sets `car_class` to `gt7`. Current-lap time is estimated from the 60 Hz packet counter; no sector times, participants, gaps or track name in the packet.
- **[salsa20.py](src/telemetry/salsa20.py)** — Pure stdlib Salsa20/20 stream cipher used by the GT7 source (no third-party crypto dependency); verified against a pycryptodome-generated known-answer vector in `tests/test_gt7.py`. Generates only the keystream blocks a caller needs (GT7 decrypts 3 of 5 per frame, full packet once a second for the car code).
- **[mock.py](src/telemetry/mock.py)** — Simulates realistic driving; oscillates speed/RPM/throttle/brake and briefly shows `"N"` during gear changes. Presets: `gt3`, `gt4`, `f1`, `f2`, `f1_26`, `formula_rookie`, `pcars2`, `fm`, `fh6`, `gt7`.
- **[threaded_source.py](src/telemetry/threaded_source.py)** — `TelemetryThread` binds a UDP socket and fires a callback per packet in a daemon thread.
- **[capture.py](src/telemetry/capture.py)** — `PacketRecorder` / `CaptureReplayer` for `--record` / `--replay`; raw UDP packet capture with timestamps (`.srtc` files in `logs/captures/`).
- **[lap_delta.py](src/telemetry/lap_delta.py)** — `LapDeltaTracker`; game-agnostic live-delta engine (lap profile recording + reference interpolation). Parsers own *when* to call its hooks; the tracker owns the profile/reference lifecycle. Reuse it when adding live delta to PC2/Forza — do not copy the logic.

### Dashboards (`src/dashboard/`)

All dashboards extend `Dashboard` (abstract: `update(data)`, `render(surface)`, `handle_event(event)`).

#### Config-Driven Dashboards (preferred)

Most dashboards are pure JSON files in `src/dashboard/configs/`. No Python code is needed to create a new layout — just write a JSON file:

```json
{
    "name": "GT3 Race",
    "background": [12, 13, 16],
    "widgets": [
        { "type": "ShiftLightsWidget", "x": 0, "y": 0, "width": 800, "height": 32 },
        { "type": "GearWidget",        "x": 0, "y": 112, "width": 210, "height": 190 },
        { "type": "SpeedWidget",       "x": 570, "y": 112, "width": 230, "height": 100, "unit": "km/h" }
    ]
}
```

`type`, `x`, `y`, `width`, `height` are reserved; any additional keys are forwarded as kwargs to the widget constructor.

#### Dashboard Skins (`src/dashboard/widgets/skins.py`)

A config's optional top-level `"skin"` key gives it a **car identity** — palette, typography and panel shape — instead of the driver's global theme:

```json
{ "name": "Classic", "skin": "chrome", "widgets": [ … ] }
```

A theme ([themes.py](src/dashboard/widgets/themes.py)) is the *driver's* preference and applies everywhere; a skin belongs to *one dashboard* and expresses what kind of car it is, so **a skinned config opts out of the theme for its own render** while unskinned configs follow it exactly as before. Shipped skins: `road` (Forza Horizon — cool blue on near-black; note it **rebinds `GREEN` to cyan**, because the accent names are roles rather than hues and "throttle" is the role `GREEN` plays), `chrome` (classic road car — ivory dials, chrome bezels, serif numerals), `bosch` (GT/endurance — black, warm white and amber, square corners), `neon` (JDM/tuner — sunken wells, 14-segment numerals, cyan/magenta), `minimal` (hypercar/EV — frameless, near-empty), `rally` (gravel-olive with safety orange, thick borders and square corners — chosen for daylight, dust and vibration rather than mood), `hero` (the reference-mockup look — true black behind softly rounded, barely-there panels so clusters float rather than sit in a grid of boxes).

How it works, and the three rules that follow from it:

- Every widget already reads `design_system.ATTR` at draw time and only one dashboard renders per frame, so `ConfigDashboard.render` **pushes the skin's palette over those globals and restores them immediately after** (`skins.applied()`). No widget knows skins exist, and anything drawn later in the frame — settings, summary, debrief — still sees the driver's theme.
- **Fonts are the exception**: widgets build theirs in their constructors, so the *family* is set before the widgets are instantiated (`fonts.set_family`) and reset afterwards. Families live in [fonts.py](src/dashboard/widgets/fonts.py) (`default` / `classic` / `segment`); the cache is keyed by `(family, role, size)`. The `segment` family renders through a substituting Font — DSEG has no U+2212, so an unsubstituted negative delta is a tofu box.
- **A skin must declare the full surface + text set**, never a partial one. A skin setting only `PANEL` would inherit `TEXT` from whatever theme is active, and the light theme's near-black text on a dark skin panel is unreadable. `themes.py` carries the same rule for the same reason. Panel *shape* is a `PANEL_STYLE` id that `draw_panel` branches on, so a skin changes a panel's form and not merely its colour. `DS.PANEL_STYLES` is the single list of valid ids (`flat`/`bezel`/`ghost`/`glass`/`heavy`/`inset`/`none`) — tests assert both that every skin names one of them and that each one renders distinctly, so a style that is listed but never branched on cannot silently fall back to flat.

**Groups — structure without boxes.** Per-widget panels cannot produce a connected surface: a dense layout has a dozen widgets, so a dozen panels is a dozen boxes however faint each one is drawn. A config's optional top-level `"groups"` list draws soft regions *behind* the widgets instead — pair it with a skin whose `PANEL_STYLE` is `none` (as `hero` does) so the widgets themselves are frameless. Each group takes `x`/`y`/`width`/`height` plus:

- **`cut`** — chamfers the corners, one number for all four or `[tl, tr, br, bl]`. This is the stronger of the two shape controls: a rectangle with four right angles reads as a box however soft its fill, while an angled corner reads as a cut panel and lets neighbouring regions imply a diagonal across the screen. `formula1_hero.json` uses asymmetric cuts so the header cells angle toward the centre.
- **`radius`** — plain rounded corners, used when no `cut` is given.

`draw_group` deliberately paints **no outline** — an edge is precisely what makes a region read as a box, so outlining five groups just trades twelve boxes for five. The region is a fill a few percent above the ground plus a faint top lip. Chamfered groups and the rev arc both fill through `pygame.gfxdraw` (`filled_polygon` + `aapolygon`): the plain polygon call has no anti-aliasing, and a hard pixel staircase on a diagonal defeats the point of cutting the corner. Both fall back to `pygame.draw.polygon` where gfxdraw is unavailable.

Skinned archetype configs ship as `classic_default.json`, `tuner_default.json`, `hypercar_default.json`, `rally_default.json` and `gt3_endurance.json`. The first four are *car archetypes* rather than games: their `car_class` is assigned to real cars through the slug column of `telemetry/forza_cars.csv` — the same route the DeLorean takes — and each has a matching mock preset (`--mock-preset classic|tuner|hypercar|rally`). `gt3_endurance.json` is an **alternate view**: auto-resolution never picks it, and it is reached by swiping (see Dashboard Config Resolution). `formula1_overview.json` is the same idea for F1 — the broadcast-style overview carrying the track map, mini-map and spotter radar — and the **`hero` family** is the port of the reference mockup in `ideas/`: hero delta over the `RevArcWidget` centre cluster, `TyreCarWidget`, segmented ERS and chamfered outline regions. It covers `formula1` and `formula1_2026` — `*_hero` (race view), `*_spotter` (race view with the radar in place of throttle/brake), and the auto-selected `*_practice` / `*_hotlap` / `*_qualifying`, which give sector times a full-width row and put the session's own table in the floating region below it. **Both families are generated from one definition** and differ only by the 2026 active-aero widget.

#### Custom Python Dashboards

For dashboards that can't be expressed as a widget grid (e.g. fully custom rendering), set `python_class` in the JSON:

```json
{
    "name": "DeLorean DMC-12",
    "python_class": "dashboard.delorean_dashboard.DeLoreanDashboard"
}
```

The class is imported and instantiated with `(width, height)`. See [delorean_dashboard.py](src/dashboard/delorean_dashboard.py) as an example.

- **[lcd_dashboard.py](src/dashboard/lcd_dashboard.py)** — LCD-style legacy dashboard. Uses DSEG14Classic-Regular.ttf from `src/dashboard/fonts/`.
- **[text_dashboard.py](src/dashboard/text_dashboard.py)** — Debug view; renders all `TelemetryData` fields as key/value columns. Loaded automatically as a fallback if a config fails to load.

### Dashboard Config Resolution

`DashboardManager` auto-selects a config when `car_class` or `session_type` changes:

1. `{car_class}_{session_type}.json` — e.g. `gt3_race.json`
2. `{car_class}_default.json` — e.g. `gt3_default.json`
3. `default.json`

Swipe left/right on the touchscreen manually cycles through all configs for the current car class (any `{car_class}_*.json`). That is how **alternate views** are reached — a config whose suffix is not a session type, e.g. `gt3_endurance.json` or `formula1_overview.json`, is never auto-selected but is always one swipe away.

A `force_config` (`App(force_config=…)`) **pins** the dashboard for the whole run and disables auto-switching — without that the first frame's `car_class`/`session_type` resolves a config and silently replaces the forced one.

### Adding a New Car Dashboard

1. **Identify the car class** in the relevant telemetry source:
   - **PCARS2**: add a substring → class name mapping to `_CLASS_MAP` in [pcars2.py](src/telemetry/pcars2.py)
   - **FH6**: add a `CarOrdinal → class_name` entry to `_KNOWN_CARS` in [fh6.py](src/telemetry/fh6.py) (discover the ordinal by driving the car and reading `car_ordinal` from the text dashboard or logs)
   - **F1 2025**: car class is derived from participant data / packet format — see `_CLASS_MAP` in [f1_2025.py](src/telemetry/f1_2025.py)

2. **Create config JSON files** in `src/dashboard/configs/` named `{car_class}_{session_type}.json`. At minimum provide a `race` config; add `practice`, `qualifying`, `hotlap` as needed. A `{car_class}_default.json` covers every session type at once — the right choice for road-car archetypes, which have no qualifying.

3. **Add a mock preset** in `src/telemetry/mock.py` `PRESETS` dict if you want to test the dashboard without a live game.

4. **Add a screenshot line** to `take_screenshots.py` so the layout is regenerated with the rest (see Screenshots).

### Widgets (`src/dashboard/widgets/`)

Widgets are self-contained rendering units placed on the dashboard grid. Each widget receives the `TelemetryData` on every update.

Available widgets (registered in [registry.py](src/dashboard/widgets/registry.py)):

| Widget | JSON type key | Description |
|---|---|---|
| `GearWidget` | `GearWidget` | Current gear (large 7-seg style) |
| `SpeedWidget` | `SpeedWidget` | Speed; accepts `unit: "km/h"` or `"mph"` |
| `RPMGaugeWidget` | `RPMGaugeWidget` | Curved + bar RPM sweep |
| `PedalsWidget` | `PedalsWidget` | Throttle / brake vertical bars; `show_handbrake` adds a third (Forza only — other sources report 0.0). Needs ~110 px of height or the 20 segments collapse to their 2 px minimum and read as one solid block |
| `ShiftLightsWidget` | `ShiftLightsWidget` | Top-row LEDs, green→yellow→red; accepts `count`, `rpm_start`, `rpm_shift`, and `style` (`bar` blocks or `round` glass lamps) |
| `LapInfoWidget` | `LapInfoWidget` | Lap time / best / delta; `columns` selects and orders them (a layout with a separate `DeltaWidget` asks for `["best", "lap_time"]`). Three columns need ~110 px each before the times collide |
| `TyreWidget` | `TyreWidget` | Tyre temps + optional pressures (`show_pressure`, `cold_temp`, `hot_temp`) |
| `FuelWidget` | `FuelWidget` | Fuel level + optional laps remaining (`show_laps`) |
| `ERSWidget` | `ERSWidget` | ERS/hybrid battery level + deploy/mode chips; `segments` > 0 draws the charge as discrete blocks |
| `DRSWidget` | `DRSWidget` | DRS status indicator |
| `SectorTimesWidget` | `SectorTimesWidget` | S1/S2/S3 with delta colouring |
| `LapListWidget` | `LapListWidget` | Scrolling history of completed laps |
| `PositionWidget` | `PositionWidget` | Race position; `show_total: true` appends `/ N` |
| `LapCounterWidget` | `LapCounterWidget` | Current lap / total laps |
| `GapWidget` | `GapWidget` | Gap ahead / behind |
| `FlagWidget` | `FlagWidget` | Flag chip. **No shipped config places it any more** (v0.112.2) — it sat at x=650 over the last few shift-light LEDs, and the full-screen alert replaces it. Kept registered so a hand-written config using it still loads. The alert is not a widget: `flag.draw_flag_edge` frames the whole screen in the flag's colour from `DashboardManager.render`, so every layout and game gets it with no config change. A corner chip is the wrong shape for the one thing that must be noticed *without* being looked at, so the alert is the screen's own edge — same peripheral-vision reasoning as the spotter's side glow. The frame is a **solid 8 px core plus a 30 px falloff** (a pure gradient read as a soft vignette; the core stays narrow because widgets in several configs start within a few pixels of the edge). **Yellow/red/SC/VSC also get the word across the BOTTOM** (`BANNER_H`): a full-width band has to cover something, so it covers what the flag has already made irrelevant — every bannered flag forbids overtaking, so the gap-ahead/behind row is the readout you have no use for, while the shift lights at the top are one you still want. (Transparency was tried and rejected: amber is a *light* colour, so thinning it over a near-black dashboard drags it to olive-grey rather than white, and by the opacity where the lights show through the flag has lost the colour that made it recognisable.) Those four also pulse on a sine (never blinking fully dark); blue and chequered are information — frame only, held still. **Green is an event, not a state**: F1 reports green for the whole time nothing is wrong, so `flag.FlagAlert` (a pure, pygame-free state machine the manager owns) holds a green frame for `GREEN_HOLD_MS` on the edge *out* of a restriction — the flag being waved — and shows nothing otherwise. Green gets no banner |
| `ProximityWidget` | `ProximityWidget` | Ahead/behind gap proximity strip |
| `SpotterWidget` | `SpotterWidget` | Top-down spotter radar — cars around the player from `opponents_pos`, amber close / red alongside, plus a **side glow** bleeding in from the edge a car is on (`side_glow`, default on). Accepts `range_m`. F1 + mock only; shipped in `formula1_overview.json` and the `*_spotter` views. **Handedness lives entirely in `to_local`** — F1's world is left-handed, verified on the rig; a right-handed source is a one-line negation there |
| `DialGaugeWidget` | `DialGaugeWidget` | Analogue needle gauge — tick-marked arc, redline band, digital readout. `source` (`rpm`/`speed`/`fuel`/`ers`/`throttle`/`brake`) picks the value and brings per-source defaults; `min_value`/`max_value`/`step`/`redline`/`start_angle`/`sweep_angle`/`label`/`unit`/`show_value` override them. `max_value` omitted means "track the car's own limit" (rev limit, tank size). The only round widget — it is what makes a config read as an instrument binnacle |
| `RevArcWidget` | `RevArcWidget` | **Centre cluster** — segmented circular rev counter wrapping a huge gear digit, with RPM above and speed in the arc's open bottom. Replaces separate RPM/gear/speed boxes: shift timing is read from the *shape* of the lit arc in peripheral vision. Zone thresholds (`amber_at`/`red_at`) are fractions of the rev range, so one config serves a 6,000 rpm road car and a 12,500 rpm F1 engine. Shares its sweep geometry with `DialGaugeWidget` |
| `TyreCarWidget` | `TyreCarWidget` | Tyre temps placed around a plan view of the car instead of in a 2×2 grid, so the reading *is* where the tyre is. Curved heat arc per corner + compound pill. Shares `temp_color` and the compound palette with `TyreWidget` so the two never disagree |
| `DeltaWidget` | `DeltaWidget` | Delta as the headline: large signed value, drawn direction triangle and the word FASTER/SLOWER (a driver reads a word and a colour faster than a minus sign). A `DEADBAND` stops the word flickering on the games' jittery delta fields |
| `DistanceWidget` | `DistanceWidget` | Trip meter — distance covered plus running average speed, in km/m or mi/yd per the unit system. `source` is `travelled` (cumulative `distance_travelled`, the point-to-point reading) or `lap` (`lap_distance`). **Each distance is paired with the clock that measures the same span** — cumulative over `session_elapsed`, lap over `lap_time`; crossing them reports an average several times the car's real speed |
| `RevSweepWidget` | `RevSweepWidget` | Fine-tick rev **scale** with a travelling marker — a shallow ~200° arc, white through the range and red past `redline`, numbered in thousands. Distinct from `RevArcWidget` by intent: the race ring *fills*, so shift timing reads from the shape of the lit arc; a road car's rev counter is a reference where nothing is used up as the revs climb, and the redline is printed whether you are near it or not. `ticks` must satisfy `(ticks-1) % major_every == 0` or the top of the scale goes unnumbered |
| `StatWidget` | `StatWidget` | One labelled figure with a unit, `source`-driven (`power`/`torque`/`boost`/`distance`/`top_speed`/`g_lat`/`speed`). Power converts W→HP and distance switches m→km (yd→mi) at the whole unit; `top_speed` reads `SessionHistory`, since it is accumulated |
| `GForceWidget` | `GForceWidget` | Lateral/longitudinal load as a dot on crosshairs. Clamped by **magnitude**, not per-axis — clipping the axes separately drags a 45° load toward the corner of a square and misreports how the car is loaded |
| `TrackMapWidget` | `TrackMapWidget` | Full circuit, north-up and fixed, with the car as a moving dot. Reads the recorded track JSON via `sessionlog.trackmap`; the outline is projected to screen space **once per track change** (re-projecting 800 edge points per frame would cost more than the rest of the dashboard on a Pi 3). Accepts `show_line` / `show_edges`. Needs `pos_valid` (F1 + mock) |
| `MiniMapWidget` | `MiniMapWidget` | Zoomed slice of track around the car, rotated so the car points up — the corner-ahead driving aid. Rebuilt per frame from `trackmap.crop_geometry` (~100 points). Accepts `range_m`, `car_offset`. Rotation happens in **world** space (`heading_to_north`), so the map's cosmetic `orientation` cancels out |
| `AeroWidget` | `AeroWidget` | Active aero / boost (F1 2026) |

To add a new widget: create a file in `src/dashboard/widgets/`, implement the `Widget` base class, then import and register it in [registry.py](src/dashboard/widgets/registry.py).

### Key Conventions

- `TelemetryData` fields are the only data passed between sources and dashboards — do not pass raw packets.
- The `src/` directory is the working directory / Python path root; all imports are relative to it (e.g., `from core.app import App`).
- Font files live in `src/dashboard/fonts/`. Image assets (splash screen, etc.) live in `src/dashboard/images/`.
- Display size is hardcoded to 800×480 in `App`.
- PCARS2 packets are identified by `mPacketType` byte at **offset 10** in the 12-byte header.

## Screenshots

All dashboard screenshots live in `screenshots/` at the project root. **Never write screenshots to `/tmp`, the scratchpad, or any other location.**

To regenerate all screenshots after a visual change, run from the project root:

```bash
python take_screenshots.py
```

This script renders every dashboard config headlessly using mock telemetry and saves PNGs to `screenshots/`. Run it whenever a widget, layout, or config change affects the visual output, and commit the updated PNGs alongside the code change.

## Documentation Sync

CLAUDE.md and ROADMAP.md describe planned work as well as current state, and both are loaded as context by AI tooling — stale claims actively mislead future sessions.

- When implementing anything documented as "planned" / "not yet implemented" in CLAUDE.md, ROADMAP.md, or `docs/`, update that documentation **in the same change**.
- Keep each fact in exactly one place; reference other sections rather than duplicating lists (duplicated checklists always drift apart).

## Versioning & Changelog

Every notable code change (feature, fix, removal, or rename) must:

1. Bump the version in `src/version.py`: **minor for new features** (`0.1.5` → `0.2.0`), **patch for fixes to existing features** (`0.2.0` → `0.2.1`). A change containing both is a feature → minor. This rule is shared with the companion app (its `APP_VERSION` in `main.py`) — the two apps version independently but follow the same convention (agreed 2026-07-07).
2. Add a new `## [x.y.z] - YYYY-MM-DD` section to `CHANGELOG.md` (use today's date, placed above the previous version entry), with `### Added` / `### Fixed` / `### Changed` / `### Removed` subsections following the existing Keep a Changelog format.

Bump the major version only when the user explicitly calls out a larger milestone (e.g. a rewrite).

## Git Commits

**Always confirm with the user before committing**, even in auto mode. Never create a commit without explicit approval. This applies especially on the Pi where changes could affect the auto-start behaviour.
