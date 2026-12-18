"""Per-car dashboard choices — which **theme** each car class uses, and
which race view (the DASHBOARDS screen on the game menu).

A theme is a family of layouts (Cockpit, Tiles, …) with a layout for every
session; the session picks the layout within it. Choosing per session let a
driver pick combinations nobody wants — a hotlap board for a race — and made
a second choice for the rim, which simply follows the theme here.

Stored in config.json, keyed by car class (resolution works per class):

    "dashboards": {
        "formula1": {"theme": "Tiles", "race_view": "formula1_raceboard"}
    }

`theme` is a family name; absent means AUTOMATIC — `DEFAULT_THEME` (Tiles)
where the class has layouts in it, otherwise the class's own default
layouts. `race_view` is a config stem — which of the theme's race layouts a
race opens with (Race, Race + Spotter, Track Map, Endurance…); it applies
only while it belongs to the theme in use, so changing theme never strands
the driver on another family's race screen. Anything stale — a theme with no
layouts, a deleted stem — falls through in silence to the automatic choice.

Before v0.165.0 the block held per-session picks ("race": stem, "rim:race":
stem); those are read as a theme (the race pick's family) and race view, and
dropped the next time the block is saved.

Pure standard library: no pygame, so it can be unit-tested headlessly and is
importable from anywhere the manager is.
"""

import json
import os

_CONFIGS_DIR = os.path.join(os.path.dirname(__file__), '..', 'dashboard',
                            'configs')
_RIM_DIR = os.path.join(_CONFIGS_DIR, 'rim')

SESSION_LABELS = {
    "race": "RACE", "qualifying": "QUALIFYING",
    "practice": "PRACTICE", "hotlap": "HOTLAP / TIME TRIAL",
}

_ALL_SESSIONS = ("race", "qualifying", "practice", "hotlap")

# What each game actually produces: the classes its telemetry source can
# report, and the session types it can be in. Mock-only classes (gt3, gt4)
# are deliberately absent — a choice for a car no game ever sends would be a
# setting that does nothing. Forza reports every session as a race; GT7 only
# tells race (a lap count) from anything else.
GAMES = {
    "f1_25": {
        "sessions": _ALL_SESSIONS,
        "classes": [("formula1", "F1"), ("formula1_2026", "F1 2026 CARS"),
                    ("f2", "F2"), ("formula1_classic", "CLASSIC F1")],
    },
    "f1_17": {
        "sessions": _ALL_SESSIONS,
        "classes": [("formula1_2017", "F1 2017"),
                    ("formula1_classic", "CLASSIC F1")],
    },
    "pcars2": {
        "sessions": _ALL_SESSIONS,
        # GT classes from the player's PC2 class name (v0.158.0); every
        # other car is "pcars2".
        "classes": [("gt3", "GT3"), ("gt4", "GT4"), ("gte", "GTE"),
                    ("pcars2", "ALL CARS"),
                    ("lcd", "FORMULA ROOKIE / KART")],
    },
    "fh6": {
        "sessions": ("race",),
        "classes": [("fh6", "ALL CARS"), ("delorean", "DELOREAN DMC-12"),
                    ("classic", "CLASSIC ROAD CARS"), ("tuner", "TUNERS"),
                    ("hypercar", "HYPERCARS"), ("rally", "RALLY")],
    },
    "fm": {
        # Data Out has no session type; the driver picks one (v0.146.0).
        "sessions": _ALL_SESSIONS,
        # Race classes from telemetry/forza_classes.py (v0.148.0), then the
        # road-car archetypes; "fm" is every car not otherwise classed.
        "classes": [("gt3", "GT3"), ("gt4", "GT4"), ("gte", "GTE / GTLM"),
                    ("prototype", "PROTOTYPE"), ("touring", "TOURING / TCR"),
                    ("supercars", "SUPERCARS"), ("trans_am", "TRANS AM"),
                    ("nascar", "NASCAR"), ("indycar", "INDYCAR"),
                    ("fm", "ROAD / OTHER"), ("delorean", "DELOREAN DMC-12"),
                    ("classic", "CLASSIC ROAD CARS"), ("tuner", "TUNERS"),
                    ("hypercar", "HYPERCARS"), ("rally", "RALLY")],
    },
    "gt7": {
        "sessions": ("race", "practice"),
        "classes": [("gt7", "ALL CARS")],
    },
}


def picks(config: dict) -> dict:
    """The whole `dashboards` block (class → entry)."""
    block = config.get("dashboards")
    return block if isinstance(block, dict) else {}


def _class_configs(car_class: str, rim: bool = False) -> list:
    from core.dashboard_manager import _CONFIGS_DIR, _RIM_DIR, _scan_class
    return _scan_class(car_class, _RIM_DIR if rim else _CONFIGS_DIR)


def entry(block: dict, car_class: str) -> dict:
    """{"theme": family or None, "race_view": stem or None} for a class,
    reading a pre-v0.165.0 per-session entry as its race pick's family."""
    raw = (block or {}).get(car_class)
    if not isinstance(raw, dict):
        return {"theme": None, "race_view": None}
    theme = raw.get("theme") if isinstance(raw.get("theme"), str) else None
    view = raw.get("race_view") if isinstance(raw.get("race_view"), str) else None
    if theme is None and view is None and len(themes(car_class)) > 1:
        legacy = next((raw[k] for k in ("race", "qualifying", "hotlap", "practice")
                       if isinstance(raw.get(k), str)), None)
        if legacy:
            path = os.path.join(_CONFIGS_DIR, f"{legacy}.json")
            if os.path.isfile(path):
                theme = layout_family(path) or None
                if isinstance(raw.get("race"), str):
                    view = raw["race"]
    return {"theme": theme or None, "race_view": view or None}


def _save_entry(config: dict, car_class: str, theme, view, save: bool) -> None:
    block = dict(picks(config))
    new = {k: v for k, v in (("theme", theme), ("race_view", view)) if v}
    if new:
        block[car_class] = new
    else:
        block.pop(car_class, None)
    if block:
        config["dashboards"] = block
    else:
        config.pop("dashboards", None)
    if save:
        from core import config_store
        config_store.save(config)


def set_theme(config: dict, car_class: str, theme: str | None,
              save: bool = True) -> None:
    """Choose a theme; None goes back to AUTOMATIC. The race view is kept
    (it simply stops applying if it is another family's)."""
    e = entry(picks(config), car_class)
    _save_entry(config, car_class, theme, e["race_view"], save)


def set_race_view(config: dict, car_class: str, stem_: str | None,
                  save: bool = True) -> None:
    """Choose the race view; None goes back to the theme's main race layout."""
    e = entry(picks(config), car_class)
    _save_entry(config, car_class, e["theme"], stem_, save)


# The theme a car uses until the driver chooses one (v0.166.0), where it has
# layouts in it; other cars keep their own automatic layouts.
DEFAULT_THEME = "Tiles"


def default_theme(car_class: str) -> str | None:
    return DEFAULT_THEME if DEFAULT_THEME in themes(car_class) else None


def themes(car_class: str) -> list:
    """The families this class has layouts in, in FAMILIES order."""
    fams = {layout_family(p) for p in _class_configs(car_class)} - {""}
    return [f for f in FAMILIES if f in fams] + sorted(fams - set(FAMILIES))


def _sessions_of(path: str) -> tuple:
    """The sessions a layout is its family's **main** layout for: its
    `sessions` key, else the session its file name ends in."""
    if path not in _meta:
        _layout_meta(path)
    listed = _meta[path].get("sessions")
    if listed:
        return tuple(listed)
    suffix = stem(path).rsplit("_", 1)[-1]
    return (suffix,) if suffix in _ALL_SESSIONS else ()


def race_views(car_class: str, theme: str) -> list:
    """The theme's race layouts, its main race layout first."""
    paths = [p for p in _class_configs(car_class)
             if layout_family(p) == theme and "race" in made_for(p)]
    return sorted(paths, key=lambda p: ("race" not in _sessions_of(p),
                                        _purpose_rank(p)))


# The nearest session whose layout a theme lends when it has none for this one
# (the manager's own fallback order).
_SIBLINGS = {"hotlap": ("practice", "qualifying", "race"),
             "practice": ("hotlap", "qualifying", "race"),
             "qualifying": ("practice", "hotlap", "race"),
             "race": ("qualifying", "practice", "hotlap")}


def theme_path(block: dict, car_class: str, session_type: str, theme: str = None,
               rim: bool = False) -> str | None:
    """The layout the class's theme (or `theme`, for the AUTOMATIC preview)
    gives this session — the rim version with `rim` — or None to let the
    automatic choice stand."""
    e = entry(block, car_class)
    theme = theme or e["theme"] or default_theme(car_class)
    if not theme:
        return None
    pool = [p for p in _class_configs(car_class) if layout_family(p) == theme]
    if not pool and theme != default_theme(car_class):
        # A theme this car has no layouts in (stale, or removed): the
        # default theme, as if nothing had been chosen.
        theme = default_theme(car_class)
        pool = [p for p in _class_configs(car_class) if layout_family(p) == theme]
    if not pool:
        return None
    chosen = None
    if session_type == "race" and e["race_view"]:
        chosen = next((p for p in pool if stem(p) == e["race_view"]), None)
    if chosen is None:
        for s in (session_type,) + _SIBLINGS.get(session_type, ()):
            chosen = next((p for p in pool if s in _sessions_of(p)), None)
            if chosen:
                break
    if chosen is None:
        return None
    if rim:
        # The theme's rim version of that layout, else its main rim layout
        # for the session; None leaves the rim set's automatic choice.
        rims = {stem(p): p for p in _class_configs(car_class, rim=True)
                if layout_family(p) == theme}
        if stem(chosen) in rims:
            return rims[stem(chosen)]
        for s in (session_type,) + _SIBLINGS.get(session_type, ()):
            hit = next((p for p in rims.values() if s in _sessions_of(p)), None)
            if hit:
                return hit
        return None
    return chosen


_meta: dict = {}


def _layout_meta(path: str) -> dict:
    """{name, description} from a config, cached per path."""
    if path not in _meta:
        try:
            with open(path) as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            cfg = {}
        name = cfg.get("name") or os.path.splitext(os.path.basename(path))[0]
        # The rim set names itself "<name> · Rim"; inside a column already
        # headed WITH RIM that suffix is noise.
        sessions = cfg.get("sessions")
        _meta[path] = {"name": name.replace(" · Rim", ""),
                       "description": cfg.get("description") or "",
                       "sessions": (tuple(sessions) if isinstance(sessions, list)
                                    else ())}
    return _meta[path]


def layout_name(path: str) -> str:
    """A config's display name (its JSON `name`), e.g. "Tiles · Race"."""
    return _layout_meta(path)["name"]


def layout_description(path: str) -> str:
    """The config's one-line description of what is on it, or ""."""
    return _layout_meta(path)["description"]


# The families, in the order the picker lists them. A name is
# "Family · Purpose"; a name without the separator (a car archetype such as
# "Classic") belongs to no family and is listed after them.
FAMILIES = ("Cockpit", "Tiles")
_SEP = " · "


def layout_family(path: str) -> str:
    name = layout_name(path)
    return name.split(_SEP, 1)[0] if _SEP in name else ""


def layout_title(path: str) -> str:
    """The name without its family — the card's own title."""
    name = layout_name(path)
    return name.split(_SEP, 1)[1] if _SEP in name else name


# Which session types a layout is made for, by the last part of its stem.
# Alternate views count as the session they are a view of.
_FOR_SESSION = {
    "race": ("race",), "spotter": ("race",), "overview": ("race",),
    "raceboard": ("race",), "endurance": ("race",), "hero": ("race",),
    "qualifying": ("qualifying",), "qualiboard": ("qualifying",),
    "practice": ("practice",), "hotlap": ("hotlap",),
    "hotlapboard": ("hotlap", "practice"), "practiceboard": ("practice",),
    "enduranceboard": ("race",), "default": _ALL_SESSIONS,
}


# Card order inside a family once the session's own layouts are first.
_PURPOSE_ORDER = ("race", "raceboard", "hero", "spotter", "overview", "endurance",
                  "enduranceboard", "qualifying", "qualiboard", "practice",
                  "practiceboard", "hotlap", "hotlapboard", "default")


def _purpose_rank(path: str) -> int:
    suffix = stem(path).rsplit("_", 1)[-1]
    return _PURPOSE_ORDER.index(suffix) if suffix in _PURPOSE_ORDER else len(_PURPOSE_ORDER)


def made_for(path: str) -> tuple:
    return _FOR_SESSION.get(stem(path).rsplit("_", 1)[-1], ())


def picker_groups(paths: list, session_type: str) -> list:
    """[(family heading or "", [paths])] in picker order: the families in
    FAMILIES order, then layouts with none. Inside a group, the layouts
    made for `session_type` come first; otherwise the given order holds."""
    groups: dict = {}
    for p in paths:
        groups.setdefault(layout_family(p), []).append(p)
    order = [f for f in FAMILIES if f in groups]
    order += sorted(f for f in groups if f not in FAMILIES and f)
    if "" in groups:
        order.append("")
    out = []
    for fam in order:
        items = sorted(groups[fam], key=lambda p: (session_type not in made_for(p),
                                                   _purpose_rank(p)))
        out.append((fam, items))
    return out


# One line per theme for its card in the picker.
FAMILY_DESCRIPTIONS = {
    "Cockpit": "The original layouts: rev arc, tyre car and hero delta",
    "Tiles": "Outlined tiles with big figures, in the GT and F1 boards' look",
}


_PREVIEWS_DIR = os.path.join(os.path.dirname(__file__), '..', 'dashboard',
                             'previews')


def preview_path(path: str) -> str:
    """Where the layout's thumbnail lives — `dashboard/previews/<stem>.png`,
    `previews/rim/<stem>.png` for the rim set. Written by
    take_screenshots.py; the file may be missing on a hand-made config."""
    rim = os.path.basename(os.path.dirname(os.path.abspath(path))) == "rim"
    return os.path.join(_PREVIEWS_DIR, *(["rim"] if rim else []),
                        stem(path) + ".png")


def stem(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]
