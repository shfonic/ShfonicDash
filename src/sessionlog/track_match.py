"""
Track-map matching — does a lap driven *here* fit a circuit map recorded
somewhere else?

The question this answers: a driver who owns two titles with the same circuit
in both has already recorded it once, by driving it. Re-driving the edges, the
racing line and the pit lane for a second game is forty minutes of work for a
layout that may be identical. But it may not be — circuits get reprofiled, and
Melbourne alone went from 5303 m to 5276 m between the 2017 and current games.
So the driver needs to find out, and the cheapest way to find out is to drive
one lap and be told.

**No new recording mode is needed for that.** Every F1 session already stores
its raw driven path in world coordinates (the ``W`` row — see
docs/session-log-format.md), explicitly independent of whether a track map
exists. So a "try it out" lap is just a lap, and this module is the comparison.

What it measures
----------------
Each point of the driven path is projected onto the stored map's racing line
and the perpendicular distance taken. That distance mixes two things, and the
thresholds are chosen to separate them:

* **A different line** — the driver taking a corner wider than whoever
  recorded the map. Metres.
* **A different layout** — a corner that moved, a chicane added or removed.
  Tens of metres, and *localised*: a handful of neighbouring stations spike
  while the rest of the lap sits flat.

Hence a single percentage is the wrong headline and is deliberately not what
this returns. "87% match" cannot distinguish one changed chicane from a lap of
sloppy driving, and the two call for opposite decisions. The per-section
breakdown says *where*, which is the part a driver can act on.

Frames
------
All of this assumes both recordings share a world coordinate frame. Across car
classes and across sessions of one game they demonstrably do. **Across games it
was an open question, and for the F1 titles it is now measured and settled:**
an F1 2017 lap of the Red Bull Ring against the F1 25 map of it put the two
centroids 1.8 m apart with extents agreeing to 1.3 m on a 1.26 km-wide circuit.
Same world, same origin — so for that pair the offsets below mean exactly what
they say.

That is a measurement about two titles, not a law about all of them. A game
that re-origins or rotates its world would make every offset here meaningless,
so `compare()` keeps reporting what it can see of the frame (extents, centroid
separation) and says `different_frame` rather than quietly returning a
confident mismatch. Settling a new pair of games is one lap at a circuit they
share — drive it and read `frame` below.

Pure stdlib, no pygame, like the rest of `sessionlog`.
"""

import math

from . import trackmap

# Within this of the stored racing line, a driven point is on the same piece of
# road — wide enough to absorb a genuinely different line through a corner
# (the track itself is only ~12–15 m wide) without absorbing a moved corner.
ON_TRACK_M = 15.0

# Beyond this, the road itself is somewhere else. An F1 circuit is 12–15 m
# wide, so the furthest a car on the track can be from the racing line is
# around 7 m; 20 m is most of three track widths and cannot be reached by
# driving badly. Corroborated on real laps: an *unchanged* circuit (Red Bull
# Ring, F1 2017 lap vs the F1 25 map) peaked at 6.1 m, while a *reprofiled*
# one (Melbourne, where the Turn 9/10 chicane was deleted) peaked at 34.3 m.
# 30 m sat uncomfortably close to the latter — Melbourne was 96% on-line and
# would have passed as a match on that alone.
DIVERGED_M = 20.0

# Fraction of stations allowed past ON_TRACK_M before a lap stops counting as
# a clean match. A couple of stations can spike on a kerb or a bad projection
# at a hairpin; 5% of 200 stations is ten.
_MATCH_TOLERANCE = 0.05

# Two recordings of one circuit should span near-identical bounding boxes.
# Extents differing by more than this are not the same circuit at all.
_EXTENT_TOLERANCE = 0.15

# Centroids this far apart (relative to the circuit's own size) mean the two
# recordings are not in the same coordinate frame — the shapes may still be
# identical, but nothing here can compare them until they are aligned.
_CENTROID_TOLERANCE = 0.25


def _extent(points):
    xs = [p[0] for p in points]
    zs = [p[1] for p in points]
    return (max(xs) - min(xs), max(zs) - min(zs))


def _centroid(points):
    n = float(len(points))
    return (sum(p[0] for p in points) / n, sum(p[1] for p in points) / n)


def _point_to_segment(px, pz, ax, az, bx, bz):
    """Perpendicular distance from a point to a finite segment."""
    dx, dz = bx - ax, bz - az
    den = dx * dx + dz * dz
    if den <= 0.0:
        return math.hypot(px - ax, pz - az)
    t = ((px - ax) * dx + (pz - az) * dz) / den
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return math.hypot(px - (ax + t * dx), pz - (az + t * dz))


def _distance_to_line(point, line):
    """Shortest distance from `point` to a closed polyline.

    Brute force over the segments. The line is 400 points and a driven lap is
    200, so this is 80k segment tests per comparison — a few hundredths of a
    second, once per lap, which is nothing against the forty minutes of
    re-driving it exists to save.
    """
    px, pz = point[0], point[1]
    best = float('inf')
    n = len(line)
    for i in range(n):
        ax, az = line[i]
        bx, bz = line[(i + 1) % n]           # closed: last joins first
        d = _point_to_segment(px, pz, ax, az, bx, bz)
        if d < best:
            best = d
    return best


def _percentile(values, frac):
    if not values:
        return 0.0
    ordered = sorted(values)
    i = int(round(frac * (len(ordered) - 1)))
    return ordered[max(0, min(len(ordered) - 1, i))]


def reference_line(track_map, car_class=None):
    """The curve to measure against: the class's own racing line, else any
    class's, else the mid-line between the recorded edges.

    The edges are the last resort rather than the first because a map may have
    been recorded for a class this driver has never driven, and the racing line
    is always smooth — the edges are two independently driven passes and their
    midpoint wanders a little more.
    """
    entry = trackmap.resolve_line(track_map, (track_map or {}).get('game'),
                                  car_class) if car_class else {}
    line = entry.get('racing_line') if entry else None
    if not line:
        for e in ((track_map or {}).get('lines') or {}).values():
            if isinstance(e, dict) and e.get('racing_line'):
                line = e['racing_line']
                break
    if line:
        return [[p[0], p[1]] for p in line]
    left = (track_map or {}).get('left_edge') or []
    right = (track_map or {}).get('right_edge') or []
    if left and right and len(left) == len(right):
        return [[(l[0] + r[0]) / 2.0, (l[1] + r[1]) / 2.0]
                for l, r in zip(left, right)]
    return []


def compare(driven_path, track_map, car_class=None):
    """Score a driven lap against a stored track map.

    `driven_path` is ``[[x, z], …]`` world metres, evenly spaced around the lap
    — exactly what `lines.best_world_path()` returns from a session's ``W``
    rows. Returns None when either side is missing.

    The result:

    * ``verdict`` — ``match`` (same layout), ``partial`` (same circuit, part of
      it moved), ``mismatch`` (not this circuit) or ``different_frame`` (the
      two recordings do not share a coordinate system, so nothing else here
      means anything).
    * ``median_m`` / ``p95_m`` / ``max_m`` — how far the lap sat from the
      stored line.
    * ``on_track`` — fraction of stations within `ON_TRACK_M`. The percentage,
      for anyone who wants one.
    * ``worst`` — ``[{label, distance, offset_m}]`` per labelled section,
      furthest first. This is the part worth showing.
    * ``diverged`` — station distances (metres round the lap) past
      `DIVERGED_M`, so a renderer can mark them on the map.
    * ``frame`` — extents, centroid separation and whether the frames look
      shared. Read this first when comparing two different games.
    """
    if not driven_path or not track_map:
        return None
    line = reference_line(track_map, car_class)
    if not line:
        return None

    length = float(track_map.get('game_track_length_m') or 0.0)
    sections = track_map.get('sections') or []

    d_ext, l_ext = _extent(driven_path), _extent(line)
    d_cen, l_cen = _centroid(driven_path), _centroid(line)
    scale = max(l_ext[0], l_ext[1], 1.0)
    centroid_gap = math.hypot(d_cen[0] - l_cen[0], d_cen[1] - l_cen[1])
    extent_ratio = max(
        abs(d_ext[0] - l_ext[0]) / max(l_ext[0], 1.0),
        abs(d_ext[1] - l_ext[1]) / max(l_ext[1], 1.0),
    )
    frame = {
        'driven_extent_m': (round(d_ext[0], 1), round(d_ext[1], 1)),
        'map_extent_m': (round(l_ext[0], 1), round(l_ext[1], 1)),
        'extent_ratio': round(extent_ratio, 3),
        'centroid_gap_m': round(centroid_gap, 1),
        # Same size but sitting somewhere else ⇒ the shapes may well match once
        # aligned; this is the signature of a re-originned world, not of a
        # different circuit.
        'shared': (centroid_gap <= _CENTROID_TOLERANCE * scale
                   and extent_ratio <= _EXTENT_TOLERANCE),
        'looks_translated': (centroid_gap > _CENTROID_TOLERANCE * scale
                             and extent_ratio <= _EXTENT_TOLERANCE),
    }

    offsets = [_distance_to_line(p, line) for p in driven_path]
    n = len(offsets)
    median = _percentile(offsets, 0.5)
    p95 = _percentile(offsets, 0.95)
    worst_m = max(offsets)
    on_track = sum(1 for o in offsets if o <= ON_TRACK_M) / float(n)

    if not frame['shared']:
        verdict = 'different_frame' if frame['looks_translated'] else 'mismatch'
    elif median > ON_TRACK_M:
        verdict = 'mismatch'
    elif on_track >= 1.0 - _MATCH_TOLERANCE and worst_m <= DIVERGED_M:
        verdict = 'match'
    else:
        verdict = 'partial'

    # Where it diverges, by name where the map has labelled sections.
    per_section = {}
    diverged = []
    for i, off in enumerate(offsets):
        dist = i * length / n if length else float(i)
        if off > DIVERGED_M:
            diverged.append(round(dist, 1))
        if not sections or not length:
            continue
        sec = trackmap.locate_section(dist, sections, length)
        if sec is None:
            continue
        label = trackmap.section_label(sec)
        cur = per_section.get(label)
        if cur is None or off > cur['offset_m']:
            per_section[label] = {'label': label, 'distance': round(dist, 1),
                                  'offset_m': round(off, 2)}

    return {
        'verdict': verdict,
        'median_m': round(median, 2),
        'p95_m': round(p95, 2),
        'max_m': round(worst_m, 2),
        'on_track': round(on_track, 4),
        'stations': n,
        'worst': sorted(per_section.values(), key=lambda w: -w['offset_m']),
        'diverged': diverged,
        'frame': frame,
    }


def summary_line(result):
    """One line a cockpit screen can show, or '' for nothing to say."""
    if not result:
        return ''
    v = result['verdict']
    if v == 'different_frame':
        return ('DIFFERENT COORDINATE FRAME — centroids {:.0f} m apart, '
                'sizes agree'.format(result['frame']['centroid_gap_m']))
    if v == 'mismatch':
        return 'NOT THIS CIRCUIT — median {:.0f} m off'.format(result['median_m'])
    pct = int(round(result['on_track'] * 100))
    if v == 'match':
        return 'MATCH — {}% on the recorded line, worst {:.1f} m'.format(
            pct, result['max_m'])
    where = result['worst'][0]['label'] if result['worst'] else 'somewhere'
    return 'PARTIAL — {}% on line, diverges at {} ({:.0f} m)'.format(
        pct, where, result['max_m'])


# ── Adoption ─────────────────────────────────────────────────────────────────
#
# Geometry the two games share, and so travels with a copy. The racing *lines*
# do not: they are per car class, and the adopting game's classes are its own.
_SHARED_GEOMETRY = ('left_edge', 'right_edge', 'pit_lane', 'sf_line',
                    'sectors', 'sections', 'orientation',
                    'game_track_length_m', 'format_version')


def adopt(track_map, game, car_class, source_name='', now=None):
    """A copy of `track_map` belonging to `game`, seeded for `car_class`.

    The decision taken for this feature is to **copy per game** rather than
    share one map by reference: a self-contained file leaves `find_map` and the
    HTML map utility untouched, and lets one game's copy be re-driven later
    without disturbing the other's. The cost is that an improvement to the
    source map's `sections` does not reach the copy — hence `notes`, which
    records where this came from so the relationship is not lost.

    The circuit geometry travels; the `lines` do not, because a racing line
    belongs to a car class and the adopting game has its own. The new class is
    seeded with the source's line as a starting point — the same thing
    `trackmap._SHARED_LINE_CLASSES` does across classes within a game — with
    `gears` left null, because gears are never recorded live and must be filled
    in the map utility.

    Returns the new map as a dict. Writing it is the caller's business.
    """
    src_line = reference_line(track_map, car_class)
    out = {k: track_map[k] for k in _SHARED_GEOMETRY if k in track_map}
    out['game'] = game
    out['track'] = track_map.get('track', '')
    out['lines'] = {
        car_class: {
            'racing_line': [[p[0], p[1]] for p in src_line],
            # Zero attempts: this line was copied, not driven here. A re-drive
            # of the line for this class overwrites it and sets a real count.
            'racing_attempts': 0,
            'gears': None,
            'notes': 'line copied on adoption; re-drive to make it this '
                     'game\'s own',
        }
    }
    src = source_name or '{}/{}'.format(track_map.get('game', '?'),
                                        track_map.get('track', '?'))
    note = 'Adopted from {} — same layout, verified by driving a lap.'.format(src)
    existing = (track_map.get('notes') or '').strip()
    out['notes'] = (existing + '\n' + note).strip() if existing else note
    if track_map.get('created'):
        out['created'] = track_map['created']
    if now:
        out['updated'] = now
    return out
