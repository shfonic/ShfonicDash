# Offline Companion — Setup Guide

The **offline companion** is a phone app (an installable PWA) that lets you view
and analyse your sim-racing sessions **with your Shfonic Dash switched off**. It
runs the same analysis engine as the dashboard, in your phone's browser, and
keeps your sessions on the phone. Everything is served by your Shfonic Dash over
your own Wi-Fi — **nothing goes to the internet.**

> "Your Shfonic Dash" is whatever device runs the dashboard — a Raspberry Pi, a
> laptop, a mini-PC, any small computer with a screen.

There are two parts:

- **Part A — the owner, once.** Turn on the offline companion.
- **Part B — each phone, once.** Trust the certificate and install the app.

> **Why a certificate?** iPhones/Androids only allow an app to work offline when
> it's served over **HTTPS**. To do that on your own network with no internet
> service, your Shfonic Dash uses a *self-signed* certificate that you trust on
> the phone once. This is a normal, safe, local step — the certificate never
> leaves your network.

---

## Part A — Enable it (one time)

**From the dashboard (easiest):** SETTINGS → COMPANION → **SET UP / REBUILD
OFFLINE APP**. It runs the whole build and starts the HTTPS server; the first run
needs internet (to fetch the browser engine) and can take a minute.

**Or one command** from the project directory (`~/SimRacingTelemetry`):

```bash
cd ~/SimRacingTelemetry
python3 tools/setup_offline.py
```

Either way this fetches the browser engine (Pyodide — needs the internet **this
once**), generates the HTTPS certificate, and builds the app. It auto-detects the
device's hostname and LAN IP. Then open **SETTINGS → COMPANION** and tap the QR —
that starts the HTTPS app on `:8766` (no dashboard restart needed).

- **Hostname:** the cert and the pairing QR both use the device's own mDNS name,
  `<hostname>.local` (most systems advertise this automatically — Raspberry Pi OS
  via Avahi, macOS via Bonjour) — so whatever the device is called, they agree
  with zero config. To force a specific name/IP:
  `python3 tools/setup_offline.py --host <name>.local --ip <ip>` **and** set
  `"pwa_host": "<name>.local"` in `config.json` so the QR matches.

That's it — the dashboard serves the offline companion whenever its web server is
on. The HTTPS address (substitute your device's name) is:

```
https://<hostname>.local:8766/pwa/
```

(The plain dashboard companion on `http://…:8765/app` still works as before;
this is the new offline one on `8766`.)

### Updating the app later

**Enhancing the webapp does NOT repeat this whole process.** Pyodide and the
certificate never change, so just rebuild:

```bash
python3 build_pwa.py
```

Your Shfonic Dash serves the new build immediately (no dashboard restart), and
each build stamps a fresh hash into the service worker, so installed phones pick
up the new version automatically the next time they're opened while it's
reachable. Phones never need to re-trust the certificate for app updates.

---

## Part B — Set up a phone (one time per phone)

The phone must be on the **same Wi-Fi** as your Shfonic Dash. A **guided setup
wizard** does all of this — you scan one QR and follow three on-screen steps.

### 1. Open the pairing QR
On the dashboard, tap **SETTINGS → COMPANION → the QR code** (or the
**COMPANION** pill on the game menu). A full-screen QR appears.

> **Security:** the certificate and the setup wizard are reachable **only while
> this QR is on screen** — each time it's shown a fresh one-time code is minted,
> and closing the QR shuts the wizard off again. There is no standing, public
> certificate download.

### 2. Scan it and follow the wizard
Point the phone camera at the QR and open the link. It loads a short wizard
(over plain HTTP, so there's no security warning yet) that walks you through:

1. **Install the certificate** — tap **Download certificate**, then on iPhone/iPad:
   **Settings → General → VPN & Device Management** → install the profile, then
   **Settings → General → About → Certificate Trust Settings** → turn **on**
   *Shfonic Dash*. *(Android: save the file, then Settings → Security →
   Encryption & credentials → Install a certificate → CA certificate.)*
2. **Open the app** — tap the button; it now loads securely.
3. **Add to Home Screen** — Share → **Add to Home Screen**, so it launches like
   an app and works offline. It pairs automatically on first launch.

*(If the QR times out before you finish, just reopen it — a new code is issued
and the wizard is live again. It doesn't change the certificate.)*

### Adding more devices later
Pair each phone or iPad the same way, whenever you like — they all trust the
**same** long-lived local CA, so adding a second device **never resets or affects
the first**, and routine cert renewals don't require any device to re-trust
anything. The only thing that would force every device to re-pair is deleting
`certs/` so a brand-new CA is generated — so don't do that unless you mean to.

### 3. Pull your sessions
Tap **Sync** in the app header — it pulls any new sessions and track maps from
your Shfonic Dash. Repeat whenever you want fresh data (needs it on and
reachable). You can also tap **Import** to load individual `.csv`/`.json` files,
or **Share** them to *Shfonic Dash* from the Files app.

---

## Using it offline

Once you've loaded it at least once while your Shfonic Dash was on, the app
**works with it switched off** — open it from the Home Screen anywhere and browse
everything you've synced. **Sync** only works when you're back on the same network.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `<hostname>.local` won't load | Use the device's IP instead: `https://<host-ip>:8766/pwa/`. Regenerate the cert with `--ip <host-ip>` if needed. |
| "Not secure" / won't install offline | The certificate isn't trusted yet — reopen the pairing QR and redo the wizard's **step 1**, including the **Certificate Trust Settings** toggle (iOS). |
| Sync says "is your Shfonic Dash on?" | It must be powered on and on the same Wi-Fi; re-open the paired link (step 3) if the pairing code changed. |
| Nothing appears after Sync | Check the **share window** in SETTINGS → COMPANION isn't hiding older sessions. |
| App won't start | Re-run `python3 build_pwa.py` (and `tools/vendor_pyodide.py` if you skipped it). |

For the developer-side details (build layout, architecture), see
[pwa/README.md](pwa/README.md).
