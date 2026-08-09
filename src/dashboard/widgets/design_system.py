"""
Shared design-system constants and drawing helpers.

Ported from the HTML/CSS reference design — charcoal palette, Saira typography,
and visual patterns (chips, gradient bars, glow effects).

Colors are pre-blended where possible to avoid SRCALPHA overhead in tight loops.
SRCALPHA is only used for chip/LED glow effects where accuracy matters most.
"""
import pygame

try:                                    # pragma: no cover - availability varies
    from pygame import gfxdraw as _gfx
except ImportError:                     # pragma: no cover
    _gfx = None

# ── Surfaces ─────────────────────────────────────────────────────────────────
BG     = (12,  13,  16)   # #0c0d10  — full-screen fill
BG2    = (16,  18,  22)   # #101216
PANEL  = (22,  25,  31)   # #16191f  — widget background
PANEL2 = (28,  32,  39)   # #1c2027  — secondary cells, tiles
PANEL3 = (35,  39,  47)   # #23272f  — innermost inset
INSET  = (10,  11,  14)   # dark trough for bar backgrounds

# Pre-blended 1px borders (avoids SRCALPHA per frame)
# LINE  = rgba(255,255,255, 0.06) on PANEL  → (37, 40, 46)
# LINE2 = rgba(255,255,255, 0.10) on PANEL2 → (50, 54, 62)
BORDER  = (37,  40,  46)
BORDER2 = (50,  54,  62)

# ── Text ─────────────────────────────────────────────────────────────────────
TEXT  = (243, 245, 248)   # #f3f5f8 — primary value text
TEXT2 = (174, 180, 190)   # #aeb4be
TEXT3 = (118, 124, 135)   # #767c87 — labels, units
TEXT4 = ( 77,  82,  92)   # #4d525c — dim / idle

# ── Accents ───────────────────────────────────────────────────────────────────
AMBER   = (255, 179,   0)  # #ffb300 — ERS, fuel warning, shift
ORANGE  = (255, 122,  24)  # #ff7a18 — contact-event marker (between amber/red)
GREEN   = ( 47, 224, 122)  # #2fe07a — DRS open, best sector, throttle
RED     = (255,  59,  48)  # #ff3b30 — alerts, brake, delta slow
BLUE    = ( 46, 155, 255)  # #2e9bff — active aero straight mode
PURPLE  = (122, 108, 255)  # #7a6cff — personal best sector
CYAN    = ( 51, 225, 237)  # #33e1ed
MAGENTA = (255,  69, 200)  # #ff45c8 — overall best (session fastest)

# Fixed dark ink for text/glyphs drawn *on top of* a bright accent fill
# (e.g. the "ON" label on a cyan toggle). Independent of the theme so it
# stays legible in light mode, where BG is near-white rather than near-black.
INK = (12, 13, 16)

# ── Panel shape ──────────────────────────────────────────────────────────────
# Skins (skins.py) push these to change the *form* of every widget panel, not
# just its colour. PANEL_STYLE: 'flat' (house card) | 'bezel' (raised
# instrument surround) | 'ghost' (outline only, no fill — grouping without
# boxes) | 'glass' (a barely-lifted frosted pane with a lit top edge) |
# 'heavy' (thick bright border) | 'inset' (sunken well) | 'none' (nothing
# drawn at all).
# PANEL_RADIUS=None lets each widget keep its own corner radius.
PANEL_STYLES = ('flat', 'bezel', 'ghost', 'glass', 'heavy', 'inset', 'none')
PANEL_STYLE  = 'flat'
PANEL_RADIUS = None

# ── Chip active states: (background, text) ───────────────────────────────────
CHIP_GREEN = (GREEN,  ( 12,  20,  16))
CHIP_AMBER = (AMBER,  ( 26,  19,   0))
CHIP_BLUE  = (BLUE,   (  6,  18,  31))
CHIP_RED   = (RED,    (255, 255, 255))


# ── Drawing helpers ───────────────────────────────────────────────────────────

def draw_panel(surface: pygame.Surface, rect: pygame.Rect, radius: int = 8) -> None:
    """The widget panel, drawn in the active panel style (see skins.py).

    ``flat`` is the house style — a dark card with a hairline border. Skins
    swap in a different *shape* for the same call, so every existing widget
    picks up a dashboard's character without knowing skins exist. A skin may
    also pin PANEL_RADIUS to override the caller's per-widget radius.
    """
    r = radius if PANEL_RADIUS is None else PANEL_RADIUS

    if PANEL_STYLE == 'none':
        # Frameless — widgets float directly on the background. Used by the
        # minimal skins, where a grid of boxes would fight the layout.
        return

    if PANEL_STYLE == 'bezel':
        # Raised instrument bezel: light from the top-left, shadow bottom-right.
        pygame.draw.rect(surface, BORDER2, rect, border_radius=r)
        pygame.draw.rect(surface, PANEL, rect.inflate(-4, -4), border_radius=max(0, r - 2))
        pygame.draw.line(surface, _lerp(BORDER2, (255, 255, 255), 0.45),
                         (rect.left + r, rect.top + 1), (rect.right - r, rect.top + 1))
        pygame.draw.line(surface, _lerp(BORDER2, (0, 0, 0), 0.35),
                         (rect.left + r, rect.bottom - 2), (rect.right - r, rect.bottom - 2))
        return

    if PANEL_STYLE == 'ghost':
        # No fill at all — the widget sits directly on the page ground, and the
        # only structure is a faint rounded outline. Grouping without boxes:
        # the eye reads the curve, not a change of surface.
        pygame.draw.rect(surface, BORDER, rect, width=1, border_radius=r)
        return

    if PANEL_STYLE == 'glass':
        # A frosted pane laid *on* the ground rather than a box cut into it:
        # a fill only a few percent above BG, a faint rounded edge, and a
        # brighter lip along the top where light would catch. The lift has to
        # stay subtle — past roughly 6% above the ground it stops reading as
        # glass and starts reading as another card.
        pygame.draw.rect(surface, PANEL, rect, border_radius=r)
        pygame.draw.rect(surface, BORDER, rect, width=1, border_radius=r)
        pygame.draw.line(surface, _lerp(BORDER, (255, 255, 255), 0.22),
                         (rect.left + r, rect.top + 1),
                         (rect.right - r, rect.top + 1))
        return

    if PANEL_STYLE == 'heavy':
        # Rugged: a thick bright border and square corners, so the layout
        # still reads through dust, glare and vibration.
        pygame.draw.rect(surface, PANEL, rect, border_radius=r)
        pygame.draw.rect(surface, BORDER2, rect, width=2, border_radius=r)
        return

    if PANEL_STYLE == 'inset':
        # Sunken well — the panel sits below the surrounding surface.
        pygame.draw.rect(surface, INSET, rect, border_radius=r)
        pygame.draw.rect(surface, BORDER, rect, width=1, border_radius=r)
        return

    pygame.draw.rect(surface, PANEL, rect, border_radius=r)
    pygame.draw.rect(surface, BORDER, rect, width=1, border_radius=r)


GROUP_RADIUS = 26
# The region outline is its own token rather than borrowing BORDER2, which
# widgets use for their internal cells (sector boxes, gap tiles, the tyre
# wheels). Sharing one value forced a choice between visible regions and
# invisible cells; a skin can now dim the cells to nothing and keep the
# regions. Defaults to BORDER2 so unskinned dashboards are unchanged.
GROUP_LINE = BORDER2


def chamfer_points(rect: pygame.Rect, cuts) -> list:
    """Corner points of `rect` with each corner cut off at 45°.

    `cuts` is (top-left, top-right, bottom-right, bottom-left) in pixels; a 0
    leaves that corner square. Two points are emitted per corner, so a 0 cut
    simply produces a duplicate point, which fills identically — no branching.

    An angled corner is what stops a container reading as a box: a rectangle
    with four right angles says "box" however soft its fill, while a chamfer
    reads as a cut panel and lets neighbouring regions imply a diagonal flow
    across the screen.
    """
    tl, tr, br, bl = cuts
    l, t, r, b = rect.left, rect.top, rect.right, rect.bottom
    return [
        (l + tl, t), (r - tr, t),      # top edge
        (r, t + tr), (r, b - br),      # right edge
        (r - br, b), (l + bl, b),      # bottom edge
        (l, b - bl), (l, t + tl),      # left edge
    ]


def normalise_cuts(cut) -> tuple:
    """A config's `cut` — a single number or a 4-list — as (tl, tr, br, bl)."""
    if cut is None:
        return (0, 0, 0, 0)
    if isinstance(cut, (int, float)):
        n = max(0, int(cut))
        return (n, n, n, n)
    values = [max(0, int(v)) for v in cut][:4]
    values += [0] * (4 - len(values))
    return tuple(values)


# Which chamfer_points segments make up each side. Each side carries the
# diagonal at both of its ends, so asking for one edge yields a bracket rather
# than a bare line — the corner is what makes it read as part of a region.
_EDGE_SEGMENTS = {
    'top':    ((7, 0), (0, 1), (1, 2)),
    'right':  ((1, 2), (2, 3), (3, 4)),
    'bottom': ((3, 4), (4, 5), (5, 6)),
    'left':   ((5, 6), (6, 7), (7, 0)),
}


GLASS_LIFT = 0.055       # peak fill lift at the top edge, toward TEXT
GLASS_BANDS = 18


def chamfer_span(rect: pygame.Rect, cuts, y: int) -> tuple:
    """Left and right x of the chamfered shape at row `y`.

    Lets a gradient be painted as horizontal bands that follow the cut corners,
    without masking or a per-pixel-alpha surface — both of which the design
    system avoids in a 60 fps loop.
    """
    tl, tr, br, bl = cuts
    left, right = rect.left, rect.right
    from_top = y - rect.top
    from_bottom = rect.bottom - y

    if from_top < tl:
        left = rect.left + (tl - from_top)
    elif from_bottom < bl:
        left = rect.left + (bl - from_bottom)

    if from_top < tr:
        right = rect.right - (tr - from_top)
    elif from_bottom < br:
        right = rect.right - (br - from_bottom)
    return left, right


def draw_chamfered(surface: pygame.Surface, rect: pygame.Rect, colour,
                   cut, fill=None, width: int = 1, glass: bool = False) -> None:
    """Chamfered outline in an explicit colour, with an optional fill.

    The general form of the same device `draw_group` uses. `draw_group` is for
    a dashboard *region* and takes its colour from the skin; this one is for
    the bespoke screens — menu, summary, debrief, pre-session — which need to
    pass a state colour (accent when selected, brighter when hovered) and
    should not each reimplement the geometry.
    """
    cuts = normalise_cuts(cut)
    points = chamfer_points(rect, cuts)

    if glass and fill is None:
        # A pane rather than an outline: a fill a few percent off the ground,
        # brightest along the top edge and fading out downward, with a lit lip
        # where light would catch. A bare 1 px stroke reads as a hard white box
        # on the high-contrast theme, where BORDER is much brighter than it is
        # on charcoal.
        bands = max(2, GLASS_BANDS)
        step = max(1, rect.height // bands)
        for i in range(bands):
            y = rect.top + i * step
            if y >= rect.bottom:
                break
            t = 1.0 - i / bands
            band = _lerp(BG, TEXT, GLASS_LIFT * t * t)
            x0, x1 = chamfer_span(rect, cuts, y)
            h = min(step, rect.bottom - y)
            pygame.draw.rect(surface, band, pygame.Rect(x0, y, x1 - x0, h))
        lip_l, lip_r = rect.left + cuts[0], rect.right - cuts[1]
        pygame.draw.line(surface, _lerp(colour, TEXT, 0.30),
                         (lip_l, rect.top), (lip_r, rect.top))

    if fill is not None:
        if _gfx is not None:
            _gfx.filled_polygon(surface, points, fill)
            _gfx.aapolygon(surface, points, fill)
        else:
            pygame.draw.polygon(surface, fill, points)
    if _gfx is not None and width == 1:
        _gfx.aapolygon(surface, points, colour)
    else:
        pygame.draw.polygon(surface, colour, points, width)


def draw_group(surface: pygame.Surface, rect: pygame.Rect,
               radius: int | None = None, cut=None, fill: bool = True,
               edges=None) -> None:
    """A soft region drawn behind a *set* of widgets (see the ``groups`` key
    in a dashboard config).

    This exists because per-widget panels cannot produce a connected surface:
    a dense layout has a dozen widgets, so a dozen panels is a dozen boxes
    however faint each one is. Grouping instead means four or five large
    regions with the widgets inside them frameless.

    **Deliberately drawn with no outline.** An edge is precisely what makes a
    region read as a box — outlining five groups just trades twelve boxes for
    five. The region is a fill a few percent above the ground and a faint lip
    along the top where light would catch; the eye picks up the area, never a
    frame around it.

    `cut` chamfers the corners (see `chamfer_points`) and is the stronger of
    the two shape controls — angled corners stop a region reading as a
    rectangle in a way that rounding alone never quite manages. Filled through
    gfxdraw so the diagonals are anti-aliased; a chamfer drawn with the plain
    polygon call puts a hard staircase on exactly the edge meant to soften the
    shape. `radius` (plain rounded rect) is the fallback when no cut is given.

    `edges` restricts the outline to named sides (`["top"]`, `["top", "left"]`).
    A region whose neighbour crowds it does not need a full box to be legible —
    one edge is enough to say "these belong together", and dropping the side
    that faces the neighbour removes the collision instead of pushing pixels
    around to avoid it.
    """
    cuts = normalise_cuts(cut)

    if not fill:
        # Stroke only. On a true-black ground a *lighter* region is the one
        # thing that reads as a "panel", so a layout that wants the black left
        # alone outlines its regions instead of filling them.
        if edges:
            _draw_group_edges(surface, rect, cuts, edges, radius)
        elif any(cuts):
            points = chamfer_points(rect, cuts)
            if _gfx is not None:
                _gfx.aapolygon(surface, points, GROUP_LINE)
            else:
                pygame.draw.polygon(surface, GROUP_LINE, points, 1)
        else:
            r = GROUP_RADIUS if radius is None else radius
            pygame.draw.rect(surface, GROUP_LINE, rect, width=1, border_radius=r)
        return

    if any(cuts):
        points = chamfer_points(rect, cuts)
        if _gfx is not None:
            _gfx.filled_polygon(surface, points, PANEL)
            _gfx.aapolygon(surface, points, PANEL)
        else:
            pygame.draw.polygon(surface, PANEL, points)
        lip_l = rect.left + cuts[0]
        lip_r = rect.right - cuts[1]
    else:
        r = GROUP_RADIUS if radius is None else radius
        pygame.draw.rect(surface, PANEL, rect, border_radius=r)
        lip_l, lip_r = rect.left + r, rect.right - r

    pygame.draw.line(surface, _lerp(PANEL, (255, 255, 255), 0.09),
                     (lip_l, rect.top + 1), (lip_r, rect.top + 1))

    if edges:
        _draw_group_edges(surface, rect, cuts, edges, radius)


def _draw_group_edges(surface: pygame.Surface, rect: pygame.Rect, cuts,
                      edges, radius) -> None:
    """Outline only the named sides, chamfers included."""
    points = chamfer_points(rect, cuts)
    wanted = set()
    for side in edges:
        wanted.update(_EDGE_SEGMENTS.get(side, ()))
    for a, b in sorted(wanted):
        p0, p1 = points[a], points[b]
        if p0 == p1:                       # zero-width chamfer on a square corner
            continue
        # pygame.draw.aaline, not gfxdraw — gfxdraw has aapolygon and aacircle
        # but no anti-aliased line primitive.
        pygame.draw.aaline(surface, GROUP_LINE, p0, p1)


def draw_panel2(surface: pygame.Surface, rect: pygame.Rect, radius: int = 6) -> None:
    """Slightly lighter inset panel — for secondary cells, tiles, gap rows."""
    pygame.draw.rect(surface, PANEL2, rect, border_radius=radius)
    pygame.draw.rect(surface, BORDER2, rect, width=1, border_radius=radius)


def draw_bar_h(
    surface: pygame.Surface,
    rect: pygame.Rect,
    fraction: float,
    color: tuple,
    radius: int = 4,
) -> None:
    """Horizontal fill bar — dark inset trough + colored fill from the left."""
    pygame.draw.rect(surface, INSET, rect, border_radius=radius)
    fill_w = int(rect.width * max(0.0, min(1.0, fraction)))
    if fill_w > 0:
        pygame.draw.rect(surface, color,
                         pygame.Rect(rect.left, rect.top, fill_w, rect.height),
                         border_radius=radius)
    pygame.draw.rect(surface, BORDER, rect, width=1, border_radius=radius)


def draw_bar_v(
    surface: pygame.Surface,
    rect: pygame.Rect,
    fraction: float,
    color: tuple,
    radius: int = 4,
) -> None:
    """Vertical fill bar — dark inset trough + colored fill from the bottom."""
    pygame.draw.rect(surface, INSET, rect, border_radius=radius)
    fill_h = int(rect.height * max(0.0, min(1.0, fraction)))
    if fill_h > 0:
        pygame.draw.rect(surface, color,
                         pygame.Rect(rect.left, rect.bottom - fill_h,
                                     rect.width, fill_h),
                         border_radius=radius)


def draw_chip(
    surface: pygame.Surface,
    rect: pygame.Rect,
    text: str,
    font: pygame.font.Font,
    state: tuple | None = None,
    dot: bool = False,
) -> None:
    """
    Draw a status chip/badge.

    state=None → idle (PANEL2 bg, muted text).
    state=CHIP_GREEN/AMBER/BLUE/RED → active (bright bg + soft glow + dark text).
    dot=True → draw a small filled circle before the text.
    """
    r = rect.height // 2

    if state:
        bg_color, fg_color = state
        # Soft glow halo — 2 steps, solid pre-blended rects
        for expand, blend_a in ((5, 0.18), (3, 0.30)):
            gr = pygame.Rect(
                rect.x - expand, rect.y - expand,
                rect.width + expand * 2, rect.height + expand * 2,
            )
            blend = _lerp(PANEL, bg_color, blend_a)
            pygame.draw.rect(surface, blend, gr, border_radius=r + expand)
        pygame.draw.rect(surface, bg_color, rect, border_radius=r)
        text_color = fg_color
    else:
        pygame.draw.rect(surface, PANEL2, rect, border_radius=r)
        pygame.draw.rect(surface, BORDER2, rect, width=1, border_radius=r)
        text_color = TEXT4

    if dot:
        dot_r = max(3, rect.height // 8)
        dot_cx = rect.left + 10 + dot_r
        txt = font.render(text, True, text_color)
        total_w = dot_r * 2 + 6 + txt.get_width()
        left = rect.centerx - total_w // 2
        pygame.draw.circle(surface, text_color, (left + dot_r, rect.centery), dot_r)
        surface.blit(txt, (left + dot_r * 2 + 6, rect.centery - txt.get_height() // 2))
    else:
        txt = font.render(text, True, text_color)
        surface.blit(txt, txt.get_rect(center=rect.center))


def led_glow_color(color: tuple, steps: int = 2) -> list[tuple]:
    """
    Return a list of [outer_glow, inner_glow] colors for a lit LED,
    pre-blended against PANEL. Avoids SRCALPHA in the render loop.
    """
    return [_lerp(PANEL, color, a) for a in (0.20, 0.45)]


def temp_color(temp: float, cold: float = 70.0, hot: float = 115.0) -> tuple:
    """Blue (cold) → GREEN (optimal) → AMBER → RED (hot)."""
    optimal = (cold + hot) / 2.0
    if temp <= cold:
        return BLUE
    if temp <= optimal:
        return _lerp(BLUE, GREEN, (temp - cold) / (optimal - cold))
    if temp <= hot:
        t = (temp - optimal) / (hot - optimal)
        # GREEN → AMBER at 75%, AMBER → RED for last 25%
        if t < 0.75:
            return _lerp(GREEN, AMBER, t / 0.75)
        return _lerp(AMBER, RED, (t - 0.75) / 0.25)
    return RED


def _luminance(c: tuple) -> float:
    """Perceived luminance (0–255) of an RGB tuple."""
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def on_panel(color: tuple) -> tuple:
    """Adapt a bright accent so small text drawn in it stays legible on the
    current PANEL. On dark themes the accent is returned unchanged; on a light
    PANEL (e.g. the Light theme) it is darkened enough to read on white.

    Use for accent-coloured *text* sitting on a panel (URLs, active labels).
    Accent *fills* — with dark ink drawn on top — should stay bright, so do
    not wrap those."""
    if _luminance(PANEL) < 128:
        return color
    return _lerp(color, (0, 0, 0), 0.55)


def _lerp(a: tuple, b: tuple, t: float) -> tuple:
    """Linear interpolation between two RGB tuples."""
    return (
        max(0, min(255, int(a[0] + (b[0] - a[0]) * t))),
        max(0, min(255, int(a[1] + (b[1] - a[1]) * t))),
        max(0, min(255, int(a[2] + (b[2] - a[2]) * t))),
    )
