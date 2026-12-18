import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))

from mirror_track_map import mirror  # noqa: E402


def _map():
    return {
        "game": "fm", "track": "Road Atlanta (Club)",
        "left_edge": [[1.0, 0.0], [2.0, 5.0]],
        "right_edge": [[3.0, 0.0], [4.0, 5.0]],
        "pit_lane": [[5.0, 1.0]],
        "sf_line": {"pos": [6.0, 2.0], "heading": 0.5},
        "sectors": [{"index": 1, "pos": [7.0, 3.0], "lap_dist_m": 400}],
        "sections": [{"name": "T1", "start_m": 10, "end_m": 50}],
        "lines": {"gt3": {"racing_line": [[8.0, 4.0]], "racing_attempts": 2,
                          "gears": None, "notes": ""}},
    }


def test_mirror_negates_x_and_swaps_edges():
    m = mirror(_map())
    assert m["left_edge"] == [[-3.0, 0.0], [-4.0, 5.0]]
    assert m["right_edge"] == [[-1.0, 0.0], [-2.0, 5.0]]
    assert m["pit_lane"] == [[-5.0, 1.0]]
    assert m["sf_line"] == {"pos": [-6.0, 2.0], "heading": -0.5}
    assert m["sectors"][0]["pos"] == [-7.0, 3.0]
    assert m["lines"]["gt3"]["racing_line"] == [[-8.0, 4.0]]


def test_mirror_leaves_distances_alone_and_round_trips():
    original = _map()
    m = mirror(original)
    assert m["sections"] == original["sections"]
    assert m["sectors"][0]["lap_dist_m"] == 400
    assert mirror(m) == original
