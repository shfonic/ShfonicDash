#!/usr/bin/env python3
"""Feed the steering-wheel rim display from mock telemetry, over USB.

A development harness, not part of the dashboard: it lets the rim be driven
at a desk with no game, no Pi and no car, which is how its layout gets judged
without a 25-second build-and-flash cycle for every change.

    python3 tools/rim_feed.py                      # f1, until Ctrl-C
    python3 tools/rim_feed.py --preset f1_26       # 2026: S MODE + BOOST
    python3 tools/rim_feed.py --preset f2 --seconds 20
    python3 tools/rim_feed.py --verify             # prove the far end got them
    python3 tools/rim_feed.py --status garage      # drive one of the five screens
    python3 tools/rim_feed.py --card "F1 25,PROJECT CARS 2" --listen

`--card --listen` stands in for the whole hub: it sends the menu card the
game screen sends, reads the rim's uplink, and walks the named games on a
swipe exactly as `GameMenu._rim_step` does — so the carousel, the prompt and
the long press can all be judged at a desk with no Pi, no game and no car.

`--verify` is the one worth knowing about. The rim never replies — the
protocol is deliberately one-way — so there is no acknowledgement to check.
What it does instead is read the firmware's own diagnostic line, which counts
only the frames it rendered while the link was live: a non-zero fps there is
proof the bytes arrived, were checksummed and were drawn, which no amount of
"the write() succeeded" on this end can tell you.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from dataclasses import replace                                  # noqa: E402
from core.rim_link import (_STATUS_NAMES, EVT_NEXT, EVT_PREV,     # noqa: E402
                           EVT_START, RIM_LIVE, RIM_MENU, UI_START,
                           decode_events, encode, encode_ui, find_port,
                           crc16, open_raw, rgb565)
from core.telemetry_model import TelemetryData        # noqa: E402
from telemetry.mock import MockTelemetry              # noqa: E402


_EVENT_WORDS = {EVT_START: "long press (START)", EVT_PREV: "swiped back",
                EVT_NEXT: "swiped on"}


def _strip_frames(buf: bytes) -> str:
    """The diagnostics with the rim's uplink frames taken out.

    The two share one stream, so a heartbeat lands in the middle of a line
    and prints as mojibake. Filtering unprintable bytes is not enough —
    'R' and 'S' are perfectly printable, so the magic survives and the
    frames read as litter. Whole frames are removed instead, matched the
    same way the Pi matches them.
    """
    out, i, n = bytearray(), 0, len(buf)
    while i < n:
        if (buf[i:i + 2] == b"RS" and i + 8 <= n and buf[i + 3] == 2
                and crc16(buf[i + 2:i + 6]) == int.from_bytes(
                    buf[i + 6:i + 8], "little")):
            i += 8                       # a frame; drop it whole
            continue
        out.append(buf[i])
        i += 1
    return "".join(chr(b) if 32 <= b < 127 or b == 10 else "" for b in out)


def _apply(event, pick, games):
    """Walk the carousel the way `GameMenu._rim_step` does."""
    if games and event in (EVT_PREV, EVT_NEXT):
        pick = (pick + (1 if event == EVT_NEXT else -1)) % len(games)
    return pick, _EVENT_WORDS.get(event, f"event {event}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preset", default="f1", help="mock preset (default: f1)")
    ap.add_argument("--port", default="", help="serial port (default: autodetect)")
    ap.add_argument("--seconds", type=float, default=0.0, help="0 = until Ctrl-C")
    ap.add_argument("--hz", type=float, default=30.0)
    ap.add_argument("--verify", action="store_true",
                    help="read the firmware's diagnostics back and report")
    ap.add_argument("--game", default="",
                    help="game name for the card/waiting screen (SU frame)")
    ap.add_argument("--best", type=float, default=0.0,
                    help="session best in seconds, for the stopped-car screen")
    ap.add_argument("--theo", type=float, default=0.0,
                    help="theoretical best in seconds")
    ap.add_argument("--to-beat", type=float, default=0.0, dest="to_beat",
                    help="the target time, whatever it currently means")
    ap.add_argument("--target-label", default="", dest="target_label",
                    help='label for it, e.g. "TO MAKE Q2" or "FOR P9"')
    ap.add_argument("--flag", default="",
                    choices=("", "green", "yellow", "red", "sc", "vsc",
                             "blue", "chequered"),
                    help="flag to show; the Pi normally sends FlagAlert's "
                         "verdict, not the raw field")
    ap.add_argument("--safety-car", default="", choices=("", "sc", "vsc"),
                    dest="safety_car",
                    help="cycle a mock safety car (10 s clear, 40 s out, last "
                         "10 s ending) with a moving delta; sets the flag too")
    ap.add_argument("--fuel", type=float, default=-1.0,
                    help="override fuel as a percent of tank (the mock "
                         "never burns any, so the ring sits full)")
    ap.add_argument("--card", default="",
                    help="comma-separated game names: send the menu card "
                         "instead of telemetry, and walk them on a swipe")
    ap.add_argument("--colour", default="ff3b30",
                    help="card accent as hex rrggbb (default: ff3b30)")
    ap.add_argument("--listen", action="store_true",
                    help="decode and print the rim's uplink events")
    ap.add_argument("--pit", default="", choices=("", "approach", "lane"),
                    help="drive the pit face: speed falls from 160 to 50 "
                         "over 8 s against --pit-limit, then repeats")
    ap.add_argument("--pit-limit", type=float, default=60.0, dest="pit_limit",
                    help="pit limit in km/h for --pit (0 = not reported)")
    ap.add_argument("--time-left", type=float, default=0.0, dest="time_left",
                    help="session clock in seconds, counting down (shown on "
                         "the garage screen; try --status garage)")
    ap.add_argument("--status", default="live",
                    choices=sorted(_STATUS_NAMES.values()),
                    help="which screen to drive (default: live)")
    args = ap.parse_args()

    status = next(k for k, v in _STATUS_NAMES.items() if v == args.status)
    # A card is the menu, and the menu has no car. Saying so costs nothing
    # here and saves driving the rim's LIVE screen with a blank telemetry
    # frame, which is exactly the thing `set_idle` exists to avoid.
    games = [g.strip() for g in args.card.split(",") if g.strip()]
    if games and args.status == "live":
        status = RIM_MENU
    try:
        colour = tuple(int(args.colour.lstrip("#")[i:i + 2], 16)
                       for i in (0, 2, 4))
    except ValueError:
        sys.exit(f"--colour wants hex rrggbb, got {args.colour!r}")
    pick = 0

    port = args.port or find_port()
    if not port:
        sys.exit("no rim found — looked for /dev/ttyACM*, /dev/cu.usbmodem*")
    fd = open_raw(port)
    print(f"feeding {port} from mock preset '{args.preset}' at {args.hz:g} Hz, "
          f"status={_STATUS_NAMES[status]}"
          + (f", card='{games[pick]}'" if games else ""))
    if args.listen:
        print("listening — swipe or long-press the rim")

    src = MockTelemetry(preset=args.preset, safety_car=args.safety_car)
    src.connect()
    period, t0, sent, rx = 1.0 / args.hz, time.time(), 0, b""
    tail, last_seq = b"", None
    try:
        while args.seconds <= 0 or time.time() - t0 < args.seconds:
            if sent % 8 == 0:                 # ~4 Hz against a 30 Hz feed
                if games:
                    os.write(fd, encode_ui(UI_START, games[pick],
                                           "HOLD TO START", rgb565(colour)))
                elif args.game or args.target_label:
                    os.write(fd, encode_ui(line1=args.game,
                                           line2=args.target_label))
            # In card mode the state frame carries no car at all — the same
            # blank frame `RimLink.set_idle` sends from the menu, for the
            # same reason: never transmit a number you do not believe.
            d = TelemetryData() if games else src.read()
            if args.best and not games:
                d = replace(d, best_lap=args.best)
            if args.fuel >= 0 and not games:
                d = replace(d, fuel_capacity=100.0, fuel_remaining=args.fuel)
            if args.time_left and not games:
                d = replace(d, session_time_remaining=max(
                    0.0, args.time_left - (time.time() - t0)))
            pit = {"approach": 1, "lane": 2}.get(args.pit, 0)
            if pit and not games:
                # A braking approach: 160 -> 50 km/h over 8 s, so the speed
                # and the ring cross the limit and turn from red to green.
                phase = ((time.time() - t0) % 8.0) / 8.0
                d = replace(d, speed=160.0 - 110.0 * phase, gear="3",
                            throttle=0.0, brake=0.4 * (1 - phase),
                            pit_speed_limit=args.pit_limit,
                            pit_limiter=(pit == 2 and phase > 0.5))
            # The Pi sends FlagAlert's verdict; under a mock SC that is the
            # SC itself, so follow the cycle rather than a fixed --flag.
            flag = d.safety_car if args.safety_car else args.flag
            os.write(fd, encode(d, status, args.theo, args.to_beat,
                                flag, pit))
            sent += 1
            if args.verify or args.listen:
                try:
                    chunk = os.read(fd, 512)
                except BlockingIOError:
                    chunk = b""
                rx += chunk
                if args.listen and chunk:
                    events, tail = decode_events(tail + chunk)
                    for ev, seq in events:
                        # Dedupe on a CHANGE of seq, exactly as
                        # RimLink.poll_events does — a reboot restarts the
                        # counter at 0, and `seq > last` would swallow the
                        # first press after every reconnect.
                        if seq == last_seq:
                            continue
                        last_seq = seq
                        pick, label = _apply(ev, pick, games)
                        print(f"  rim: {label}" + (f" -> {games[pick]}"
                                                   if games else ""))
                        if ev == EVT_START and games:
                            print(f"  START: would launch {games[pick]!r}")
            time.sleep(period)
    except KeyboardInterrupt:
        pass
    finally:
        src.disconnect()
        os.close(fd)

    print(f"sent {sent} frames in {time.time() - t0:.1f}s")
    if args.verify:
        text = _strip_frames(rx)
        lines = [l for l in text.splitlines() if "fps" in l]
        for l in lines:
            print("  rim:", l.strip())
        # The fps counter only counts the *live* face. A card screen draws
        # and redraws without ever incrementing it, so in card mode the
        # proof is the flush counter instead — pixels reaching the panel.
        if games:
            drew = [l for l in lines if "px/s" in l and " 0 px/s" not in l]
            print("VERIFIED — the rim is painting the card" if drew else
                  "NO RENDER — frames were written but the panel is idle")
        else:
            rendered = [l for l in lines if not l.strip().startswith("0 fps")]
            print("VERIFIED — the rim rendered the frames" if rendered else
                  "NO RENDER — frames were written but the rim drew none")


if __name__ == "__main__":
    main()
