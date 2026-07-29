#!/usr/bin/env python3
"""One-shot setup for the offline companion (ROADMAP Phase 12).

Runs the three build-time steps in order so the Pi can serve the offline PWA
over HTTPS:

    1. vendor Pyodide    (tools/vendor_pyodide.py)  — once; needs internet
    2. generate the cert (tools/gen_cert.py)        — self-signed local CA
    3. build the app     (build_pwa.py)             — assembles pwa/dist/

Idempotent: steps 1 and 2 are skipped if already done (pass --force to redo).
Detects this machine's hostname + primary LAN IP for the certificate.

    python3 tools/setup_offline.py
    python3 tools/setup_offline.py --host dash.local --ip 192.168.1.42 --force

**After running this, restart the dashboard** so it picks up the new cert and
starts the HTTPS server.
"""
import argparse
import pathlib
import socket
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable


def _primary_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))          # no packet sent; just picks the iface
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return ""


def _run(script, *args):
    print(f"\n=== {script} {' '.join(args)} ===")
    r = subprocess.run([PY, str(ROOT / script), *args])
    if r.returncode != 0:
        sys.exit(f"{script} failed — see output above.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", help="cert hostname (default: this Pi's <name>.local)")
    ap.add_argument("--ip", help="LAN IP for the cert (default: auto-detected)")
    ap.add_argument("--force", action="store_true",
                    help="re-vendor Pyodide + regenerate the cert even if present")
    args = ap.parse_args()

    # Always run the vendor step — it is idempotent (skips files already present)
    # and self-heals a partial vendor, e.g. a missing sqlite3 package.
    _run("tools/vendor_pyodide.py")

    # Always run gen_cert — it REUSES an existing CA (so phones keep trusting it)
    # and just refreshes the short-lived (iOS-398-day-safe) server cert.
    cert_args = []
    if args.host:
        cert_args += ["--host", args.host]
    ip = args.ip or _primary_ip()
    if ip:
        cert_args += ["--ip", ip]
    if args.force:                     # regenerate the CA too (forces re-trust)
        cert_args.append("--force-ca")
    _run("tools/gen_cert.py", *cert_args)

    _run("build_pwa.py")

    print("\n✓ Offline companion built.")
    print("  → RESTART THE DASHBOARD so the HTTPS server serves the refreshed")
    print("    cert (a running server keeps the old one in memory). Or use the")
    print("    in-app SETTINGS → COMPANION → SET UP / REBUILD button, which")
    print("    reloads it for you. Then scan the QR — no phone re-install needed.")


if __name__ == "__main__":
    main()
