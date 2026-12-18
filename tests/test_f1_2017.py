"""Tests for the F1 2017 legacy UDP parser.

The packets here are built from the published struct offsets, so these tests
pin the *layout arithmetic* (which is the part a human gets wrong) and the
behaviour layered on top of it — the pause heuristic, the gap estimate, the
derived fuel figure. They cannot verify that F1 2017 really sends what the
spec says it sends; only a `--record` capture can do that.
"""

import math
import struct

import pytest

from telemetry import f1_2017 as f1
from telemetry.f1_2017 import F12017Telemetry


# ── Packet builder ───────────────────────────────────────────────────────────

def _packet(floats: dict | None = None, bytes_: dict | None = None,
            cars: dict | None = None, size: int = f1._PACKET_SIZE) -> bytes:
    """A full-size legacy packet with the given fields set.

    `floats` is keyed by float index (the _F_* constants), `bytes_` by byte
    offset, `cars` by car index → dict of {float index or byte offset within
    CarUDPData: value} — floats keyed by int < 9, bytes by their _C_* offset.
    """
    buf = bytearray(size)
    for idx, value in (floats or {}).items():
        struct.pack_into("<f", buf, idx * 4, value)
    for off, value in (bytes_ or {}).items():
        buf[off] = value
    for car_idx, fields in (cars or {}).items():
        base = f1._CARS_OFFSET + car_idx * f1._CAR_SIZE
        for key, value in fields.items():
            if key < 9:                      # a float slot in the car struct
                struct.pack_into("<f", buf, base + key * 4, value)
            else:                            # a byte offset in the car struct
                buf[base + key] = value
    return bytes(buf)


def _drive(source: F12017Telemetry, **kwargs):
    source._on_packet(_packet(**kwargs))
    return source.read()


# ── Layout arithmetic ────────────────────────────────────────────────────────

def test_struct_sizes_account_for_every_byte():
    """76 floats + the byte block + 20 cars + the v1.8 tail == 1289."""
    assert f1._FLOATS.size == 304
    assert f1._CARS_OFFSET == 337
    cars_end = f1._CARS_OFFSET + f1._CAR_SIZE * f1._MAX_CARS
    assert cars_end == 1237
    tail_floats = (f1._PACKET_SIZE - cars_end) / 4
    assert tail_floats == 13      # yaw/pitch/roll, 3 vel, 4 susp acc, 3 ang acc


def test_car_struct_is_nine_floats_then_nine_bytes():
    assert f1._CAR_FLOATS.size + 9 == f1._CAR_SIZE


@pytest.mark.parametrize("raw, expected", [
    (0.0, "R"), (1.0, "N"), (2.0, "1"), (9.0, "8"),
    (-3.0, "N"), (99.0, "N"),          # out of range → neutral, never a crash
])
def test_decode_gear(raw, expected):
    assert f1._decode_gear(raw) == expected


def test_wheel_order_is_remapped_to_fl_fr_rl_rr():
    # The legacy arrays are RL, RR, FL, FR.
    assert f1._rl_rr_fl_fr_to_fl_fr_rl_rr(("rl", "rr", "fl", "fr")) \
        == ("fl", "fr", "rl", "rr")


# ── Packet acceptance ────────────────────────────────────────────────────────

def test_short_packet_is_ignored():
    source = F12017Telemetry()
    source._on_packet(b"\x00" * 64)
    assert source.read().pos_valid is False


def test_f1_2016_packet_is_rejected_with_a_named_warning(caplog):
    source = F12017Telemetry()
    with caplog.at_level("WARNING"):
        source._on_packet(b"\x00" * f1._PACKET_SIZE_2016)
    assert "Format 2016" in caplog.text
    assert source.read().pos_valid is False


def test_size_warning_is_logged_once_per_size(caplog):
    source = F12017Telemetry()
    with caplog.at_level("WARNING"):
        for _ in range(5):
            source._on_packet(b"\x00" * 900)
    assert caplog.text.count("900-byte") == 1


# ── Core field mapping ───────────────────────────────────────────────────────

def test_core_vehicle_fields():
    source = F12017Telemetry()
    d = _drive(source, floats={
        f1._F_SPEED: 50.0,              # m/s
        f1._F_GEAR: 5.0,                # → 4th
        f1._F_ENGINE_RATE: 11500.0,
        f1._F_MAX_RPM: 13000.0,
        f1._F_THROTTLE: 0.8,
        f1._F_BRAKE: 0.25,
        f1._F_STEER: -0.4,
        f1._F_SESSION_TYPE: 3.0,
        f1._F_ERA: 2017.0,
    })
    assert d.speed == pytest.approx(180.0)     # 50 m/s = 180 km/h
    assert d.gear == "4"
    assert d.rpm == 11500
    assert d.max_rpm == 13000
    assert d.throttle == pytest.approx(0.8)
    assert d.brake == pytest.approx(0.25)
    assert d.steer == pytest.approx(-0.4)
    assert d.session_type == "race"
    assert d.session_type_raw == 3
    assert d.game == "f1_17"


def test_pedals_are_clamped():
    source = F12017Telemetry()
    d = _drive(source, floats={f1._F_THROTTLE: 1.4, f1._F_BRAKE: -0.2})
    assert d.throttle == 1.0
    assert d.brake == 0.0


@pytest.mark.parametrize("era, expected", [
    (2017.0, "formula1_2017"),
    (1980.0, "formula1_classic"),
])
def test_era_selects_the_car_class(era, expected):
    source = F12017Telemetry()
    assert _drive(source, floats={f1._F_ERA: era}).car_class == expected


def test_time_trial_reports_session_type_zero_and_reads_as_a_hotlap():
    # Observed on the real game: TT has no id of its own and reports the
    # spec's "unknown". Practice, qualifying and race all have ids, so 0 is TT.
    source = F12017Telemetry()
    d = _drive(source, floats={f1._F_SESSION_TYPE: 0.0})
    assert d.session_type == "hotlap"
    assert d.session_type_raw == 0


def test_a_genuinely_unknown_session_id_still_falls_back_to_practice():
    source = F12017Telemetry()
    d = _drive(source, floats={f1._F_SESSION_TYPE: 7.0})
    assert d.session_type == "practice"
    assert d.session_type_raw == 7


def test_track_name_matches_the_modern_naming():
    source = F12017Telemetry()
    assert _drive(source, floats={f1._F_TRACK_NUMBER: 7.0}).track == "Silverstone"
    source = F12017Telemetry()
    assert _drive(source, floats={f1._F_TRACK_NUMBER: 1.0}).track == "Sepang"
    source = F12017Telemetry()
    assert _drive(source, floats={f1._F_TRACK_NUMBER: -1.0}).track == ""


def test_every_track_name_resolves_to_a_circuit():
    """A name the source can emit must resolve, or the history shows a bare
    word where the circuit's real name belongs."""
    from sessionlog import circuits
    for name in f1._TRACK_NAMES.values():
        assert circuits.circuit("f1_17", name) is not None, name


def test_tyres_are_reordered_and_scaled():
    source = F12017Telemetry()
    d = _drive(
        source,
        # legacy order RL, RR, FL, FR
        floats={f1._F_TYRE_PRESSURE + i: p
                for i, p in enumerate((20.0, 21.0, 22.0, 23.0))},
        bytes_={f1._B_TYRE_TEMP + i: t for i, t in enumerate((80, 81, 90, 91))}
             | {f1._B_TYRE_WEAR + i: w for i, w in enumerate((10, 20, 30, 40))}
             | {f1._B_TYRE_COMPOUND: 0},
    )
    assert d.tyre_pressure == (22.0, 23.0, 20.0, 21.0)
    assert d.tyre_temp == (90.0, 91.0, 80.0, 81.0)
    assert d.tyre_wear == pytest.approx((0.3, 0.4, 0.1, 0.2))
    assert d.tyre_compound == "Ultra Soft"   # byte 0, confirmed on the game


def test_compound_table_matches_the_published_spec():
    """Pinned deliberately. This table was shifted by one in v0.118.2 on a
    misread of the tyre sidewalls and put back in v0.118.3.

    2017's colours are not the modern ones: purple was ULTRASOFT and red was
    SUPERSOFT, where from 2019 red means *soft*. So a 2017 car on reds
    reporting `1` looks like an off-by-one to anyone checking from memory of
    a current race, and it isn't. Confirmed on a real session at Melbourne
    (purple, raw 0) and Sepang (red, raw 1).
    """
    assert f1._COMPOUNDS[0] == "Ultra Soft"
    assert f1._COMPOUNDS[1] == "Super Soft"
    assert f1._COMPOUNDS[2] == "Soft"
    assert [f1._COMPOUNDS[i] for i in range(3, 7)] \
        == ["Medium", "Hard", "Inter", "Wet"]


def test_ers_is_a_fraction_of_the_cars_own_store():
    source = F12017Telemetry()
    d = _drive(source, floats={f1._F_KERS_LEVEL: 1_000_000.0,
                               f1._F_KERS_MAX_LEVEL: 4_000_000.0})
    assert d.ers_stored_energy == pytest.approx(0.25)


def test_ers_is_zero_when_the_car_has_no_store():
    source = F12017Telemetry()
    d = _drive(source, floats={f1._F_KERS_LEVEL: 10.0, f1._F_KERS_MAX_LEVEL: 0.0})
    assert d.ers_stored_energy == 0.0


@pytest.mark.parametrize("raw, expected", [
    (-1.0, ""), (0.0, ""), (1.0, "green"), (3.0, "yellow"), (4.0, "red"),
])
def test_fia_flags(raw, expected):
    source = F12017Telemetry()
    assert _drive(source, floats={f1._F_FIA_FLAGS: raw}).flag == expected


def test_pit_state_and_limiter():
    source = F12017Telemetry()
    d = _drive(source, floats={f1._F_IN_PITS: 2.0},
               bytes_={f1._B_PIT_LIMITER: 1})
    assert d.in_pits is True
    assert d.pit_limiter is True


# ── Rev lights ───────────────────────────────────────────────────────────────

def test_rev_lights_percent_comes_from_the_games_own_strip():
    source = F12017Telemetry()
    d = _drive(source, bytes_={f1._B_REV_LIGHTS: 75})
    assert d.rev_lights_percent == pytest.approx(0.75)


def test_rev_lights_percent_is_clamped():
    source = F12017Telemetry()
    assert _drive(source, bytes_={f1._B_REV_LIGHTS: 200}).rev_lights_percent == 1.0
    assert _drive(source, bytes_={f1._B_REV_LIGHTS: 0}).rev_lights_percent == 0.0


def test_the_strip_follows_the_game_not_the_rev_fraction():
    """Observed on the real game: the wheel's lights were full while
    rpm/max_rpm was only ~0.85, which lights about half the strip."""
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    from dashboard.widgets.shift_lights import ShiftLightsWidget

    source = F12017Telemetry()
    d = _drive(source, floats={f1._F_ENGINE_RATE: 12800.0, f1._F_MAX_RPM: 15000.0},
               bytes_={f1._B_REV_LIGHTS: 100})
    widget = ShiftLightsWidget(0, 0, 800, 32, count=16)
    widget.update(d)
    assert widget._active_count() == 16
    assert d.rpm == 12800 and d.max_rpm == 15000   # readouts still the raw truth


# ── Empirical-mapping diagnostics ────────────────────────────────────────────

def test_unmapped_session_id_is_logged_with_its_raw_value(caplog):
    # The log is how an id the legacy enum never documented gets identified
    # without needing a capture — it is how TT's own 0 was pinned down.
    source = F12017Telemetry()
    with caplog.at_level("INFO"):
        _drive(source, floats={f1._F_SESSION_TYPE: 7.0})
    assert "Session type raw=7" in caplog.text
    assert "unmapped" in caplog.text


def test_session_id_is_logged_once_per_distinct_value(caplog):
    source = F12017Telemetry()
    with caplog.at_level("INFO"):
        for _ in range(4):
            _drive(source, floats={f1._F_SESSION_TYPE: 3.0})
    assert caplog.text.count("Session type raw=3") == 1


def test_compound_byte_is_logged_beside_its_decoded_name(caplog):
    source = F12017Telemetry()
    with caplog.at_level("INFO"):
        _drive(source, bytes_={f1._B_TYRE_COMPOUND: 1})
    assert "Tyre compound raw=1" in caplog.text
    assert "Super Soft" in caplog.text


def test_raw_assist_values_are_logged(caplog):
    """ABS was reported on with the assist off. The published tables for this
    format have already been wrong once in the other direction, so the raw
    floats are logged rather than anything being "corrected" on a hunch."""
    source = F12017Telemetry()
    with caplog.at_level("INFO"):
        _drive(source, floats={f1._F_TRACTION_CTRL: 2.0, f1._F_ABS: 1.0})
    assert "traction_control=2.0" in caplog.text
    assert "anti_lock_brakes=1.0" in caplog.text


def test_assists_are_logged_once_until_they_change(caplog):
    source = F12017Telemetry()
    with caplog.at_level("INFO"):
        for _ in range(3):
            _drive(source, floats={f1._F_ABS: 1.0})
        _drive(source, floats={f1._F_ABS: 0.0})
    assert caplog.text.count("anti_lock_brakes=1.0") == 1
    assert caplog.text.count("anti_lock_brakes=0.0") == 1


def test_rev_calibration_is_logged_once_per_quarter(caplog):
    source = F12017Telemetry()
    with caplog.at_level("INFO"):
        for pct in (0, 25, 25, 50, 100, 100):
            _drive(source, floats={f1._F_ENGINE_RATE: 12000.0,
                                   f1._F_MAX_RPM: 15000.0,
                                   f1._F_IDLE_RPM: 4000.0},
                   bytes_={f1._B_REV_LIGHTS: pct})
    for label in ("Rev lights 0%", "Rev lights 25%", "Rev lights 50%",
                  "Rev lights 100%"):
        assert caplog.text.count(label) == 1
    assert "Rev lights 75%" not in caplog.text
    assert "max_rpm=15000" in caplog.text


# ── World position / heading ─────────────────────────────────────────────────

def test_world_position_and_heading_from_the_forward_vector():
    source = F12017Telemetry()
    d = _drive(source, floats={
        f1._F_POS_X: 120.0, f1._F_POS_Y: 15.0, f1._F_POS_Z: -340.0,
        # Pointing along +X: the model's convention is 0 = +Z increasing
        # toward +X, so this is a quarter turn.
        f1._F_FORWARD_X: 1.0, f1._F_FORWARD_Z: 0.0,
    })
    assert (d.pos_x, d.pos_y, d.pos_z) == (120.0, 15.0, -340.0)
    assert d.pos_valid is True
    assert d.heading == pytest.approx(math.pi / 2)
    # The convention the rest of the app relies on: forward = (sin h, cos h).
    assert math.sin(d.heading) == pytest.approx(1.0)
    assert math.cos(d.heading) == pytest.approx(0.0, abs=1e-9)


def test_forward_vector_magnitude_does_not_affect_heading():
    source = F12017Telemetry()
    d = _drive(source, floats={f1._F_FORWARD_X: 0.0, f1._F_FORWARD_Z: 42.0})
    assert d.heading == pytest.approx(0.0)


# ── Opponents ────────────────────────────────────────────────────────────────

def test_opponents_exclude_the_player_and_empty_slots():
    source = F12017Telemetry()
    d = _drive(source, bytes_={f1._B_NUM_CARS: 4, f1._B_PLAYER_IDX: 0},
               cars={0: {0: 10.0, 2: 10.0, f1._C_CAR_POS: 1},
                     1: {0: 20.0, 2: 25.0, f1._C_CAR_POS: 2},
                     2: {0: 30.0, 2: 35.0, f1._C_CAR_POS: 3}})
    # Slot 3 was never written — all-zero, so it is an empty grid slot.
    assert [o["idx"] for o in d.opponents_pos] == [1, 2]
    assert (d.opponents_pos[0]["x"], d.opponents_pos[0]["z"]) == (20.0, 25.0)


def test_opponent_heading_is_derived_from_its_own_motion():
    source = F12017Telemetry()
    source._on_packet(_packet(bytes_={f1._B_NUM_CARS: 2, f1._B_PLAYER_IDX: 0},
                              cars={1: {0: 0.0, 2: 0.0, f1._C_CAR_POS: 2}}))
    # Moved 10 m along +X → heading is a quarter turn, same convention as ours.
    d = _drive(source, bytes_={f1._B_NUM_CARS: 2, f1._B_PLAYER_IDX: 0},
               cars={1: {0: 10.0, 2: 0.0, f1._C_CAR_POS: 2}})
    assert d.opponents_pos[0]["yaw"] == pytest.approx(math.pi / 2)


def test_opponent_heading_is_held_when_the_car_has_barely_moved():
    source = F12017Telemetry()
    for x in (0.0, 10.0):        # establish a heading of +X
        source._on_packet(_packet(bytes_={f1._B_NUM_CARS: 2, f1._B_PLAYER_IDX: 0},
                                  cars={1: {0: x, 2: 0.0, f1._C_CAR_POS: 2}}))
    d = _drive(source, bytes_={f1._B_NUM_CARS: 2, f1._B_PLAYER_IDX: 0},
               cars={1: {0: 10.01, 2: 0.0, f1._C_CAR_POS: 2}})
    assert d.opponents_pos[0]["yaw"] == pytest.approx(math.pi / 2)


def test_participants_are_sorted_and_named_by_slot():
    source = F12017Telemetry()
    d = _drive(source, bytes_={f1._B_NUM_CARS: 3, f1._B_PLAYER_IDX: 0},
               cars={0: {f1._C_BEST_LAP: 91.5, f1._C_CAR_POS: 2},
                     1: {0: 1.0, f1._C_BEST_LAP: 90.0, f1._C_CAR_POS: 1},
                     2: {0: 2.0, f1._C_BEST_LAP: 93.0, f1._C_CAR_POS: 3}})
    assert [p["position"] for p in d.participants] == [1, 2, 3]
    assert [p["name"] for p in d.participants] == ["CAR 2", "CAR 1", "CAR 3"]
    assert d.participants[0]["best_lap"] == pytest.approx(90.0)


def test_player_best_lap_comes_from_its_own_car_slot():
    source = F12017Telemetry()
    d = _drive(source, bytes_={f1._B_NUM_CARS: 2, f1._B_PLAYER_IDX: 1},
               cars={1: {f1._C_BEST_LAP: 88.25, f1._C_CAR_POS: 1}})
    assert d.best_lap == pytest.approx(88.25)


# ── Gap estimate ─────────────────────────────────────────────────────────────

def test_gaps_are_estimated_in_a_race():
    source = F12017Telemetry()
    d = _drive(
        source,
        floats={f1._F_SESSION_TYPE: 3.0, f1._F_SPEED: 50.0,
                f1._F_TRACK_SIZE: 5000.0},
        bytes_={f1._B_NUM_CARS: 3, f1._B_PLAYER_IDX: 0},
        cars={0: {f1._C_LAP_DIST: 1000.0, f1._C_LAP_NUM: 1, f1._C_CAR_POS: 2},
              # 100 m up the road at 50 m/s → 2.0 s
              1: {0: 5.0, f1._C_LAP_DIST: 1100.0, f1._C_LAP_NUM: 1,
                  f1._C_CAR_POS: 1},
              # 50 m back → 1.0 s
              2: {0: 7.0, f1._C_LAP_DIST: 950.0, f1._C_LAP_NUM: 1,
                  f1._C_CAR_POS: 3}})
    assert d.gap_ahead == pytest.approx(2.0)
    assert d.gap_behind == pytest.approx(1.0)


def test_gaps_are_not_estimated_outside_a_race():
    # In practice the field is scattered on unrelated laps, so the nearest car
    # is not a gap to anybody.
    source = F12017Telemetry()
    d = _drive(
        source,
        floats={f1._F_SESSION_TYPE: 1.0, f1._F_SPEED: 50.0,
                f1._F_TRACK_SIZE: 5000.0},
        bytes_={f1._B_NUM_CARS: 2, f1._B_PLAYER_IDX: 0},
        cars={0: {f1._C_LAP_DIST: 1000.0, f1._C_LAP_NUM: 1, f1._C_CAR_POS: 2},
              1: {0: 5.0, f1._C_LAP_DIST: 1100.0, f1._C_LAP_NUM: 1,
                  f1._C_CAR_POS: 1}})
    assert d.gap_ahead == 0.0
    assert d.gap_behind == 0.0


def test_gap_does_not_blow_up_at_a_standstill():
    source = F12017Telemetry()
    d = _drive(
        source,
        floats={f1._F_SESSION_TYPE: 3.0, f1._F_SPEED: 0.0,
                f1._F_TRACK_SIZE: 5000.0},
        bytes_={f1._B_NUM_CARS: 2, f1._B_PLAYER_IDX: 0},
        cars={0: {f1._C_LAP_DIST: 1000.0, f1._C_LAP_NUM: 1, f1._C_CAR_POS: 2},
              1: {0: 5.0, f1._C_LAP_DIST: 1100.0, f1._C_LAP_NUM: 1,
                  f1._C_CAR_POS: 1}})
    assert d.gap_ahead == pytest.approx(10.0)   # 100 m / the 10 m/s floor


# ── Pause heuristic ──────────────────────────────────────────────────────────

def test_a_running_clock_is_not_paused():
    source = F12017Telemetry()
    assert _drive(source, floats={f1._F_TIME: 10.0}).game_paused is False
    assert _drive(source, floats={f1._F_TIME: 10.5}).game_paused is False


def test_a_stalled_clock_reads_as_paused(monkeypatch):
    source = F12017Telemetry()
    clock = [1000.0]
    monkeypatch.setattr(f1.time, "monotonic", lambda: clock[0])
    assert _drive(source, floats={f1._F_TIME: 10.0}).game_paused is False
    clock[0] += f1._PAUSE_STALL_S + 0.1
    assert _drive(source, floats={f1._F_TIME: 10.0}).game_paused is True
    # …and clears the moment the sim starts ticking again.
    assert _drive(source, floats={f1._F_TIME: 10.1}).game_paused is False


def test_a_brief_stall_is_not_a_pause(monkeypatch):
    source = F12017Telemetry()
    clock = [1000.0]
    monkeypatch.setattr(f1.time, "monotonic", lambda: clock[0])
    _drive(source, floats={f1._F_TIME: 10.0})
    clock[0] += f1._PAUSE_STALL_S / 2
    assert _drive(source, floats={f1._F_TIME: 10.0}).game_paused is False


# ── Lap state ────────────────────────────────────────────────────────────────

def _lap_packet(source, lap, lap_time, last_lap=0.0, sector=0, s1=0.0, s2=0.0,
                lap_dist=0.0, fuel=0.0, session=3.0):
    return _drive(source, floats={
        f1._F_LAP: float(lap), f1._F_LAP_TIME: lap_time,
        f1._F_LAST_LAP_TIME: last_lap, f1._F_SECTOR: float(sector),
        f1._F_SECTOR1_TIME: s1, f1._F_SECTOR2_TIME: s2,
        f1._F_LAP_DISTANCE: lap_dist, f1._F_FUEL_IN_TANK: fuel,
        f1._F_SESSION_TYPE: session,
    })


def test_sector2_time_is_cumulative():
    source = F12017Telemetry()
    d = _lap_packet(source, 1, 60.0, sector=2, s1=28.0, s2=30.0)
    assert d.sector1_time == pytest.approx(28.0)
    assert d.sector2_time == pytest.approx(58.0)   # S1 + S2, not standalone


def test_first_sector_time_is_purple_then_green():
    source = F12017Telemetry()
    _lap_packet(source, 1, 10.0, sector=0)
    d = _lap_packet(source, 1, 28.0, sector=1, s1=28.0)
    assert d.sector1_flag == "purple"
    assert d.best_sector1 == pytest.approx(28.0)

    _lap_packet(source, 2, 10.0, sector=0)
    d = _lap_packet(source, 2, 29.0, sector=1, s1=29.0)
    assert d.sector1_flag == "green"               # slower than the best
    assert d.best_sector1 == pytest.approx(28.0)


def test_fuel_per_lap_is_derived_from_the_lap_just_completed():
    source = F12017Telemetry()
    _lap_packet(source, 1, 10.0, fuel=50.0)
    d = _lap_packet(source, 2, 0.5, last_lap=92.0, fuel=48.0)
    assert d.fuel_per_lap == pytest.approx(2.0)
    assert d.fuel_laps_remaining == pytest.approx(24.0)


def test_lap_fields_are_published():
    source = F12017Telemetry()
    d = _drive(source, floats={
        f1._F_LAP: 7.0, f1._F_TOTAL_LAPS: 20.0,
        f1._F_LAP_DISTANCE: 1234.5, f1._F_TOTAL_DISTANCE: 56789.0,
        f1._F_LAP_TIME: 44.5, f1._F_LAST_LAP_TIME: 91.2,
        f1._F_CAR_POSITION: 4.0, f1._F_TIME: 300.0,
    }, bytes_={f1._B_LAP_INVALID: 1, f1._B_NUM_CARS: 20})
    assert (d.lap_number, d.total_laps) == (7, 20)
    assert d.lap_distance == pytest.approx(1234.5)
    assert d.distance_travelled == pytest.approx(56789.0)
    assert d.session_elapsed == pytest.approx(300.0)
    assert d.lap_invalid is True
    assert (d.position, d.total_cars) == (4, 20)


# ── Lap counter (Time Trial leaves m_lap at 0) ───────────────────────────────

_TRACK_M = 5303.0        # Melbourne, the 2017 layout


def _tt_frame(source, lap_dist, raw_lap=0.0, in_pits=0.0, last_lap=80.0):
    return _drive(source, floats={
        f1._F_LAP: raw_lap, f1._F_LAP_DISTANCE: lap_dist,
        f1._F_TRACK_SIZE: _TRACK_M, f1._F_IN_PITS: in_pits,
        f1._F_LAST_LAP_TIME: last_lap, f1._F_SESSION_TYPE: 0.0,
    })


def test_sf_crossing_is_counted_while_the_game_leaves_m_lap_at_zero():
    """The observed Time Trial symptom: lap time and distance both reset at
    the line while m_lap stayed 0, so LapTracker read the crossing as a
    mid-lap flashback — the lap clock going backwards on the same lap."""
    source = F12017Telemetry()
    assert _tt_frame(source, 100.0).lap_number == 0
    assert _tt_frame(source, 5300.0).lap_number == 0
    assert _tt_frame(source, 1.9).lap_number == 1          # crossed the line
    assert _tt_frame(source, 400.0).lap_number == 1
    assert _tt_frame(source, 5290.0).lap_number == 1
    assert _tt_frame(source, 12.0).lap_number == 2          # and again


def test_the_flying_run_up_starts_lap_one():
    """Time Trial begins with a flying run-up to the line. That crossing ends
    no timed lap — but it *starts* one, so counting it is what makes the first
    timed lap lap 1 rather than lap 0."""
    source = F12017Telemetry()
    assert _tt_frame(source, 3000.0, last_lap=0.0).lap_number == 0
    assert _tt_frame(source, 5300.0, last_lap=0.0).lap_number == 0
    assert _tt_frame(source, 1.9, last_lap=0.0).lap_number == 1     # run-up ends
    assert _tt_frame(source, 2600.0, last_lap=0.0).lap_number == 1  # on lap 1
    assert _tt_frame(source, 5295.0, last_lap=0.0).lap_number == 1  # nearly round
    assert _tt_frame(source, 4.0, last_lap=81.4).lap_number == 2    # lap 1 done


def test_a_late_lap_counter_is_offset_not_replaced():
    """If m_lap only sleeps through the run-up and then starts counting, the
    offset earned at that crossing carries forward — so the published number
    keeps ticking once per lap and never stalls or double-counts."""
    source = F12017Telemetry()
    _tt_frame(source, 3000.0, last_lap=0.0)
    _tt_frame(source, 5300.0, last_lap=0.0)
    assert _tt_frame(source, 1.9, last_lap=0.0).lap_number == 1     # offset 1
    assert _tt_frame(source, 5295.0, raw_lap=0.0).lap_number == 1
    # m_lap wakes up and starts counting: published = m_lap + offset.
    assert _tt_frame(source, 10.0, raw_lap=1.0, last_lap=81.4).lap_number == 2
    assert _tt_frame(source, 5295.0, raw_lap=1.0).lap_number == 2
    assert _tt_frame(source, 10.0, raw_lap=2.0, last_lap=81.0).lap_number == 3


def test_a_lap_number_going_backwards_still_goes_backwards():
    """The offset keeps the game authoritative: a flashback across the line
    drops m_lap, and the published number drops with it. Masking that is how
    rewind detection would break."""
    source = F12017Telemetry()
    _tt_frame(source, 5300.0, last_lap=0.0)
    assert _tt_frame(source, 1.9, last_lap=0.0).lap_number == 1     # offset 1
    assert _tt_frame(source, 2600.0, raw_lap=3.0).lap_number == 4
    assert _tt_frame(source, 2400.0, raw_lap=2.0).lap_number == 3   # flashback


def test_a_flashback_is_not_counted_as_a_crossing():
    # A flashback gives back a corner or two and lands mid-lap; only the S/F
    # crossing gives back most of a lap AND lands on the line.
    source = F12017Telemetry()
    _tt_frame(source, 4800.0)
    assert _tt_frame(source, 4100.0).lap_number == 0       # rewound a sector
    _tt_frame(source, 5300.0)
    assert _tt_frame(source, 2000.0).lap_number == 0       # big, but mid-lap


def test_a_pit_lane_reset_is_not_counted_as_a_crossing():
    source = F12017Telemetry()
    _tt_frame(source, 5290.0)
    assert _tt_frame(source, 5.0, in_pits=2.0).lap_number == 0


def test_the_games_own_lap_number_wins_wherever_it_is_being_kept():
    """In a race the counter ticks normally and none of the above runs —
    which matters, because masking a lap number that goes *backwards* is how
    rewind detection across the S/F line would break."""
    source = F12017Telemetry()
    assert _tt_frame(source, 4000.0, raw_lap=3.0).lap_number == 3
    assert _tt_frame(source, 10.0, raw_lap=4.0).lap_number == 4
    # A rewind across the line: the game says 3 again, and so do we.
    assert _tt_frame(source, 5200.0, raw_lap=3.0).lap_number == 3


def test_the_first_crossings_are_logged(caplog):
    source = F12017Telemetry()
    with caplog.at_level("INFO"):
        _tt_frame(source, 5300.0)
        _tt_frame(source, 1.9)
    assert "last_lap=80.000" in caplog.text
    assert "S/F crossing with m_lap standing at 0" in caplog.text
    assert "counting it as lap 1" in caplog.text


# ── Driving, or being driven? ────────────────────────────────────────────────

def test_the_auto_driven_run_up_is_reported_as_transit():
    """Observed on the real game: ABS and TC flicker on and off during Time
    Trial's flying run-up — TC for 31 ms — while the driver has both switched
    off. The game is driving the car there and applying its own aids. The
    session logger already refuses to count assists from transit frames; it
    just needs to be told which frames those are."""
    source = F12017Telemetry()
    assert _tt_frame(source, 3000.0, last_lap=0.0).driver_status == 3
    assert _tt_frame(source, 5300.0, last_lap=0.0).driver_status == 3
    # Crossing the line starts the driving.
    assert _tt_frame(source, 1.9, last_lap=0.0).driver_status == 4
    assert _tt_frame(source, 2600.0, last_lap=0.0).driver_status == 4


def test_a_race_is_driving_from_the_first_frame():
    """A standing start is not transit. In a race the game's lap counter is
    already past 0, so the run-up rule never applies."""
    source = F12017Telemetry()
    d = _drive(source, floats={f1._F_LAP: 1.0, f1._F_SESSION_TYPE: 3.0,
                               f1._F_TRACK_SIZE: _TRACK_M})
    assert d.driver_status == 4


def test_the_pit_lane_is_transit():
    source = F12017Telemetry()
    _tt_frame(source, 5300.0, last_lap=0.0)
    _tt_frame(source, 1.9, last_lap=0.0)                       # now driving
    assert _tt_frame(source, 400.0, in_pits=2.0).driver_status == 3


def test_a_restart_puts_the_car_back_into_transit():
    """The driver restarted mid-flying-lap; that is another auto-driven run-up
    and its forced aids must not count either."""
    base = {f1._F_SESSION_TYPE: 0.0, f1._F_TRACK_SIZE: _TRACK_M}
    source = F12017Telemetry()
    _drive(source, floats={**base, f1._F_LAP_DISTANCE: 5300.0,
                           f1._F_TOTAL_DISTANCE: 8000.0})
    d = _drive(source, floats={**base, f1._F_LAP_DISTANCE: 1.9,
                               f1._F_TOTAL_DISTANCE: 8100.0})
    assert d.driver_status == 4                      # crossed the line, driving
    # Cumulative distance drops — the attempt was restarted.
    d = _drive(source, floats={**base, f1._F_LAP_DISTANCE: 2000.0,
                               f1._F_TOTAL_DISTANCE: 0.0})
    assert d.driver_status == 3


# ── Penalty events ───────────────────────────────────────────────────────────

def test_a_rising_penalty_count_raises_one_event():
    source = F12017Telemetry()
    _drive(source, bytes_={f1._B_PLAYER_IDX: 0, f1._B_NUM_CARS: 1},
           cars={0: {f1._C_CAR_POS: 1, f1._C_PENALTIES: 0}})
    d = _drive(source, bytes_={f1._B_PLAYER_IDX: 0, f1._B_NUM_CARS: 1},
               cars={0: {f1._C_CAR_POS: 1, f1._C_PENALTIES: 5}})
    assert [e["type"] for e in d.events] == ["penalty"]
    assert "+5s" in d.events[0]["detail"]
    # Drained — the next snapshot must not repeat it.
    assert _drive(source, bytes_={f1._B_PLAYER_IDX: 0, f1._B_NUM_CARS: 1},
                  cars={0: {f1._C_CAR_POS: 1,
                            f1._C_PENALTIES: 5}}).events == []


def test_penalties_already_on_the_car_are_not_reported_as_new():
    source = F12017Telemetry()
    d = _drive(source, bytes_={f1._B_PLAYER_IDX: 0, f1._B_NUM_CARS: 1},
               cars={0: {f1._C_CAR_POS: 1, f1._C_PENALTIES: 10}})
    assert d.events == []


# ── Session boundaries ───────────────────────────────────────────────────────

def test_a_new_session_clears_the_lap_state():
    source = F12017Telemetry()
    _lap_packet(source, 1, 10.0, sector=0)
    _lap_packet(source, 1, 28.0, sector=1, s1=28.0)
    assert source._best_s1 == pytest.approx(28.0)

    _drive(source, floats={f1._F_SESSION_TYPE: 2.0})   # race → qualifying
    assert source._best_s1 == 0.0


def test_a_restart_keeps_the_best_lap_and_the_delta_reference():
    """Restarting is how Time Trial is driven — attempt after attempt at the
    same lap. Wiping the reference each time leaves the delta permanently
    blank, which is the one number the screen exists for."""
    source = F12017Telemetry()
    _drive(source, floats={f1._F_SESSION_TYPE: 3.0,
                           f1._F_TOTAL_DISTANCE: 8000.0})
    source._best_s1 = 28.0
    source._best_lap = 88.0
    source._delta_tracker.set_reference([(float(d), d / 60.0)
                                         for d in range(0, 5000, 5)])
    assert source._delta_tracker.has_reference
    source._prev_total_dist = 8000.0

    _drive(source, floats={f1._F_SESSION_TYPE: 3.0, f1._F_TOTAL_DISTANCE: 0.0})
    assert source._best_s1 == 28.0
    assert source._best_lap == 88.0
    assert source._delta_tracker.has_reference


def test_a_new_session_does_clear_the_best_lap_and_reference():
    source = F12017Telemetry()
    _drive(source, floats={f1._F_SESSION_TYPE: 3.0})
    source._best_s1 = 28.0
    source._best_lap = 88.0
    source._delta_tracker.set_reference([(float(d), d / 60.0)
                                         for d in range(0, 5000, 5)])

    _drive(source, floats={f1._F_SESSION_TYPE: 2.0})   # race → qualifying
    assert source._best_s1 == 0.0
    assert source._best_lap == 0.0
    assert source._delta_tracker.has_reference is False


# ── Integration points the rest of the app relies on ─────────────────────────

def test_source_declares_its_port():
    assert F12017Telemetry().port == f1._UDP_PORT


def test_game_id_has_a_telemetry_format_entry():
    from core.telemetry_formats import TELEMETRY_INFO
    assert TELEMETRY_INFO[f1.GAME_ID]["port"] == f1._UDP_PORT


def test_car_classes_resolve_to_a_dashboard():
    from core.dashboard_manager import _resolve_config
    for car_class in (f1._CLASS_MODERN, f1._CLASS_CLASSIC):
        for session in ("race", "practice", "qualifying"):
            assert _resolve_config(car_class, session), (car_class, session)
