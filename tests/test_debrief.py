"""Shared tests for sessionlog.debrief — the post-session driver debrief.

Run in both the SimRacingTelemetry repo and (via sync_shared.py) the
companion app.
"""
from sessionlog.debrief import (
    QUESTIONS,
    answer_label,
    debrief_lines,
    debrief_qa,
    revise_after_feeling,
    select_questions,
)
from sessionlog.parser import parse


def _facts(**overrides):
    base = {
        'lap_count':       10,
        'valid_lap_count': 10,
        'clean_lap_count': 10,
        'best_lap_time':   88.2,
        'theo_time':       88.0,
        'rewind_count':    0,
    }
    base.update(overrides)
    return base


class TestSelectQuestions:
    def _ids(self, facts, prior=None):
        return [q["id"] for q in select_questions(facts, prior)]

    def test_clean_session_asks_only_the_two_base_questions(self):
        assert self._ids(_facts()) == ["feeling", "goal"]

    def test_never_more_than_three_questions(self):
        # Everything triggers at once — still one conditional.
        ids = self._ids(_facts(valid_lap_count=5, rewind_count=4,
                               best_lap_time=89.0, theo_time=88.0),
                        prior=90.0)
        assert len(ids) == 3

    def test_new_pb_outranks_everything(self):
        ids = self._ids(_facts(valid_lap_count=5, rewind_count=4),
                        prior=99.0)
        assert ids[2] == "pb_change"

    def test_invalid_laps_ask_why(self):
        assert self._ids(_facts(valid_lap_count=7))[2] == "invalid_cause"

    def test_rewinds_ask_why(self):
        assert self._ids(_facts(rewind_count=3))[2] == "rewind_cause"

    def test_big_theo_gap_asks_what_stopped_you(self):
        assert self._ids(_facts(best_lap_time=88.8))[2] == "theo_gap"

    def test_one_invalid_lap_is_not_interrogated(self):
        assert self._ids(_facts(valid_lap_count=9)) == ["feeling", "goal"]

    def test_empty_facts_are_safe(self):
        assert self._ids({}) == ["feeling", "goal"]
        assert self._ids(None) == ["feeling", "goal"]

    def test_focus_set_drops_the_goal_question(self):
        # The driver committed a focus pre-session — don't re-ask the goal.
        ids = [q["id"] for q in select_questions(_facts(), focus_id="clean")]
        assert ids == ["feeling"]

    def test_just_drive_focus_still_asks_goal(self):
        ids = [q["id"] for q in
               select_questions(_facts(), focus_id="just_drive")]
        assert ids == ["feeling", "goal"]

    def test_focus_set_keeps_the_reaction_question(self):
        ids = [q["id"] for q in
               select_questions(_facts(valid_lap_count=7), focus_id="clean")]
        assert ids == ["feeling", "invalid_cause"]

    def test_dominant_corner_asks_corner_trouble_naming_it(self):
        qs = select_questions(_facts(valid_lap_count=8), location="Turn 8")
        assert [q["id"] for q in qs] == ["feeling", "goal", "corner_trouble"]
        assert "Turn 8" in qs[2]["text"]

    def test_corner_trouble_needs_an_invalid_lap(self):
        # A clean session at a mapped track doesn't get the corner question.
        ids = [q["id"] for q in
               select_questions(_facts(), location="Turn 8")]
        assert ids == ["feeling", "goal"]

    def test_new_pb_outranks_corner_trouble(self):
        qs = select_questions(_facts(valid_lap_count=8), prior_best=99.0,
                              location="Turn 8")
        assert qs[-1]["id"] == "pb_change"

    def test_corner_trouble_base_text_has_no_raw_placeholder(self):
        assert "{location}" not in QUESTIONS["corner_trouble"]["text"]


class TestReviseAfterFeeling:
    """The feeling answer re-plans the rest of the debrief.

    Reported from a real hotlap: the driver tapped FRUSTRATED and was then
    asked "new personal best — what made the difference?", with no way to say
    they had been locking up and couldn't string a lap together.
    """

    def _plan(self, feeling, facts=None, **kw):
        planned = select_questions(facts if facts is not None else _facts(), **kw)
        return [q["id"] for q in revise_after_feeling(planned, feeling)]

    def test_frustrated_replaces_the_pb_question(self):
        assert self._plan("frustrated", _facts(), prior_best=99.0) == [
            "feeling", "goal", "frustration"]

    def test_frustrated_replaces_any_data_reaction(self):
        for facts in (_facts(valid_lap_count=5), _facts(rewind_count=4),
                      _facts(best_lap_time=88.8)):
            assert self._plan("frustrated", facts)[-1] == "frustration"

    def test_frustrated_asks_it_even_when_nothing_else_triggered(self):
        # A clean, unremarkable session normally gets no reaction at all —
        # but a frustrated driver still has something to say.
        assert self._plan("frustrated", _facts()) == [
            "feeling", "goal", "frustration"]

    def test_a_committed_focus_still_drops_the_goal(self):
        assert self._plan("frustrated", _facts(), focus_id="clean") == [
            "feeling", "frustration"]

    def test_positive_feelings_leave_the_plan_alone(self):
        for feeling in ("great", "good", "neutral"):
            assert self._plan(feeling, _facts(), prior_best=99.0) == [
                "feeling", "goal", "pb_change"]

    def test_tired_is_not_treated_as_frustration(self):
        """Tired describes the driver, not the session — there is no cause
        to name, so the data reaction is still the more useful question."""
        assert self._plan("tired", _facts(), prior_best=99.0)[-1] == "pb_change"

    def test_never_exceeds_three_questions(self):
        assert len(self._plan("frustrated", _facts(valid_lap_count=5,
                                                   rewind_count=4),
                              prior_best=99.0)) == 3

    def test_is_idempotent(self):
        planned = select_questions(_facts(), prior_best=99.0)
        once = revise_after_feeling(planned, "frustrated")
        assert [q["id"] for q in revise_after_feeling(once, "frustrated")] == [
            q["id"] for q in once]

    def test_tolerates_junk(self):
        assert revise_after_feeling([], "frustrated")[-1]["id"] == "frustration"
        assert revise_after_feeling(None, "frustrated")[-1]["id"] == "frustration"
        planned = select_questions(_facts())
        assert revise_after_feeling(planned, None) == planned
        assert revise_after_feeling(planned, "") == planned

    def test_the_answer_reaches_the_share_text(self):
        session = parse("S,game,f1_25\nH,lap_num,lap_time\nL,1,88.5\n"
                        "D,feeling,frustrated\nD,frustration,lockups\n")
        lines = debrief_lines(session)
        assert any("frustrated" in ln for ln in lines)
        assert any("locking up" in ln for ln in lines)


class TestSessionTypeReactions:
    """The reaction ladder branches on facts['session_type']."""

    def _ids(self, stype, prior=None, **facts):
        base = {'session_type': stype, 'lap_count': 10,
                'valid_lap_count': 10, 'clean_lap_count': 10,
                'best_lap_time': 88.2, 'theo_time': 88.1, 'rewind_count': 0}
        base.update(facts)
        return [q["id"] for q in select_questions(base, prior)]

    # ── hotlap ──────────────────────────────────────────────────────────
    def test_hotlap_theo_gap_outranks_rewinds(self):
        ids = self._ids("hotlap", best_lap_time=88.8, rewind_count=4)
        assert ids[-1] == "theo_gap"

    def test_hotlap_rewinds_when_no_theo_gap(self):
        ids = self._ids("hotlap", best_lap_time=88.15, rewind_count=4)
        assert ids[-1] == "rewind_cause"

    # ── qualifying ──────────────────────────────────────────────────────
    def test_quali_theo_gap_first(self):
        assert self._ids("qualifying", best_lap_time=88.8)[-1] == "theo_gap"

    def test_quali_cost_when_mistakes_but_no_gap(self):
        ids = self._ids("qualifying", best_lap_time=88.12, rewind_count=1)
        assert ids[-1] == "quali_cost"

    def test_quali_clean_no_reaction(self):
        assert self._ids("qualifying", best_lap_time=88.12) == \
            ["feeling", "goal"]

    # ── practice ────────────────────────────────────────────────────────
    def test_practice_invalids_ask_why(self):
        assert self._ids("practice", valid_lap_count=6)[-1] == "invalid_cause"

    # ── race ────────────────────────────────────────────────────────────
    def test_race_uses_race_goal(self):
        ids = self._ids("race", collision_count=0, penalty_count=0,
                        start_position=8, position=8)
        assert ids[:2] == ["feeling", "goal_race"]

    def test_race_contact_asks_fault(self):
        assert self._ids("race", collision_count=1)[-1] == "contact_fault"

    def test_race_penalty_when_no_contact(self):
        ids = self._ids("race", collision_count=0, penalty_count=2)
        assert ids[-1] == "penalty_cause"

    def test_race_lost_places_asks_where(self):
        ids = self._ids("race", collision_count=0, penalty_count=0,
                        start_position=5, position=9)
        assert ids[-1] == "positions_lost"

    def test_race_clean_result_asks_about_start(self):
        ids = self._ids("race", collision_count=0, penalty_count=0,
                        start_position=8, position=6)
        assert ids[-1] == "race_start"

    def test_race_focus_drops_goal_keeps_reaction(self):
        base = {'session_type': 'race', 'lap_count': 10, 'collision_count': 1}
        ids = [q["id"] for q in select_questions(base, focus_id="clean_race")]
        assert ids == ["feeling", "contact_fault"]


class TestAnswerLabels:
    def test_known_answer(self):
        assert answer_label("feeling", "frustrated") == "Frustrated"

    def test_unknown_answer_falls_back_to_readable_id(self):
        assert answer_label("feeling", "very_spicy") == "very spicy"
        assert answer_label("brand_new_question", "some_answer") == "some answer"

    def test_every_bank_option_has_a_label(self):
        for q in QUESTIONS.values():
            for aid, _ in q["options"]:
                assert answer_label(q["id"], aid)


class TestDebriefLines:
    def test_lines_from_parsed_session(self):
        text = ("S,game,f1_25\n"
                "H,lap_num,lap_time\nL,1,88.5\n"
                "D,feeling,frustrated\nD,goal,consistency\n"
                "D,invalid_cause,track_limits\n")
        session = parse(text)
        assert session["debrief"] == {"feeling": "frustrated",
                                      "goal": "consistency",
                                      "invalid_cause": "track_limits"}
        lines = debrief_lines(session)
        assert "Driver felt frustrated after the session." in lines
        assert any("improve consistency" in line for line in lines)
        assert any("track limits" in line for line in lines)

    def test_no_debrief_no_lines(self):
        session = parse("S,game,f1_25\nH,lap_num,lap_time\nL,1,88.5\n")
        assert session["debrief"] == {}
        assert debrief_lines(session) == []


class TestDebriefQA:
    def test_qa_pairs_in_asked_order_with_real_question_text(self):
        text = ("S,game,f1_25\n"
                "H,lap_num,lap_time\nL,1,88.5\n"
                "D,goal,consistency\nD,feeling,frustrated\n"
                "D,invalid_cause,track_limits\n")
        session = parse(text)
        qa = debrief_qa(session)
        # "feeling" was asked before "goal" before "invalid_cause",
        # regardless of the order the D rows were written.
        assert [q for q, _ in qa] == [
            QUESTIONS["feeling"]["text"],
            QUESTIONS["goal"]["text"],
            QUESTIONS["invalid_cause"]["text"],
        ]
        assert ("Frustrated" in a for q, a in qa if "feeling" in q.lower())
        answers = dict(qa)
        assert answers[QUESTIONS["feeling"]["text"]] == "Frustrated"
        assert answers[QUESTIONS["invalid_cause"]["text"]] == "Track limits"

    def test_no_debrief_no_pairs(self):
        session = parse("S,game,f1_25\nH,lap_num,lap_time\nL,1,88.5\n")
        assert debrief_qa(session) == []

    def test_unknown_question_id_skipped(self):
        # A file from a newer app version with a question this one
        # doesn't know — skipped rather than crashing.
        session = parse("S,game,f1_25\nH,lap_num,lap_time\nL,1,88.5\n"
                        "D,feeling,good\nD,brand_new_question,whatever\n")
        qa = debrief_qa(session)
        assert len(qa) == 1
        assert qa[0][0] == QUESTIONS["feeling"]["text"]


# ── multi-select answers ─────────────────────────────────────────────────────

class TestMultiSelect:
    """frustration and rewind_cause take several answers: both are asked
    precisely because more than one thing was going on, and one tap can only
    describe part of it. Stored as repeated D rows — the format has always
    been one answer per row."""

    def _session(self, extra):
        return parse("S,game,f1_25\nH,lap_num,lap_time\nL,1,88.5\n" + extra)

    def test_the_two_questions_are_marked_multi(self):
        from sessionlog.debrief import is_multi
        assert is_multi("frustration")
        assert is_multi("rewind_cause")
        assert is_multi(QUESTIONS["frustration"])
        # Everything else is a single tap, and an unknown id defaults to it.
        assert not is_multi("feeling")
        assert not is_multi("contact_fault")
        assert not is_multi("question_from_a_newer_app")

    def test_every_answer_is_read_back(self):
        from sessionlog.debrief import answers_for
        session = self._session("D,feeling,frustrated\n"
                                "D,frustration,lockups\n"
                                "D,frustration,inconsistent\n")
        assert answers_for(session, "frustration") == ["lockups", "inconsistent"]
        assert answers_for(session, "feeling") == ["frustrated"]
        assert answers_for(session, "never_asked") == []

    def test_single_valued_debrief_still_works(self):
        """Consumers written against one answer per question — journal, the
        companion — must keep working, so `debrief` stays a plain string."""
        session = self._session("D,feeling,frustrated\n"
                                "D,frustration,lockups\n"
                                "D,frustration,inconsistent\n")
        assert session["debrief"]["feeling"] == "frustrated"
        assert isinstance(session["debrief"]["frustration"], str)

    def test_a_repeated_debrief_does_not_duplicate_answers(self):
        session = self._session("D,frustration,lockups\n"
                                "D,frustration,lockups\n")
        assert session["debrief_multi"]["frustration"] == ["lockups"]

    def test_share_text_reads_as_one_clause(self):
        session = self._session("D,frustration,lockups\n"
                                "D,frustration,inconsistent\n"
                                "D,frustration,track_limits\n")
        line = [l for l in debrief_lines(session) if "frustrated" in l][0]
        assert "locking up, no consistency and track limits" in line

    def test_qa_pairs_join_the_answers(self):
        session = self._session("D,rewind_cause,spin\n"
                                "D,rewind_cause,learning\n")
        answers = dict(debrief_qa(session))
        assert answers[QUESTIONS["rewind_cause"]["text"]] == \
            "Spin and Learning the track"


# ── a race asks about flashbacks ─────────────────────────────────────────────

def _race_facts(**kwargs):
    facts = {"session_type": "race", "lap_count": 12}
    facts.update(kwargs)
    return facts


class TestRaceRewindQuestion:

    def _ids(self, facts):
        return [q["id"] for q in select_questions(facts)]

    def test_one_flashback_in_a_race_is_worth_asking_about(self):
        """A lap session waits for two — nobody flashbacks casually in a
        race, so a single one means something went wrong."""
        assert "rewind_cause" in self._ids(_race_facts(rewind_count=1))

    def test_contact_still_outranks_it(self):
        """When a race has both, the flashback almost certainly *was* the
        contact, and "how would you call it?" is the better question."""
        ids = self._ids(_race_facts(rewind_count=2, collision_count=1))
        assert "contact_fault" in ids
        assert "rewind_cause" not in ids

    def test_penalties_still_outrank_it(self):
        ids = self._ids(_race_facts(rewind_count=2, penalty_count=1))
        assert "penalty_cause" in ids

    def test_it_outranks_the_diffuse_questions(self):
        """Places lost is a whole-race summary; a flashback is one moment the
        driver can actually remember."""
        ids = self._ids(_race_facts(rewind_count=1, start_position=6,
                                    position=11))
        assert "rewind_cause" in ids

    def test_a_clean_race_is_unchanged(self):
        assert "race_start" in self._ids(_race_facts(rewind_count=0))
