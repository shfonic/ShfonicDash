"""Dashboard skins — palette push/restore and the full-set rule.

The critical property is that a skin is *scoped*: anything drawn after the
dashboard (settings, the summary, the debrief) must still see the driver's
own theme.
"""
import json

import pygame
import pytest

from dashboard.config_dashboard import ConfigDashboard
from dashboard.widgets import design_system as DS
from dashboard.widgets import fonts, skins
from dashboard.widgets.themes import apply_theme


@pytest.fixture(autouse=True)
def _pygame():
    pygame.init()
    fonts.clear_cache()
    apply_theme("charcoal")
    fonts.set_family(fonts.DEFAULT_FAMILY)
    yield
    apply_theme("charcoal")
    fonts.set_family(fonts.DEFAULT_FAMILY)
    fonts.clear_cache()
    pygame.quit()


def _write_cfg(tmp_path, **top):
    cfg = {"name": "Test",
           "widgets": [{"type": "SpeedWidget", "x": 0, "y": 0,
                        "width": 200, "height": 100}]}
    cfg.update(top)
    path = tmp_path / "skinned.json"
    path.write_text(json.dumps(cfg))
    return str(path)


# ── the skins themselves ─────────────────────────────────────────────────────

def test_every_skin_declares_the_full_surface_and_text_set():
    """A partial skin would inherit TEXT from whatever theme is active —
    the light theme's near-black text on a dark skin panel is unreadable."""
    required = {'BG', 'BG2', 'PANEL', 'PANEL2', 'PANEL3', 'INSET',
                'BORDER', 'BORDER2', 'TEXT', 'TEXT2', 'TEXT3', 'TEXT4'}
    for skin_id, skin in skins.SKINS.items():
        missing = required - set(skin['palette'])
        assert not missing, f"{skin_id} is missing {sorted(missing)}"


def test_every_skin_names_a_real_font_family():
    for skin_id, skin in skins.SKINS.items():
        assert skin['font'] in fonts.FAMILIES, skin_id


def test_every_skin_uses_a_panel_style_draw_panel_knows():
    """DS.PANEL_STYLES is the single list — a skin naming a style draw_panel
    has no branch for falls through to the flat default, silently losing the
    look it asked for."""
    for skin_id, skin in skins.SKINS.items():
        style = skin['palette'].get('PANEL_STYLE', 'flat')
        assert style in DS.PANEL_STYLES, f"{skin_id}: {style}"


def test_every_declared_panel_style_actually_draws_something_distinct():
    """Guards the other direction: a style listed but never branched on in
    draw_panel would pass the check above while rendering as 'flat'."""
    surface = pygame.Surface((60, 40))
    rect = pygame.Rect(0, 0, 60, 40)
    renders = {}
    for style in DS.PANEL_STYLES:
        surface.fill((0, 0, 0))
        DS.PANEL_STYLE = style
        try:
            DS.draw_panel(surface, rect, 6)
        finally:
            DS.PANEL_STYLE = 'flat'
        renders[style] = pygame.image.tostring(surface, 'RGB')

    assert len(set(renders.values())) == len(DS.PANEL_STYLES), \
        "two panel styles render identically"


# ── scoping ──────────────────────────────────────────────────────────────────

def test_applied_restores_every_attribute_it_touched():
    before = {k: getattr(DS, k) for k in skins._SAVED_KEYS}
    with skins.applied('chrome'):
        assert DS.PANEL == skins.SKINS['chrome']['palette']['PANEL']
    assert {k: getattr(DS, k) for k in skins._SAVED_KEYS} == before


def test_applied_restores_even_when_the_body_raises():
    before = DS.PANEL
    with pytest.raises(RuntimeError):
        with skins.applied('neon'):
            raise RuntimeError("render blew up")
    assert DS.PANEL == before


def test_chips_are_rebuilt_from_the_skin_accents():
    with skins.applied('neon'):
        assert DS.CHIP_GREEN[0] == skins.SKINS['neon']['palette']['GREEN']


def test_unknown_skin_is_a_no_op():
    before = DS.PANEL
    with skins.applied('no-such-skin'):
        assert DS.PANEL == before
    with skins.applied(None):
        assert DS.PANEL == before


# ── wiring through ConfigDashboard ───────────────────────────────────────────

def test_skinned_config_ignores_the_drivers_theme(tmp_path):
    """A skin is the car's identity, not a preference — it must win over
    whatever theme is set."""
    apply_theme("light")
    dash = ConfigDashboard(_write_cfg(tmp_path, skin="bosch"), 800, 480)
    surface = pygame.Surface((800, 480))
    dash.render(surface)
    assert surface.get_at((400, 240))[:3] == skins.SKINS['bosch']['palette']['BG']


def test_unskinned_config_follows_the_theme(tmp_path):
    apply_theme("light")
    dash = ConfigDashboard(_write_cfg(tmp_path), 800, 480)
    surface = pygame.Surface((800, 480))
    dash.render(surface)
    assert surface.get_at((400, 240))[:3] == DS.BG


def test_explicit_background_still_wins(tmp_path):
    dash = ConfigDashboard(_write_cfg(tmp_path, background=[1, 2, 3]), 800, 480)
    surface = pygame.Surface((800, 480))
    dash.render(surface)
    assert surface.get_at((400, 240))[:3] == (1, 2, 3)


def test_font_family_is_reset_after_the_widgets_are_built(tmp_path):
    """Widgets bake their fonts in, so the family is only set during
    construction — a bespoke dashboard loaded next must not inherit it."""
    ConfigDashboard(_write_cfg(tmp_path, skin="neon"), 800, 480)
    assert fonts.current_family() == fonts.DEFAULT_FAMILY


def test_font_family_is_reset_even_if_a_widget_fails(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"name": "Bad", "skin": "neon", "widgets": [
        {"type": "NopeWidget", "x": 0, "y": 0, "width": 10, "height": 10}]}))
    with pytest.raises(ValueError):
        ConfigDashboard(str(path), 800, 480)
    assert fonts.current_family() == fonts.DEFAULT_FAMILY


# ── fonts ────────────────────────────────────────────────────────────────────

def test_font_cache_is_keyed_by_family():
    """Two families must never serve each other's numerals from the cache."""
    fonts.set_family('default')
    house = fonts.load_display(30)
    fonts.set_family('segment')
    segment = fonts.load_display(30)
    assert house is not segment


def test_unknown_family_falls_back_to_the_house_style():
    fonts.set_family('no-such-family')
    assert fonts.current_family() == fonts.DEFAULT_FAMILY


def test_segment_font_substitutes_the_minus_it_cannot_draw():
    """DSEG has no U+2212; without substitution every negative delta is tofu."""
    fonts.set_family('segment')
    font = fonts.load_display(30)
    assert font.size('−1.5') == font.size('-1.5')


# ── widget options that layouts depend on ────────────────────────────────────

def test_lap_info_columns_can_be_selected_and_ordered(tmp_path):
    """A layout giving the delta its own hero widget asks for the other two,
    rather than showing the delta twice."""
    from dashboard.widgets.lap_info import LapInfoWidget

    widget = LapInfoWidget(0, 0, 300, 76, columns=["best", "lap_time"])
    assert widget._columns == ["best", "lap_time"]

    default = LapInfoWidget(0, 0, 300, 76)
    assert default._columns == ["lap_time", "best", "delta"]


def test_lap_info_ignores_unknown_columns_rather_than_rendering_nothing(tmp_path):
    from dashboard.widgets.lap_info import LapInfoWidget

    widget = LapInfoWidget(0, 0, 300, 76, columns=["nope", "best"])
    assert widget._columns == ["best"]

    empty = LapInfoWidget(0, 0, 300, 76, columns=["nope"])
    assert empty._columns == ["lap_time", "best", "delta"]


# ── groups ───────────────────────────────────────────────────────────────────

def test_groups_draw_behind_the_widgets(tmp_path):
    """The group is the container; a widget drawn over it must win. If the
    order inverted, every group would erase the content inside it."""
    cfg = {"name": "G", "skin": "hero",
           "groups": [{"x": 0, "y": 0, "width": 800, "height": 480}],
           "widgets": [{"type": "SpeedWidget", "x": 0, "y": 0,
                        "width": 800, "height": 480}]}
    path = tmp_path / "grouped.json"
    path.write_text(json.dumps(cfg))

    dash = ConfigDashboard(str(path), 800, 480)
    surface = pygame.Surface((800, 480))
    dash.render(surface)
    # The speed readout sits at the centre — it must not be the group fill.
    assert surface.get_at((400, 240))[:3] != skins.SKINS['hero']['palette']['PANEL']


def test_group_fill_reads_against_the_hero_ground(tmp_path):
    """The whole point of a group is a visible-but-subtle lift; if PANEL
    collapsed onto BG the layout would lose all structure."""
    palette = skins.SKINS['hero']['palette']
    assert palette['PANEL'] != palette['BG']
    assert sum(palette['PANEL']) - sum(palette['BG']) < 60   # still subtle


def test_hero_draws_no_per_widget_panel():
    """Structure comes from groups, so the widgets themselves must be
    frameless — otherwise the config has boxes inside boxes."""
    assert skins.SKINS['hero']['palette']['PANEL_STYLE'] == 'none'


def test_a_config_without_groups_still_loads(tmp_path):
    dash = ConfigDashboard(_write_cfg(tmp_path), 800, 480)
    assert dash._groups == []


# ── chamfered group shapes ───────────────────────────────────────────────────

def test_normalise_cuts_accepts_a_single_number_or_four():
    assert DS.normalise_cuts(12) == (12, 12, 12, 12)
    assert DS.normalise_cuts([1, 2, 3, 4]) == (1, 2, 3, 4)
    assert DS.normalise_cuts(None) == (0, 0, 0, 0)


def test_normalise_cuts_pads_and_clamps():
    assert DS.normalise_cuts([5, 6]) == (5, 6, 0, 0)
    assert DS.normalise_cuts([-4, 0, 0, 0]) == (0, 0, 0, 0)
    assert DS.normalise_cuts([1, 2, 3, 4, 5]) == (1, 2, 3, 4)


def test_chamfer_cuts_the_named_corner_only():
    """A cut corner must lose its right angle; the others must keep theirs."""
    rect = pygame.Rect(0, 0, 100, 100)
    points = DS.chamfer_points(rect, (0, 0, 20, 0))     # bottom-right only
    assert (0, 0) in points                              # top-left square
    assert (100, 0) in points                            # top-right square
    assert (100, 100) not in points                      # bottom-right cut away
    assert (80, 100) in points and (100, 80) in points   # ...into a diagonal


def test_chamfer_with_no_cuts_is_still_the_rectangle():
    rect = pygame.Rect(10, 20, 100, 50)
    points = set(DS.chamfer_points(rect, (0, 0, 0, 0)))
    assert points == {(10, 20), (110, 20), (110, 70), (10, 70)}


def test_group_cut_reaches_the_renderer(tmp_path):
    """A chamfer declared in a config must change what is drawn — if `cut`
    were dropped on the way through, the region would silently stay a box."""
    def render(group):
        cfg = {"name": "G", "skin": "hero", "groups": [group], "widgets": []}
        path = tmp_path / f"g{abs(hash(str(group)))}.json"
        path.write_text(json.dumps(cfg))
        surface = pygame.Surface((800, 480))
        ConfigDashboard(str(path), 800, 480).render(surface)
        return surface.get_at((2, 2))[:3]

    box = {"x": 0, "y": 0, "width": 400, "height": 200, "radius": 0}
    cut = {"x": 0, "y": 0, "width": 400, "height": 200, "cut": 60}
    # The top-left pixel is inside a square corner and outside a cut one.
    assert render(box) != render(cut)


def test_group_fill_false_leaves_the_ground_untouched(tmp_path):
    """On a true-black ground a lighter region is the one thing that reads as
    a panel, so an outlined group must not paint any fill inside itself."""
    def render(fill):
        cfg = {"name": "G", "skin": "hero", "widgets": [],
               "groups": [{"x": 100, "y": 100, "width": 400, "height": 200,
                           "radius": 0, "fill": fill}]}
        path = tmp_path / f"fill_{fill}.json"
        path.write_text(json.dumps(cfg))
        surface = pygame.Surface((800, 480))
        ConfigDashboard(str(path), 800, 480).render(surface)
        return surface

    ground = skins.SKINS['hero']['palette']['BG']
    outlined = render(False)
    filled = render(True)

    # Deep inside the region: outlined leaves the ground, filled does not.
    assert outlined.get_at((300, 200))[:3] == ground
    assert filled.get_at((300, 200))[:3] != ground
    # The edge itself still reads in the outlined case.
    assert outlined.get_at((300, 100))[:3] != ground


def test_delta_without_a_label_uses_a_larger_value(tmp_path):
    """Dropping the caption is what buys the hero delta its size."""
    from dashboard.widgets.delta import DeltaWidget
    labelled = DeltaWidget(0, 0, 300, 80)
    bare = DeltaWidget(0, 0, 300, 80, label="")
    assert bare._val_font.get_height() > labelled._val_font.get_height()


def test_delta_bottom_align_hugs_the_foot_of_its_box(tmp_path):
    """Sitting above a round instrument, a centred block leaves slack that
    makes the delta read as a separate thing rather than part of the ring."""
    from core.telemetry_model import TelemetryData
    from dashboard.widgets.delta import DeltaWidget

    def lowest_lit_row(widget):
        surface = pygame.Surface((300, 120))
        surface.fill((0, 0, 0))
        widget.update(TelemetryData(delta=-0.280))
        # Under the hero skin the widget paints no background of its own, so
        # the lit rows are the text; with a filled panel style every row is lit
        # and the measurement says nothing.
        with skins.applied('hero'):
            widget.draw(surface)
        for y in range(119, -1, -1):
            if any(surface.get_at((x, y))[:3] != (0, 0, 0) for x in range(300)):
                return y
        return -1

    centred = lowest_lit_row(DeltaWidget(0, 0, 300, 120, label=""))
    bottom = lowest_lit_row(DeltaWidget(0, 0, 300, 120, label="", valign="bottom"))
    assert bottom > centred


def test_proximity_gap_outweighs_the_driver_name():
    """The gap changes decisions; the name of the car ahead is context the
    driver already has."""
    from dashboard.widgets.proximity import ProximityWidget
    w = ProximityWidget(0, 0, 600, 60)
    assert w._gap_font.get_height() > w._name_font.get_height()


def test_rev_arc_scale_labels_are_not_alert_coloured():
    """A static top-of-range label in red reads as a live warning. The red
    segments at the end of the arc already carry that meaning, and they mean
    something when they light."""
    import inspect
    from dashboard.widgets import rev_arc
    source = inspect.getsource(rev_arc.RevArcWidget._draw_scale)
    assert 'DS.RED' not in source


def test_delta_word_is_quieter_than_the_value():
    from dashboard.widgets.delta import DeltaWidget
    w = DeltaWidget(0, 0, 300, 86, label="")
    assert w._word_font.get_height() < w._val_font.get_height()


def test_proximity_bar_sits_under_its_gap_not_across_the_panel():
    """Run edge to edge the bar pulls the eye outward, away from the two
    figures that matter."""
    from dashboard.widgets.proximity import _BAR_SPAN
    assert 0.3 <= _BAR_SPAN <= 0.6


def test_group_line_is_independent_of_the_cell_border(tmp_path):
    """Region outlines and widget-internal cell edges must be separately
    tunable. Sharing BORDER2 forced a choice between visible regions and
    invisible sector/gap cells — a skin has to be able to have both."""
    palette = skins.SKINS['hero']['palette']
    assert palette['GROUP_LINE'] != palette['BORDER2']
    # Regions visible, cells not.
    assert sum(palette['GROUP_LINE']) > sum(palette['BORDER2']) * 2


def test_group_line_defaults_to_the_cell_border():
    """Unskinned dashboards must be unchanged by the new token."""
    import importlib
    from dashboard.widgets import design_system
    fresh = importlib.reload(design_system)
    assert fresh.GROUP_LINE == fresh.BORDER2


# ── LCD tacho geometry ───────────────────────────────────────────────────────

def test_lcd_ticks_reach_full_length_where_the_curve_ends():
    """The ramp existed to soften the bend, so it must not outlive it — it was
    hard-coded to 0.27 against a corner at 0.224."""
    from dashboard import lcd_dashboard as L
    corner = L._arc_lc() / (L._arc_lc() + L._ARC_ARM_H)
    assert L._tick_taper() == pytest.approx(corner)
    assert L._tick_len(corner) == pytest.approx(L._TICK_MAX)


def test_lcd_tick_growth_eases_rather_than_stopping_dead():
    """A linear ramp puts a kink in the tip profile where it stops. Smoothstep
    arrives with near-zero slope."""
    from dashboard import lcd_dashboard as L
    taper = L._tick_taper()
    late = L._tick_len(taper) - L._tick_len(taper * 0.97)
    mid = L._tick_len(taper * 0.55) - L._tick_len(taper * 0.52)
    assert late < mid


def test_lcd_tick_tips_are_evenly_spaced_through_the_bend():
    """Spaced along the spine, tips fanned to 18.6 px on the curve against
    9 px on the arm — the scale visibly loosened through the bend."""
    import math
    from dashboard import lcd_dashboard as L
    ticks = L._build_minor_ticks()
    gaps = [math.hypot(ticks[i + 1][3] - ticks[i][3],
                       ticks[i + 1][4] - ticks[i][4])
            for i in range(len(ticks) - 1)]
    assert max(gaps) - min(gaps) < 2.0, f"tip spacing varies by {max(gaps)-min(gaps):.1f} px"


def test_lcd_ticks_still_span_the_whole_scale():
    """Re-spacing must not shorten the sweep."""
    from dashboard import lcd_dashboard as L
    ticks = L._build_minor_ticks()
    assert ticks[0][0] == pytest.approx(0.0, abs=1e-6)
    assert ticks[-1][0] == pytest.approx(1.0, abs=1e-3)
    assert len(ticks) == L._ARC_N
