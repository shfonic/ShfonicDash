"""Forza Motorsport Data Out telemetry source.

Supports:
  • Forza Motorsport 7  — 311-byte packets (Sled + CarDash)
  • Forza Motorsport 2023 — 331-byte packets (Sled + CarDash + MotorsportExtras)

Configure in-game: Settings → Gameplay & HUD → Data Out = On,
set IP to Pi's IP address and port to 5300.
No registration required — FM pushes packets passively while driving.

Packet formats documented at:
  https://support.forza.net/hc/en-us/articles/21742934024211-Forza-Motorsport-Data-Out-Documentation
"""
import logging
import math
import struct
import socket
import threading
import time

from core.lap_tracker import LapCompleted, LapTracker, LineCrossed, Restart, Rewind
from telemetry.base import TelemetrySource, TelemetryData
from telemetry.lap_delta import LapDeltaTracker
from telemetry.forza_rpm import RpmCalibrator
from telemetry import forza_classes
from telemetry.forza_cars import ForzaCar, load_forza_cars
from telemetry import forza_tracks

log = logging.getLogger("fm")


def _f_to_c(f: float) -> float:
    """Data Out reports tyre temperatures in FAHRENHEIT; everything here —
    the tyre widgets' cold/hot thresholds, the rim, the session log — is
    Celsius. Passed through raw, a tyre at a healthy 93 C read as 200."""
    return round((f - 32.0) * 5.0 / 9.0, 1)

_PORT = 5300

# FM7: Sled (232) + CarDash (79) = 311 bytes
_SIZE_FM7  = 311
# FM2023: Sled (232) + CarDash (79) + MotorsportExtras (20) = 331 bytes
_SIZE_FM23 = 331

# Sled + CarDash — identical across FM7 and FM2023
_FMT_BASE = (
    '<'
    'i'      # IsRaceOn        S32
    'I'      # TimestampMS     U32
    'fff'    # EngineMaxRpm, EngineIdleRpm, CurrentEngineRpm
    'fff'    # AccelerationX/Y/Z
    'fff'    # VelocityX/Y/Z
    'fff'    # AngularVelocityX/Y/Z
    'fff'    # Yaw, Pitch, Roll
    'ffff'   # NormSuspTravelFL/FR/RL/RR
    'ffff'   # TireSlipRatioFL/FR/RL/RR
    'ffff'   # WheelRotSpeedFL/FR/RL/RR
    'iiii'   # WheelOnRumbleStripFL/FR/RL/RR
    'iiii'   # WheelInPuddleFL/FR/RL/RR
    'ffff'   # SurfaceRumbleFL/FR/RL/RR
    'ffff'   # TireSlipAngleFL/FR/RL/RR
    'ffff'   # TireCombinedSlipFL/FR/RL/RR
    'ffff'   # SuspTravelMetersFL/FR/RL/RR
    'iiiii'  # CarOrdinal, CarClass, CarPerformanceIndex, DrivetrainType, NumCylinders
    'fff'    # PositionX/Y/Z
    'fff'    # Speed, Power, Torque
    'ffff'   # TireTempFL/FR/RL/RR
    'ff'     # Boost, Fuel
    'f'      # DistanceTraveled
    'fff'    # BestLap, LastLap, CurrentLap
    'f'      # CurrentRaceTime
    'H'      # LapNumber       U16
    'B'      # RacePosition    U8
    'BBBB'   # Accel, Brake, Clutch, HandBrake  U8 each
    'B'      # Gear            U8
    'b'      # Steer           S8
    'bb'     # NormalizedDrivingLine, NormalizedAIBrakeDifference  S8 each
)

# MotorsportExtras appended in FM2023 only (offset 311)
_FMT_EXTRAS = '<ffffi'   # TireWearFL/FR/RL/RR F32x4, TrackOrdinal S32

_STRUCT_BASE   = struct.Struct(_FMT_BASE)
_STRUCT_EXTRAS = struct.Struct(_FMT_EXTRAS)

assert _STRUCT_BASE.size   == _SIZE_FM7,                       f"FM base struct mismatch: {_STRUCT_BASE.size}"
assert _STRUCT_BASE.size + _STRUCT_EXTRAS.size == _SIZE_FM23,  f"FM extras struct mismatch: {_STRUCT_BASE.size + _STRUCT_EXTRAS.size}"

_CLASS_NAMES = {0: 'D', 1: 'C', 2: 'B', 3: 'A', 4: 'S1', 5: 'S2', 6: 'X'}

# Heading is taken from the car's own motion between frames rather than the
# packet's Yaw: that puts it in the model's convention by construction (0 faces
# +Z, increasing toward +X), where Yaw's zero and sign are unverified. Under
# this much movement the step is mostly noise, so the last heading is held.
_HEADING_MIN_STEP_M = 0.5

# Live delta (v0.149.0). Data Out sends no delta and no lap distance, so the
# parser measures distance into the lap from position — the recorder's
# odometer — and feeds the shared LapDeltaTracker. A step larger than this
# between packets is a teleport, not driving.
_ODO_MAX_STEP_M = 60.0
# A completed lap becomes the reference only if it is the game's own best:
# Forza leaves an invalidated lap out of BestLap, which is the only verdict
# on track limits Data Out gives.
_BEST_MATCH_S = 0.005


def _gear_str(gear: int) -> str:
    if gear == 0:
        return 'R'
    if gear == 11:
        return 'N'
    return str(gear)


class FMTelemetry(TelemetrySource):
    """Forza Motorsport 7 / 2023 Data Out UDP source."""

    def __init__(self, port: int = _PORT, record_path: str | None = None,
                 session_type: str | None = None,
                 car_classes: dict | None = None,
                 tracks_dir: str | None = None):
        self._port = port
        # Where recorded track maps live: sector lines come from the map
        # (Data Out has no sectors — see core/sector_timer.py).
        self._tracks_dir = tracks_dir
        self._sector_timer = None
        self._timer_track = None
        # The driver's own answers to "what kind of car is this?", by ordinal
        # (config.json `fm_car_classes`) — consulted after forza_classes'
        # table. Updated live by set_car_class when the card is answered.
        self._car_classes = dict(car_classes or {})
        # Data Out carries no session type (IsRaceOn only means "the car is
        # live"), so the driver picks it before the session starts — see
        # core/session_picker.py. Race when nobody said.
        self._session_type = session_type or 'race'
        self._record_path = record_path
        self._recorder = None
        self._lock = threading.Lock()
        self._data = TelemetryData()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._rpm_cal = RpmCalibrator()
        self._cars: dict[int, ForzaCar] = {}
        self._last_ordinal: int | None = None
        self._last_track: int | None = None
        self._prev_xz: tuple | None = None
        self._heading = 0.0
        self._laps = LapTracker()
        self._delta = LapDeltaTracker()
        self._odo = 0.0
        self._odo_prev: tuple | None = None
        self._lap_game_dist = 0.0
        # Laps the driver has invalidated (lap_invalidated, from the main
        # thread): never a delta reference, and the reference is dropped if
        # it came from one. Acted on in the receive thread, which owns _delta.
        self._withdrawn: set = set()
        self._ref_lap_num = None

    def set_car_class(self, ordinal: int, car_class: str) -> None:
        """The driver answered for this car: use it from the next packet."""
        self._car_classes[str(ordinal)] = car_class

    def connect(self) -> None:
        self._cars = load_forza_cars()
        if self._record_path:
            from telemetry.capture import PacketRecorder
            self._recorder = PacketRecorder(self._record_path, game="fm", port=self._port)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(('', self._port))
        self._sock.settimeout(1.0)
        self._running = True
        self._thread = threading.Thread(target=self._recv_loop, daemon=True)
        self._thread.start()
        log.info(f"Listening on UDP port {self._port}")

    def read(self) -> TelemetryData:
        with self._lock:
            return self._data

    def disconnect(self) -> None:
        self._running = False
        if self._sock:
            self._sock.close()
        if self._thread:
            self._thread.join(timeout=2.0)
        if self._recorder:
            self._recorder.close()
            self._recorder = None
        log.info("Disconnected")

    def _recv_loop(self) -> None:
        while self._running:
            try:
                raw, _ = self._sock.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                break
            # Stamped before any filtering: a packet of the wrong size still
            # proves the game is sending, which is all this answers.
            self._last_packet = time.monotonic()
            if self._recorder:
                self._recorder.write(raw)
            if len(raw) not in (_SIZE_FM7, _SIZE_FM23):
                continue
            try:
                parsed = self._parse(raw)
                with self._lock:
                    if parsed is not None:
                        self._data = parsed
                    elif self._data.game_paused is False:
                        self._data = TelemetryData(**{**self._data.__dict__, "game_paused": True})
            except Exception:
                pass

    def _parse(self, raw: bytes) -> TelemetryData | None:
        (
            is_race_on, timestamp_ms,
            engine_max_rpm, engine_idle_rpm, engine_rpm,
            accel_x, accel_y, accel_z,
            vel_x, vel_y, vel_z,
            ang_vel_x, ang_vel_y, ang_vel_z,
            yaw, pitch, roll,
            susp_fl, susp_fr, susp_rl, susp_rr,
            slip_r_fl, slip_r_fr, slip_r_rl, slip_r_rr,
            whl_fl, whl_fr, whl_rl, whl_rr,
            rumble_fl, rumble_fr, rumble_rl, rumble_rr,
            puddle_fl, puddle_fr, puddle_rl, puddle_rr,
            surf_fl, surf_fr, surf_rl, surf_rr,
            slip_a_fl, slip_a_fr, slip_a_rl, slip_a_rr,
            comb_fl, comb_fr, comb_rl, comb_rr,
            susp_m_fl, susp_m_fr, susp_m_rl, susp_m_rr,
            car_ordinal, car_class_id, car_pi, drivetrain, num_cyl,
            pos_x, pos_y, pos_z,
            speed, power, torque,
            t_fl, t_fr, t_rl, t_rr,
            boost, fuel,
            dist,
            best_lap, last_lap, cur_lap,
            race_time,
            lap_num,
            race_pos,
            accel_in, brake_in, clutch_in, handbrake_in,
            gear,
            steer,
            norm_drive, norm_ai_brake,
        ) = _STRUCT_BASE.unpack_from(raw)

        if not is_race_on:
            return None

        tyre_wear = (0.0, 0.0, 0.0, 0.0)
        track = layout = ""
        if len(raw) == _SIZE_FM23:
            w_fl, w_fr, w_rl, w_rr, track_ord = _STRUCT_EXTRAS.unpack_from(raw, _SIZE_FM7)
            tyre_wear = (round(w_fl, 3), round(w_fr, 3), round(w_rl, 3), round(w_rr, 3))
            circuit, layout, _length = forza_tracks.lookup(track_ord)
            track = forza_tracks.track_key(circuit, layout)
            if track_ord != self._last_track:
                self._last_track = track_ord
                known = "" if track_ord in forza_tracks.TRACKS else "  (UNKNOWN — add to forza_tracks.py)"
                log.info(f"track_ordinal={track_ord}  {track}{known}")

        # FM reports position in X/Z horizontal, Y up, but its X runs the
        # other way to the model's: passed through unchanged, the first real
        # recording came out mirrored. Negating X turns it the right way
        # round; heading below is derived from the corrected position, so it
        # follows. A frame at exactly the origin is the menu, not a car.
        pos_valid = not (pos_x == 0.0 and pos_y == 0.0 and pos_z == 0.0)
        pos_x = -pos_x
        if pos_valid:
            if self._prev_xz is not None:
                dx, dz = pos_x - self._prev_xz[0], pos_z - self._prev_xz[1]
                if math.hypot(dx, dz) >= _HEADING_MIN_STEP_M:
                    self._heading = math.atan2(dx, dz)
                    self._prev_xz = (pos_x, pos_z)
            else:
                self._prev_xz = (pos_x, pos_z)

        class_name = _CLASS_NAMES.get(car_class_id, '?')
        known_car = self._cars.get(car_ordinal)
        # A custom dashboard (the DeLorean, the road-car archetypes) wins;
        # then the race class — table, else the driver's answer. Unknown
        # means "ask" (core/car_class_card.py) and reads as plain "fm".
        race_class = forza_classes.class_for(car_ordinal, self._car_classes)
        if known_car and known_car.slug:
            active_car_class, class_unknown = known_car.slug, False
        elif race_class:
            active_car_class, class_unknown = race_class, False
        else:
            active_car_class, class_unknown = forza_classes.FALLBACK, car_ordinal > 0
        display_name = known_car.name if known_car else f'{class_name} {car_pi}'

        if car_ordinal != self._last_ordinal:
            self._last_ordinal = car_ordinal
            slug_tag = f" → {active_car_class}" if active_car_class != 'fm' else ""
            log.info(f"car_ordinal={car_ordinal}  {display_name}  PI={car_pi}{slug_tag}")

        d = TelemetryData(
            gear=_gear_str(gear),
            speed=round(speed * 3.6, 1),
            rpm=int(engine_rpm),
            max_rpm=self._rpm_cal.calibrate(int(engine_max_rpm), int(engine_rpm)),
            throttle=round(accel_in / 255.0, 3),
            brake=round(brake_in / 255.0, 3),
            handbrake=round(handbrake_in / 255.0, 3),
            power_w=round(power, 1),
            torque_nm=round(torque, 1),
            boost=round(boost, 2),
            # Forza reports acceleration in the car's local frame
            # (x right, y up, z forward), so these need no rotation.
            g_lat=round(accel_x / 9.80665, 3),
            g_lon=round(accel_z / 9.80665, 3),
            steer=round(steer / 127.0, 3),
            # Cumulative for the session — see fh6.py; not lap_distance.
            distance_travelled=round(dist, 1),
            lap_time=round(cur_lap, 3),
            session_elapsed=round(race_time, 3),
            last_lap=round(last_lap, 3),
            best_lap=round(best_lap, 3),
            lap_number=int(lap_num),
            position=int(race_pos),
            tyre_temp=tuple(_f_to_c(t) for t in (t_fl, t_fr, t_rl, t_rr)),
            tyre_wear=tyre_wear,
            fuel_remaining=round(fuel * 100.0, 1),
            fuel_capacity=100.0,
            fuel_per_lap=0.0,
            pos_x=round(pos_x, 2),
            pos_y=round(pos_y, 2),
            pos_z=round(pos_z, 2),
            heading=round(self._heading, 4),
            pos_valid=pos_valid,
            track=track,
            track_layout=layout,
            session_type=self._session_type,
            game='fm',
            car_class=active_car_class,
            car_ordinal=car_ordinal,
            car_class_unknown=class_unknown,
            car_name=display_name,
        )
        # Laps, flashbacks and the start/finish clock reset come from the
        # shared LapTracker (this parser keeps its own instance, as every
        # consumer does), computed once for the delta and the sectors.
        events = self._laps.update(d)
        self._update_delta(d, dist, events)
        self._update_sectors(d, events)
        return d

    def _update_sectors(self, d: TelemetryData, events: list) -> None:
        """Sector times from the track map's sector lines, if it has them."""
        if d.track != self._timer_track:
            self._timer_track = d.track
            self._sector_timer = self._load_sector_timer(d)
        if self._sector_timer is not None:
            self._sector_timer.update(d, events)

    def _load_sector_timer(self, d: TelemetryData):
        if not (self._tracks_dir and d.track):
            return None
        try:
            from core.sector_timer import SectorTimer, sector_fractions
            from sessionlog import trackmap
            trackmap.set_tracks_dir(self._tracks_dir)
            tmap = trackmap.find_map("fm", d.track)
            if not tmap:
                log.info("no track map for %s — no sector times", d.track)
                return None
            # Sector lines are shared geometry; any recorded line locates
            # them, the driven class's own when it has one.
            entry = trackmap.resolve_line(tmap, "fm", d.car_class) or {}
            line = entry.get("racing_line") or next(
                (e.get("racing_line") for e in (tmap.get("lines") or {}).values()
                 if e.get("racing_line")), None) or tmap.get("left_edge") or []
            timer = SectorTimer(line, sector_fractions(tmap))
            if timer.active:
                log.info("sector times for %s from the map's sector lines", d.track)
                return timer
        except Exception:
            log.exception("could not set up sector times for %s", d.track)
        return None

    def lap_invalidated(self, lap_num: int, invalid: bool) -> None:
        """The driver invalidated (or restored) a lap from the cockpit."""
        if invalid:
            self._withdrawn.add(lap_num)
        else:
            self._withdrawn.discard(lap_num)

    def _update_delta(self, d: TelemetryData, game_dist: float, events: list) -> None:
        """Live delta against the session's best lap."""
        if self._ref_lap_num is not None and self._ref_lap_num in self._withdrawn:
            self._delta.clear_reference()
            log.info("delta reference dropped: lap %s invalidated by the driver",
                     self._ref_lap_num)
            self._ref_lap_num = None
        for ev in events:
            if isinstance(ev, LapCompleted):
                profile = self._delta.finish_lap()
                log.info("lap %s: %.3f s, odometer %.0f m, DistanceTraveled "
                         "moved %.0f m", ev.num, ev.time, self._odo,
                         game_dist - self._lap_game_dist)
                # From the lap's first second only: a lap joined part-way
                # has an odometer that started at 0 mid-lap.
                from_start = bool(profile) and profile[0][1] <= 1.0
                if (from_start and d.best_lap > 0 and ev.num not in self._withdrawn
                        and abs(ev.time - d.best_lap) <= _BEST_MATCH_S):
                    if self._delta.set_reference(profile):
                        self._ref_lap_num = ev.num
                        log.info("delta reference: lap %s (%d points)",
                                 ev.num, len(profile))
                self._new_lap(game_dist)
            elif isinstance(ev, Rewind):
                kept = self._delta.trim_to_time(d.lap_time)
                self._odo = kept or 0.0
                self._odo_prev = None
                if kept is None:
                    self._delta.discard_profile()
            elif isinstance(ev, (Restart, LineCrossed)):
                self._delta.discard_profile()
                self._new_lap(game_dist)
                # A fresh attempt: a verdict on the abandoned one is not its.
                self._withdrawn.discard(ev.lap_num)

        if d.pos_valid:
            here = (d.pos_x, d.pos_z)
            if self._odo_prev is not None:
                step = math.hypot(here[0] - self._odo_prev[0],
                                  here[1] - self._odo_prev[1])
                if step <= _ODO_MAX_STEP_M:
                    self._odo += step
            self._odo_prev = here
            self._delta.record_point(self._odo, d.lap_time)
            live = self._delta.live_delta(self._odo, d.lap_time)
            if live is not None:
                d.delta = round(live, 3)

    def _new_lap(self, game_dist: float) -> None:
        self._odo = 0.0
        self._odo_prev = None
        self._lap_game_dist = game_dist
