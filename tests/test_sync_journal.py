"""Incremental sync: the change journal (core/sync_journal.py) and the
/changes.json endpoint beside the /index.json it never replaces.

What matters, in order: no change is ever missed (a missed delete or edit is
a phone that silently disagrees with the Pi), nothing is reported deleted
that is not, and an app or Pi from before the journal keeps working exactly
as it did.
"""
import json
import os
import urllib.error
import urllib.request

import pytest

from core.log_server import LogServer
from core.sync_journal import SESSIONS, TRACKS, SyncJournal, file_hash

S1 = "session_20261201_1900_practice.csv"
S2 = "session_20261202_2000_qualifying.csv"
CSV = b"S,version,1\nS,game,f1_25\nL,1,88.5\n"


def _accept(n):
    return n.startswith("session_") and n.endswith(".csv")


@pytest.fixture
def j(tmp_path):
    return SyncJournal(str(tmp_path / ".sync.db"))


def _names(out, op=None):
    return [c["filename"] for c in out["sessions"]
            if op is None or c["op"] == op]


class TestJournal:
    def test_first_scan_reports_every_file(self, tmp_path, j):
        (tmp_path / S1).write_bytes(CSV)
        (tmp_path / S2).write_bytes(CSV)
        j.scan(SESSIONS, str(tmp_path), _accept)
        out = j.changes(0, j.epoch)
        assert sorted(_names(out, "put")) == sorted([S1, S2])
        assert out["seq"] == 2 and not out["reset"]

    def test_nothing_changed_reports_nothing(self, tmp_path, j):
        (tmp_path / S1).write_bytes(CSV)
        j.scan(SESSIONS, str(tmp_path), _accept)
        seq = j.changes(0, j.epoch)["seq"]
        j.scan(SESSIONS, str(tmp_path), _accept)
        assert j.changes(seq, j.epoch)["sessions"] == []

    def test_an_edit_is_a_put_with_the_new_hash(self, tmp_path, j):
        p = tmp_path / S1
        p.write_bytes(CSV)
        j.scan(SESSIONS, str(tmp_path), _accept)
        seq = j.changes(0, j.epoch)["seq"]
        p.write_bytes(CSV + b"N,2026-12-06,good session\n")
        j.scan(SESSIONS, str(tmp_path), _accept)
        out = j.changes(seq, j.epoch)
        assert out["sessions"] == [{"filename": S1, "op": "put",
                                    "hash": file_hash(str(p))}]

    def test_a_touch_is_not_a_change(self, tmp_path, j):
        p = tmp_path / S1
        p.write_bytes(CSV)
        j.scan(SESSIONS, str(tmp_path), _accept)
        seq = j.changes(0, j.epoch)["seq"]
        st = os.stat(p)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000_000))
        j.scan(SESSIONS, str(tmp_path), _accept)
        assert j.changes(seq, j.epoch)["sessions"] == []

    def test_a_delete_is_reported_once_and_a_return_is_a_put(self, tmp_path, j):
        p = tmp_path / S1
        p.write_bytes(CSV)
        j.scan(SESSIONS, str(tmp_path), _accept)
        seq = j.changes(0, j.epoch)["seq"]
        p.unlink()
        j.scan(SESSIONS, str(tmp_path), _accept)
        out = j.changes(seq, j.epoch)
        assert out["sessions"] == [{"filename": S1, "op": "delete", "hash": ""}]
        seq = out["seq"]
        j.scan(SESSIONS, str(tmp_path), _accept)
        assert j.changes(seq, j.epoch)["sessions"] == []
        p.write_bytes(CSV)                     # restored from trash
        j.scan(SESSIONS, str(tmp_path), _accept)
        assert _names(j.changes(seq, j.epoch), "put") == [S1]

    def test_an_unreadable_directory_deletes_nothing(self, tmp_path, j):
        (tmp_path / S1).write_bytes(CSV)
        j.scan(SESSIONS, str(tmp_path), _accept)
        seq = j.changes(0, j.epoch)["seq"]
        j.scan(SESSIONS, str(tmp_path / "missing"), _accept)
        assert j.changes(seq, j.epoch)["sessions"] == []

    def test_latest_operation_wins_per_file(self, tmp_path, j):
        p = tmp_path / S1
        p.write_bytes(CSV)
        j.scan(SESSIONS, str(tmp_path), _accept)
        p.write_bytes(CSV + b"L,2,87.9\n")
        j.scan(SESSIONS, str(tmp_path), _accept)
        assert _names(j.changes(0, j.epoch)) == [S1]

    def test_kinds_are_kept_apart(self, tmp_path, j):
        (tmp_path / S1).write_bytes(CSV)
        tracks = tmp_path / "tracks"
        tracks.mkdir()
        (tracks / "f1-25_spa.json").write_text("{}")
        j.scan(SESSIONS, str(tmp_path), _accept)
        j.scan(TRACKS, str(tracks), lambda n: n.endswith(".json"))
        out = j.changes(0, j.epoch)
        assert _names(out) == [S1]
        assert [t["filename"] for t in out["tracks"]] == ["f1-25_spa.json"]


class TestCursorTrust:
    def test_no_epoch_means_reset(self, j):
        assert j.changes(0, "")["reset"] is True

    def test_another_journals_epoch_means_reset(self, j):
        assert j.changes(0, "not-this-one")["reset"] is True

    def test_a_cursor_from_the_future_means_reset(self, j):
        assert j.changes(99, j.epoch)["reset"] is True

    def test_a_recreated_journal_has_a_new_epoch(self, tmp_path):
        db = tmp_path / ".sync.db"
        first = SyncJournal(str(db)).epoch
        assert SyncJournal(str(db)).epoch == first    # reopened: same
        db.unlink()
        assert SyncJournal(str(db)).epoch != first    # recreated: new


# ---------------------------------------------------------------- server

TOKEN = "A1B2C3D4"


@pytest.fixture
def server(tmp_path):
    ls = LogServer()
    ls.set_token(TOKEN)
    tracks = tmp_path / "tracks"
    tracks.mkdir()
    ls.set_tracks_dir(str(tracks))
    logs = tmp_path / "logs"
    logs.mkdir()
    ls.start(str(logs), port=0)
    port = ls._server.server_address[1]
    yield f"http://127.0.0.1:{port}", logs, tracks
    ls.stop()


def _get(url, token=TOKEN):
    req = urllib.request.Request(url)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None


def test_changes_needs_the_pairing_code(server):
    base, _, _ = server
    assert _get(f"{base}/changes.json?since=0", token=None)[0] == 401


def test_the_sync_conversation(server):
    """A phone's life: first contact resets, the full comparison runs, then
    each later sync sees exactly what changed — new, edited, deleted."""
    base, logs, tracks = server
    (logs / S1).write_bytes(CSV)

    status, first = _get(f"{base}/changes.json?since=0&epoch=")
    assert status == 200 and first["reset"] is True
    cursor = (first["epoch"], first["seq"])

    def since(c):
        return _get(f"{base}/changes.json?since={c[1]}&epoch={c[0]}")[1]

    assert since(cursor)["sessions"] == []          # nothing new

    (logs / S2).write_bytes(CSV)                    # a new session
    (logs / S1).write_bytes(CSV + b"N,x,note\n")    # an edit
    (tracks / "f1-25_spa.json").write_text("{}")    # a track map
    out = since(cursor)
    assert sorted(_names(out, "put")) == sorted([S1, S2])
    assert [t["filename"] for t in out["tracks"]] == ["f1-25_spa.json"]
    cursor = (out["epoch"], out["seq"])

    (logs / S2).unlink()                            # deleted on the Pi
    out = since(cursor)
    assert out["sessions"] == [{"filename": S2, "op": "delete", "hash": ""}]


def test_the_index_is_unchanged_for_older_apps(server):
    """/index.json keeps its shape and its hash, now served from the journal
    — an app from before v0.138.0 must sync exactly as it did."""
    base, logs, _ = server
    (logs / S1).write_bytes(CSV)
    status, idx = _get(f"{base}/index.json?all=1")
    assert status == 200
    row = idx["sessions"][0]
    assert row["filename"] == S1
    assert row["hash"] == file_hash(str(logs / S1))
    # …and an edit still changes it.
    (logs / S1).write_bytes(CSV + b"L,2,87.9\n")
    _, idx = _get(f"{base}/index.json?all=1")
    assert idx["sessions"][0]["hash"] == file_hash(str(logs / S1))


def test_the_journal_never_appears_as_a_session(server):
    base, logs, _ = server
    (logs / S1).write_bytes(CSV)
    _get(f"{base}/changes.json?since=0&epoch=")
    assert (logs / ".sync.db").exists()
    _, idx = _get(f"{base}/index.json?all=1")
    assert [s["filename"] for s in idx["sessions"]] == [S1]


def test_sync_answers_are_never_cacheable(server):
    """The same /changes.json URL gets a different answer once the Pi has
    something new, so any cache in between turns sync off without an error.
    v0.138.0 shipped with the app's service worker caching it cache-first."""
    base, logs, _ = server
    for path in ("/changes.json?since=0&epoch=", "/index.json?all=1"):
        req = urllib.request.Request(base + path)
        req.add_header("Authorization", f"Bearer {TOKEN}")
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.headers.get("Cache-Control") == "no-store", path


def test_the_service_worker_never_caches_the_data_api():
    """Read the worker's own source: Bearer requests bypass the cache, and
    /changes.json is on the name list for requests without the header."""
    root = os.path.join(os.path.dirname(__file__), "..", "pwa")
    sw = open(os.path.join(root, "sw.js")).read()
    fetch_handler = sw[sw.index('addEventListener("fetch"'):]
    bypass = fetch_handler.index('req.headers.has("Authorization")')
    assert bypass < fetch_handler.index("caches.match(req)")
    assert '"changes.json"' in fetch_handler
    app = open(os.path.join(root, "app.js")).read()
    assert 'cache: "no-store"' in app
