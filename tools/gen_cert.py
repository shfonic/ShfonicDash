#!/usr/bin/env python3
"""Generate a self-signed local CA + server cert for the Pi's offline-PWA HTTPS.

iOS will only register a service worker (⇒ offline PWA) on an HTTPS origin, and
it only lets you *trust* a **Certificate Authority** — not a bare leaf cert. So
this mints a tiny local CA and a server certificate signed by it:

    certs/ca.pem       <- install + trust this ON THE PHONE (via the gated /setup wizard)
    certs/ca.key       <- the CA private key (kept to re-sign server certs)
    certs/server.pem   <- the server certificate (the Pi's HTTPS server uses this)
    certs/server.key   <- the server private key

Everything stays on the LAN — no internet, no public CA. Usage:

    python3 tools/gen_cert.py                       # host = this machine's <name>.local
    python3 tools/gen_cert.py --host dash.local --ip 192.168.1.42

Requires the `openssl` CLI (present on the Pi and macOS). Build-time tool.
"""
import argparse
import pathlib
import socket
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "certs"


def _default_host() -> str:
    """The Pi's own mDNS name, matching config_store.pwa_host's default so the
    cert and the pairing QR agree with zero config on whatever the Pi is named."""
    try:
        name = socket.gethostname().split(".")[0] or "shfonicdash"
    except Exception:
        name = "shfonicdash"
    return f"{name}.local"


def _run(cmd):
    try:
        subprocess.run(cmd, check=True)
    except FileNotFoundError:
        sys.exit("openssl not found — install it (it ships on the Pi/macOS).")
    except subprocess.CalledProcessError as e:
        sys.exit(f"openssl failed: {e}")


# iOS rejects TLS SERVER certs valid for more than 398 days ("not valid", even
# with the CA trusted). Keep the leaf well under that; the CA can be long-lived.
_SERVER_DAYS = 397
_CA_DAYS = 3650


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=_default_host(),
                    help="primary hostname (default: this machine's <hostname>.local)")
    ap.add_argument("--ip", action="append", default=[],
                    help="extra LAN IP to include (repeatable)")
    ap.add_argument("--server-days", type=int, default=_SERVER_DAYS,
                    help=f"server cert validity (default {_SERVER_DAYS}; iOS caps at 398)")
    ap.add_argument("--force-ca", action="store_true",
                    help="regenerate the CA too (forces a re-install/re-trust on phones)")
    args = ap.parse_args()

    OUT.mkdir(exist_ok=True)
    ca_key, ca_pem = OUT / "ca.key", OUT / "ca.pem"
    srv_key, srv_pem, srv_csr = OUT / "server.key", OUT / "server.pem", OUT / "server.csr"

    san = [f"DNS:{args.host}"]
    if not args.host.endswith(".local"):
        san.append(f"DNS:{args.host}.local")
    for ip in args.ip:
        san.append(f"IP:{ip}")
    san_line = "subjectAltName=" + ",".join(san)

    # 1. Local root CA — this is what the phone installs + trusts. REUSED if it
    # already exists, so refreshing the server cert never invalidates the CA the
    # phone already trusts (no re-install/re-trust needed). --force-ca overrides.
    reuse_ca = ca_pem.exists() and ca_key.exists() and not args.force_ca
    if reuse_ca:
        print(f"Reusing existing CA: {ca_pem} (phone trust preserved)")
    else:
        _run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
              "-keyout", str(ca_key), "-out", str(ca_pem), "-days", str(_CA_DAYS),
              "-subj", "/CN=Shfonic Dash Local CA/O=Shfonic Dash",
              "-addext", "basicConstraints=critical,CA:true,pathlen:0",
              "-addext", "keyUsage=critical,keyCertSign,cRLSign"])

    # 2. Server key + CSR.
    _run(["openssl", "req", "-newkey", "rsa:2048", "-nodes",
          "-keyout", str(srv_key), "-out", str(srv_csr),
          "-subj", f"/CN={args.host}"])

    # 3. Sign the server cert with the CA, carrying the SAN + server-auth usage.
    # Validity stays under the iOS 398-day limit.
    with tempfile.NamedTemporaryFile("w", suffix=".ext", delete=False) as ext:
        ext.write(san_line + "\n")
        ext.write("basicConstraints=critical,CA:false\n")
        ext.write("keyUsage=critical,digitalSignature,keyEncipherment\n")
        ext.write("extendedKeyUsage=serverAuth\n")
        ext_path = ext.name
    _run(["openssl", "x509", "-req", "-in", str(srv_csr),
          "-CA", str(ca_pem), "-CAkey", str(ca_key), "-CAcreateserial",
          "-out", str(srv_pem), "-days", str(min(args.server_days, 398)),
          "-extfile", ext_path])
    pathlib.Path(ext_path).unlink(missing_ok=True)
    srv_csr.unlink(missing_ok=True)

    print(f"\nWrote server cert ({min(args.server_days, 398)} days):\n"
          f"  {srv_pem}\n  {srv_key}\n  CA: {ca_pem}")
    print(f"SAN: {', '.join(san)}")
    if reuse_ca:
        print("\nCA unchanged — no phone re-install needed. Just reload the app.")
    else:
        print("\nOn the phone: on the Pi tap SETTINGS > COMPANION > the QR, scan "
              "it and follow the setup wizard (it downloads + installs this CA, "
              "then Certificate Trust Settings > enable 'Shfonic Dash Local CA').")


if __name__ == "__main__":
    main()
