"""Send car state to the steering-wheel rim display.

A 1.28" round panel on the front of the wheel, driven over a byte stream —
USB CDC today, Wi-Fi later without either end's framing changing. Wire
format: `docs/rim-protocol.md`.

**Pure stdlib on purpose.** pyserial would do this in a quarter of the lines,
but the Pi is a fixed appliance that boots straight into the dashboard, and
every dependency is one more thing to install on a fresh SD card and one more
thing that can fail to import at 50 mph. A USB CDC device is an ordinary
character device; `termios` is all that is needed to stop the line discipline
mangling binary data — which it absolutely will, since raw telemetry contains
0x0A (translated to CRLF), 0x11 and 0x13 (XON/XOFF flow control) regularly.

The sender owns a daemon thread and a single-slot mailbox. `update()` drops
the newest frame in and returns; the thread writes at a steady 30 Hz. That
decoupling matters twice over: a render loop must never block on a serial
write, and a rim unplugged mid-session must not take the dashboard with it —
the thread simply fails, closes, and retries every couple of seconds until
the device comes back.
"""
import glob
import logging
import os
import struct
import termios
import threading
import time
from collections import deque

from core.telemetry_model import shown_lap

log = logging.getLogger(__name__)

MAGIC = b"SR"
MAGIC_UI = b"SU"
# The uplink's magic deliberately does not begin with 'S'. Not symmetry for
# its own sake: it makes a loopback, an echoing pty or a crossed cable
# physically incapable of being parsed as a downlink frame.
MAGIC_EVENT = b"RS"
VERSION = 1
PAYLOAD_LEN = 44          # grows by appending; see docs/rim-protocol.md
SEND_HZ = 30.0
UI_HZ = 4.0               # the card changes rarely; see docs on stickiness
RETRY_S = 2.0

# Every frame must stay inside 58 payload bytes forever: the firmware's
# FRAME_MAX is 64 and it rejects `length + 6 > FRAME_MAX`, so an oversized
# frame is not truncated or degraded — it is read as a false magic and
# dropped, and the rim goes blank. See docs/rim-protocol.md.
PAYLOAD_MAX = 58

# Fuel is sent as a percentage of tank, with 0xFF meaning "this game does
# not say". The distinction matters: a ring drawn at zero reads as an empty
# tank, where no ring at all reads as "no such reading" — the same argument
# that hides the ERS ring on a car with no hybrid rather than drawing it
# flat.
FUEL_UNKNOWN = 0xFF

# The flag to draw, already decided. The Pi sends FlagAlert's verdict
# rather than the raw field, which is what gives the rim "green is an
# event" for free: F1 reports green for the whole time nothing is wrong,
# so a rim driven off the raw value would sit permanently green and the
# colour would stop meaning anything.
FLAG_NONE, FLAG_GREEN, FLAG_YELLOW, FLAG_RED = 0, 1, 2, 3
FLAG_SC, FLAG_VSC, FLAG_BLUE, FLAG_CHEQUERED = 4, 5, 6, 7

_FLAG_IDS = {
    "": FLAG_NONE, "green": FLAG_GREEN, "yellow": FLAG_YELLOW,
    "red": FLAG_RED, "sc": FLAG_SC, "vsc": FLAG_VSC,
    "blue": FLAG_BLUE, "chequered": FLAG_CHEQUERED,
}

# Safety car delta in tenths of a second (+ = within it), or SC_DELTA_NONE
# when there is no SC/VSC or the game does not report one — 0 is a real
# reading (exactly on the delta), so it cannot double as "absent".
SC_DELTA_NONE = -32768
# Where the SC/VSC period is. ENDING is "SC in this lap" / "VSC ending".
SC_PHASE_NONE, SC_PHASE_DEPLOYED, SC_PHASE_ENDING = 0, 1, 2
_SC_PHASE_IDS = {"deployed": SC_PHASE_DEPLOYED, "ending": SC_PHASE_ENDING}

# Which screen the rim should be on. LIVE is 0 so a zeroed byte is harmless.
#
# This exists because `flags` bit 7 could not carry the distinction: Forza
# and GT7 report a dead feed AS paused, so "the game is not sending" and
# "the game is paused" were the same thing on the wire. They deserve
# different words on a display whose whole job is to be glanceable.
RIM_LIVE, RIM_NO_TELEMETRY, RIM_GARAGE, RIM_PAUSED, RIM_MENU = 0, 1, 2, 3, 4

# Card modes for the SU frame.
UI_NONE, UI_START, UI_BUSY = 0, 1, 2

# Events the rim volunteers. The Pi is free to ignore any of them, and the
# downlink stays the sole authority for what is drawn.
EVT_NONE, EVT_START, EVT_PREV, EVT_NEXT = 0, 1, 2, 3
# The lap menu (core/lap_menu.py): a double tap on the rim asks for it, a
# tap on one of its buttons answers it. The rim draws the menu only when the
# Pi's SR frame says it is open — it never opens it on its own say-so.
EVT_LAP_MENU, EVT_INVALIDATE_THIS, EVT_INVALIDATE_LAST = 4, 5, 6
EVT_MENU_CANCEL, EVT_UNDO = 7, 8

# SR bytes 40-42: the lap menu, when it is open on the rim.
LAP_MENU_NONE, LAP_MENU_CHOOSE, LAP_MENU_DONE = 0, 1, 2
LAP_NONE = 0xFF                 # "no such lap" — lap 0 is a real lap in F1 2017

# SR byte 43: the driver's display units (SETTINGS → UNITS). Readings still
# cross the wire in km/h and °C; the rim converts only what it draws.
UNITS_MPH, UNITS_F = 1 << 0, 1 << 1

# An event older than this is dropped unheard. A START pressed while the
# settings screen has been open for ten minutes must not launch a session
# the instant settings closes; a lost event is the right outcome for a
# fire-and-forget uplink, and the driver simply presses again.
EVENT_MAX_AGE_S = 5.0

# How long the Pi will hear nothing from the rim before deciding the link
# is dead and reconnecting.
#
# This exists because `os.write()` succeeding proves nothing. When the rim
# resets — and on a Pi 3's shared USB current it does — the CDC endpoint
# goes away, but the tty the Pi holds keeps accepting writes for a while,
# and may even re-enumerate as a different /dev/ttyACM*. So the dashboard
# reported a healthy link, the pill stayed green, and the rim sat on NO
# LINK TO HUB until the whole app was restarted. Inbound bytes are the
# only honest evidence the far end is there.
#
# The rim sends EVT_NONE every second for exactly this purpose, so five
# seconds is five missed heartbeats — decisive without being twitchy on a
# Pi 3 that is also rendering at 60 fps.
LINK_SILENCE_S = 5.0

# The one line of the rim's chatter worth logging above DEBUG. The firmware
# prints it once per reset with the chip's own reason — BROWNOUT, PANIC, a
# watchdog, POWERON — which is the only thing that can settle whether a rim
# that keeps vanishing is short of power or crashing. Everything else on
# that stream is the 5 s diagnostic print and stays at DEBUG, where it
# cannot fill the Pi's card.
BOOT_MARK = b"rim boot:"

# The receive buffer never grows past this. The same stream carries the
# firmware's periodic ASCII diagnostics, and a wedged or chatty board must
# not be able to grow memory on the Pi.
RX_MAX = 256

# One line of a card. 24 is what fits across a 240 px circle at the size a
# game name wants to be, and a length byte off the wire never sizes a copy
# on the far end — see docs/rim-protocol.md.
UI_LINE_MAX = 24

_STATUS_NAMES = {
    RIM_LIVE: "live",
    RIM_NO_TELEMETRY: "no_telemetry",
    RIM_GARAGE: "garage",
    RIM_PAUSED: "paused",
    RIM_MENU: "menu",
}

# Car ids, matching docs/rim-protocol.md. The distinction is not cosmetic:
# the 2026 regulations deleted DRS, so a 2026 car must never show a DRS chip.
CAR_GENERIC, CAR_F1, CAR_F1_2026, CAR_F2 = 0, 1, 2, 3

_CAR_BY_CLASS = {
    "formula1": CAR_F1,
    "formula1_2017": CAR_F1,
    "formula1_classic": CAR_F1,
    "formula1_2026": CAR_F1_2026,
    "f2": CAR_F2,
}

# Tyre compounds, collapsed to the five the rim can colour. The games use a
# dozen names between them and the panel has room for one letter.
_COMPOUND = {
    "soft": 1, "supersoft": 1, "ultrasoft": 1, "hypersoft": 1, "c5": 1, "c4": 1,
    "medium": 2, "c3": 2,
    "hard": 3, "c2": 3, "c1": 3,
    "inter": 4, "intermediate": 4,
    "wet": 5,
}

# Where a rim turns up. The Pi gets ttyACM (CDC), the Mac gets cu.usbmodem.
_PORT_GLOBS = ("/dev/ttyACM*", "/dev/cu.usbmodem*", "/dev/ttyUSB*")


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no XOR."""
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def _clamp_u16(v) -> int:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return 0
    return 0 if v < 0 else (65535 if v > 65535 else v)


def _clamp_u8(v) -> int:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return 0
    return 0 if v < 0 else (255 if v > 255 else v)


def _compound_id(name) -> int:
    key = str(name or "").strip().lower().replace(" ", "")
    if key in _COMPOUND:
        return _COMPOUND[key]
    # F1 2026's wet-weather names (DHE/DHD) and anything unrecognised. Better
    # a blank chip than a confidently wrong colour.
    return 0


def _rev_fraction(data) -> int:
    """Revs as a fraction of the limit, for the rim's outer ring.

    Deliberately `rpm / max_rpm` and not `rev_lights_percent`, which is what
    ShiftLightsWidget rightly prefers on the cockpit screen. The two do not
    agree — a game's shift-light strip is dark well above idle and full below
    the limiter, because it is a shift cue rather than a tachometer — and the
    rim's ring sits around a printed rpm figure it has to match. A ring that
    disagrees with the number inside it is worse than either reading alone.

    An F1 engine idling at 5,000 of 12,500 puts the ring at 40% at rest.
    That is not wasted arc: it is where the engine actually is.
    """
    try:
        rpm = float(getattr(data, "rpm", 0) or 0)
        top = float(getattr(data, "max_rpm", 0) or 0)
    except (TypeError, ValueError):
        return 0
    if top <= 0:
        return 0
    return _unit_to_byte(rpm / top)


def _unit_to_byte(v) -> int:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0
    return 0 if v <= 0.0 else (255 if v >= 1.0 else int(v * 255.0))


def rgb565(colour) -> int:
    """An (r, g, b) tuple as the panel's 16-bit pixel format."""
    try:
        r, g, b = (int(c) & 0xFF for c in (colour or (0, 0, 0))[:3])
    except (TypeError, ValueError):
        return 0
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def _ascii_line(text) -> bytes:
    """One card line, sanitised for a panel that renders a 7-bit font.

    Truncated rather than wrapped, and anything outside printable ASCII
    becomes '?' rather than being dropped — a game name that silently
    loses a character reads as a typo, where a '?' reads as a limit.
    """
    out = bytearray()
    for ch in str(text or "")[:UI_LINE_MAX]:
        out.append(ord(ch) if 0x20 <= ord(ch) <= 0x7E else ord("?"))
    return bytes(out)


def encode_ui(mode: int = UI_NONE, line1: str = "", line2: str = "",
              colour=None) -> bytes:
    """A card frame: a mode, a colour and two short lines the Pi chose.

    Separate from the state frame for a hard reason rather than a tidy one:
    the firmware's FRAME_MAX caps a payload at 58 bytes forever, and text
    would spend most of the remaining headroom on a field that changes once
    a session. See docs/rim-protocol.md.
    """
    a, b = _ascii_line(line1), _ascii_line(line2)
    payload = (bytes([mode & 0xFF]) + struct.pack("<H", rgb565(colour))
               + bytes([len(a)]) + a + bytes([len(b)]) + b)
    assert len(payload) <= PAYLOAD_MAX, "a frame over the ceiling blanks the rim"
    body = bytes([VERSION, len(payload)]) + payload
    return MAGIC_UI + body + struct.pack("<H", crc16(body))


def decode_events(buf: bytes):
    """`(events, tail)` — every complete uplink frame in `buf`, and the rest.

    Pure, so the whole uplink parser is testable without a device. The
    stream it reads is not clean: the same fd carries the firmware's ASCII
    diagnostics, so most of what arrives here is noise that happens to sit
    between frames. The magic scan discards it for free, and the CRC is
    what makes a false 'RS' inside a log line safe.

    Returns `(event, seq)` pairs in arrival order. Deduplication is the
    caller's job, because it needs to survive across calls.
    """
    events = []
    i, n = 0, len(buf)
    while i + 8 <= n:
        if buf[i:i + 2] != MAGIC_EVENT:
            i += 1
            continue
        version, length = buf[i + 2], buf[i + 3]
        if version != VERSION or length != 2:
            i += 1                      # not ours; resume after the magic
            continue
        body = buf[i + 2:i + 6]
        if crc16(body) != struct.unpack("<H", buf[i + 6:i + 8])[0]:
            i += 1
            continue
        events.append((buf[i + 4], buf[i + 5]))
        i += 8
    # Keep only what might still become a frame, and never more than the cap.
    tail = buf[max(i, n - RX_MAX):]
    return events, tail


def encode_event(event: int, seq: int) -> bytes:
    """An uplink frame. Here so the tests and the firmware agree on it."""
    body = bytes([VERSION, 2, event & 0xFF, seq & 0xFF])
    return MAGIC_EVENT + body + struct.pack("<H", crc16(body))


def encode(data, status: int = RIM_LIVE, theoretical: float = 0.0,
           to_beat: float = 0.0, flag: str = "", pit: int = 0,
           lap_menu: tuple = (LAP_MENU_NONE, LAP_NONE, LAP_NONE)) -> bytes:
    """One TelemetryData snapshot, plus the screen it deserves, as a frame.

    Only the dozen fields the rim actually draws cross the wire. The rim is a
    renderer, not a second dashboard, so sending it the other seventy would
    be bandwidth spent on things it has no room to show.

    `status` travels with the data rather than in a frame of its own so the
    two can never be torn apart: a rim must never render last frame's speed
    under this frame's "paused".

    `theoretical` is passed in rather than read off `data` because it is
    accumulated session state, and TelemetryData is a per-frame snapshot —
    putting it there would be the exact thing `SessionHistory` exists to
    prevent. It comes from `SessionHistory.theoretical_best`.

    `pit` is `core.pit_approach`'s phase, decided by the manager — the map
    test that raises it before the pit entry line is not something the rim
    could do itself.

    `lap_menu` is `(state, lap_a, lap_b)` from `core.lap_menu.LapMenu.
    rim_bytes()`: choosing → this lap and last lap; done → the lap just
    invalidated. Closed unless the menu was opened on the rim.
    """
    gear = (getattr(data, "gear", "N") or "N")[:1]
    if gear not in "NR123456789":
        gear = "N"

    flags = 0
    if getattr(data, "drs_available", False):      flags |= 1 << 0
    if getattr(data, "drs_active", False):         flags |= 1 << 1
    if getattr(data, "active_aero_available", False): flags |= 1 << 2
    if getattr(data, "active_aero_mode", "") == "straight": flags |= 1 << 3
    if getattr(data, "boost_available", False):    flags |= 1 << 4
    if getattr(data, "boost_active", False):       flags |= 1 << 5
    if getattr(data, "pit_limiter", False):        flags |= 1 << 6
    # Bit 7 is still set for PAUSED even though `status` now carries it:
    # firmware built against the 24-byte payload has nothing else to read,
    # and an existing field never changes meaning.
    if getattr(data, "game_paused", False) or status == RIM_PAUSED:
        flags |= 1 << 7

    tyres = tuple(getattr(data, "tyre_temp", ()) or ()) + (0, 0, 0, 0)
    delta_ms = int(max(-32.0, min(32.0, float(getattr(data, "delta", 0.0) or 0.0))) * 1000)
    last_cs = int(max(0.0, min(655.0, float(getattr(data, "last_lap", 0.0) or 0.0))) * 100)
    best_cs = int(max(0.0, min(655.0, float(getattr(data, "best_lap", 0.0) or 0.0))) * 100)
    fuel = _fuel_pct(data)
    flag_id = _FLAG_IDS.get(str(flag or "").lower(), FLAG_NONE)
    sc_delta, sc_phase = _sc_fields(data)

    payload = struct.pack(
        "<BBHHBBBBBBBBBBhHBBBBBHHHBBBBHhBBBBB",
        _CAR_BY_CLASS.get(getattr(data, "car_class", ""), CAR_GENERIC),
        ord(gear),
        _clamp_u16(getattr(data, "speed", 0)),
        _clamp_u16(getattr(data, "rpm", 0)),
        _unit_to_byte(getattr(data, "throttle", 0.0)),
        _unit_to_byte(getattr(data, "brake", 0.0)),
        flags,
        max(0, min(3, int(getattr(data, "ers_deploy_mode", 0) or 0))),
        _unit_to_byte(getattr(data, "ers_stored_energy", 0.0)),
        _compound_id(getattr(data, "tyre_compound", "")),
        _clamp_u8(tyres[0]), _clamp_u8(tyres[1]),
        _clamp_u8(tyres[2]), _clamp_u8(tyres[3]),
        delta_ms,
        last_cs,
        _clamp_u8(getattr(data, "position", 0)),
        _clamp_u8(getattr(data, "total_cars", 0)),
        _clamp_u8(shown_lap(data)),
        _rev_fraction(data),
        status if status in _STATUS_NAMES else RIM_LIVE,
        best_cs,
        int(max(0.0, min(655.0, float(theoretical or 0.0))) * 100),
        int(max(0.0, min(655.0, float(to_beat or 0.0))) * 100),
        fuel,
        flag_id,
        pit if pit in (0, 1, 2) else 0,
        _clamp_u8(getattr(data, "pit_speed_limit", 0)),
        _clamp_u16(getattr(data, "session_time_remaining", 0)),
        sc_delta,
        sc_phase,
        *_lap_menu_bytes(lap_menu),
        _units_byte(),
    )
    assert len(payload) == PAYLOAD_LEN, "payload must match docs/rim-protocol.md"
    assert len(payload) <= PAYLOAD_MAX, "a frame over the ceiling blanks the rim"
    body = bytes([VERSION, len(payload)]) + payload
    return MAGIC + body + struct.pack("<H", crc16(body))


def _units_byte() -> int:
    """The driver's display units, as SR byte 43 — the 7" screen's own
    setting, so the two displays never disagree about what a number means."""
    from dashboard.widgets import units
    return ((UNITS_MPH if units.get_unit_system() == "imperial" else 0)
            | (UNITS_F if units.get_temp_unit() == "F" else 0))


def _lap_menu_bytes(lap_menu) -> tuple:
    state, a, b = (tuple(lap_menu) + (LAP_NONE, LAP_NONE))[:3]
    if state not in (LAP_MENU_NONE, LAP_MENU_CHOOSE, LAP_MENU_DONE):
        state = LAP_MENU_NONE
    lap = lambda v: LAP_NONE if v is None or not 0 <= int(v) < LAP_NONE else int(v)
    return state, lap(a), lap(b)


def _sc_fields(data) -> tuple:
    """(sc_delta_ds, sc_phase) — both "none" outside a real SC/VSC.

    Read off the raw `safety_car`, not the flag verdict: the verdict is what
    to *colour*, while this is whether the delta means anything. A formation
    lap reports an SC status but neutralises nobody, so it sends none.
    """
    if getattr(data, "safety_car", "") not in ("sc", "vsc"):
        return SC_DELTA_NONE, SC_PHASE_NONE
    phase = getattr(data, "safety_car_phase", "")
    if phase == "formation":
        return SC_DELTA_NONE, SC_PHASE_NONE
    delta = getattr(data, "safety_car_delta", None)
    ds = (SC_DELTA_NONE if delta is None
          else int(round(max(-3276.0, min(3276.0, float(delta))) * 10)))
    return ds, _SC_PHASE_IDS.get(phase, SC_PHASE_DEPLOYED)


def _fuel_pct(data) -> int:
    """Fuel as a percentage of tank, or FUEL_UNKNOWN.

    A proportion rather than a mass, because the rim draws it as a ring and
    a ring can only ever show a fraction of something. Kilograms belong on
    the 7" screen, which has room to say what the number means.

    Every source that reports fuel at all reports both halves, so a missing
    or zero capacity means the game does not model it — PC2 and both Forza
    titles fill these in, F1 does too, and GT7 does not.
    """
    try:
        cap = float(getattr(data, "fuel_capacity", 0.0) or 0.0)
        rem = float(getattr(data, "fuel_remaining", 0.0) or 0.0)
    except (TypeError, ValueError):
        return FUEL_UNKNOWN
    if cap <= 0.0:
        return FUEL_UNKNOWN
    return max(0, min(100, int(round(rem / cap * 100.0))))


def find_port() -> str:
    for pattern in _PORT_GLOBS:
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[0]
    return ""


def open_raw(port: str) -> int:
    """Open a CDC device and take the line discipline out of the way.

    Without this the kernel will happily turn a 0x0A in the payload into
    CRLF and swallow 0x11/0x13 as flow control, which corrupts perhaps one
    frame in ten — frequently enough to look like a flaky cable rather than
    a software mistake.
    """
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        iflag, oflag, cflag, lflag, ispeed, ospeed, cc = attrs
        iflag &= ~(termios.IXON | termios.IXOFF | termios.IXANY | termios.ICRNL |
                   termios.INLCR | termios.IGNCR | termios.ISTRIP | termios.INPCK |
                   termios.BRKINT)
        oflag &= ~termios.OPOST
        lflag &= ~(termios.ICANON | termios.ECHO | termios.ECHOE | termios.ISIG)
        cflag |= termios.CLOCAL | termios.CREAD
        cflag &= ~termios.CRTSCTS if hasattr(termios, "CRTSCTS") else cflag
        termios.tcsetattr(fd, termios.TCSANOW,
                          [iflag, oflag, cflag, lflag, ispeed, ospeed, cc])
    except termios.error:
        # Not a tty (a pipe, in tests). Raw by definition — nothing to undo.
        pass
    return fd


class RimLink:
    """Streams frames to the rim on a daemon thread, reconnecting as needed."""

    def __init__(self, port: str = ""):
        self._port = port
        self._frame = b""
        self._ui = b""          # sticky card frame, re-sent at UI_HZ
        self._rx = b""          # uplink bytes not yet a whole frame
        self._events = deque(maxlen=8)
        self._last_seq = None
        self._lock = threading.Lock()
        self._running = False
        self._thread = None
        self._fd = -1
        # Monotonic time of the last byte heard from the rim. Set on
        # connect, not at zero: a link that has just opened has not been
        # silent for the age of the universe.
        self._last_rx = 0.0
        self._text = b""        # partial ASCII line, for BOOT_MARK
        self.connected = False
        # A reconnected board starts its sequence over, so the old value
        # would make its first event look like a repeat.
        self._rx = b""
        self._last_seq = None

    @property
    def running(self) -> bool:
        """Whether the sender thread is up, mirroring `LogServer.running`.

        The link is built whether or not the driver has the rim switched
        on, so that the settings screen can start and stop it without main
        having to hand a replacement object around. "Enabled" is therefore
        this, not "the object exists".
        """
        return self._running

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="rim-link")
        self._thread.start()

    def update(self, data, status: int = RIM_LIVE,
               theoretical: float = 0.0, to_beat: float = 0.0,
               flag: str = "", pit: int = 0,
               lap_menu: tuple = (LAP_MENU_NONE, LAP_NONE, LAP_NONE)) -> None:
        """Hand over the newest state and the screen it deserves.

        Never blocks; older frames are dropped rather than queued, because a
        stale frame has no value to a display that is about to be told the
        truth again in 33 ms.

        Data and status are encoded together, in one assignment, so the
        thread can never pick up this frame's speed beside last frame's
        status.
        """
        # Switched off is switched off. Callers need no second flag to
        # check, and nothing encodes thirty frames a second for a thread
        # that is not running.
        if not self._running:
            return
        frame = encode(data, status, theoretical, to_beat, flag, pit, lap_menu)
        with self._lock:
            self._frame = frame

    def set_idle(self, status: int) -> None:
        """No telemetry to send — hold a blank frame at this status.

        The thread re-sends whatever it was last given, forever. Before this
        existed, a caller that simply stopped calling `update()` left the
        rim showing the final frame of the session: last lap's delta, the
        gear it stopped in, numbers from a car that is no longer moving.

        Pumping a blank frame from a render loop does not fix that, because
        the menu's loop is not the only thing on screen — settings, history,
        trophies, the picker and the power menu each run their own blocking
        loop, and during those nothing pumps at all. So the intent is set
        once and the thread keeps asserting it: a blocking sub-screen that
        pumps nothing for a minute is then correct for free.

        Encoded from a fresh TelemetryData, so every reading is a believable
        zero rather than a stale truth. Never transmit a number you do not
        believe, even behind a splash.
        """
        if not self._running:
            return
        from core.telemetry_model import TelemetryData
        frame = encode(TelemetryData(), status)
        with self._lock:
            self._frame = frame

    def set_ui(self, mode: int = UI_NONE, line1: str = "", line2: str = "",
               colour=None) -> None:
        """Set the card the rim should show beside its status screen.

        Sticky: the thread keeps re-sending it at a low rate rather than
        firing once on change. A rim plugged in after the card was set would
        otherwise show nothing at all, and one that dropped the single frame
        carrying it would stay wrong until the driver happened to change
        something — which is the invariant the whole protocol is built on.

        Idempotent, so a render loop can call it every frame for free.
        """
        if not self._running:
            return
        frame = encode_ui(mode, line1, line2, colour)
        with self._lock:
            self._ui = frame

    def poll_events(self, max_age_s: float = EVENT_MAX_AGE_S) -> list:
        """Drain the gestures the rim has volunteered since the last call.

        Deduplicated on a CHANGE of sequence number, not an increase: a
        firmware reboot restarts the counter at 0, and `seq > last` would
        silently swallow the first event after every reconnect — which is
        exactly when the driver is most likely to be pressing something.

        Stale events are dropped rather than queued. The menu's sub-screens
        each run their own blocking loop, so a press made while settings
        was open could otherwise fire minutes later when it closed.
        """
        now = time.monotonic()
        out = []
        with self._lock:
            while self._events:
                event, seq, at = self._events.popleft()
                if now - at > max_age_s:
                    continue
                if seq == self._last_seq:
                    continue
                self._last_seq = seq
                if event == EVT_NONE:
                    continue        # the heartbeat; nobody touched anything
                out.append(event)
        return out

    def stop(self) -> None:
        self._running = False
        t = self._thread
        if t is not None:
            t.join(timeout=1.0)
        self._close()

    # ---------------------------------------------------------------- thread

    def _note_boot(self, chunk: bytes) -> None:
        """Log the rim's boot line, which says why it last restarted.

        Split across reads as often as not, so complete lines are assembled
        before matching. The buffer is capped for the same reason `_rx` is:
        this is an unframed stream from a device that may be saying
        anything at all.
        """
        self._text = (self._text + chunk)[-RX_MAX:]
        if BOOT_MARK not in self._text:
            return
        lines = self._text.split(b"\n")
        self._text = lines[-1]
        for line in lines[:-1]:
            if BOOT_MARK in line:
                log.info("Rim display %s",
                         line.decode("ascii", "replace").strip())

    def _close(self) -> None:
        if self._fd >= 0:
            try:
                os.close(self._fd)
            except OSError:
                pass
        self._fd = -1
        self._last_rx = 0.0        # reset on the next connect
        self._text = b""
        self.connected = False
        # A reconnected board starts its sequence over, so the old value
        # would make its first event look like a repeat.
        self._rx = b""
        self._last_seq = None

    def _connect(self) -> bool:
        port = self._port or find_port()
        if not port:
            return False
        try:
            self._fd = open_raw(port)
        except OSError as e:
            log.debug("rim: cannot open %s (%s)", port, e)
            return False
        self.connected = True
        self._last_rx = time.monotonic()
        log.info("Rim display connected on %s", port)
        return True

    def _run(self) -> None:
        period = 1.0 / SEND_HZ
        ui_period = 1.0 / UI_HZ
        next_retry = 0.0
        next_ui = 0.0
        while self._running:
            if self._fd < 0:
                # Two separate things, and collapsing them into one `or`
                # was the bug that made a lost rim stay lost until the
                # dashboard was restarted: merely *waiting* for the retry
                # window also pushed the window forward by RETRY_S, while
                # the sleep below advanced the clock by 0.2 s. The deadline
                # receded faster than time passed, so `_connect` was never
                # reached a second time.
                if time.time() < next_retry:
                    time.sleep(0.2)
                    continue
                if not self._connect():
                    next_retry = time.time() + RETRY_S
                    time.sleep(0.2)
                    continue
            now = time.monotonic()
            with self._lock:
                frame = self._frame
                ui = self._ui if now >= next_ui else b""
            if ui:
                next_ui = now + ui_period
            # Drain the uplink first. The firmware writes with a zero TX
            # timeout, so with nobody reading, its frames are dropped on the
            # floor — the uplink works only because this read happens, and
            # nothing errors on either side if it stops.
            try:
                chunk = os.read(self._fd, 256)
            except BlockingIOError:
                chunk = b""                     # nothing waiting; normal
            except OSError as e:
                # The device is gone. Previously swallowed with the
                # would-block case, which is how a dead link survived here
                # unnoticed.
                log.info("Rim display read failed (%s) — will retry", e)
                self._close()
                next_retry = time.time() + RETRY_S
                continue
            if chunk:
                self._last_rx = now
                self._note_boot(chunk)
                with self._lock:
                    found, self._rx = decode_events(self._rx + chunk)
                    for event, seq in found:
                        self._events.append((event, seq, time.monotonic()))
            elif now - self._last_rx > LINK_SILENCE_S:
                # Silence is the only symptom a reset rim produces: writes
                # into the orphaned endpoint keep succeeding, so without
                # this the link looks healthy forever. See LINK_SILENCE_S.
                log.info("Rim display silent for %.0fs — reconnecting",
                         now - self._last_rx)
                self._close()
                next_retry = time.time() + RETRY_S
                continue

            if frame or ui:
                try:
                    if frame:
                        os.write(self._fd, frame)
                    if ui:
                        os.write(self._fd, ui)
                except BlockingIOError:
                    # The far end's buffer is full, not gone — it happens
                    # whenever the rim is busy rendering. Dropping this
                    # frame is free: the mailbox holds only the newest, and
                    # another is 33 ms away. Catching it alongside OSError
                    # tore down a perfectly live link.
                    pass
                except OSError as e:
                    # Unplugged mid-session, almost certainly. Drop back to
                    # retrying; the dashboard carries on regardless.
                    log.info("Rim display lost (%s) — will retry", e)
                    self._close()
                    next_retry = time.time() + RETRY_S
            time.sleep(period)
