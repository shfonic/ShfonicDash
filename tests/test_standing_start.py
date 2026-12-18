"""The standing-start lap is judged like an out-lap: a race's first lap, and
a Forza Motorsport hotlap's — which starts from a standstill, unlike an F1
time trial's flying run-up. Grades (scan and full parse must agree) and the
coaching reads both leave it out."""
import pytest

from sessionlog import grading, parser, progression
from sessionlog.parser import classify_laps, standing_start_lap


def _csv(game, session_type, times, first=0):
    rows = ["S,version,1", f"S,game,{game}", f"S,session_type,{session_type}",
            "S,track,Daytona", "S,car_class,gt3",
            "H,lap_num,lap_time,s1,s2,s3,invalid,rewinds"]
    for i, t in enumerate(times):
        rows.append(f"L,{first + i},{t},{t / 3:.3f},{t / 3:.3f},{t / 3:.3f},0,0")
    return "\n".join(rows) + "\n"


# A standing first lap ~6 s slow, then steady laps.
FM_HOTLAP = [104.2, 98.1, 98.3, 98.0, 98.2, 98.1]


# Parsed sessions count from 1 in every game: Forza and F1 2017 count the
# first lap as 0 in their files, and the parser renumbers them as the game's
# HUD does (parser._renumber).
@pytest.mark.parametrize("game,stype,expected", [
    ("fm", "hotlap", 1),        # Rivals: standing start
    ("fm", "race", 1),
    ("f1_25", "race", 1),
    ("f1_17", "race", 1),
    ("f1_25", "hotlap", None),  # time trial: flying run-up
    ("fm", "practice", None),
    ("pcars2", "race", 1),
])
def test_which_lap_is_the_standing_start(game, stype, expected):
    assert standing_start_lap(game, stype) == expected


def test_forza_hotlap_first_lap_is_classed_as_the_start():
    session = parser.parse(_csv("fm", "hotlap", FM_HOTLAP))
    # File lap 0 is the HUD's lap 1.
    assert [l["num"] for l in session["laps"]][:2] == [1, 2]
    assert classify_laps(session).get(1) == "start"
    assert 2 not in classify_laps(session)


def test_an_f1_time_trial_first_lap_is_pace():
    session = parser.parse(_csv("f1_25", "hotlap", FM_HOTLAP, first=1))
    assert 1 not in classify_laps(session)


def test_forza_race_excludes_the_first_lap_not_the_second():
    session = parser.parse(_csv("fm", "race", FM_HOTLAP))
    classes = classify_laps(session)
    assert classes.get(1) == "start" and 2 not in classes


def test_zero_based_games_are_renumbered_everywhere_a_lap_is_named():
    text = (_csv("fm", "race", FM_HOTLAP)
            + "EH,lap_num,lap_time,type,distance,t,detail\n"
            + "E,2,40.0,collision,800,40.0,CAR 3\n"
            + "P,2,1,2,3\n"     # decimetres
            + "V,last,2,1\n")
    session = parser.parse(text)
    assert [e["lap_num"] for e in session["events"]] == [3]
    lap3 = next(l for l in session["laps"] if l["num"] == 3)
    assert lap3["line_offsets"] == [0.1, 0.2, 0.3]
    # Other games keep their numbers.
    f1 = parser.parse(_csv("f1_25", "race", FM_HOTLAP, first=1))
    assert [l["num"] for l in f1["laps"]][:2] == [1, 2]


def test_the_standing_lap_does_not_count_against_consistency(tmp_path):
    text = _csv("fm", "hotlap", FM_HOTLAP)
    facts = grading.session_facts(parser.parse(text))
    # Without the standing lap the five flying laps are within 0.3 s.
    assert facts["clean_std_dev"] is not None and facts["clean_std_dev"] < 0.2
    # The fast scan (the records index) agrees with the full parse.
    path = tmp_path / "session_20261216_1200_hotlap.csv"
    path.write_text(text)
    assert parser.scan_session(str(path))["clean_std_dev"] == pytest.approx(
        facts["clean_std_dev"], abs=1e-3)


def test_the_standing_lap_is_not_read_as_improving_pace():
    # Five laps, all the same flying pace after the launch: the trend must be
    # flat, not "you got 3 s faster". (Five, because the trend compares the
    # medians of each half: with more laps the median hides one slow lap and
    # this would pass under the old rule too — checked.)
    laps = [104.2, 98.1, 98.0, 98.2, 98.1]
    facts = progression.progression_facts(parser.parse(_csv("fm", "hotlap", laps)))
    assert facts["pace_trend"] is not None and abs(facts["pace_trend"]) < 0.5


def test_the_standing_lap_still_counts_as_a_driven_lap():
    # Out of the pace read, not out of the session: it is still a lap driven.
    session = parser.parse(_csv("fm", "hotlap", FM_HOTLAP))
    assert len(session["laps"]) == len(FM_HOTLAP)
    assert grading.session_facts(session)["lap_count"] == len(FM_HOTLAP)


def test_the_lap_menu_records_the_games_lap_but_shows_the_huds():
    from core.lap_menu import INVALIDATE_THIS, LapMenu, SCREEN
    m = LapMenu()
    m.open_on(SCREEN, 0, None, 0.0, shown_offset=1)
    assert m.choose(INVALIDATE_THIS, 0.1) == (0, True)   # the file's lap 0
