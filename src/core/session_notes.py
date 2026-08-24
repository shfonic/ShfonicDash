"""Post-session driver metadata — the write side of the CSV's X and N rows.

Two things a driver can only say *after* the fact, once they have looked at
what the session actually was:

  * **Excluded** (`X,excluded,1`) — "don't count this one". The session stays
    in the archive with every lap intact; it simply stops feeding records,
    trends, career stats and trophies. Deleting it was the only option before,
    and deleting 40 banked laps to protect a personal best is a bad trade.
  * **Driver notes** (`N,<written_at>,<text>`) — free-text reflection. The
    telemetry can say a session was slow; only the driver can say it was slow
    because they were testing a new wheel on the wrong settings.

Both are appended to the closed CSV, never rewritten into it — the same
append-only contract the debrief's D rows have had since v0.6.0, and the
reason a session file is safe to write to while something else is reading it.
Repeats are allowed and the LAST row wins, so editing a note is another
append; `sessionlog.parser` reads it back that way.

Reading lives in `sessionlog.parser` (shared with the companion); writing
lives here, on the Pi, exactly as `core.debrief.append_debrief` does.
"""

import csv
import logging
import os
from datetime import datetime

from sessionlog.parser import escape_note

log = logging.getLogger(__name__)

# A note is a reflection, not an essay — and it travels into the AI share
# brief and the journal, both of which have their own budgets.
MAX_NOTE_CHARS = 2000


def _append_rows(csv_path: str, rows) -> bool:
    try:
        with open(csv_path, "a", newline="") as f:
            writer = csv.writer(f)
            for row in rows:
                writer.writerow(row)
    except OSError:
        log.exception(f"session_notes: could not append to {csv_path}")
        return False
    return True


def _reindex(csv_path: str) -> None:
    """Refresh this file's index row so the change shows immediately.

    sync() re-scans files whose size/mtime moved, so the next scan would heal
    it anyway; doing it here means the driver sees their excluded session drop
    out of the records on the very next page load.
    """
    try:
        from sessionlog import records
        records.set_cache_dir(os.path.dirname(os.path.abspath(csv_path)))
        records.add_file(csv_path)
    except Exception:
        log.debug("session_notes: reindex failed (next sync heals it)",
                  exc_info=True)


def set_excluded(csv_path: str, on: bool) -> bool:
    """Flag a session in/out of the calculations. Returns True on success."""
    if not _append_rows(csv_path, [["X", "excluded", "1" if on else "0"]]):
        return False
    _reindex(csv_path)
    return True


def set_notes(csv_path: str, text: str, when: str = "") -> bool:
    """Save the driver's reflection (empty text clears it).

    `when` is an ISO timestamp; it defaults to now. The text is stored with
    newlines escaped so the row is always one physical line — the parser's
    fast line-oriented scanner reads these files by splitting on newlines,
    and a note is the only field a driver can put a line break in.
    """
    text = (text or "").strip()[:MAX_NOTE_CHARS]
    stamp = when or datetime.now().isoformat(timespec="seconds")
    if not _append_rows(csv_path, [["N", stamp, escape_note(text)]]):
        return False
    _reindex(csv_path)
    return True


def save(csv_path: str, text: str, excluded: bool, session=None) -> bool:
    """Write both, skipping either that already matches `session`.

    `session` is the parsed session dict when the caller has one (the web
    companion does): an unchanged note appends nothing, so re-saving a form
    without touching the text doesn't grow the file a row at a time.
    """
    text = (text or "").strip()[:MAX_NOTE_CHARS]
    cur_note = ((session or {}).get("driver_notes") or "").strip()
    cur_excl = bool((session or {}).get("excluded"))
    rows = []
    if session is None or cur_note != text:
        rows.append(["N", datetime.now().isoformat(timespec="seconds"),
                     escape_note(text)])
    if session is None or cur_excl != bool(excluded):
        rows.append(["X", "excluded", "1" if excluded else "0"])
    if not rows:
        return True
    if not _append_rows(csv_path, rows):
        return False
    _reindex(csv_path)
    return True
