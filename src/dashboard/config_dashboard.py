"""
Config-driven dashboard.

Reads a JSON file that lists which widgets to show and where, then
delegates update/render to those widgets.  No Python code needs to change
to create a new dashboard layout — just write a new JSON file.

JSON schema
-----------
.. code-block:: json

    {
        "name": "My Dashboard",
        "skin": "bosch",
        "background": [14, 18, 16],
        "widgets": [
            {
                "type":   "GearWidget",
                "x":      8,
                "y":      64,
                "width":  190,
                "height": 220
            },
            {
                "type":   "SpeedWidget",
                "x":      206,
                "y":      64,
                "width":  180,
                "height": 150,
                "unit":   "mph"
            }
        ]
    }

Reserved keys inside each widget object:
    ``type``, ``x``, ``y``, ``width``, ``height``

Any additional keys are forwarded as keyword arguments to the widget
constructor, so widget-specific options (e.g. ``unit``, ``count``) live
naturally in the config.

Top-level keys:
    ``name``        display name.
    ``skin``        optional id from ``dashboard.widgets.skins`` — the car's
                    visual identity (palette, typography, panel shape). A
                    skinned dashboard renders in that skin rather than the
                    driver's global theme; omit it to follow the theme.
    ``background``  optional explicit page fill, overriding the skin/theme.
    ``groups``      optional ``[{x, y, width, height, cut?, radius?}, …]`` soft
                    containers drawn *behind* the widgets. Use these instead of
                    per-widget panels when a layout should read as a few
                    connected regions rather than a grid of boxes — a dozen
                    widgets means a dozen panels however faint each one is.
                    Pair with a skin whose ``PANEL_STYLE`` is ``none``.
                    ``cut`` chamfers the corners — one number for all four, or
                    ``[tl, tr, br, bl]`` — which is what stops a region reading
                    as a rectangle; ``radius`` rounds them instead.
                    ``fill: false`` outlines the region rather than filling it —
                    on a true-black ground a lighter region is the one thing
                    that reads as a "panel".
                    ``edges`` restricts the outline to named sides
                    (``["top"]``) — a region crowded by its neighbour drops the
                    side that faces it rather than being nudged away.
    ``flag_banner`` ``"header"`` when the layout announces flags itself (the
                    GT boards' header banner): the manager then keeps the
                    screen-edge frame but drops its bottom word banner.
    ``widgets``     the widget list.

Per-widget ``no_shift_lights``: a dict merged over that widget's entry when
the driver has switched the shift-light strip off (SETTINGS → DATA). It lets a
layout *reflow* into the space the strip leaves — new ``y``/``height``, or an
option such as the gear tile's ``rev_bar`` — rather than leaving it empty.
"""

import json
import os

import pygame

from dashboard.base import Dashboard
from dashboard.widgets import design_system as DS
from dashboard.widgets import fonts, skins
from dashboard.widgets.registry import REGISTRY


def find_config(name: str) -> str:
    """
    Resolve a dashboard name/path to an absolute config file path.

    Resolution order:
    1. Absolute path — used as-is.
    2. Relative path (contains ``/`` or ends with ``.json``) — resolved
       relative to the current working directory.
    3. Bare name — looked up as ``<name>.json`` inside the bundled
       ``configs/`` directory next to this file.

    Raises ``FileNotFoundError`` if nothing matches.
    """
    if os.path.isabs(name):
        path = name
    elif '/' in name or name.endswith('.json'):
        path = os.path.abspath(name)
    else:
        configs_dir = os.path.join(os.path.dirname(__file__), 'configs')
        path = os.path.join(configs_dir, f'{name}.json')

    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"Dashboard config not found: {path!r}\n"
            f"  (resolved from {name!r})"
        )
    return path


class ConfigDashboard(Dashboard):
    """A dashboard whose layout is fully defined by a JSON config file."""

    def __init__(self, config_path: str, width: int, height: int,
                 hide_types=frozenset()):
        super().__init__(width, height)
        # Widget types the driver has switched off globally (e.g. the shift
        # lights, on a wheel with LEDs of its own). Skipped at build time, so
        # the layout keeps its shape and the space is simply left empty.
        self._hide_types = frozenset(hide_types)
        self._bg      = None      # None → the skin's / theme's BG at render time
        self._skin    = None
        self._groups  = []
        self._widgets = []
        self.own_flag_banner = False
        self._load(config_path)

    @property
    def skin(self) -> str | None:
        """The config's skin id — the manager draws its takeovers in the
        board look when it is ``gt``."""
        return self._skin

    def _load(self, path: str) -> None:
        with open(path) as f:
            cfg = json.load(f)

        self.own_flag_banner = cfg.get('flag_banner') == 'header'

        bg = cfg.get('background')
        if bg:
            self._bg = tuple(int(c) for c in bg)

        self._groups = [
            (pygame.Rect(int(g['x']), int(g['y']),
                         int(g['width']), int(g['height'])),
             g.get('radius'), g.get('cut'), g.get('fill', True),
             g.get('edges'))
            for g in cfg.get('groups', [])
        ]

        # A skin's font family must be in place *before* the widgets are
        # built — each one loads its fonts in its constructor and keeps them.
        # Reset afterwards so the next dashboard (a bespoke one, or an
        # unskinned config) constructs in the house family.
        self._skin = cfg.get('skin')
        fonts.set_family(skins.font_family(self._skin))
        try:
            self._build_widgets(cfg, path)
        finally:
            fonts.set_family(fonts.DEFAULT_FAMILY)

    def _build_widgets(self, cfg: dict, path: str) -> None:
        for entry in cfg.get('widgets', []):
            entry  = dict(entry)                      # don't mutate the parsed dict
            wtype  = entry.pop('type')
            if wtype in self._hide_types:
                continue
            reflow = entry.pop('no_shift_lights', None)
            if reflow and 'ShiftLightsWidget' in self._hide_types:
                entry.update(reflow)
            x      = int(entry.pop('x'))
            y      = int(entry.pop('y'))
            width  = int(entry.pop('width'))
            height = int(entry.pop('height'))

            cls = REGISTRY.get(wtype)
            if cls is None:
                raise ValueError(
                    f"{os.path.basename(path)}: unknown widget type {wtype!r}. "
                    f"Available: {sorted(REGISTRY)}"
                )

            # Remaining keys are widget-specific kwargs (e.g. unit, count)
            try:
                widget = cls(x, y, width, height, **entry)
            except TypeError as e:
                # Most likely a typo'd option key in the JSON — name the culprit
                # instead of surfacing a bare constructor TypeError.
                import inspect
                params  = set(inspect.signature(cls.__init__).parameters) - {'self'}
                unknown = sorted(k for k in entry if k not in params)
                options = sorted(params - {'x', 'y', 'width', 'height'})
                hint = (f" Unknown option(s) {unknown}; accepted options: {options}."
                        if unknown else "")
                raise ValueError(
                    f"{os.path.basename(path)}: {wtype}: {e}.{hint}") from e
            self._widgets.append(widget)

    # ------------------------------------------------------------------
    # Dashboard interface
    # ------------------------------------------------------------------

    def update(self, data) -> None:
        for w in self._widgets:
            w.update(data)

    def render(self, surface) -> None:
        with skins.applied(self._skin):
            surface.fill(self._bg if self._bg is not None else DS.BG)
            # Groups sit behind everything — they are the container, and the
            # widgets inside them draw frameless.
            for rect, radius, cut, fill, edges in self._groups:
                DS.draw_group(surface, rect, radius, cut, fill, edges)
            for w in self._widgets:
                w.draw(surface)

    def set_session(self, session) -> None:
        for w in self._widgets:
            w.set_session(session)

    def handle_event(self, event) -> None:
        pass
