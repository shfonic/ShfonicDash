"""What's new — a card on the game menu after an update that changes what
the driver sees.

Most releases are fixes and say nothing. One that changes the experience —
a new default dashboard, say — gets an entry in ``whats_new.json``: a few
lines written for drivers (the CHANGELOG is written for whoever maintains the
code), an optional action button and an optional dashboard preview.

When it shows (``pending``):

  * once, the first time the menu opens on a version with unseen entries;
    every entry newer than the last one seen, newest first, capped;
  * never on a fresh install — nothing changed for a driver who has never
    driven, so the current version is recorded as seen in silence. "Fresh"
    means no session files in ``logs/``; a driver updating into this feature
    has no record of what they have seen, so they get the latest entry.

``config.json`` keeps ``whats_new_seen`` — the newest version shown. The
version label at the foot of the menu reopens the latest notes any time.

The logic is pure standard library and unit-tested; ``run_card`` draws.
"""

import json
import os

_FILE = os.path.join(os.path.dirname(__file__), "whats_new.json")
SEEN_KEY = "whats_new_seen"
MAX_ITEMS = 4


def _vt(version: str) -> tuple:
    try:
        return tuple(int(p) for p in str(version).split("."))
    except ValueError:
        return ()


def load(path: str = _FILE) -> list:
    """Every entry, newest first. A missing or broken file is no notes."""
    try:
        with open(path) as f:
            entries = json.load(f)
    except (OSError, ValueError):
        return []
    entries = [e for e in entries if isinstance(e, dict) and _vt(e.get("version"))]
    return sorted(entries, key=lambda e: _vt(e["version"]), reverse=True)


def pending(config: dict, current: str, has_history: bool,
            entries: list = None) -> list:
    """The entries to show now, newest first ([] for none)."""
    entries = load() if entries is None else entries
    entries = [e for e in entries if _vt(e["version"]) <= _vt(current)]
    if not entries:
        return []
    seen = config.get(SEEN_KEY)
    if not seen:
        return entries[:1] if has_history else []
    return [e for e in entries if _vt(e["version"]) > _vt(seen)]


def mark_seen(config: dict, current: str, save: bool = True) -> None:
    config[SEEN_KEY] = current
    if save:
        from core import config_store
        config_store.save(config)


def items(entries: list) -> list:
    """The bullets across `entries`, newest first, capped at MAX_ITEMS."""
    out = []
    for e in entries:
        for it in e.get("items", []):
            if isinstance(it, dict) and it.get("head"):
                out.append(it)
    return out[:MAX_ITEMS]


def has_history(logs_dir: str) -> bool:
    try:
        return any(n.endswith(".csv") for n in os.listdir(logs_dir))
    except OSError:
        return False


# ── The card ─────────────────────────────────────────────────────────────────

# A tap must land on the button it began on, and taps are ignored for a
# moment after the card appears: it comes up as the menu does, often under a
# finger already on the glass.
_TAP_GUARD_S = 0.4


def run_card(screen, entries: list, flip: bool = False) -> str:
    """Show the card until it is answered. Returns "action" (the entry's
    button), "ok" or "quit"."""
    import time

    import pygame

    from core.flip import flip_pos, flip_surface

    shown = time.monotonic()
    action = next((e.get("action") for e in entries if e.get("action")), None)
    preview = next((e.get("preview") for e in entries if e.get("preview")), None)
    pressed = None
    clock = pygame.time.Clock()
    while True:
        buttons = _buttons(action)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return "quit"
            if event.type == pygame.KEYDOWN and event.key in (pygame.K_ESCAPE,
                                                              pygame.K_RETURN):
                return "ok"
            if time.monotonic() - shown < _TAP_GUARD_S:
                continue
            if event.type == pygame.MOUSEBUTTONDOWN:
                pos = flip_pos(event.pos, flip)
                pressed = next((k for k, r in buttons.items() if r.collidepoint(pos)),
                               None)
            elif event.type == pygame.MOUSEBUTTONUP:
                pos = flip_pos(event.pos, flip)
                hit = next((k for k, r in buttons.items() if r.collidepoint(pos)), None)
                if hit and hit == pressed:
                    return hit
                pressed = None
        _draw(screen, entries, preview, buttons, pressed, action)
        flip_surface(screen, flip)
        pygame.display.flip()
        clock.tick(30)


def _buttons(action) -> dict:
    import pygame
    ok = pygame.Rect(800 - 24 - 200, 480 - 24 - 56, 200, 56)
    out = {"ok": ok}
    if action == "dashboards":
        out["action"] = pygame.Rect(ok.x - 16 - 220, ok.y, 220, 56)
    return out


_ACTION_LABELS = {"dashboards": "DASHBOARDS"}


def _draw(screen, entries, preview, buttons, pressed, action=None) -> None:
    import pygame

    from core.dashboards_browser import _wrap
    from dashboard.widgets import design_system as DS
    from dashboard.widgets.fonts import load_ui

    screen.fill(DS.BG)
    hdr = load_ui(22).render("WHAT'S NEW", True, DS.TEXT)
    screen.blit(hdr, (24, 22))
    ver = load_ui(14).render(f"v{entries[0]['version']}", True, DS.TEXT3)
    screen.blit(ver, (24 + hdr.get_width() + 14,
                      22 + hdr.get_height() - ver.get_height() - 2))
    pygame.draw.line(screen, DS.BORDER, (0, 64), (800, 64))

    # The preview on the right, at twice the picker's size.
    text_w = 800 - 48
    if preview:
        from core import dashboard_prefs as prefs
        from core.dashboard_manager import _CONFIGS_DIR
        try:
            img = pygame.image.load(prefs.preview_path(
                os.path.join(_CONFIGS_DIR, f"{preview}.json")))
            img = pygame.transform.smoothscale(img, (336, 202))
            r = img.get_rect(topright=(800 - 24, 84))
            screen.blit(img, r)
            pygame.draw.rect(screen, DS.BORDER, r, width=1)
            text_w = r.x - 24 - 24
        except (pygame.error, FileNotFoundError, OSError):
            pass

    f_head, f_text = load_ui(19), load_ui(15)
    y = 86
    bottom = 480 - 24 - 56 - 16
    for it in items(entries):
        if y > bottom - 40:
            break
        pygame.draw.rect(screen, DS.AMBER, (24, y + 7, 6, 6))
        h = f_head.render(it["head"], True, DS.TEXT)
        screen.blit(h, (40, y))
        y += h.get_height() + 4
        for line in _wrap(f_text, it.get("text", ""), text_w - 16, 3):
            t = f_text.render(line, True, DS.TEXT3)
            screen.blit(t, (40, y))
            y += t.get_height() + 2
        y += 14

    for key, rect in buttons.items():
        down = key == pressed
        if key == "ok":
            DS.draw_chamfered(screen, rect, DS.GREEN, (0, 12, 0, 12),
                              fill=DS.BORDER if down else DS.GREEN)
            colour, label = DS.INK, "GOT IT"
        else:
            DS.draw_chamfered(screen, rect, DS.TEXT3 if down else DS.BORDER,
                              (0, 12, 0, 12), glass=True)
            colour, label = DS.TEXT2, _ACTION_LABELS.get(action, "OPEN")
        s = load_ui(18).render(label, True, colour)
        screen.blit(s, s.get_rect(center=rect.center))
