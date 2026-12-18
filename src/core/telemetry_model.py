from dataclasses import dataclass, field


@dataclass
class TelemetryData:
    # === VEHICLE STATE ===
    gear: str = "N"
    speed: float = 0.0           # km/h
    rpm: int = 0
    max_rpm: int = 8000
    throttle: float = 0.0        # 0.0–1.0
    brake: float = 0.0           # 0.0–1.0
    handbrake: float = 0.0       # 0.0–1.0 (Forza; 0.0 where a source has none)
    steer: float = 0.0

    # === ENGINE OUTPUT (Forza; 0.0 where a source has none) ===
    power_w: float = 0.0         # watts, as Forza reports it — convert at the
                                 # display edge, not here
    torque_nm: float = 0.0
    boost: float = 0.0           # PSI, matching tyre_pressure, so the shared
                                 # units.convert_pressure() applies. Forza does
                                 # not document the unit; PSI matches observed
                                 # magnitudes but is worth confirming against a
                                 # known turbo car

    # === G-FORCE (Forza; car-local frame, already divided by g) ===
    g_lat: float = 0.0           # + = pushed right, i.e. turning left
    g_lon: float = 0.0           # + = accelerating, − = braking

    # === ELECTRONICS ===
    drs_available: bool = False
    drs_active: bool = False
    pit_limiter: bool = False
    in_pits: bool = False        # in pit lane or garage (authoritative game pit
                                 # status where available — not the pit limiter)
    pit_speed_limit: float = 0.0  # km/h, the circuit's pit-lane limit (F1 Session
                                 # packet). 0.0 = not reported — never a guess,
                                 # since it differs by circuit (60 or 80)
    pit_lane_time: float = -1.0  # s in the pit lane so far, while the game's
                                 # pit-lane timer runs (F1); 0 = not running,
                                 # -1 = not reported by this game
    driver_status: int = 4       # F1 lap phase: 0=garage, 1=flying lap, 2=in
                                 # lap, 3=out lap, 4=on track. Default 4 ("driving")
                                 # so non-F1 sources behave as if always on track.
    tc_level: int = 0
    abs_level: int = 0
    brake_bias: int = 0          # % front (F1 Car Status). 0 = not reported
    fuel_mix: int = -1           # 0=lean, 1=standard, 2=rich, 3=max; -1 = not
                                 # reported. A rotary the driver moves mid-race.
    rev_lights_percent: float = -1.0  # 0.0–1.0 fill of the GAME's own shift-light
                                 # strip, where a source reports one (-1.0 = not
                                 # provided). Preferred over rpm/max_rpm by
                                 # ShiftLightsWidget: the strip is a shift
                                 # indicator, not a tachometer, and only the game
                                 # knows where it calibrated its own lights.
    ers_deploy_mode: int = 0     # 0=None/Balanced, 1=Medium, 2=Hotlap, 3=Boost
    ers_stored_energy: float = 0.0   # 0.0–1.0
    ers_harvested_lap: float = 0.0
    ers_deployed_lap: float = 0.0
    ers_flow: str = ""           # "deploy" / "harvest" right now, "" = neither
                                 # or unknown — derived by the source from the
                                 # per-lap counters moving (F1 sends no flag)
    # F1 2026 — Active Aero + Boost (MOR)
    active_aero_mode: str = ""       # "corner" (high downforce) / "straight" (low drag)
    active_aero_available: bool = False
    boost_available: bool = False    # MOR/Overtake armed (close enough to use)
    boost_active: bool = False       # MOR/Overtake mode currently deployed

    # Session-wide assist settings (F1 2025/2026 Session packet). Unlike
    # tc_level/abs_level above (live per-frame Car Status state), these only
    # change if the driver edits assist settings mid-session. 0 = off/manual.
    steering_assist: int = 0
    braking_assist: int = 0
    gearbox_assist: int = 0      # 0=manual, 1=manual + suggested gear, 2=auto
    pit_assist: int = 0
    pit_release_assist: int = 0
    ers_assist: int = 0
    drs_assist: int = 0
    racing_line_assist: int = 0  # 0=off, 1=corners only, 2=full

    # === TYRES (FL, FR, RL, RR order throughout) ===
    tyre_temp: tuple = field(default_factory=lambda: (0.0, 0.0, 0.0, 0.0))      # °C inner (core)
    tyre_pressure: tuple = field(default_factory=lambda: (0.0, 0.0, 0.0, 0.0))  # PSI
    tyre_wear: tuple = field(default_factory=lambda: (0.0, 0.0, 0.0, 0.0))      # 0.0–1.0
    tyre_compound: str = ""      # "Soft", "Medium", "Hard", "Inter", "Wet", "DHE", "DHD", etc.
    brake_temp: tuple = field(default_factory=lambda: (0.0, 0.0, 0.0, 0.0))     # °C; 0 = not reported
    tyre_age_laps: int = -1      # laps on the current set (F1 Car Status); -1 = not reported

    # === ENGINE / DAMAGE (F1 Car Telemetry + Car Damage packets) ===
    # Damage is 0–100 %, 0 where a source reports none — and a clean car, so
    # a widget showing it stays quiet unless something is actually broken.
    engine_temp: float = 0.0     # °C; 0 = not reported
    water_temp: float = 0.0      # °C coolant (PCARS2); 0 = not reported
    oil_temp: float = 0.0        # °C (PCARS2); 0 = not reported
    wing_damage: tuple = field(default_factory=lambda: (0, 0, 0))   # FL, FR, rear %
    floor_damage: int = 0
    diffuser_damage: int = 0
    sidepod_damage: int = 0
    gearbox_damage: int = 0
    engine_damage: int = 0
    drs_fault: bool = False
    ers_fault: bool = False

    # === FUEL ===
    fuel_remaining: float = 0.0  # kg
    fuel_capacity: float = 0.0   # kg
    fuel_per_lap: float = 0.0
    fuel_laps_remaining: float = 0.0
    # The game's own fuel margin in laps — F1's MFD figure: + = fuel to spare
    # at the flag, − = short. Not laps of fuel left, which is what
    # fuel_laps_remaining means elsewhere. None = not reported.
    fuel_delta_laps: float | None = None
    diff_on_throttle: int = -1   # % on-throttle differential (F1 Car Setups);
                                 # -1 = not reported

    # === LAP TIMING ===
    lap_time: float = 0.0        # current lap seconds
    lap_invalid: bool = False    # track limits / cut detected
    last_lap: float = 0.0
    best_lap: float = 0.0
    delta: float = 0.0           # vs best lap (+ = slower, - = faster)
    lap_number: int = 0
    total_laps: int = 0
    lap_distance: float = 0.0    # metres around the current lap; negative before
                                 # crossing the S/F line (F1 grid / TT restart run-up)
    distance_travelled: float = 0.0  # metres covered since the session started —
                                 # cumulative and never resets at the S/F line, so
                                 # it is NOT interchangeable with lap_distance. The
                                 # natural readout for point-to-point driving
                                 # (rally stages, Horizon road trips), where "how
                                 # far around the lap" means nothing. 0.0 where a
                                 # source doesn't provide it.
    corner_cut_warnings: int = 0 # cumulative track-limit warnings this session (F1)

    # === SECTORS ===
    sector: int = 0              # current sector 0/1/2
    sector1_time: float = 0.0   # time at end of sector 1 this lap
    sector2_time: float = 0.0   # time at end of sector 2 this lap
    best_sector1: float = 0.0
    best_sector2: float = 0.0
    best_sector3: float = 0.0
    sector1_flag: str = ""       # "purple", "green", "yellow"
    sector2_flag: str = ""
    sector3_flag: str = ""

    # === RACE INFO ===
    position: int = 0
    total_cars: int = 0
    finish_status: str = ""      # "" while racing; "finished", "dnf", "dsq",
                                 # "not_classified", "retired" once the player's
                                 # result is decided (F1 resultStatus)
    classification_received: bool = False  # final classification packet arrived —
                                           # race results are saved; safe to exit
    gap_ahead: float = 0.0       # seconds to car ahead
    gap_behind: float = 0.0      # seconds to car behind
    name_ahead: str = ""         # driver name of car ahead (empty if unknown / P1)
    name_behind: str = ""        # driver name of car behind (empty if unknown / last)
    number_ahead: int = 0        # race number of the car ahead (F1); 0 = unknown
    number_behind: int = 0       # race number of the car behind (F1); 0 = unknown

    # === FLAGS ===
    flag: str = ""               # "green", "yellow", "red", "blue", "white", "chequered", "penalty"
    safety_car: str = ""         # "", "sc", "vsc"
    # Seconds to the SC/VSC delta time. Positive = slower than the delta
    # (within it, safe); negative = faster than it (a penalty if held). Only
    # meaningful while `safety_car` is set. None = the game doesn't report it,
    # which is not the same as 0.0 — a car sitting exactly on its delta.
    safety_car_delta: float | None = None
    # Where the SC/VSC period is: "deployed", or "ending" once the game says
    # the car is coming in ("SC IN THIS LAP" / VSC ending). "" otherwise.
    safety_car_phase: str = ""

    # === SESSION ===
    session_type: str = ""       # "practice", "qualifying", "race", "hotlap"
    session_subtype: str = ""    # finer-grained variant, e.g. "sprint_qualifying";
                                 # empty when the session is the plain session_type
    session_type_raw: int = -1   # game-specific raw session id (-1 = not provided);
                                 # logged to session CSVs for empirical mapping work
    session_time_remaining: float = 0.0
    session_elapsed: float = 0.0 # seconds since the session started. The clock
                                 # that matches distance_travelled — pairing that
                                 # cumulative distance with lap_time instead gives
                                 # a nonsense average speed. 0.0 where a source
                                 # doesn't provide it.
    game_paused: bool = False    # game is paused or in-menu mid-session

    # === WEATHER (session context — logged for cross-session comparison) ===
    weather: str = ""            # "clear", "light_cloud", "overcast", "light_rain",
                                 # "heavy_rain", "storm", "snow" ("" = not provided)
    air_temp: float = 0.0        # ambient °C (0.0 = not provided)
    track_temp: float = 0.0      # track surface °C (0.0 = not provided)

    # === ONE-SHOT INCIDENT EVENTS ===
    # Game-reported incidents involving the player, drained on every source
    # read() — each snapshot carries only the events since the previous one.
    # Entries: {"type", "detail", "lap_num", "lap_time", "distance"}.
    # Types: "collision", "penalty", "overtake", "overtaken".
    events: list = field(default_factory=list)

    # === PARTICIPANTS (multi-car data — qualifying leaderboard, etc.) ===
    # List of dicts sorted by position: [{"position": int, "name": str, "best_lap": float}, ...]
    # Only populated by sources that broadcast multi-car data (e.g. F1 2025).
    participants: list = field(default_factory=list)
    # F1 adds "idx" (the car's slot — joins a row to `opponents_pos`),
    # "driver_status" (0 garage, 1 flying lap, 2 in lap, 3 out lap, 4 on
    # track) and "lap_invalid" (the current lap).
    player_idx: int = -1         # the player's car slot, -1 = not reported

    # === WORLD POSITION (track mapping / on-track position widget) ===
    # Metres in the game's world frame, re-expressed by each source into one
    # common convention: X and Z span the horizontal plane (top-down map),
    # Y is elevation (up). Only populated by sources that broadcast motion
    # data (F1 Motion packet; PCARS2 / Forza / GT7 to follow). `pos_valid`
    # distinguishes a genuine (0, 0, 0) origin from "no data this frame".
    pos_x: float = 0.0
    pos_y: float = 0.0           # elevation
    pos_z: float = 0.0
    heading: float = 0.0         # radians; yaw about the vertical axis in the
                                 # F1 convention: 0 faces +Z, increasing toward
                                 # +X, so forward = (sin h, cos h) in (x, z)
    pos_valid: bool = False      # True once a source has populated position

    # Per-frame snapshot of other active cars' world positions (same X/Z
    # horizontal convention; yaw same convention as `heading`). Player
    # excluded. Rebuilt wholesale each motion packet — never mutated.
    # [{"idx": int, "x": float, "z": float, "yaw": float}, ...]
    opponents_pos: list = field(default_factory=list)

    # === META (set by each telemetry source) ===
    game: str = ""               # "f1_25", "pcars2"
    car_class: str = ""          # "gt3", "gt4", "formula1", "f2", "formula_rookie", "karting"
    car_name: str = ""
    driver_name: str = ""
    team_id_raw: int = -1        # game-specific raw team id (-1 = not provided);
                                 # logged to session CSVs for empirical mapping work
    track: str = ""              # the key a track is filed under — for games with
                                 # several layouts per circuit (Forza Motorsport)
                                 # it names the layout too: "Road Atlanta (Club)"
    track_layout: str = ""       # the layout alone ("Club"), "" where the game
                                 # reports none
    car_ordinal: int = 0         # game-specific numeric car ID (Forza: CarOrdinal)
    # The source cannot tell what kind of car this is (Forza Motorsport: an
    # ordinal in neither forza_classes' table nor the driver's answers), so
    # car_class is a catch-all and the dashboard should ask once.
    car_class_unknown: bool = False


def lap_offset(game: str) -> int:
    """What to add to a game's own lap number to get the lap its HUD shows
    (1 for the games that count the first lap as 0, else 0)."""
    from sessionlog.parser import ZERO_BASED_LAP_GAMES
    return 1 if (game or "") in ZERO_BASED_LAP_GAMES else 0


def shown_lap(data) -> int:
    """The lap number as the game's own HUD shows it — what every on-screen
    lap reads.

    Forza and F1 2017 count the first lap as 0; their HUDs (and every other
    game's) call it lap 1. `lap_number` keeps the game's own counter, which
    the session files and the analysis are keyed on (see
    sessionlog.parser.ZERO_BASED_LAP_GAMES), so the offset is applied only
    here, at the display edge. 0 means no lap to show.
    """
    n = int(getattr(data, "lap_number", 0) or 0)
    off = lap_offset(getattr(data, "game", "") or "")
    return n + off if off else max(0, n)
