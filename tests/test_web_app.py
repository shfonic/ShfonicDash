"""Tests for core.web_app — the Pi-served browser companion renderers.

Covers the cookie/token auth helpers and that the three pages render valid,
well-formed HTML over a real session CSV (the shared sample fixture), driven
entirely through the sessionlog engine + records index (same source the Pi's
own summary screens and the Pythonista companion read).
"""
import os
import shutil
from html.parser import HTMLParser

import pytest

from core import web_app

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures",
                       "session_20260629_0000_qualifying_mock.csv")


@pytest.fixture
def logs_dir(tmp_path):
    """A logs directory containing the sample session (named to match the
    server's session_*.csv pattern)."""
    dest = tmp_path / "session_20260629_0000_qualifying.csv"
    shutil.copy(FIXTURE, dest)
    return str(tmp_path), dest.name


class _WellFormed(HTMLParser):
    VOID = {"meta", "link", "br", "hr", "img", "input", "area", "base",
            "col", "embed", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack = []
        self.errors = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
        elif tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass
        else:
            self.errors.append(f"stray </{tag}>")


def _assert_well_formed(html):
    assert html.startswith("<!doctype html>")
    assert "</html>" in html
    p = _WellFormed()
    p.feed(html)
    assert not p.errors, p.errors
    assert [t for t in p.stack if t != "html"] == []


class TestAuthHelpers:
    TOKEN = "A1B2C3D4"

    def test_session_cookie_is_deterministic(self):
        assert web_app.session_cookie(self.TOKEN) == web_app.session_cookie(self.TOKEN)

    def test_cookie_valid_roundtrip(self):
        cookie = web_app.session_cookie(self.TOKEN)
        assert web_app.cookie_valid(cookie, self.TOKEN) is True

    def test_cookie_rejects_wrong_token_and_empty(self):
        cookie = web_app.session_cookie(self.TOKEN)
        assert web_app.cookie_valid(cookie, "OTHER0000") is False
        assert web_app.cookie_valid("", self.TOKEN) is False
        assert web_app.cookie_valid(cookie, "") is False

    def test_cookie_is_not_the_raw_token(self):
        # The cookie must never expose the pairing token directly.
        assert self.TOKEN not in web_app.session_cookie(self.TOKEN)

    def test_key_valid_is_case_insensitive(self):
        assert web_app.key_valid("a1b2c3d4", self.TOKEN) is True
        assert web_app.key_valid("nope", self.TOKEN) is False
        assert web_app.key_valid("", self.TOKEN) is False


class TestShell:
    def test_shell_is_well_formed_and_links_css(self):
        html = web_app.render_shell("Hi", "<div class=card>body</div>", "home")
        _assert_well_formed(html)
        assert "/app/app.css" in html
        assert "Shfonic Dash" in html                # logo alt / brand

    def test_shell_escapes_title(self):
        html = web_app.render_shell("<b>hi</b>", "x")
        assert "<title><b>hi</b>" not in html      # raw title not injected
        assert "&lt;b&gt;hi&lt;/b&gt;" in html      # escaped instead


class TestPages:
    def test_home_renders(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_home(d)
        _assert_well_formed(html)
        assert "/app/sessions" in html and "/app/trophies" in html

    def test_sessions_list_renders_the_session(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_sessions(d)
        _assert_well_formed(html)
        assert "srow" in html                       # at least one row
        assert "/app/session/" in html              # links to detail

    def test_session_detail_renders(self, logs_dir):
        d, fname = logs_dir
        html = web_app.render_session(d, fname)
        _assert_well_formed(html)
        assert "<th>Lap</th>" in html                 # lap table header
        assert "BEST" in html                        # header fastest line

    def test_missing_session_is_friendly(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_session(d, "session_20200101_0000_race.csv")
        _assert_well_formed(html)
        assert "no longer exists" in html.lower()

    def test_empty_logs_dir_is_graceful(self, tmp_path):
        html = web_app.render_sessions(str(tmp_path))
        _assert_well_formed(html)
        assert "No sessions" in html


class TestBrowse:
    def test_browse_root_lists_games(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_browse(d, {"g": None, "c": None, "t": None, "s": None})
        _assert_well_formed(html)
        assert "Games" in html
        assert "drow" in html or "No sessions" in html

    def test_browse_drills_into_a_game(self, logs_dir):
        d, _ = logs_dir
        rows = web_app._load_rows(d)
        game = rows[0].get("game_name") or rows[0].get("game")
        html = web_app.render_browse(d, {"g": game, "c": None, "t": None, "s": None})
        _assert_well_formed(html)
        # breadcrumb back to All, and the next level (car classes).
        assert "/app/browse" in html
        assert "Car classes" in html or "Sessions" in html

    def test_browse_deepest_level_lists_sessions(self, logs_dir):
        d, _ = logs_dir
        r = web_app._load_rows(d)[0]
        sel = {"g": r.get("game_name") or r.get("game"),
               "c": r.get("car_class_name") or r.get("car_class"),
               "t": r.get("track"), "s": r.get("session_type")}
        html = web_app.render_browse(d, sel)
        _assert_well_formed(html)
        assert "srow" in html                        # actual session rows


class TestHubPages:
    def test_home_is_driver_hub(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_home(d)
        _assert_well_formed(html)
        assert "class=av" in html                    # avatar SVG
        assert "Driver Rating" in html               # hero grade caption
        assert "/app/sessions" in html               # career strip → all sessions

    def test_settings_has_theme_and_size(self):
        html = web_app.render_settings()
        _assert_well_formed(html)
        assert "opt-theme" in html and "opt-fs" in html
        assert "shfonic_theme" in html                # persists to localStorage

    def test_driver_page_renders(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_driver(d)
        _assert_well_formed(html)
        assert "class=av" in html

    def test_favourites_empty_is_graceful(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_favourites(d)
        _assert_well_formed(html)
        assert "Favourites" in html

    def test_sessions_has_subtabs(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_sessions(d)
        assert "subtabs" in html
        assert "/app/browse" in html and "/app/favourites" in html

    def test_trophies_renders(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_trophies(d)
        _assert_well_formed(html)
        assert "Trophies" in html

    def test_trophy_detail_unearned_is_howto(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_trophy(d, "century")
        _assert_well_formed(html)
        assert "How to earn" in html
        assert "Not yet earned" in html
        assert "/app/trophies" in html                # back link

    def test_trophy_detail_lists_earning_sessions(self, logs_dir, monkeypatch):
        # Force one badge earned by this session so the sessions list renders.
        d, fname = logs_dir
        import datetime
        from sessionlog import achievements
        state = {"century": {"count": 3, "tier": "silver",
                             "sessions": [(fname, datetime.datetime(2026, 6, 29))]}}
        monkeypatch.setattr(achievements, "evaluate", lambda rows: state)
        html = web_app.render_trophy(d, "century")
        _assert_well_formed(html)
        assert "Sessions" in html
        assert "/app/session/" in html                # tappable earning session
        assert "Earned" in html and "Silver" in html


class TestPagination:
    def test_as_page_defaults_and_clamps(self):
        assert web_app._as_page(None) == 1
        assert web_app._as_page("junk") == 1
        assert web_app._as_page("0") == 1
        assert web_app._as_page("3") == 3

    def test_page_slice_splits_and_clamps(self):
        items = list(range(45))                       # 3 pages of 20/20/5
        p1, page, total = web_app._page_slice(items, 1)
        assert page == 1 and total == 3 and p1 == items[:20]
        p3, page, total = web_app._page_slice(items, 3)
        assert page == 3 and p3 == items[40:]
        # too-large page clamps to the last page (never an empty list)
        p, page, total = web_app._page_slice(items, 99)
        assert page == 3 and p == items[40:]

    def test_page_slice_single_page(self):
        items = list(range(5))
        p, page, total = web_app._page_slice(items, 1)
        assert total == 1 and p == items

    def test_pager_hidden_for_single_page(self):
        assert web_app._pager("/app/sessions", 1, 1) == ""

    def test_pager_links_preserve_query(self):
        html = web_app._pager("/app/sessions?game=f1_25", 2, 3)
        assert "/app/sessions?game=f1_25&page=1" in html    # prev
        assert "/app/sessions?game=f1_25&page=3" in html    # next
        assert "PAGE 2 / 3" in html

    def test_pager_bare_path_uses_question_mark(self):
        html = web_app._pager("/app/favourites", 1, 2)
        assert "/app/favourites?page=2" in html             # next only
        assert 'mnav off' in html                           # prev disabled

    def test_sessions_paginates_over_many(self, logs_dir, monkeypatch):
        d, _ = logs_dir
        rows = [{"filename": f"s{i}.csv", "game": "f1_25",
                 "game_name": "F1 25", "date": None, "lap_count": 3}
                for i in range(25)]
        monkeypatch.setattr(web_app, "_load_rows", lambda _d: rows)
        html = web_app.render_sessions(d, page="1")
        _assert_well_formed(html)
        assert "PAGE 1 / 2" in html
        assert html.count("class=srow") == 20               # first page = 20 rows
        html2 = web_app.render_sessions(d, page="2")
        assert html2.count("class=srow") == 5               # remainder

    def test_trophy_detail_unknown_is_friendly(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_trophy(d, "no_such_badge")
        _assert_well_formed(html)
        assert "Unknown trophy" in html

    def test_browse_leaf_has_driver_profile(self, logs_dir):
        d, _ = logs_dir
        r = web_app._load_rows(d)[0]
        sel = {"g": r.get("game_name") or r.get("game"),
               "c": r.get("car_class_name") or r.get("car_class"),
               "t": r.get("track"), "s": r.get("session_type")}
        html = web_app.render_browse(d, sel)
        _assert_well_formed(html)
        assert "DRIVER PROFILE" in html
        assert "Personal best" in html

    def test_journal_renders(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_journal(d)
        _assert_well_formed(html)
        assert "Journal" in html

    def test_status_json(self, logs_dir):
        import json
        d, _ = logs_dir
        s = json.loads(web_app.render_status(d))
        assert s["count"] >= 1 and s["latest"].endswith(".csv")

    def test_detail_has_share(self, logs_dir):
        d, fname = logs_dir
        html = web_app.render_session(d, fname)
        # Share icon in the header opens the OS share sheet with the brief
        # embedded — no separate share screen (removed).
        assert "sharebtn" in html and "sharesrc" in html
        assert "navigator.share" in html
        assert "AI ANALYSIS GUIDANCE" in _share_probe(d, fname)   # canonical brief
        assert "/share" not in html


def _share_probe(d, fname):
    from core.session_summary import build_summary
    from sessionlog.parser import parse
    import os
    summary = build_summary(os.path.join(d, fname))
    with open(os.path.join(d, fname)) as f:
        session = parse(f.read(), fname)
    return web_app._share_text(summary, session, summary["fmt"])


class TestEditableDriver:
    def test_driver_has_form(self, logs_dir):
        d, _ = logs_dir
        html = web_app.render_driver(d)
        assert 'action="/app/driver/save"' in html
        assert 'name=name' in html                    # editable name field
        assert "swatches" in html                     # helmet colour pickers

    def test_avatar_uses_real_masks(self):
        html = web_app._avatar_html(
            {"avatar_kind": "helmet",
             "avatar_helmet": {"base": "red", "visor": "blue",
                               "accent": "white", "pattern": "twin"}})
        assert "/app/img/helmet.png" in html          # same PNG the Pi uses
        assert "helmet_visor.png" in html


class TestTracks:
    def test_tracks_list(self, tmp_path):
        import json
        (tmp_path / "f1_spa.json").write_text(json.dumps({
            "format_version": 1, "game": "f1_25", "track": "Spa",
            "left_edge": [[0, 0]], "sections": [{"turn": "1"}],
            "lines": {"formula1": {"racing_line": [[0, 0]]}}}))
        html = web_app.render_tracks(str(tmp_path))
        _assert_well_formed(html)
        assert "Spa" in html
        assert "/app/track/f1_spa.json/map" in html

    def test_track_viewer_bakes_data(self, tmp_path):
        import json
        (tmp_path / "f1_spa.json").write_text(json.dumps({
            "format_version": 1, "track": "Spa", "left_edge": [[0, 0]]}))
        html = web_app.render_track_viewer(str(tmp_path), "f1_spa.json")
        assert html is not None
        assert "SHFONIC.load" in html and "sfSave" in html

    def test_track_viewer_rejects_bad_name(self, tmp_path):
        assert web_app.render_track_viewer(str(tmp_path), "../etc/passwd") is None
        assert web_app.render_track_viewer(str(tmp_path), "missing.json") is None


class TestLineViewer:
    def test_returns_none_without_racing_line(self, logs_dir):
        # The sample session has no track map, so no line data.
        d, fname = logs_dir
        assert web_app.render_line_viewer(d, fname) is None

    def test_returns_none_for_missing_file(self, logs_dir):
        d, _ = logs_dir
        assert web_app.render_line_viewer(d, "session_20200101_0000_race.csv") is None


class TestDriverNotes:
    """The driver's own section on the session page: free-text reflection +
    the exclude-from-calculations switch, saved back to the Pi."""

    def _flag(self, logs_dir, *rows):
        d, fname = logs_dir
        path = os.path.join(d, fname)
        with open(path, "a", encoding="utf-8") as f:
            for row in rows:
                f.write(row + "\n")
        return d, fname

    def test_editor_renders_on_the_session_page(self, logs_dir):
        d, fname = logs_dir
        html = web_app.render_session(d, fname)
        _assert_well_formed(html)
        assert f'action="/app/session/{fname}/notes"' in html
        assert "name=notes" in html
        assert "name=excluded" in html

    def test_existing_note_and_flag_are_shown(self, logs_dir):
        d, fname = self._flag(
            logs_dir,
            'N,2026-08-24T18:22:10,"Testing a new wheel, wrong settings."',
            "X,excluded,1")
        html = web_app.render_session(d, fname)
        _assert_well_formed(html)
        assert "Testing a new wheel, wrong settings." in html
        assert "checked" in html
        assert "EXCLUDED FROM CALCULATIONS" in html

    def test_saved_banner_only_after_a_save(self, logs_dir):
        d, fname = logs_dir
        assert "savedbanner" not in web_app.render_session(d, fname)
        html = web_app.render_session(d, fname, saved=True)
        _assert_well_formed(html)
        assert "savedbanner" in html

    def test_excluded_session_is_marked_in_the_list(self, logs_dir):
        d, _ = self._flag(logs_dir, "X,excluded,1")
        html = web_app.render_sessions(d)
        _assert_well_formed(html)
        assert "EXCLUDED" in html
        assert "srow" in html                       # still listed


# ── Tracks, grouped by circuit ───────────────────────────────────────────────

class TestTrackGrouping:
    """Adopting a map for a second game makes two files for one circuit, on
    purpose — the layouts may differ. The list must not therefore show the
    same circuit twice distinguished only by a small grey tag."""

    def _tracks(self, tmp_path, *maps):
        import json
        for fname, game, track, classes in maps:
            (tmp_path / fname).write_text(json.dumps({
                "format_version": 1, "game": game, "track": track,
                "game_track_length_m": 4323.4, "pit_lane": [[0, 0]],
                "sections": [{"type": "corner", "name": "T1"}],
                "lines": {c: {"racing_line": [[0, 0]]} for c in classes},
            }))
        return str(tmp_path)

    def test_one_circuit_in_two_games_is_a_single_row(self, tmp_path):
        d = self._tracks(tmp_path,
                         ("f1-25_ring.json", "f1_25", "Ring", ["formula1"]),
                         ("f1-17_ring.json", "f1_17", "Ring", ["formula1_2017"]))
        html = web_app.render_tracks(d)
        _assert_well_formed(html)
        assert html.count(">Ring</div>") == 1
        assert "/app/tracks/Ring" in html          # through to the split
        assert "2 maps" in html

    def test_a_circuit_with_one_map_goes_straight_to_the_editor(self, tmp_path):
        """A sub-page listing one row is a tap that teaches nothing."""
        d = self._tracks(tmp_path,
                         ("f1-25_imola.json", "f1_25", "Imola", ["formula1"]))
        html = web_app.render_tracks(d)
        assert "/app/track/f1-25_imola.json/map" in html
        assert "/app/tracks/Imola" not in html

    def test_the_group_page_splits_by_game(self, tmp_path):
        d = self._tracks(tmp_path,
                         ("f1-25_ring.json", "f1_25", "Ring", ["formula1", "f2"]),
                         ("f1-17_ring.json", "f1_17", "Ring", ["formula1_2017"]))
        html = web_app.render_track_group(d, "Ring")
        _assert_well_formed(html)
        assert "/app/track/f1-25_ring.json/map" in html
        assert "/app/track/f1-17_ring.json/map" in html
        assert "F1 25" in html and "F1 2017" in html
        assert "/app/tracks" in html               # a way back

    def test_an_unknown_circuit_returns_nothing_to_render(self, tmp_path):
        d = self._tracks(tmp_path,
                         ("f1-25_ring.json", "f1_25", "Ring", ["formula1"]))
        assert web_app.render_track_group(d, "Nowhere") is None
        assert web_app.render_track_group(d, "") is None

    def test_circuits_with_awkward_names_round_trip(self, tmp_path):
        """Circuit names carry spaces, and 'Red Bull Ring' must survive being
        put in a URL and taken out again."""
        from urllib.parse import quote, unquote
        d = self._tracks(tmp_path,
                         ("a.json", "f1_25", "Red Bull Ring", ["formula1"]),
                         ("b.json", "f1_17", "Red Bull Ring", ["formula1_2017"]))
        html = web_app.render_tracks(d)
        assert "/app/tracks/" + quote("Red Bull Ring", safe="") in html
        assert web_app.render_track_group(
            d, unquote(quote("Red Bull Ring", safe=""))) is not None

    def test_an_unreadable_map_is_skipped(self, tmp_path):
        (tmp_path / "broken.json").write_text("{not json")
        d = self._tracks(tmp_path,
                         ("f1-25_ring.json", "f1_25", "Ring", ["formula1"]))
        html = web_app.render_tracks(d)
        _assert_well_formed(html)
        assert ">Ring</div>" in html

    def test_both_routers_know_the_group_route(self):
        """core/webapp_pwa.py mirrors the Pi's routing — a page added to one
        and not the other works over the LAN and 404s offline."""
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for mod in ("log_server.py", "webapp_pwa.py"):
            src = open(os.path.join(root, "src", "core", mod)).read()
            assert "/app/tracks/" in src, mod
            assert "render_track_group" in src, mod
