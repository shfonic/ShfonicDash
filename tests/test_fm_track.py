"""Forza Motorsport track identity and world position.

FM 2023 appends a ``TrackOrdinal`` to every packet — one id per *layout* — and
has always sent world position. Both were unpacked and thrown away until track
recording came to Forza; these pin what they now become.
"""
import math

import pytest

from telemetry import forza_tracks
from telemetry.fm import (FMTelemetry, _STRUCT_BASE, _STRUCT_EXTRAS,
                          _SIZE_FM7, _SIZE_FM23)

# PositionX's index in the base struct: IsRaceOn + Timestamp, 3 rpm, 12
# motion floats (accel/velocity/angular velocity/yaw-pitch-roll), 9 wheel
# arrays of 4, 5 car ints. test_position_index_is_position checks the count.
_POS = 2 + 3 + 12 + 9 * 4 + 5


def _packet(pos=(0.0, 0.0, 0.0), track=None):
    fields = list(_STRUCT_BASE.unpack(b"\x00" * _SIZE_FM7))
    fields[0] = 1            # IsRaceOn
    fields[2] = 8000.0       # EngineMaxRpm
    fields[_POS:_POS + 3] = pos
    raw = _STRUCT_BASE.pack(*fields)
    if track is not None:
        raw += _STRUCT_EXTRAS.pack(0.0, 0.0, 0.0, 0.0, track)
    return raw


def _source():
    s = FMTelemetry()
    s._cars = {}
    return s


def test_position_index_is_position():
    # Guard the hand count above: the probe lands on PositionX. X comes back
    # negated (see the next test); Y and Z pass straight through.
    d = _source()._parse(_packet(pos=(12.5, 3.0, -40.0)))
    assert (d.pos_x, d.pos_y, d.pos_z) == (-12.5, 3.0, -40.0)
    assert d.pos_valid


def test_x_is_negated_so_the_map_is_not_mirrored():
    # Checked on a real FM recording: X passed through unchanged drew the
    # circuit mirror-imaged. Do not "fix" this back.
    d = _source()._parse(_packet(pos=(30.0, 0.0, 5.0)))
    assert d.pos_x == -30.0 and d.pos_z == 5.0


def test_origin_is_not_a_position():
    assert not _source()._parse(_packet()).pos_valid


def test_track_and_layout_from_ordinal():
    d = _source()._parse(_packet(pos=(1.0, 0.0, 1.0), track=17))
    assert d.track == "Road Atlanta (Club)"
    assert d.track_layout == "Club"


def test_layouts_of_one_circuit_are_different_tracks():
    a = _source()._parse(_packet(pos=(1.0, 0.0, 1.0), track=21)).track
    b = _source()._parse(_packet(pos=(1.0, 0.0, 1.0), track=22)).track
    assert a != b and a.startswith("Silverstone") and b.startswith("Silverstone")


def test_unknown_ordinal_still_names_the_track():
    d = _source()._parse(_packet(pos=(1.0, 0.0, 1.0), track=99999))
    assert d.track == "Track 99999" and d.track_layout == ""


def test_fm7_packet_has_no_track():
    assert _source()._parse(_packet(pos=(1.0, 0.0, 1.0))).track == ""


@pytest.mark.parametrize("dx,dz,expected", [
    (0.0, 10.0, 0.0),                # +Z is heading 0
    (-10.0, 0.0, math.pi / 2),       # game -X is model +X: a quarter turn clockwise
    (0.0, -10.0, math.pi),
])
def test_heading_follows_motion_in_the_model_convention(dx, dz, expected):
    s = _source()
    s._parse(_packet(pos=(100.0, 0.0, 100.0), track=17))
    d = s._parse(_packet(pos=(100.0 + dx, 0.0, 100.0 + dz), track=17))
    assert abs(math.remainder(d.heading - expected, 2 * math.pi)) < 1e-3


def test_heading_holds_when_barely_moving():
    s = _source()
    s._parse(_packet(pos=(0.0, 0.0, 1.0), track=17))
    h = s._parse(_packet(pos=(10.0, 0.0, 1.0), track=17)).heading
    jitter = s._parse(_packet(pos=(10.0, 0.0, 1.1), track=17)).heading
    assert jitter == h


def test_table_has_distinct_keys():
    keys = [forza_tracks.track_key(c, l) for c, l, _ in forza_tracks.TRACKS.values()]
    assert len(keys) == len(set(keys))


# --- Live delta (v0.149.0) -------------------------------------------------

from core.telemetry_model import TelemetryData  # noqa: E402

_R = 100.0
_LAP_M = 2 * math.pi * _R


def _drive(src, lap, seconds, best=0.0, last=0.0, start_t=0.0, steps=400,
           frac_from=0.0, frac_to=1.0):
    """Drive part of a lap round a circle at constant speed; returns the
    deltas seen. Feeds _update_delta directly, as _parse would."""
    out = []
    for i in range(steps):
        f = frac_from + (frac_to - frac_from) * i / steps
        a = 2 * math.pi * f
        d = TelemetryData(lap_number=lap, lap_time=start_t + seconds * f,
                          last_lap=last, best_lap=best, pos_valid=True,
                          pos_x=_R * math.cos(a), pos_z=_R * math.sin(a))
        src._update_delta(d, 0.0, src._laps.update(d))
        out.append(d.delta)
    return out


def _cross(src, lap, last, best):
    d = TelemetryData(lap_number=lap, lap_time=0.01, last_lap=last,
                      best_lap=best, pos_valid=True, pos_x=_R, pos_z=0.0)
    src._update_delta(d, 0.0, src._laps.update(d))
    return d


def test_delta_against_the_best_lap():
    s = _source()
    _drive(s, 1, 60.0)                       # lap 1: 60 s
    _cross(s, 2, last=60.0, best=60.0)       # the game's best → reference
    deltas = _drive(s, 2, 66.0, best=60.0, last=60.0)   # 10 % slower
    assert abs(deltas[200] - 3.0) < 0.3      # halfway: 33 s vs 30 s
    assert deltas[-1] > 5.0


def test_no_reference_from_a_lap_the_game_did_not_take_as_best():
    # Forza leaves an invalidated lap out of BestLap; such a lap must not
    # become the reference even if it was the quickest driven.
    s = _source()
    _drive(s, 1, 55.0)
    _cross(s, 2, last=55.0, best=60.0)       # best is an older 60 s lap
    assert all(v == 0.0 for v in _drive(s, 2, 66.0, best=60.0, last=55.0))


def test_no_reference_from_a_lap_joined_part_way():
    s = _source()
    _drive(s, 1, 60.0, start_t=30.0, frac_from=0.5)     # joined at halfway
    _cross(s, 2, last=60.0, best=60.0)
    assert all(v == 0.0 for v in _drive(s, 2, 60.0, best=60.0, last=60.0))


def test_flashback_trims_to_the_restored_lap_time():
    s = _source()
    _drive(s, 1, 60.0)
    _cross(s, 2, last=60.0, best=60.0)
    _drive(s, 2, 60.0, best=60.0, last=60.0, frac_to=0.5, steps=200)
    # Rewind 5 s: the car is put back ~42 m with the clock at 25 s.
    a = 2 * math.pi * (25.0 / 60.0)
    d = TelemetryData(lap_number=2, lap_time=25.0, last_lap=60.0, best_lap=60.0,
                      pos_valid=True, pos_x=_R * math.cos(a), pos_z=_R * math.sin(a))
    s._update_delta(d, 0.0, s._laps.update(d))
    rest = _drive(s, 2, 60.0, best=60.0, last=60.0, start_t=25.0 - 60.0 * 25.0 / 60.0,
                  frac_from=25.0 / 60.0)
    # Driven at the reference pace after the rewind: delta stays near zero.
    assert all(abs(v) < 0.3 for v in rest[5:])


# --- Tyre temperatures arrive in Fahrenheit ---------------------------------

def test_tyre_temps_are_converted_to_celsius():
    # Data Out reports tyre temperature in FAHRENHEIT: a healthy 93 C tyre
    # arrived as 200 and read as cooking on every widget and on the rim.
    fields = list(_STRUCT_BASE.unpack(b"\x00" * _SIZE_FM7))
    fields[0] = 1
    fields[2] = 8000.0
    fields[_POS:_POS + 3] = (1.0, 0.0, 1.0)
    t = _POS + 3 + 3                   # after position, speed, power, torque
    fields[t:t + 4] = (212.0, 200.0, 176.0, 32.0)
    d = _source()._parse(_STRUCT_BASE.pack(*fields))
    assert d.tyre_temp == (100.0, 93.3, 80.0, 0.0)


def test_forza_horizon_converts_too():
    from telemetry.fh6 import _f_to_c
    assert _f_to_c(200.0) == 93.3 and _f_to_c(32.0) == 0.0
