"""Tests for the wheel FFB crib sheet (core.wheel_settings + the WHEEL pill).

The feature is one driver's wheel on one platform, so the shipped table is
personal-ish data — but the layering is not: a `git pull` replaces the
manufacturer's numbers and must never touch which games are on the wheel, the
values the driver has overridden, or the games they added themselves. That
separation is what these tests pin down.
"""

import json
import os

import pytest

from core import wheel_settings

_DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "src", "core", "wheel_rs50_xbox.json")


@pytest.fixture(autouse=True)
def no_disk_writes(monkeypatch):
    """set_slot()/set_favourite() persist; keep every test off the real
    config.json."""
    from core import config_store
    monkeypatch.setattr(config_store, "save", lambda cfg: None)


class TestShippedTable:
    def test_table_loads_and_covers_the_xbox_set(self):
        rows = wheel_settings.games({})
        assert len(rows) == 25
        names = {r["name"] for r in rows}
        assert "Assetto Corsa Competizione" in names
        assert "F1 25" in names

    def test_every_row_carries_every_field(self):
        keys = [k for k, _ in wheel_settings.fields()]
        assert keys == ["mode", "filter", "dampener", "tf_audio", "angle"]
        for row in wheel_settings.games({}):
            for key in keys:
                assert key in row, f'{row["name"]} is missing {key}'

    def test_f1_angle_is_the_corrected_value(self):
        """EA changed it and Logitech's page still lists 2700. The correction
        is deliberate, so it gets a test and a note rather than looking like a
        transcription slip to whoever next refreshes the table."""
        f1 = next(r for r in wheel_settings.games({}) if r["name"] == "F1 25")
        assert f1["angle"] == "360"
        with open(_DATA, encoding="utf-8") as f:
            raw = next(g for g in json.load(f)["games"] if g["name"] == "F1 25")
        assert "2700" in raw.get("note", ""), "the correction must explain itself"

    def test_provenance_is_recorded(self):
        m = wheel_settings.meta()
        assert m["platform"] == "Xbox"
        assert m["source"].startswith("https://")
        assert m["captured"]


class TestPersonalLayer:
    def test_a_new_game_is_added_and_marked_mine(self):
        cfg = {"wheel": {"games": [
            {"name": "GRID Autosport", "mode": "RS", "filter": "6",
             "dampener": "40", "tf_audio": "", "angle": "900"}]}}
        row = next(r for r in wheel_settings.games(cfg)
                   if r["name"] == "GRID Autosport")
        assert row["custom"] is True
        assert (row["filter"], row["angle"]) == ("6", "900")
        assert len(wheel_settings.games(cfg)) == 26

    def test_overriding_one_field_leaves_the_rest_alone(self):
        cfg = {"wheel": {"games": [
            {"name": "Assetto Corsa Competizione", "filter": "5"}]}}
        row = next(r for r in wheel_settings.games(cfg)
                   if r["name"] == "Assetto Corsa Competizione")
        assert row["filter"] == "5"          # mine
        assert row["dampener"] == "70"       # still the manufacturer's
        assert row["overridden"] is True
        assert row["custom"] is False

    def test_an_override_matching_the_published_value_is_not_flagged(self):
        cfg = {"wheel": {"games": [{"name": "F1 25", "angle": "360"}]}}
        row = next(r for r in wheel_settings.games(cfg) if r["name"] == "F1 25")
        assert row["overridden"] is False

    def test_a_malformed_personal_block_is_ignored_not_fatal(self):
        for bad in ({"wheel": "nonsense"}, {"wheel": {"games": ["x"]}},
                    {"wheel": {"slots": {"F1 25": "not a number"}}},
                    {"wheel": {"slots": {"F1 25": 9}}}):
            rows = wheel_settings.games(bad)
            assert len(rows) >= 25
            assert all(not r["slot"] for r in rows)


class TestSlots:
    def test_unassigned_games_sort_first(self):
        cfg = {"wheel": {"slots": {"F1 25": 1}}}
        rows = wheel_settings.games(cfg)
        assert rows[-1]["name"] == "F1 25"       # on the wheel — bottom
        assert rows[0]["slot"] == 0              # needs typing in — top

    def test_assigning_a_slot_evicts_its_previous_holder(self):
        """A slot holds one game — the same rule the wheel itself enforces.
        The picker names the occupant first, so this is a chosen replacement
        rather than the silent one the old tap-cycle performed."""
        cfg = {"wheel": {"slots": {"F1 25": 3}}}
        wheel_settings.set_slot(cfg, "Wreckfest", 3)
        assert wheel_settings.slots(cfg) == {"Wreckfest": 3}

    def test_filling_five_slots_disturbs_nothing(self):
        """The job the sheet exists for: recording a wheel that is ALREADY set
        up. Five games, five choices, five slots — no game may fall out on the
        way (which is exactly what the tap-cycle did in v0.114.0)."""
        cfg = {}
        names = ["F1 25", "Forza Horizon 6", "Assetto Corsa Competizione",
                 "Wreckfest", "EA Sports WRC"]
        for slot, name in enumerate(names, start=1):
            wheel_settings.set_slot(cfg, name, slot)
        assert wheel_settings.slots(cfg) == dict(zip(names, range(1, 6)))
        assert sum(1 for r in wheel_settings.games(cfg) if r["slot"]) == 5

    def test_clearing_a_slot(self):
        cfg = {"wheel": {"slots": {"F1 25": 2}}}
        wheel_settings.set_slot(cfg, "F1 25", 0)
        assert wheel_settings.slots(cfg) == {}

    def test_slots_survive_a_reference_refresh(self):
        """The personal layer lives in config, so replacing the shipped table
        (a git pull) can't touch it."""
        cfg = {"wheel": {"slots": {"F1 25": 1}}}
        empty_reference = {"fields": [], "games": []}
        assert wheel_settings.slots(cfg) == {"F1 25": 1}
        assert wheel_settings.games(cfg, reference=empty_reference) == []
        assert wheel_settings.slots(cfg) == {"F1 25": 1}


class TestFavourites:
    """The sheet is the manufacturer's whole list, so most of it is games the
    driver doesn't own — and a game you don't own never needs dialling in."""

    def test_starred_games_rise_above_the_rest(self):
        cfg = {"wheel": {"favourites": ["Wreckfest", "F1 25"]}}
        rows = wheel_settings.games(cfg)
        assert [r["name"] for r in rows[:2]] == ["F1 25", "Wreckfest"]
        assert all(r["favourite"] for r in rows[:2])
        assert not rows[2]["favourite"]

    def test_the_wheel_still_sorts_below_everything(self):
        """A slot means it is already set up, so it stays at the foot of the
        sheet whether or not the driver owns it — which they plainly do."""
        cfg = {"wheel": {"favourites": ["F1 25"], "slots": {"F1 25": 1}}}
        rows = wheel_settings.games(cfg)
        assert rows[-1]["name"] == "F1 25"
        assert rows[-1]["favourite"] is True     # the mark survives the move

    def test_no_favourites_leaves_the_old_order_untouched(self):
        plain = [r["name"] for r in wheel_settings.games({})]
        assert plain == sorted(plain, key=str.lower)

    def test_starring_and_unstarring_persists(self):
        cfg = {}
        wheel_settings.set_favourite(cfg, "Wreckfest", True)
        assert wheel_settings.favourites(cfg) == ["Wreckfest"]
        wheel_settings.set_favourite(cfg, "Wreckfest", True)
        assert wheel_settings.favourites(cfg) == ["Wreckfest"]   # no duplicate
        wheel_settings.set_favourite(cfg, "Wreckfest", False)
        assert wheel_settings.favourites(cfg) == []

    def test_starring_leaves_the_slots_alone(self):
        """Owning a game and having it on the wheel are separate facts."""
        cfg = {"wheel": {"slots": {"F1 25": 4}}}
        wheel_settings.set_favourite(cfg, "F1 25", True)
        assert wheel_settings.slots(cfg) == {"F1 25": 4}

    def test_a_game_the_driver_added_can_be_starred(self):
        cfg = {"wheel": {"favourites": ["GRID Autosport"],
                         "games": [{"name": "GRID Autosport", "mode": "RS"}]}}
        row = wheel_settings.games(cfg)[0]
        assert (row["name"], row["custom"], row["favourite"]) == \
            ("GRID Autosport", True, True)

    def test_a_malformed_favourites_list_is_ignored_not_fatal(self):
        for bad in ({"wheel": {"favourites": "F1 25"}},
                    {"wheel": {"favourites": ["", "   ", None]}},
                    {"wheel": {"favourites": ["Not A Game"]}}):
            rows = wheel_settings.games(bad)
            assert len(rows) >= 25
            assert not any(r["favourite"] for r in rows)


class TestSlotPicker:
    """Tapping a game opens a picker rather than cycling its slot: the slot
    number comes from the wheel, so the driver states it instead of stepping
    to it past everyone else's."""

    @pytest.fixture(autouse=True)
    def _pygame(self):
        import pygame
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        pygame.init()
        from dashboard.widgets import fonts
        fonts.clear_cache()
        yield
        pygame.quit()

    def _browser(self, cfg=None):
        import pygame
        from core.wheel_browser import WheelBrowser
        b = WheelBrowser(pygame.display.set_mode((800, 480)), cfg or {})
        b._load()
        return b

    def _row(self, b, name):
        return next(i for k, i in b._rows if k == "game" and i["name"] == name)

    def test_tapping_a_game_opens_the_picker_and_changes_nothing_yet(self):
        b = self._browser()
        before = dict(b._config)
        b._picker = self._row(b, "Wreckfest")
        assert b._config == before

    def test_every_slot_plus_remove_is_offered(self):
        b = self._browser()
        assert [s for s, _ in b._picker_rects()] == [1, 2, 3, 4, 5, 0]

    def test_choosing_a_slot_assigns_it_and_closes(self):
        b = self._browser()
        b._picker = self._row(b, "Wreckfest")
        slot3 = next(r for s, r in b._picker_rects() if s == 3)
        b._on_picker_tap(slot3.center)
        assert b._picker is None
        assert wheel_settings.slots(b._config) == {"Wreckfest": 3}

    def test_choosing_remove_takes_it_off_the_wheel(self):
        b = self._browser({"wheel": {"slots": {"Wreckfest": 2}}})
        b._picker = self._row(b, "Wreckfest")
        remove = next(r for s, r in b._picker_rects() if s == 0)
        b._on_picker_tap(remove.center)
        assert wheel_settings.slots(b._config) == {}

    def test_tapping_outside_dismisses_without_changing_anything(self):
        b = self._browser({"wheel": {"slots": {"Wreckfest": 2}}})
        b._picker = self._row(b, "Wreckfest")
        b._on_picker_tap((5, 5))
        assert b._picker is None
        assert wheel_settings.slots(b._config) == {"Wreckfest": 2}

    def test_starring_from_the_picker_keeps_it_open(self):
        """Star it, then say which slot it is in — one visit, two facts."""
        b = self._browser()
        b._picker = self._row(b, "Wreckfest")
        b._on_picker_tap(b._fav_rect().center)
        assert wheel_settings.favourites(b._config) == ["Wreckfest"]
        assert b._picker is not None and b._picker["favourite"] is True

    def test_unstarring_from_the_picker(self):
        b = self._browser({"wheel": {"favourites": ["Wreckfest"]}})
        b._picker = self._row(b, "Wreckfest")
        b._on_picker_tap(b._fav_rect().center)
        assert wheel_settings.favourites(b._config) == []
        assert b._picker["favourite"] is False

    def test_the_star_toggle_never_overlaps_a_slot_choice(self):
        b = self._browser()
        b._picker = self._row(b, "Wreckfest")
        fav = b._fav_rect()
        assert all(not fav.colliderect(r) for _, r in b._picker_rects())
        assert b._picker_panel().contains(fav)

    def test_sections_split_my_games_from_the_rest(self):
        b = self._browser({"wheel": {"favourites": ["Wreckfest"],
                                     "slots": {"F1 25": 1}}})
        heads = [i for k, i in b._rows if k == "section"]
        assert heads[0].startswith("MY GAMES")
        assert heads[1] == "EVERY OTHER GAME"
        assert heads[2].startswith("ON THE WHEEL")
        first = next(i for k, i in b._rows if k == "game")
        assert first["name"] == "Wreckfest"

    def test_without_favourites_the_old_two_sections_stand(self):
        b = self._browser({"wheel": {"slots": {"F1 25": 1}}})
        heads = [i for k, i in b._rows if k == "section"]
        assert heads[0] == "SET UP BY HAND"
        assert heads[1].startswith("ON THE WHEEL")

    def test_tapping_the_panel_but_no_slot_keeps_it_open(self):
        """A miss inside the modal must not cancel the choice — the panel is
        the one place a stray tap is likeliest."""
        b = self._browser()
        b._picker = self._row(b, "Wreckfest")
        b._on_picker_tap(b._picker_panel().topleft)
        assert b._picker is not None


class TestMenuPill:
    """The pill is opt-in: nothing about it may show for anyone else."""

    @pytest.fixture(autouse=True)
    def _pygame(self):
        import pygame
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        pygame.init()
        from dashboard.widgets import fonts
        fonts.clear_cache()
        yield
        pygame.quit()

    def _menu(self, config):
        import pygame
        from core.game_menu import GameMenu
        return GameMenu(pygame.display.set_mode((800, 480)), config)

    def test_hidden_by_default(self):
        menu = self._menu({})
        assert menu._wheel_enabled is False
        assert menu._wheel_rect().width == 0
        assert "_wheel" not in menu._pill_keys()

    def test_shown_when_switched_on(self):
        menu = self._menu({"show_wheel_settings": True})
        assert menu._wheel_rect().width > 0
        assert "_wheel" in menu._pill_keys()

    def test_the_row_stays_centred_with_the_extra_pill(self):
        off = self._menu({})
        on = self._menu({"show_wheel_settings": True})
        off_row = [off._pill_row_rect(k) for k in off._pill_keys()]
        on_row = [on._pill_row_rect(k) for k in on._pill_keys()]
        for row in (off_row, on_row):
            assert abs((row[0].left + row[-1].right) // 2 - 400) <= 1
        assert len({r.left for r in on_row}) == len(on_row)   # no overlap


class TestCompanionPage:
    """The phone mirror of the sheet — read-only, and behind the same flag."""

    def _render(self, monkeypatch, config):
        from core import config_store, web_app
        monkeypatch.setattr(config_store, "load", lambda: config)
        return web_app

    def test_hidden_when_the_flag_is_off(self, monkeypatch):
        web_app = self._render(monkeypatch, {})
        assert web_app._wheel_tile() == ""
        html = web_app.render_wheel()
        assert "switched off" in html
        assert "Wreckfest" not in html

    def test_page_lists_the_sheet_when_on(self, monkeypatch):
        web_app = self._render(monkeypatch, {
            "show_wheel_settings": True,
            "wheel": {"slots": {"F1 25": 2},
                      "games": [{"name": "GRID Autosport", "mode": "RS"}]}})
        html = web_app.render_wheel()
        assert "/app/wheel" in web_app._wheel_tile()
        assert "On the wheel" in html and "Set up by hand" in html
        assert "F1 25" in html and "GRID Autosport" in html
        assert "MINE" in html                       # the driver's own game
        assert ">360<" in html                      # the corrected F1 angle

    def test_page_groups_the_drivers_own_games(self, monkeypatch):
        web_app = self._render(monkeypatch, {
            "show_wheel_settings": True,
            "wheel": {"favourites": ["Wreckfest"], "slots": {"F1 25": 2}}})
        html = web_app.render_wheel()
        assert "My games" in html and "Every other game" in html
        assert "&#9733;" in html                    # the star, on Wreckfest
        assert html.index("My games") < html.index("Every other game")

    def test_page_is_well_formed_html(self, monkeypatch):
        from tests.test_web_app import _assert_well_formed
        web_app = self._render(monkeypatch, {"show_wheel_settings": True})
        _assert_well_formed(web_app.render_wheel())

    def test_both_hosts_route_it(self):
        """The Pi server and the offline PWA render the same pages; a tile that
        only one of them routes is a dead end on the other."""
        import os as _os
        root = _os.path.join(_os.path.dirname(_os.path.dirname(
            _os.path.abspath(__file__))), "src", "core")
        for name in ("log_server.py", "webapp_pwa.py"):
            with open(_os.path.join(root, name), encoding="utf-8") as f:
                assert '"/app/wheel"' in f.read(), f"{name} does not route /app/wheel"


class TestOfflineSync:
    """The offline PWA has its own config on the device, so the sheet can only
    appear there if the driver's half is synced across. Only that half: the
    manufacturer's table is bundled with the app, and a second copy over the
    wire is just something to disagree with."""

    def test_endpoint_carries_the_personal_layer_only(self, monkeypatch):
        import json as _json
        import tempfile
        import urllib.error
        import urllib.request
        from core import config_store
        from core.log_server import LogServer

        monkeypatch.setattr(config_store, "load", lambda: {
            "show_wheel_settings": True,
            "wheel": {"slots": {"F1 25": 1}, "favourites": ["F1 25"],
                      "games": [{"name": "GRID Autosport"}]}})
        token = "WHEELTOKEN"
        ls = LogServer()
        ls.set_token(token)
        ls.start(tempfile.mkdtemp(), port=0)
        base = f"http://127.0.0.1:{ls._server.server_address[1]}/wheel.json"
        try:
            with pytest.raises(urllib.error.HTTPError) as bad:
                urllib.request.urlopen(base, timeout=5)
            assert bad.value.code == 401          # Bearer-only, like the rest

            req = urllib.request.Request(base)
            req.add_header("Authorization", "Bearer " + token)
            with urllib.request.urlopen(req, timeout=5) as resp:
                payload = _json.load(resp)
        finally:
            ls.stop()

        assert payload["enabled"] is True
        assert payload["slots"] == {"F1 25": 1}
        assert payload["favourites"] == ["F1 25"]
        assert payload["wheel"]["favourites"] == ["F1 25"]   # what the PWA stores
        assert [g["name"] for g in payload["wheel"]["games"]] == ["GRID Autosport"]
        assert "games" not in payload            # the shipped table stays bundled

    def test_the_pwa_bundle_carries_the_module_and_its_table(self):
        """render_wheel runs under Pyodide from the bundle alone — if either
        piece is missing the offline sheet is an exception, not a page."""
        import build_pwa
        assert "wheel_settings.py" in build_pwa.CORE_MODULES
        assert "wheel_rs50_xbox.json" in build_pwa.CORE_ASSETS

    def test_the_offline_app_pulls_it_on_sync(self):
        """The endpoint is only half the path — app.js has to fetch it."""
        import os as _os
        root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
        with open(_os.path.join(root, "pwa", "app.js"), encoding="utf-8") as f:
            js = f.read()
        assert "/wheel.json" in js
        assert "show_wheel_settings" in js
