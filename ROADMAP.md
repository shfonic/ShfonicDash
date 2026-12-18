# Shfonic Dash — Roadmap

Where Shfonic Dash is heading: the planned features and improvements grouped
by area. This is the detailed backlog behind each open item in the README —
already-shipped functionality lives in the app and the changelog, not here.

---

## Widgets & dashboards

New readouts and layouts for the live cockpit view:

- **Input trace** — a scrolling history of throttle and brake over the last
  ~30 s, plus a steering rotation indicator. (Live throttle/brake bars ship on
  the tile boards.)
- **Lap comparison chart** — two laps stacked against distance (speed,
  throttle/brake, gear, delta) with corner markers, F1 TV-overlay style.
- **Weather** — rain intensity, track wetness, and a dry/inter/wet compound hint.
- **Engine warnings** — water/oil temperatures that flash over threshold. (The
  temperatures themselves are shown where a game reports them.)
- **Speed trap** — per-lap peak speed plus a short history for setup comparison.
- **Mini-sector colouring** — per-mini-sector purple/green/yellow split timing.
- **Tyre wear trend** — projected laps left on the current set from recent wear.
- **Personal best flash** — full-screen celebration when a new PB lap is set.
- **A radar tile board** — the GT boards' design includes a race board with a
  radar of the cars around you; it needs opponent positions from Forza and
  Project CARS 2, which aren't parsed yet.

Shipped since the last roadmap: the safety-car / VSC screen built around the SC
delta, a pit-window and stint readout, the session countdown, car settings
(brake bias, diff, fuel mix, ERS mode — shown big for a moment when changed
from the wheel), the flag frame and header banner, and qualifying standings
with the gap to pole.

### Tile dashboards and themes ✅

The 0.158–0.166 milestones added a second family of layouts — outlined tiles
with big figures — for GT3/GT4/GTE cars, F1, F1 2026 and F2, made the family a
**theme** chosen per car, and made Tiles the default. Still open:

- **Tile boards for more cars** — Forza Motorsport's other race classes,
  Project CARS 2's general class and Forza Horizon currently use Cockpit-style
  or car-specific layouts only.
- **GT7's tile boards** are untested on a console (GT7 files every car under
  one class, so they ship as the Tiles theme for all of them).

### Visual refinement pass ✅ (cockpit retune outstanding)

The 0.105 and 0.108 milestones covered this. Every dashboard was rebuilt around
cut-cornered regions instead of bordered panels, cars gained their own skins,
and the same treatment was carried across the menu, summary, debrief, history,
trophies, profile and settings so the whole app matches.

Still open:
- **Retune against the real 7" panel.** The glass panes and region outlines were
  both tuned on a desktop display, and the cockpit is a different viewing
  environment — angle, brightness, daylight.
- **Font size (Small/Medium/Large)** reflow for the non-dashboard screens.

---

## Track mapping & spatial features

Building on the driver-controlled track recorder (drive the circuit once to
capture edges, racing line, sectors and pit lane into a reusable map). It now
records **F1 25/26, F1 2017 and Forza Motorsport 2023**, and a map recorded in
one game can be checked against and adopted by another with a single lap.
Games with no sector data (Forza) get sector lines marked by tapping as you pass
each sector board, and their sector times are worked out from them.

- **Track map / mini-map** ✅ — shipped in 0.97; the mini-map is now also the
  time-trial board's "corner ahead". Still to come: sector colouring, and the
  whole field once opponent positions are plotted.
- **Broadcast-style race overview** — first cut shipped as the F1 overview view
  (circuit map, mini-map and spotter radar together); the live-timing standings
  panel that reorders as positions change is still to come.
- **Fastest-line heatmap** — colour the racing line by speed to reveal braking
  points and corner-exit speed across a stint.
- **Incident replay markers** — overlay penalties, off-tracks and invalidated
  laps on the map for post-session review.
- **Zones on the map** — DRS and active-aero zones recorded as overlays on the
  shared base map (per-class racing lines already ship).
- **Per-track file layout** — a folder per circuit holding geometry, a
  lightweight index and a preview thumbnail.
- **Section-aware journal** — Race Engineer Notes already describe *where* by
  corner name ("invalidated at Copse three times"); journal entries are next.
- **Richer contact context** — capture the other car's relative position at a
  collision so incident notes can describe the *kind* of contact as fact, not
  a guess.
- **Recording for the rest** — Project CARS 2, Forza Horizon and GT7 still need
  world position wired into the recorder.

The spotter radar is placed in dashboard views (and is the centre of the race
board while the steering-wheel display is connected), with the threat colour
bleeding in from the edge of the screen the car is on. Remaining work is a text
CLEAR / CAR LEFT / CAR RIGHT readout, and support beyond F1 — the radar needs
opponent world positions, which only F1 currently reports.

---

## Multi-view & UX

Themes now decide which layout each session opens with, per car, including
which race screen to use; a swipe still reaches every other layout. Still to
come:

- **Page indicator** — dots showing where you are in the swipe cycle.
- **Base-class fallback** — a custom dashboard (e.g. the DeLorean) can fall
  through to a standard set of views for its base game.
- **Font size (Small/Medium/Large)** — a per-screen reflow of menu, summary and
  settings chrome (live gauges stay fixed-layout).

### System & hardware

- **Steering-wheel display** ✅ — a 1.28" round display on the wheel (gear,
  speed, revs, pedals, charge or fuel, flags, pit limit, SC delta; tyre and lap
  pages; session clock in the garage; start a session from the wheel). Still
  open: a reading of the 2026 boost allowance once the game's flags are
  confirmed.
- **Car / garage log** — record every car driven (Forza especially) into a
  browsable garage view, with a community ordinal → name lookup.
- **Pi health indicator** — a small CPU-temperature / throttling status dot.
- **Auto-brightness** — adjust the display by time of day or an ambient sensor.
- **Physical shift-light bar** — an addressable LED strip along the cockpit that
  mirrors the on-screen shift lights, driven from the Pi's GPIO. (Wheels with
  their own lights can already turn the on-screen strip off.)

---

## More games

- **Project CARS 2** — confirm the race-weekend timing path, and how flags and
  pit mode are packed (both are logged raw until a real capture settles them);
  add a qualifying leaderboard.
- **Forza Horizon** — verify tyre temps and fuel on real hardware; track
  recording; grow the car-recognition list so special dashboards (e.g. the
  DeLorean) switch reliably across titles.
- **F1 2017** — promote the beta to verified with race and qualifying drives
  (Time Trial has been checked on a real drive).
- **Gran Turismo 7** — promote the beta parser to verified once real captures
  confirm it, and add per-car recognition.

---

## Analysis & coaching

- **Time Trial reference lap** — persist the best-lap profile so a live delta is
  available from the first corner of the next session. (Your best lap at the
  track from earlier sessions already shows as TO BEAT.)
- **Lap trace persistence** — save the record-holding laps (personal best plus
  each best sector) per session for later comparison, synced to the web companion.
- **Focus-driven follow-through** — extend the pick-a-focus → summary → debrief
  loop (already shipped) with a matching debrief question and web-companion parity.
- **Car setup capture (F1)** — record the setup each lap was driven on so the
  archive can suggest the setup that works best at a given track and conditions.
  A setup is a timeline rather than a session-wide constant: brake bias and
  differential are dials you move lap by lap, so the changes are recorded as
  they happen and each lap is credited to the setup it was actually driven on.
  The conditions half (weather, air/track temperature) and the live brake bias
  and diff readings already ship.
- **When to go out (qualifying)** — the garage view shows where the field is
  and where you stand against the cut; advice on *when* to go out waits until
  traffic prediction can be shown to be right.
- **Post-session AI debrief** — an on-device coaching summary that reads the
  session's lap, sector and pace data and calls out weak sectors, pace trends and
  consistency in plain English. Nothing like this exists for console games today.
- **Voice race engineer** — spoken calls through the Pi (lap times, PBs, sector
  deltas, blue flags, car-alongside, pit window) so you never glance away from the
  track. The Xbox headset can pair to the console and the Pi at once, making this
  practical.

### Event capture — the driver as the sensor

ACC and Assetto Corsa broadcast no telemetry on Xbox, and neither do most other
console titles. The companion's screenshot import already recovers the *results*
of those sessions — lap times, positions — but a lap time says nothing about the
lap. This is the other half: a dashboard of large touch buttons you tap as
things happen (contact, spin, track limits, lock-up, mistake, good lap), giving
those sessions the qualitative record a screenshot cannot.

It is worth having even where telemetry does exist. No game reports "I got that
entry wrong", and that is often the thing worth reviewing.

The design problem is joining the two halves. With no telemetry there is no
speed and no lap distance, so a press captures a moment in *time*, not a window
of data — the lap it belongs to has to be worked out when the screenshot import
arrives. Under consideration:

- A single **GO** tap as the session starts (one tap, but out-laps and pit time
  accumulate drift, so a press near a lap boundary can land on the wrong lap),
  or a **LAP** tap at each start/finish crossing (exact, but a lot to ask during
  a race — probably right for hotlapping, wrong for a stint).
- Either way, a **reconcile step** afterwards: show the events on a lap timeline
  and let you drag one onto the neighbouring lap. No anchor is exact, so this is
  the fallback in every case.
- Presses are retroactive by nature — you tap a second or two *after* the moment
  — so a small fixed lead is subtracted, with the raw press time kept so that
  offset can be retuned later.

Markers are written as their own small sidecar file rather than as a session, so
they never appear in your history, records or trophies as a phantom session with
no laps. The companion fetches them at import time and merges them into the
session it builds from the screenshots.

### Web companion ✅ + offline PWA ✅

The Pi serves a mobile browser companion over the local network — scan a QR code
and get a driver-profile hub, session browser, records drill-down, detailed
session view, driven-line-vs-racing-line maps and a zoomable line viewer,
trophies, journal and a shareable coaching brief, no install required.

It also installs as an **offline app**: the same page engine runs in the browser
under Pyodide, so the whole archive is reviewable with the Pi off. A guided QR
setup handles device pairing over HTTPS, and sync now sends only what changed
since last time (including sessions deleted on the Pi).

Remaining threads:
- A pre-session goal card in the records drill-down.
- Delete-from-phone (currently deletions originate only on the Pi and flow out).

---

## Known limitations / to verify

- **Project CARS 2** — the race-weekend timing path and the packing of flags and
  pit mode are unverified; they need a real-session capture.
- **Forza Horizon** — gear and speed are confirmed; tyre temps and fuel still need
  checking on real hardware, and car ordinals differ between titles so
  special-car recognition can vary.
- **Forza Motorsport** — sends no session type, gaps, flags or invalid-lap flag,
  so you pick the session type and track limits are not inferred. Sector times
  need sector lines on a recorded map.
- **F1 2017** — ships as **beta**; only Time Trial has been checked on a real drive.
- **F1 2026** — what the game's overtake-boost flags mean exactly (earned vs in
  use, and for how long), the safety-car delta's sign, and whether the diff
  updates live when changed from the wheel are logged for confirmation in a real
  session.
- **Gran Turismo 7** — ships as **beta**: the parser is built from the
  community-documented protocol and has not yet been confirmed against a real
  console. Current-lap time is estimated rather than read from the game.
- **Track mapping** — works for F1 25/26, F1 2017 and Forza Motorsport 2023; the
  other games need per-game work.
