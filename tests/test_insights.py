"""Tests for core.insights — the rotating 'Today's Insight' home card.

Every insight must be backed by real archive data; these check the phrasing +
the "only when provable" guards, monkeypatching the sessionlog lookups so no
records DB is needed.
"""
import random

from core import insights


def test_no_rows_no_insight():
    assert insights.all_insights([]) == []
    assert insights.home_insight([]) is None


def test_consistency():
    t = insights._consistency([{}], {"consistency": {"value": 0.07,
                                                      "label": "F1 · Hungaroring"}})
    assert t and "±0.07s" in t and "Hungaroring" in t
    assert insights._consistency([{}], {}) is None


def test_clean_streak_needs_five():
    assert insights._clean_streak([{}], {"clean_streak": {"value": 4}}) is None
    t = insights._clean_streak([{}], {"clean_streak": {"value": 13, "label": "X"}})
    assert t and "13 clean laps" in t


def test_largest_pb_threshold():
    assert insights._largest_pb([{}], {"largest_pb": {"value": 0.02}}) is None
    t = insights._largest_pb([{}], {"largest_pb": {"value": 0.39, "label": "X"}})
    assert t and "0.39s" in t


def test_theoretical_best(monkeypatch):
    hist = [{"best_s1": 27.0, "best_s2": 28.0, "best_s3": 25.0,
             "best_lap_time": 80.5}]
    monkeypatch.setattr("sessionlog.records.combo_history", lambda *a, **k: hist)
    monkeypatch.setattr("sessionlog.circuits.display_name",
                        lambda g, t: "Hungaroring")
    rows = [{"game": "f1_25", "car_class": "formula1", "track": "Hungaroring",
             "session_type": "hotlap"}]
    t = insights._theoretical_best(rows)
    assert t and "Hungaroring" in t and "under your PB" in t   # gap 0.5s


def test_theoretical_best_none_when_gap_tiny(monkeypatch):
    hist = [{"best_s1": 27.0, "best_s2": 28.0, "best_s3": 25.5,
             "best_lap_time": 80.51}]           # gap 0.01s → not worth surfacing
    monkeypatch.setattr("sessionlog.records.combo_history", lambda *a, **k: hist)
    rows = [{"game": "g", "car_class": "c", "track": "t", "session_type": "hotlap"}]
    assert insights._theoretical_best(rows) is None


def test_pace_improved(monkeypatch):
    hist = [{"best_lap_time": 81.5}, {"best_lap_time": 81.2},
            {"best_lap_time": 81.0}, {"best_lap_time": 80.7},
            {"best_lap_time": 80.6}]
    monkeypatch.setattr("sessionlog.records.combo_history", lambda *a, **k: hist)
    monkeypatch.setattr("sessionlog.circuits.display_name",
                        lambda g, t: "Silverstone")
    rows = [{"game": "f1_25", "car_class": "formula1", "track": "Silverstone",
             "session_type": "hotlap"}]
    t = insights._pace_improved(rows)
    assert t and "faster than a few sessions ago" in t


def test_form_trend_only_up(monkeypatch):
    monkeypatch.setattr("core.profile_data.compute_form",
                        lambda rows: {"trend": "down", "n": 10, "letter": "C"})
    assert insights._form_trend([{}]) is None
    monkeypatch.setattr("core.profile_data.compute_form",
                        lambda rows: {"trend": "up", "n": 10, "letter": "B"})
    t = insights._form_trend([{}])
    assert t and "trending up" in t and "last 10" in t


def test_home_insight_is_from_all(monkeypatch):
    monkeypatch.setattr("sessionlog.career.personal_records",
                        lambda rows: {"consistency": {"value": 0.07, "label": "X"}})
    monkeypatch.setattr(insights, "_ROW_GENERATORS", ())     # only the rec one
    rows = [{"track": "a"}]
    avail = insights.all_insights(rows)
    assert len(avail) == 1
    assert insights.home_insight(rows, rng=random.Random(1)) in avail
