"""Dashboard skins — the *car's* visual identity, over the *driver's* theme.

A theme (themes.py) is a global preference: the driver picks charcoal or
light once and every screen follows it. A skin is the opposite — it belongs
to one dashboard and expresses what kind of car it is. A classic road car's
ivory dials should look like ivory dials whichever theme is set, so **a
config that declares a skin opts out of the theme for its own render**;
configs without one keep following the theme exactly as before.

How it works
------------
Every widget already reads ``design_system.ATTR`` at draw time, and only one
dashboard renders per frame. So a skin is applied by pushing its palette over
those module globals for the duration of that dashboard's render and
restoring them immediately afterwards (`applied()`). No widget needs to know
skins exist, and anything drawn later in the frame — settings, the session
summary, the debrief — still sees the driver's theme.

Two things are *not* render-time:

* **Fonts**, which widgets build in their constructors. The family is set
  before the widgets are instantiated (`fonts.set_family`), which
  `ConfigDashboard` handles.
* **Panel shape**, which is a style id (`PANEL_STYLE`) that `draw_panel`
  branches on, so a skin can change a panel's form and not merely its colour.

Writing a skin
--------------
Declare the **full** surface + text set, never a partial one. A skin that set
only ``PANEL`` would inherit ``TEXT`` from whichever theme happened to be
active — and the light theme's near-black TEXT on a dark skin panel is
unreadable. themes.py carries the same rule for the same reason.
"""

import contextlib

from . import design_system as DS

# Surface, text and shape attributes a skin may set. Accent names are listed
# separately because changing one means the CHIP_* pairs must be rebuilt.
_SURFACE_KEYS = (
    'BG', 'BG2', 'PANEL', 'PANEL2', 'PANEL3', 'INSET', 'BORDER', 'BORDER2',
    'TEXT', 'TEXT2', 'TEXT3', 'TEXT4',
    'PANEL_STYLE', 'PANEL_RADIUS', 'GROUP_LINE',
)
_ACCENT_KEYS = ('RED', 'GREEN', 'AMBER', 'BLUE', 'PURPLE', 'CYAN', 'MAGENTA')
_CHIP_KEYS   = ('CHIP_GREEN', 'CHIP_AMBER', 'CHIP_BLUE', 'CHIP_RED')

_SAVED_KEYS = _SURFACE_KEYS + _ACCENT_KEYS + _CHIP_KEYS


SKINS: dict[str, dict] = {
    # ── Classic road car ────────────────────────────────────────────────────
    # Black-faced gauges with cream numerals in chrome bezels, on a dark
    # leather binnacle — an E-Type or an early 911, not a modern panel.
    #
    # This was originally ivory dial faces with near-black text, which forced
    # every widget to be a filled box: dark text is only legible on a light
    # surface, so nothing could float. Inverting it means the binnacle *is*
    # the background, text sits straight on it, and the only objects on screen
    # are the round instruments — which is what a classic dashboard actually
    # looks like, and drops the boxes as a side effect rather than a fight.
    'chrome': {
        'name': 'Chrome & Cream',
        'font': 'classic',
        'palette': {
            'BG':      ( 24,  21,  18),   # dark leather binnacle
            'BG2':     ( 30,  26,  22),
            'PANEL':   ( 24,  21,  18),   # same as the ground — no boxes
            'PANEL2':  ( 15,  13,  11),   # the gauge face, near-black
            'PANEL3':  ( 38,  33,  28),   # needle hub
            'INSET':   ( 44,  38,  32),   # bar troughs, readable on leather
            'BORDER':  ( 62,  55,  46),   # hairlines, the car-plan outline
            'BORDER2': (178, 170, 152),   # CHROME — the bezel ring on a gauge
            'TEXT':    (240, 234, 218),   # cream printed numerals
            'TEXT2':   (198, 190, 172),
            'TEXT3':   (150, 142, 126),
            'TEXT4':   (100,  94,  82),
            # Period instrument colours, bright enough for a dark face.
            'RED':     (214,  58,  44),   # needle red
            'GREEN':   ( 96, 186, 104),
            'AMBER':   (226, 162,  46),
            'BLUE':    ( 86, 140, 200),
            'PURPLE':  (156, 132, 220),
            'CYAN':    ( 92, 186, 196),
            'MAGENTA': (214,  96, 168),
            'GROUP_LINE': (120, 110,  94),
            'PANEL_STYLE':  'none',
            'PANEL_RADIUS': 0,
        },
    },

    # ── GT / endurance ──────────────────────────────────────────────────────
    # The Bosch-style race display: pure black, warm white and amber, hard
    # square corners, no decoration competing with the numbers.
    'bosch': {
        'name': 'Endurance',
        'font': 'default',
        'palette': {
            'BG':      (  0,   0,   0),
            'BG2':     (  8,   8,   8),
            'PANEL':   ( 12,  12,  12),
            'PANEL2':  ( 20,  20,  19),
            'PANEL3':  ( 29,  28,  25),
            'INSET':   (  6,   6,   6),
            'BORDER':  ( 44,  40,  30),
            'BORDER2': ( 70,  64,  48),
            'TEXT':    (255, 236, 200),   # warm white
            'TEXT2':   (214, 176, 110),
            'TEXT3':   (150, 120,  70),
            'TEXT4':   ( 96,  78,  48),
            'RED':     (255,  48,  32),
            'GREEN':   ( 60, 224, 110),
            'AMBER':   (255, 176,   0),
            'BLUE':    ( 40, 150, 255),
            'PURPLE':  (140, 120, 255),
            'CYAN':    ( 40, 220, 230),
            'MAGENTA': (255,  70, 190),
            'PANEL_STYLE':  'flat',
            'PANEL_RADIUS': 2,
        },
    },

    # ── JDM / tuner ─────────────────────────────────────────────────────────
    # An aftermarket gauge pod: neon-ringed instruments glowing on black, with
    # 7-segment numerals. Like the classic skin, this began as filled wells
    # (`inset`) on midnight blue, which made every widget a sunken box; the
    # panels are gone and the neon moved to where it belongs — the bezel ring
    # around a gauge and the rules bracketing the timing strip.
    'neon': {
        'name': 'Neon',
        'font': 'segment',
        'palette': {
            'BG':      (  5,   5,  10),
            'BG2':     (  5,   5,  10),
            'PANEL':   (  5,   5,  10),   # same as the ground — no wells
            'PANEL2':  ( 10,  11,  20),   # gauge face, barely above black
            'PANEL3':  ( 34,  38,  64),   # unlit segments / needle hub
            'INSET':   ( 18,  20,  36),   # bar troughs
            'BORDER':  ( 30,  34,  62),   # hairlines
            'BORDER2': (  0, 190, 214),   # NEON — the ring around a gauge
            'TEXT':    (226, 246, 255),
            'TEXT2':   (140, 200, 230),
            'TEXT3':   ( 96, 140, 180),
            'TEXT4':   ( 60,  90, 125),
            'RED':     (255,  40,  90),
            'GREEN':   (  0, 255, 170),
            'AMBER':   (255, 200,  40),
            'BLUE':    ( 60, 140, 255),
            'PURPLE':  (170, 110, 255),
            'CYAN':    (  0, 240, 255),
            'MAGENTA': (255,  40, 190),
            'GROUP_LINE': (  0, 150, 190),
            'PANEL_STYLE':  'none',
            'PANEL_RADIUS': 0,
        },
    },

    # ── Hero ────────────────────────────────────────────────────────────────
    # The reference-mockup look, and the one skin that draws **no per-widget
    # panel at all** (`PANEL_STYLE = 'none'`). Structure comes instead from the
    # config's `groups`: four or five large glass regions behind the widgets.
    #
    # That split is the whole point. Per-widget panels cannot produce a
    # connected surface — a dozen widgets is a dozen boxes however faint each
    # one is drawn. Grouping at cluster scale gives a handful of soft regions
    # with frameless content inside them, which is what reads as one thing.
    # PANEL is therefore the *group* fill here, not a widget background.
    #
    # Two values deliberately break the uniformity, because they are *content*
    # rather than surface: PANEL3 is the unlit rev-arc segment and INSET the
    # bar trough. Both must stay visible against black or the arc loses its
    # shape and every bar loses its scale.
    'hero': {
        'name': 'Hero',
        'font': 'default',
        'palette': {
            'BG':      (  0,   0,   0),
            'BG2':     (  0,   0,   0),
            'PANEL':   ( 10,  11,  13),   # a few % above the ground — glass, not a box
            'PANEL2':  (  4,   4,   5),   # widget-internal cells (sector boxes,
                                          # gap tiles) — dimmed to nothing so
                                          # only regions carry structure
            'PANEL3':  ( 38,  42,  50),   # unlit arc segments — must read
            'INSET':   ( 14,  16,  19),   # unlit bar segments — faint lines,
                                          # not a solid block behind the bar
            'BORDER':  ( 18,  20,  24),   # bar outlines + the car body: kept
                                          # very dark so nothing reads as a box
            'BORDER2': ( 16,  18,  21),   # cell edges — invisible by design
            'GROUP_LINE': ( 46,  51,  60),  # the one visible edge on screen
            'TEXT':    (255, 255, 255),
            'TEXT2':   (176, 182, 192),
            'TEXT3':   (122, 129, 140),
            'TEXT4':   ( 74,  80,  90),
            'RED':     (255,  59,  48),
            'GREEN':   ( 52, 224, 106),
            'AMBER':   (255, 176,   0),
            'BLUE':    ( 46, 155, 255),
            'PURPLE':  (167, 139, 250),
            'CYAN':    ( 51, 225, 237),
            'MAGENTA': (255,  69, 200),
            'PANEL_STYLE':  'none',
            'PANEL_RADIUS': 16,
        },
    },

    # ── Road / Forza ────────────────────────────────────────────────────────
    # Cool blue on near-black, with cyan carrying the live values — the
    # instrument-cluster look of a modern road car rather than a race display.
    #
    # GREEN is deliberately set to that cyan-blue: the accent names are roles,
    # not hues, and "throttle" is the role GREEN plays. Rebinding it here turns
    # the throttle bar, the positive delta and the early shift lights cyan in
    # one move, instead of every widget needing a colour option.
    'road': {
        'name': 'Road',
        'font': 'default',
        'palette': {
            'BG':      (  5,   7,  10),
            'BG2':     (  5,   7,  10),
            'PANEL':   (  5,   7,  10),
            'PANEL2':  ( 10,  13,  18),
            'PANEL3':  ( 30,  36,  46),
            'INSET':   ( 16,  20,  27),
            'BORDER':  ( 26,  32,  42),
            'BORDER2': ( 60,  72,  92),
            'TEXT':    (240, 246, 252),
            'TEXT2':   (176, 192, 208),
            'TEXT3':   (118, 136, 156),
            'TEXT4':   ( 62,  76,  92),
            'RED':     (255,  60,  72),
            'GREEN':   ( 41, 182, 246),   # the throttle/positive role, in cyan
            'AMBER':   (255, 176,   0),
            'BLUE':    ( 41, 182, 246),
            'PURPLE':  (167, 139, 250),
            'CYAN':    ( 56, 208, 255),   # the live marker on the rev sweep
            'MAGENTA': (255,  69, 200),
            'GROUP_LINE': ( 38,  64,  92),
            'PANEL_STYLE':  'none',
            'PANEL_RADIUS': 0,
        },
    },

    # ── Rally ───────────────────────────────────────────────────────────────
    # A gravel-dark olive base with safety orange — a hue family none of the
    # other skins occupy, and chosen for the conditions rather than the mood:
    # rally screens are read in daylight, through dust and vibration, so the
    # borders are thick, the corners square and the contrast unsubtle.
    'rally': {
        'name': 'Rally',
        'font': 'default',
        'palette': {
            'BG':      ( 20,  21,  18),   # gravel dark
            'BG2':     ( 26,  28,  23),
            'PANEL':   ( 32,  35,  29),
            'PANEL2':  ( 43,  47,  38),
            'PANEL3':  ( 55,  60,  48),
            'INSET':   ( 14,  15,  12),
            'BORDER':  ( 78,  84,  62),
            'BORDER2': (110, 118,  86),
            'TEXT':    (245, 246, 238),
            'TEXT2':   (196, 200, 180),
            'TEXT3':   (146, 152, 128),
            'TEXT4':   (100, 106,  86),
            'RED':     (255,  62,  32),
            'GREEN':   (110, 220,  90),
            'AMBER':   (255, 138,   0),   # safety orange — the lead accent
            'BLUE':    ( 70, 160, 235),
            'PURPLE':  (160, 130, 255),
            'CYAN':    ( 60, 215, 200),
            'MAGENTA': (255,  80, 170),
            'PANEL_STYLE':  'heavy',
            'PANEL_RADIUS': 0,
        },
    },

    # ── Hypercar / EV ───────────────────────────────────────────────────────
    # Frameless and near-empty: no panels at all, one cool accent, and
    # everything else carried by whitespace.
    'minimal': {
        'name': 'Minimal',
        'font': 'default',
        'palette': {
            'BG':      ( 10,  10,  11),
            'BG2':     ( 14,  14,  15),
            'PANEL':   ( 10,  10,  11),   # matches BG — panels are invisible
            'PANEL2':  ( 18,  18,  20),
            'PANEL3':  ( 26,  26,  28),
            'INSET':   ( 30,  30,  33),   # troughs must read with no border
            'BORDER':  ( 34,  34,  36),
            'BORDER2': ( 52,  52,  56),
            'TEXT':    (250, 250, 252),
            'TEXT2':   (168, 170, 176),
            'TEXT3':   (112, 114, 120),
            'TEXT4':   ( 68,  70,  76),
            'RED':     (255,  69,  58),
            'GREEN':   (  0, 230, 170),
            'AMBER':   (255, 190,  60),
            'BLUE':    (100, 190, 255),
            'PURPLE':  (150, 140, 255),
            'CYAN':    (110, 235, 245),
            'MAGENTA': (255, 100, 200),
            'PANEL_STYLE':  'none',
            'PANEL_RADIUS': 0,
        },
    },

    # ── GT ──────────────────────────────────────────────────────────────────
    # The Claude Design GT boards (ideas/ShfonicDash GT dashboards.html): a
    # true-black ground with outlined tiles, the caption notched into each
    # tile's top border. The tiles draw that frame themselves
    # (gt_tiles.draw_legend_frame), so the panel style is 'none' and BORDER is
    # the frame's light grey — it is the one structural line on the screen.
    #
    # PANEL3 is the unlit LED / rev segment and TEXT4 the idle gear bracket;
    # both are content and must stay visible against black.
    'gt': {
        'name': 'GT',
        'font': 'gt',
        'palette': {
            'BG':      (  0,   0,   0),
            'BG2':     (  0,   0,   0),
            'PANEL':   (  0,   0,   0),
            'PANEL2':  (  8,   9,  11),
            'PANEL3':  ( 26,  31,  37),   # #1a1f25 — unlit LED
            'INSET':   ( 14,  16,  19),
            'BORDER':  (195, 202, 209),   # #c3cad1 — the tile frame
            'BORDER2': ( 44,  52,  61),   # #2c343d — header rules
            'GROUP_LINE': ( 44,  52,  61),
            'TEXT':    (242, 245, 247),   # #f2f5f7
            'TEXT2':   (154, 164, 174),   # #9aa4ae — captions
            'TEXT3':   (154, 164, 174),
            'TEXT4':   ( 58,  67,  78),   # #3a434e — idle bracket
            'RED':     (255,  75,  62),   # #ff4b3e
            'GREEN':   ( 53, 224, 106),   # #35e06a
            'AMBER':   (255, 200,  30),   # #ffc81e
            'BLUE':    ( 58, 160, 255),   # #3aa0ff
            'PURPLE':  (196, 139, 255),   # #c48bff
            'CYAN':    ( 51, 225, 237),
            'MAGENTA': (255,  69, 200),
            'PANEL_STYLE':  'none',
            'PANEL_RADIUS': 10,
        },
    },
}


def font_family(skin_id: str | None) -> str:
    """Font family a skin asks for — the house family when it names none."""
    from .fonts import DEFAULT_FAMILY
    skin = SKINS.get(skin_id or '')
    return skin.get('font', DEFAULT_FAMILY) if skin else DEFAULT_FAMILY


@contextlib.contextmanager
def applied(skin_id: str | None):
    """Push a skin over the design system for the duration of the block.

    An unknown or absent skin is a no-op, so the driver's theme shows
    through — a typo in a config costs character, never legibility.
    """
    skin = SKINS.get(skin_id or '')
    if skin is None:
        yield
        return

    saved = {key: getattr(DS, key) for key in _SAVED_KEYS}
    try:
        for key, value in skin['palette'].items():
            setattr(DS, key, value)
        _rebuild_chips()
        yield
    finally:
        for key, value in saved.items():
            setattr(DS, key, value)


def _rebuild_chips() -> None:
    """Re-pair each accent with a contrasting text colour.

    Mirrors accents.apply_accent_mode — the chip fills are derived from the
    accents, so a skin that moves an accent must move its chip with it.
    """
    DS.CHIP_GREEN = (DS.GREEN, DS._lerp(DS.GREEN, (0, 0, 0), 0.92))
    DS.CHIP_AMBER = (DS.AMBER, DS._lerp(DS.AMBER, (0, 0, 0), 0.92))
    DS.CHIP_BLUE  = (DS.BLUE,  DS._lerp(DS.BLUE,  (0, 0, 0), 0.92))
    DS.CHIP_RED   = (DS.RED,   (255, 255, 255))
