"""Wheel force-feedback settings crib sheet (personal feature, off by default).

The wheel holds five on-board profiles; the driver plays more games than that,
so every game outside those five has to be dialled in by hand each time. This
is the sheet you read while doing it — in the cockpit, where the Pi already is.

Two layers, deliberately:

  * **Shipped reference** — `wheel_rs50_xbox.json`, the manufacturer's table
    (plus corrections where the manufacturer's page has gone stale). Owned by
    the repo, replaced wholesale by a `git pull`, never written by the app.
  * **Personal layer** — the `wheel` block in `config.json`: which games are
    currently loaded into the five wheel slots, per-game overrides of the
    published values, notes, and games the manufacturer never listed at all.
    Owned by the driver, and untouched by a `git pull`.

Keeping them apart is the whole point. The published numbers are a starting
point that goes out of date (the F1 25 angle already has); what you actually
run, and what you have on the wheel right now, is personal data that must not
be clobbered when the reference is refreshed.

The personal layer's shape (all keys optional)::

    "wheel": {
      "slots": {"F1 25": 1, "Forza Horizon 6": 2},   # game name -> slot 1..5
      "favourites": ["F1 25", "Wreckfest"],           # games the driver owns
      "games": [                                      # additions + overrides,
        {"name": "GRID Autosport", "mode": "RS",      # matched by name
         "filter": "6", "dampener": "40", "tf_audio": "",
         "angle": "900", "note": "Not on Logitech's list — my own settings."},
        {"name": "Assetto Corsa Competizione", "filter": "5"}   # override one field
      ]
    }

An entry whose name matches the shipped table overrides just the fields it
names; an entry with a new name is a new game. `favourites` is the driver
saying "this one is mine": the table lists every game the manufacturer
publishes and most of them are games you don't own, so your own rise to the
top of the sheet and the rest sink below them. Pure standard library, no
pygame — so the renderer is testable and could be reused by the web companion.
"""

import json
import logging
import os

log = logging.getLogger(__name__)

_DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "wheel_rs50_xbox.json")

# Wheel profile slots. The count is the constraint the whole feature exists for.
SLOTS = 5

_VALUE_FIELDS = ("mode", "filter", "dampener", "tf_audio", "angle")


def _load_reference() -> dict:
    try:
        with open(_DATA_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        log.exception("wheel: cannot read the reference table")
        return {}


def fields(reference=None) -> list:
    """(key, label) pairs in display order, from the reference table."""
    ref = reference if reference is not None else _load_reference()
    labels = ref.get("field_labels") or {}
    keys = ref.get("fields") or list(_VALUE_FIELDS)
    return [(k, labels.get(k, k.upper())) for k in keys]


def meta(reference=None) -> dict:
    """Provenance for the reference table — wheel, platform, source, date."""
    ref = reference if reference is not None else _load_reference()
    return {k: ref.get(k, "") for k in ("wheel", "platform", "source", "captured")}


def _personal(config) -> dict:
    block = (config or {}).get("wheel")
    return block if isinstance(block, dict) else {}


def slots(config) -> dict:
    """{game name: slot number} for the games currently on the wheel."""
    raw = _personal(config).get("slots")
    if not isinstance(raw, dict):
        return {}
    out = {}
    for name, slot in raw.items():
        try:
            slot = int(slot)
        except (TypeError, ValueError):
            continue
        if 1 <= slot <= SLOTS:
            out[str(name)] = slot
    return out


def favourites(config) -> list:
    """Game names the driver has marked as their own.

    The sheet carries the manufacturer's whole list, and most of it is games
    you don't own — those never need dialling in at all, so a favourite is
    simply "this one is mine" and sorts above the rest.
    """
    raw = _personal(config).get("favourites")
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    for name in raw:
        name = str(name).strip()
        if name and name not in out:
            out.append(name)
    return out


def games(config, reference=None) -> list:
    """The full sheet: shipped rows with personal overrides applied, plus the
    driver's own additions. Sorted so the games that need dialling in come
    first — that is the question the sheet exists to answer — and alphabetically
    within each group.

    Each row: {name, mode, filter, dampener, tf_audio, angle, note, slot,
    favourite (bool — one of the driver's own games), custom (bool — not in
    the shipped table), overridden (bool)}.
    """
    ref = reference if reference is not None else _load_reference()
    rows = {}
    order = []
    for entry in ref.get("games") or []:
        name = (entry.get("name") or "").strip()
        if not name:
            continue
        row = {k: str(entry.get(k, "") or "") for k in _VALUE_FIELDS}
        row.update(name=name, note=str(entry.get("note", "") or ""),
                   custom=False, overridden=False)
        rows[name] = row
        order.append(name)

    for entry in _personal(config).get("games") or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        row = rows.get(name)
        if row is None:
            row = {k: "" for k in _VALUE_FIELDS}
            row.update(name=name, note="", custom=True, overridden=False)
            rows[name] = row
            order.append(name)
        for key in _VALUE_FIELDS:
            if key in entry and str(entry[key] or "") != row[key]:
                row[key] = str(entry[key] or "")
                if not row["custom"]:
                    row["overridden"] = True
        if entry.get("note"):
            row["note"] = str(entry["note"])

    assigned = slots(config)
    mine = set(favourites(config))
    out = []
    for name in order:
        row = rows[name]
        row["slot"] = assigned.get(name, 0)
        row["favourite"] = name in mine
        out.append(row)
    missing = mine - set(rows)
    if missing:
        # A favourite is matched by name, so a typo is a game that silently
        # never rises. Say so rather than leaving it to be noticed by eye.
        log.debug("wheel: favourites not on the sheet: %s", ", ".join(sorted(missing)))
    # Unassigned first (those are the ones you have to type in), your own
    # games at the very top of them, and the five on the wheel last.
    out.sort(key=lambda r: (2 if r["slot"] else (0 if r["favourite"] else 1),
                            r["slot"], r["name"].lower()))
    return out


def set_slot(config, name: str, slot: int) -> dict:
    """Put a game in a wheel slot (0 clears it) and persist.

    A slot holds exactly one game, so assigning one evicts whatever was in it —
    that mirrors the wheel itself, where saving over slot 3 is how you lose what
    was there. Returns the updated config.
    """
    block = dict(_personal(config))
    current = dict(slots(config))
    if slot:
        for other, taken in list(current.items()):
            if taken == slot:
                del current[other]
        current[name] = int(slot)
    else:
        current.pop(name, None)
    block["slots"] = current
    config["wheel"] = block
    from core import config_store
    config_store.save(config)
    return config


def set_favourite(config, name: str, on: bool) -> dict:
    """Mark a game as the driver's own (or stop doing so) and persist.

    Unlike a slot there is no limit and nothing is evicted — owning one more
    game costs nobody else their place. Returns the updated config.
    """
    block = dict(_personal(config))
    current = [n for n in favourites(config) if n != name]
    if on:
        current.append(name)
    block["favourites"] = current
    config["wheel"] = block
    from core import config_store
    config_store.save(config)
    return config
