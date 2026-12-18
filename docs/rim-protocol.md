# Rim display wire protocol

How the Pi sends car state to the **steering-wheel rim display** (a Guition
ESP32-2424S012C running the firmware in the **ShfonicDashRim** repo).

The canonical copy of this file lives here, in the dashboard repo, and is
vendored into the firmware repo by `sync_shared.py` — the same arrangement
that keeps `session-log-format.md` honest with ShfonicDashCapture. **Change
it here and re-sync; never edit the vendored copy.**

---

## Shape of the thing

The rim is a renderer being told what to draw. It **never answers questions
and is never polled**; it volunteers events, which the Pi is free to ignore,
and the downlink remains the sole authority for what appears on the glass.

(This used to read "the Pi is the only talker, the rim never replies". The
uplink in §`RS` changed that, and the wording is corrected rather than
excused — but the property that mattered survives intact.)

- **It cannot get out of step.** There is no handshake to fail, no session to
  resynchronise. A rim that has missed a thousand frames is one frame from
  correct.
- **It survives being unplugged mid-race.** Reconnection is just frames
  arriving again.
- **The Pi stays in charge of what is shown.** The rim has a touch panel, but
  racing gloves do not work on capacitive glass, so view selection belongs on
  the Pi where the 7" screen and the session logic already live.

The discipline that keeps the third point true now that the rim can talk:
**the rim never changes its own screen on the strength of an event it sent.**
Local touch feedback is fine — arming a confirm, highlighting a press — but
"a session started" only ever arrives as a downlink status change. The moment
the rim holds a state the Pi does not know about, "one frame from correct"
stops being true.

Transport is a byte stream and the protocol says nothing about which one. It
runs over USB CDC today; Wi-Fi UDP later changes none of the framing below.

## Frame envelope

All three frame types share one envelope. All multi-byte integers are
**little-endian** (both ends are little-endian, so no conversion is needed).

```
offset  size  field
0       2     magic       see the table below
2       1     version     1
3       1     length      payload bytes that follow
4       N     payload
4+N     2     crc16       CRC-16/CCITT-FALSE over bytes [2 .. 4+N-1]
```

| magic | name | direction | rate | purpose |
|---|---|---|---|---|
| `SR` `0x53 0x52` | state | Pi → rim | 30 Hz | car state; the driving face |
| `SU` `0x53 0x55` | UI | Pi → rim | 4 Hz | a card with text the Pi chose |
| `RS` `0x52 0x53` | event | rim → Pi | on touch | a gesture the driver made |

`RS` deliberately does **not** begin with `'S'`. That is not symmetry for its
own sake: it makes a loopback, an echoing pty or a crossed cable physically
incapable of being parsed as a downlink frame. Do not "tidy" it to `SE`.

The CRC covers the version, the length and the payload, but **not the magic**:
the magic is a resync marker, not data, and including it would mean a reader
that has just found a magic cannot checksum what follows without re-reading
bytes it has already consumed.

### The 58-byte ceiling

`FRAME_MAX` in the firmware's `src/link.cpp` is **64**, and a frame is rejected
when `length + 6 > FRAME_MAX`. Every rim already flashed therefore has a hard
limit of a **58-byte payload, forever** — about 34 bytes of append headroom
from where version 1 stands today.

A frame beyond that does not degrade gracefully. It is treated as a false
magic and discarded byte by byte, so the rim goes **blank** rather than
showing a stale or partial reading. That is the reason text lives in its own
`SU` frame instead of being appended to the state frame: a 24-character game
name plus its length and a colour would spend most of the remaining headroom
on a field that changes once a session.

Newer firmware raises `FRAME_MAX` to 96, but the Pi must keep every frame
inside 58 bytes for as long as any older rim might be attached.

The CRC covers the version, the length and the payload, but **not the magic**:
the magic is a resync marker, not data, and including it would mean a reader
that has just found a magic cannot checksum what follows without re-reading
bytes it has already consumed.

### Why `length` exists

So version 1 firmware can accept a longer version 1 payload. A field added to
the end is a length change, not a version change: old firmware reads the
prefix it understands and ignores the rest. **Bump `version` only when the
meaning of an existing field changes** — that is the case old firmware cannot
detect and must reject.

## `SR` payload, version 1

```
offset  type  field       notes
0       u8    car         0 generic, 1 f1, 2 f1_2026, 3 f2
1       u8    gear        ASCII: 'N', 'R', '1'..'9'
2       u16   speed_kmh
4       u16   rpm
6       u8    throttle    0..255
7       u8    brake       0..255
8       u8    flags       see below
9       u8    ers_mode    0 none, 1 medium, 2 hotlap, 3 overtake
10      u8    ers_store   battery charge, 0..255 for 0..100%
11      u8    compound     0 unknown, 1 soft, 2 medium, 3 hard, 4 inter, 5 wet
12      u8    tyre_fl      core temperature, degrees C, clamped 0..255
13      u8    tyre_fr
14      u8    tyre_rl
15      u8    tyre_rr
16      i16   delta_ms     vs best lap, + slower; clamped to +/-32 s
18      u16   last_lap_cs  last lap in centiseconds, 0 = none
20      u8    position     0 = unknown
21      u8    total_cars   0 = unknown
22      u8    lap_number
23      u8    rev          revs as a fraction of the limit, 0..255
24      u8    status       which screen the rim should be on; see below
25      u16   best_lap_cs  session best in centiseconds, 0 = none yet
27      u16   theo_cs      theoretical best (sum of best sectors), 0 = unset
29      u16   to_beat_cs   best lap here from history, 0 = no history
31      u8    fuel         percent of tank; 0xFF = game does not report it
32      u8    flag         0 none, 1 green, 2 yellow, 3 red, 4 sc, 5 vsc,
                           6 blue, 7 chequered
33      u8    pit          0 none, 1 approach (entry road, before the line),
                           2 lane (in the pit lane, or limiter on)
34      u8    pit_limit    the circuit's pit limit in km/h, 0 = not reported
35      u16   time_left_s  session time remaining in seconds, 0 = none
37      i16   sc_delta_ds  SC/VSC delta in tenths of a second, + = within
                           it; -32768 = none (no SC/VSC, or not reported)
39      u8    sc_phase     0 none, 1 deployed, 2 ending ("SC in this lap" /
                           "VSC ending")
40      u8    lap_menu     0 closed, 1 choosing, 2 done (a lap was just
                           invalidated; UNDO is offered)
41      u8    menu_lap_a   choosing: the lap running; done: the lap
                           invalidated. 0xFF = none
42      u8    menu_lap_b   choosing: the last completed lap, if it can still
                           be invalidated; 0xFF = not offered
43      u8    units        bit 0 = mph, bit 1 = °F — the driver's display
                           units (SETTINGS → UNITS)
```

Total for version 1 today: **50 bytes**, 1500 B/s at 30 Hz.

`units` changes what the rim **draws**, never what it receives: speed still
arrives in km/h and tyre temperatures in °C, and every comparison and colour
threshold on the rim stays in those (the pit limit check, the tyre colours).
Only the printed number converts, so the rim and the 7" screen agree. A rim
that predates the byte reads metric, as it always did.

`sc_delta_ds` and `sc_phase` are what the cockpit screen's SC/VSC takeover
shows (`dashboard/widgets/sc_overlay.py`). The delta is the one number under
a safety car that can earn a penalty — drive faster than it and the game
hands one out — and on a wheel display it is read where the driver is
already looking. Positive means slower than the delta, which is safe; draw
it green, and red when negative. 0 is a real reading (exactly on the delta),
which is why "none" is its own value rather than zero. Both fields are
"none" outside an SC/VSC and on a formation lap, which the game reports as
an SC status but which neutralises nobody. `sc_phase` 2 is the warning that
racing is about to restart. An unknown `sc_phase` is treated as 1, since the
`flag` byte already says there is a safety car out.

Unlike the pit readout, this is **not a takeover on the rim**: speed and
gear still matter behind a safety car. Where the firmware puts the delta is
its call; the Pi only says what it is.

`time_left_s` is for the stopped-car screen. In a practice or qualifying
garage the session clock is the number you keep checking, and "IN THE
GARAGE" is the one thing you already know — so the clock takes the caption
whenever it is non-zero. 0 means the game reports no clock (a lap-count
race, a time trial), and the caption stays.

`pit` is **decided by the Pi**, from `core/pit_approach.py`. The point of it
is phase 1: the game's own pit flag is raised at the pit entry line, which
is where the speeding penalty is handed out, so a rim waiting for it would
light up too late to help. The Pi measures the car against the recorded
track map's pit lane and says "approach" from the moment the car commits to
the slip road. The rim could not do that itself — it has no map — and the
limiter bit (`flags` bit 6) only says what the driver has already done.

`pit_limit` is reported rather than assumed because it differs by circuit
(60 or 80 km/h). 0 means the game did not say: draw the speed plainly
rather than colour it against a guessed limit, because a confident wrong
red or green is worse than none.

An unknown `pit` value is treated as 0. Like an unknown flag, a state this
firmware cannot name must not change the screen.

`flag` is **already decided**. The Pi sends what its `FlagAlert` settled
on, not the raw field, and that is what gives the rim "green is an event"
for nothing: F1 reports green for the whole time nothing is wrong, so a rim
driven off the raw value would sit permanently green and the colour would
stop meaning anything. The rim is told when green is *waved*, and it stops
being told a few seconds later.

The Pi reads the verdict the cockpit screen just drew rather than running
its own copy — `FlagAlert.update()` is a state machine that owns the green
timer, so two callers would give the wheel and the screen different answers.

An unknown value draws nothing. A newer Pi naming a flag this firmware
cannot must not pick a colour at random.

`fuel` is a proportion rather than a mass, because the rim draws it as a
ring and a ring can only show a fraction of something; kilograms belong on
the 7" screen, which has room to say what the number means.

**0xFF is not zero, and the difference is the whole point.** A ring drawn
empty says "you are out of fuel"; no ring at all says "this car has no such
reading". Same distinction that hides the hybrid ring on an F2 car rather
than drawing it flat.

The middle ring therefore carries charge on a hybrid and fuel on everything
else. That is one slot with two meanings, which would normally be a trap —
it is safe here because a car has one or the other and never both, and
because the chips below say which kind of car it is before you have read
either. Both are amber: the 7" screen's own fuel bar is amber, and two
displays in the same car disagreeing about what a colour means is worse
than either choice of colour.

`to_beat_cs` is for the garage *before* the first lap, when `best_lap_cs` and
`theo_cs` are both still 0 and the screen would otherwise be two dashes and a
zero. At that moment the interesting number is not what the driver has done
but what they are chasing, so the rim shows this instead and labels it TO
BEAT; once a lap is set, the session's own best takes over.

It is the same figure the 7" screen's NEXT GOAL card shows as BEST HERE
(`sessionlog.goals.pre_session_goal()['prior_best']`), so the two cannot
disagree. 0 means a first visit to this combo — the rim then shows nothing
rather than a dash, because "no history" and "no lap yet" are different
facts and only one of them is worth a row.

`best_lap_cs` and `theo_cs` exist for the stopped-car screens, and both
replace things that cannot be shown there. `delta` is a live reading against
a lap you are not currently driving. `last_lap` is worse and less obviously
so: the usual way to end up stopped is to have just driven an in-lap, so
the game's "last lap" is several seconds off the pace and is the first thing
the eye lands on.

Best and theoretical both survive being stationary, and together they say
what the stint produced and what is still on the table.

`theo_cs` is the sum of the best sector 1, 2 and 3 over **clean laps only** —
the same rule as `sessionlog.pace.pace_facts()['theo']`, so the live figure
on the rim and the one in the post-session summary cannot disagree. It is 0
until every sector has been set at least once.

### `status`

```
0  LIVE            telemetry arriving, the car is being driven
1  NO_TELEMETRY    the hub is talking, the game is not
2  GARAGE          telemetry arriving, car stationary, no lap started
3  PAUSED          the game is paused or sitting in its own menus
4  MENU            the hub is on its own screens — menu, summary, debrief
```

`LIVE` is `0` so that a zeroed byte is the harmless value.

This exists because the rim previously had to infer its state from `flags`
bit 7 alone, and that bit cannot carry the distinction: **Forza and GT7
report a dead feed *as* `paused`**, so "the game is not sending" and "the
game is paused" were literally the same thing on the wire. They want
different words on a display whose whole job is to be glanceable.

`flags` bit 7 (`paused`) is **still set** whenever `status` is `PAUSED`. An
existing field never changes meaning, and firmware built against the 24-byte
payload depends on it.

`ers_store` took one half of the original reserved `u16`, which is exactly
what reserved bytes are for. Everything from `compound` onward is a genuine
**length** change — the payload grew from 12 bytes to 24 — and that is still
not a version change: firmware built against the shorter payload reads the
prefix it knows and ignores the tail, which is precisely the case `length`
was introduced for. A reader must therefore check `length >= `(what it
needs)` rather than `length == `(what it expects).

`flags` bits, LSB first:

```
0  drs_available       4  boost_available
1  drs_active          5  boost_active
2  aero_available      6  pit_limiter
3  aero_straight       7  paused
```

`car` decides which systems the rim draws, and the distinction is not
cosmetic: the 2026 regulations deleted DRS, so a 2026 car must never show a
DRS chip. F2 has DRS and no hybrid, so it shows one chip, centred.

Throttle, brake and battery charge are 0..255 rather than floats because the
rim draws them as arcs a couple of hundred pixels long — a byte is already
finer than the panel can show.

`rev` is sent pre-divided rather than sending `rpm` and `max_rpm` and
dividing on the rim. It costs one byte instead of two — it fitted in the
last reserved slot, so the payload did not have to grow at all — and it
keeps the choice of what "full revs" means on the Pi, where changing it is
a line of Python rather than a reflash. The rim draws the number it is
given.

Note this is deliberately `rpm / max_rpm` and **not** the game's own
shift-light percentage, which the cockpit screen prefers for its shift
lights. The rim's ring has to agree with the rpm figure printed inside it,
and those two sources do not agree with each other: a game's shift lights
are dark well above idle and full below the limiter.

Only F1 cars carry a battery ring. F2 is a spec series with no hybrid, so the
rim hides the ring entirely rather than drawing an empty one, which would
read as a flat battery rather than an absent system.

### The lap menu (bytes 40-42)

A double tap on the rim asks for the lap menu (`RS` event 4); the Pi opens
it **on the rim only** and says so here — the rim never opens it on its own
say-so, which keeps the rule that the downlink alone decides what is drawn.
While `lap_menu` is 1 the rim shows `INVALIDATE LAP <a>`, `INVALIDATE LAP
<b>` (only when `b` is not 0xFF) and `CANCEL`, and a tap on one sends event
5, 6 or 7. While it is 2 the rim confirms `LAP <a> INVALIDATED` and a tap
anywhere sends 8 (undo). The Pi closes it — byte back to 0 — after a few
seconds untouched, on a choice, or on cancel; the rim draws whatever the
byte says. The same menu opened on the 7" screen leaves these bytes at 0,
so it never appears on both. 0xFF rather than 0 means "none" because lap 0
is a real lap in F1 2017.

A rim that predates these bytes reads a 40-byte prefix, as `length` allows,
and never shows the menu — nor sends a double tap to ask for it.

## `SU` payload — a card the Pi wrote

Sent at **4 Hz, continuously, whether or not it changed.** Not on change:
that would break the invariant at the top of this file. A rim plugged in
after the card was sent would show nothing at all, and a rim that dropped
the single frame carrying it would stay wrong until the driver happened to
change something. 236 B/s is not a reason to give that up.

```
offset  type   field
0       u8     mode     0 NONE, 1 START card, 2 BUSY card
1       u16    colour   RGB565 — the hub's own colour for this game
3       u8     n1       bytes of line1, 0..24
4       n1     line1    ASCII 0x20..0x7E — the game name
4+n1    u8     n2       bytes of line2, 0..24
5+n1    n2     line2    ASCII — the caption
```

Maximum payload 53, maximum frame **59** — inside the ceiling above.

```
mode
0  NONE    no card; the firmware's own caption for `status` applies
1  START   the start card, and the START gesture is armed
2  BUSY    the same card without a prompt — the hub cannot act right now
```

**Why the Pi owns the words.** `platformio.ini` uses the `min_spiffs` layout
with two OTA slots precisely because reflashing a display bolted inside a
steering wheel means taking the wheel apart. A wording change should be a
line of Python, not a disassembly. So the firmware carries a default caption
per `status` — it is never wordless — and `line2` overrides it when present.

The one caption the Pi can never supply is the no-link one: by definition no
frames are arriving. That string stays firmware-owned.

`BUSY` exists so the rim can stop *lying*. While the hub is inside a blocking
sub-screen (settings, history, the game picker) it cannot see an event for
however long that screen is open, so the prompt is withdrawn rather than
left sitting there doing nothing.

## `RS` payload — an event the driver caused, and the heartbeat

Sent once per gesture. Never retried, never acknowledged.

```
offset  type  field
0       u8    event   0 none, 1 start, 2 previous game, 3 next game,
                      4 lap menu (double tap), 5 invalidate lap a,
                      6 invalidate lap b, 7 cancel the lap menu, 8 undo
1       u8    seq     a CHANGE of value is a new event
```

8 bytes total.

**Dedupe on inequality, not on increase.** A firmware reboot restarts `seq`
at 0, so a `seq > last` rule would silently swallow the first event after
every reconnect — which is exactly the moment the driver is most likely to
be pressing something. The Pi forgets `last_seq` when the port closes.

### `EVT_NONE` is the heartbeat

The rim sends `event = 0` **once a second**, carrying no instruction. It
exists because the Pi cannot otherwise tell a live link from a dead one.

When the rim resets — and on a Pi 3's shared USB current it does — the CDC
endpoint goes away, but the tty the host holds **keeps accepting writes**,
and the board may re-enumerate as a different `/dev/ttyACM*` entirely. So
`os.write()` goes on succeeding into nothing: the dashboard shows a healthy
link, and the rim sits on NO LINK TO HUB until the whole app is restarted.
Inbound bytes are the only honest evidence the far end is there.

The firmware's 5-second diagnostic print would have served, but liveness
must not rest on debug output that someone will one day quieten. Hence a
documented frame at a documented rate.

Two rules follow, one for each end:

* **The rim holds `seq` still for `EVT_NONE`.** Dedupe is on a *change* of
  `seq`, so a heartbeat that bumped it would make the next real press look
  like a repeat of a gesture nobody made.
* **The Pi never reports `EVT_NONE` as an event** — it means nothing
  happened — and reconnects after ~5 seconds of total silence, which is
  five missed beats: decisive without being twitchy on a Pi 3 that is also
  rendering at 60 fps.

The Pi stamps each accepted event with its arrival time and **discards
anything older than about 5 seconds**. A START pressed while settings has
been open for ten minutes must not launch a session the instant settings
closes. A lost event is the correct outcome for a fire-and-forget uplink;
the driver presses again.

### The silent failure mode

The firmware runs `Serial.setTxTimeoutMs(0)`, so with no reader draining the
host end its writes are **dropped on the floor**. Before the uplink existed
that only cost diagnostics. Now it means **the uplink works only because the
Pi reads the fd**. Nothing errors on either side if it stops — the driver
simply presses and nothing happens. Any future transport must preserve "the
host always drains".

Two more rules for the Pi's reader:

1. The same stream carries the firmware's periodic ASCII diagnostics. The
   magic scan discards them for free, but **never log them above DEBUG** —
   that is 200 bytes every 5 seconds into `dashboard.log`, forever.
2. **Cap the receive buffer.** Keep only the last 256 bytes after each scan,
   so a wedged or chatty firmware cannot grow memory on the Pi.

## Receiver rules

1. **Scan for a known magic.** Anything else is discarded a byte at a time.
   There is no escaping and no length-prefixed outer framing; the CRC is what
   makes a false magic safe.
2. **Reject** a frame whose version is unknown or whose CRC fails, and resume
   scanning *from the byte after the magic* — not from after the frame, whose
   length cannot be trusted if the CRC failed.
3. **Timeout.** If no valid frame arrives for **1000 ms**, the rim shows its
   own no-link screen. The Pi sends at 30 Hz whether or not anything has
   changed, so silence always means the link is gone rather than the car
   being stationary.
4. **Never infer a state you were not told.** Two rules, and they point the
   same way:
   - `length < 25` — an older Pi — derive the state from `flags` bit 7
     exactly as before.
   - An **unknown** `status` value — a newer Pi — *also* fall back to
     `flags` bit 7. Never clamp it to `LIVE`: a state this firmware does not
     understand must not be rendered as "you are driving".
5. **Treat text as hostile.** Copy `line1`/`line2` into fixed buffers with an
   explicit terminator, truncate rather than grow, and replace any byte
   outside `0x20..0x7E`. A length byte off the wire never sizes a copy.

## Compatibility

| | old firmware (`FRAME_MAX` 64) | new firmware |
|---|---|---|
| **old Pi** (24-byte payload) | works | works; state derived from `paused` |
| **new Pi** (25 bytes + `SU`) | works; `SU` discarded as a false magic, state from `paused` | full |
| **uplink** | never sent | sent; a Pi that does not read simply never sees it |

An old rim meeting a new Pi costs 59 wasted byte-drops per `SU` frame and
nothing else — its scanner sees `'S'`, then not `'R'`, drops one byte and
rescans, with no buffer build-up.

## CRC

CRC-16/CCITT-FALSE: polynomial `0x1021`, initial value `0xFFFF`, no reflection
of input or output, no final XOR.

```python
def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc
```

## Implementations

- Pi sender: [`src/core/rim_link.py`](../src/core/rim_link.py) — pure stdlib
  (`os` + `termios`), so the Pi gains no new dependency.
- Firmware receiver: `src/link.cpp` in **ShfonicDashRim**.
