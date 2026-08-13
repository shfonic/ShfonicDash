"""
Shfonic Dash sessionlog — driver debrief (shared library; canonical home
is SimRacingTelemetry/src/sessionlog/, vendored into the companion app by
sync_shared.py — see the package docstring).

The post-session debrief is the short exchange a race engineer has with a
driver in the pits: 2–3 multiple-choice taps, never more. Feeling is always
asked; the driver's goal is asked ONLY when no pre-session focus was
committed (an ``F`` row) — re-asking "what was your goal?" when the driver
already picked one on the NEXT GOAL card is redundant, so a focused session
skips it. Then at most ONE reaction question is added, chosen from what
actually happened in the session (a corner that kept catching them out, a
new PB, invalid laps, …) — so the questionnaire is adaptive rather than a
survey.

**The feeling answer re-plans the rest** (``revise_after_feeling``). The data
ladder is chosen before the driver has said anything, so it can talk straight
past them: a session that set a personal best asks "what made the difference?"
even to a driver who has just tapped FRUSTRATED because they kept locking up.
A real engineer would follow the driver, so a negative feeling replaces the
data-derived reaction with ``frustration`` — what was frustrating. Nothing is
lost by doing so: "frustrated despite a PB" is still on the record, because the
feeling and the lap times are both in the file.

Answers are stored in the session CSV as `D` rows (`D,<question_id>,
<answer_id>`, appended after the Z rows once the session has closed) and
exposed by the parser as session["debrief"] = {question_id: answer_id}.
Subjective context like "driver was frustrated despite improving PB" is
gold for coaching — see debrief_lines() for the share-text rendering.
"""

# ---------------------------------------------------------------------------
# Question bank
#
# Each question: {"id", "text", "options": [(answer_id, label), ...]}.
# Ids are stable identifiers written to CSVs — never rename them; add new
# ones instead. Labels are display defaults; UIs may restyle.
# ---------------------------------------------------------------------------

QUESTIONS = {
    "feeling": {
        "id": "feeling",
        "text": "How are you feeling?",
        "options": [
            ("great", "Great"),
            ("good", "Good"),
            ("neutral", "Neutral"),
            ("frustrated", "Frustrated"),
            ("tired", "Tired"),
        ],
    },
    "goal": {
        "id": "goal",
        "text": "What was your goal today?",
        "options": [
            ("learn_track", "Learn the track"),
            ("pace", "Improve pace"),
            ("consistency", "Improve consistency"),
            ("race_prep", "Prepare for a race"),
            ("setup", "Test setup"),
            ("fun", "Just having fun"),
        ],
    },
    # Asked in place of the data-derived reaction when the driver says they
    # are frustrated — see revise_after_feeling(). The options are the things
    # drivers actually name, not diagnoses: what it *felt* like is the point,
    # and the telemetry already carries what happened.
    "frustration": {
        "id": "frustration",
        "text": "What was frustrating?",
        # Multi-select: frustration is rarely one thing. A driver who was
        # locking up AND never found consistency has to discard half of what
        # they wanted to say if the question takes one tap, and the discarded
        # half is exactly the detail the data can't supply.
        "multi": True,
        "options": [
            ("lockups", "Locking up"),
            ("inconsistent", "No consistency"),
            ("no_pace", "Couldn't find pace"),
            ("mistakes", "Kept making mistakes"),
            ("car", "Car didn't feel right"),
            ("track_limits", "Track limits"),
        ],
    },
    "pb_change": {
        "id": "pb_change",
        "text": "New personal best — what made the difference?",
        "options": [
            ("braking", "Better braking"),
            ("line", "Better racing line"),
            ("exits", "Better exits"),
            ("confidence", "More confidence"),
            ("setup", "Setup changes"),
            ("not_sure", "Not sure"),
        ],
    },
    "invalid_cause": {
        "id": "invalid_cause",
        "text": "What caused most of the invalid laps?",
        "options": [
            ("track_limits", "Track limits"),
            ("spin", "Spin"),
            ("lockup", "Lock-up"),
            ("avoiding", "Avoiding another car"),
            ("pushing", "Pushing too hard"),
            ("not_sure", "Not sure"),
        ],
    },
    "corner_trouble": {
        "id": "corner_trouble",
        # select_questions swaps "That corner" for the specific corner name
        # when one dominated the session's mistakes. The base text stays
        # placeholder-free so any consumer showing it raw (history Q&A) reads
        # cleanly. The stored answer is the cause, not the corner.
        "text": "That corner kept catching you out — what's going wrong there?",
        "options": [
            ("brake_late", "Braking too late"),
            ("entry_speed", "Too much entry speed"),
            ("power_early", "On power too early"),
            ("kerb", "Kerb unsettles it"),
            ("line", "Wrong line"),
            ("not_sure", "Not sure"),
        ],
    },
    "rewind_cause": {
        "id": "rewind_cause",
        "text": "Why did you rewind?",
        # Multi-select: the question is asked because there were *several*
        # rewinds, and a session's flashbacks rarely share one cause — one
        # spin, two missed braking points and a lap spent experimenting is a
        # normal practice session, and one tap can only describe a quarter
        # of it.
        "multi": True,
        "options": [
            ("braking_point", "Missed braking point"),
            ("spin", "Spin"),
            ("track_limits", "Track limits"),
            ("experimenting", "Experimenting"),
            ("learning", "Learning the track"),
            ("interrupted", "Interrupted"),
        ],
    },
    "theo_gap": {
        "id": "theo_gap",
        "text": "What stopped you putting the lap together?",
        "options": [
            ("track_limits", "Track limits"),
            ("small_mistakes", "Small mistakes"),
            ("pressure", "Pressure"),
            ("no_chance", "Didn't get another chance"),
            ("consistency", "Consistency"),
            ("not_sure", "Not sure"),
        ],
    },
    # ── Qualifying ──────────────────────────────────────────────────────
    "quali_cost": {
        "id": "quali_cost",
        "text": "What cost you the lap?",
        "options": [
            ("traffic", "Traffic"),
            ("track_limits", "Track limits"),
            ("pressure", "Pressure"),
            ("small_mistakes", "Small mistakes"),
            ("no_clean_lap", "No clean lap"),
            ("not_sure", "Not sure"),
        ],
    },
    # ── Race ────────────────────────────────────────────────────────────
    # A race's goal isn't a lap time — it's a result. Asked in place of the
    # lap-session "goal" question when no focus was committed.
    "goal_race": {
        "id": "goal_race",
        "text": "What was your goal for this race?",
        "options": [
            ("finish_clean", "Finish clean"),
            ("positions", "Gain positions"),
            ("points", "Score points"),
            ("racecraft", "Practice racecraft"),
            ("pace", "Race pace"),
            ("fun", "Just racing"),
        ],
    },
    "race_start": {
        "id": "race_start",
        "text": "How was your start?",
        "options": [
            ("made_places", "Made places"),
            ("held", "Held position"),
            ("lost_places", "Lost places"),
            ("caution", "Caution / chaos"),
            ("not_sure", "Not sure"),
        ],
    },
    "contact_fault": {
        "id": "contact_fault",
        "text": "The contact — how would you call it?",
        "options": [
            ("my_mistake", "My mistake"),
            ("racing_incident", "Racing incident"),
            ("hit_by_other", "Hit by another"),
            ("unavoidable", "Unavoidable"),
            ("not_sure", "Not sure"),
        ],
    },
    "penalty_cause": {
        "id": "penalty_cause",
        "text": "What drew the penalties?",
        "options": [
            ("track_limits", "Track limits"),
            ("contact", "Contact"),
            ("corner_cut", "Cutting a corner"),
            ("speeding_pits", "Pit speeding"),
            ("jump_start", "Jump start"),
            ("not_sure", "Not sure"),
        ],
    },
    "positions_lost": {
        "id": "positions_lost",
        "text": "You lost places — where did it slip away?",
        "options": [
            ("start", "The start"),
            ("traffic", "Stuck in traffic"),
            ("pace", "Not enough pace"),
            ("mistake", "A mistake"),
            ("tyres", "Tyres went off"),
            ("not_sure", "Not sure"),
        ],
    },
}

# Conditional trigger thresholds
_THEO_GAP_TRIGGER = 0.5    # seconds between best and theoretical
_MIN_INVALID      = 2      # invalid laps before asking why
_MIN_REWINDS      = 2      # rewinds before asking why

# Share-text phrasing per question (see debrief_lines)
_LINE_TEMPLATES = {
    "feeling":       "Driver felt {answer} after the session.",
    "frustration":   "What frustrated the driver: {answer}.",
    "goal":          "Driver's stated goal: {answer}.",
    "goal_race":     "Driver's race goal: {answer}.",
    "pb_change":     "Driver credits the new personal best to: {answer}.",
    "invalid_cause": "Driver attributes most invalid laps to: {answer}.",
    "corner_trouble": "Driver's read on the corner that kept catching them "
                      "out: {answer}.",
    "rewind_cause":  "Driver's reason for rewinding: {answer}.",
    "theo_gap":      "What stopped a complete lap, per the driver: {answer}.",
    "quali_cost":    "What cost the qualifying lap, per the driver: {answer}.",
    "race_start":    "Driver's read on the start: {answer}.",
    "contact_fault": "Driver's call on the contact: {answer}.",
    "penalty_cause": "Driver attributes the penalties to: {answer}.",
    "positions_lost": "Where the driver lost places: {answer}.",
}

# Canonical asked-order for share text / Q&A rendering — feeling, then the
# goal, then the reaction questions grouped by session type.
_QUESTION_ORDER = (
    "feeling", "frustration", "goal", "goal_race", "pb_change",
    "corner_trouble", "invalid_cause", "rewind_cause", "theo_gap",
    "quali_cost", "race_start", "contact_fault", "penalty_cause",
    "positions_lost",
)

# Feelings that make the driver's own read the more useful follow-up than
# whatever the data ladder would have asked. "Tired" is deliberately not
# here: it describes the driver, not the session, and has no cause to name.
_NEGATIVE_FEELINGS = ("frustrated",)

# The questions planned before any answer is known. Anything else in a
# planned set is the data-derived reaction, which the feeling can displace.
_PRE_PLANNED_IDS = ("feeling", "goal", "goal_race")


def select_questions(facts, prior_best=None, focus_id=None, location=None):
    """The questions to ask for one finished session, tuned to its type.

    facts — session_db scan record or grading.session_facts() dict. Its
    ``session_type`` selects the reaction ladder (see below).
    prior_best — best clean lap before this session (enables the PB
    question when this session beat it).
    focus_id — the driver's committed pre-session focus (the session's
    ``F`` row / sessionlog.focus id), if any. When set (and not
    "just_drive"), the goal question is dropped — the driver already
    declared intent on the NEXT GOAL card, so re-asking it is redundant.
    location — the corner label that dominated the session's mistakes
    (caller-derived, e.g. from pace.track_limit_counts), or None. When
    given with invalid laps, a lap session's reaction becomes the
    corner-specific ``corner_trouble`` question, its text naming that corner.

    The result is the *plan*: the reaction is picked from data alone, before
    the driver has said anything. Pass the feeling answer through
    ``revise_after_feeling`` to let it replace that reaction.

    Always feeling; then the driver's goal (race sessions get the
    race-specific ``goal_race``) ONLY when no focus was set; then at most one
    reaction, chosen by session type:
      * race       — contact > penalties > lost places > the start
      * qualifying — new PB > theoretical gap > what cost the lap
      * hotlap/TT  — new PB > theoretical gap > rewinds > corner > invalids
      * practice   — new PB > corner > invalids > rewinds > theoretical gap
    """
    facts = facts or {}
    stype = (facts.get("session_type") or "").strip().lower()
    is_race = stype == "race"

    out = [QUESTIONS["feeling"]]
    if not focus_id or focus_id == "just_drive":
        out.append(QUESTIONS["goal_race"] if is_race else QUESTIONS["goal"])

    reaction = _race_reaction(facts) if is_race \
        else _lap_reaction(stype, facts, prior_best, location)
    if reaction:
        out.append(reaction)
    return out


def revise_after_feeling(questions, feeling):
    """The question list to continue with, once the driver has said how they
    feel. Call it with the planned list and the ``feeling`` answer.

    A negative feeling replaces the data-derived reaction with ``frustration``
    so the driver can say what was actually wrong. Without this the ladder
    answers a question nobody asked: a personal-best session asks "what made
    the difference?" to a driver who has just tapped FRUSTRATED, which reads
    as not listening — and the useful detail (kept locking up, never felt
    consistent) has nowhere to go.

    Any other feeling returns the plan unchanged, so the common path is
    untouched. Idempotent, and never grows the set beyond the 2–3 taps the
    debrief promises.
    """
    planned = list(questions or [])
    if (feeling or "").strip().lower() not in _NEGATIVE_FEELINGS:
        return planned
    out = [q for q in planned if q.get("id") in _PRE_PLANNED_IDS]
    out.append(QUESTIONS["frustration"])
    return out


def _race_reaction(facts):
    """The one reaction question for a race — always something to ask, since
    every race has a start worth a word. Evidence-first: a logged contact or
    penalty, a rewind, or places lost from the grid, take precedence.

    A **single** flashback counts here, where a lap session waits for
    ``_MIN_REWINDS``. Nobody flashbacks casually in a race — a lap session's
    restarts are often just re-running a corner, but a race rewind means
    something went wrong badly enough to undo it, and that is worth a
    question. Contact and penalties still rank above it: when a race has
    both, the flashback almost certainly *was* the contact, and "how would
    you call it?" is the better question than "why did you rewind?".
    """
    if (facts.get("collision_count") or 0) >= 1:
        return QUESTIONS["contact_fault"]
    if (facts.get("penalty_count") or 0) >= 1:
        return QUESTIONS["penalty_cause"]
    if (facts.get("rewind_count") or 0) >= 1:
        return QUESTIONS["rewind_cause"]
    start, finish = facts.get("start_position"), facts.get("position")
    if start and finish and finish > start:
        return QUESTIONS["positions_lost"]
    return QUESTIONS["race_start"]


def _lap_reaction(stype, facts, prior_best, location):
    """The one reaction question for a lap session (hotlap/qualifying/
    practice). A new PB always wins; otherwise the ladder is type-specific."""
    best = facts.get("best_lap_time")
    if best and prior_best and best < prior_best:
        return QUESTIONS["pb_change"]

    lap_count = facts.get("lap_count") or 0
    valid = facts.get("valid_lap_count")
    invalid = (lap_count - valid) if (lap_count and valid is not None) else 0
    rewinds = facts.get("rewind_count") or 0
    theo = facts.get("theo_time")
    big_theo_gap = bool(best and theo and best - theo >= _THEO_GAP_TRIGGER)
    corner = None
    if location and invalid >= 1:
        # A corner clearly dominated the mistakes — ask about it by name
        # rather than the generic "what caused the invalids".
        corner = dict(QUESTIONS["corner_trouble"],
                      text=f"{location} kept catching you out — "
                           "what's going wrong there?")

    if stype == "hotlap":
        # One perfect lap is the whole game: what stopped it, then why the
        # restarts, then the corner/invalids behind them.
        if big_theo_gap:
            return QUESTIONS["theo_gap"]
        if rewinds >= _MIN_REWINDS:
            return QUESTIONS["rewind_cause"]
        if corner:
            return corner
        if invalid >= _MIN_INVALID:
            return QUESTIONS["invalid_cause"]
        return None

    if stype == "qualifying":
        # One-shot pace under pressure: the theoretical gap, then the
        # broader "what cost you" (traffic / pressure / limits).
        if big_theo_gap:
            return QUESTIONS["theo_gap"]
        if invalid >= 1 or rewinds >= 1:
            return QUESTIONS["quali_cost"]
        if corner:
            return corner
        return None

    # practice (and any unknown lap type): mistakes first — it's the session
    # for ironing them out.
    if corner:
        return corner
    if invalid >= _MIN_INVALID:
        return QUESTIONS["invalid_cause"]
    if rewinds >= _MIN_REWINDS:
        return QUESTIONS["rewind_cause"]
    if big_theo_gap:
        return QUESTIONS["theo_gap"]
    return None


def answer_label(question_id, answer_id):
    """Display label for a stored answer; the raw id when unknown (a
    newer app version may know questions this one doesn't)."""
    q = QUESTIONS.get(question_id)
    if q:
        for aid, label in q["options"]:
            if aid == answer_id:
                return label
    return (answer_id or "").replace("_", " ")


def is_multi(question_id) -> bool:
    """Whether a question accepts more than one answer.

    Takes an id or a question dict, so a UI can ask about the object it is
    already holding. Unknown ids are single-answer — the safe default for an
    older app reading a newer file.
    """
    q = question_id if isinstance(question_id, dict) \
        else QUESTIONS.get(question_id)
    return bool((q or {}).get("multi"))


def answers_for(session, question_id) -> list:
    """Every answer the driver gave to one question, as a list.

    Multi-select questions are stored as repeated ``D`` rows, which the parser
    exposes in ``debrief_multi``; ``debrief`` keeps only the first answer so
    that consumers written against single-answer questions keep working. This
    is the accessor that sees all of them, whichever kind the question is.
    """
    multi = (session.get("debrief_multi") or {}).get(question_id)
    if multi:
        return list(multi)
    single = (session.get("debrief") or {}).get(question_id)
    return [single] if single else []


def _answer_phrase(qid, aids) -> str:
    """"track limits and lock-ups" — several answers as one readable clause."""
    labels = [answer_label(qid, a) for a in aids]
    if len(labels) <= 1:
        return labels[0] if labels else ""
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def debrief_lines(session):
    """Human sentences for the AI-coach share text, from a parsed
    session's debrief answers. Empty list when no debrief was recorded."""
    lines = []
    for qid in _QUESTION_ORDER:
        if qid not in _LINE_TEMPLATES:
            continue
        aids = answers_for(session, qid)
        if aids:
            lines.append(_LINE_TEMPLATES[qid].format(
                answer=_answer_phrase(qid, aids).lower()))
    return lines


def debrief_qa(session):
    """[(question_text, answer_text), ...] for this session's answered
    debrief questions, in the order they were asked. Unlike debrief_lines()
    (prose for the AI-coach share text), this keeps the raw question and
    answer for a UI that shows what was actually asked and answered — e.g.
    the history browser's session detail view. Empty list when no debrief
    was recorded."""
    pairs = []
    for qid in _QUESTION_ORDER:
        aids = answers_for(session, qid)
        if not aids:
            continue
        q = QUESTIONS.get(qid)
        if not q:
            continue
        pairs.append((q["text"], _answer_phrase(qid, aids)))
    return pairs
