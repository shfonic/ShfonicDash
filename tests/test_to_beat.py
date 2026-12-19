"""TO BEAT: the best lap at this game / car / track / session type from
earlier sessions, read from the records index (App._to_beat)."""
import os

from core.app import App
from core.telemetry_model import TelemetryData


def _csv(track, best, session_type="hotlap", excluded=False):
    rows = ["S,version,1", "S,game,f1_25", f"S,session_type,{session_type}",
            f"S,track,{track}", "S,car_class,formula1_2026",
            "S,started_at,2026-07-03T12:00:00",
            "H,lap_num,lap_time,s1,s2,s3,invalid,rewinds"]
    for i, t in enumerate((best + 1.2, best, best + 0.4), start=1):
        rows.append(f"L,{i},{t},{t / 3:.3f},{t / 3:.3f},{t / 3:.3f},0,0")
    if excluded:
        rows.append("X,excluded,1")
    return "\n".join(rows) + "\n"


def _app(logs_dir):
    a = App.__new__(App)
    a._logs_dir = str(logs_dir)
    a._rim_to_beat_combo = None
    a._rim_to_beat = 0.0
    return a


def _index(logs_dir):
    from sessionlog import records
    records.set_cache_dir(str(logs_dir))
    records.sync()


def test_to_beat_is_the_best_earlier_lap_for_the_combo(tmp_path):
    (tmp_path / "session_20260703_1200_hotlap.csv").write_text(_csv("Silverstone", 91.6))
    (tmp_path / "session_20260704_1200_hotlap.csv").write_text(_csv("Silverstone", 92.2))
    (tmp_path / "session_20260705_1200_hotlap.csv").write_text(_csv("Spa", 104.0))
    # Excluded from the calculations: never the target.
    (tmp_path / "session_20260706_1200_hotlap.csv").write_text(
        _csv("Silverstone", 89.0, excluded=True))
    _index(tmp_path)
    a = _app(tmp_path)
    d = TelemetryData(game="f1_25", car_class="formula1_2026",
                      track="Silverstone", session_type="hotlap")
    assert a._to_beat(d) == 91.6
    # Another combo is looked up afresh.
    d.track = "Spa"
    assert a._to_beat(d) == 104.0
    d.session_type = "race"
    assert a._to_beat(d) == 0.0


def test_no_history_is_zero_not_an_error(tmp_path):
    _index(tmp_path)
    d = TelemetryData(game="f1_25", car_class="formula1_2026",
                      track="Monza", session_type="hotlap")
    assert _app(tmp_path)._to_beat(d) == 0.0
