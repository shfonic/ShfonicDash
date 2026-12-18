"""Sector times from a map's sector lines (core/sector_timer.py), for a
source with no sectors and no lap distance — Forza Motorsport."""
import json
import math
import os

from core.lap_tracker import LapCompleted, LapTracker
from core.sector_timer import SectorTimer, sector_fractions
from core.telemetry_model import TelemetryData

R = 100.0
N = 400
LINE = [(R * math.cos(2 * math.pi * i / N), R * math.sin(2 * math.pi * i / N))
        for i in range(N + 1)]
THIRDS = [1 / 3, 2 / 3]


class Driver:
    """Drives laps round the circle, feeding a real LapTracker and the timer
    the way the Forza parser does. Laps never send a lap distance.

    The parser's own tracker runs *before* the timer fills the sector fields,
    so its events carry no splits; the session logger and SessionHistory each
    run their own tracker on the finished frame. `frame` returns what such a
    downstream tracker sees, which is what the lap history is built from."""

    def __init__(self, timer):
        self.timer, self.laps = timer, LapTracker()
        self.downstream = LapTracker()
        self.lap, self.last, self.best = 1, 0.0, 0.0
        self.frames = []

    def frame(self, u, lap_time, lap=None):
        a = 2 * math.pi * u
        d = TelemetryData(lap_number=self.lap if lap is None else lap,
                          lap_time=lap_time, last_lap=self.last,
                          best_lap=self.best, pos_valid=True,
                          pos_x=R * math.cos(a), pos_z=R * math.sin(a))
        self.timer.update(d, self.laps.update(d))
        self.frames.append(d)
        return d, self.downstream.update(d)

    def lap_at(self, sector_s, steps=600):
        """One lap from the line, each third taking sector_s[k] seconds."""
        t = 0.0
        for i in range(steps):
            u = i / steps
            k = min(int(u * 3), 2)
            frac = u * 3 - k
            t = sum(sector_s[:k]) + sector_s[k] * frac
            self.frame(u, t)
        total = sum(sector_s)
        self.last = total
        self.best = total if not self.best else min(self.best, total)
        self.lap += 1
        return self.frame(0.0, 0.01)


def _timer():
    return SectorTimer(LINE, THIRDS)


def test_three_sectors_from_two_lines():
    dr = Driver(_timer())
    dr.lap_at((20.0, 25.0, 15.0))
    d, events = dr.lap_at((21.0, 24.0, 16.0))
    comp = [e for e in events if isinstance(e, LapCompleted)][0]
    assert abs(comp.s1 - 21.0) < 0.05
    assert abs(comp.s2 - 24.0) < 0.05
    assert abs(comp.s3 - 16.0) < 0.05


def test_split_time_is_interpolated_between_packets():
    # Coarse packets: the line falls between two frames, and the split must
    # be where the car crossed it, not the time of the next packet.
    dr = Driver(_timer())
    dr.lap_at((20.0, 25.0, 15.0), steps=60)
    _, events = dr.lap_at((20.0, 25.0, 15.0), steps=60)
    comp = [e for e in events if isinstance(e, LapCompleted)][0]
    assert abs(comp.s1 - 20.0) < 0.05 and abs(comp.s2 - 25.0) < 0.05


def test_fields_match_the_f1_convention():
    dr = Driver(_timer())
    dr.lap_at((20.0, 25.0, 15.0))
    # Mid S3 of lap 2: sector 2, S1 as a duration, S2 cumulative.
    for i in range(500):
        u = i / 600
        k = min(int(u * 3), 2)
        t = sum((20.0, 25.0, 15.0)[:k]) + (20.0, 25.0, 15.0)[k] * (u * 3 - k)
        d, _ = dr.frame(u, t)
    assert d.sector == 2
    assert abs(d.sector1_time - 20.0) < 0.05
    assert abs(d.sector2_time - 45.0) < 0.05


def test_flags_purple_for_a_session_best_green_otherwise():
    dr = Driver(_timer())
    dr.lap_at((20.0, 25.0, 15.0))
    d, _ = dr.lap_at((19.0, 26.0, 15.5))
    assert d.sector1_flag == "purple"       # 19 beats 20
    assert d.sector2_flag == "green"        # 26 does not beat 25
    assert d.sector3_flag == "green"
    assert abs(d.best_sector1 - 19.0) < 0.05 and abs(d.best_sector2 - 25.0) < 0.05


def test_joined_part_way_times_nothing_until_the_next_lap():
    dr = Driver(_timer())
    for i in range(300, 380):                 # joined at halfway, in S2
        dr.frame(i / 600, 30.0 + (i - 300) * 0.1)
    d = dr.frames[-1]
    assert d.sector == 1 and d.sector1_time == 0.0
    for i in range(380, 600):                 # on round to the line
        dr.frame(i / 600, 30.0 + (i - 300) * 0.1)
    dr.last = 60.0
    dr.lap = 2
    d, events = dr.frame(0.0, 0.01)
    comp = [e for e in events if isinstance(e, LapCompleted)]
    assert comp and comp[0].s1 == 0.0          # no fabricated split
    assert d.sector3_flag == ""                 # and no S3 from a guess


def test_flashback_undoes_splits_past_where_the_car_lands():
    dr = Driver(_timer())
    dr.lap_at((20.0, 25.0, 15.0))
    for i in range(0, 450):                   # into S3 of lap 2
        u = i / 600
        k = min(int(u * 3), 2)
        dr.frame(u, sum((20.0, 25.0, 15.0)[:k]) + (20.0, 25.0, 15.0)[k] * (u * 3 - k))
    assert dr.frames[-1].sector == 2
    # Flashback into S2: clock back to 30 s, car back to 0.5 of the lap.
    d, events = dr.frame(0.5, 30.0)
    assert d.sector == 1 and d.sector2_time == 0.0
    assert abs(d.sector1_time - 20.0) < 0.05    # S1 still stands


def test_a_teleport_across_a_line_is_not_a_crossing():
    dr = Driver(_timer())
    dr.frame(0.2, 10.0)
    dr.frame(0.21, 10.5)
    d, _ = dr.frame(0.6, 11.0)                # jumped past S2's line
    assert d.sector1_time == 0.0


def test_not_two_lines_means_no_sector_times():
    assert not SectorTimer(LINE, [0.5]).active
    assert not SectorTimer(LINE, [0.25, 0.5, 0.75]).active
    d = TelemetryData(pos_valid=True, pos_x=R, pos_z=0.0, lap_time=5.0)
    SectorTimer(LINE, [0.5]).update(d, [])
    assert d.sector1_time == 0.0 and d.sector == 0


def test_sector_fractions_from_the_map():
    m = {"game_track_length_m": 3000.0,
         "sectors": [{"index": 2, "lap_dist_m": 2000.0}, {"index": 1, "lap_dist_m": 900.0}]}
    assert sector_fractions(m) == [0.3, 2000.0 / 3000.0]
    assert sector_fractions({"sectors": []}) == []


def test_the_forza_parser_times_sectors_from_the_map(tmp_path):
    from telemetry.fm import FMTelemetry
    with open(os.path.join(str(tmp_path), "fm_ring.json"), "w") as f:
        json.dump({"game": "fm", "track": "Ring (Club)",
                   "game_track_length_m": 2 * math.pi * R,
                   "sectors": [{"index": 1, "pos": [0, 0], "lap_dist_m": 2 * math.pi * R / 3},
                               {"index": 2, "pos": [0, 0], "lap_dist_m": 4 * math.pi * R / 3}],
                   "lines": {"gt3": {"racing_line": [list(p) for p in LINE]}}}, f)
    src = FMTelemetry(tracks_dir=str(tmp_path))
    out = []
    for i in range(400):
        u = i / 600
        a = 2 * math.pi * u
        d = TelemetryData(track="Ring (Club)", car_class="gt3", lap_number=1,
                          lap_time=u * 60.0, pos_valid=True,
                          pos_x=R * math.cos(a), pos_z=R * math.sin(a))
        src._update_sectors(d, src._laps.update(d))
        out.append(d)
    assert out[-1].sector == 1 and abs(out[-1].sector1_time - 20.0) < 0.05


def test_the_forza_parser_without_a_map_times_nothing(tmp_path):
    from telemetry.fm import FMTelemetry
    src = FMTelemetry(tracks_dir=str(tmp_path))
    d = TelemetryData(track="Nowhere (GP)", pos_valid=True, pos_x=R, pos_z=0.0)
    src._update_sectors(d, [])
    assert src._sector_timer is None and d.sector1_time == 0.0
