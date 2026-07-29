"""build_summary — the pure data step behind the end-of-session summary.

Parse a closed session CSV into everything the summary screen shows (parse ->
records index -> pace facts -> grade -> Race Engineer Notes). Extracted from
core.session_summary so it can run without pygame: the web companion
(core.web_app) reads it directly, and under Pyodide the whole dependency graph
must stay pure-stdlib + sessionlog. core.session_summary re-exports it, so its
callers (the summary screen, history browser, app) are unchanged.

The data path deliberately re-parses the just-written CSV through the shared
sessionlog library instead of reading live state, so the numbers match what
the companion computes from the same file. Pure standard library + sessionlog.
"""

import logging
import os

log = logging.getLogger("summary")


def build_summary(csv_path: str) -> dict | None:
    """Parse a closed session CSV into everything the summary screen shows.

    Returns None when there is nothing worth summarising (no completed
    laps, unreadable file). Records-index failures degrade gracefully:
    the summary just loses its prior-best references.
    """
    from sessionlog import focus, grading, objectives, records, trackmap
    from sessionlog.pace import (race_engineer_notes_detailed, pace_facts,
                                 track_limit_counts)
    from sessionlog.parser import (format_lap_time, parse, session_label,
                                   tyre_stints)

    try:
        with open(csv_path, encoding="utf-8") as f:
            session = parse(f.read(), os.path.basename(csv_path))
    except (OSError, ValueError) as e:
        log.warning(f"summary: could not parse {csv_path}: {e}")
        return None
    if not session.get("laps"):
        return None

    # Index the finished session and look up the prior best clean lap at
    # the same game / car class / track / session type — the race-pace
    # reference and PB-comparison baseline. The index lives next to the
    # CSVs (logs/.sessions.db) and is disposable.
    prior = None
    history = []           # combo history as of this session (oldest first)
    prev = None            # the single most recent PRIOR session at this combo
    overall = None
    awards = []
    try:
        records.set_cache_dir(os.path.dirname(os.path.abspath(csv_path)))
        records.sync()   # index the finished session + heal any missing rows
        prior_rec = records.prior_best(
            session.get("game"), session.get("car_class"),
            session.get("track"), session.get("session_type"),
            session.get("date"), session.get("filename") or "")
        prior = prior_rec.get("best_lap_time") if prior_rec else None
        # Every session at this combo STRICTLY BEFORE this one (oldest
        # first) — up_to_date/up_to_filename keeps this history-browser-safe:
        # re-opening an old session must never compare it against results
        # that hadn't happened yet (same guard combo_history() documents for
        # grading.trend()). Fed to focus.session_verdict() (which derives the
        # focus's prior references from it); its chronologically LAST entry is
        # "the previous session", used here for the track-limits hotspot
        # comparison (recency, not best-ever).
        current_fn = session.get("filename") or ""
        history = [r for r in records.combo_history(
                       session.get("game"), session.get("car_class"),
                       session.get("track"), session.get("session_type"),
                       up_to_date=session.get("date"),
                       up_to_filename=current_fn)
                   if r.get("filename") != current_fn]
        prev = history[-1] if history else None
        # All-time record at this combo (includes the session just indexed)
        overall = records.overall_best(
            session.get("game"), session.get("car_class"),
            session.get("track"), session.get("session_type"))
        # Career badges this session earned (archive-wide, not per-combo)
        from sessionlog.achievements import session_awards
        awards = session_awards(records.all_sessions(),
                                session.get("filename") or "")
    except Exception as e:                       # sqlite/fs — never fatal
        log.warning(f"summary: records lookup failed: {e}")

    # Track map for location-aware notes ('at Turn 3, before the apex') —
    # tracks/ is a sibling of logs/ (see main.py), same relationship
    # records.set_cache_dir relies on above. Best-effort: no map for this
    # game/track (not recorded yet, or a non-F1 source) just means the
    # notes read as they did before this existed.
    logs_dir = os.path.dirname(os.path.abspath(csv_path))
    track_map = None
    try:
        trackmap.set_tracks_dir(os.path.join(logs_dir, "..", "tracks"))
        track_map = trackmap.find_map(session.get("game"), session.get("track"))
    except Exception as e:                        # fs — never fatal
        log.warning(f"summary: track map lookup failed: {e}")

    # Track-limits hotspot from the PREVIOUS session (`prev`, above) — the
    # same corner sessionlog.goals/core.pre_session would have flagged as
    # "watch your line" before this session started (re-derived here, not
    # persisted, so the two can never drift apart). Needs a full re-parse of
    # the prior CSV: corner-level detail isn't indexed, only the events list
    # in a fully parsed session carries it (same pattern as
    # history_browser._open_detail).
    prior_track_limit_hotspot = None
    if prev and track_map:
        try:
            prev_path = os.path.join(logs_dir, prev["filename"])
            with open(prev_path, encoding="utf-8") as f:
                prev_session = parse(f.read(), prev["filename"])
            counts = track_limit_counts(prev_session.get("events") or [], track_map)
            if counts:
                label, n = max(counts.items(), key=lambda kv: kv[1])
                if n >= 2:
                    prior_track_limit_hotspot = {"label": label, "count": n}
        except (OSError, ValueError) as e:
            log.warning(f"summary: prior-session track-limit lookup failed: {e}")

    facts = pace_facts(session)
    sf = grading.session_facts(session)
    grade = grading.grade(sf, prior)

    # Focus verdict: how the session tracked against the driver's chosen
    # focus (F row). None when no focus was set or it was "just drive".
    # session_verdict() derives the prior references from the same combo
    # history, so the companion's session detail shows identical numbers.
    focus_id = (session.get("focus") or "").strip()
    focus_verdict = focus.session_verdict(session, sf, history, prior_best=prior)
    # Detailed notes carry per-note locations (contact / track-limits) for the
    # mini-map thumbnails; the plain string list stays the `text` fields.
    notes_detailed = race_engineer_notes_detailed(
        session, facts, prior, track_map=track_map,
        focus_id=focus_id, focus_verdict=focus_verdict,
        prior_track_limit_hotspot=prior_track_limit_hotspot)
    notes = [n["text"] for n in notes_detailed]

    # Objective outcomes: how each pre-session goal (O rows) turned out. The
    # corner objectives need this session's per-corner warning counts (track
    # limits) and line deviations.
    corner_warnings = (track_limit_counts(session.get("events") or [], track_map)
                       if track_map else None)
    from sessionlog.lines import corner_deviations
    corner_line_dev = (corner_deviations(session, track_map)
                       if track_map else None)
    # LEARN_TRACK (first-visit) objective is scored from the ordered session's
    # pace trend — did the clean laps come down as the driver learned it.
    from sessionlog.progression import progression_facts
    prog_facts = progression_facts(session)
    objective_outcomes = objectives.evaluate_all(
        session.get("objectives") or [], sf, corner_warnings, corner_line_dev,
        prog_facts)

    # All-time record line (companion parity): magenta "this session"
    # when this session holds the record, else purple record + gap.
    ob_time = overall.get("best_lap_time") if overall else None
    fastest = facts.get("fastest")
    overall_holds = bool(ob_time is not None and (
        overall.get("filename") == session.get("filename")
        or (fastest is not None and fastest <= ob_time)))

    # Z-row stats, with fallbacks computed from the lap data — a file cut
    # short (crash, power loss) has laps but no Z rows.
    zsum  = session.get("summary") or {}
    clean = facts.get("clean_laps") or []
    valid = facts.get("valid_times") or []
    avg_clean = zsum.get("avg_clean_lap")
    if avg_clean is None and valid:
        avg_clean = sum(valid) / len(valid)
    std_dev = zsum.get("std_dev")
    if std_dev is None and len(valid) >= 2:
        import statistics
        std_dev = statistics.stdev(valid)
    return {
        "filename":   session.get("filename", ""),
        "label":      (session_label(session) or "session").replace("_", " ").upper(),
        "track":      session.get("track") or "",
        "car":        session.get("car") or session.get("car_class_name") or "",
        "game_name":  session.get("game_name") or "",
        "date":       session.get("date"),
        "laps_total": len(session["laps"]),
        "laps_clean": len(clean),
        # Tyre usage, in running order: [("Soft", 8), ("Medium", 4)].
        # Empty when no lap carries a compound (PC2/older files).
        "stints":     [(s["compound"], len(s["laps"]))
                       for s in tyre_stints(session) if s["compound"]],
        "fastest":    facts.get("fastest"),
        "theo":       facts.get("theo"),
        "avg_clean":  avg_clean,
        "std_dev":    std_dev,
        "prior_best": prior,
        "overall_best":  ob_time,
        "overall_holds": overall_holds,
        "grade":      grade,
        "focus_verdict": focus_verdict,
        "objectives": objective_outcomes,
        "notes":      notes,
        "notes_detailed": notes_detailed,
        "track_map":  track_map,
        "awards":     awards,
        "fmt":        format_lap_time,
    }
