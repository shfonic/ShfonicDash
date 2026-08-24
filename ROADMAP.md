# Shfonic Dash — Roadmap

Where Shfonic Dash is heading: the planned features and improvements grouped
by area. This is the detailed backlog behind each open item in the README —
already-shipped functionality lives in the app and the changelog, not here.

---

## Widgets & dashboards

New readouts and layouts for the live cockpit view:

- **Driver inputs + trace** — throttle/brake bars with a scrolling history of
  the last ~30 s, plus a steering rotation indicator.
- **Lap comparison chart** — two laps stacked against distance (speed,
  throttle/brake, gear, delta) with corner markers, F1 TV-overlay style.
- **Weather** — rain intensity, track wetness, and a dry/inter/wet compound hint.
- **Safety car / VSC delta** — gap to the delta target during an SC or VSC period.
- **Pit window** — a PIT OPEN / PIT CLOSE indicator driven by fuel and lap count.
- **Session countdown** — time-remaining readout for timed and endurance races.
- **Engine temps & warnings** — water/oil temperature bars that flash over threshold.
- **Car settings** — brake bias, differential, engine map and assist grid.
- **Flag / race status** — colour-matched banner with flash for yellow and red.
- **Speed trap** — per-lap peak speed plus a short history for setup comparison.
- **Mini-sector colouring** — per-mini-sector purple/green/yellow split timing.
- **Tyre wear trend** — projected laps left on the current set from recent wear.
- **Rival strip** — gap to P1 and to a chosen target position in practice/quali.
- **Personal best flash** — full-screen celebration when a new PB lap is set.

### Visual refinement pass ✅ (cockpit retune outstanding)

The 0.105 and 0.108 milestones covered this. Every dashboard was rebuilt around
cut-cornered regions instead of bordered panels, cars gained their own skins,
and the same treatment was carried across the menu, summary, debrief, history,
trophies, profile and settings so the whole app matches. G-force, the top-down
tyre plan and the position/gap redesign shipped as part of it.

Still open:
- **Retune against the real 7" panel.** The glass panes and region outlines were
  both tuned on a desktop display, and the cockpit is a different viewing
  environment — angle, brightness, daylight.
- **Font size (Small/Medium/Large)** reflow for the non-dashboard screens.

---

## Track mapping & spatial features

Building on the driver-controlled track recorder (drive the circuit once to
capture edges, racing line, sectors and pit lane into a reusable map):

- **Track map widget** ✅ — north-up full-circuit overview with a live car dot,
  shipped in 0.97. Still to come: sector colouring, and the whole field once
  opponent positions are plotted.
- **Mini-map widget** ✅ — a zoomed, player-rotated slice of track that always
  points "up", shipped in 0.97. Nearby cars are still to be drawn on it.
- **Broadcast-style race overview** — first cut shipped as the F1 overview view
  (circuit map, mini-map and spotter radar together); the live-timing standings
  panel that reorders as positions change is still to come.
- **Fastest-line heatmap** — colour the racing line by speed to reveal braking
  points and corner-exit speed across a stint.
- **Incident replay markers** — overlay penalties, off-tracks and invalidated
  laps on the map for post-session review.
- **Car-specific track profiles** — DRS zones, active-aero zones and per-class
  racing lines recorded as overlays on top of the shared base map.
- **Per-track file layout** — a folder per circuit holding geometry, a
  lightweight index and a preview thumbnail.
- **Track hosting & sharing** — record on the Pi, edit the map in a browser
  (offline or live against the Pi), and let the web companion sync labelled
  tracks over the local network.
- **Section-aware coaching** — Race Engineer Notes and event summaries that
  describe *where* by corner name rather than distance ("invalidated at Copse
  three times"). Journal entries are next to gain named locations.
- **Richer contact context** — capture the other car's relative position at a
  collision so incident notes can describe the *kind* of contact as fact, not
  a guess.

The spotter radar (top-down "where are they" view) is shipped and now placed in
dashboard views, with the threat colour bleeding in from the edge of the screen
the car is on so it registers without looking at the radar. Remaining work is a
text CLEAR / CAR LEFT / CAR RIGHT readout, and support beyond F1 — the radar
needs opponent world positions, which only F1 currently reports.

---

## Multi-view & UX

Make each session a set of swipeable views rather than cycling through unrelated
session types:

- **View-scoped swipe** — swipe cycles dedicated views (main / map / standings /
  inputs) within the current session, with page-indicator dots.
- **Base-class fallback** — a custom dashboard (e.g. the DeLorean) can fall
  through to a standard set of views for its base game.
- **Touch navigation** — edge taps for previous/next view and a long-press view
  picker, alongside the existing long-press exit.
- **Last-used view memory** — restore the view you last used per game / car /
  session, with a settings toggle.
- **Font size (Small/Medium/Large)** — a per-screen reflow of menu, summary and
  settings chrome (live gauges stay fixed-layout).

### System & hardware

- **Car / garage log** — record every car driven (Forza especially) into a
  browsable garage view, with a community ordinal → name lookup.
- **Pi health indicator** — a small CPU-temperature / throttling status dot.
- **Auto-brightness** — adjust the display by time of day or an ambient sensor.
- **Physical shift-light bar** — an addressable LED strip along the cockpit that
  mirrors the on-screen shift lights, driven from the Pi's GPIO.

---

## More games

- **Project CARS 2** — complete practice-session timing (current lap, best lap,
  delta), position, and the tyre/lap/sector widgets.
- **Forza (Horizon & Motorsport)** — verify tyre temps and fuel on real
  hardware; expose world position for track mapping; grow the car-recognition
  list so special dashboards (e.g. the DeLorean) switch reliably across titles.
- **Gran Turismo 7** — promote the beta parser to verified once real captures
  confirm it, and add per-car recognition.
- **Wider mapping support** — surface world position in PC2 / Forza / GT7 so the
  track recorder and spatial widgets work beyond F1.

---

## Analysis & coaching

- **Time Trial reference lap** — show the game's all-time best immediately
  (instead of `0:00`), then persist the best-lap profile so a live delta is
  available from the first corner of the next session.
- **Lap trace persistence** — save the record-holding laps (personal best plus
  each best sector) per session for later comparison, synced to the web companion.
- **Focus-driven follow-through** — extend the pick-a-focus → summary → debrief
  loop (already shipped) with a matching debrief question and web-companion parity.
- **Car setup capture (F1)** — record the setup each lap was driven on so the
  archive can suggest the setup that works best at a given track and conditions.
  A setup is a timeline rather than a session-wide constant: brake bias and
  differential are dials you move lap by lap, so the changes are recorded as
  they happen and each lap is credited to the setup it was actually driven on.
  The conditions half of this — weather and air/track temperature per session —
  already ships.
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

As of the 0.95 milestone it also installs as an **offline app**: the same page
engine runs in the browser under Pyodide, so the whole archive is reviewable with
the Pi off. A guided QR setup handles device pairing over HTTPS, and two-way sync
keeps the device current (including propagating sessions deleted on the Pi).

Remaining threads:
- A pre-session goal card in the records drill-down.
- Delete-from-phone (currently deletions originate only on the Pi and flow out).

---

## Known limitations / to verify

- **Project CARS 2** — practice-session timing (lap/best/delta), position and
  several widgets are incomplete; qualifying and race modes are not yet exercised.
- **Forza (Horizon & Motorsport)** — gear and speed are confirmed, but tyre
  temps and fuel still need checking on real hardware, and car ordinals differ
  between titles so special-car recognition can vary.
- **Gran Turismo 7** — ships as **beta**: the parser is built from the
  community-documented protocol and has not yet been confirmed against a real
  console. Current-lap time is estimated rather than read from the game.
- **Track mapping is F1-first** — world position is currently populated for F1
  only, so the recorder and spatial widgets need per-game work for the others.
