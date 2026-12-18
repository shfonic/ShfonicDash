"""Tests for sessionlog.share — the canonical AI coaching brief.

Shared with the companion via sync_shared.py: format_for_ai() is the single
source of the share text both apps produce. Sessions are built inline via
parse() (no fixture file) so the test is portable across both repos.
"""
from sessionlog import share
from sessionlog.parser import parse

LAP_HEADER = ('H,lap_num,lap_time,s1,s2,s3,tyre_fl,tyre_fr,tyre_rl,tyre_rr,'
              'tyre_compound,fuel_remaining,fuel_per_lap,position,delta,invalid,rewinds')


def _session():
    rows = ['S,version,1', 'S,started_at,2026-07-17T19:11:00',
            'S,game,f1_25', 'S,session_type,qualifying',
            'S,car_class,formula1_2026', 'S,driver_name,PIASTRI',
            'S,track,Silverstone', LAP_HEADER,
            'L,1,91.853,28.5,29.6,33.753,,,,,,,,,,0,0',
            'L,2,90.512,28.1,29.2,33.212,,,,,,,,,,0,0']
    return parse('\n'.join(rows) + '\n', 'session_20260717_1911_qualifying.csv')


def test_brief_has_coach_framing_and_core_sections():
    txt = share.format_for_ai(_session())
    assert txt
    assert "sim-racing coach" in txt          # role preamble
    assert "SIM RACING SESSION" in txt         # header
    assert "PACE ANALYSIS" in txt              # pace section
    assert "AI ANALYSIS GUIDANCE" in txt       # analysing-model guidance


def test_profile_preamble_addresses_the_driver():
    txt = share.format_for_ai(
        _session(), profile={"name": "Alex", "experience_label": "Experienced"})
    assert "Alex" in txt
    assert "Experienced" in txt


def test_no_profile_omits_the_name_line():
    txt = share.format_for_ai(_session(), profile=None)
    assert "SIM RACING SESSION" in txt
    assert "The driver's name is" not in txt


def test_journal_entry_is_included_when_given():
    txt = share.format_for_ai(
        _session(), journal_entry={"icon": "🏁", "text": "A tidy qualifying run."})
    assert "JOURNAL" in txt
    assert "A tidy qualifying run." in txt


def test_real_track_name_used():
    # circuits.display_name turns the F1 short name into the real circuit name.
    txt = share.format_for_ai(_session())
    assert "Silverstone Circuit" in txt


def test_pure_stdlib_no_toolkit_imports():
    import sessionlog.share as s
    src = open(s.__file__, encoding="utf-8").read()
    assert "import pygame" not in src
    assert "import ui" not in src


class TestDriverReflection:
    """The brief's DRIVER SESSION REFLECTION section carries the driver's own
    note when they wrote one, and keeps the type-it-in prompt when they
    didn't — the AI guidance around it is the same either way."""

    def test_note_replaces_the_placeholder_prompt(self):
        session = _session()
        session['driver_notes'] = 'New wheel, wrong FFB settings all session.'
        txt = share.format_for_ai(session)
        assert 'DRIVER SESSION REFLECTION' in txt
        assert 'New wheel, wrong FFB settings all session.' in txt
        assert 'add your own thoughts' not in txt
        assert 'primary source of truth' in txt

    def test_no_note_keeps_the_prompt(self):
        txt = share.format_for_ai(_session())
        assert 'add your own thoughts' in txt

    def test_excluded_session_says_so(self):
        session = _session()
        session['driver_notes'] = 'Shakedown only.'
        session['excluded'] = True
        txt = share.format_for_ai(session)
        assert 'excluded this session from their records' in txt

    def test_excluded_without_a_note_does_not_claim_a_reflection(self):
        session = _session()
        session['excluded'] = True
        txt = share.format_for_ai(session)
        assert 'add your own thoughts' in txt


class TestSlowLapsInATimeTrial:
    """A time trial has nothing to cool down for, so the brief must never
    hand a slow lap to the coach as a deliberate cooldown — in a TT it is a
    mistake, spin or run-off the game did not invalidate."""

    @staticmethod
    def _hotlap(*times):
        rows = ['S,version,1', 'S,started_at,2026-07-17T19:11:00',
                'S,game,f1_25', 'S,session_type,hotlap',
                'S,car_class,formula1', 'S,track,Silverstone', LAP_HEADER]
        rows += [f'L,{i},{t},,,,,,,,,,,,,0,0'
                 for i, t in enumerate(times, start=1)]
        return parse('\n'.join(rows) + '\n',
                     'session_20260717_1911_hotlap.csv')

    def test_slow_lap_is_coached_not_excused(self):
        txt = share.format_for_ai(self._hotlap(90.0, 110.0, 88.0))
        assert 'Treat as intentional' not in txt
        assert 'battery-recharge' not in txt
        assert 'Lap 2 was driven well off the pace' in txt
        assert 'mistake, a spin or a trip down a run-off' in txt

    def test_type_guidance_rules_cooldowns_out(self):
        txt = share.format_for_ai(self._hotlap(90.0, 90.2))
        assert 'no cool-down or recharge laps in a time trial' in txt
        assert 'Treat as intentional' not in txt

    def test_qualifying_still_gets_the_cooldown_read(self):
        session = _session()
        session['laps'].append({'num': 3, 'time': 110.0, 'valid': True,
                                'rewinds': 0})
        session['laps'].append({'num': 4, 'time': 90.6, 'valid': True,
                                'rewinds': 0})
        txt = share.format_for_ai(session)
        assert 'deliberate cooldown' in txt
        assert 'Treat as intentional' in txt
