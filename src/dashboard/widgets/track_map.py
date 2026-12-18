"""Live track-map widgets — the circuit on the dashboard while you drive.

Two forms over one projection:

* ``TrackMapWidget`` — the whole lap, north-up and fixed, with the car as a
  moving dot. A race-overview panel: where am I on the circuit.
* ``MiniMapWidget`` — a zoomed slice around the car, rotated so the car always
  points up. A driving aid: what shape is the next corner.

Both read the recorded track JSON through the shared, toolkit-free
`sessionlog.trackmap` — the same maps the track recorder writes and the
history browser, web companion and HTML viewers draw. Nothing here duplicates
that geometry: `crop_geometry` slices the zoomed window, `rotate_xz` applies
the map's cosmetic display orientation, and this module is only the pygame
side, exactly as `core/track_thumb.py` is for the corner thumbnails.

The world→screen convention matches every other map view in the project
(`track_thumb._fit`, `track_viewer.html`): z inverted so north is up, x
negated, aspect preserved. World +z is therefore screen-up, which is what lets
the mini-map rotate in *world* space and stay consistent with the full map.

Position comes from `pos_x`/`pos_z`/`heading`/`pos_valid`, so these light up
for any source that fills the Motion packet — F1 25/26 and the mock today.
"""
import math
import os

import pygame

from .base import Widget
from .fonts import load_ui
from . import design_system as DS

from sessionlog import trackmap

# tracks/ sits beside src/ at the repo root: widgets → dashboard → src → repo.
_TRACKS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), '..', '..', '..', 'tracks'))

# (game, track) → parsed map or None. Negative results are cached too: without
# that, a track with no recorded map re-scans the whole directory every frame.
_map_cache: dict = {}


def load_map(game: str, track: str):
    """The track map for `game`/`track`, or None. Cached, including misses."""
    key = (game or '', track or '')
    if key not in _map_cache:
        trackmap.set_tracks_dir(_TRACKS_DIR)
        try:
            _map_cache[key] = trackmap.find_map(game, track)
        except Exception:
            _map_cache[key] = None
    return _map_cache[key]


def clear_cache() -> None:
    """Drop cached maps — for tests, and after a map is re-recorded."""
    _map_cache.clear()


def fit(rect: pygame.Rect, bounds: tuple) -> tuple:
    """Projection parameters fitting world `bounds` into `rect`.

    Returns ``(scale, off_x, off_y, maxx, maxz)`` for `project`. Kept as plain
    numbers rather than a closure so the caller can cache them across frames.
    """
    minx, minz, maxx, maxz = bounds
    span_x = max(maxx - minx, 1.0)
    span_z = max(maxz - minz, 1.0)
    scale = min(rect.width / span_x, rect.height / span_z)
    off_x = rect.x + (rect.width - span_x * scale) / 2.0
    off_y = rect.y + (rect.height - span_z * scale) / 2.0
    return (scale, off_x, off_y, maxx, maxz)


def project(params: tuple, x: float, z: float) -> tuple:
    """World (x, z) → integer screen point under `fit` parameters."""
    scale, off_x, off_y, maxx, maxz = params
    return (int(off_x + (maxx - x) * scale),
            int(off_y + (maxz - z) * scale))


def bounds_of(*point_lists) -> tuple | None:
    """Bounding box (minx, minz, maxx, maxz) over any number of polylines."""
    xs, zs = [], []
    for points in point_lists:
        for p in points or ():
            xs.append(p[0])
            zs.append(p[1])
    if not xs:
        return None
    return (min(xs), min(zs), max(xs), max(zs))


def heading_to_north(hx: float, hz: float) -> float:
    """Degrees to rotate the world by so the vector (hx, hz) points to +z.

    +z projects to screen-up, so rotating a scene by this angle puts the car's
    direction of travel at the top of the widget.
    """
    return math.degrees(math.atan2(hx, hz))


def _translate(points, ox: float, oz: float) -> list:
    return [[p[0] - ox, p[1] - oz] for p in points]


class _MapWidget(Widget):
    """Shared loading, caching and empty-state for the two map views."""

    def __init__(self, x: int, y: int, width: int, height: int):
        super().__init__(x, y, width, height)
        self._game = ''
        self._track = ''
        self._car_class = ''
        self._map = None
        self._orientation = 0.0
        self._pos = (0.0, 0.0)
        self._heading = 0.0
        self._valid = False
        self._lap_distance = 0.0
        self._font = load_ui(max(9, int(height * 0.11)))

    def update(self, telemetry) -> None:
        game = getattr(telemetry, 'game', '') or ''
        track = getattr(telemetry, 'track', '') or ''
        car_class = getattr(telemetry, 'car_class', '') or ''
        if (game, track, car_class) != (self._game, self._track, self._car_class):
            self._game, self._track, self._car_class = game, track, car_class
            self._map = load_map(game, track)
            self._orientation = trackmap.orientation_deg(self._map)
            self._on_map_changed()

        self._pos = (float(getattr(telemetry, 'pos_x', 0.0)),
                     float(getattr(telemetry, 'pos_z', 0.0)))
        self._heading = float(getattr(telemetry, 'heading', 0.0))
        self._valid = bool(getattr(telemetry, 'pos_valid', False))
        self._lap_distance = float(getattr(telemetry, 'lap_distance', 0.0))

    def _on_map_changed(self) -> None:
        """Rebuild anything derived from the map. Overridden per view."""

    def _draw_empty(self, surface: pygame.Surface, message: str) -> None:
        txt = self._font.render(message, True, DS.TEXT4)
        surface.blit(txt, txt.get_rect(center=(self.x + self.width // 2,
                                               self.y + self.height // 2)))

    def _rotated(self, points) -> list:
        """Apply the map's cosmetic display rotation."""
        return trackmap.rotate_xz(points, self._orientation)


class TrackMapWidget(_MapWidget):
    """
    The full circuit, north-up, with the car as a moving dot.

    The circuit outline is projected to screen coordinates **once**, when the
    track changes — re-projecting 800 edge points every frame would cost more
    than the rest of the dashboard put together on a Pi 3. Only the car dot
    moves per frame.

    Options:
        show_line   draw the class's recorded racing line (default true).
        show_edges  draw the track edges (default true).
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 show_line: bool = True, show_edges: bool = True):
        self._show_line = bool(show_line)
        self._show_edges = bool(show_edges)
        self._left: list = []
        self._right: list = []
        self._line: list = []
        self._sf: tuple | None = None
        self._fit: tuple | None = None
        super().__init__(x, y, width, height)

    def _on_map_changed(self) -> None:
        self._left = self._right = self._line = []
        self._sf = None
        self._fit = None
        if not self._map:
            return

        left = self._rotated(self._map.get('left_edge') or [])
        right = self._rotated(self._map.get('right_edge') or [])
        entry = trackmap.resolve_line(self._map, self._game, self._car_class)
        line = self._rotated(entry.get('racing_line') or [])

        bounds = bounds_of(left, right, line)
        if bounds is None:
            return

        inner = pygame.Rect(self.x, self.y, self.width, self.height).inflate(-14, -14)
        self._fit = fit(inner, bounds)
        self._left = [project(self._fit, *p) for p in left]
        self._right = [project(self._fit, *p) for p in right]
        self._line = [project(self._fit, *p) for p in line]

        sf = (self._map.get('sf_line') or {}).get('pos')
        if sf and len(sf) >= 2:
            self._sf = project(self._fit, *self._rotated([sf])[0])

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        if self._fit is None:
            self._draw_empty(surface, 'NO TRACK MAP')
            surface.set_clip(None)
            return

        if self._show_edges:
            for edge in (self._left, self._right):
                if len(edge) >= 2:
                    pygame.draw.lines(surface, DS.BORDER2, True, edge, 1)
        if self._show_line and len(self._line) >= 2:
            pygame.draw.lines(surface, DS.TEXT4, True, self._line, 1)

        if self._sf:
            pygame.draw.circle(surface, DS.TEXT3, self._sf, 3)

        if self._valid:
            px, pz = self._rotated([list(self._pos)])[0]
            point = project(self._fit, px, pz)
            pygame.draw.circle(surface, DS.AMBER, point, 5)
            pygame.draw.circle(surface, DS.INK, point, 5, 1)

        surface.set_clip(None)


class MiniMapWidget(_MapWidget):
    """
    A zoomed slice of track around the car, rotated so the car points up.

    Unlike the full map this is rebuilt every frame — the window moves with the
    car — but it is only ~100 points, and `crop_geometry` does the slicing.
    The rotation happens in world space (see `heading_to_north`), so the map's
    cosmetic orientation cancels out and the view is identical whatever the
    stored orientation.

    Options:
        range_m      metres of track visible from the car to the top edge.
        car_offset   where the car sits vertically, 0 = top, 1 = bottom.
        road         fill the track surface between the edges, so the shape
                     of the corner reads at a glance rather than as two
                     hairlines (the tile boards' frameless black ground).
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 range_m: float = 150.0, car_offset: float = 0.72,
                 road: bool = False):
        super().__init__(x, y, width, height)
        self.road = bool(road)
        self.range_m = float(range_m)
        self.car_offset = max(0.1, min(0.9, float(car_offset)))

    def draw(self, surface: pygame.Surface) -> None:
        self._clip(surface)
        self._draw_bg(surface)

        geom = None
        if self._map:
            try:
                geom = trackmap.crop_geometry(self._map, self._lap_distance,
                                              self.range_m)
            except Exception:
                geom = None

        if not geom:
            self._draw_empty(surface,
                             'NO TRACK MAP' if not self._map else 'NO POSITION')
            surface.set_clip(None)
            return

        # Rotate about the car so its direction of travel points to +z (up).
        # Prefer the car's own heading; fall back to the track tangent when the
        # source gives no position, which keeps the view stable rather than
        # snapping to north.
        if self._valid:
            hx, hz = math.sin(self._heading), math.cos(self._heading)
            hx, hz = self._rotated([[hx, hz]])[0]
        else:
            hx, hz = geom['heading']
        deg = heading_to_north(hx, hz)

        mx, mz = geom['marker']
        scale = (self.height - 12) / max(1.0, self.range_m)
        cx = self.x + self.width / 2.0
        cy = self.y + self.height * self.car_offset

        def to_screen(points):
            local = trackmap.rotate_xz(_translate(points, mx, mz), deg)
            # World +z is screen-up and +x is screen-left, matching `project`.
            return [(int(cx - p[0] * scale), int(cy - p[1] * scale))
                    for p in local]

        left, right = geom['left'], geom['right']
        if self.road and len(left) >= 2 and len(right) >= 2:
            surface_pts = to_screen(left) + to_screen(right)[::-1]
            pygame.draw.polygon(surface, DS.BORDER2, surface_pts)
        edge_colour = DS.TEXT3 if self.road else DS.BORDER2
        for edge in (left, right):
            if len(edge) >= 2:
                pygame.draw.lines(surface, edge_colour, False, to_screen(edge), 2)

        car = (int(cx), int(cy))
        pygame.draw.polygon(surface, DS.AMBER,
                            [(car[0], car[1] - 8),
                             (car[0] - 5, car[1] + 6),
                             (car[0] + 5, car[1] + 6)])

        surface.set_clip(None)
