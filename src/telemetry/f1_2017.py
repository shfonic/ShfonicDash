"""
F1 2017 (legacy Codemasters UDP) telemetry parser.

F1 2017 predates the packet-based format every later F1 game uses, so none of
`telemetry/f1_2025.py` applies: there is **no 24-byte header, no packet id and
no per-topic packets**. The game broadcasts one flat 1289-byte struct at the
configured send rate (30 Hz by default) on UDP 20777 — the same "D-BOX / UDP
output" struct F1 2015/2016 used, extended by patch 1.8. Every field is
little-endian; almost everything is a float, including values that are plainly
integers (gear, lap number, session type, track id).

Spec: the Codemasters "F1 2017 D-BOX and UDP Output Specification" forum post,
mirrored at
  https://github-wiki-see.page/m/gmaslowski/telemetry-rocks/wiki/
  SimRacing-Games:-Codemasters-F1:-2017:-UDP-Packet-1289-Structure

Layout (byte offsets):
  0    76 floats  (0..303)   — car state, session state, see the _F_* indices
  304  uint8[4]              — tyre surface temperatures, °C
  308  uint8[4]              — tyre wear, %
  312  uint8                 — tyre compound
  313  uint8                 — front brake bias, %
  314  uint8                 — fuel mix
  315  uint8                 — current lap invalid
  316  uint8[4]              — tyre damage, %
  320  uint8 x6              — wing / engine / gearbox / exhaust damage
  326  uint8                 — pit limiter on
  327  uint8                 — pit speed limit, mph
  328  float                 — session time left, s
  332  uint8                 — rev lights, %
  333  uint8                 — is spectating
  334  uint8                 — spectator car index
  335  uint8                 — number of cars in the data
  336  uint8                 — player's index into the car array
  337  CarUDPData[20]        — 45 bytes each, see the _C_* offsets (…1236)
  1237 float x13             — yaw/pitch/roll, local velocity, suspension
                               acceleration, angular acceleration (patch 1.8)

Three things the legacy format simply does not carry, and what we do instead:

* **Driver names.** The per-car struct has a `driverId` byte but the spec never
  publishes the id→name enum, so the qualifying leaderboard falls back to
  "CAR n" — the same fallback `f1_2025.py` uses for an unnamed slot.
* **Time gaps.** There is no split-time field, so `gap_ahead` / `gap_behind`
  are *estimated* from the on-track distance to the adjacent car divided by
  the player's speed (see `_estimate_gaps`). Signposted as an estimate because
  it is one: it is right on a straight and optimistic through a corner.
* **A pause flag.** Modern F1 reports `m_gameIsPaused`; this format does not.
  The session clock (`m_time`) freezes while the game is paused, so a stalled
  clock across live packets is read as paused (`_PAUSE_STALL_S`). That is what
  drives the end-of-session summary and the pre-session card. If the game
  stops broadcasting entirely while paused the heuristic simply never fires,
  which is the same behaviour as not having one.

Everything the track recorder needs *is* here: world position (offsets 16/20/24,
same Y-up frame as the modern Motion packet), lap tickover, sector index,
pit status and the pit limiter. Track maps are saved under the `f1_17` game id,
so a 2017 Silverstone is a different file from a 2025 Silverstone even though
both circuits are called "Silverstone" — which is the point, the layouts differ.

**Status: untested against a real console.** Built from the published spec; the
field offsets are arithmetically consistent with the documented 1289-byte size,
but nothing here has seen a live packet. Run with `--record` and replay the
capture to verify (see `telemetry/capture.py`).
"""

import logging
import math
import struct
import threading
import time

from telemetry.base import TelemetrySource
from telemetry.lap_delta import LapDeltaTracker
from telemetry.threaded_source import TelemetryThread
from core.telemetry_model import TelemetryData

log = logging.getLogger("f1_17")

GAME_ID = "f1_17"

_UDP_PORT = 20777

# F1 2017 (patch 1.8+). F1 2016 sends 1178 bytes — the per-car array is shorter
# and the v1.8 tail is absent, so it is rejected rather than mis-parsed.
_PACKET_SIZE = 1289
_PACKET_SIZE_2016 = 1178

# ── Leading float block ──────────────────────────────────────────────────────
# One unpack per packet rather than ~40 — this runs 30–60 times a second on a
# Pi 3. Indices are byte offset / 4.
_FLOATS = struct.Struct("<76f")

_F_TIME            = 0    # session time, s — frozen while the game is paused
_F_LAP_TIME        = 1
_F_LAP_DISTANCE    = 2
_F_TOTAL_DISTANCE  = 3
_F_POS_X           = 4
_F_POS_Y           = 5    # elevation (Y-up, as in the modern Motion packet)
_F_POS_Z           = 6
_F_SPEED           = 7    # m/s, despite the spec's "MPH" comment
_F_FORWARD_X       = 14   # world-space forward direction
_F_FORWARD_Z       = 16
_F_THROTTLE        = 29
_F_STEER           = 30
_F_BRAKE           = 31
_F_GEAR            = 33
_F_GFORCE_LAT      = 34
_F_GFORCE_LON      = 35
_F_LAP             = 36
_F_ENGINE_RATE     = 37   # RPM
_F_CAR_POSITION    = 39
_F_KERS_LEVEL      = 40   # ERS store, joules
_F_KERS_MAX_LEVEL  = 41
_F_DRS             = 42
_F_TRACTION_CTRL   = 43
_F_ABS             = 44
_F_FUEL_IN_TANK    = 45   # kg
_F_FUEL_CAPACITY   = 46
_F_IN_PITS         = 47   # 0 = none, 1 = pitting, 2 = in pit area
_F_SECTOR          = 48
_F_SECTOR1_TIME    = 49
_F_SECTOR2_TIME    = 50   # standalone S2, not cumulative
_F_TYRE_PRESSURE   = 55   # float[4] PSI, RL RR FL FR
_F_TEAM_INFO       = 59
_F_TOTAL_LAPS      = 60
_F_TRACK_SIZE      = 61   # m
_F_LAST_LAP_TIME   = 62
_F_MAX_RPM         = 63
_F_IDLE_RPM        = 64
_F_SESSION_TYPE    = 66
_F_DRS_ALLOWED     = 67
_F_TRACK_NUMBER    = 68
_F_FIA_FLAGS       = 69
_F_ERA             = 70   # 2017 (modern) or 1980 (classic cars)

# ── Trailing byte block ──────────────────────────────────────────────────────
_B_TYRE_TEMP       = 304  # uint8[4] °C, RL RR FL FR
_B_TYRE_WEAR       = 308  # uint8[4] %
_B_TYRE_COMPOUND   = 312
_B_LAP_INVALID     = 315
_B_PIT_LIMITER     = 326
_O_SESSION_LEFT    = 328  # float
_B_REV_LIGHTS      = 332  # uint8 %, the fill of the game's OWN shift-light strip
_B_NUM_CARS        = 335
_B_PLAYER_IDX      = 336

# ── Per-car array ────────────────────────────────────────────────────────────
_CARS_OFFSET = 337
_CAR_SIZE    = 45
_MAX_CARS    = 20

_CAR_FLOATS   = struct.Struct("<9f")   # worldPos[3], last, curr, best, s1, s2, lapDist
_C_BEST_LAP   = 5                      # index into the unpacked float tuple
_C_LAP_DIST   = 8
_C_CAR_POS    = 38                     # byte offsets within the car struct
_C_LAP_NUM    = 39
_C_PENALTIES  = 44

# ── Enums ────────────────────────────────────────────────────────────────────
# Gear is a float index into this list — 0 = reverse, 1 = neutral, 2 = 1st.
# (The spec leaves it undocumented; confirmed against working F1 2016/2017
# dashboards, which index exactly this table.)
_GEARS = ("R", "N", "1", "2", "3", "4", "5", "6", "7", "8")

# The legacy enum has no time-trial value of its own: Time Trial reports 0,
# the spec's "unknown" — confirmed on the real game. Since practice,
# qualifying and race all have ids, 0 in practice means TT, and `hotlap` is
# what this app calls a solo session against the clock. Anything else
# unrecognised still falls back to practice rather than resolving to no
# dashboard at all, and the raw id is logged and stored in the session CSV as
# session_type_raw either way.
_SESSION_TYPES = {0: "hotlap", 1: "practice", 2: "qualifying", 3: "race"}
_SESSION_FALLBACK = "practice"

_FIA_FLAGS = {1: "green", 2: "blue", 3: "yellow", 4: "red"}

# The published table, and it is correct — **do not "fix" this by one step.**
#
# It was shifted down by one in v0.118.2 and put back in v0.118.3, because
# 2017's tyre colours are not the ones a modern F1 viewer knows. In 2017
# purple was ULTRASOFT and red was SUPERSOFT; red only came to mean *soft*
# from 2019, when the range was cut to three dry compounds. So a 2017 car on
# red tyres reporting `1` reads like an off-by-one to anyone checking against
# the sidewalls from memory, and it is not: `1` is super soft, exactly as
# published. Verified against a real session at Sepang (red, raw 1) and
# Melbourne (purple, raw 0).
#
#   2017: ultrasoft purple · supersoft red · soft yellow · medium white
#         hard orange · intermediate green · wet blue
_COMPOUNDS = {
    0: "Ultra Soft", 1: "Super Soft", 2: "Soft", 3: "Medium",
    4: "Hard", 5: "Inter", 6: "Wet",
}

# Track names deliberately match _TRACK_ID_MAP in telemetry/f1_2025.py wherever
# the circuit is the same one, so a driver's history reads consistently across
# both games and sessionlog.circuits resolves the real circuit name for both.
# (The spec's own labels — "Texas", "Brazil", "Austria", "Mexico" — are the
# game's internal names, not circuit names.) Sepang is the one circuit F1 2017
# has that the modern games do not.
_TRACK_NAMES = {
    0:  "Melbourne",
    1:  "Sepang",
    2:  "Shanghai",
    3:  "Sakhir",
    4:  "Catalunya",
    5:  "Monaco",
    6:  "Montreal",
    7:  "Silverstone",
    8:  "Hockenheim",
    9:  "Hungaroring",
    10: "Spa",
    11: "Monza",
    12: "Singapore",
    13: "Suzuka",
    14: "Abu Dhabi",
    15: "Austin",
    16: "Interlagos",
    17: "Red Bull Ring",
    18: "Sochi",
    19: "Mexico City",
    20: "Baku",
    21: "Sakhir Short",
    22: "Silverstone Short",
    23: "Austin Short",
    24: "Suzuka Short",
}

# The 2017 car and the game's classic cars are different machines — different
# lines, different gears, different everything the coaching layer reasons about
# — so they are separate car classes with separate racing-line profiles.
_CLASS_MODERN  = "formula1_2017"
_CLASS_CLASSIC = "formula1_classic"
_ERA_MODERN_MIN = 2000

# Session clock stalled this long while packets keep arriving ⇒ game paused.
# Comfortably longer than any plausible frame gap at the slowest (10 Hz) send
# rate, so a dropped packet can never read as a pause.
_PAUSE_STALL_S = 1.0

# A lap-distance reset counts as crossing the start/finish line when the car
# gave back more than half a lap and landed within this many metres of the
# line. A flashback gives back a corner or two and lands anywhere, so it does
# not match; the S/F crossing is the only thing that does both.
# `TelemetryData.driver_status` values this source reports. The legacy packet
# has no such field, but the thing it exists to mark — the car being moved
# about by the game rather than driven — is plainly visible here, and the
# session logger already refuses to fold assist readings from those frames into
# a lap (see `_DRIVING_STATUSES`). Without this, Time Trial's auto-driven
# run-up reports whatever aids the game applied while it drove the car, and the
# driver is told they used ABS they had switched off.
_STATUS_TRANSIT  = 3    # out lap / being repositioned
_STATUS_ON_TRACK = 4

_SF_CROSS_FRACTION = 0.5
_SF_CROSS_LANDING_M = 250.0

# A backwards jump in cumulative distance this large means the session was
# restarted (the clock and lap counter restart with it).
_RESTART_DROP_M = 100.0

# Minimum movement between frames before an opponent's heading is re-derived
# from its own motion — below this the direction is noise, so the last good
# heading is held.
_HEADING_MIN_MOVE_M = 0.3

# Speed floor for the gap estimate, m/s (~36 km/h). Dividing a distance by a
# near-zero speed produces a meaningless gap of minutes.
_GAP_MIN_SPEED_MS = 10.0


def _rl_rr_fl_fr_to_fl_fr_rl_rr(values):
    """The legacy wheel arrays are ordered RL, RR, FL, FR; `TelemetryData`
    is FL, FR, RL, RR throughout."""
    return (values[2], values[3], values[0], values[1])


def _decode_gear(raw: float) -> str:
    idx = int(raw)
    return _GEARS[idx] if 0 <= idx < len(_GEARS) else "N"


class F12017Telemetry(TelemetrySource):
    """Receives F1 2017 legacy UDP packets and populates TelemetryData."""

    def __init__(self, port: int = _UDP_PORT, debug: bool = False,
                 record_path: str | None = None):
        self._port = port
        self._debug = debug
        self._record_path = record_path
        self._recorder = None
        self._lock = threading.Lock()
        self._data = TelemetryData(game=GAME_ID, car_class=_CLASS_MODERN)
        self._thread: TelemetryThread | None = None

        # ── UDP-thread-only state (never touched from read()) ────────────
        self._session_key: tuple | None = None   # (session type, track, era)
        self._prev_total_dist = 0.0
        self._prev_lap_num    = 0
        self._prev_sector     = 0
        self._prev_in_pits    = 0
        self._prev_penalties  = -1   # -1 = no reading yet (see _update_lap_state)
        # Time Trial leaves m_lap at 0 for the whole run, so the lap counter
        # has to be kept here instead — see _lap_number().
        self._lap_offset      = 0
        self._prev_lap_dist   = 0.0
        self._crossed_sf      = False   # has this attempt reached the line yet?
        self._sf_logged       = 0
        self._best_s1 = 0.0
        self._best_s2 = 0.0
        self._best_s3 = 0.0
        self._best_lap = 0.0
        self._current_delta = 0.0
        self._delta_tracker = LapDeltaTracker()
        # Fuel burn: the legacy format has no "laps remaining" field, so it is
        # derived from what the last lap actually cost.
        self._fuel_at_lap_start = 0.0
        self._fuel_per_lap = 0.0
        # Pause detection
        self._last_clock = -1.0
        self._last_clock_at = 0.0
        self._paused = False
        # Opponent headings, derived from their own motion (not in the packet)
        self._car_headings: dict = {}
        self._car_prev_pos: dict = {}
        self._pending_events: list = []
        self._size_warned: set = set()
        # ── Empirical-mapping diagnostics ────────────────────────────────
        # The published spec is known to carry errors, and two of its enums
        # (session type, tyre compound) cannot be checked without driving the
        # game. These log the RAW value beside what it decoded to, once per
        # distinct value, so one ordinary session leaves the answer in
        # logs/dashboard.log — no capture, no debug build. Same reasoning as
        # the session_type_raw / team_id_raw columns in the session CSV.
        self._logged_session_raw = None
        self._logged_compound_raw = None
        self._logged_assists = None
        self._rev_buckets: set = set()

    # ── TelemetrySource interface ────────────────────────────────────────

    def connect(self):
        if self._record_path:
            from telemetry.capture import PacketRecorder
            self._recorder = PacketRecorder(self._record_path, game=GAME_ID,
                                            port=self._port)
        self._thread = TelemetryThread(self._on_packet, port=self._port,
                                       recorder=self._recorder)
        self._thread.start()
        log.info(f"Listening on UDP port {self._port} (F1 2017 legacy format)")

    def read(self) -> TelemetryData:
        with self._lock:
            snap = self._data.__class__(**self._data.__dict__)
            # Hand the incident buffer to exactly one snapshot.
            snap.events = self._pending_events
            self._pending_events = []
            return snap

    def disconnect(self):
        if self._thread:
            self._thread.stop()
            self._thread = None
        if self._recorder:
            self._recorder.close()
            self._recorder = None
        log.info("Disconnected")

    # ── Packet handling ──────────────────────────────────────────────────

    def _warn_size(self, size: int) -> None:
        """Explain an unusable packet once per distinct size — a 1178-byte
        stream is the single most likely misconfiguration (UDP Format set to
        2016), and silence would leave the driver staring at an empty dash."""
        if size in self._size_warned:
            return
        self._size_warned.add(size)
        if size == _PACKET_SIZE_2016:
            log.warning("Received a 1178-byte packet: the game is set to UDP "
                        "Format 2016. Set it to 2017 (patch 1.8 or later).")
        else:
            log.warning(f"Ignoring {size}-byte packet "
                        f"(expected {_PACKET_SIZE} for the F1 2017 format)")

    def _on_packet(self, data: bytes):
        # Stamped before the size check: a 2016-format stream is the wrong
        # size and still proves the game is sending, which is all
        # last_packet_time answers.
        self._last_packet = time.monotonic()
        if len(data) != _PACKET_SIZE:
            self._warn_size(len(data))
            return
        try:
            self._parse(data)
        except (struct.error, IndexError, ValueError):
            pass
        except Exception as exc:
            log.exception(f"Unhandled error parsing packet: {exc}")

    def _restart_lap_state(self) -> None:
        """The same session started over — a Time Trial lap restart, mostly.

        Deliberately *keeps* the best lap, the best sectors and the delta
        tracker's reference lap. Restarting is how Time Trial is driven: the
        driver takes attempt after attempt at the same lap, and the reference
        they are chasing is the whole point of the screen. Wiping it on every
        restart would leave the delta permanently blank — which is precisely
        what the full reset below used to do here.
        """
        self._prev_sector    = 0
        self._prev_in_pits   = 0
        self._lap_offset     = 0
        self._prev_lap_num   = 0
        self._prev_lap_dist  = 0.0
        self._crossed_sf     = False
        self._delta_tracker.discard_profile()   # not reset(): keep the reference
        self._current_delta  = 0.0
        self._fuel_at_lap_start = 0.0

    def _reset_session(self) -> None:
        """Clear everything accumulated within one session."""
        self._restart_lap_state()
        self._prev_penalties = -1
        self._best_s1 = self._best_s2 = self._best_s3 = 0.0
        self._best_lap = 0.0
        self._delta_tracker.reset()
        self._fuel_per_lap = 0.0
        self._car_headings.clear()
        self._car_prev_pos.clear()
        self._rev_buckets.clear()
        self._sf_logged = 0
        with self._lock:
            d = self._data
            d.best_lap = 0.0
            d.last_lap = 0.0
            d.delta = 0.0
            d.participants = []
            d.opponents_pos = []

    def _parse(self, data: bytes) -> None:
        f = _FLOATS.unpack_from(data, 0)

        session_int = int(f[_F_SESSION_TYPE])
        track_int   = int(f[_F_TRACK_NUMBER])
        era         = f[_F_ERA]
        total_dist  = f[_F_TOTAL_DISTANCE]

        # New session, or the same session restarted (the cumulative distance
        # jumps backwards). There is no session UID in this format.
        key = (session_int, track_int, int(era))
        if key != self._session_key:
            if self._session_key is not None:
                log.info(f"New session: type={session_int} track={track_int} "
                         f"era={int(era)}")
                self._reset_session()
            self._session_key = key
        elif total_dist < self._prev_total_dist - _RESTART_DROP_M:
            log.info("Session restarted (distance reset) — new attempt, "
                     "best lap and reference kept")
            self._restart_lap_state()
        self._prev_total_dist = total_dist

        player_idx = data[_B_PLAYER_IDX]
        num_cars   = data[_B_NUM_CARS]

        paused = self._update_pause(f[_F_TIME])
        cars   = self._parse_cars(data, player_idx, num_cars, paused)
        lap_state = self._update_lap_state(f, cars, paused)

        self._publish(f, data, cars, lap_state, paused,
                      session_int, track_int, era, num_cars)

    # ── Pause detection ──────────────────────────────────────────────────

    def _update_pause(self, clock: float) -> bool:
        """The sim clock stands still while the game is paused; packets keep
        coming. Anything else (clock advancing, or first packet) is running."""
        now = time.monotonic()
        if clock != self._last_clock:
            self._last_clock = clock
            self._last_clock_at = now
            self._paused = False
        elif not self._paused and now - self._last_clock_at >= _PAUSE_STALL_S:
            self._paused = True
        return self._paused

    # ── Per-car array ────────────────────────────────────────────────────

    def _parse_cars(self, data: bytes, player_idx: int, num_cars: int,
                    paused: bool) -> dict:
        """Everything read out of CarUDPData[20]: the player's own best lap and
        penalty count, the opponents' positions for the spotter, and the
        leaderboard rows."""
        opponents = []
        participants = []
        player_best = 0.0
        player_penalties = 0
        player_progress = None
        others_progress = []

        count = min(num_cars, _MAX_CARS) if num_cars else _MAX_CARS
        for idx in range(count):
            base = _CARS_OFFSET + idx * _CAR_SIZE
            if base + _CAR_SIZE > len(data):
                break
            cf = _CAR_FLOATS.unpack_from(data, base)
            x, _y, z = cf[0], cf[1], cf[2]
            best     = cf[_C_BEST_LAP]
            lap_dist = cf[_C_LAP_DIST]
            position = data[base + _C_CAR_POS]
            lap_num  = data[base + _C_LAP_NUM]

            if idx == player_idx:
                player_best = best
                player_penalties = data[base + _C_PENALTIES]
                player_progress = (lap_num, lap_dist)
            else:
                # An empty grid slot is all-zero; a car genuinely on the S/F
                # line still carries a position, which an empty slot does not.
                if position == 0 and x == 0.0 and z == 0.0:
                    continue
                opponents.append({
                    "idx": idx, "x": x, "z": z,
                    "yaw": self._opponent_heading(idx, x, z, paused),
                })
                others_progress.append((position, lap_num, lap_dist))

            if position > 0:
                participants.append({
                    "position":  int(position),
                    # No driver-id→name enum is published for this format.
                    "name":      f"CAR {idx + 1}",
                    "best_lap":  best if best > 0 else 0.0,
                    "race_number": 0,
                    "race_time": 0.0,
                    "team_colour": None,
                })

        participants.sort(key=lambda p: p["position"])
        return {
            "opponents": opponents,
            "participants": participants,
            "player_best": player_best,
            "player_penalties": player_penalties,
            "player_progress": player_progress,
            "others_progress": others_progress,
        }

    def _opponent_heading(self, idx: int, x: float, z: float,
                          paused: bool) -> float:
        """Each opponent's heading, derived from where it has moved since the
        last frame — the legacy per-car struct carries a position but no
        orientation, and the spotter draws cars, not dots. Held through a
        pause and through anything too small to be motion rather than noise."""
        prev = self._car_prev_pos.get(idx)
        self._car_prev_pos[idx] = (x, z)
        if prev is None or paused:
            return self._car_headings.get(idx, 0.0)
        dx, dz = x - prev[0], z - prev[1]
        if dx * dx + dz * dz >= _HEADING_MIN_MOVE_M ** 2:
            # Same convention as the player's heading: 0 faces +Z, increasing
            # toward +X, so forward = (sin h, cos h).
            self._car_headings[idx] = math.atan2(dx, dz)
        return self._car_headings.get(idx, 0.0)

    def _estimate_gaps(self, cars: dict, speed_ms: float, track_size: float,
                       session_type: str) -> tuple:
        """(ahead, behind) in seconds — *estimated*. The legacy format has no
        split times, so this is the on-track distance to the adjacent car
        divided by the player's own speed. Right on a straight, optimistic
        through a corner; better than a permanently blank readout, and never
        written to the session log.

        Races only. In practice and qualifying the field is strewn around the
        circuit on unrelated laps, so "the car 200 m up the road" is not a gap
        to anybody — the modern game reports nothing there either.
        """
        player = cars["player_progress"]
        if session_type != "race" or not player or track_size <= 0:
            return 0.0, 0.0
        p_lap, p_dist = player
        mine = p_lap * track_size + p_dist
        speed = max(speed_ms, _GAP_MIN_SPEED_MS)

        best_ahead = best_behind = None
        for _pos, lap, dist in cars["others_progress"]:
            delta = (lap * track_size + dist) - mine
            if delta > 0:
                if best_ahead is None or delta < best_ahead:
                    best_ahead = delta
            elif delta < 0:
                if best_behind is None or delta > best_behind:
                    best_behind = delta
        ahead  = best_ahead / speed if best_ahead is not None else 0.0
        behind = -best_behind / speed if best_behind is not None else 0.0
        return round(ahead, 3), round(behind, 3)

    # ── Lap / sector / delta tracking ────────────────────────────────────

    def _lap_number(self, raw_lap: int, lap_dist: float, in_pits: bool,
                    track_size: float, last_lap: float) -> int:
        """The lap number to publish: the game's own, plus any crossings it
        slept through.

        Observed on the real game: a Time Trial crossing of the line where the
        lap clock and distance both reset but `m_lap` stayed at 0. `LapTracker`
        reads a completed lap from that number ticking, so a crossing it sleeps
        through reads as a mid-lap flashback instead — and the lap after it is
        never recorded at all.

        Rather than replace the game's counter, this **offsets** it: every time
        the car crosses the line while `m_lap` reads 0, the offset grows by one
        and the published number is `m_lap + offset`. That holds up whether the
        counter is frozen for the whole run or merely starts late, and it keeps
        the game authoritative — a lap number going *backwards* after a
        flashback still goes backwards, because it is still `m_lap` underneath.
        In a race, practice or qualifying `m_lap` is never 0, the offset never
        grows, and none of this runs.

        It also fixes the numbering. Time Trial begins with a flying run-up to
        the line; that crossing ends no timed lap, but it does start lap 1, so
        counting it is what makes the first timed lap *lap 1* rather than lap 0.
        """
        crossed = (track_size > 0
                   and not in_pits
                   and self._prev_lap_dist - lap_dist > track_size * _SF_CROSS_FRACTION
                   and lap_dist < _SF_CROSS_LANDING_M)
        # Only while the game itself reads 0 — see above. If `m_lap` were ever
        # to tick a frame *later* than the distance reset, this would credit
        # that crossing twice; the log line below is how that would show up.
        if crossed:
            self._crossed_sf = True
        if crossed and raw_lap == 0:
            self._lap_offset += 1
            if self._sf_logged < 5:
                self._sf_logged += 1
                log.info("S/F crossing with m_lap standing at 0 — counting it "
                         "as lap %s (dist %.1f→%.1f of %.0f m, last_lap=%.3f)",
                         self._lap_offset, self._prev_lap_dist, lap_dist,
                         track_size, last_lap)
        self._prev_lap_dist = lap_dist
        return raw_lap + self._lap_offset

    def _update_lap_state(self, f, cars: dict, paused: bool) -> dict:
        """Sector flags, live delta and the derived fuel-per-lap figure.

        Mirrors the equivalent block in `f1_2025._parse_lap` — the inputs are
        the same quantities under different names, so the behaviour (and its
        reasons) should match rather than diverge."""
        sector   = int(f[_F_SECTOR])
        lap_dist = f[_F_LAP_DISTANCE]
        lap_num  = self._lap_number(int(f[_F_LAP]), lap_dist,
                                    f[_F_IN_PITS] > 0, f[_F_TRACK_SIZE],
                                    f[_F_LAST_LAP_TIME])
        curr     = f[_F_LAP_TIME]
        last     = f[_F_LAST_LAP_TIME]
        in_pits  = int(f[_F_IN_PITS])
        fuel     = max(0.0, f[_F_FUEL_IN_TANK])

        sector1     = f[_F_SECTOR1_TIME]
        sector2_raw = f[_F_SECTOR2_TIME]
        # TelemetryData's sector2_time is cumulative at the end of S2.
        sector2 = (sector1 + sector2_raw
                   if sector1 > 0 and sector2_raw > 0 else 0.0)

        # Pit transitions — stop recording, keep the reference lap.
        if self._prev_in_pits == 0 and in_pits != 0:
            self._delta_tracker.discard_profile()
            self._current_delta = 0.0
        elif self._prev_in_pits != 0 and in_pits == 0:
            self._delta_tracker.discard_profile()
            self._current_delta = 0.0

        # Flashback: the lap counter went backwards, or lap distance did.
        if lap_num < self._prev_lap_num:
            self._delta_tracker.discard_profile()
        elif (in_pits == 0 and lap_num == self._prev_lap_num
                and self._delta_tracker.trim_flashback(lap_dist)):
            self._current_delta = 0.0

        s1_flag = s2_flag = s3_flag = None   # None = leave the last value

        if self._prev_sector == 0 and sector == 1 and sector1 > 0 and in_pits == 0:
            if self._best_s1 > 0:
                self._current_delta = sector1 - self._best_s1
            is_pb = self._best_s1 == 0 or sector1 < self._best_s1
            s1_flag = "purple" if is_pb else "green"
            if is_pb:
                self._best_s1 = sector1

        if (self._prev_sector == 1 and sector == 2
                and sector2_raw > 0 and in_pits == 0):
            if self._best_s2 > 0:
                self._current_delta = sector2 - (self._best_s1 + self._best_s2)
            is_pb = self._best_s2 == 0 or sector2_raw < self._best_s2
            s2_flag = "purple" if is_pb else "green"
            if is_pb:
                self._best_s2 = sector2_raw

        lap_completed = lap_num > self._prev_lap_num > 0 and last >= 1.0
        if lap_completed:
            s3 = last - sector2 if sector2 > 0 and last > sector2 else 0.0
            if s3 > 0:
                is_pb = self._best_s3 == 0 or s3 < self._best_s3
                s3_flag = "purple" if is_pb else "green"
                if is_pb:
                    self._best_s3 = s3
            finished = self._delta_tracker.finish_lap()
            is_best = self._best_lap == 0 or last < self._best_lap
            if is_best:
                self._best_lap = last
                self._delta_tracker.set_reference(finished)
            # Fuel burn for the lap just completed — the legacy format has no
            # "laps remaining" field, so it is derived from what a lap costs.
            if self._fuel_at_lap_start > fuel > 0:
                self._fuel_per_lap = round(self._fuel_at_lap_start - fuel, 3)
            self._fuel_at_lap_start = fuel
        elif self._fuel_at_lap_start == 0.0 and fuel > 0:
            self._fuel_at_lap_start = fuel

        # Penalty events — the only incident this format reports. The per-car
        # penalty byte is cumulative seconds, so a rise is a fresh penalty.
        # The first reading only establishes the baseline: joining a session
        # that already carries penalties must not report them as new.
        penalties = cars["player_penalties"]
        if self._prev_penalties >= 0 and penalties > self._prev_penalties:
            added = penalties - self._prev_penalties
            with self._lock:
                self._pending_events.append({
                    "type": "penalty",
                    "detail": f"+{added}s time penalty",
                    "lap_num": lap_num,
                    "lap_time": round(curr, 3),
                    "distance": round(lap_dist, 1),
                })
        self._prev_penalties = penalties

        self._prev_sector  = sector
        self._prev_lap_num = lap_num
        self._prev_in_pits = in_pits

        # Live delta against the reference lap.
        if lap_dist > 0 and curr > 0 and in_pits == 0 and not paused:
            self._delta_tracker.record_point(lap_dist, curr)
            if not lap_completed:
                live = self._delta_tracker.live_delta(lap_dist, curr)
                if live is not None:
                    self._current_delta = live

        return {"s1_flag": s1_flag, "s2_flag": s2_flag, "s3_flag": s3_flag,
                "sector2": sector2, "lap_completed": lap_completed,
                "lap_number": lap_num}

    # ── Empirical-mapping diagnostics ────────────────────────────────────

    def _log_unknowns(self, session_int: int, compound_raw: int,
                      rpm: int, max_rpm: int, idle_rpm: int,
                      rev_pct: float, tc_raw: float = 0.0,
                      abs_raw: float = 0.0) -> None:
        """Leave the raw values for the two enums the spec can't be trusted on,
        plus a rev calibration curve, in the ordinary app log.

        Each fires once per distinct value per session, so a normal drive costs
        a handful of lines and answers questions that otherwise need a capture:
        which raw id Time Trial really reports, which byte really means which
        compound, and whether `m_engineRate` / `m_max_rpm` are the units the
        spec claims (the rev lines pair the game's own shift-light percentage
        with the rpm reading at the same instant, so the two can be compared
        directly instead of argued about).
        """
        if session_int != self._logged_session_raw:
            self._logged_session_raw = session_int
            log.info("Session type raw=%s → %s", session_int,
                     _SESSION_TYPES.get(session_int,
                                        _SESSION_FALLBACK + " (unmapped)"))
        if compound_raw != self._logged_compound_raw:
            self._logged_compound_raw = compound_raw
            log.info("Tyre compound raw=%s → %r  (2017 colours: ultrasoft "
                     "PURPLE, supersoft RED, soft YELLOW — not the modern "
                     "ones)", compound_raw,
                     _COMPOUNDS.get(compound_raw, ""))
        # The driver aids, reported raw. The spec says traction control is
        # 0–2 and ABS 0/1, but ABS has been seen reading on with the assist
        # off, and the published F1 2017 tables have already been wrong once
        # (the tyre compounds looked wrong and were right; this may be the
        # reverse). So the raw float goes in the log beside what it decoded to,
        # and nothing is "corrected" until a drive says what it should be.
        assists = (round(tc_raw, 3), round(abs_raw, 3))
        if assists != self._logged_assists:
            self._logged_assists = assists
            log.info("Assists raw: traction_control=%s → tc_level %s, "
                     "anti_lock_brakes=%s → abs_level %s  (check against the "
                     "assists actually set in the game)",
                     assists[0], max(0, int(tc_raw)),
                     assists[1], max(0, int(abs_raw)))
        if rev_pct >= 0.0:
            bucket = int(rev_pct * 4 + 0.5)        # 0 / 25 / 50 / 75 / 100 %
            if bucket not in self._rev_buckets:
                self._rev_buckets.add(bucket)
                log.info("Rev lights %d%%: rpm=%s max_rpm=%s idle_rpm=%s "
                         "(rpm/max=%.3f)", bucket * 25, rpm, max_rpm, idle_rpm,
                         rpm / max_rpm if max_rpm else 0.0)

    # ── Publish ──────────────────────────────────────────────────────────

    def _publish(self, f, data: bytes, cars: dict, lap_state: dict,
                 paused: bool, session_int: int, track_int: int, era: float,
                 num_cars: int) -> None:
        speed_ms     = f[_F_SPEED]
        track_size   = f[_F_TRACK_SIZE]
        kers_max     = f[_F_KERS_MAX_LEVEL]
        session_type = _SESSION_TYPES.get(session_int, _SESSION_FALLBACK)
        raw_lap_now  = int(f[_F_LAP])

        tyre_temp = _rl_rr_fl_fr_to_fl_fr_rl_rr(
            tuple(float(data[_B_TYRE_TEMP + i]) for i in range(4)))
        tyre_wear = _rl_rr_fl_fr_to_fl_fr_rl_rr(
            tuple(data[_B_TYRE_WEAR + i] / 100.0 for i in range(4)))
        tyre_press = _rl_rr_fl_fr_to_fl_fr_rl_rr(
            tuple(round(f[_F_TYRE_PRESSURE + i], 2) for i in range(4)))

        gap_ahead, gap_behind = self._estimate_gaps(cars, speed_ms, track_size,
                                                    session_type)
        rev_pct = max(0.0, min(1.0, data[_B_REV_LIGHTS] / 100.0))
        compound_raw = data[_B_TYRE_COMPOUND]
        self._log_unknowns(session_int, compound_raw,
                           max(0, int(f[_F_ENGINE_RATE])),
                           int(f[_F_MAX_RPM]), int(f[_F_IDLE_RPM]), rev_pct,
                           f[_F_TRACTION_CTRL], f[_F_ABS])
        fuel = max(0.0, f[_F_FUEL_IN_TANK])
        laps_left = (round(fuel / self._fuel_per_lap, 2)
                     if self._fuel_per_lap > 0 else 0.0)

        with self._lock:
            d = self._data
            d.game = GAME_ID
            d.car_class = (_CLASS_MODERN if era >= _ERA_MODERN_MIN
                           else _CLASS_CLASSIC)
            d.team_id_raw = int(f[_F_TEAM_INFO])
            d.track = _TRACK_NAMES.get(track_int, "")

            d.gear = _decode_gear(f[_F_GEAR])
            d.speed = round(speed_ms * 3.6, 1)
            d.rpm = max(0, int(f[_F_ENGINE_RATE]))
            max_rpm = int(f[_F_MAX_RPM])
            if max_rpm > 0:
                d.max_rpm = max_rpm
            # The packet carries the fill of the game's OWN shift-light strip.
            # Use it: rpm/max_rpm is a tachometer reading, and it only matches
            # the wheel's lights if the rev limiter happens to sit where the
            # game put its last LED — which here it does not.
            d.rev_lights_percent = rev_pct
            d.throttle = max(0.0, min(1.0, f[_F_THROTTLE]))
            d.brake = max(0.0, min(1.0, f[_F_BRAKE]))
            d.steer = f[_F_STEER]
            # Sign conventions for the legacy g-force fields are undocumented;
            # passed through as reported (no shipped F1 layout plots them).
            d.g_lat = f[_F_GFORCE_LAT]
            d.g_lon = f[_F_GFORCE_LON]

            d.drs_active = f[_F_DRS] > 0.5
            d.drs_available = f[_F_DRS_ALLOWED] > 0.5
            d.pit_limiter = bool(data[_B_PIT_LIMITER])
            d.in_pits = f[_F_IN_PITS] > 0
            # Driving, or being driven? Before this attempt has reached the
            # start/finish line the car is on the game's auto-driven run-up —
            # and in a race the lap counter is already past 0, so this never
            # mistakes a racing start for transit.
            on_track = (f[_F_IN_PITS] <= 0
                        and (raw_lap_now > 0 or self._crossed_sf))
            d.driver_status = _STATUS_ON_TRACK if on_track else _STATUS_TRANSIT
            d.tc_level = max(0, int(f[_F_TRACTION_CTRL]))
            d.abs_level = max(0, int(f[_F_ABS]))
            d.ers_stored_energy = (round(max(0.0, min(1.0,
                f[_F_KERS_LEVEL] / kers_max)), 3) if kers_max > 0 else 0.0)

            d.tyre_temp = tyre_temp
            d.tyre_wear = tyre_wear
            d.tyre_pressure = tyre_press
            d.tyre_compound = _COMPOUNDS.get(compound_raw, "")

            d.fuel_remaining = fuel
            d.fuel_capacity = max(1.0, f[_F_FUEL_CAPACITY])
            d.fuel_per_lap = self._fuel_per_lap
            d.fuel_laps_remaining = laps_left

            d.lap_time = max(0.0, f[_F_LAP_TIME])
            d.lap_invalid = bool(data[_B_LAP_INVALID])
            d.last_lap = max(0.0, f[_F_LAST_LAP_TIME])
            d.best_lap = max(0.0, cars["player_best"])
            d.delta = round(self._current_delta, 3)
            d.lap_number = max(0, lap_state["lap_number"])
            d.total_laps = max(0, int(f[_F_TOTAL_LAPS]))
            d.lap_distance = f[_F_LAP_DISTANCE]
            d.distance_travelled = max(0.0, f[_F_TOTAL_DISTANCE])

            d.sector = max(0, int(f[_F_SECTOR]))
            d.sector1_time = max(0.0, f[_F_SECTOR1_TIME])
            d.sector2_time = lap_state["sector2"]
            d.best_sector1 = self._best_s1
            d.best_sector2 = self._best_s2
            d.best_sector3 = self._best_s3
            for key, attr in (("s1_flag", "sector1_flag"),
                              ("s2_flag", "sector2_flag"),
                              ("s3_flag", "sector3_flag")):
                if lap_state[key] is not None:
                    setattr(d, attr, lap_state[key])

            d.position = max(0, int(f[_F_CAR_POSITION]))
            d.total_cars = int(num_cars)
            d.gap_ahead = gap_ahead
            d.gap_behind = gap_behind
            d.flag = _FIA_FLAGS.get(int(f[_F_FIA_FLAGS]), "")

            d.session_type = session_type
            d.session_type_raw = session_int
            d.session_time_remaining = max(
                0.0, struct.unpack_from("<f", data, _O_SESSION_LEFT)[0])
            d.session_elapsed = max(0.0, f[_F_TIME])
            d.game_paused = paused

            d.pos_x = f[_F_POS_X]
            d.pos_y = f[_F_POS_Y]
            d.pos_z = f[_F_POS_Z]
            # Heading from the packet's own forward vector rather than the
            # v1.8 yaw field: atan2(forward_x, forward_z) *is* the model's
            # convention (0 faces +Z, increasing toward +X) by construction,
            # so it cannot disagree with it the way an unverified yaw sign can.
            d.heading = math.atan2(f[_F_FORWARD_X], f[_F_FORWARD_Z])
            d.pos_valid = True
            d.opponents_pos = cars["opponents"]
            d.participants = cars["participants"]
