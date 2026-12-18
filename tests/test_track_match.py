"""Tests for sessionlog.track_match — fitting a driven lap to a stored map.

Synthetic circuits so the thresholds are exercised exactly: a ring of known
radius, driven back with a known error. The real-session behaviour (an Imola
lap against the Imola map scoring ~0.7 m median, and against Hungaroring ~195 m)
is the sanity check that these numbers mean what they claim.
"""

import math

import pytest

from sessionlog import track_match


def _ring(radius=500.0, n=400, cx=0.0, cz=0.0):
    return [[cx + radius * math.cos(2 * math.pi * i / n),
             cz + radius * math.sin(2 * math.pi * i / n)] for i in range(n)]


def _map(line=None, length=3141.6, sections=None, **extra):
    m = {'game': 'f1_25', 'track': 'Ring', 'game_track_length_m': length,
         'lines': {'formula1': {'racing_line': line or _ring()}}}
    if sections is not None:
        m['sections'] = sections
    m.update(extra)
    return m


def _drive(radius=500.0, n=200, cx=0.0, cz=0.0):
    return _ring(radius, n, cx, cz)


# ── Verdicts ─────────────────────────────────────────────────────────────────

def test_the_same_layout_matches():
    r = track_match.compare(_drive(), _map(), 'formula1')
    assert r['verdict'] == 'match'
    assert r['median_m'] < 1.0
    assert r['on_track'] == 1.0


def test_a_different_line_on_the_same_layout_still_matches():
    # Driven 6 m wide of the recorded line the whole way round — a different
    # line through every corner, not a different circuit.
    r = track_match.compare(_drive(radius=506.0), _map(), 'formula1')
    assert r['verdict'] == 'match'
    assert 5.0 < r['median_m'] < 7.0


def test_a_wholly_different_circuit_is_a_mismatch():
    r = track_match.compare(_drive(radius=200.0), _map(), 'formula1')
    assert r['verdict'] == 'mismatch'
    assert r['median_m'] > track_match.ON_TRACK_M


def test_a_locally_changed_corner_reads_as_partial():
    """The case the feature exists for: same circuit, one corner moved. The
    lap sits on the line everywhere else, so a single percentage would read
    as a near-match and hide it."""
    driven = _drive()
    for i in range(40, 60):                      # ~10% of the lap pushed out
        x, z = driven[i]
        mag = math.hypot(x, z)
        driven[i] = [x / mag * 560.0, z / mag * 560.0]
    r = track_match.compare(driven, _map(), 'formula1')
    assert r['verdict'] == 'partial'
    assert r['median_m'] < 1.0                   # the rest of the lap is fine
    assert r['max_m'] > track_match.DIVERGED_M
    assert r['diverged']                          # and it says where


def test_a_translated_world_is_reported_as_a_frame_problem():
    """Identical shape, somewhere else entirely — the signature of a game that
    re-origins its world. Reported as its own verdict rather than as a
    mismatch, because the layouts may well agree once aligned."""
    r = track_match.compare(_drive(cx=8000.0, cz=-3000.0), _map(), 'formula1')
    assert r['verdict'] == 'different_frame'
    assert r['frame']['looks_translated'] is True
    assert r['frame']['shared'] is False
    assert r['frame']['extent_ratio'] < 0.01      # same size, so same circuit


def test_frame_extents_are_reported_for_both_sides():
    r = track_match.compare(_drive(), _map(), 'formula1')
    assert r['frame']['driven_extent_m'] == pytest.approx((1000.0, 1000.0), abs=2.0)
    assert r['frame']['map_extent_m'] == pytest.approx((1000.0, 1000.0), abs=2.0)
    assert r['frame']['shared'] is True


# ── Where it diverges ────────────────────────────────────────────────────────

def test_divergence_is_named_by_section():
    sections = [{'type': 'corner', 'name': 'Turn 1', 'start_m': 0.0, 'end_m': 400.0},
                {'type': 'corner', 'name': 'Turn 2', 'start_m': 700.0, 'end_m': 1100.0}]
    driven = _drive()
    for i in range(55, 65):                       # ~900 m round ⇒ Turn 2
        x, z = driven[i]
        mag = math.hypot(x, z)
        driven[i] = [x / mag * 580.0, z / mag * 580.0]
    r = track_match.compare(driven, _map(sections=sections), 'formula1')
    assert r['worst'][0]['label'] == 'Turn 2'
    assert r['worst'][0]['offset_m'] > track_match.DIVERGED_M


def test_no_sections_still_reports_raw_divergence():
    driven = _drive()
    for i in range(40, 60):
        x, z = driven[i]
        mag = math.hypot(x, z)
        driven[i] = [x / mag * 600.0, z / mag * 600.0]
    r = track_match.compare(driven, _map(), 'formula1')
    assert r['worst'] == []          # nothing to name them with
    assert len(r['diverged']) >= 10  # but it still says where, by distance


# ── Reference line selection ─────────────────────────────────────────────────

def test_a_class_without_a_line_borrows_one_to_measure_against():
    # The point of the feature: the class being adopted has no line yet.
    r = track_match.compare(_drive(), _map(), 'formula1_2017')
    assert r['verdict'] == 'match'


def test_edges_are_the_last_resort_when_no_class_has_a_line():
    m = {'game': 'f1_25', 'track': 'Ring', 'game_track_length_m': 3141.6,
         'lines': {}, 'left_edge': _ring(494.0), 'right_edge': _ring(506.0)}
    line = track_match.reference_line(m, 'formula1')
    assert len(line) == 400
    assert track_match.compare(_drive(), m, 'formula1')['verdict'] == 'match'


def test_a_map_with_no_geometry_at_all_returns_nothing():
    assert track_match.compare(_drive(), {'lines': {}}, 'formula1') is None


@pytest.mark.parametrize("path, tmap", [
    (None, _map()), ([], _map()), (_drive(), None), (_drive(), {}),
])
def test_missing_inputs_return_none(path, tmap):
    assert track_match.compare(path, tmap, 'formula1') is None


# ── The cockpit line ─────────────────────────────────────────────────────────

def test_summary_line_per_verdict():
    assert track_match.summary_line(None) == ''
    assert track_match.summary_line(
        track_match.compare(_drive(), _map(), 'formula1')).startswith('MATCH')
    assert track_match.summary_line(
        track_match.compare(_drive(radius=200.0), _map(), 'formula1')
    ).startswith('NOT THIS CIRCUIT')
    assert track_match.summary_line(
        track_match.compare(_drive(cx=8000.0), _map(), 'formula1')
    ).startswith('DIFFERENT COORDINATE FRAME')


def test_summary_line_for_a_partial_names_the_place():
    sections = [{'type': 'corner', 'name': 'Turn 2', 'start_m': 700.0,
                 'end_m': 1100.0}]
    driven = _drive()
    for i in range(55, 65):
        x, z = driven[i]
        mag = math.hypot(x, z)
        driven[i] = [x / mag * 580.0, z / mag * 580.0]
    text = track_match.summary_line(
        track_match.compare(driven, _map(sections=sections), 'formula1'))
    assert text.startswith('PARTIAL')
    assert 'Turn 2' in text


# ── Adoption ─────────────────────────────────────────────────────────────────

def _full_map():
    return _map(sections=[{'type': 'corner', 'name': 'Turn 1',
                           'start_m': 0.0, 'end_m': 400.0}],
                left_edge=_ring(494.0), right_edge=_ring(506.0),
                pit_lane=[[0.0, 0.0], [10.0, 0.0]],
                sf_line={'pos': [500.0, 0.0], 'heading': 1.57},
                sectors=[{'index': 1, 'pos': [0, 0], 'lap_dist_m': 1000.0}],
                orientation=75.0, created='2026-01-01T00:00:00Z',
                format_version=1)


def test_adoption_carries_the_shared_geometry():
    out = track_match.adopt(_full_map(), 'f1_17', 'formula1_2017')
    for key in ('left_edge', 'right_edge', 'pit_lane', 'sf_line', 'sectors',
                'sections', 'orientation', 'game_track_length_m'):
        assert key in out, key
    assert out['orientation'] == 75.0        # cosmetic rotation travels
    assert len(out['sections']) == 1
    assert out['created'] == '2026-01-01T00:00:00Z'


def test_adoption_belongs_to_the_new_game_and_only_the_driven_class():
    """A racing line belongs to a car class, and the adopting game has its
    own — carrying F1 25's class entries into an F1 2017 map would claim lines
    for classes that game does not have."""
    out = track_match.adopt(_full_map(), 'f1_17', 'formula1_2017')
    assert out['game'] == 'f1_17'
    assert out['track'] == 'Ring'
    assert list(out['lines']) == ['formula1_2017']


def test_the_seeded_line_is_marked_as_copied_not_driven():
    out = track_match.adopt(_full_map(), 'f1_17', 'formula1_2017')
    entry = out['lines']['formula1_2017']
    assert len(entry['racing_line']) == 400          # seeded from the source
    assert entry['racing_attempts'] == 0             # nobody drove it here
    assert entry['gears'] is None                    # never recorded live
    assert 're-drive' in entry['notes']


def test_adoption_records_where_it_came_from():
    out = track_match.adopt(_full_map(), 'f1_17', 'formula1_2017',
                            source_name='f1-25_ring.json')
    assert 'f1-25_ring.json' in out['notes']
    # An existing track note is kept, not replaced.
    src = dict(_full_map(), notes='Bumpy through the final sector.')
    out2 = track_match.adopt(src, 'f1_17', 'formula1_2017')
    assert 'Bumpy through the final sector.' in out2['notes']
    assert 'Adopted from' in out2['notes']


def test_an_adopted_map_is_found_by_find_map_for_the_new_game(tmp_path):
    """The whole point: after adoption the new game resolves its own map."""
    import json
    from sessionlog import trackmap
    out = track_match.adopt(_full_map(), 'f1_17', 'formula1_2017')
    (tmp_path / 'f1-17_ring.json').write_text(json.dumps(out))
    trackmap.set_tracks_dir(str(tmp_path))
    try:
        found = trackmap.find_map('f1_17', 'Ring')
        assert found is not None
        assert found['game'] == 'f1_17'
        assert trackmap.resolve_line(found, 'f1_17',
                                     'formula1_2017')['racing_line']
        # and it is NOT claimed by the game it was copied from
        assert trackmap.find_map('f1_25', 'Ring') is None
    finally:
        trackmap.set_tracks_dir(None)


def test_adopting_a_map_with_only_edges_still_seeds_a_line():
    m = {'game': 'f1_25', 'track': 'Ring', 'game_track_length_m': 3141.6,
         'lines': {}, 'left_edge': _ring(494.0), 'right_edge': _ring(506.0)}
    out = track_match.adopt(m, 'f1_17', 'formula1_2017')
    assert len(out['lines']['formula1_2017']['racing_line']) == 400


# ── Contract ─────────────────────────────────────────────────────────────────

def test_module_imports_nothing_the_pwa_bundle_forbids():
    """sessionlog is bundled whole into the offline PWA, which runs under
    Pyodide with no pygame, and must not reach into `core` (which imports it).

    Checked against the parsed imports rather than the source text, the way
    build_pwa's own guardrail does — prose about being pygame-free should not
    be able to fail a test about importing it.
    """
    import ast
    tree = ast.parse(open(track_match.__file__).read())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split('.')[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split('.')[0])
    assert 'pygame' not in imported
    assert 'core' not in imported
    assert imported <= {'math'}      # plus the relative `. import trackmap`
