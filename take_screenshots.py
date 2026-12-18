#!/usr/bin/env python3
"""Regenerate all dashboard + menu screenshots."""

import os
import sys
import random

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

# Render headless, always — never on whatever driver the shell happens to give.
# macOS `cocoa` hands back a display surface WITH an alpha channel; `dummy`,
# and the Pi, do not. On one that has it, `gfxdraw` writes a reduced alpha on
# every anti-aliased edge pixel alongside the correct blended RGB. Nothing is
# wrong on screen — the app looks right live, because the screen shows the RGB
# — but `image.save` keeps the alpha, so each saved segment is traced by
# semi-transparent pixels and a viewer composites its own page through them.
#
# It cannot be repaired at save time either: blitting that surface onto an
# opaque one makes pygame apply the per-pixel alpha, blending those same edges
# toward the destination instead of leaving them alone. The only fix is to not
# have the channel in the first place.
os.environ['SDL_VIDEODRIVER'] = 'dummy'

import pygame

pygame.init()
screen = pygame.display.set_mode((800, 480))
assert screen.get_masks()[3] == 0, (
    'display surface has an alpha channel — gfxdraw will not anti-alias '
    'against the background on it')

# Freeze the clock. Anything animated reads pygame.time.get_ticks() — the
# flag ring's pulse, the waiting screens' dots — so with a live clock the same
# code renders a different PNG on every run and the diffs are noise. The value
# is chosen so the flag pulse sits at its peak: that is the state worth
# committing, since a shot caught mid-fade under-sells how visible it is.
_FROZEN_TICKS = 625      # ms; a whole number of flag-pulse cycles
pygame.time.get_ticks = lambda: _FROZEN_TICKS

# Render every screenshot with the user's saved appearance settings (theme,
# accent, units) — mirrors main.py's startup so a "high contrast" config shows
# up in the shots rather than the default charcoal theme.
from core import config_store
from dashboard.widgets.themes import apply_theme, DEFAULT_THEME
from dashboard.widgets.accents import apply_accent_mode, DEFAULT_ACCENT
from dashboard.widgets.units import set_unit_system, DEFAULT_UNITS

_config = config_store.load()
apply_theme(_config.get("theme", DEFAULT_THEME))
apply_accent_mode(_config.get("accent_mode", DEFAULT_ACCENT))
set_unit_system(_config.get("units", DEFAULT_UNITS))
print(f'Appearance: theme={_config.get("theme", DEFAULT_THEME)}, '
      f'accent={_config.get("accent_mode", DEFAULT_ACCENT)}, '
      f'units={_config.get("units", DEFAULT_UNITS)}')

OUT = os.path.join(os.path.dirname(__file__), 'screenshots')
CFGS = os.path.join(os.path.dirname(__file__), 'src', 'dashboard', 'configs')


# ── layout previews ───────────────────────────────────────────────────────────
# The DASHBOARDS picker shows a thumbnail of every layout. They are taken from
# this run rather than drawn on the Pi (a Pi 3 would spend seconds rendering a
# class's layouts each time the picker opens): the first time a config is
# rendered without a takeover or overlay (pit screen, flag, setting readout),
# the frame is captured — before a helper paints anything over it (the lap
# menu, a card) — and written
# to src/dashboard/previews/<stem>.png (previews/rim/ for the rim set).

PREVIEWS = os.path.join(os.path.dirname(__file__), 'src', 'dashboard', 'previews')
PREVIEW_SIZE = (240, 144)
_previews: dict = {}          # config path → (thumbnail, first shot name)
_pending_cfg = [None]
_previews_paused = [False]    # True while a shot is in a non-default look


def _hook_previews():
    from core.dashboard_manager import DashboardManager
    init, render = DashboardManager.__init__, DashboardManager.render

    def _init(self, *args, force_config=None, **kwargs):
        self._preview_cfg = force_config
        init(self, *args, force_config=force_config, **kwargs)

    def _clean(self):
        """No takeover or overlay over the layout this frame — a preview is
        the layout itself, never its pit screen, a flag or a setting
        readout (a shot of those may come first in the run)."""
        from core.pit_approach import PIT_NONE
        return (self._pit_phase == PIT_NONE and not self.sc_takeover
                and getattr(self, '_setting_change', None) is None
                and not self._flag_now and not self._paused
                and not self._results_state)

    def _render(self, surface):
        render(self, surface)
        cfg = getattr(self, '_preview_cfg', None)
        if (cfg and cfg not in _previews and surface is screen
                and not _previews_paused[0] and _clean(self)):
            _previews[cfg] = [pygame.transform.smoothscale(surface, PREVIEW_SIZE), None]
            _pending_cfg[0] = cfg

    DashboardManager.__init__ = _init
    DashboardManager.render = _render


def _write_previews():
    import shutil
    for d in (PREVIEWS, os.path.join(PREVIEWS, 'rim')):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(PREVIEWS, 'rim'), exist_ok=True)
    print('\nPreviews:')
    for cfg, (thumb, shot) in sorted(_previews.items()):
        rim = os.path.basename(os.path.dirname(os.path.abspath(cfg))) == 'rim'
        stem = os.path.splitext(os.path.basename(cfg))[0]
        out = os.path.join(PREVIEWS, *(['rim'] if rim else []), f'{stem}.png')
        frame = pygame.Surface(PREVIEW_SIZE, depth=24)
        frame.blit(thumb, (0, 0))
        pygame.image.save(frame, out)
        print(f"  {'rim/' if rim else ''}{stem}.png  ← {shot}")


_hook_previews()


# ── helpers ───────────────────────────────────────────────────────────────────

def _manager(cfg_file):
    from core.dashboard_manager import DashboardManager
    return DashboardManager(800, 480, force_config=os.path.join(CFGS, cfg_file))


def _save(name):
    """Save the frame as an opaque 24-bit PNG.

    A belt-and-braces second line after the `dummy` driver above: that already
    guarantees a display surface with no alpha channel, so this blit is a plain
    copy (verified — the output is pixel-identical either way). It exists so a
    future change that reintroduces an alpha channel produces a flattened file
    rather than a silently transparent one, and so the same rule holds here as
    for the offscreen surfaces in `core/history_browser.py`.
    """
    frame = pygame.Surface(screen.get_size(), depth=24)
    frame.blit(screen, (0, 0))
    pygame.image.save(frame, os.path.join(OUT, f'{name}.png'))
    print(f'  {name}.png')
    if _pending_cfg[0]:
        _previews[_pending_cfg[0]][1] = name
        _pending_cfg[0] = None


def _snapshot(preset, session, lap_num=8, total_laps=20, position=6):
    """Build a realistic mid-lap TelemetryData from a mock preset config."""
    from telemetry.mock import PRESETS, LAP_TIMES
    from core.telemetry_model import TelemetryData

    cfg  = PRESETS[preset]
    base = LAP_TIMES.get(cfg['car_class'], 90.0)

    # Mid-lap state: braking zone just passed, on throttle
    speed = round(cfg['max_speed'] * 0.72, 1)
    rpm   = int(cfg['max_rpm'] * 0.80)
    gear  = "5" if cfg['max_rpm'] >= 11000 else ("4" if cfg['max_rpm'] >= 8000 else "3")

    last_lap = round(base + random.uniform(-0.4, 1.2), 3)
    best_lap = round(base - 0.2, 3)
    lap_time = round(base * 0.55, 3)

    ers_energy      = 0.65 if cfg.get('has_ers') else 0.0
    ers_deploy_mode = 2    if cfg.get('has_ers') else 0
    drs_available   = cfg.get('has_drs', False)

    active_aero_mode      = ""
    active_aero_available = cfg.get('has_active_aero', False)
    if active_aero_available:
        active_aero_mode = "straight" if speed > 200 else "corner"
    # A still frame can only show one state per system, so show two different
    # ones: S mode engaged, BOOST armed but not yet taken.
    boost_available = cfg.get('has_boost', False)
    boost_active    = False

    fuel_remaining   = round(cfg['fuel_capacity'] * 0.48, 1)
    fuel_laps_left   = round(fuel_remaining / cfg['fuel_per_lap'], 1)

    return TelemetryData(
        gear=gear,
        speed=speed,
        rpm=rpm,
        max_rpm=cfg['max_rpm'],
        throttle=0.84,
        brake=0.0,
        # Forza-only engine/g-load fields, so the road dashboards render
        # with real figures rather than a wall of zeroes.
        power_w=268_000.0,
        torque_nm=540.0,
        boost=17.4,
        g_lat=0.96,
        g_lon=0.42,
        distance_travelled=19_950.0,
        lap_time=lap_time,
        last_lap=last_lap,
        best_lap=best_lap,
        delta=round(lap_time - base * 0.55 + random.uniform(-0.3, 0.5), 3),
        lap_number=lap_num,
        total_laps=total_laps,
        sector=1,
        sector1_time=round(base * 0.30, 3),
        best_sector1=round(base * 0.295, 3),
        best_sector2=round(base * 0.330, 3),
        best_sector3=round(base * 0.315, 3),
        sector1_flag='green',
        sector2_flag='',
        sector3_flag='',
        tyre_temp=tuple(cfg['tyre_temp_optimal']),
        tyre_pressure=tuple(cfg['tyre_pressure_target']),
        tyre_wear=(0.12, 0.11, 0.09, 0.08),
        tyre_compound=cfg['tyre_compound'],
        fuel_remaining=fuel_remaining,
        fuel_capacity=cfg['fuel_capacity'],
        fuel_per_lap=cfg['fuel_per_lap'],
        fuel_laps_remaining=fuel_laps_left,
        position=position,
        total_cars=total_laps,
        gap_ahead=1.84,
        gap_behind=0.52,
        name_ahead="VERSTAPPEN" if cfg['car_class'] in ('formula1', 'formula1_2026', 'f2') else "",
        name_behind="LECLERC"   if cfg['car_class'] in ('formula1', 'formula1_2026', 'f2') else "",
        session_type=session,
        game=cfg.get('game', 'pcars2'),
        car_class=cfg['car_class'],
        car_name=cfg.get('car_name', ''),
        flag='green',
        safety_car='',
        tc_level=cfg.get('tc_max', 0) // 2,
        abs_level=cfg.get('abs_max', 0) // 2,
        ers_stored_energy=ers_energy,
        ers_deploy_mode=ers_deploy_mode,
        drs_available=drs_available,
        drs_active=False,
        active_aero_mode=active_aero_mode,
        active_aero_available=active_aero_available,
        boost_available=boost_available,
        boost_active=boost_active,
    )


def race(name, preset, cfg, **overrides):
    random.seed(42)
    mgr  = _manager(cfg)
    data = _snapshot(preset, 'race')
    for k, v in overrides.items():
        setattr(data, k, v)
    mgr.update(data)
    mgr.render(screen)
    _save(name)


def flag_clearing(name, preset, cfg, was='yellow'):
    """The green flag being waved. Two frames, because green is an *event*:
    it only shows on the way out of a restriction, never as a standing state
    (see flag.FlagAlert), so the shot has to come out of one."""
    random.seed(42)
    mgr = _manager(cfg)
    restricted = _snapshot(preset, 'race')
    restricted.flag = was
    mgr.update(restricted)
    mgr.render(screen)          # the frame that arms it

    clear = _snapshot(preset, 'race')
    clear.flag = 'green'
    mgr.update(clear)
    mgr.render(screen)
    _save(name)


def pit_entry(name, preset, cfg, speed=142.0, gear='4', **overrides):
    """The pit-entry readout, raised the way it is live: by driving the first
    stretch of a real recorded entry road (Silverstone's) until the detector
    latches — the game's own pit flag is still down at that point."""
    import json, math
    random.seed(42)
    with open(os.path.join(os.path.dirname(__file__), 'tracks',
                           'f1-25_silverstone.json')) as f:
        tmap = json.load(f)
    pit = tmap['pit_lane']
    mgr = _manager(cfg)
    a, b = pit[0], pit[1]
    seg = math.dist(a, b)
    for metres in range(30, 90, 3):
        t = min(1.0, metres / seg)
        data = _snapshot(preset, 'race')
        data.game, data.track = tmap['game'], tmap['track']
        data.pos_valid = True
        data.pos_x = a[0] + (b[0] - a[0]) * t
        data.pos_z = a[1] + (b[1] - a[1]) * t
        data.speed, data.gear, data.pit_speed_limit = speed, gear, 60.0
        for k, v in overrides.items():
            setattr(data, k, v)
        mgr.update(data)
    mgr.render(screen)
    _save(name)


def garage_view(name):
    """The live garage view: a Q1 at Silverstone with the field spread round
    the recorded racing line — some on flying laps, some on out/in laps, the
    rest in their garages — and the player in the drop zone."""
    import json
    from core.garage_view import GarageView
    from core.session_history import SessionHistory
    random.seed(7)
    with open(os.path.join(os.path.dirname(__file__), 'tracks',
                           'f1-25_silverstone.json')) as f:
        tmap = json.load(f)
    line = tmap['lines']['formula1']['racing_line']
    names = ['VERSTAPPEN', 'NORRIS', 'LECLERC', 'PIASTRI', 'HAMILTON',
             'RUSSELL', 'SAINZ', 'ALONSO', 'ALBON', 'GASLY', 'TSUNODA',
             'HULKENBERG', 'OCON', 'STROLL', 'BEARMAN', 'LAWSON', 'COLAPINTO',
             'HADJAR', 'BORTOLETO', 'ANTONELLI']
    teams = [(54, 113, 198), (255, 128, 0), (232, 0, 32), (255, 128, 0),
             (232, 0, 32), (39, 244, 210), (100, 196, 255), (34, 153, 113),
             (100, 196, 255), (255, 135, 188), (102, 146, 255), (82, 226, 82),
             (182, 186, 189), (34, 153, 113), (182, 186, 189), (102, 146, 255),
             (255, 135, 188), (102, 146, 255), (82, 226, 82), (39, 244, 210)]
    status = [1, 2, 0, 1, 3, 0, 1, 0, 3, 0, 1, 0, 2, 0, 3, 0, 0, 1, 0, 0]
    player = 15                      # P16 — in the drop zone
    parts, opp = [], []
    for i, n in enumerate(names):
        best = 87.2 + i * 0.11 + random.uniform(0, 0.05)
        parts.append({'position': i + 1, 'name': n, 'best_lap': best,
                      'team_colour': teams[i], 'race_number': 0, 'idx': i,
                      'driver_status': 0 if i == player else status[i],
                      'lap_invalid': False})
        if i != player:
            x, z = line[(i * 37) % len(line)]
            opp.append({'idx': i, 'x': x, 'z': z, 'yaw': 0.0})
    data = _snapshot('f1', 'qualifying')
    data.game, data.track = tmap['game'], tmap['track']
    data.car_class = 'formula1'
    data.participants, data.opponents_pos = parts, opp
    data.player_idx, data.position, data.total_cars = player, player + 1, 20
    data.session_type_raw = 5            # Q1
    data.session_time_remaining = 412
    sess = SessionHistory()
    sess.participants = parts
    sess.best_lap = parts[player]['best_lap']
    sess.laps = [{'num': 3, 'time': sess.best_lap, 'invalid': False,
                  's1_t': 28.90, 's2_t': 35.41, 's3_t': 24.19}]
    view = GarageView(800, 480)
    view.live_update(data, sess)
    view.render(screen)
    _save(name)


def results_wait(name, preset, cfg, grid=7, position=4,
                 finish_status='finished', **overrides):
    """The race-end hold. Two frames, because the screen reports a *move*:
    the grid slot is accumulated in SessionHistory from the first frame of the
    race and is long gone from the telemetry snapshot by the finish."""
    random.seed(42)
    mgr = _manager(cfg)

    start = _snapshot(preset, 'race')
    start.position = grid
    mgr.update(start)

    data = _snapshot(preset, 'race')
    data.position, data.finish_status = position, finish_status
    data.speed, data.rpm, data.gear, data.throttle = 0.0, 0, 'N', 0.0
    for k, v in overrides.items():
        setattr(data, k, v)
    mgr.update(data)
    mgr.render(screen)
    _save(name)


def practice(name, preset, cfg, prefill=8, **overrides):
    from telemetry.mock import MockTelemetry
    random.seed(42)
    mgr = _manager(cfg)
    # Populate lap history via prefill frames
    mock_pre = MockTelemetry(preset=preset, session_type='practice', prefill_laps=prefill)
    for frame in mock_pre.prefill_frames():
        mgr.update(frame)
    # Use a proper mid-lap snapshot as the current state
    data = _snapshot(preset, 'practice')
    for k, v in overrides.items():
        setattr(data, k, v)
    mgr.update(data)
    mgr.render(screen)
    _save(name)


def gt(name, preset, cfg, session='race', prefill=6, shift_lights=True,
       to_beat=0.0, then=None, **overrides):
    """A GT board (tools/build_gt_layouts.py) with a few laps behind it, so
    the lap history, fuel per lap and theoretical best have something to say.

    The preset's `unreported` fields are cleared the way the mock clears them
    live, so the Forza and PC2 variants show the tiles each game really gets.
    """
    from core.dashboard_manager import DashboardManager
    from telemetry.mock import MockTelemetry, PRESETS
    random.seed(42)
    mgr = DashboardManager(800, 480, force_config=os.path.join(CFGS, cfg),
                           show_shift_lights=shift_lights)
    mock_pre = MockTelemetry(preset=preset, session_type=session, prefill_laps=prefill)
    for frame in mock_pre.prefill_frames():
        mgr.update(frame)
    pcfg = PRESETS[preset]
    data = _snapshot(preset, session, lap_num=prefill + 1, total_laps=15, position=4)
    data.total_cars = 24
    data.session_elapsed = 602.0
    data.session_time_remaining = 462.0 if session == 'qualifying' else 0.0
    if pcfg.get('engine_temps'):
        data.brake_temp = (412.0, 428.0, 366.0, 455.0)
        data.water_temp, data.oil_temp = 92.0, 104.0
        data.track_temp, data.air_temp = 31.0, 24.0
    for field in pcfg.get('unreported', ()):
        cur = getattr(data, field)
        setattr(data, field, (0.0,) * 4 if isinstance(cur, tuple)
                else type(cur)())
    for k, v in overrides.items():
        setattr(data, k, v)
    mgr.update(data)
    if then:
        # A click on the wheel: the shot's values as settled, then a frame
        # with these fields changed. No time passes in a shot, so the
        # watch is told nothing needs to settle.
        mgr._setting_watch.reset()
        mgr._setting_watch.settle_ms = 0
        mgr.update(data)
        for k, v in then.items():
            setattr(data, k, v)
        mgr.update(data)
    # The best lap here from earlier sessions — App looks it up in the
    # records index; a shot has none, so it is set as App would.
    mgr.session.to_beat = to_beat
    if 'endurance' in cfg:
        # A stint long enough to be worth timing (the mock has driven seconds).
        mgr.session._stint_start = data.session_elapsed - 41 * 60 - 7
    if session == 'race':
        # One lap is not enough to measure a gap's trend; show it measured.
        mgr.session.gap_ahead_change = -0.12
        mgr.session.gap_behind_change = 0.08
    mgr.render(screen)
    _save(name)


_F2_GRID = [
    # (position, name, race_number, team_colour, best_lap_offset_from_p1)
    ( 1, "BORTOLETO",   5,  ( 82, 226, 155), 0.000),   # Sauber / Kick
    ( 2, "BEARMAN",    87,  (160, 160, 160), 0.187),   # Hitech
    ( 3, "HADJAR",      6,  ( 54, 113, 198), 0.334),   # DAMS
    ( 4, "CRAWFORD",   32,  (220,   0,   0), 0.491),   # Prema
    ( 5, "ANTONELLI",  12,  (  0, 210, 190), 0.623),   # ART
    ( 6, "DOOHAN",      7,  (255, 115, 160), 0.751),   # Carlin (player)
    ( 7, "MINI",       35,  (255, 135,   0), 0.889),   # MP
    ( 8, "STANEK",     37,  (100, 196, 255), 1.034),   # Trident
    ( 9, "MALONEY",    25,  ( 62,  97, 186), 1.192),   # Rodin
    (10, "MAINI",      10,  (200, 180,  50), 1.311),   # Invicta
    (11, "VERSCHOOR",  16,  (120,  80, 200), 1.453),
    (12, "O'SULLIVAN", 22,  (160, 160, 160), 1.574),
    (13, "FITTIPALDI",  4,  (220,   0,   0), 1.699),
    (14, "VESTI",       9,  (  0, 210, 190), 1.812),
    (15, "HAUGER",     27,  ( 54, 113, 198), 1.944),
    (16, "NOVALAK",    14,  (100, 196, 255), 2.083),
    (17, "COLAPINTO",  43,  (255, 115, 160), 2.218),
    (18, "PIZZI",      18,  ( 82, 226, 155), 2.367),
]

_F1_GRID = [
    # (position, name, race_number, team_colour, best_lap_offset_from_p1)
    ( 1, "NORRIS",      4,  (255, 135,   0), 0.000),   # McLaren papaya
    ( 2, "PIASTRI",    81,  (255, 135,   0), 0.213),
    ( 3, "VERSTAPPEN",  1,  ( 62,  97, 186), 0.381),   # Red Bull
    ( 4, "LECLERC",    16,  (220,   0,   0), 0.519),   # Ferrari
    ( 5, "HAMILTON",   44,  (220,   0,   0), 0.602),
    ( 6, "RUSSELL",    63,  (  0, 210, 190), 0.714),   # Mercedes (player)
    ( 7, "ANTONELLI",  12,  (  0, 210, 190), 0.851),
    ( 8, "SAINZ",      55,  (100, 196, 255), 1.073),   # Williams
    ( 9, "ALONSO",     14,  (  0, 111,  98), 1.244),   # Aston Martin
    (10, "HADJAR",      6,  ( 54, 113, 198), 1.388),   # Racing Bulls
    (11, "TSUNODA",    22,  ( 54, 113, 198), 1.512),
    (12, "HULKENBERG", 27,  ( 82, 226, 155), 1.634),   # Sauber
    (13, "LAWSON",     30,  ( 62,  97, 186), 1.719),
    (14, "STROLL",     18,  (  0, 111,  98), 1.843),
    (15, "ALBON",      23,  (100, 196, 255), 1.952),
    (16, "GASLY",      10,  (255, 115, 160), 2.084),   # Alpine
    (17, "DOOHAN",      7,  (255, 115, 160), 2.193),
    (18, "BORTOLETO",   5,  ( 82, 226, 155), 2.318),
    (19, "OCON",       31,  (160, 160, 160), 2.477),   # Haas
    (20, "BEARMAN",    87,  (160, 160, 160), 2.639),
]


def qualifying(name, preset, cfg, player_pos=6, prefill=6, grid=None, **overrides):
    from telemetry.mock import MockTelemetry, LAP_TIMES, PRESETS
    random.seed(42)
    mgr = _manager(cfg)

    mock_pre = MockTelemetry(preset=preset, session_type='qualifying', prefill_laps=prefill)
    for frame in mock_pre.prefill_frames():
        mgr.update(frame)

    data = _snapshot(preset, 'qualifying', position=player_pos)

    base = LAP_TIMES.get(PRESETS[preset]['car_class'], 90.0)
    p1_best = base - 1.5
    source = grid if grid is not None else _F1_GRID
    parts = [
        {
            "position":    pos,
            "name":        nm,
            "race_number": rn,
            "team_colour": col,
            "best_lap":    round(p1_best + offset, 3),
        }
        for pos, nm, rn, col, offset in source
    ]
    data.participants = parts
    data.total_cars   = len(parts)

    for k, v in overrides.items():
        setattr(data, k, v)
    mgr.update(data)
    mgr.render(screen)
    _save(name)


_REAL_LOGS = os.path.join(os.path.dirname(__file__), 'logs')


def menu(name, mock_mode=False, sync=False, picker=False, real=False,
         wheel=False):
    """Render the game menu. When `real` is set, the home screen is populated
    from the actual logs/ archive (DRIVER PROFILE grade, records, last game and
    real latest milestone) instead of the synthetic placeholder milestone.

    `wheel` shows the opt-in WHEEL pill. It is OFF unless a shot asks for it,
    whatever the maintainer's own config.json says — these PNGs are the repo's
    record of what the app looks like as shipped, and the crib sheet ships off.
    """
    from core.game_menu import GameMenu
    from core import config_store

    class _FakeServer:
        url = "192.168.5.182:8765"
        running = True

    m = GameMenu(screen, config_store.load(), mock_mode=mock_mode,
                 log_server=_FakeServer() if sync else None,
                 logs_dir=_REAL_LOGS if real else "")
    if real:
        # _scan_milestone() kicks off a background thread; run the load
        # synchronously so the data is present before we draw a single frame.
        m._load_home()
    else:
        m._milestone = {
            "title":     "NEW PERSONAL BEST — 1:28.402",
            "context":   "LATEST MILESTONE  ·  F1 25  ·  F1 2026  ·  MONZA  ·  5 JUL",
            "icon":      "trophy",
            "celebrate": True,
            "filename":  "",
        }
    m._wheel_enabled = wheel   # opt-in; never inherited from the local config
    if sync:
        m._show_sync = True    # SYNC pill is opt-in (Pythonista companion)
        m._share_logs = True
        m._waiting = 3
    if picker:
        buttons = m._build_buttons()
        back_rect = m._picker_pill_rect("_back")
        record_rect = (m._picker_pill_rect("_record")
                       if m._record_enabled else None)
        m._draw_picker(buttons, back_rect, record_rect, None)
    else:
        m._draw_home(m._sync_rect(), m._power_rect(), None)
    _save(name)


def profile_shot(name, logs_dir):
    """The deep PROFILE screen — reached from the home hero card. Previously
    rendered by nothing, so a change to it could not be reviewed.

    Uses the same synthetic archive as the history shots, so the screen has
    graded sessions to summarise rather than rendering an empty state.
    """
    from core.profile_browser import ProfileBrowser
    b = ProfileBrowser(screen, logs_dir, flip=False)
    b._load()          # run() does this; _draw alone renders an empty state
    b._draw()
    _save(name)


def settings_shot(name, tab=0):
    """The settings overlay, drawn over a frozen menu backdrop the way the real
    screen does. Also previously unrendered.

    `_draw` is called directly rather than `run()`, which is a blocking event
    loop — the same approach companion_qr already takes for the QR modal.
    """
    from core.game_menu import GameMenu
    from core.settings_overlay import SettingsOverlay
    from core import config_store

    m = GameMenu(screen, config_store.load(), logs_dir=_REAL_LOGS)
    m._load_home()
    m._draw_home(m._sync_rect(), m._power_rect(), None)
    frozen = screen.copy()

    cfg = config_store.load()
    ov = SettingsOverlay()
    rects = ov._build_rects(True, tab, show_data_tabs=True)
    ov._draw(screen, frozen, False,
             cfg.get("theme", "charcoal"), cfg.get("accent_mode", "standard"),
             cfg.get("units", "metric"), tab, None, rects, in_menu=True,
             enabled_games={})
    _save(name)


def companion_qr(name):
    """The scannable web-companion pairing QR, drawn over the home menu — what
    the COMPANION pill opens. Mirrors SettingsOverlay._show_qr_modal's single
    frame (the modal itself is a blocking loop, so its layout is replicated)."""
    from core.game_menu import GameMenu
    from core.settings_overlay import SettingsOverlay
    from core import config_store, qr_render
    from dashboard.widgets import design_system as DS

    class _FakeServer:
        url = "192.168.5.182:8765"
        running = True

    # Home menu as the frozen backdrop the modal dims.
    m = GameMenu(screen, config_store.load(), log_server=_FakeServer(),
                 logs_dir=_REAL_LOGS)
    m._web_mode = "menu"          # ensure the COMPANION pill is present
    m._load_home()
    m._draw_home(m._sync_rect(), m._power_rect(), None)

    server_url = _FakeServer.url
    url = f"http://{server_url}/app?key=A4F92C7B"   # sample pairing code
    module_px = min(7, max(3, qr_render.fit_module_px(url, 320)))
    qr_surf = qr_render.to_surface(url, module_px=module_px,
                                   dark=(20, 20, 20), light=(245, 245, 245))

    ov = SettingsOverlay()
    scrim = pygame.Surface((800, 480), pygame.SRCALPHA)
    scrim.fill((0, 0, 0, 220))
    screen.blit(scrim, (0, 0))
    qr_rect = qr_surf.get_rect(center=(400, 218))
    pad = pygame.Rect(qr_rect.x - 14, qr_rect.y - 14,
                      qr_rect.width + 28, qr_rect.height + 28)
    pygame.draw.rect(screen, (245, 245, 245), pad, border_radius=12)
    screen.blit(qr_surf, qr_rect)
    cap = ov._font_label.render("SCAN TO OPEN THE WEB COMPANION", True, DS.TEXT2)
    screen.blit(cap, cap.get_rect(center=(400, qr_rect.bottom + 34)))
    sub = ov._font_url.render(f"{server_url}/app   ·   TAP TO CLOSE", True, DS.TEXT3)
    screen.blit(sub, sub.get_rect(center=(400, qr_rect.bottom + 56)))
    _save(name)


_SUMMARY_LAP_HEADER = (
    'H,lap_num,lap_time,s1,s2,s3,tyre_fl,tyre_fr,tyre_rl,tyre_rr,'
    'tyre_compound,fuel_remaining,fuel_per_lap,position,delta,invalid,rewinds')


def _summary_csv(times, session_type, started, track='Silverstone',
                 invalid=(), rewound=(), positions=None, events=(),
                 grid=(), standings=()):
    rows = [
        'S,version,1',
        f'S,started_at,{started}',
        'S,game,f1_25',
        f'S,session_type,{session_type}',
        'S,car_class,formula1',
        'S,car_name,McLaren',
        'S,driver_name,PIASTRI',
        f'S,track,{track}',
    ]
    if grid:
        rows.append('GH,position,race_num,name')
        rows += [f'G,{g}' for g in grid]
    if events:
        rows.append('EH,lap_num,lap_time,type,distance,t,detail')
        rows += [f'E,{e}' for e in events]
    rows.append(_SUMMARY_LAP_HEADER)
    for i, t in enumerate(times, start=1):
        inv = 1 if i in invalid else 0
        rew = 1 if i in rewound else 0
        pos = positions[i - 1] if positions else ''
        # Vary the sector split per lap so the theoretical best (best
        # sectors from different laps) lands under the fastest lap.
        j  = (i % 3) * 0.004
        s1 = round(t * (0.31 + j), 3)
        s2 = round(t * (0.33 - j * 2), 3)
        s3 = round(t - s1 - s2, 3)
        cmp_ = 'Soft' if i <= max(2, len(times) // 2) else 'Medium'
        rows.append(f'L,{i},{t},{s1},{s2},{s3},96,94,88,90,{cmp_},,,{pos},,{inv},{rew}')
    if standings:
        rows.append('RH,position,race_num,name,best_lap,race_time')
        rows += [f'R,{r}' for r in standings]
    return '\n'.join(rows) + '\n'


# A ten-car field the player (PIASTRI) starts 8th in and classifies 5th of.
_RACE_GRID = tuple(f'{i},{n},{d}' for i, (n, d) in enumerate((
    ('1', 'VERSTAPPEN'), ('16', 'LECLERC'), ('44', 'HAMILTON'),
    ('4', 'NORRIS'), ('63', 'RUSSELL'), ('55', 'SAINZ'),
    ('14', 'ALONSO'), ('81', 'PIASTRI'), ('11', 'PEREZ'),
    ('18', 'STROLL')), start=1))
_RACE_STANDINGS = (
    '1,1,VERSTAPPEN,91.902,1852.441',
    '2,16,LECLERC,92.011,1856.882',
    '3,44,HAMILTON,92.140,1861.204',
    '4,4,NORRIS,92.201,1868.517',
    '5,81,PIASTRI,92.104,1871.933',
    '6,63,RUSSELL,92.388,1877.210',
    '7,55,SAINZ,92.512,1884.006',
    '8,14,ALONSO,92.777,1890.445',
    '9,11,PEREZ,93.004,1899.120',
    '10,18,STROLL,93.512,1910.884',
)


def session_summary(name, session_type, times, prior_times=None,
                    allow_end=False, caption='SESSION SUMMARY',
                    dismiss_hint='TAP TO DISMISS', **csv_kwargs):
    """Render the end-of-session summary for a synthetic session CSV.

    allow_end renders the in-session variants — the pause card and the race
    result — which carry the two-tap END SESSION button beside the hint.
    """
    import tempfile
    from core.session_summary import SessionSummaryView, build_summary

    d = tempfile.mkdtemp()
    if prior_times:
        with open(os.path.join(d, f'session_20260701_1400_{session_type}.csv'),
                  'w') as f:
            f.write(_summary_csv(prior_times, session_type, '2026-07-01T14:00:00'))
    path = os.path.join(d, f'session_20260707_1930_{session_type}.csv')
    with open(path, 'w') as f:
        f.write(_summary_csv(times, session_type, '2026-07-07T19:30:00',
                             **csv_kwargs))
    summary = build_summary(path)
    SessionSummaryView(summary, allow_end=allow_end, caption=caption,
                       dismiss_hint=dismiss_hint).render(screen)
    _save(name)


# ── generate ──────────────────────────────────────────────────────────────────

print('Generating screenshots...')

# Menu
menu('menu')
menu('menu_mock', mock_mode=True)
menu('menu_sync', sync=True)
menu('menu_picker', picker=True)
menu('menu_picker_mock', mock_mode=True, picker=True)
menu('menu_real', real=True)            # home populated from the real logs/ archive
# Synthetic home (not real=True): menu_real reads the live logs/ archive and so
# re-renders differently run to run — fine for the one shot that exists to show
# real data, but this one is about the pill, and should be stable.
menu('menu_wheel', wheel=True)          # opt-in WHEEL pill in the home row
companion_qr('companion_qr')            # scannable web-companion pairing QR modal

# Light-theme variants — the rest of the set renders in the saved theme; these
# two show how the menu + a live dashboard look under the Light theme. Restore
# the saved theme immediately afterwards so nothing below is affected.
apply_theme('light')
_previews_paused[0] = True    # the picker previews are in the default look
menu('menu_light', real=True)
race('formula1_cockpit_race_light', 'f1', 'formula1_race.json')
apply_theme(_config.get('theme', DEFAULT_THEME))
_previews_paused[0] = False

# GT boards (tools/build_gt_layouts.py) — GT3 / GT4 / GTE in Forza
# Motorsport and PC2, and the GT7 alternate views. `gt3` is the full design;
# the _pc2 / _fm variants show what each game really sends, fallbacks and all.
gt('gt3_tiles_race',            'gt3',        'gt3_race.json')
gt('gt3_tiles_race_pc2',        'pcars2_gt3', 'gt3_race.json')
gt('gt3_tiles_race_fm',         'fm_gt3',     'gt3_race.json')
gt('gt3_tiles_race_yellow',     'gt3',        'gt3_race.json', flag='yellow')
gt('gt3_tiles_race_blue',       'gt3',        'gt3_race.json', flag='blue')
gt('gt3_tiles_race_red',        'gt3',        'gt3_race.json', flag='red')
gt('gt3_tiles_race_sc',         'gt3',        'gt3_race.json', safety_car='sc')
flag_clearing('gt3_tiles_race_green', 'gt3', 'gt3_race.json')
gt('gt3_tiles_race_invalid',    'gt3',        'gt3_race.json', lap_invalid=True)
gt('gt3_tiles_race_no_shift_lights', 'gt3',   'gt3_race.json', shift_lights=False)
gt('gt3_tiles_qualifying',      'gt3',        'gt3_qualifying.json', session='qualifying')
gt('gt3_tiles_hotlap',          'gt3',        'gt3_hotlap.json', session='hotlap')
gt('gt3_tiles_practice',        'gt3',        'gt3_practice.json', session='practice')
gt('gt3_tiles_endurance',       'pcars2_gt3', 'gt3_endurance.json')
gt('gt4_tiles_race',            'gt4',        'gt4_race.json')
gt('gt4_tiles_qualifying',      'gt4',        'gt4_qualifying.json', session='qualifying')
gt('gt4_tiles_hotlap',          'gt4',        'gt4_hotlap.json', session='hotlap')
gt('gt4_tiles_practice',        'gt4',        'gt4_practice.json', session='practice')
gt('gt4_tiles_endurance',       'gt4',        'gt4_endurance.json')
gt('gte_tiles_race',            'gte',        'gte_race.json')
gt('gte_tiles_qualifying',      'gte',        'gte_qualifying.json', session='qualifying')
gt('gte_tiles_hotlap',          'gte',        'gte_hotlap.json', session='hotlap')
gt('gte_tiles_practice',        'gte',        'gte_practice.json', session='practice')
gt('gte_tiles_endurance',       'gte',        'gte_endurance.json')
gt('gt7_tiles_race',         'gt7',        'gt7_raceboard.json')
gt('gt7_tiles_hotlap',       'gt7',        'gt7_hotlapboard.json', session='hotlap')
gt('gt7_tiles_practice',     'gt7',        'gt7_practiceboard.json', session='practice')
gt('gt7_tiles_endurance',    'gt7',        'gt7_enduranceboard.json')
gt('gt3_tiles_race_pit_limiter', 'gt3',       'gt3_race.json', pit_limiter=True, in_pits=True,
   speed=58.0, rpm=3750, gear='2', pit_speed_limit=60.0)

# F1 / F2 boards — alternate views in the GT boards' look (build_gt_layouts.py).
# The F1 fields the mock does not drive are set to the design's figures.
_F1_BOARD = dict(game='f1_25', number_ahead=16, number_behind=44, gap_ahead=0.684,
                 gap_behind=0.812, drs_available=True, fuel_delta_laps=0.4,
                 fuel_mix=1, brake_bias=56, diff_on_throttle=55, tyre_age_laps=17,
                 tyre_compound='Medium', tyre_temp=(98.0, 101.0, 94.0, 108.0),
                 tyre_wear=(0.18, 0.21, 0.14, 0.19), ers_stored_energy=0.62,
                 ers_deploy_mode=1, ers_deployed_lap=1.6e6, ers_harvested_lap=2.1e6,
                 total_laps=58, lap_number=18, total_cars=20, position=5,
                 participants=[{'position': i + 1, 'name': n, 'race_number': r,
                                'team_colour': c, 'best_lap': 77.253 + 0.094 * i}
                               for i, (n, r, c) in enumerate([
                                   ('NORRIS', 4, (255, 135, 0)), ('PIASTRI', 81, (255, 135, 0)),
                                   ('VERSTAPPEN', 1, (54, 113, 198)), ('LECLERC', 16, (232, 0, 32)),
                                   ('RUSSELL', 63, (39, 244, 210)), ('HAMILTON', 44, (232, 0, 32)),
                                   ('ANTONELLI', 12, (39, 244, 210)), ('SAINZ', 55, (100, 196, 255)),
                                   ('ALONSO', 14, (34, 153, 113)), ('GASLY', 10, (0, 147, 204))]
                                   + [(f'DRIVER {k}', 20 + k, None) for k in range(11, 21)])])
_F26_BOARD = dict(_F1_BOARD, drs_available=False, boost_available=True,
                  ers_stored_energy=0.71)
# The hotlap board's corner-ahead map needs a mapped circuit and a position
# on it: Silverstone, approaching a right-hander (no position, so the view
# follows the track's own direction there).
_ON_SILVERSTONE = dict(track='Silverstone', pos_valid=False, lap_distance=3000.0)
gt('formula1_tiles_race',          'f1',    'formula1_raceboard.json', **_F1_BOARD)
gt('formula1_tiles_race_drs_open', 'f1',    'formula1_raceboard.json',
   **dict(_F1_BOARD, drs_active=True))
gt('formula1_tiles_race_deploying', 'f1',   'formula1_raceboard.json',
   **dict(_F1_BOARD, ers_flow='deploy'))
gt('formula1_tiles_race_low_battery', 'f1', 'formula1_raceboard.json',
   **dict(_F1_BOARD, ers_stored_energy=0.11, ers_flow='deploy'))
gt('formula1_tiles_race_brake_bias_change', 'f1', 'formula1_raceboard.json',
   then={'brake_bias': 57}, **_F1_BOARD)
gt('formula1_tiles_race_ers_mode_change', 'f1', 'formula1_raceboard.json',
   then={'ers_deploy_mode': 3}, **dict(_F1_BOARD, flag='yellow'))
gt('formula1_tiles_race_yellow',   'f1',    'formula1_raceboard.json',
   **dict(_F1_BOARD, flag='yellow'))
gt('formula1_tiles_race_pit_limiter', 'f1', 'formula1_raceboard.json',
   **dict(_F1_BOARD, pit_limiter=True, in_pits=True, speed=58.0, rpm=3750,
          gear='2', pit_speed_limit=60.0, pit_lane_time=18.4))
gt('formula1_tiles_qualifying_pit_limiter', 'f1', 'formula1_qualiboard.json',
   session='qualifying',
   **dict(_F1_BOARD, pit_limiter=True, in_pits=True, speed=79.0, rpm=4100,
          gear='3', pit_speed_limit=80.0, pit_lane_time=6.2, tyre_compound='Soft'))
gt('formula1_tiles_race_no_shift_lights', 'f1', 'formula1_raceboard.json',
   shift_lights=False, **_F1_BOARD)
gt('formula1_tiles_qualifying',         'f1',    'formula1_qualiboard.json',
   session='qualifying', **dict(_F1_BOARD, ers_deploy_mode=2, tyre_compound='Soft',
                                tyre_age_laps=1))
gt('formula1_tiles_hotlap',        'f1',    'formula1_hotlapboard.json',
   session='hotlap', to_beat=78.512,
   **dict(_F1_BOARD, ers_deploy_mode=2, tyre_compound='Soft',
          tyre_age_laps=3, participants=[], **_ON_SILVERSTONE))
gt('formula1_tiles_hotlap_no_history', 'f1', 'formula1_hotlapboard.json',
   session='hotlap', **dict(_F1_BOARD, ers_deploy_mode=2, participants=[],
                            **_ON_SILVERSTONE))
gt('formula1_2026_tiles_race',     'f1_26', 'formula1_2026_raceboard.json', **_F26_BOARD)
gt('formula1_2026_tiles_race_straight_boost', 'f1_26', 'formula1_2026_raceboard.json',
   **dict(_F26_BOARD, boost_active=True, active_aero_mode='straight'))
gt('formula1_2026_tiles_race_boost_earned', 'f1_26', 'formula1_2026_raceboard.json',
   **dict(_F26_BOARD, boost_available=True, gap_ahead=0.71))
gt('formula1_2026_tiles_qualifying',    'f1_26', 'formula1_2026_qualiboard.json',
   session='qualifying', **dict(_F26_BOARD, active_aero_mode='straight',
                                tyre_compound='Soft', tyre_age_laps=1))
gt('formula1_2026_tiles_qualifying_harvesting', 'f1_26', 'formula1_2026_qualiboard.json',
   session='qualifying', **dict(_F26_BOARD, active_aero_available=True,
                                tyre_compound='Soft', tyre_age_laps=1, ers_flow='harvest'))
gt('formula1_2026_tiles_hotlap',   'f1_26', 'formula1_2026_hotlapboard.json',
   session='hotlap', to_beat=76.512,
   **dict(_F26_BOARD, active_aero_mode='straight', tyre_compound='Soft',
          tyre_age_laps=3, participants=[], **_ON_SILVERSTONE))
gt('f2_tiles_race',                'f2',    'f2_raceboard.json',
   **dict(_F1_BOARD, gap_behind=1.42, tyre_compound='Hard', tyre_age_laps=9,
          total_laps=30, lap_number=12, position=7, total_cars=22))
gt('f2_tiles_qualifying',               'f2',    'f2_qualiboard.json', session='qualifying',
   **dict(_F1_BOARD, tyre_compound='Soft', tyre_age_laps=1))
gt('f2_tiles_hotlap',              'f2',    'f2_hotlapboard.json', session='hotlap',
   to_beat=78.733, **dict(_F1_BOARD, tyre_compound='Soft', tyre_age_laps=3,
                          participants=[], **_ON_SILVERSTONE))

# F1 2025
race('formula1_cockpit_race',                  'f1', 'formula1_race.json')
race('formula1_cockpit_spotter',               'f1', 'formula1_spotter.json',
     game='f1_25', track='Silverstone', pos_valid=True,
     pos_x=201.15, pos_z=-349.95, heading=-2.2622,
     opponents_pos=[
         {'x': 194.99, 'z': -355.05, 'yaw': -2.2622},
         {'x': 204.92, 'z': -351.37, 'yaw': -2.2000},
     ])
# Overview view: the live track map + mini-map + spotter radar together. The
# mock circuit has no recorded map, so this shot is placed on a real one —
# a point on Silverstone's racing line, with the heading down the track.
race('formula1_cockpit_trackmap',              'f1', 'formula1_overview.json',
     game='f1_25', track='Silverstone', pos_valid=True,
     pos_x=201.15, pos_z=-349.95, heading=-2.2622, lap_distance=1472.6,
     # One car a length ahead, one alongside on the driver's right — the
     # radar's two threat levels. World coordinates derived from the player's
     # heading using the corrected left-handed right vector; the old fixture
     # was built with the mirrored one and put this car on the wrong side.
     opponents_pos=[
         {'x': 194.99, 'z': -355.05, 'yaw': -2.2622},
         {'x': 204.92, 'z': -351.37, 'yaw': -2.2000},
     ])
race('formula1_cockpit_race_red',              'f1', 'formula1_race.json', flag='red')
race('formula1_cockpit_race_pit_limiter',      'f1', 'formula1_race.json', pit_limiter=True, speed=58.0, rpm=3750, gear='2', pit_speed_limit=60.0)
pit_entry('formula1_cockpit_pit_entry',        'f1', 'formula1_race.json')
race('formula1_cockpit_race_sc',               'f1', 'formula1_race.json', safety_car='sc', safety_car_delta=1.3, safety_car_phase='deployed', speed=142.0, gear='4')
race('formula1_cockpit_race_vsc_ending',       'f1', 'formula1_race.json', safety_car='vsc', safety_car_delta=-0.6, safety_car_phase='ending', speed=118.0, gear='3')
garage_view('formula1_garage')
practice('formula1_cockpit_practice',          'f1', 'formula1_practice.json')
qualifying('formula1_cockpit_qualifying',      'f1', 'formula1_qualifying.json')

# F1 2026
race('formula1_2026_cockpit_race',             'f1_26', 'formula1_2026_race.json')
results_wait('formula1_2026_cockpit_race_results_pending', 'f1_26',
             'formula1_2026_race.json', grid=7, position=4, total_cars=20)
results_wait('formula1_2026_cockpit_race_results_dnf', 'f1_26',
             'formula1_2026_race.json', grid=7, position=4,
             finish_status='dnf')
race('formula1_2026_cockpit_race_results_saved',   'f1_26', 'formula1_2026_race.json',
     finish_status='finished', classification_received=True,
     speed=0.0, rpm=0, gear='N', throttle=0.0)
practice('formula1_2026_cockpit_practice',     'f1_26', 'formula1_2026_practice.json')
qualifying('formula1_2026_cockpit_qualifying', 'f1_26', 'formula1_2026_qualifying.json')

# F2
race('f2_cockpit_race',             'f2', 'f2_race.json')
practice('f2_cockpit_practice',     'f2', 'f2_practice.json')
qualifying('f2_cockpit_qualifying', 'f2', 'f2_qualifying.json', player_pos=6, grid=_F2_GRID)

# Forza Horizon 6
race('fh6_race',         'fh6', 'fh6_race.json')
practice('fh6_cockpit_practice', 'fh6', 'fh6_practice.json')

# Forza Motorsport
race('fm_cockpit_race',         'fm', 'fm_race.json')
practice('fm_cockpit_practice', 'fm', 'fm_practice.json')

# DeLorean — a bespoke python_class dashboard, and previously rendered by
# nothing at all, so a change to it could not show up in review.
race('delorean_race',         'delorean', 'delorean_race.json')
practice('delorean_practice', 'delorean', 'delorean_practice.json')

# Hotlap layouts share the practice frame; rendered so a change to one is seen.
practice('formula1_cockpit_hotlap',      'f1',    'formula1_hotlap.json')
practice('formula1_2026_cockpit_hotlap', 'f1_26', 'formula1_2026_hotlap.json')
practice('f2_cockpit_hotlap',            'f2',    'f2_hotlap.json')

race('formula1_2026_cockpit_spotter',    'f1_26', 'formula1_2026_spotter.json',
     game='f1_25', track='Silverstone', pos_valid=True,
     pos_x=201.15, pos_z=-349.95, heading=-2.2622,
     opponents_pos=[
         {'x': 194.99, 'z': -355.05, 'yaw': -2.2622},
         {'x': 204.92, 'z': -351.37, 'yaw': -2.2000},
     ])

# Rim layouts (configs/rim/, generated by tools/build_rim_layouts.py) — what
# the 7" screen shows while the steering-wheel rim carries speed, gear, revs
# and pedals. Placed on Silverstone's racing line like the spotter shots, so
# the spotter / mini-map / track map in the freed slots have a real map.
_RIM_SPOT = dict(
    game='f1_25', track='Silverstone', pos_valid=True,
    pos_x=201.15, pos_z=-349.95, heading=-2.2622, lap_distance=1472.6,
    opponents_pos=[
        {'x': 194.99, 'z': -355.05, 'yaw': -2.2622},
        {'x': 204.92, 'z': -351.37, 'yaw': -2.2000},
    ],
    # Car state the rim layouts give space to. F1's own TC/ABS scale
    # (0 off / 1 medium / 2 full) rather than the preset's generic one; a
    # nicked front-left wing and a little floor damage, so the damage panel
    # shows what it looks like when it has something to say.
    brake_bias=56, fuel_mix=1, tc_level=2, abs_level=0, engine_temp=108.0,
    brake_temp=(520.0, 505.0, 430.0, 425.0),
    wing_damage=(14, 0, 0), floor_damage=6)
race('rim_formula1_cockpit_race', 'f1', 'rim/formula1_race.json', **_RIM_SPOT)
practice('rim_formula1_cockpit_practice', 'f1', 'rim/formula1_practice.json', **_RIM_SPOT)
practice('rim_formula1_cockpit_hotlap', 'f1', 'rim/formula1_hotlap.json', **_RIM_SPOT)
qualifying('rim_formula1_cockpit_qualifying', 'f1', 'rim/formula1_qualifying.json', **_RIM_SPOT)
race('rim_formula1_2026_cockpit_race', 'f1_26', 'rim/formula1_2026_race.json', **_RIM_SPOT)
practice('rim_formula1_2026_cockpit_practice', 'f1_26', 'rim/formula1_2026_practice.json', **_RIM_SPOT)
practice('rim_formula1_2026_cockpit_hotlap', 'f1_26', 'rim/formula1_2026_hotlap.json', **_RIM_SPOT)
qualifying('rim_formula1_2026_cockpit_qualifying', 'f1_26', 'rim/formula1_2026_qualifying.json', **_RIM_SPOT)
race('rim_f2_cockpit_race', 'f2', 'rim/f2_race.json', **_RIM_SPOT)
practice('rim_f2_cockpit_practice', 'f2', 'rim/f2_practice.json', **_RIM_SPOT)
practice('rim_f2_cockpit_hotlap', 'f2', 'rim/f2_hotlap.json', **_RIM_SPOT)
qualifying('rim_f2_cockpit_qualifying', 'f2', 'rim/f2_qualifying.json', grid=_F2_GRID, **_RIM_SPOT)

# The tile boards' rim set (generated by tools/build_gt_layouts.py): the
# centre column becomes the spotter in a race and the corner ahead otherwise.
_RIM_BOARD_RACE = {k: v for k, v in _RIM_SPOT.items() if k != 'game'}
gt('rim_formula1_tiles_race', 'f1', 'rim/formula1_raceboard.json',
   **dict(_F1_BOARD, **_RIM_BOARD_RACE))
gt('rim_formula1_tiles_qualifying', 'f1', 'rim/formula1_qualiboard.json',
   session='qualifying', **dict(_F1_BOARD, tyre_compound='Soft', tyre_age_laps=1,
                                **_ON_SILVERSTONE))
gt('rim_formula1_tiles_hotlap', 'f1', 'rim/formula1_hotlapboard.json',
   session='hotlap', to_beat=78.512,
   **dict(_F1_BOARD, tyre_compound='Soft', tyre_age_laps=3, participants=[],
          **_ON_SILVERSTONE))
gt('rim_formula1_2026_tiles_race', 'f1_26', 'rim/formula1_2026_raceboard.json',
   **dict(_F26_BOARD, **_RIM_BOARD_RACE))
gt('rim_formula1_2026_tiles_qualifying', 'f1_26', 'rim/formula1_2026_qualiboard.json',
   session='qualifying', **dict(_F26_BOARD, tyre_compound='Soft', tyre_age_laps=1,
                                **_ON_SILVERSTONE))
gt('rim_formula1_2026_tiles_hotlap', 'f1_26', 'rim/formula1_2026_hotlapboard.json',
   session='hotlap', to_beat=76.512,
   **dict(_F26_BOARD, tyre_compound='Soft', tyre_age_laps=3, participants=[],
          **_ON_SILVERSTONE))
gt('rim_f2_tiles_race', 'f2', 'rim/f2_raceboard.json',
   **dict(_F1_BOARD, gap_behind=1.42, tyre_compound='Hard', tyre_age_laps=9,
          total_laps=30, lap_number=12, position=7, total_cars=22, **_RIM_BOARD_RACE))
gt('rim_f2_tiles_qualifying', 'f2', 'rim/f2_qualiboard.json', session='qualifying',
   **dict(_F1_BOARD, tyre_compound='Soft', tyre_age_laps=1, **_ON_SILVERSTONE))
gt('rim_f2_tiles_hotlap', 'f2', 'rim/f2_hotlapboard.json', session='hotlap',
   to_beat=78.733, **dict(_F1_BOARD, tyre_compound='Soft', tyre_age_laps=3,
                          participants=[], **_ON_SILVERSTONE))

# Formula Ford / kart LCD panel — also missing, so its screenshots were stale.
race('formula_ford_race',         'formula_rookie', 'lcd_race.json')
practice('formula_ford_practice', 'formula_rookie', 'lcd_practice.json')

# Project CARS 2 — was missing from this script, so its screenshots were
# stale artefacts of an older revision rather than current output.
race('pcars2_cockpit_race',         'pcars2', 'pcars2_race.json')
practice('pcars2_cockpit_practice', 'pcars2', 'pcars2_practice.json')

# Gran Turismo 7
race('gt7_cockpit_race',         'gt7', 'gt7_race.json')
practice('gt7_cockpit_practice', 'gt7', 'gt7_practice.json')

# Skinned car archetypes — each carries its own palette, typography and panel
# shape (dashboard/widgets/skins.py) rather than the driver's global theme.
race('classic_default',  'classic',  'classic_default.json')
race('tuner_default',    'tuner',    'tuner_default.json')
race('hypercar_default', 'hypercar', 'hypercar_default.json')
# Mid-stage: handbrake pulled, 8.4 km covered in 7:12. `_snapshot` builds a
# per-frame state and doesn't accumulate, so the trip meter and its paired
# clock are supplied here — average speed is derived from the two.
race('rally_default',    'rally',    'rally_default.json',
     handbrake=0.65, distance_travelled=8420.0, session_elapsed=432.0)

def history_shots():
    """History browser list + detail over a synthetic logs dir."""
    import tempfile
    from core.history_browser import HistoryBrowser

    d = tempfile.mkdtemp()
    sessions = [
        ('session_20260701_1400_practice.csv',
         _summary_csv([91.0, 90.4, 90.8, 91.5], 'practice', '2026-07-01T14:00:00')),
        ('session_20260703_2010_qualifying.csv',
         _summary_csv([90.9, 90.1, 90.6], 'qualifying', '2026-07-03T20:10:00',
                      track='Monaco')
         .replace('S,game,f1_25', 'S,game,pcars2')
         .replace('S,car_name,McLaren', 'S,car_name,Formula Renault 3.5')
         .replace('S,car_class,formula1', 'S,car_class,pcars2')),
        ('session_20260705_1930_race.csv',
         _summary_csv([93.5, 92.1, 92.5, 92.9, 92.2, 92.7, 92.4, 92.5],
                      'race', '2026-07-05T19:30:00',
                      positions=[8, 7, 7, 6, 6, 6, 5, 5], rewound={3},
                      events=('2,20.5,collision,850.0,112.4,VERSTAPPEN',
                              '3,15.2,rewind,,205.0,'))
         + 'F,clean\nD,feeling,frustrated\nD,goal,race_prep\n'),
        ('session_20260707_1930_race.csv',
         _summary_csv([92.8, 92.0, 92.3, 92.6, 92.1, 92.4], 'race',
                      '2026-07-07T19:30:00', invalid={4})),
    ]
    for fname, text in sessions:
        with open(os.path.join(d, fname), 'w') as f:
            f.write(text)

    b = HistoryBrowser(screen, d)
    b._load_rows()
    b._draw_list()
    _save('history_list')

    b._open_detail(b._rows[1])   # the 2026-07-05 race (events + standings-rich)
    b._draw_detail()
    _save('history_detail')
    return d


_HIST_DIR = history_shots()
profile_shot('profile', _HIST_DIR)
settings_shot('settings_display', tab='display')
settings_shot('settings_units', tab='units')
settings_shot('settings_games', tab='games')
settings_shot('settings_data', tab='data')


def pre_session_shot():
    """Pre-session NEXT GOAL card over a synthetic logs dir."""
    import tempfile
    from core.pre_session import PreSessionView, build_pre_session
    from core.telemetry_model import TelemetryData

    d = tempfile.mkdtemp()
    with open(os.path.join(d, 'session_20260705_1000_hotlap.csv'), 'w') as f:
        f.write(_summary_csv([89.2, 88.61, 88.9, 89.4, 88.7, 89.0],
                             'hotlap', '2026-07-05T10:00:00',
                             invalid={4}, rewound={5}))
    goal = build_pre_session(d, TelemetryData(
        game='f1_25', car_class='formula1', track='Silverstone',
        session_type='hotlap'))
    PreSessionView(goal).render(screen)
    _save('pre_session')


pre_session_shot()


def trophies_shot():
    """Career badge gallery over a synthetic archive that earns a
    believable spread of trophies (mix of earned + unearned outlines)."""
    import tempfile
    from core.trophies_browser import TrophiesBrowser

    d = tempfile.mkdtemp()

    def _write(fname, times, session_type, started, **kw):
        with open(os.path.join(d, fname), 'w') as f:
            f.write(_summary_csv(times, session_type, started, **kw))

    # Four Silverstone practices, best lap improving each time → PB
    # streak (On a Roll), half-second leaps (Breakthrough), clean 10-lap
    # runs (Clean Sweep / Metronome). First is in the small hours
    # (Night Shift).
    _write('session_20260620_0215_practice.csv',
           [92.6, 92.3, 92.0, 92.4, 92.2, 92.1, 92.5, 92.3, 92.2, 92.4],
           'practice', '2026-06-20T02:15:00')
    _write('session_20260622_1930_practice.csv',
           [92.0, 91.7, 91.4, 91.8, 91.6, 91.5, 91.9, 91.6, 91.5, 91.7],
           'practice', '2026-06-22T19:30:00')
    _write('session_20260624_1930_practice.csv',
           [91.4, 91.1, 90.8, 91.2, 91.0, 90.9, 91.3, 91.0, 90.9, 91.1],
           'practice', '2026-06-24T19:30:00')
    _write('session_20260626_1930_practice.csv',
           [90.8, 90.5, 90.2, 90.6, 90.4, 90.3, 90.7, 90.4, 90.3, 90.5],
           'practice', '2026-06-26T19:30:00')

    # Four more tracks → Globetrotter, and career laps → Century.
    for i, track in enumerate(('Monaco', 'Spa', 'Suzuka', 'Monza')):
        _write(f'session_2026062{i}_1500_practice.csv',
               [91.5, 91.2, 90.9, 91.3, 91.1, 91.0, 91.4, 91.1, 90.9, 91.2,
                91.0, 90.8, 91.1, 90.9, 91.2],
               'practice', f'2026-06-2{i}T15:00:00', track=track)

    # A race win at Silverstone → First Blood + Winner + Podium.
    _write('session_20260628_2000_race.csv',
           [93.5, 92.8, 92.4, 92.6, 92.3, 92.5, 92.2, 92.4],
           'race', '2026-06-28T20:00:00',
           positions=[3, 2, 2, 1, 1, 1, 1, 1])
    # A P3 race at Monaco → another Podium.
    _write('session_20260630_2000_race.csv',
           [93.2, 92.6, 92.3, 92.5, 92.2, 92.4],
           'race', '2026-06-30T20:00:00', track='Monaco',
           positions=[6, 5, 4, 4, 3, 3])

    # A Project CARS 2 qualifying session → Multi-Disciplined (2 games).
    with open(os.path.join(d, 'session_20260702_1930_qualifying.csv'),
              'w') as f:
        f.write(_summary_csv([90.9, 90.4, 90.6, 90.3, 90.5],
                             'qualifying', '2026-07-02T19:30:00',
                             track='Brands Hatch')
                .replace('S,game,f1_25', 'S,game,pcars2')
                .replace('S,car_name,McLaren', 'S,car_name,Ginetta G40')
                .replace('S,car_class,formula1', 'S,car_class,pcars2'))

    b = TrophiesBrowser(screen, d)
    b._load()
    b._draw()
    _save('trophies')
    print(f'    ({b._earned_n} of {b._total_n} badges earned)')

    # Detail card for an earned badge with several sessions, and the
    # how-to card for one still on the board.
    earned = next((e for e in b._entries if e[0] == 'badge'
                   and e[2] is not None and len(e[2].get('sessions', [])) > 1),
                  None)
    if earned:
        b._open_detail(earned[1], earned[2])
        b._draw_detail()
        _save('trophies_detail')
    unearned = next((e for e in b._entries
                     if e[0] == 'badge' and e[2] is None), None)
    if unearned:
        b._open_detail(unearned[1], unearned[2])
        b._draw_detail()
        _save('trophies_detail_unearned')


trophies_shot()


def debrief_shots():
    """Post-session driver debrief question screens."""
    from core.debrief import DebriefScreen
    from sessionlog.debrief import QUESTIONS

    DebriefScreen(QUESTIONS['feeling'], 1, 3,
                  sub='Silverstone  ·  Hotlap  ·  7 laps just now').render(screen)
    _save('debrief_feeling')
    DebriefScreen(QUESTIONS['invalid_cause'], 3, 3).render(screen)
    _save('debrief_question')
    # The follow-up a FRUSTRATED driver gets in place of the data-derived
    # reaction (sessionlog.debrief.revise_after_feeling). Multi-select, shown
    # mid-answer — the state that carries the DONE bar and the selected chips.
    view = DebriefScreen(QUESTIONS['frustration'], 3, 3)
    view.toggle('lockups')
    view.toggle('inconsistent')
    view.render(screen)
    _save('debrief_frustration')


debrief_shots()


# End-of-session summary
session_summary('session_summary_practice', 'practice',
                [92.104, 90.512, 90.887, 91.203, 90.699, 92.441, 90.523],
                prior_times=[91.0, 90.4, 90.8],
                invalid={6})
session_summary('session_summary_paused', 'practice',
                [92.104, 90.512, 90.887, 91.203, 90.699, 92.441, 90.523],
                prior_times=[91.0, 90.4, 90.8],
                invalid={6}, allow_end=True, caption='SESSION PAUSED',
                dismiss_hint='TAP TO RESUME')
session_summary('session_summary_race', 'race',
                [93.511, 92.104, 92.512, 92.887, 92.203, 92.699, 92.441,
                 92.523, 92.310, 92.150],
                prior_times=[92.9, 92.3, 92.6, 92.5],
                positions=[8, 7, 7, 6, 6, 6, 5, 5, 5, 5],
                rewound={3}, grid=_RACE_GRID, standings=_RACE_STANDINGS,
                events=('2,20.5,collision,850.0,112.4,VERSTAPPEN',
                        '3,15.2,rewind,,205.0,',
                        '7,44.1,overtake,2100.0,610.2,LECLERC'))
# The card raised the moment the final classification lands: same summary,
# with the way out of the race on it.
session_summary('session_summary_race_result', 'race',
                [93.511, 92.104, 92.512, 92.887, 92.203, 92.699, 92.441,
                 92.523, 92.310, 92.150],
                prior_times=[92.9, 92.3, 92.6, 92.5],
                positions=[8, 7, 7, 6, 6, 6, 5, 5, 5, 5],
                rewound={3}, grid=_RACE_GRID, standings=_RACE_STANDINGS,
                allow_end=True, caption='RACE RESULT',
                dismiss_hint='TAP TO CONTINUE',
                events=('2,20.5,collision,850.0,112.4,VERSTAPPEN',
                        '3,15.2,rewind,,205.0,',
                        '7,44.1,overtake,2100.0,610.2,LECLERC'))


def track_recorder_shots():
    """Track recorder live view, driven through its phases on the REAL
    Silverstone geometry so the on-screen trace matches the actual circuit.

    The recorder needs a driven sequence (not a static snapshot), so it is fed
    the recorded left edge, right edge, racing line and pit lane straight out of
    tracks/f1-25_silverstone.json — the same points the map already holds. Each
    phase drives its own polyline; the mid-lap 'recording' shot is caught while
    only part of a lap has been traced, the 'complete' and 'pit' shots after the
    full geometry is in."""
    import json
    import math
    import tempfile
    from core.telemetry_model import TelemetryData
    from dashboard.track_recorder_dashboard import TrackRecorderDashboard
    from core.track_recorder import State

    tm    = json.load(open(os.path.join(os.path.dirname(__file__),
                                        'tracks', 'f1-25_silverstone.json')))
    LEFT  = tm['left_edge']
    RIGHT = tm['right_edge']
    LINE  = tm['lines']['formula1']['racing_line']
    PIT   = tm['pit_lane']
    TL    = tm['game_track_length_m']
    SB    = [b['lap_dist_m'] for b in tm['sectors']]   # two sector boundaries

    dash = TrackRecorderDashboard(800, 480, tracks_dir=tempfile.mkdtemp())
    lap = [1]

    def _sector(dist):
        return 0 if dist < SB[0] else (1 if dist < SB[1] else 2)

    def frame(poly, i, last=0.0):
        """One frame at vertex i of a closed polyline: position, tangent
        heading (F1 convention forward = (sin h, cos h)) and the lap distance /
        sector that vertex sits at."""
        m = len(poly)
        x, z = poly[i % m]
        nx, nz = poly[(i + 1) % m]
        h = math.atan2(nx - x, nz - z)
        dist = (i % m) / m * TL
        return TelemetryData(
            pos_valid=True, pos_x=x, pos_z=z, heading=h,
            lap_distance=dist, sector=_sector(dist), lap_number=lap[0],
            lap_time=(i % m) / m * 90, last_lap=last, in_pits=False,
            track='Silverstone', game='f1_25', car_class='formula1')

    def cross(poly, last=88.5):
        lap[0] += 1
        dash.update(frame(poly, 0, last=last))

    def feed(poly, lo, hi):
        m = len(poly)
        for i in range(int(m * lo), int(m * hi)):
            dash.update(frame(poly, i))

    # Ready state — idling on the left edge with the START button, before the
    # first recording. (Advance past the transient note without crossing S/F.)
    for i in range(0, len(LEFT) - 1):
        dash.update(frame(LEFT, i))
    dash.render(screen); _save('track_recorder_ready')

    # Left edge — press START, cross the line, snapshot part-way round.
    dash._do('start'); cross(LEFT); feed(LEFT, 0.0, 0.6)
    dash.render(screen); _save('track_recorder_recording')
    feed(LEFT, 0.6, 1.0); cross(LEFT); dash._do('accept')

    # Right edge, then three racing-line laps → complete. Each begins with START.
    dash._do('start'); cross(RIGHT); feed(RIGHT, 0.0, 1.0); cross(RIGHT); dash._do('accept')
    for _ in range(3):
        dash._do('start'); cross(LINE); feed(LINE, 0.0, 1.0); cross(LINE); dash._do('accept')
    assert dash.recorder.state == State.DONE
    dash.render(screen); _save('track_recorder_complete')

    # Optional pit-lane pass — the real recorded pit trip (entry road → lane →
    # exit road). Densify the 15 saved vertices for a smooth trace, and drive an
    # on-track lead-in first so the pass registers a genuine pit entry.
    dash._do('add_pit')

    def pit_frame(x, z, in_pits, limiter=False):
        return TelemetryData(
            pos_valid=True, pos_x=x, pos_z=z, heading=0.0, speed=60.0,
            lap_distance=-1, sector=0, lap_number=lap[0], lap_time=0,
            in_pits=in_pits, pit_limiter=limiter,
            track='Silverstone', game='f1_25', car_class='formula1')

    # Lead-in on the racing line up to the pit entry (so _pit_seen_track arms).
    for i in range(345, 360):
        x, z = LINE[i % len(LINE)]
        dash.update(pit_frame(x, z, in_pits=False))
    # The pit lane itself — densified, limiter on, in the pits.
    for a, b in zip(PIT, PIT[1:]):
        for k in range(8):
            t = k / 8.0
            dash.update(pit_frame(a[0] + (b[0] - a[0]) * t,
                                  a[1] + (b[1] - a[1]) * t,
                                  in_pits=True, limiter=True))
    # Rejoin the racing line — limiter off, back on track → capture ends.
    ex, ez = PIT[-1]
    dash.update(pit_frame(ex, ez, in_pits=False, limiter=False))
    dash.render(screen); _save('track_recorder_pit')

    # Marking sector lines by hand — offered only to a game with no sector
    # field, so the same geometry is presented as a Forza recording: one line
    # marked, driving on towards the next board.
    dash._do('accept')
    assert dash.recorder.state == State.DONE
    dash.recorder._game = 'fm'
    dash._do('mark_sectors')
    assert dash.recorder.sector_mode
    feed(LINE, 0.05, 0.31)
    dash._do('mark_sector')
    feed(LINE, 0.31, 0.55)
    dash._note_ttl = 0
    dash.render(screen); _save('track_recorder_sectors')
    dash.recorder._game = 'f1_25'


def track_adoption_shots():
    """Trying a map another game already recorded — the offer, and the verdict.

    Driven on the real Silverstone geometry: the F1 25 map goes on disk, an F1
    2017 car arrives at the same circuit, and a lap is driven against it. The
    'match' shot drives the recorded racing line back; the 'partial' shot
    drives it with one stretch pushed 60 m wide, standing in for a corner that
    was reprofiled between the two games."""
    import json
    import math
    import tempfile
    from core.telemetry_model import TelemetryData
    from dashboard.track_recorder_dashboard import TrackRecorderDashboard

    src = os.path.join(os.path.dirname(__file__), 'tracks',
                       'f1-25_silverstone.json')
    tm = json.load(open(src))
    LINE = tm['lines']['formula1']['racing_line']
    TL = tm['game_track_length_m']

    def scene(moved_from=None, moved_to=None, push=60.0):
        """A fresh tracks dir holding only the F1 25 map, and a dashboard with
        an F1 2017 car at that circuit."""
        d = tempfile.mkdtemp()
        json.dump(tm, open(os.path.join(d, 'f1-25_silverstone.json'), 'w'))
        dash = TrackRecorderDashboard(800, 480, tracks_dir=d)

        def frame(i, lap):
            m = len(LINE)
            x, z = LINE[i % m]
            if moved_from is not None and moved_from <= (i % m) < moved_to:
                mag = math.hypot(x, z) or 1.0        # push this stretch wide
                x, z = x + x / mag * push, z + z / mag * push
            nx, nz = LINE[(i + 1) % m]
            return TelemetryData(
                pos_valid=True, pos_x=x, pos_z=z,
                heading=math.atan2(nx - x, nz - z), speed=200.0,
                lap_distance=(i % m) / m * TL, lap_number=lap,
                track='Silverstone', game='f1_17', car_class='formula1_2017')

        dash.update(frame(0, 1))
        return dash, frame

    # The offer, before anything is driven.
    dash, _ = scene()
    dash.render(screen); _save('track_adopt_offer')

    for name, moved in (('track_adopt_match', None),
                        ('track_adopt_partial', (60, 95))):
        dash, frame = scene(*(moved or (None, None)))
        dash._do('try_existing')
        dash.recorder.arm()
        for lap in (1, 2):
            for i in range(len(LINE)):
                dash.update(frame(i, lap))
            dash.update(frame(0, lap + 1))
        dash.render(screen); _save(name)


track_recorder_shots()
track_adoption_shots()


def wheel_shot():
    """The wheel FFB crib sheet (opt-in WHEEL pill).

    Rendered against a SYNTHETIC personal layer rather than the maintainer's
    real config.json, so the shot shows every state the screen has — a game on
    the wheel, one of the driver's own starred games, a published value
    overridden, a game the manufacturer never listed — and doesn't change every
    time they re-slot their wheel.
    """
    from core.wheel_browser import WheelBrowser
    cfg = {"wheel": {
        "slots": {"F1 25": 1, "Forza Horizon 6": 2,
                  "Assetto Corsa Competizione": 3},
        "favourites": ["Assetto Corsa", "GRID Autosport", "Wreckfest", "F1 25"],
        "games": [
            {"name": "GRID Autosport", "mode": "RS", "filter": "6",
             "dampener": "40", "tf_audio": "", "angle": "900",
             "note": "Not on the manufacturer's list"},
            {"name": "Assetto Corsa Competizione", "filter": "5"},
        ]}}
    b = WheelBrowser(screen, cfg)
    b._load()
    b._draw()
    _save('wheel')
    # Scrolled to the foot of the list: the games already on the wheel, where
    # the slot chips, the EDITED mark and a note all show at once.
    b._pane.offset = 10 ** 6
    b._pane._clamp()
    b._draw()
    _save('wheel_on_wheel')
    # The slot picker, opened on a game that isn't on the wheel — the modal
    # names each slot's current occupant, so replacing one is a chosen act.
    b._pane.offset = 0
    b._picker = next(i for k, i in b._rows
                     if k == 'game' and i['name'] == 'Wreckfest')
    b._draw()
    b._draw_picker()
    _save('wheel_picker')


wheel_shot()



def dashboards_shot():
    """The per-game DASHBOARDS screen: F1 on the Tiles theme, the 2026 car
    on Cockpit with the spotter as its race view — and the two pickers."""
    from core.dashboards_browser import DashboardsBrowser
    from core.game_menu import _GAMES
    cfg = {"dashboards": {"formula1": {"theme": "Tiles"},
                          "formula1_2026": {"theme": "Cockpit",
                                            "race_view": "formula1_2026_spotter"}}}
    games = [{"id": g["id"], "name": g["name"], "color": g["color"]}
             for g in _GAMES]
    b = DashboardsBrowser(screen, cfg, games, start_game='f1_25')
    b._load()
    b._draw()
    _save('dashboards')
    row = next(i for k, i in b._rows
               if k == 'row' and i['car_class'] == 'formula1' and i['kind'] == 'theme')
    b._open_picker(row)
    b._draw_picker()
    _save('dashboards_picker')
    row = next(i for k, i in b._rows
               if k == 'row' and i['car_class'] == 'formula1_2026'
               and i['kind'] == 'race_view')
    b._open_picker(row)
    b._draw_picker()
    _save('dashboards_picker_race_view')


def whats_new_shot():
    """The what's-new card a driver sees on the menu after this update."""
    from core import whats_new
    entries = whats_new.load()[:1]
    whats_new._draw(screen, entries, entries[0].get("preview"),
                    whats_new._buttons(entries[0].get("action")), None,
                    entries[0].get("action"))
    _save('whats_new')


def hold_menu_shot():
    """The in-session hold menu over a live F1 race — what a 2-second press
    on the dashboard opens."""
    from core.hold_menu import HoldMenu
    race('hold_menu', 'f1', 'formula1_race.json')     # draws the backdrop
    HoldMenu().draw(screen, screen.copy())
    _save('hold_menu')


def car_class_shot():
    """"What kind of car is this?" — asked once for a Forza Motorsport car
    the class table does not know."""
    from core.car_class_card import CarClassCard
    CarClassCard("2023 Ferrari 296 GT3", lambda c: None).render(screen)
    _save('car_class_card')


def lap_menu_shots():
    """The double-tap lap menu over a live F1 race: choosing, then the
    confirmation with UNDO."""
    from core.lap_menu import INVALIDATE_LAST, SCREEN, LapMenu, StripRenderer
    strip, menu = StripRenderer(), LapMenu()
    menu.open_on(SCREEN, 8, 7, now=0.0)
    race('lap_menu', 'f1', 'formula1_race.json')
    strip.draw(screen, menu, 0.0)
    _save('lap_menu')
    menu.choose(INVALIDATE_LAST, 0.5)
    race('lap_menu_done', 'f1', 'formula1_race.json')
    strip.draw(screen, menu, 0.5)
    _save('lap_menu_done')


dashboards_shot()
whats_new_shot()
hold_menu_shot()
car_class_shot()
lap_menu_shots()

_write_previews()

pygame.quit()
print('\nDone.')
