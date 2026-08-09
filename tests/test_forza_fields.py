"""Forza → TelemetryData field wiring.

Three values sat unpacked-but-unused in the Forza packet until the rally
dashboard needed them. Each is easy to wire to the wrong model field, and the
mistakes are silent — a cumulative distance in `lap_distance` still renders a
plausible number — so the mapping is pinned here by feeding real packets
through the parser.

The packet slot for each field is *found by probing* rather than hard-coded:
the structs are ~78 values long, so a hand-counted index would be its own
source of error and would rot the moment a field is inserted.
"""
import pytest

from core.telemetry_model import TelemetryData
from telemetry.fh6 import FH6Telemetry, _STRUCT as _FH6_STRUCT, _PACKET_SIZE
from telemetry.fm import FMTelemetry, _STRUCT_BASE as _FM_STRUCT, _SIZE_FM7

# (source class, struct, packet size) for the two Forza titles, which share
# this part of the layout.
_SOURCES = [
    pytest.param(FH6Telemetry, _FH6_STRUCT, _PACKET_SIZE, id='fh6'),
    pytest.param(FMTelemetry, _FM_STRUCT, _SIZE_FM7, id='fm'),
]


def _base_fields(struct_obj, size):
    """An all-zero packet with just enough set for `_parse` to accept it."""
    fields = list(struct_obj.unpack(b'\x00' * size))
    fields[0] = 1           # IsRaceOn — _parse returns None without it
    fields[2] = 8000.0      # EngineMaxRpm, so the RPM calibrator has input
    return fields


def _parse_with(source, struct_obj, size, index, value):
    fields = _base_fields(struct_obj, size)
    fields[index] = value
    return source._parse(struct_obj.pack(*fields))


def _slot_driving(source, struct_obj, size, attr, probe, expected):
    """The packet index whose value reaches `attr`, or None."""
    fields = _base_fields(struct_obj, size)
    for index, current in enumerate(fields):
        if index < 3 or isinstance(current, float) != isinstance(probe, float):
            continue
        data = _parse_with(source, struct_obj, size, index, probe)
        if data is not None and getattr(data, attr) == pytest.approx(expected):
            return index
    return None


def _source(source_cls):
    source = source_cls()
    source._cars = {}       # skip the CSV lookup
    return source


@pytest.mark.parametrize('source_cls,struct_obj,size', _SOURCES)
def test_distance_travelled_is_populated_and_is_not_lap_distance(
        source_cls, struct_obj, size):
    """Forza's DistanceTraveled is cumulative for the session. Mapping it to
    lap_distance — a position around one lap that resets at the S/F line —
    would corrupt every consumer of that field."""
    source = _source(source_cls)
    index = _slot_driving(source, struct_obj, size,
                          'distance_travelled', 4321.0, 4321.0)
    assert index is not None, "no packet slot drives distance_travelled"

    data = _parse_with(source, struct_obj, size, index, 4321.0)
    assert data.distance_travelled == pytest.approx(4321.0)
    assert data.lap_distance == 0.0, "cumulative distance leaked into lap_distance"


@pytest.mark.parametrize('source_cls,struct_obj,size', _SOURCES)
def test_session_elapsed_is_populated_and_is_not_lap_time(
        source_cls, struct_obj, size):
    """session_elapsed is the clock that matches distance_travelled; pairing
    that distance with lap_time instead reports a multiple of the real speed."""
    source = _source(source_cls)
    index = _slot_driving(source, struct_obj, size,
                          'session_elapsed', 987.0, 987.0)
    assert index is not None, "no packet slot drives session_elapsed"

    data = _parse_with(source, struct_obj, size, index, 987.0)
    assert data.session_elapsed == pytest.approx(987.0)
    assert data.lap_time == 0.0, "race time leaked into lap_time"


@pytest.mark.parametrize('source_cls,struct_obj,size', _SOURCES)
def test_handbrake_is_normalised_like_the_other_pedals(
        source_cls, struct_obj, size):
    """The packet carries a 0–255 byte; the model contract is 0.0–1.0, the
    same as throttle and brake."""
    source = _source(source_cls)
    index = _slot_driving(source, struct_obj, size, 'handbrake', 255, 1.0)
    assert index is not None, "no packet slot drives handbrake"

    data = _parse_with(source, struct_obj, size, index, 128)
    assert data.handbrake == pytest.approx(128 / 255.0, abs=0.001)
    assert data.throttle == 0.0 and data.brake == 0.0, "handbrake hit another pedal"


def test_sources_without_these_fields_report_zero():
    """Every other source leaves them at the dataclass default, so widgets
    read 0.0 rather than hitting a missing attribute."""
    data = TelemetryData()
    assert data.distance_travelled == 0.0
    assert data.session_elapsed == 0.0
    assert data.handbrake == 0.0
