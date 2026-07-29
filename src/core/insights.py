"""Rotating "Today's Insight" for the driver home.

Each generator turns the session archive into ONE phrased, **data-backed**
insight, or ``None`` when it can't prove one from what we actually store.
``home_insight`` picks a random available insight, so the home page surfaces a
fresh one on every visit — a reason to open it even when you're not about to
review a session.

Pure standard library + ``sessionlog`` (pygame-free), so the web app, the PWA
and the Pi can all share it. Everything here is derived from the records index
(per-session best lap + sector times, clean streak, distance) and the
personal-records / recent-form aggregates — never from telemetry traces we don't
persist (so there are deliberately no "braking" / "throttle" claims here).
"""
import random


def _track(game, track):
    from sessionlog import circuits
    return (circuits.display_name(game, track)
            or (track or "").replace("_", " ").title() or "this track")


# ── record-backed generators (take the personal_records aggregate) ──────────

def _consistency(rows, rec):
    c = rec.get("consistency")
    if not c or c.get("value") is None:
        return None
    return (f"Your tightest lap-to-lap consistency yet is ±{c['value']:.2f}s"
            f" — set at {c.get('label') or 'your best combo'}.")


def _clean_streak(rows, rec):
    s = rec.get("clean_streak")
    if not s or not s.get("value") or s["value"] < 5:
        return None
    return (f"{s['value']} clean laps in a row is your longest streak"
            f" — {s.get('label') or 'nicely composed'}.")


def _largest_pb(rows, rec):
    p = rec.get("largest_pb")
    if not p or not p.get("value") or p["value"] < 0.05:
        return None
    return (f"Your biggest breakthrough so far: {p['value']:.2f}s off your"
            f" personal best at {p.get('label') or 'a favourite combo'}.")


# ── history-backed generators (take the row list) ───────────────────────────

def _form_trend(rows):
    from core.profile_data import compute_form
    f = compute_form(rows)
    if not f or f.get("trend") != "up":
        return None
    n = f.get("n") or 0
    return (f"Your overall form is trending up over your last {n} sessions"
            f" — grade {f.get('letter', '?')} and climbing.")


def _pace_improved(rows):
    if not rows:
        return None
    from sessionlog import records
    from sessionlog.parser import format_lap_time
    r0 = rows[0]
    hist = records.combo_history(r0.get("game"), r0.get("car_class"),
                                 r0.get("track"), r0.get("session_type"))
    bests = [h["best_lap_time"] for h in hist if h.get("best_lap_time")]
    if len(bests) < 4:
        return None
    recent, older = min(bests[-3:]), min(bests[:-3])
    gain = older - recent
    if gain < 0.10:
        return None
    return (f"You're lapping {_track(r0.get('game'), r0.get('track'))}"
            f" {gain:.2f}s faster than a few sessions ago"
            f" — now down to {format_lap_time(recent)}.")


def _theoretical_best(rows):
    if not rows:
        return None
    from sessionlog import records
    from sessionlog.parser import format_lap_time
    r0 = rows[0]
    hist = records.combo_history(r0.get("game"), r0.get("car_class"),
                                 r0.get("track"), r0.get("session_type"))
    if not hist:
        return None

    def _best(key):
        vals = [h[key] for h in hist if h.get(key)]
        return min(vals) if vals else None
    s1, s2, s3 = _best("best_s1"), _best("best_s2"), _best("best_s3")
    pb = _best("best_lap_time")
    if None in (s1, s2, s3, pb):
        return None
    theo = s1 + s2 + s3
    gap = pb - theo
    if gap < 0.10:
        return None
    return (f"Your best sectors at {_track(r0.get('game'), r0.get('track'))}"
            f" add up to {format_lap_time(theo)} — {gap:.2f}s under your PB."
            f" It's all there to string together.")


def _body_of_work(rows):
    if len(rows) < 8:
        return None
    tracks = {r.get("track") for r in rows if r.get("track")}
    if len(tracks) < 3:
        return None
    return (f"You've banked {len(rows)} sessions across {len(tracks)} tracks"
            f" — a real body of work to learn from.")


_REC_GENERATORS = (_consistency, _clean_streak, _largest_pb)
_ROW_GENERATORS = (_form_trend, _pace_improved, _theoretical_best, _body_of_work)


def all_insights(rows):
    """Every insight currently provable from ``rows`` (order-stable, de-duped)."""
    if not rows:
        return []
    from sessionlog import career
    rec = career.personal_records(rows) or {}
    out = []
    for g in _REC_GENERATORS:
        try:
            t = g(rows, rec)
        except Exception:
            t = None
        if t and t not in out:
            out.append(t)
    for g in _ROW_GENERATORS:
        try:
            t = g(rows)
        except Exception:
            t = None
        if t and t not in out:
            out.append(t)
    return out


def home_insight(rows, rng=random):
    """One random provable insight for the home card, or ``None`` (hide it)."""
    ins = all_insights(rows)
    return rng.choice(ins) if ins else None
