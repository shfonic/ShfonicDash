"""summary_data.race_result — which standings row is the driver's."""
from core.summary_data import race_result


def _session(me, standings, last_lap_pos=None, grid=()):
    laps = [{"position": last_lap_pos}] if last_lap_pos is not None else []
    return {"session_type": "race", "driver_name": me,
            "standings": standings, "laps": laps, "grid": list(grid)}


def _row(pos, name, race_time=""):
    return {"position": str(pos), "name": name, "race_time": str(race_time)}


def test_unique_name_reads_its_row():
    s = _session("PIASTRI", [_row(1, "NORRIS", 5400), _row(2, "PIASTRI", 5401)],
                 last_lap_pos=1, grid=[_row(3, "PIASTRI")])
    r = race_result(s)
    assert r["position"] == 2           # the classification beats the live lap
    assert r["race_time"] == 5401
    assert r["start_position"] == 3 and r["places"] == 1


def test_shared_placeholder_name_is_settled_by_the_last_lap():
    """Hidden online names: every car is 'Player'. Taking the first match
    quoted the winner's result as the driver's."""
    field = [_row(i, "Player", 5400 + i) for i in range(1, 6)]
    r = race_result(_session("Player", field, last_lap_pos=4,
                             grid=[_row(i, "Player") for i in range(1, 6)]))
    assert r["position"] == 4
    assert r["race_time"] == 5404
    assert r["start_position"] is None  # ambiguous name → no grid slot


def test_shared_name_without_a_lap_position_gives_no_result():
    field = [_row(1, "Player"), _row(2, "Player")]
    assert race_result(_session("Player", field)) is None
