"""Tests for core.session_notes — the write side of the X / N rows.

Pi-only (it touches the records index and lives in core/), so this file is
NOT part of the shared set synced to the companion. The read side is covered
by the shared tests/test_parser.py.
"""

import pytest

from core import session_notes
from sessionlog import records as session_db
from sessionlog.parser import parse

LAP_HEADER = ('H,lap_num,lap_time,s1,s2,s3,tyre_fl,tyre_fr,tyre_rl,tyre_rr,'
              'tyre_compound,fuel_remaining,fuel_per_lap,position,delta,invalid,rewinds')

CSV = '\n'.join((
    'S,version,1',
    'S,started_at,2026-08-24T18:00:00',
    'S,game,f1_25',
    'S,session_type,hotlap',
    'S,car_class,formula1',
    'S,track,Silverstone',
    LAP_HEADER,
    'L,1,91.200,,,,,,,,,,,,,0,0',
    'L,2,90.500,,,,,,,,,,,,,0,0',
)) + '\n'


@pytest.fixture
def csv_file(tmp_path, monkeypatch):
    monkeypatch.setattr(session_db, 'CACHE_DIR', str(tmp_path))
    monkeypatch.setattr(session_db, 'DB_PATH', str(tmp_path / '.sessions.db'))
    path = tmp_path / 'session_20260824_1800_hotlap.csv'
    path.write_text(CSV, encoding='utf-8')
    return path


def _parsed(path):
    return parse(path.read_text(encoding='utf-8'), path.name)


class TestWrites:
    def test_set_notes_round_trips(self, csv_file):
        assert session_notes.set_notes(str(csv_file), 'New wheel, wrong FFB.')
        s = _parsed(csv_file)
        assert s['driver_notes'] == 'New wheel, wrong FFB.'
        assert s['driver_notes_at']

    def test_multiline_note_stays_one_physical_row(self, csv_file):
        session_notes.set_notes(str(csv_file), 'Line one\nLine two')
        added = csv_file.read_text(encoding='utf-8')[len(CSV):]
        assert added.count('\n') == 1          # just the row terminator
        assert _parsed(csv_file)['driver_notes'] == 'Line one\nLine two'

    def test_set_excluded_both_ways(self, csv_file):
        session_notes.set_excluded(str(csv_file), True)
        assert _parsed(csv_file)['excluded'] is True
        session_notes.set_excluded(str(csv_file), False)
        assert _parsed(csv_file)['excluded'] is False

    def test_the_session_itself_is_untouched(self, csv_file):
        """Appending must never disturb a lap: these files are the archive."""
        session_notes.save(str(csv_file), 'A note', True)
        s = _parsed(csv_file)
        assert [lap['num'] for lap in s['laps']] == [1, 2]
        assert s['best_lap_time'] == pytest.approx(90.5)
        assert csv_file.read_text(encoding='utf-8').startswith(CSV)

    def test_notes_are_capped(self, csv_file):
        session_notes.set_notes(str(csv_file), 'x' * 5000)
        assert len(_parsed(csv_file)['driver_notes']) == session_notes.MAX_NOTE_CHARS

    def test_missing_file_fails_quietly(self, tmp_path):
        assert session_notes.set_notes(str(tmp_path / 'nope' / 'x.csv'), 'hi') is False


class TestSave:
    def test_save_writes_both(self, csv_file):
        assert session_notes.save(str(csv_file), 'Testing a new wheel', True)
        s = _parsed(csv_file)
        assert s['driver_notes'] == 'Testing a new wheel'
        assert s['excluded'] is True

    def test_resaving_unchanged_values_appends_nothing(self, csv_file):
        session_notes.save(str(csv_file), 'Same note', True)
        size = csv_file.stat().st_size
        session_notes.save(str(csv_file), 'Same note', True,
                           session=_parsed(csv_file))
        assert csv_file.stat().st_size == size

    def test_editing_a_note_appends_the_new_one(self, csv_file):
        session_notes.save(str(csv_file), 'First', False)
        session_notes.save(str(csv_file), 'Second', False,
                           session=_parsed(csv_file))
        assert _parsed(csv_file)['driver_notes'] == 'Second'

    def test_clearing_the_note(self, csv_file):
        session_notes.save(str(csv_file), 'First', False)
        session_notes.save(str(csv_file), '', False, session=_parsed(csv_file))
        assert _parsed(csv_file)['driver_notes'] == ''


class TestIndex:
    def test_index_row_updates_immediately(self, csv_file):
        session_db.sync()
        assert session_db.all_sessions()[0]['excluded'] == 0
        session_notes.save(str(csv_file), 'Shakedown', True)
        row = session_db.all_sessions()[0]
        assert (row['excluded'], row['has_notes']) == (1, 1)
        # ...and it no longer holds the record at this combo
        assert session_db.overall_best('f1_25', 'formula1', 'Silverstone',
                                       'hotlap') is None
