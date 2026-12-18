"""Which screen the rim is told to show, and when.

The garage rule has two near-misses that matter more than the happy path,
because both put a splash over the driver's instruments at the worst possible
moment: a race start (stationary, zero laps, on the grid) and a race pit stop
(stationary, zero laps if it is lap one, in the pits). Neither is the garage.
"""
import time
import types

import pytest

from core.app import App, _GARAGE_SPEED_KMH, _LAUNCH_THROTTLE, _RIM_DWELL_S
from core.rim_link import (RIM_GARAGE, RIM_LIVE, RIM_NO_TELEMETRY, RIM_PAUSED)
from core.telemetry_model import TelemetryData


class FakeSource:
    """Just enough source for the status policy: a settable arrival time."""

    def __init__(self, last_packet=None):
        self._last_packet = time.monotonic() if last_packet is None else last_packet

    @property
    def last_packet_time(self):
        return self._last_packet


def make_app(source=None, lap_count=0):
    app = App(source or FakeSource())
    app._session_logger = types.SimpleNamespace(lap_count=lap_count)
    return app


def manager_with(top_speed=0.0):
    return types.SimpleNamespace(session=types.SimpleNamespace(top_speed=top_speed))


# ------------------------------------------------------------- _in_garage

def test_stationary_before_the_first_lap_is_the_garage():
    d = TelemetryData(speed=0.0, session_type="hotlap")
    assert App._in_garage(d, lap_count=0) is True


def test_moving_is_never_the_garage():
    d = TelemetryData(speed=_GARAGE_SPEED_KMH + 1, session_type="hotlap")
    assert App._in_garage(d, lap_count=0) is False


def test_after_a_lap_is_never_the_garage():
    # A car stopped on track with a lap banked is a spin or a red flag, not
    # the garage — and blanking the rim there helps nobody.
    d = TelemetryData(speed=0.0, session_type="hotlap")
    assert App._in_garage(d, lap_count=1) is False


def test_a_race_start_stops_being_the_garage_as_the_throttle_builds():
    # On the grid: stationary, zero laps, never moved. That IS the garage
    # until the driver loads the clutch — after which a splash over the rev
    # ring through the lights would be the worst screen in the product.
    grid = TelemetryData(speed=0.0, session_type="race", throttle=0.0)
    assert App._in_garage(grid, lap_count=0, top_speed=0.0) is True

    launching = TelemetryData(speed=0.0, session_type="race",
                              throttle=_LAUNCH_THROTTLE)
    assert App._in_garage(launching, lap_count=0, top_speed=0.0) is False


def test_a_race_car_that_has_already_moved_is_not_in_the_garage():
    # A first-lap spin that stopped the car is stationary with zero laps.
    # `top_speed` is what separates it from the grid.
    spun = TelemetryData(speed=0.0, session_type="race")
    assert App._in_garage(spun, lap_count=0, top_speed=180.0) is False


def test_a_pit_stop_is_never_the_garage():
    # The trap this rule exists to avoid. Stationary, in the pits, and during
    # a race the car has plainly moved — so `top_speed` carries it. The rim
    # must keep showing speed, gear and the limiter for the release.
    stopped = TelemetryData(speed=0.0, session_type="race", in_pits=True)
    assert App._in_garage(stopped, lap_count=0, top_speed=200.0) is False
    assert App._in_garage(stopped, lap_count=8, top_speed=200.0) is False


# ------------------------------------------------------------ _rim_status

def test_silence_reads_as_no_telemetry():
    app = make_app(FakeSource(last_packet=0.0))       # never heard anything
    st = app._rim_status(TelemetryData(), manager_with())
    assert st == RIM_NO_TELEMETRY


def test_a_stale_feed_reads_as_no_telemetry():
    app = make_app(FakeSource(last_packet=time.monotonic() - 30.0))
    assert app._rim_status(TelemetryData(speed=200.0),
                           manager_with()) == RIM_NO_TELEMETRY


def test_driving_reads_as_live_immediately():
    app = make_app()
    d = TelemetryData(speed=200.0, session_type="race", lap_number=3)
    assert app._rim_status(d, manager_with(top_speed=250.0)) == RIM_LIVE


# -------------------------------------------------------------- the dwell

def test_a_one_frame_pause_blip_does_not_change_the_screen():
    # Forza and GT7 report a stale packet AS paused. Without the dwell a
    # single dropped frame flashes PAUSED mid-corner.
    app = make_app()
    driving = TelemetryData(speed=200.0, lap_number=3)
    assert app._rim_status(driving, manager_with(250.0)) == RIM_LIVE

    blip = TelemetryData(speed=200.0, lap_number=3, game_paused=True)
    assert app._rim_status(blip, manager_with(250.0)) == RIM_LIVE
    assert app._rim_status(driving, manager_with(250.0)) == RIM_LIVE


def test_a_sustained_pause_does_change_the_screen():
    app = make_app()
    paused = TelemetryData(speed=200.0, lap_number=3, game_paused=True)
    app._rim_status(paused, manager_with(250.0))
    # Pretend the dwell has elapsed rather than sleeping through it.
    app._rim_status_since -= _RIM_DWELL_S + 0.1
    assert app._rim_status(paused, manager_with(250.0)) == RIM_PAUSED


def test_returning_to_live_is_never_delayed():
    # The asymmetry is the whole point: arriving at a splash can wait half a
    # second, leaving one cannot — that half second is the driver's
    # instruments missing.
    app = make_app()
    paused = TelemetryData(speed=200.0, lap_number=3, game_paused=True)
    app._rim_status(paused, manager_with(250.0))
    app._rim_status_since -= _RIM_DWELL_S + 0.1
    assert app._rim_status(paused, manager_with(250.0)) == RIM_PAUSED

    driving = TelemetryData(speed=200.0, lap_number=3)
    assert app._rim_status(driving, manager_with(250.0)) == RIM_LIVE


def test_the_garage_also_serves_the_dwell():
    # A car creeping at 4.9 km/h would otherwise flicker the splash on and
    # off as it crosses the threshold.
    app = make_app()
    garage = TelemetryData(speed=0.0, session_type="hotlap", track="Spa")
    assert app._rim_status(garage, manager_with()) == RIM_LIVE   # dwelling
    app._rim_status_since -= _RIM_DWELL_S + 0.1
    assert app._rim_status(garage, manager_with()) == RIM_GARAGE


def test_the_box_between_runs_is_the_garage():
    # The case that gives the screen anything to show: stopped in the pits
    # with laps banked, so a best lap and a lap count exist.
    box = TelemetryData(speed=0.0, session_type="practice", in_pits=True)
    assert App._in_garage(box, lap_count=4, top_speed=250.0) is True

    quali = TelemetryData(speed=0.0, session_type="qualifying", in_pits=True)
    assert App._in_garage(quali, lap_count=2, top_speed=250.0) is True


def test_a_race_pit_stop_is_still_not_the_garage():
    # The trap the session gate exists for. Same description — stationary,
    # in the pits, laps banked — but blanking the rim here hides speed, gear
    # and the limiter at the release.
    stop = TelemetryData(speed=0.0, session_type="race", in_pits=True)
    assert App._in_garage(stop, lap_count=8, top_speed=250.0) is False


def test_stopped_on_track_with_laps_banked_is_not_the_garage():
    # A spin or a red flag. `in_pits` is what separates it from the box.
    spun = TelemetryData(speed=0.0, session_type="practice", in_pits=False)
    assert App._in_garage(spun, lap_count=4, top_speed=250.0) is False
