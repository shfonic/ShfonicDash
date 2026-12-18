import pygame
from .base import Widget
from . import design_system as DS

_RPM_START_DEFAULT = 0.70
_RPM_SHIFT_DEFAULT = 0.97

_UNLIT = (10, 11, 13)   # very dark glass


def _glow_colors() -> dict:
    """Per-color glow stages (outer, inner) blended against PANEL.

    Computed fresh each call so theme/accent colour changes apply immediately.
    """
    return {
        'g': DS.led_glow_color(DS.GREEN),
        'a': DS.led_glow_color(DS.AMBER),
        'r': DS.led_glow_color(DS.RED),
        'b': DS.led_glow_color(DS.BLUE),
    }


class ShiftLightsWidget(Widget):
    """
    Horizontal row of LED shift lights.
    Green (left 40%) → amber (middle 32%) → red (right 28%).
    All LEDs flash blue at redline.

    `style` is `"bar"` (the default segment blocks) or `"round"` — evenly
    spaced circular lamps, which is what a steering-wheel light strip actually
    looks like and what the reference design uses.
    """

    def __init__(self, x: int, y: int, width: int, height: int,
                 count: int = 15, rpm_start: float = _RPM_START_DEFAULT,
                 rpm_shift: float = _RPM_SHIFT_DEFAULT,
                 style: str = 'bar', lamp_px: int = 0, pitch: int = 0,
                 ring: bool = True, flag_blink: bool = False):
        super().__init__(x, y, width, height)
        # Round lamps only: a fixed lamp diameter and centre-to-centre pitch
        # (the row is then centred) instead of spreading across the width,
        # and whether an unlit lamp gets an outline — on a skin whose BORDER
        # is a bright frame colour (gt) the outline reads as a lit ring.
        self._lamp_px = int(lamp_px)
        self._pitch = int(pitch)
        self._ring = bool(ring)
        # Alternate lamps in the alert's colour while a flag or the pit
        # limiter is up (the GT boards). Off: the strip stays a rev counter.
        self._flag_blink = bool(flag_blink)
        self._alert = None
        self.rpm       = 0
        self.max_rpm   = 8000
        self.count     = count
        self._rpm_start = rpm_start
        self._rpm_shift = rpm_shift
        self._round    = (style == 'round')
        self._flash    = False
        self._game_fill = None   # the game's own strip fill, when it reports one

    def update(self, telemetry) -> None:
        self.rpm     = int(getattr(telemetry, 'rpm', 0))
        self.max_rpm = int(getattr(telemetry, 'max_rpm', 8000)) or 8000
        # A source that reports the game's own shift-light percentage wins.
        # rpm/max_rpm is a *tachometer* reading pressed into service as a shift
        # indicator, and the two only agree when the rev limiter happens to sit
        # where the game put its last LED; where it doesn't, the strip in the
        # cockpit disagrees with the strip on the wheel, which is the one thing
        # it must never do.
        pct = getattr(telemetry, 'rev_lights_percent', -1.0)
        self._game_fill = (max(0.0, min(1.0, pct))
                           if pct is not None and pct >= 0.0 else None)
        # Flash on the raw signal, not the mapped fill: the fallback's fill is
        # already stretched across the rev band, so testing it against
        # rpm_shift would bring the flash on a shade early.
        signal = self._game_fill if self._game_fill is not None else self._rpm_frac()
        self._flash = signal >= self._rpm_shift
        if self._flag_blink:
            from .tile_sources import alert_state
            self._alert = alert_state(telemetry)

    def draw(self, surface: pygame.Surface) -> None:
        self._draw_bg(surface, radius=4)
        self._draw_leds(surface)

    def _draw_leds(self, surface: pygame.Surface) -> None:
        if self._round:
            self._draw_round_leds(surface)
            return

        n      = self.count
        active = self._active_count()
        glow_colors = _glow_colors()

        margin  = 6
        gap     = 4
        usable  = self.width - 2 * margin - gap * (n - 1)
        led_w   = max(4, usable // n)
        led_h   = max(8, int(self.height * 0.55))
        cy      = self.y + self.height // 2

        green_end  = int(n * 0.40)
        amber_end  = int(n * 0.72)

        for i in range(n):
            lx = self.x + margin + i * (led_w + gap)
            rect = pygame.Rect(lx, cy - led_h // 2, led_w, led_h)

            if self._flash:
                color_key = 'b'
            elif i < active:
                color_key = 'g' if i < green_end else ('a' if i < amber_end else 'r')
            else:
                color_key = None

            if color_key:
                color = {'g': DS.GREEN, 'a': DS.AMBER, 'r': DS.RED, 'b': DS.BLUE}[color_key]
                glow  = glow_colors[color_key]
                # Outer glow
                gr = pygame.Rect(rect.x - 3, rect.y - 3, rect.width + 6, rect.height + 6)
                pygame.draw.rect(surface, glow[0], gr, border_radius=5)
                # Inner glow
                gr2 = pygame.Rect(rect.x - 1, rect.y - 1, rect.width + 2, rect.height + 2)
                pygame.draw.rect(surface, glow[1], gr2, border_radius=4)
                # LED face
                pygame.draw.rect(surface, color, rect, border_radius=3)
                # Specular highlight — top-left quarter, very light
                hl_w, hl_h = max(2, led_w // 3), max(2, led_h // 4)
                hl = pygame.Rect(rect.x + 2, rect.y + 2, hl_w, hl_h)
                hl_color = DS._lerp(color, (255, 255, 255), 0.55)
                pygame.draw.rect(surface, hl_color, hl, border_radius=2)
            else:
                pygame.draw.rect(surface, _UNLIT, rect, border_radius=3)

    def _draw_round_leds(self, surface: pygame.Surface) -> None:
        """Circular lamps, evenly spaced across the full width.

        Spacing is computed from lamp *centres* rather than by packing
        rectangles, so the row stays symmetric whatever `count` is — an
        off-centre light strip is obvious at a glance in the cockpit.
        """
        n = self.count
        active = self._active_count()
        glow_colors = _glow_colors()

        radius = max(3, min(int(self.height * 0.28), self.width // (n * 3)))
        margin = radius + 6
        span = max(1, self.width - margin * 2)
        if self._lamp_px:
            radius = max(2, self._lamp_px // 2)
        if self._pitch:
            span = self._pitch * (n - 1)
            margin = (self.width - span) // 2
        cy = self.y + self.height // 2
        alert = self._alert

        green_end = int(n * 0.40)
        amber_end = int(n * 0.72)

        for i in range(n):
            cx = int(self.x + margin + (span * i / max(1, n - 1)))

            if alert is not None:
                key = 'x' if i % 2 == 0 else None
            elif self._flash:
                key = 'b'
            elif i < active:
                key = 'g' if i < green_end else ('a' if i < amber_end else 'r')
            else:
                key = None

            if key is None:
                pygame.draw.circle(surface, DS.PANEL3 if not self._ring else _UNLIT,
                                   (cx, cy), radius)
                if self._ring:
                    pygame.draw.circle(surface, DS.BORDER, (cx, cy), radius, 1)
                continue

            if key == 'x':
                colour = alert.led
                glow = DS.led_glow_color(colour)
            else:
                colour = {'g': DS.GREEN, 'a': DS.AMBER, 'r': DS.RED, 'b': DS.BLUE}[key]
                glow = glow_colors[key]
            pygame.draw.circle(surface, glow[0], (cx, cy), radius + 4)
            pygame.draw.circle(surface, glow[1], (cx, cy), radius + 2)
            pygame.draw.circle(surface, colour, (cx, cy), radius)
            # Specular dot, up-left, so the lamp reads as glass not a flat disc.
            pygame.draw.circle(surface, DS._lerp(colour, (255, 255, 255), 0.55),
                               (cx - radius // 3, cy - radius // 3),
                               max(1, radius // 3))

    def _rpm_frac(self) -> float:
        if self.max_rpm <= 0:
            return 0.0
        return max(0.0, min(1.0, self.rpm / self.max_rpm))

    def _fill(self) -> float:
        """How full the strip is, 0.0–1.0.

        The game's own percentage is already the strip's fill — it is dark at
        idle and full at the shift point — so it needs no rev band mapped onto
        it. Only the rpm/max_rpm fallback does, because a rev fraction spends
        most of its range below the first LED.
        """
        if self._game_fill is not None:
            return self._game_fill
        frac = self._rpm_frac()
        if frac < self._rpm_start:
            return 0.0
        if frac >= self._rpm_shift:
            return 1.0
        return (frac - self._rpm_start) / (self._rpm_shift - self._rpm_start)

    def _active_count(self) -> int:
        return max(0, min(self.count, int(self._fill() * self.count)))
