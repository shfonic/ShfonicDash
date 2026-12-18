"""A car setting changed from the wheel, shown big for a moment.

On a real F1 dash a click on brake bias, the diff or a mode switch brings the
new value up large for a second or two, so the driver sees it landed without
hunting for a small cell. The tile boards do the same: ``SettingWatch`` notices
the change (pure logic, unit-tested) and ``draw_setting_change`` draws it over
the left and centre columns in the boards' look, leaving the header (flags),
the tyres and the battery in view.

Only changes count, and only from a value that has **settled**: a setting
must have held for ``SETTLE_MS`` before a change to it is a click. Before
F1's first Car Status packet, ERS mode reads its default of 0; without the
rule the real value arriving would read as a change at every session start.
So a session starting, a game reporting its values for the first time or a
source that never sends a field raises nothing.
"""

from dataclasses import dataclass

from .tile_sources import ERS_MODES, FUEL_MIX

# How long the readout stays up after the last click. Each click restarts it,
# so scrolling through several values keeps it up until the driver stops.
HOLD_MS = 1500
# How long a value must have held before a change from it counts.
SETTLE_MS = 1000

# (field, caption, unreported value, how a value reads)
SETTINGS = (
    ("brake_bias", "BRAKE BIAS", 0, lambda v: f"{v}"),
    ("diff_on_throttle", "DIFF", -1, lambda v: f"{v}"),
    ("fuel_mix", "FUEL MIX", -1, lambda v: FUEL_MIX.get(v, str(v)).upper()),
    ("ers_deploy_mode", "ERS MODE", None, lambda v: ERS_MODES.get(v, str(v))),
)
_NUMERIC = {"brake_bias", "diff_on_throttle"}


@dataclass
class Change:
    field: str
    caption: str
    old: str        # the value before this run of clicks
    new: str
    step: str       # signed change for a number ("+1"), "" for a mode
    until_ms: int


class SettingWatch:
    """Which setting just changed, if any. Feed it every frame."""

    def __init__(self, settle_ms: int = SETTLE_MS):
        self.settle_ms = settle_ms
        self.reset()

    def reset(self) -> None:
        self._last: dict = {}
        self._since: dict = {}      # field → when its current value appeared
        self._change: Change | None = None
        self._burst_from = None     # raw value before the current run

    def update(self, data, now_ms: int) -> Change | None:
        for field, caption, unreported, fmt in SETTINGS:
            value = getattr(data, field, unreported)
            if value is None or value == unreported:
                continue
            prev = self._last.get(field)
            if value == prev:
                continue
            self._last[field] = value
            settled = (prev is not None
                       and now_ms - self._since.get(field, now_ms) >= self.settle_ms)
            in_run = (self._change is not None and self._change.field == field
                      and now_ms < self._change.until_ms)
            self._since[field] = now_ms
            if not (settled or in_run):
                continue
            # A run of clicks on the same setting reads from where it began.
            start = self._burst_from if in_run else prev
            self._burst_from = start
            step = ""
            if field in _NUMERIC:
                diff = value - start
                step = f"{diff:+d}" if diff else "±0"
            self._change = Change(field, caption, fmt(start), fmt(value), step,
                                  now_ms + HOLD_MS)
        if self._change is not None and now_ms >= self._change.until_ms:
            self._change = None
        return self._change


def draw_setting_change(surface, change: Change, rect) -> None:
    """The readout in `rect`: caption notched into an amber frame, the new
    value huge, what it was and the step beside it."""
    import pygame

    from . import design_system as DS
    from . import fonts
    from .board_pit import _board_look
    from .gt_tiles import _ink_rect, draw_legend_frame, text

    with _board_look():
        # The tiles underneath, captions included (they sit above their
        # frames' top edge).
        pygame.draw.rect(surface, DS.BG, rect.inflate(8, 20).move(0, -4))
        draw_legend_frame(surface, rect,
                          text(fonts.load_ui(20), change.caption, DS.AMBER, 1.4),
                          DS.AMBER, width=3)
        foot_h = 44
        room = rect.height - 40 - foot_h
        size = 180
        while size > 40:
            big = fonts.load_display(size).render(change.new, True, DS.TEXT)
            ink = _ink_rect(big)
            if ink.height <= room and ink.width <= rect.width - 48:
                break
            size -= 10
        top = rect.y + 20 + (room - ink.height) // 2
        surface.blit(big, (rect.centerx - ink.centerx, top - ink.y))

        lab = text(fonts.load_ui(20), "WAS", DS.TEXT2, 1.0)
        was = text(fonts.load_display(30), change.old, DS.TEXT2)
        parts = [lab, was]
        if change.step:
            parts.append(text(fonts.load_display(30), change.step, DS.AMBER))
        gap = 14
        width = sum(p.get_width() for p in parts) + gap * (len(parts) - 1)
        x = rect.centerx - width // 2
        base = rect.bottom - 18
        for p in parts:
            surface.blit(p, (x, base - _ink_rect(p).bottom))
            x += p.get_width() + gap
