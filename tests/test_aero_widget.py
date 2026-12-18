"""The 2026 car's two driver-operated systems, and the one it doesn't have.

A 2026 car has no DRS at all, and its Active Aero (S mode) and Manual
Override (BOOST) are each three-state. Before v0.119.0 the aero widget drew
the BOOST chip on top of the S-mode chip at the heights the configs use, so
the three S-mode states read as one permanently-lit button with a moving
shadow — these tests pin both the separation and the distinctness.
"""
import glob
import json
import os

import pygame
import pytest

from core.telemetry_model import TelemetryData
from dashboard.widgets.aero import AeroWidget
from dashboard.widgets import fonts

CONFIG_DIR = os.path.join(os.path.dirname(__file__), '..', 'src',
                          'dashboard', 'configs')


@pytest.fixture(autouse=True)
def _pygame():
    pygame.init()
    pygame.display.set_mode((800, 480))
    yield
    pygame.quit()
    fonts.clear_cache()


# Every size the shipped 2026 configs ask for, plus the stacked/row boundary.
_SIZES = [(236, 98), (234, 54), (228, 64)]


def _config_sizes():
    sizes = []
    for path in glob.glob(os.path.join(CONFIG_DIR, '*.json')):
        for w in json.load(open(path)).get('widgets', []):
            if w['type'] == 'AeroWidget':
                sizes.append((w['width'], w['height']))
    return sizes


def test_shipped_config_sizes_are_covered():
    assert set(_config_sizes()) <= set(_SIZES)


@pytest.mark.parametrize("size", _SIZES)
def test_cells_never_overlap_and_stay_inside(size):
    w, h = size
    widget = AeroWidget(0, 0, w, h)
    s_mode, boost = widget._cells
    assert not s_mode.colliderect(boost)
    for cell in (s_mode, boost):
        assert cell.right <= w and cell.bottom <= h


def _render(widget, w, h, **telemetry):
    surface = pygame.Surface((w, h), depth=24)
    surface.fill((0, 0, 0))
    widget.update(TelemetryData(**telemetry))
    widget.draw(surface)
    return pygame.image.tostring(surface, 'RGB')


@pytest.mark.parametrize("size", _SIZES)
def test_three_s_mode_states_render_differently(size):
    w, h = size
    widget = AeroWidget(0, 0, w, h)
    unavailable = _render(widget, w, h,
                          active_aero_mode="corner", active_aero_available=False)
    available = _render(widget, w, h,
                        active_aero_mode="corner", active_aero_available=True)
    engaged = _render(widget, w, h,
                      active_aero_mode="straight", active_aero_available=True)
    assert len({unavailable, available, engaged}) == 3


@pytest.mark.parametrize("size", _SIZES)
def test_three_boost_states_render_differently(size):
    w, h = size
    widget = AeroWidget(0, 0, w, h)
    unavailable = _render(widget, w, h)
    available = _render(widget, w, h, boost_available=True)
    active = _render(widget, w, h, boost_available=True, boost_active=True)
    assert len({unavailable, available, active}) == 3


@pytest.mark.parametrize("size", _SIZES)
def test_boost_does_not_change_the_s_mode_half(size):
    """The two systems are independent — deploying BOOST must not repaint,
    cover or glow into the S-mode chip."""
    w, h = size
    widget = AeroWidget(0, 0, w, h)
    s_cell = widget._cells[0]

    def s_half(**telemetry):
        surface = pygame.Surface((w, h), depth=24)
        surface.fill((0, 0, 0))
        widget.update(TelemetryData(**telemetry))
        widget.draw(surface)
        return pygame.image.tostring(surface.subsurface(s_cell), 'RGB')

    assert s_half(active_aero_available=True) == s_half(
        active_aero_available=True, boost_available=True, boost_active=True)


def test_2026_configs_have_no_drs():
    """The 2026 regulations deleted DRS — no 2026 layout may show it."""
    for path in glob.glob(os.path.join(CONFIG_DIR, 'formula1_2026_*.json')):
        widgets = json.load(open(path))['widgets']
        types = [w['type'] for w in widgets]
        # The tile boards carry the aero state as chips on the gear tile.
        chips = [c for w in widgets for c in w.get('chips', ())]
        assert 'DRSWidget' not in types, os.path.basename(path)
        assert 'drs' not in chips, os.path.basename(path)
        assert 'AeroWidget' in types or 'aero' in chips, os.path.basename(path)
