"""Track-map widget projection — the pure world→screen maths.

The convention must match every other map view in the project (the corner
thumbnails, the web companion minimaps, the HTML viewers): north up, x
negated, aspect preserved. A silent flip here would mirror the circuit.
"""
import math

import pygame
import pytest

from dashboard.widgets import track_map as TM


@pytest.fixture(autouse=True)
def _pygame():
    pygame.init()
    yield
    pygame.quit()


def _square():
    return (0.0, 0.0, 100.0, 100.0)


def test_north_is_up():
    """Larger z must project higher on screen (smaller y)."""
    params = TM.fit(pygame.Rect(0, 0, 100, 100), _square())
    _, low_y = TM.project(params, 50.0, 10.0)
    _, high_y = TM.project(params, 50.0, 90.0)
    assert high_y < low_y


def test_x_is_negated():
    """Matches track_thumb._fit and track_viewer.html — larger world x is
    further LEFT on screen."""
    params = TM.fit(pygame.Rect(0, 0, 100, 100), _square())
    left_x, _ = TM.project(params, 90.0, 50.0)
    right_x, _ = TM.project(params, 10.0, 50.0)
    assert left_x < right_x


def test_fit_preserves_aspect_and_centres():
    """A square circuit in a wide rect keeps its shape and is centred."""
    params = TM.fit(pygame.Rect(0, 0, 200, 100), _square())
    x0, y0 = TM.project(params, 0.0, 0.0)
    x1, y1 = TM.project(params, 100.0, 100.0)
    assert abs(abs(x1 - x0) - abs(y1 - y0)) <= 1        # still square
    assert abs((x0 + x1) / 2 - 100) <= 1                # centred horizontally


def test_fit_survives_a_degenerate_bounds_box():
    params = TM.fit(pygame.Rect(0, 0, 100, 100), (5.0, 5.0, 5.0, 5.0))
    assert TM.project(params, 5.0, 5.0)                 # no ZeroDivisionError


def test_bounds_of_spans_every_polyline():
    assert TM.bounds_of([[0, 0], [10, 5]], [[-3, 2], [4, 20]]) == (-3, 0, 10, 20)


def test_bounds_of_is_none_when_empty():
    assert TM.bounds_of([], None) is None


def test_heading_to_north_turns_travel_upwards():
    """Rotating the world by the returned angle must put the heading on +z,
    which the projection then draws as screen-up."""
    for hx, hz in ((1.0, 0.0), (0.0, -1.0), (-0.6, 0.8), (0.0, 1.0)):
        deg = TM.heading_to_north(hx, hz)
        rx, rz = _rotate(hx, hz, deg)
        assert abs(rx) < 1e-9
        assert rz > 0


def _rotate(x, z, deg):
    """Same transform as sessionlog.trackmap.rotate_xz, for one point."""
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    return (x * c - z * s, x * s + z * c)


def test_map_lookup_caches_misses():
    """A track with no recorded map must not re-scan the directory every
    frame — the negative result is cached too."""
    TM.clear_cache()
    calls = []
    real = TM.trackmap.find_map

    def counting(game, track):
        calls.append((game, track))
        return real(game, track)

    TM.trackmap.find_map = counting
    try:
        assert TM.load_map('nosuchgame', 'Nowhere') is None
        assert TM.load_map('nosuchgame', 'Nowhere') is None
        assert len(calls) == 1
    finally:
        TM.trackmap.find_map = real
        TM.clear_cache()


def test_widgets_render_without_a_map():
    """No recorded map is the normal case for most games — both views must
    draw an empty state rather than raising."""
    TM.clear_cache()
    surface = pygame.Surface((400, 300))

    class _Telemetry:
        game = 'nosuchgame'
        track = 'Nowhere'
        car_class = 'gt3'
        pos_x = pos_z = heading = lap_distance = 0.0
        pos_valid = False

    for widget in (TM.TrackMapWidget(0, 0, 400, 300),
                   TM.MiniMapWidget(0, 0, 200, 300)):
        widget.update(_Telemetry())
        widget.draw(surface)
    TM.clear_cache()
