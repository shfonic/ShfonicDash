# Changelog

A curated highlights history of Shfonic Dash — a Pygame telemetry dashboard
for sim racing, built to run on a Raspberry Pi with a 7" touchscreen. Format
loosely follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

The project was developed intensively as a solo sprint over June–July 2026
(prototype 2026-01-22, first public release 2026-07-21). The granular
per-release log below has been condensed into themed milestones; the full
history remains in git.

---

## [0.166.3] — TO BEAT finally has something to beat (2026-12-19)

- **TO BEAT now shows your best earlier lap.** The time-trial board's TO BEAT
  tile, and the steering-wheel display's TO BEAT on the stopped-car screen, are
  meant to show your best lap at this track with this car from earlier
  sessions. The lookup read the history the wrong way and failed every time,
  quietly, so both always said there was no earlier session. Fixed, with a test
  that runs the real lookup against session files, and a failure is now logged
  where you can see it.

## [0.166.2] — Tile dashboards, a display on the wheel, and Forza Motorsport grows up (2026-12-18)

Four months of work since 0.113.1, condensed. The full per-release detail is
in git.

- **Tile dashboards, now the default.** A new family of layouts — outlined
  tiles, big figures, captions notched into the frame — for GT3, GT4 and GTE
  cars in Forza Motorsport and Project CARS 2, F1, F1 2026 and F2. Every board
  reads the same way along the bottom: the sector times, the lap time, and the
  best lap they add up to. Each tile shows what your game actually sends and
  falls back to something useful when it doesn't, so one board serves games
  that report very different things. Flags and the pit limiter take over the
  header, the pit-lane screen keeps the boards' look, and a change to brake
  bias, the diff, fuel mix or ERS mode comes up big for a moment, as on a real
  F1 dash. On hybrid F1 cars the battery runs across the bottom of the screen
  in 5 % cells, and turns blue when the 2026 overtake boost is earned. The
  time-trial board swaps the tyres for the corner ahead and your best lap at
  that track from earlier sessions.
- **Themes, chosen per car.** The DASHBOARDS screen now asks one question per
  car — Tiles or Cockpit (the original layouts), with previews — and the
  session picks the right layout within it, including which race screen to
  use. A short "what's new" card explains the change after updating.
- **A display on the steering wheel.** An optional 1.28" round display carries
  gear, speed, revs, pedals, charge or fuel, flags, the pit limit and the
  safety-car delta, with tyre and lap pages a tap away. You can start a session
  from it, and while it's connected the 7" screen hands those readings over and
  uses the room for the spotter, the corner ahead, car settings and damage.
- **F1: the moments that decide a session.** A pit-entry readout that starts on
  the slip road, before the speeding line. A safety-car screen built around the
  SC delta. A garage view between qualifying runs showing where everyone is and
  where you stand against the cut. Car damage, tyre wear and age, and the MFD's
  fuel margin.
- **Forza Motorsport, properly.** Track recording, sector times from lines you
  place on the map, a live delta, racing-line data, the session type chosen
  before you drive (the game doesn't say), cars filed by the kind of car they
  are, and lap numbers that match the game's own.
- **F1 2017 (beta)** — the last F1 game on the legacy UDP format, with its own
  track maps and records. A map recorded in one F1 game can be checked against
  and adopted by another with a single lap.
- **Project CARS 2** recognises GT3, GT4 and GTE cars from your car's class and
  reads flags, the pit limiter, brake/water/oil temperatures and a real live
  delta.
- **In the cockpit:** double-tap to invalidate a lap when the game's verdict
  isn't yours; hold the screen for END SESSION or END + NEXT SESSION; end a
  session from the pause screen or the race result; temperature gets its own
  °C/°F setting.
- **Web companion** syncs only what changed since last time, and groups track
  maps by circuit.

## [0.113.1] — Keep the session, drop it from the maths (2026-08-24)

- **A session can now be kept without letting it count.** Testing a new wheel,
  a shakedown, forty laps run on settings that turned out to be wrong — until
  now the only way to stop that dragging your records around was to delete it,
  and lose the laps with it. A session can be flagged out of the calculations
  instead: every lap stays, it still opens, still grades itself, still writes
  its journal entry — it just stops setting personal bests, moving trends,
  feeding goals or earning trophies. It is not a hidden session; it says
  EXCLUDED on the list and at the top of its own page, so the numbers around it
  are never quietly wrong.
- **And you can say why, in your own words.** Every session gets a notes box —
  what you were testing, why it went the way it did, anything the telemetry
  can't see. Your note closes that session's journal entry, after everything
  the app generated: the person who drove it gets the last word.
- **It goes into the coaching brief too.** The share text has always ended with
  a DRIVER SESSION REFLECTION heading and an empty space asking you to type
  something in before sending it to an AI. Your note now fills it in — and an
  excluded session says so, so a coach reads a slow session as a test rather
  than a slump.
- Both are edited in the web companion on your phone and written straight back
  to the dashboard, which stores them in the session file itself — so they
  travel with the session wherever it goes.
- **The offline app saves them with the dashboard switched off**, and pushes
  them across the moment it can see it again. Starring a session works offline
  now too, which it never had.
- The dashboard's history browser shows both, and the conditions each session
  was driven in — weather and air/track temperature — are now stored in the
  index, so sessions can be compared by what the weather was doing.

## [0.112.5] — Record mode crashed the moment it started (2026-08-18)

- **Fixed: arming RECORD and picking a game quit the app instantly.** The
  track-recorder screen stands in for the normal dashboard while you're
  mapping a circuit, and the main loop had since started asking the dashboard
  two questions the recorder couldn't answer — whether a race result has
  landed, and whether the car has turned a wheel yet. Recording is neither of
  those things, so it now answers plainly: no result to wait for, and an empty
  session. Rather than keep that list in sync by hand — which is what slipped —
  a test reads the main loop and checks the recorder answers everything it
  asks.

---

## [0.112.4] — Six flashbacks nobody took (2026-08-14)

- **Fixed: races counting flashbacks that were never used.** A race logged six
  of them, all on the opening lap after a restart, three within a third of a
  second of each other. The game's lap clock jitters for a few seconds after a
  restart, and the detector — which infers a flashback from the clock jumping
  backwards, because no game tells you one was taken — was reading a 50 ms
  wobble as a rewind. It now needs the clock to go back by at least a second
  *and* the car not to have moved forwards while it did: a flashback puts you
  back on track, so a clock that moves without the car can't be one.
- Sector times survive it too — the same wobble used to throw away the lap's
  splits.
- Sessions already recorded keep their old counts; the fix applies from here.

## [0.112.0] — Things you can see without looking (2026-08-13)

A themed milestone condensing **v0.111 → 0.112** — the dashboard telling you
what matters at the moment it matters, and asking better questions afterwards.

- **Flags now take over the whole screen edge.** A small chip in the top-right
  corner was the wrong shape for the one thing on the dashboard you must notice
  *without* looking at it — you're looking at the road. The border is now a
  solid line in the flag's colour, and **yellow, red, safety car and virtual SC
  spell the flag out along the bottom** as well: those four are instructions —
  slow down, no overtaking, hold a delta, stop — and an instruction deserves to
  be read rather than decoded from a colour. The bottom is deliberate: every one
  of those flags forbids overtaking, so the gap to the cars ahead and behind is
  the one readout you have no use for while it's out, and the shift lights at
  the top stay clear. They pulse; blue and chequered hold still and keep to the
  border, because they're information.
- **The track going green shows too** — for a few seconds, as the flag is
  waved. Green is an event rather than a state: the game reports "green" for the
  whole time nothing is wrong, so a permanent green border would stop meaning
  anything. You now see it at the moment racing resumes, and not otherwise.
- The old flag chip is gone from every dashboard, so the shift-light strip runs
  the full width of the screen again.
- **The race-end screen leads with your result.** Where you finished is known
  the moment the flag falls; the official classification adds penalties and
  confirms it. So the screen shows the place, the field size and the move from
  the grid ("P4, up 3 places from P7"), with the wait for confirmation as a
  footnote underneath.
- **Races get a goal card.** A race starts on the grid and never pauses on the
  way there, so the one session type you most want a goal for never got one. It
  now appears before the start and clears itself the moment you touch the
  throttle — so it's gone before the lights, not at them.
- **A race that was rewound gets asked why.** One flashback is enough in a race,
  where a practice session waits for two: nobody flashbacks casually with other
  cars on track.
- **"What was frustrating?" takes more than one answer.** So does "why did you
  rewind?". Both get asked precisely because more than one thing was going on,
  so a single tap threw away exactly the detail your telemetry can't supply.

## [0.110.0] — The end of a session, properly ended (2026-08-13)

A themed milestone condensing **v0.109 → 0.110** — the minutes either side of
the chequered flag, which had been the roughest part of a session to sit
through.

- **A finished race now holds the screen while it waits for the official
  classification.** That wait used to be a thin amber bar along the top of a
  dead dashboard — every gauge reading zero, and the one thing that mattered
  (don't leave yet, the result isn't in) easy to drive straight past. It is now
  the whole screen, using the same pulsing dots the app already shows when it is
  waiting on the game.
- **The classification opens your session summary.** It is the true end of a
  race and the moment you want the read, so the log is closed there rather than
  whenever you happen to leave — which also means the race time and the final
  lap are always in the summary, and that tapping it goes straight into the
  debrief.
- **Fixed: ending a session from the in-game menu flashed the summary away and
  took the debrief with it.** F1 freezes the last packet while its menu is open,
  so a hotlap ended at 200 km/h kept reporting 200 km/h — the app decided you
  had driven off and put the questions away about half a second after they
  appeared. A paused game now counts as stopped whatever the speed says.
- **The debrief follows the driver, not just the data.** The reaction question
  was chosen from the session's numbers before you had said anything, so a
  session that set a personal best asked "what made the difference?" of a driver
  who had just tapped FRUSTRATED. Say you're frustrated and it now asks what
  was frustrating instead — locking up, no consistency, couldn't find pace,
  track limits. Nothing is lost: the feeling and the lap times both stay on the
  record.
- **Fixed: cars on the spotter radar steered the wrong way.** They sat in the
  right place, but a car turning left leaned right — the other half of the
  mirrored-radar fix from the last release.

## [0.108.4] — The same design language on every screen (2026-08-09)

A themed milestone condensing **v0.106 → 0.108.4** — the redesign reaching the
screens that aren't dashboards, so the whole app looks like one product. The
README screenshots are refreshed to match; they had been showing the boxed
layouts this milestone and the last one replaced.

- **The menu, session summary, pre-session card, debrief, history, trophies,
  profile and settings all drop their boxes.** Filled panels are replaced by
  cut-cornered panes, so structure comes from the shape of an edge rather than
  from a grid of rectangles — the same device the dashboards now use.
- **Panes are glass, not outlines.** Each one lifts a few percent off the
  background, brightest along the top edge where light would catch it. A plain
  1 px outline looked deliberate on the charcoal theme but stark on the
  high-contrast one; the pane reads correctly on all of them, light and dark.
- Two things deliberately keep a solid body: the **settings card**, because it
  floats over a frozen menu and an outline would let the backdrop read through
  the text, and the **theme swatches**, because the fill *is* the preview.
  **Unearned trophies** now sit on the bare background while earned ones get
  the glass pane, so the gallery reads as a collection rather than a grid.
- **Fixed: the previous session's summary and debrief appearing over a new
  one.** After finishing a session, starting another — in the same game or a
  different one — replayed the old session's summary, queued its debrief behind
  it, and wrote a second set of answers onto the already-finished session. It
  happened on every session after the first. Finishing a session now properly
  lets go of it.
- **Fixed: "NEW BADGE" printing through the summary's stats.** Any session that
  earned a badge drew the banner straight over the grade card and tiles.
- **Fixed: buttons wearing two styles at once** — settings controls, filter
  chips, badge rows and the pre-session focus chip each drew a cut-corner
  outline with a rounded pill over the top, so a single button showed both
  edges. There is now a test for this, because it was made four times.

## [0.105.0] — Dashboards that look like the car they're in (2026-08-08)

A themed milestone condensing **v0.97 → 0.105** — the biggest visual change
since the app was built. A dashboard is no longer only a choice of readouts:
a car can bring its own **palette, typeface and panel shape**.

- **Car archetypes.** Five new dashboards that are car *types* rather than
  games — a **classic** road car with ivory dials and chrome bezels, a **JDM
  tuner** with sunken wells and segment numerals, a **hypercar/EV** that is
  nearly empty, a **rally** car in gravel olive and safety orange (chosen for
  daylight, dust and vibration rather than mood), and a **GT/endurance** look.
  Cars are assigned to an archetype the same way the DeLorean already was.
- **A hero F1 dashboard**, built from a reference design: one big centre
  instrument — a segmented rev ring wrapped around the gear, with speed in its
  open base — the **delta as the headline** above it, and tyre temperatures
  placed **around a plan view of the car** instead of in a 2×2 grid, so the
  reading is where the tyre is. It covers race, practice, qualifying and hotlap,
  for both F1 25 and F1 2026, plus a variant with the spotter radar.
- **The boxes are gone.** Every dashboard used to be a grid of bordered panels.
  Layouts now group readouts into soft, cut-cornered regions drawn *behind*
  frameless widgets, so the screen reads as one connected surface. A dozen
  widgets can't be made to feel connected by drawing a dozen fainter boxes.
- **New readouts**: an analogue needle gauge, a rev **scale** with a travelling
  marker (for road cars, where the redline belongs to the engine whether you're
  near it or not), a trip meter, a G-force plot, and single-figure blocks for
  power, torque, boost and top speed.
- **Forza gets its own dashboard.** Horizon is the one supported title that is
  mostly *not* about racing, so it now has a performance-oriented layout —
  boost, power, torque, G-force, top speed and distance — using **four engine
  and g-load values Forza was already sending and the app was discarding**.
  Forza Motorsport keeps the race frame, since it is circuit racing.
- **The circuit map and spotter radar are now in dashboards**, not just built:
  a north-up full-circuit view with a live car dot, a zoomed player-rotated
  mini-map for the corner ahead, and a broadcast-style overview view.
- **Fixed: the spotter radar was mirrored.** A car passing on your right drew
  on your left. Confirmed and fixed against a live session.
- **Fixed: the old dashboard loaded first** at the start of a race, and the new
  one needed a swipe to reach.
- **Added: a stronger proximity warning** — the threat colour now bleeds in from
  the edge of the screen the car is on, so it's visible without looking at the
  radar.
- **Fixed: alternate dashboard views were unreachable.** Views like the GT3
  endurance and F1 overview layouts were documented as one swipe away, but the
  swipe cycle skipped them.
- **Fixed** along the way: the rev ring's segments were uneven and rough-edged,
  the Formula Ford LCD tacho's tick marks grew and spaced unevenly, a tall
  qualifying table showed only two drivers, long driver names were cropped
  mid-letter, and Project CARS 2 had the wrong dashboard frame entirely — on the
  wrong premise, as it turned out that it reports tyres and fuel after all.
- Race layouts **deliberately** don't show sector times. Race sectors are
  contaminated by traffic, dirty air and tyre age, so the space goes to
  position, gaps and tyres instead; practice and qualifying keep them.

## [0.96.1] — Offline app now refreshes edited sessions (2026-07-29)

The offline app's sync treated sessions as fixed once on the device, so a
session **edited in place** on your Shfonic Dash — an OCR-corrected ACC import,
or a lap toggled valid/invalid — never updated on the phone (new sessions and
deletions already synced fine). The session index now includes a content
fingerprint, and sync re-pulls a session whenever the Dash's copy differs from
the one on the device, so corrections show up on the next sync.

## [0.96.0] — Offline app is now zero-setup: just run it (2026-07-29)

The offline companion now comes up entirely on its own — no setup script, no
button, no internet needed. The **Pyodide runtime ships with the app**
(committed, ~15 MB) instead of being downloaded on demand, so a fresh install
serves the installable offline app immediately and fully offline. The **HTTPS
certificate now auto-creates on first run** (local CA + leaf, via the openssl
CLI — no extra dependency), where before it only auto-renewed an existing one.
Together with the build step that already runs itself when out of date, that
means the former vendor → cert → build setup all happens automatically the first
time you launch. The in-app SET UP button remains as an optional manual rebuild.

## [0.95.0] — Offline web companion (installable PWA) + full parity (2026-07-29)

A themed milestone condensing the **v0.74 → 0.95** web-companion arc — the big
one is that the browser companion became a **real app that works without the Pi
running**.

- **Installable, offline PWA.** The same page engine now runs entirely in the
  browser under Pyodide, so you can add Shfonic Dash to your phone's Home Screen
  and review your whole archive **offline** — on the sofa, on a train, anywhere
  away from the car. It's still the *same* renderer as the on-device screens, so
  every grade, lap and note matches exactly. Served by your Shfonic Dash itself
  (no internet, no cloud); the session archive syncs to the device when the two
  are on the same network.
- **One-scan device setup.** A QR on the game menu opens a guided setup wizard
  that walks a new phone or tablet through trusting the device and installing the
  app over HTTPS. The security certificate is only downloadable **while that QR
  is on screen** (a one-time code), and adding more devices later just works —
  they all trust the same long-lived certificate.
- **Full companion parity.** The browser app now mirrors the iOS companion
  end-to-end: a **driver-profile home hub** (overall rating, form trend, career
  stats, a rotating **"Today's insight"** that changes each visit), an editable
  profile with a live helmet avatar, **Sessions / Games / Favourites** browsing,
  the records-style drill-down, trophies with how-to-earn detail, the racing
  journal, the circuit-map and session-line viewers, and a one-tap **Share**
  coaching brief.
- **Two-way sync — deletions included.** Track-map and profile edits made offline
  push back when you reconnect, and a session **deleted on your Shfonic Dash now
  disappears from the installed app** on the next sync (sessions you imported
  directly into the app are kept). Paginated session lists (20 per page) keep a
  large archive fast to scroll.
- **Polish.** A cropped, theme-aware logo and tightened home layout; ACC/AC
  screenshot import continues to flow into every view via the upload path; the
  "favourite car" profile stat is now honestly labelled **"most-driven car"**.

## [0.73.2] — Web companion shows the real circuit name (2026-07-23)

The browser companion's session detail header now shows the proper circuit
name (e.g. **"Albert Park Circuit"**) instead of the raw telemetry track name
("Melbourne"), matching the rest of the app. Unknown or non-F1 tracks still
fall back to the raw name.

## [0.73.1] — Web companion confirms profile saves (2026-07-22)

Saving the driver profile in the browser companion now shows a green
**"✓ Profile saved"** confirmation banner that fades away after a couple of
seconds, so there's clear feedback that the change went through. Previously the
page just reloaded silently with no acknowledgement.

## [0.73.0] — Web companion profile editor: live avatar & tidier layout (2026-07-22)

The browser companion's driver-profile editor now behaves like the iOS
companion. **Experience, Discipline and Goal moved below the avatar editor**, so
the flow reads name → helmet (shell / visor / accent / pattern) → experience /
discipline / goal, instead of splitting the identity fields around the avatar.
And the **preview icon now updates in real time**: changing any helmet colour,
the pattern, the avatar kind or the name re-renders the helmet immediately in
the browser, so you can see your choice before saving rather than only after a
save and reload.

## [0.72.1] — Web companion notes, badges & finish position (2026-07-22)

The browser companion's session detail now matches the iOS companion on results
pages. A clean, incident-free race previously showed no Race Engineer Notes at
all — the located coaching notes are naturally empty when there's nothing to
flag, so a flawless race came up blank. The page now composes the section the
way the phone does: the **career badges** the session earned, the **grade
summary** ("Session grade A (95/100) — Execution A, Race Discipline A+. …") and
the focus-for-next-session line, then any located notes. The detail header also
gained a **finish position** ("Finished P1 of 18" for races, "Qualified P… of …"
for qualifying), so results show even for imported sessions without grid data;
hotlap and practice sessions get no finish line.

## [0.72.0] — Home-screen icon for the web companion (2026-07-22)

Adding the browser companion to a phone's Home Screen now installs it as a
**named, iconed, standalone app** rather than a generic bookmark. A new app icon
— the amber triangle **A** from the Shfonic Dash logo on brand-black — is served
alongside a Web App Manifest and the iOS `apple-touch-icon`/title tags, so both
iPhone ("Add to Home Screen") and Android/Chrome pick up the proper icon and
name. It works over plain HTTP with no service worker; full offline (PWA) support
is planned separately.

## [0.71.0] — Final race lap now logged (2026-07-22)

Fixed a long-standing bug where the **final lap of a race was never saved**. Lap
completion was detected when the lap counter ticked to the next lap, but at the
chequered flag the game marks you *finished* without advancing it — so the last
lap, the one that decides your result, was dropped. This also hid late position
changes: a race finishing P13 would show P12 on every logged lap because the
place was lost on that unrecorded final lap. The lap is now flushed on the
finish, with its correct finishing position, across every screen that reads the
session logs.

## [0.70.0] — Race-position chart by event (2026-07-22)

The web companion's race chart is now a **Race position** graph drawn at
overtake granularity, identical to the Pythonista companion's. It reconstructs
your position from the grid slot through every `overtake` / `overtaken` event —
each place gained marked with a green ▲, each lost with a red ▼ — rather than
stepping only at lap boundaries, with position gridlines and a GRID → finish
axis. Both apps now share the same trace logic, so the two charts always agree.

## [0.69.1] — Position-by-lap chart fix (2026-07-22)

The web companion's race **Position by lap** chart now starts from your grid
slot and ends on the classified finish, so it tells the same story as the
header (e.g. P19 → P13). Previously it plotted only the position recorded at
each lap tickover, so a race where you climbed on the opening lap and then held
station drew a misleading flat line.

## [0.69.0] — Companion settings tab (2026-07-22)

Grouped all connectivity settings onto a dedicated **COMPANION** tab in Settings
— the web-companion mode plus its pairing URL / QR code lead, followed by the
Pythonista-app sync controls (share logs, share window). The top-left **SYNC**
pill on the game menu, which only matters to drivers running the iOS companion,
is now **hidden by default**; turn on *Show SYNC button* on the Companion tab to
bring it back. The Data tab slims down to session-data management (rebuild the
session index, toggle the track-recording button).

## [0.68.3] — Initial public release (2026-07-21)

The first public release. What Shfonic Dash does today:

**Live dashboards.** Passively listens for UDP telemetry broadcast by the game
and renders a live, game-specific 800×480 cockpit dashboard — gear, speed, RPM,
shift lights, pedals, tyres, fuel, lap/sector times, ERS/DRS, position, gaps,
flags and more. Layouts are pure JSON widget grids (no code needed for a new
one); fully custom Python dashboards are supported for special cases (e.g. the
DeLorean "Back to the Future" layout). A touch menu selects the game, and a
long-press exits back to it.

**Supported games:**
- **F1 25 / F1 2026** — full support (the flagship). Practice / qualifying /
  race / Time Trial auto-switching, live delta, sector timing, qualifying
  leaderboard, tyre compounds, team names and colours, weather, incident
  events, driver assists, and world-position (Motion) parsing that powers the
  track recorder and spotter radar. F1 2026 adds the AeroWidget / active-aero
  "S Mode" and boost.
- **Project CARS 2** — UDP port 5606; car-class detection from vehicle names,
  timing, sectors, fuel, tyres, weather.
- **Forza Horizon / Forza Motorsport** — passive listeners; car identification
  by ordinal via a ~1,100-car CSV, per-car dashboards, corrected redline
  calibration.
- **Gran Turismo 7 (beta)** — pure-stdlib Salsa20 decryption, console
  auto-discovery, no third-party crypto dependency. Built from community docs
  and verified against a simulated console only — unverified against real
  hardware, pending a community capture.

**Session logging, history & coaching.** Every driven session is logged to a
typed-row CSV (the records database). From it the shared `sessionlog` engine
produces: end-of-session summaries with letter grades and Race Engineer Notes,
a touch-scrollable history browser, pre-session "NEXT GOAL" cards, focus-driven
sessions with tracked/scored objectives, a post-session driver debrief, a
first-person driving journal, career achievements/trophies, and a driver
profile with recent-form grade and personal records. Grading, notes and figures
are re-derived from the CSVs so every renderer agrees.

**Web companion.** A mobile-browser mirror of the driver experience, served by
the Pi under `/app` over the LAN — no install. Driver hub, sessions with
drill-down, session detail (lap tables, charts, circuit minimaps, engineer
notes), trophies, journal, editable profile, a track-map editor, a zoomable
session line viewer, and an AI-coaching share brief. QR pairing with cookie
auth; a third renderer over the same `sessionlog` engine, so it matches the Pi.

**Track recorder & circuit maps.** A driver-controlled mode (F1 25/26) that
builds a reusable circuit map by driving it — track edges, per-class racing
lines, pit lane, and automatic start/finish + sector boundaries. Maps carry
labelled corner sections and drive racing-line coaching, incident placement and
minimaps everywhere.

**Utility.** Authenticated read/write LAN API (session + track-map sync), record
& replay of raw UDP sessions for offline debugging, rotating file logging, six
themes (incl. light and high-contrast) with a colour-blind-safe mode, and
metric/imperial units.

---

## Milestones

### Core telemetry & dashboards
- Complete rewrite (0.1.0) into a config-driven widget system: JSON dashboards,
  a multi-game touch menu, a settings overlay, and a design system (fonts,
  palette, chip/badge helpers). Grew from the original single-LCD prototype
  (0.0.1).
- Widget library covering shift lights, gear, speed, RPM, pedals, tyres, fuel,
  lap/sector info, lap list, position, lap counter, gaps, flags, DRS, ERS,
  proximity, active aero and a spotter radar.
- `TelemetryData` as the single per-frame contract between sources and
  dashboards; `SessionHistory` (0.1.80) as the accumulator that survives
  dashboard switches; a single shared `LapTracker` (0.1.118) as the one source
  of truth for lap-completion and rewind/flashback detection.
- Rebrand from "Sim Racing Telemetry" to **Shfonic Dash** (0.1.1), later a new
  brand logo and themed splash (0.51.0–0.53.0).
- Robustness: rotating file logging (0.1.121), crash tracebacks captured to
  file (0.1.125), on-screen config-error banners and widget-option validation
  (0.1.122), and clean UDP-thread shutdown/rebind (0.1.22, 0.1.130).
- Record & replay of raw UDP sessions (0.1.119) so real-session parser bugs are
  reproducible offline and captures double as regression fixtures.
- CI running pytest headlessly on the Mac and Pi Python versions (0.1.123).

### F1 25 / F1 2026 support
- Full EA/Codemasters packet parsing (2024/2025/2026 layouts): telemetry,
  lap data, sessions, participants, car status, events and final classification.
- Live delta engine (0.1.76 onward) — records a per-lap distance/time profile,
  saves the best lap as a reference and interpolates the gap live; hardened
  against pit stops, garage visits, pauses, flashbacks and cold starts through
  a long series of fixes, then extracted into a reusable `LapDeltaTracker`
  (0.1.120).
- Qualifying leaderboard with driver names, team colours and race numbers
  (0.1.78–0.1.85), across evolving F1 25 participant-packet variants.
- Session correctness: Time Trial mapping (0.1.10), Sprint Qualifying no longer
  logged as a race (0.1.133), pit teleports and flashbacks no longer counted as
  laps/rewinds, and per-session state cleanly reset between practice/qualifying.
- Team names resolved for the 2026 Season Pack and F1/F2 2024–2025 grids
  (0.2.0); F1 track IDs corrected against the official EA enum (0.23.0).
- Incident events from the event packet — collisions, penalties, overtakes,
  track-limits warnings, safety-car states (0.1.113–0.1.135) — each stamped with
  lap distance for later placement on a track map.
- Driver assists parsed, logged per lap and coached (0.40.0); assist tracking
  refined to ignore AI-driven out-laps and forced pit-lane assists so a clean
  lap isn't falsely flagged (0.43.0, 0.46.3, 0.62.1).
- World position from the Motion packet (0.14.0), with a 2026 stride/offset fix
  for race weekends (0.19.1) and all-cars parsing for the spotter radar (0.34.0).

### Forza & Project CARS 2
- Project CARS 2 (from 0.1.17): fixed the packet-type offset that broke all
  parsing, then corrected the participant struct, timing, sectors, positions,
  fuel, tyres (Kelvin→°C) and session-state detection; car class auto-detected
  from vehicle names (0.1.68).
- Forza Horizon and Motorsport: corrected gear byte mapping (0.1.15–0.1.16),
  redline calibration (`EngineMaxRpm` overstates the true limit), and car
  identification by `CarOrdinal` moved to a ~1,100-car CSV exposing real
  car names (0.1.62–0.1.64). The DeLorean DMC-12 (ordinal 1270) drives its own
  bespoke "Back to the Future" dashboard.
- A shared retro `LCDDashboard` (formerly Formula Ford), reused across PC2
  Formula Rookie / karting and other low-fidelity classes.

### Gran Turismo 7 (beta)
- First PlayStation and first active-protocol source (0.10.0): sends heartbeats,
  receives Salsa20-encrypted packets, decodes gear/speed/RPM/shift-lights/fuel/
  tyres/laps/position and the car code, and infers session type.
- Pure-Python Salsa20 (no new dependency), console broadcast auto-discovery, and
  record/replay support that falls out of the capture layer. Verified only
  against a simulated console — a real-hardware capture is still wanted.

### Session logging, history & grading
- Typed-row CSV session format (0.1.105) with metadata, grid, laps, events,
  standings and summary rows — the device's own records database (files are
  never deleted by age; a share window only limits what the sync API lists).
- Shared `sessionlog` library (0.1.136) as the canonical home for parsing, pace
  facts, grading and a SQLite records index — pure stdlib, unit-tested.
- Session-aware grading (0.1.137): races grade race craft/discipline and race
  pace against the prior best race lap rather than a theoretical lap; practice/
  qualifying/hotlap keep their own philosophies.
- End-of-session summary screen (0.1.138) and a full session history browser
  (0.1.139) with lap tables, standings, flag colours, all-time combo records and
  two-tap delete.
- Race-engineer coaching notes, later made track-aware — contacts and
  track-limits placed against labelled corners with severity-coloured minimap
  thumbnails (0.25.0–0.29.0), and within-session progression coaching that reads
  a session as an ordered story (0.55.0).
- Driver debrief (0.6.0), pre-session "NEXT GOAL" cards (0.3.0), focus-driven
  sessions (0.35.0) and closed-loop tracked objectives scored met/missed/open
  (0.56.0–0.64.0), all tuned to the session type (0.62.0).
- First-person driving journal (0.8.0), progressively richer and less repetitive
  (0.47.0–0.57.0), plus real circuit names and locations (0.49.0).
- Authenticated read/write LAN API (0.7.0): a pairing token gates every
  endpoint, and companion uploads (e.g. imported sessions) are validated and
  indexed.

### Achievements & driver profile
- Career-wide achievements/badges computed deterministically from the archive,
  so the collection is retroactive and identical on the Pi and web (0.9.0), with
  more milestone/craft/racecraft badges and a tap-through trophy detail that
  doubles as a goals board (0.13.0).
- Shared `sessionlog.career`: recent-form grade + trend (0.38.0) and six
  "chase statistics" personal records (0.46.0).
- Driver profile screen on the Pi (0.46.0), profile synced from the web
  companion with a customisable helmet avatar (0.54.0), and a home menu
  redesigned around the last game + a driver-profile hero card (0.52.0).

### Track recorder & circuit maps
- Track recorder mode (0.14.0): a driver-armed state machine that traces left
  edge → right edge → racing line (median-averaged over attempts) → optional pit
  lane, capturing start/finish and sector boundaries automatically; never a
  driven session (no logging/PBs/achievements).
- Explicit START button so recording can begin on the first flying lap (0.16.0);
  live debug readout confirmed the F1 Motion feed on real hardware (0.15.0).
- Extensive pit-lane capture work (0.21.x): follows the slip-roads to their true
  merge, excises the garage box, removes doubling-back spurs, snaps ends onto the
  line, and handles pit lanes that run under the circuit via the pit limiter.
- Track file format with shared circuit geometry and per-car-class racing lines +
  gears (0.22.0, 0.33.0), labelled corner/straight/complex sections, provenance
  metadata (0.23.0), and a cosmetic map orientation (0.67.0).
- Editing an existing map: re-drive a single line or add a pit lane later
  (0.19.0). A track-sync API and a standalone offline map editor (moved to the
  separate ShfonicDashTracks repo).
- Racing-line coaching (0.30.0): per-lap offset profiles drive off-line engineer
  notes, a player-vs-racing minimap, corner-line goals and an "On the Line"
  achievement; incidents placed on the lap's own driven line (0.61.0).
- A zoomable browser session line viewer overlaying every lap vs the racing line,
  with incident markers, sectors and smoothing (0.41.0–0.42.0).

### Web companion
- A phone-browser mirror served by the Pi under `/app`, for drivers without the
  native companion (0.63.0): driver profile, session list, records-style
  drill-down, and a companion-fidelity session detail with lap tables, adaptive
  charts, circuit minimaps and engineer notes — a third renderer over the same
  `sessionlog` engine.
- QR pairing with cookie auth (a `?key=` sets an HttpOnly session cookie; the
  JSON/CSV API stays Bearer-only) via a vendored pure-stdlib QR encoder; a
  COMPANION pill on the game menu; and an OFF / MENU / ALWAYS lifetime setting so
  a Pi 3 never runs the server during gameplay.
- Companion-fidelity redesign (0.65.0–0.66.0): driver-hub home with a real
  helmet avatar, editable driver profile, sessions with sub-tabs and a combo
  driver-profile repeatability panel, trophies gallery with per-badge detail,
  journal, settings and an embedded track editor + line viewer.
- Restyled end-to-end on the shfonic design system — IBM Plex Mono, oklch
  palette, flush border-led layout — with corner-thumbnail engineer notes, a
  dedicated Share screen that works over plain HTTP, and canonical shared
  driver-identity and AI-brief modules (0.67.0).

### Accessibility & UX
- Six themes including a Light theme (0.39.0) and a High Contrast preset, plus a
  colour-blind-safe accent mode; metric/imperial units throughout.
- Pause overlay and stream-silence pause detection (PC2 stops broadcasting when
  paused); a race-end "safe to exit" results banner (0.1.134).
- Menu quality-of-life: enable/disable games (0.5.0), a milestone panel, a SYNC
  pill with a waiting-to-download badge (0.1.132), a power-button sheet
  (0.46.0), and an idle screensaver to prevent LCD burn-in (0.21.0).
- Expected telemetry format shown up-front on the menu and waiting screen so a
  silent or mis-configured feed is diagnosable (0.20.0).
- Tyre compound markers wherever laps are shown, and a mid-session pit card
  (0.4.0).
- MIT License and a public-release README/SETUP restructure with a screenshots
  gallery and trademark disclaimer.
