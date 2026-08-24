"""Driver-profile summary maths — the pure, pygame-free core of the PROFILE
screen and the game-menu DRIVER PROFILE card.

Extracted from core.profile_browser so the numbers can be derived without
importing pygame: the web companion (core.web_app) reads these directly, and
under Pyodide the whole dependency graph must stay pure-stdlib + sessionlog.
core.profile_browser re-exports every name here, so its callers are unchanged.

Everything is derived from the same records index the trophies/history browsers
read, so all three screens agree. Pure standard library + sessionlog only.
"""

import logging
import os

log = logging.getLogger(__name__)

# Grade at most this many recent sessions for the form headline — matches the
# companion's driver.compute_form cap so the two show the same number.
_FORM_CAP = 40


def load_rows(logs_dir: str) -> list:
    """Records index rows for logs_dir (newest first), or [] on any failure."""
    if not (logs_dir and os.path.isdir(logs_dir)):
        return []
    try:
        from sessionlog import records
        records.set_cache_dir(logs_dir)
        records.sync()
        return records.all_sessions()
    except Exception as e:
        log.warning(f"profile: records unavailable: {e}")
        return []


def compute_form(rows):
    """career.recent_form over the graded recent sessions (or None)."""
    from sessionlog import career, grading
    from sessionlog import records as session_db
    graded = []
    # Recent form is a judgement about the driver, so a session they have
    # flagged as unrepresentative (a shakedown, wrong settings) is dropped
    # before the window is taken — otherwise it would still push a real
    # session out of the last _FORM_CAP.
    from sessionlog.records import included
    for rec in included(rows)[:_FORM_CAP]:
        try:
            pb = session_db.prior_best(
                rec.get("game"), rec.get("car_class"), rec.get("track"),
                rec.get("session_type"), rec.get("date"),
                rec.get("filename", ""))
            g = grading.grade(rec, prior_best=pb)
        except Exception:
            g = None
        if g and g.get("score") is not None:
            graded.append({"date": rec.get("date"),
                           "game": rec.get("game_name")
                           or rec.get("game") or "",
                           "score": g["score"]})
    return career.recent_form(graded)


def count_trophies(rows) -> int:
    try:
        from sessionlog.achievements import evaluate
        return len(evaluate(rows))
    except Exception:
        return 0


def compute_records(rows) -> dict:
    try:
        from sessionlog import career
        return career.personal_records(rows)
    except Exception:
        return {}


# Full display order for the PROFILE screen. The menu home card passes its own
# curated order (HOME_RECORD_ORDER) — the four most glanceable records.
_RECORD_ORDER = ["clean_streak", "consistency", "largest_pb",
                 "most_sessions", "favourite_car", "total_distance_km"]
HOME_RECORD_ORDER = ["clean_streak", "consistency", "total_distance_km",
                     "most_sessions"]


def record_tiles(records: dict, order: list | None = None) -> list:
    """(caption, big, sub) for each populated record, in `order` (default: the
    full PROFILE-screen order). Missing records are skipped."""
    r = records or {}

    def _tile(key):
        if key == "clean_streak" and r.get("clean_streak"):
            v = r["clean_streak"]
            return ("LONGEST CLEAN STREAK", f"{v['value']} laps", v.get("label", ""))
        if key == "consistency" and r.get("consistency"):
            v = r["consistency"]
            return ("BEST CONSISTENCY", f"±{v['value']:.2f}s", v.get("label", ""))
        if key == "largest_pb" and r.get("largest_pb"):
            v = r["largest_pb"]
            return ("LARGEST PB", f"{v['value']:.2f}s", v.get("label", ""))
        if key == "most_sessions" and r.get("most_sessions"):
            v = r["most_sessions"]
            return ("MOST-DRIVEN TRACK", v["name"], f"{v['count']} sessions")
        if key == "favourite_car" and r.get("favourite_car"):
            v = r["favourite_car"]
            return ("MOST-DRIVEN CAR", v["name"], f"{v['count']} sessions")
        if key == "total_distance_km" and r.get("total_distance_km"):
            return ("TOTAL DISTANCE", f"{r['total_distance_km']:,.0f} km", "all games")
        return None

    return [t for t in (_tile(k) for k in (order or _RECORD_ORDER)) if t]
