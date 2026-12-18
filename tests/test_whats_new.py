"""What's new: when the card shows, and that it draws."""
import json

import pytest

from core import whats_new as W

_E = [{"version": "0.170.0", "items": [{"head": "C", "text": "c"}]},
      {"version": "0.165.0", "items": [{"head": "A", "text": "a"},
                                       {"head": "B", "text": "b"}],
       "action": "dashboards"},
      {"version": "0.150.0", "items": [{"head": "Old", "text": "o"}]}]


def test_a_fresh_install_sees_nothing():
    assert W.pending({}, "0.165.0", has_history=False, entries=_E) == []


def test_a_driver_updating_into_the_feature_sees_the_latest_notes():
    got = W.pending({}, "0.165.0", has_history=True, entries=_E)
    assert [e["version"] for e in got] == ["0.165.0"]


def test_only_unseen_notes_up_to_this_version_show_newest_first():
    got = W.pending({W.SEEN_KEY: "0.140.0"}, "0.165.0", True, entries=_E)
    assert [e["version"] for e in got] == ["0.165.0", "0.150.0"]
    assert W.pending({W.SEEN_KEY: "0.165.0"}, "0.165.0", True, entries=_E) == []
    # Notes written for a later version never show early.
    assert "0.170.0" not in [e["version"] for e in
                             W.pending({W.SEEN_KEY: "0.1.0"}, "0.165.0", True, entries=_E)]


def test_versions_compare_as_numbers_not_text():
    got = W.pending({W.SEEN_KEY: "0.99.0"}, "0.165.0", True, entries=_E)
    assert [e["version"] for e in got] == ["0.165.0", "0.150.0"]


def test_items_are_capped_newest_first():
    many = [{"version": "1.0.0", "items": [{"head": str(i)} for i in range(9)]}]
    assert [i["head"] for i in W.items(many)] == ["0", "1", "2", "3"]


def test_mark_seen_records_the_version():
    cfg = {}
    W.mark_seen(cfg, "0.165.0", save=False)
    assert cfg[W.SEEN_KEY] == "0.165.0"


def test_the_shipped_notes_parse_and_have_something_to_say():
    entries = W.load()
    assert entries, "whats_new.json is empty or unreadable"
    for e in entries:
        assert W._vt(e["version"]) and e["items"], e
        for it in e["items"]:
            assert it["head"] and it["text"], it


def test_a_broken_notes_file_is_no_notes(tmp_path):
    p = tmp_path / "w.json"
    p.write_text("{not json")
    assert W.load(str(p)) == []


def test_the_card_draws(tmp_path):
    import pygame
    from dashboard.widgets import fonts
    pygame.init()
    fonts.clear_cache()
    try:
        screen = pygame.display.set_mode((800, 480))
        entries = W.load()
        W._draw(screen, entries, entries[0].get("preview"),
                W._buttons(entries[0].get("action")), None,
                entries[0].get("action"))
        assert set(W._buttons("dashboards")) == {"ok", "action"}
        assert set(W._buttons(None)) == {"ok"}
    finally:
        pygame.quit()
        fonts.clear_cache()
