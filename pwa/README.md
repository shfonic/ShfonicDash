# Offline Web Companion (PWA) — developer notes

An installable, **offline** phone mirror of the web companion, **served entirely
by the Pi over HTTPS** — no internet, no CDN, no third-party host. It runs the
*canonical* pure-stdlib `sessionlog` engine in the browser via
[Pyodide](https://pyodide.org) and renders pages with the **same**
`web_app.render_*` functions the Pi server uses — no second implementation, no
drift. Sessions/track maps live in the phone's OPFS storage on the device.

**End-user setup is in [COMPANIONSETUP.md](../COMPANIONSETUP.md).** This file is
the developer view. See ROADMAP **Phase 12** for the design.

## Why it's shaped this way

iOS only registers a service worker (⇒ offline) on an **HTTPS** origin. To keep
everything on the Pi with no internet service, the Pi serves the app over HTTPS
using a **self-signed cert** the phone trusts once. Because the app and the
data API are then the **same origin** (the Pi), auto-pull sync is a plain
same-origin fetch — no mixed-content wall, no CORS.

## Layout

```
pwa/
  index.html            shell — header/nav, boots Pyodide from ./pyodide/
  app.js                Pyodide boot, router, OPFS storage, Sync + Import
  sw.js                 service worker: precache shell+bundle, runtime-cache Pyodide, share-target
  manifest.webmanifest  installable PWA + OS share-target
  vendor/pyodide/       vendored Pyodide runtime (gitignored; tools/vendor_pyodide.py)
  dist/                 BUILD OUTPUT (gitignored) — what the Pi serves
```

## Build (on the Pi, or anywhere and copy `dist/` over)

```bash
python3 tools/vendor_pyodide.py        # once — fetch Pyodide (needs internet this once)
python3 tools/gen_cert.py --host shfonicdash.local --ip <pi-ip>   # once — self-signed cert
python3 build_pwa.py                   # assembles pwa/dist/
```

`build_pwa.py` writes `pwa/dist/`:
- `py/bundle.zip` — `sessionlog` + the pygame-free `core` modules
  (`web_app`, `webapp_pwa`, `web_fonts`, `profile_data`, `summary_data`,
  `config_store`) + the two vendored HTML viewers.
- `pyodide/` — the self-hosted runtime (copied from `pwa/vendor/pyodide/`).
- `app.css` — `web_app.APP_CSS` with IBM Plex Mono base64-embedded.
- `img/`, the shell files, `cert.pem` (public cert for phone install).
- `build.json` — `{version, hash, files}`; the SW cache key busts on `hash`
  (which folds in the Pyodide version).

The build **fails** if any bundled `core` module imports pygame, and imports the
bundle under CPython to prove it loads cleanly (a proxy for the Pyodide load).

## How the Pi serves it

`core/log_server.py` serves `/pwa/*` (public static, from `pwa_dir`) on both the
plain HTTP server (`:8765`) and a second **HTTPS** server (`:8766`, self-signed
cert). `main.py._configure_pwa()` wires `set_pwa_dir(pwa/dist)` + `set_tls(certs)`
so `LogServer.start()` also brings up the HTTPS origin. The data API
(`/index.json`, `/<file>.csv`, `/tracks/...`) is unchanged and Bearer-gated; the
PWA calls it same-origin with the token captured from `?key=` on first open.

- App URL: `https://shfonicdash.local:8766/pwa/`
- Cert + setup wizard: the gated `http://shfonicdash.local:8765/setup?token=<one-time>`
  — reachable only while the Pi's pairing QR is shown (`LogServer.start_setup`);
  the wizard serves the CA at `/setup/cert.pem?token=…`. There is no standing
  public cert endpoint.

## On-device verification (needs a real browser — not in CI)

1. **Boot:** open the HTTPS URL after trusting the cert; the profile appears in
   a few seconds (first load caches Pyodide from the Pi).
2. **Install:** Add to Home Screen → standalone with the app icon.
3. **Sync:** tap **Sync** → new sessions/tracks pulled from the Pi; session
   detail renders (grade, lap table, minimap).
4. **Offline:** Airplane Mode, force-quit, relaunch — profile + a synced session
   render fully offline.
5. **Line viewer:** open a session's line viewer → full-screen frame, **← Back**.
6. **No internet:** DevTools → Network shows zero external hosts (Pyodide + font
   all served by the Pi).
