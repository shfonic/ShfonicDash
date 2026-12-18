"""Font-loading helpers shared by all widgets.

Typography is the one part of a dashboard *skin* (see skins.py) that cannot
be swapped at render time: every widget builds its fonts once in its
constructor. So the active **family** is a module-level setting the dashboard
sets *before* instantiating its widgets — `set_family()` — rather than
something pushed around the render loop like the palette.
"""
import os
import pygame

_FONTS_DIR = os.path.join(os.path.dirname(__file__), '..', 'fonts')

# Cache loaded fonts so the same file isn't opened repeatedly.
# Keyed by (family, role, size) — one skin's numerals must never be served
# from another's cache entry.
_cache: dict[tuple, pygame.font.Font] = {}


def clear_cache() -> None:
    """Drop all cached fonts.

    Cached Font objects die with pygame.quit() — using one after a
    re-init crashes the interpreter. The app never re-inits pygame, but
    tests that cycle init()/quit() must call this after re-initialising.
    """
    _cache.clear()

# ── Saira Semi Condensed — main numeric readouts (gear, speed, RPM, lap times)
_DISPLAY_FILES = [
    'SairaSemiCondensed-Bold.ttf',
    'SairaSemiCondensed-SemiBold.ttf',
]
_DISPLAY_SYSTEM = ['impact', 'arial narrow', 'helvetica neue', 'roboto condensed']

# ── Saira — labels, chips, secondary text
_UI_FILES = [
    'Saira-Variable.ttf',
    'SairaSemiCondensed-SemiBold.ttf',
]
_UI_SYSTEM = ['helvetica neue', 'arial', 'roboto', 'ubuntu', 'sans-serif']

# ── DSEG — legacy 7-segment style (kept for fallback / retro widgets)
_DIGITAL_FILES = ['DSEG14Classic-Regular.ttf', 'DSEG7Classic-Bold.ttf']
_DIGITAL_SYSTEM = ['ds-digital', 'digital-7', 'courier new']

# ── Serif — printed dial numerals on a classic instrument face. No serif is
# bundled (the repo ships only Saira + DSEG), so this role leads with system
# faces — Georgia/Times on the Mac, DejaVu/Liberation on the Pi — and falls
# back to Saira so a host with neither still renders something sane.
_SERIF_SYSTEM = ['georgia', 'times new roman', 'dejavu serif', 'liberation serif',
                 'freeserif', 'serif']

# ── Families ─────────────────────────────────────────────────────────────────
# A family maps the three loader roles (display / ui / digital) onto font
# candidates. `prefer_system` flips the search order for that role so a family
# can reach for a system face ahead of the bundled ones.
FAMILIES: dict[str, dict] = {
    # The house style — every dashboard that predates skins uses this.
    'default': {
        'display': {'files': _DISPLAY_FILES, 'system': _DISPLAY_SYSTEM, 'bold': True},
        'ui':      {'files': _UI_FILES,      'system': _UI_SYSTEM},
        'digital': {'files': _DIGITAL_FILES, 'system': _DIGITAL_SYSTEM},
    },
    # Classic road car — printed serif numerals on a dial face, lighter
    # labels. Never condensed: a 1960s speedo has room to breathe.
    'classic': {
        'display': {'files': ['SairaSemiCondensed-SemiBold.ttf'],
                    'system': _SERIF_SYSTEM, 'prefer_system': True},
        'ui':      {'files': ['Saira-Variable.ttf'], 'system': _SERIF_SYSTEM,
                    'prefer_system': True},
        'digital': {'files': _DIGITAL_FILES, 'system': _DIGITAL_SYSTEM},
    },
    # Tuner / retro — segment numerals for the big readouts, but plain
    # labels: DSEG renders letters poorly and captions must stay readable.
    # 14-segment, not 7: the display role also draws lap times, and DSEG7
    # has no glyph for ':' or a minus sign, which mangles "1:31.80" and
    # every negative delta.
    'segment': {
        'display': {'files': ['DSEG14Classic-Regular.ttf'], 'system': _DIGITAL_SYSTEM,
                    'subst': True},
        'ui':      {'files': _UI_FILES, 'system': _UI_SYSTEM},
        'digital': {'files': _DIGITAL_FILES, 'system': _DIGITAL_SYSTEM, 'subst': True},
    },
    # GT — the Claude Design GT boards: Barlow figures, Barlow Semi Condensed
    # captions. Both OFL (licence in fonts/Barlow-OFL.txt). Saira stays behind
    # each as the fallback, since it is the nearest bundled face.
    'gt': {
        'display': {'files': ['Barlow-SemiBold.ttf'] + _DISPLAY_FILES,
                    'system': _DISPLAY_SYSTEM},
        'heavy':   {'files': ['Barlow-Bold.ttf'] + _DISPLAY_FILES,
                    'system': _DISPLAY_SYSTEM, 'bold': True},
        'ui':      {'files': ['BarlowSemiCondensed-SemiBold.ttf'] + _UI_FILES,
                    'system': _UI_SYSTEM},
        'light':   {'files': ['BarlowSemiCondensed-Medium.ttf'] + _UI_FILES,
                    'system': _UI_SYSTEM},
        'digital': {'files': _DIGITAL_FILES, 'system': _DIGITAL_SYSTEM},
    },
}

# Roles a family may leave out, and the role that stands in for each. Only the
# GT family draws a separate heavy (gear, banner) and light (unit suffix) cut.
_ROLE_FALLBACK = {'heavy': 'display', 'light': 'ui'}

DEFAULT_FAMILY = 'default'
_family = DEFAULT_FAMILY


def set_family(name: str | None) -> None:
    """Select the font family used by subsequently *constructed* widgets.

    Has no effect on widgets that already exist — they hold their fonts.
    An unknown name (or None) falls back to the house family rather than
    raising, so a typo in a config costs character, not a crash.
    """
    global _family
    _family = name if name in FAMILIES else DEFAULT_FAMILY


def current_family() -> str:
    return _family


def _load_role(role: str, size: int) -> pygame.font.Font:
    family = FAMILIES.get(_family, FAMILIES[DEFAULT_FAMILY])
    spec = (family.get(role)
            or family.get(_ROLE_FALLBACK.get(role, role))
            or FAMILIES[DEFAULT_FAMILY][_ROLE_FALLBACK.get(role, role)])
    files = spec.get('files', [])
    system = spec.get('system', [])
    bold = spec.get('bold', False)

    subst = spec.get('subst', False)

    sources = [('system', system), ('files', files)] if spec.get('prefer_system') \
        else [('files', files), ('system', system)]

    for kind, names in sources:
        for name in names:
            font = (_try_file(name, size, subst) if kind == 'files'
                    else _try_system(name, size, bold))
            if font is not None:
                return font
    return pygame.font.SysFont(None, size, bold=bold)


# DSEG draws a fixed set of segment glyphs and has no U+2212 minus. The house
# style uses one for negative deltas, so a segment-family dashboard would show
# tofu on every lap the driver is up on their best — map it to the hyphen the
# face does have instead.
_SEGMENT_SUBST = str.maketrans({'−': '-', '–': '-', '—': '-'})


class _SubstFont(pygame.font.Font):
    """Font that rewrites characters its face cannot draw before rendering."""

    def render(self, text, antialias, color, background=None):
        text = text.translate(_SEGMENT_SUBST)
        if background is None:
            return super().render(text, antialias, color)
        return super().render(text, antialias, color, background)

    def size(self, text):
        return super().size(text.translate(_SEGMENT_SUBST))


def _try_file(fname: str, size: int, subst: bool = False) -> pygame.font.Font | None:
    path = os.path.join(_FONTS_DIR, fname)
    if os.path.isfile(path):
        try:
            return (_SubstFont if subst else pygame.font.Font)(path, size)
        except Exception:
            pass
    return None


def _try_system(name: str, size: int, bold: bool) -> pygame.font.Font | None:
    match = pygame.font.match_font(name, bold=bold)
    if match:
        try:
            return pygame.font.Font(match, size)
        except Exception:
            pass
    return None


def load_display(size: int) -> pygame.font.Font:
    """Large numeric readouts, in the active family."""
    key = (_family, 'display', size)
    if key not in _cache:
        _cache[key] = _load_role('display', size)
    return _cache[key]


def load_ui(size: int) -> pygame.font.Font:
    """Labels, chips, secondary text, in the active family."""
    key = (_family, 'ui', size)
    if key not in _cache:
        _cache[key] = _load_role('ui', size)
    return _cache[key]


def load_heavy(size: int) -> pygame.font.Font:
    """The heaviest figure cut — the gear digit, alert banners. Falls back to
    the display role in families that have no separate one."""
    key = (_family, 'heavy', size)
    if key not in _cache:
        _cache[key] = _load_role('heavy', size)
    return _cache[key]


def load_light(size: int) -> pygame.font.Font:
    """A lighter caption cut — unit suffixes beside a figure. Falls back to
    the ui role in families that have no separate one."""
    key = (_family, 'light', size)
    if key not in _cache:
        _cache[key] = _load_role('light', size)
    return _cache[key]


def load_digital(size: int) -> pygame.font.Font:
    """DSEG 7-segment style — retro widgets and the bespoke dashboards."""
    key = (_family, 'digital', size)
    if key not in _cache:
        _cache[key] = _load_role('digital', size)
    return _cache[key]


def load_system(size: int) -> pygame.font.Font:
    """Plain system font — use load_ui() for new widgets."""
    key = ('system', size)
    if key not in _cache:
        _cache[key] = pygame.font.SysFont(None, size)
    return _cache[key]
