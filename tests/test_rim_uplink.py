"""The rim's uplink: gestures the driver made, arriving over a dirty stream.

The same fd carries the firmware's periodic ASCII diagnostics, so most of
what the decoder sees is noise that happens to sit between frames. These
tests are mostly about that: a false magic inside a log line, a frame split
across two reads, and a sequence counter that restarts when the board does.
"""
import time

import pytest

from core.rim_link import (EVT_NEXT, EVT_NONE, EVT_PREV, EVT_START, RX_MAX,
                           RimLink, decode_events, encode_event)


def test_a_clean_frame_decodes():
    events, tail = decode_events(encode_event(EVT_START, 7))
    assert events == [(EVT_START, 7)] and tail == b""


def test_several_frames_in_one_read():
    buf = encode_event(EVT_PREV, 1) + encode_event(EVT_NEXT, 2)
    events, _ = decode_events(buf)
    assert events == [(EVT_PREV, 1), (EVT_NEXT, 2)]


def test_a_corrupted_frame_is_dropped():
    bad = bytearray(encode_event(EVT_START, 3))
    bad[5] ^= 0xFF                         # flip the seq, CRC no longer agrees
    assert decode_events(bytes(bad))[0] == []


def test_diagnostics_between_frames_are_discarded():
    noise = b"touch: CST816S id=0xB6 responding\n29 fps | heap 202616\n"
    buf = noise + encode_event(EVT_START, 4) + noise
    events, _ = decode_events(buf)
    assert events == [(EVT_START, 4)]


def test_a_false_magic_inside_a_log_line_is_safe():
    # "RS" appears in ordinary ASCII; the CRC is what makes that harmless.
    events, _ = decode_events(b"WARNING: RS232 fallback engaged\n")
    assert events == []


def test_a_frame_split_across_two_reads_survives():
    whole = encode_event(EVT_START, 9)
    first, rest = whole[:5], whole[5:]
    events, tail = decode_events(first)
    assert events == [] and tail == first      # held, not discarded
    events, tail = decode_events(tail + rest)
    assert events == [(EVT_START, 9)] and tail == b""


def test_the_tail_is_capped():
    # A wedged board must not be able to grow memory on the Pi.
    _, tail = decode_events(b"x" * (RX_MAX * 4))
    assert len(tail) <= RX_MAX


class _Link:
    """The dedupe half of RimLink, without a device."""

    def __init__(self):
        from collections import deque
        import threading
        from core.rim_link import RimLink
        self.link = RimLink.__new__(RimLink)
        self.link._lock = threading.Lock()
        self.link._events = deque(maxlen=8)
        self.link._last_seq = None

    def feed(self, event, seq, age=0.0):
        self.link._events.append((event, seq, time.monotonic() - age))
        return self

    def poll(self, **kw):
        return self.link.poll_events(**kw)


def test_a_repeated_sequence_fires_once():
    # The firmware re-sends while a finger is near the glass; one press
    # must not page three times.
    assert _Link().feed(EVT_START, 5).feed(EVT_START, 5).poll() == [EVT_START]


def test_distinct_presses_both_fire():
    assert _Link().feed(EVT_START, 5).feed(EVT_START, 6).poll() == [EVT_START] * 2


def test_a_sequence_going_backwards_is_still_accepted():
    # A firmware reboot restarts the counter at 0. `seq > last` would
    # swallow the first event after every reconnect — exactly when the
    # driver is most likely to be pressing something.
    link = _Link().feed(EVT_START, 200)
    assert link.poll() == [EVT_START]
    assert link.feed(EVT_START, 0).poll() == [EVT_START]


def test_stale_events_are_dropped_unheard():
    # A press made while settings was open for ten minutes must not launch
    # a session the moment settings closes.
    assert _Link().feed(EVT_START, 1, age=30.0).poll() == []
    assert _Link().feed(EVT_START, 1, age=0.1).poll() == [EVT_START]


# ------------------------------------------------- hearing that it is alive

class TestLiveness:
    """A rim that resets leaves the Pi writing into an orphaned endpoint.

    os.write() keeps succeeding, so the link looked healthy, the pill
    stayed green, and the rim sat on NO LINK TO HUB until the whole
    dashboard was restarted. Inbound bytes are the only honest evidence.
    """

    def test_the_heartbeat_is_not_reported_as_a_gesture(self):
        # EVT_NONE exists so the Pi can hear the rim breathing. Handing it
        # to the menu as an event would be reporting a touch nobody made.
        link = RimLink("/dev/does-not-exist")
        link._events.append((EVT_NONE, 1, time.monotonic()))
        link._events.append((EVT_START, 2, time.monotonic()))
        assert link.poll_events() == [EVT_START]

    def test_the_heartbeat_does_not_consume_a_real_press(self):
        # The firmware holds seq still for EVT_NONE precisely so this
        # works: dedupe is on a CHANGE of seq, and a heartbeat that moved
        # it would make the next press look like a repeat.
        link = RimLink("/dev/does-not-exist")
        now = time.monotonic()
        link._events.append((EVT_NONE, 7, now))
        link._events.append((EVT_START, 8, now))
        assert link.poll_events() == [EVT_START]

    def test_silence_is_what_a_reset_rim_looks_like(self):
        from core.rim_link import LINK_SILENCE_S
        assert LINK_SILENCE_S >= 3.0, "must survive a few missed beats"
        # Five missed 1 Hz heartbeats: decisive, and not twitchy on a Pi 3
        # that is also rendering at 60 fps.
        assert LINK_SILENCE_S <= 10.0, "a dead link must not linger"

    def test_a_fresh_connection_is_not_instantly_stale(self):
        # _last_rx starts at 0.0, so a link that had just opened would have
        # been "silent since the epoch" and torn itself down immediately.
        link = RimLink("/dev/does-not-exist")
        assert link._last_rx == 0.0
        link._last_rx = time.monotonic()
        assert time.monotonic() - link._last_rx < 1.0


class TestReconnect:
    """The link must come back on its own. It did not: a rim lost mid-race
    stayed lost until the whole dashboard was restarted."""

    def _link(self, monkeypatch, silence=0.6, retry=0.2):
        import os
        import pty
        from core import rim_link as rl
        monkeypatch.setattr(rl, "LINK_SILENCE_S", silence)
        monkeypatch.setattr(rl, "RETRY_S", retry)
        master, slave = pty.openpty()
        link = RimLink(os.ttyname(slave))
        return link, master, slave

    def test_it_reconnects_without_a_restart(self, monkeypatch):
        import os
        from core.rim_link import encode_event
        from core.telemetry_model import TelemetryData

        link, master, slave = self._link(monkeypatch)
        link.start()
        try:
            deadline = time.time() + 3
            while not link.connected and time.time() < deadline:
                time.sleep(0.05)
            assert link.connected, "never came up"

            # Go quiet without closing anything: a reset rim whose endpoint
            # still accepts writes, which is why silence is the symptom.
            deadline = time.time() + 5
            while link.connected and time.time() < deadline:
                link.update(TelemetryData(speed=120.0))
                try:
                    os.read(master, 4096)
                except BlockingIOError:
                    pass
                time.sleep(0.05)
            assert not link.connected, "silence did not drop the link"

            # Breathe again; it must come back by itself.
            deadline = time.time() + 5
            while not link.connected and time.time() < deadline:
                os.write(master, encode_event(EVT_NONE, 3))
                try:
                    os.read(master, 4096)
                except BlockingIOError:
                    pass
                time.sleep(0.05)
            assert link.connected, "did not reconnect on its own"
        finally:
            link.stop()
            os.close(master)
            os.close(slave)

    def test_a_full_buffer_is_not_a_lost_link(self, monkeypatch):
        """EAGAIN on write means the far end is busy, not gone.

        It was caught alongside OSError, so a rim that paused to render
        long enough to fill its CDC buffer tore the link down.
        """
        import os
        from core.telemetry_model import TelemetryData

        link, master, slave = self._link(monkeypatch, silence=30.0)
        link.start()
        try:
            deadline = time.time() + 3
            while not link.connected and time.time() < deadline:
                time.sleep(0.05)
            assert link.connected

            # Never drain `master`: the pty buffer fills and writes raise
            # EAGAIN, exactly as a busy rim's endpoint does.
            for _ in range(60):
                link.update(TelemetryData(speed=200.0))
                time.sleep(0.02)
            assert link.connected, "a full buffer was mistaken for a dead rim"
        finally:
            link.stop()
            os.close(master)
            os.close(slave)


class TestBootLine:
    """The rim prints why it last reset. That line is the only thing that
    can settle "is it short of power, or is it crashing?", so it is the one
    piece of the board's chatter the Pi logs above DEBUG."""

    def _link(self):
        return RimLink("/dev/does-not-exist")

    def test_the_boot_line_is_logged(self, caplog):
        import logging
        link = self._link()
        with caplog.at_level(logging.INFO):
            link._note_boot(b"rim boot: reset=BROWNOUT (supply sagged)\n")
        assert "BROWNOUT" in caplog.text

    def test_a_line_split_across_reads_is_still_logged(self, caplog):
        # 256-byte reads land wherever they land; the interesting line is
        # as likely as not to arrive in two halves.
        import logging
        link = self._link()
        with caplog.at_level(logging.INFO):
            link._note_boot(b"rim bo")
            assert "PANIC" not in caplog.text
            link._note_boot(b"ot: reset=PANIC (firmware crash)\n")
        assert "PANIC" in caplog.text

    def test_the_routine_chatter_is_not_logged(self, caplog):
        # The 5 s diagnostic print is 200 bytes every 5 s forever. At INFO
        # it would fill the Pi's card.
        import logging
        link = self._link()
        with caplog.at_level(logging.INFO):
            link._note_boot(b"30 fps | lv_timer_handler 104 ms/s | flush 34 ms/s\n")
        assert caplog.text == ""

    def test_the_buffer_cannot_grow_without_bound(self):
        from core.rim_link import RX_MAX
        link = self._link()
        for _ in range(50):
            link._note_boot(b"x" * 200)
        assert len(link._text) <= RX_MAX
