"""The rim display wire format: docs/rim-protocol.md.

Worth testing more than most of this repo, because the far end is a separate
codebase in a different language that cannot be run from here. A field that
silently changes width is not a crash — it is a display in a moving car
showing plausible, wrong numbers.
"""
import struct

import pytest

from core.rim_link import (CAR_F1, CAR_F1_2026, CAR_F2, CAR_GENERIC, MAGIC,
                           MAGIC_UI, PAYLOAD_LEN, RIM_GARAGE, RIM_LIVE,
                           RIM_MENU, RIM_NO_TELEMETRY, RIM_PAUSED,
                           FLAG_GREEN, FLAG_NONE, FLAG_RED, FLAG_SC,
                           FLAG_YELLOW, FUEL_UNKNOWN, RimLink, UI_START,
                           VERSION, crc16, encode, encode_ui, rgb565)
from core.telemetry_model import TelemetryData


def unpack(frame):
    """Decode a frame the way src/link.cpp does, and fail the same way."""
    assert frame[:2] == MAGIC
    version, length = frame[2], frame[3]
    assert version == VERSION
    body, got = frame[2:4 + length], struct.unpack("<H", frame[4 + length:])[0]
    assert crc16(body) == got, "CRC mismatch"
    return struct.unpack("<BBHHBBBBBBBBBBhHBBBBBHHHBBBBHhBBBBB", frame[4:4 + length])


# Payload offsets, as docs/rim-protocol.md numbers them. Indexing from the
# end of the frame instead was brittle in exactly the way this protocol
# invites: appending `flag` moved `fuel` from [-3] to [-4] and broke four
# tests that had nothing to do with flags.
_OFF_FUEL, _OFF_FLAG = 31, 32


def field(frame, offset):
    return frame[4 + offset]


def test_crc_matches_the_published_check_vector():
    # CRC-16/CCITT-FALSE's standard check value. If this fails the firmware
    # will reject every frame, and nothing else in this file means anything.
    assert crc16(b"123456789") == 0x29B1


def test_frame_is_the_documented_shape():
    frame = encode(TelemetryData())
    assert frame[3] == PAYLOAD_LEN, "payload length must match the spec"
    assert len(frame) == PAYLOAD_LEN + 6


def test_payload_only_ever_grows():
    # Fields are appended and `length` is how old firmware copes. If this
    # number ever goes DOWN, every field after the cut silently shifts and
    # a rim built against the longer payload reads garbage without noticing.
    assert PAYLOAD_LEN >= 31


def test_payload_stays_under_the_firmware_ceiling():
    # link.cpp has FRAME_MAX 64 and rejects `length + 6 > FRAME_MAX`, so any
    # rim already flashed can never accept more than 58 payload bytes. Past
    # that a frame is not truncated — it is read as a false magic and
    # dropped, and the panel goes blank. This is the wall, not a guideline.
    assert PAYLOAD_LEN <= 58
    assert len(encode(TelemetryData())) <= 64


def test_round_trip_carries_the_values():
    d = TelemetryData(gear="7", speed=263, rpm=12500, throttle=0.84, brake=0.0,
                      car_class="formula1", drs_available=True, drs_active=True,
                      ers_deploy_mode=2)
    car, gear, speed, rpm, thr, brk, flags, ers = unpack(encode(d))[:8]
    assert (car, chr(gear), speed, rpm, ers) == (CAR_F1, "7", 263, 12500, 2)
    assert thr == int(0.84 * 255) and brk == 0
    assert flags & 0b11 == 0b11          # drs available + active


@pytest.mark.parametrize("car_class,expected", [
    ("formula1", CAR_F1),
    ("formula1_2017", CAR_F1),      # borrows the F1 systems, as the dash does
    ("formula1_classic", CAR_F1),
    ("formula1_2026", CAR_F1_2026),
    ("f2", CAR_F2),
    ("gt3", CAR_GENERIC),
    ("", CAR_GENERIC),
])
def test_car_class_maps_to_the_right_systems(car_class, expected):
    # Not cosmetic: the 2026 regulations deleted DRS, so a 2026 car must
    # never be told to draw a DRS chip.
    assert unpack(encode(TelemetryData(car_class=car_class)))[0] == expected


def test_2026_flags_are_aero_and_boost_not_drs():
    d = TelemetryData(car_class="formula1_2026", active_aero_mode="straight",
                      active_aero_available=True, boost_available=True,
                      boost_active=True)
    flags = unpack(encode(d))[6]
    assert flags & (1 << 2) and flags & (1 << 3)      # aero available + straight
    assert flags & (1 << 4) and flags & (1 << 5)      # boost available + active


@pytest.mark.parametrize("charge,expected", [(0.0, 0), (0.63, 160), (1.0, 255), (2.0, 255)])
def test_battery_charge_rides_in_the_reserved_byte(charge, expected):
    # ers_store took one half of the original reserved u16 rather than
    # extending the payload — which is what reserved bytes are for, and why
    # firmware written before the field existed ignores it as it always did.
    # (The payload has since grown for other fields; that is a length change
    # and a different mechanism. This test is about the byte's position.)
    assert unpack(encode(TelemetryData(car_class="formula1",
                                       ers_stored_energy=charge)))[8] == expected


def test_pit_and_pause_are_flags():
    flags = unpack(encode(TelemetryData(pit_limiter=True, game_paused=True)))[6]
    assert flags & (1 << 6) and flags & (1 << 7)


@pytest.mark.parametrize("speed,expected", [(-5, 0), (0, 0), (70000, 65535)])
def test_speed_is_clamped_not_wrapped(speed, expected):
    # struct would raise on out-of-range, and a wrap would read as a sudden
    # 65000 km/h on the panel. Either is worse than a clamp.
    assert unpack(encode(TelemetryData(speed=speed)))[2] == expected


@pytest.mark.parametrize("value,expected", [(-1.0, 0), (0.0, 0), (0.5, 127), (1.0, 255), (9.9, 255)])
def test_pedals_clamp_to_a_byte(value, expected):
    assert unpack(encode(TelemetryData(throttle=value)))[4] == expected


def test_unknown_gear_falls_back_rather_than_emitting_junk():
    # Sources disagree about neutral; anything unexpected becomes 'N' so the
    # panel never renders a stray glyph.
    assert chr(unpack(encode(TelemetryData(gear="")))[1]) == "N"
    assert chr(unpack(encode(TelemetryData(gear="?")))[1]) == "N"
    assert chr(unpack(encode(TelemetryData(gear="R")))[1]) == "R"


def test_a_corrupted_byte_is_caught():
    frame = bytearray(encode(TelemetryData(speed=200)))
    frame[5] ^= 0xFF
    with pytest.raises(AssertionError):
        unpack(bytes(frame))


def test_tyre_temperatures_travel_in_corner_order():
    d = TelemetryData(tyre_temp=(96.4, 98.9, 101.2, 99.0))
    assert unpack(encode(d))[10:14] == (96, 98, 101, 99)


def test_missing_tyre_data_does_not_raise():
    # Sources that report no tyres at all (and GT7, which reports four) must
    # both encode; a short tuple is padded rather than crashing the sender.
    assert unpack(encode(TelemetryData(tyre_temp=())))[10:14] == (0, 0, 0, 0)
    assert unpack(encode(TelemetryData(tyre_temp=(90, 91))))[10:14] == (90, 91, 0, 0)


@pytest.mark.parametrize("name,expected", [
    ("Soft", 1), ("SuperSoft", 1), ("Ultra Soft", 1),
    ("Medium", 2), ("Hard", 3), ("Inter", 4), ("Wet", 5),
    ("DHE", 0), ("", 0), (None, 0),          # unknown: blank beats wrong
])
def test_compound_names_collapse_to_the_five_the_rim_can_draw(name, expected):
    assert unpack(encode(TelemetryData(tyre_compound=name)))[9] == expected


@pytest.mark.parametrize("delta,expected", [
    (-0.342, -342), (0.0, 0), (1.5, 1500),
    (-99.0, -32000), (99.0, 32000),          # clamped, never wrapped
])
def test_delta_is_signed_milliseconds_and_clamped(delta, expected):
    assert unpack(encode(TelemetryData(delta=delta)))[14] == expected


def test_lap_time_is_centiseconds():
    assert unpack(encode(TelemetryData(last_lap=81.456)))[15] == 8145
    assert unpack(encode(TelemetryData(last_lap=0.0)))[15] == 0
    # A 20-minute lap would overflow the u16, so it saturates rather than
    # wrapping to something that looks like a plausible time.
    assert unpack(encode(TelemetryData(last_lap=9999.0)))[15] == 65500


def test_race_position_rides_along():
    car = TelemetryData(position=3, total_cars=20, lap_number=12)
    assert unpack(encode(car))[16:19] == (3, 20, 12)


@pytest.mark.parametrize("rpm,top,expected", [
    (5000, 12500, 102),      # an F1 engine idles at 40% of its limit
    (12500, 12500, 255),
    (0, 12500, 0),
    (9000, 0, 0),            # no limit reported: nothing to be a fraction of
    (20000, 12500, 255),     # over the limit clamps rather than wrapping
])
def test_rev_fraction_drives_the_outer_ring(rpm, top, expected):
    # Deliberately rpm/max_rpm and NOT rev_lights_percent, which
    # ShiftLightsWidget rightly prefers on the cockpit screen: the two
    # disagree, and this ring sits around a printed rpm figure it has to
    # match.
    assert unpack(encode(TelemetryData(rpm=rpm, max_rpm=top)))[19] == expected


def test_the_payload_length_is_pinned():
    # Asserted as a literal rather than derived from PAYLOAD_LEN, so that
    # growing the payload is a deliberate act with a failing test attached.
    # That is this test's whole job, and it has already caught five
    # additions (status, the lap times, to_beat, fuel, flag, pit, the
    # session clock, the SC delta + phase, the lap menu, the units) from
    # going in unnoticed.
    assert encode(TelemetryData())[3] == 44
    assert len(encode(TelemetryData())) == 50


# ---------------------------------------------------------------- pit

def test_pit_phase_and_limit_ride_at_the_tail():
    frame = unpack(encode(TelemetryData(pit_speed_limit=60.0), pit=1))
    assert frame[26:28] == (1, 60)


def test_no_pit_by_default_and_unreported_limit_is_zero():
    # 0 is "the game did not say" — the rim must not colour against a guess.
    assert unpack(encode(TelemetryData()))[26:28] == (0, 0)


def test_an_unknown_pit_phase_is_sent_as_none():
    assert unpack(encode(TelemetryData(), pit=9))[26] == 0


# ---------------------------------------------------------------- clock

def test_session_time_left_is_whole_seconds():
    assert unpack(encode(TelemetryData(session_time_remaining=412.7)))[28] == 412


def test_no_clock_is_zero():
    assert unpack(encode(TelemetryData()))[28] == 0


# ---------------------------------------------------------------- status

def test_status_appends_without_disturbing_anything_before_it():
    d = TelemetryData(car_class="formula1", speed=263, gear="7", rpm=12500,
                      max_rpm=12500, tyre_temp=(96, 98, 101, 99))
    live = unpack(encode(d, RIM_LIVE))
    garage = unpack(encode(d, RIM_GARAGE))
    assert live[:20] == garage[:20], "status must not shift any earlier field"
    assert live[20] == RIM_LIVE and garage[20] == RIM_GARAGE


@pytest.mark.parametrize("status,expect_bit", [
    (RIM_LIVE, 0), (RIM_NO_TELEMETRY, 0), (RIM_GARAGE, 0),
    (RIM_PAUSED, 1), (RIM_MENU, 0),
])
def test_paused_flag_still_set_for_old_firmware(status, expect_bit):
    # Firmware built against the 24-byte payload has only bit 7 to read, and
    # an existing field never changes meaning. PAUSED must light it even
    # though `status` now carries the same fact.
    flags = unpack(encode(TelemetryData(), status))[6]
    assert (flags >> 7) & 1 == expect_bit


def test_game_paused_still_sets_the_bit_whatever_the_status():
    # The two sources of "paused" are independent: the Pi may send a non-
    # PAUSED status while the game's own flag is set (during the dwell, for
    # instance). The bit follows the game, not the screen choice.
    flags = unpack(encode(TelemetryData(game_paused=True), RIM_LIVE))[6]
    assert (flags >> 7) & 1 == 1


def test_unknown_status_is_sent_as_live_not_as_itself():
    # Clamping here rather than letting a bogus value reach the wire: the
    # firmware's own rule is that an unrecognised status falls back to the
    # paused flag, and a value neither side understands helps nobody.
    assert unpack(encode(TelemetryData(), 99))[20] == RIM_LIVE
    assert unpack(encode(TelemetryData(), -1))[20] == RIM_LIVE


# ------------------------------------------- the stopped-car readings

def test_lap_times_for_the_stopped_screens():
    d = TelemetryData(best_lap=80.914)
    assert unpack(encode(d, RIM_GARAGE, theoretical=80.102, to_beat=79.5))[21:24] \
        == (8091, 8010, 7950)


def test_absent_lap_times_are_zero_not_a_plausible_lap():
    # 0 means "nothing recorded"; the firmware draws no row rather than a
    # 0:00.00 that reads as an impossibly quick lap.
    assert unpack(encode(TelemetryData()))[21:24] == (0, 0, 0)


@pytest.mark.parametrize("field,idx", [("theoretical", 22), ("to_beat", 23)])
def test_stopped_readings_saturate_rather_than_wrap(field, idx):
    frame = encode(TelemetryData(), RIM_GARAGE, **{field: 9999.0})
    assert unpack(frame)[idx] == 65500


# ------------------------------------------------------- the SU card frame

def unpack_ui(frame):
    """Decode a card the way src/link.cpp's applyUi does."""
    assert frame[:2] == MAGIC_UI
    version, length = frame[2], frame[3]
    assert version == VERSION
    assert crc16(frame[2:4 + length]) == struct.unpack("<H", frame[4 + length:])[0]
    p = frame[4:4 + length]
    mode, colour, n1 = p[0], struct.unpack("<H", p[1:3])[0], p[3]
    line1 = p[4:4 + n1].decode("ascii")
    n2 = p[4 + n1]
    line2 = p[5 + n1:5 + n1 + n2].decode("ascii")
    return mode, colour, line1, line2


def test_card_round_trips():
    mode, colour, a, b = unpack_ui(encode_ui(UI_START, "F1 2025", "TAP TO START",
                                             (255, 59, 48)))
    assert (mode, a, b) == (UI_START, "F1 2025", "TAP TO START")
    assert colour == rgb565((255, 59, 48))


def test_a_card_never_exceeds_the_ceiling():
    # The limit that matters: past 58 payload bytes a frame is read as a
    # false magic and dropped, and the panel goes blank rather than
    # degrading. Two maximum lines must still fit.
    frame = encode_ui(UI_START, "X" * 60, "Y" * 60, (255, 255, 255))
    assert frame[3] <= 58 and len(frame) <= 64


def test_card_text_is_truncated_not_wrapped():
    _, _, a, _ = unpack_ui(encode_ui(UI_START, "A" * 40))
    assert a == "A" * 24


def test_non_ascii_becomes_a_question_mark():
    # The panel's font has no glyph for it, and a dropped character reads
    # as a typo where a '?' reads as a limit.
    _, _, a, _ = unpack_ui(encode_ui(UI_START, "Nürburgring"))
    assert a == "N?rburgring"


def test_an_empty_card_is_still_a_valid_frame():
    mode, colour, a, b = unpack_ui(encode_ui())
    assert (mode, colour, a, b) == (0, 0, "", "")


def test_the_card_uses_a_different_magic_from_state():
    # Old firmware scans for 'SR', sees 'S' then 'U', drops a byte and
    # rescans — so a card costs it 59 byte-drops and nothing else.
    assert encode_ui(UI_START, "x")[:2] == b"SU"
    assert encode(TelemetryData())[:2] == b"SR"


# --------------------------------------------- switched off, and back on again

class TestEnableDisable:
    """The feature is a setting now, so the link has to survive being
    switched off and on without main handing out a replacement object."""

    def test_a_fresh_link_is_not_running(self):
        assert RimLink("/dev/does-not-exist").running is False

    def test_nothing_is_banked_while_it_is_off(self):
        # Otherwise switching the rim on would flush a frame describing a
        # car from before it was switched on.
        link = RimLink("/dev/does-not-exist")
        link.update(TelemetryData(speed=200.0))
        link.set_idle(RIM_MENU)
        link.set_ui(UI_START, "F1 25", "HOLD TO START", 0xF800)
        assert link._frame == b"" and link._ui == b""

    def test_it_can_be_started_again_after_being_stopped(self):
        # start() guards on _running and builds a NEW thread, which is what
        # makes this legal — a joined thread cannot be restarted.
        link = RimLink("/dev/does-not-exist")
        link.start()
        assert link.running
        first = link._thread
        link.stop()
        assert not link.running
        link.start()
        try:
            assert link.running and link._thread is not first
        finally:
            link.stop()

    def test_starting_twice_does_not_make_a_second_thread(self):
        link = RimLink("/dev/does-not-exist")
        link.start()
        t = link._thread
        link.start()
        try:
            assert link._thread is t
        finally:
            link.stop()


class TestFuel:
    """The middle ring carries charge on a hybrid and fuel on everything
    else — which is how Forza and Project CARS, with no ERS or DRS to show,
    get a reading there instead of a gap."""

    def _fuel_byte(self, **kw):
        return field(encode(TelemetryData(**kw)), _OFF_FUEL)

    def test_fuel_is_a_percentage_of_tank(self):
        # A proportion, not a mass: the ring can only show a fraction of
        # something, and kilograms belong on the screen with room to label
        # them.
        assert self._fuel_byte(fuel_remaining=25.0, fuel_capacity=100.0) == 25
        assert self._fuel_byte(fuel_remaining=55.0, fuel_capacity=110.0) == 50
        assert self._fuel_byte(fuel_remaining=100.0, fuel_capacity=100.0) == 100

    def test_a_game_that_does_not_report_fuel_says_so(self):
        # 0xFF, not 0. An empty ring says "you are out"; no ring says "no
        # such reading" — the distinction that hides the hybrid ring on an
        # F2 car rather than drawing it flat. GT7 reports neither half.
        assert self._fuel_byte() == FUEL_UNKNOWN
        assert self._fuel_byte(fuel_remaining=40.0, fuel_capacity=0.0) == FUEL_UNKNOWN

    def test_nonsense_cannot_escape_the_byte(self):
        assert self._fuel_byte(fuel_remaining=-5.0, fuel_capacity=100.0) == 0
        assert self._fuel_byte(fuel_remaining=500.0, fuel_capacity=100.0) == 100

    def test_an_overfull_tank_is_not_mistaken_for_unknown(self):
        # 100% clamps to 100, never to 255 — a brimmed car must not read as
        # "this game has no fuel".
        assert self._fuel_byte(fuel_remaining=1e9, fuel_capacity=1.0) != FUEL_UNKNOWN

    def test_adding_a_field_is_a_length_change_not_a_version_change(self):
        """The tripwire that matters. Appending a field is a LENGTH change,
        which deployed firmware ignores via its bounds-checked reads; a
        VERSION change makes every rim already out there reject every frame
        (`if (ver != VERSION) return -1`)."""
        frame = encode(TelemetryData())
        assert frame[2] == VERSION, "version must not move to append a field"
        assert frame[3] == PAYLOAD_LEN
        assert len(frame) <= 64, "FRAME_MAX: an oversized frame blanks the rim"


class TestFlag:
    """The flag the Pi sends is FlagAlert's verdict, not the raw field."""

    def _flag(self, key):
        return field(encode(TelemetryData(), flag=key), _OFF_FLAG)

    def test_the_flags_the_rim_can_draw(self):
        assert self._flag("") == FLAG_NONE
        assert self._flag("yellow") == FLAG_YELLOW
        assert self._flag("red") == FLAG_RED
        assert self._flag("sc") == FLAG_SC
        assert self._flag("green") == FLAG_GREEN

    def test_an_unrecognised_flag_shows_nothing(self):
        # Never a guessed colour: a wrong flag on a steering wheel is worse
        # than no flag, because the driver acts on it.
        assert self._flag("mauve") == FLAG_NONE
        assert self._flag(None) == FLAG_NONE

    def test_case_does_not_matter(self):
        assert self._flag("YELLOW") == FLAG_YELLOW

    def test_the_default_is_no_flag(self):
        # Every other caller of encode() predates this argument.
        assert field(encode(TelemetryData()), _OFF_FLAG) == FLAG_NONE


# ---------------------------------------------------------------- safety car

def _sc_tail(frame):
    import struct as _s
    return _s.unpack_from("<hB", frame, 4 + 37)


def test_no_safety_car_sends_none():
    from core.rim_link import SC_DELTA_NONE, SC_PHASE_NONE
    assert _sc_tail(encode(TelemetryData(safety_car_delta=1.5))) == (
        SC_DELTA_NONE, SC_PHASE_NONE)


def test_vsc_delta_and_ending_phase_cross_the_wire():
    from core.rim_link import SC_PHASE_ENDING
    d = TelemetryData(safety_car="vsc", safety_car_delta=-0.84,
                      safety_car_phase="ending")
    assert _sc_tail(encode(d)) == (-8, SC_PHASE_ENDING)


def test_zero_delta_is_a_reading_not_none():
    from core.rim_link import SC_PHASE_DEPLOYED
    d = TelemetryData(safety_car="sc", safety_car_delta=0.0)
    assert _sc_tail(encode(d)) == (0, SC_PHASE_DEPLOYED)


def test_formation_lap_sends_no_delta():
    from core.rim_link import SC_DELTA_NONE, SC_PHASE_NONE
    d = TelemetryData(safety_car="sc", safety_car_delta=2.0,
                      safety_car_phase="formation")
    assert _sc_tail(encode(d)) == (SC_DELTA_NONE, SC_PHASE_NONE)
