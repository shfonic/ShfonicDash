"""Sync journal — what changed on the Pi since a given point, without
re-reading the whole archive.

The offline web companion used to sync by asking for the complete session
list and comparing a content hash of every file on both sides. That is two
full reads of every CSV per sync on a Pi 3's SD card (one to summarise, one
to hash), plus a full read and hash of every local copy on the phone — so a
sync that found nothing new still took longer every week.

The journal gives every change a **sequence number** that only ever goes up.
A client remembers the last number it saw and asks for everything after it;
a sync with nothing new is one tiny request.

**Changes are detected, not reported.** Nothing that writes a session or a
track map has to remember to log itself — a writer that forgot would make
its change silently never sync, which is the one failure this must not
have. Instead `scan()` stats each file (modified time + size, no read) and
hashes only the ones whose stat moved. That catches every write path,
including a CSV copied onto the Pi by hand, for the cost of a directory
listing.

**The epoch** is a random id minted when the journal is created. A client
holding a cursor from a different epoch — the journal file deleted, a
restore onto a new card — is told to `reset`, i.e. fall back to the full
comparison once and take a fresh cursor. A cursor is never trusted across
epochs, so a lost journal costs one slow sync, never a missed change.

Pure standard library (sqlite3), thread-safe behind one lock: the log server
is a ThreadingHTTPServer.
"""

import hashlib
import os
import sqlite3
import threading
import uuid

DB_NAME = ".sync.db"

# Kinds, each with its own directory and filename filter (supplied by the
# caller, so this module knows nothing about either format).
SESSIONS, TRACKS = "session", "track"

_HASH_LEN = 16       # matches the /index.json `hash` field — same algorithm


def file_hash(path: str) -> str:
    """The content hash /index.json has always served: sha256, 16 hex chars.

    Kept identical so a client comparing a journal hash against one it
    computed under the old full sync gets the same answer."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:_HASH_LEN]


class SyncJournal:
    def __init__(self, db_path: str):
        self._path = db_path
        self._lock = threading.Lock()
        with self._lock:
            con = self._open()
            try:
                con.executescript("""
                    CREATE TABLE IF NOT EXISTS meta (
                        key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS files (
                        kind     TEXT NOT NULL,
                        name     TEXT NOT NULL,
                        mtime_ns INTEGER NOT NULL,
                        size     INTEGER NOT NULL,
                        hash     TEXT NOT NULL,
                        seq      INTEGER NOT NULL,
                        deleted  INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY (kind, name));
                    CREATE INDEX IF NOT EXISTS files_seq ON files (seq);
                """)
                if self._meta(con, "epoch") is None:
                    self._set_meta(con, "epoch", uuid.uuid4().hex)
                    self._set_meta(con, "seq", "0")
                con.commit()
            finally:
                con.close()

    # ── internals ────────────────────────────────────────────────────────

    def _open(self):
        con = sqlite3.connect(self._path, timeout=5.0)
        con.execute("PRAGMA journal_mode=WAL")
        return con

    @staticmethod
    def _meta(con, key):
        row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def _set_meta(con, key, value):
        con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                    (key, str(value)))

    # ── public ───────────────────────────────────────────────────────────

    @property
    def epoch(self) -> str:
        with self._lock:
            con = self._open()
            try:
                return self._meta(con, "epoch")
            finally:
                con.close()

    def scan(self, kind: str, directory: str, accept) -> None:
        """Bring the journal up to date with `directory`.

        `accept(name)` says which filenames belong to `kind`. A file whose
        stat is unchanged costs one `os.stat`; a changed stat costs a hash,
        and a new sequence number only if the content actually differs (a
        `touch` is not a change). A file that has gone is marked deleted
        with a new number; one that comes back is a put again.

        An unreadable directory changes nothing — in particular it never
        marks every file deleted, which a client would then act on.
        """
        try:
            names = [n for n in os.listdir(directory) if accept(n)]
        except OSError:
            return
        with self._lock:
            con = self._open()
            try:
                seq = int(self._meta(con, "seq") or 0)
                known = {r[0]: r[1:] for r in con.execute(
                    "SELECT name, mtime_ns, size, hash, deleted FROM files "
                    "WHERE kind=?", (kind,))}
                present = set()
                for name in names:
                    path = os.path.join(directory, name)
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    present.add(name)
                    old = known.get(name)
                    if old and not old[3] and old[0] == st.st_mtime_ns \
                            and old[1] == st.st_size:
                        continue                       # unchanged — no read
                    try:
                        h = file_hash(path)
                    except OSError:
                        continue
                    if old and not old[3] and old[2] == h:
                        # Touched, not changed: remember the new stat so the
                        # next scan skips it again, but no new number.
                        con.execute("UPDATE files SET mtime_ns=?, size=? "
                                    "WHERE kind=? AND name=?",
                                    (st.st_mtime_ns, st.st_size, kind, name))
                        continue
                    seq += 1
                    con.execute(
                        "INSERT OR REPLACE INTO files "
                        "(kind, name, mtime_ns, size, hash, seq, deleted) "
                        "VALUES (?, ?, ?, ?, ?, ?, 0)",
                        (kind, name, st.st_mtime_ns, st.st_size, h, seq))
                for name, old in known.items():
                    if name not in present and not old[3]:
                        seq += 1
                        con.execute("UPDATE files SET deleted=1, seq=? "
                                    "WHERE kind=? AND name=?", (seq, kind, name))
                self._set_meta(con, "seq", seq)
                con.commit()
            finally:
                con.close()

    def hashes(self, kind: str) -> dict:
        """name -> hash for every live file of `kind`, in one query — lets
        /index.json skip its own read of each unchanged file."""
        with self._lock:
            con = self._open()
            try:
                return dict(con.execute("SELECT name, hash FROM files WHERE "
                                        "kind=? AND deleted=0", (kind,)))
            finally:
                con.close()

    def changes(self, since: int, epoch: str = "") -> dict:
        """Everything after `since`, as one entry per file (the latest wins).

        ``{"epoch", "seq", "reset", "sessions": [...], "tracks": [...]}``,
        each entry ``{"filename", "op": "put"|"delete", "hash"}``. `reset` is
        True when the client's cursor cannot be trusted — a missing or
        different epoch, or a number from the future (a journal that went backwards) — and the
        client should do one full comparison and take `seq` as its cursor.
        """
        with self._lock:
            con = self._open()
            try:
                cur_epoch = self._meta(con, "epoch")
                seq = int(self._meta(con, "seq") or 0)
                # No epoch at all also resets: that is how a client with no
                # cursor asks for one, and it means the full comparison can
                # never be skipped by a client that simply forgot to send it.
                reset = epoch != cur_epoch or since > seq or since < 0
                out = {"epoch": cur_epoch, "seq": seq, "reset": reset,
                       "sessions": [], "tracks": []}
                if reset:
                    return out
                for kind, name, h, deleted in con.execute(
                        "SELECT kind, name, hash, deleted FROM files "
                        "WHERE seq > ? ORDER BY seq", (since,)):
                    key = "sessions" if kind == SESSIONS else "tracks"
                    out[key].append({"filename": name,
                                     "op": "delete" if deleted else "put",
                                     "hash": "" if deleted else h})
                return out
            finally:
                con.close()
