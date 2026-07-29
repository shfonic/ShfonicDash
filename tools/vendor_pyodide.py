#!/usr/bin/env python3
"""Vendor the Pyodide runtime so the offline PWA loads it from the Pi, not a CDN.

The offline web companion runs the `sessionlog` engine in the browser under
Pyodide. To keep everything on the Pi with no internet dependency at runtime,
the Pyodide core files are downloaded once (build-time) into pwa/vendor/pyodide/
and served by the Pi like any other PWA asset. `sessionlog` needs no third-party
Python packages (pure stdlib + sqlite3, which is built into Pyodide core), so
only the core runtime is vendored — not the full package set.

    python3 tools/vendor_pyodide.py

Requires network access this once (jsdelivr). pwa/vendor/ is gitignored; the
files are copied into pwa/dist/pyodide/ by build_pwa.py and precached by the SW.
"""
import json
import pathlib
import urllib.request

VERSION = "v0.26.4"
BASE = f"https://cdn.jsdelivr.net/pyodide/{VERSION}/full/"
# Core files to boot Pyodide. python_stdlib.zip is the *vendored* stdlib; note
# sqlite3 is UNVENDORED in Pyodide (a separate package), fetched below.
CORE = [
    "pyodide.js",
    "pyodide.mjs",
    "pyodide.asm.js",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
]
# Pyodide packages the engine needs at runtime (sessionlog.records uses sqlite3).
PACKAGES = ["sqlite3"]
OUT = pathlib.Path(__file__).resolve().parent.parent / "pwa" / "vendor" / "pyodide"


def _fetch(name: str) -> int:
    """Download BASE/name into OUT/name if missing. Returns bytes fetched (0 if
    skipped) so re-running never re-downloads the ~10 MB wasm."""
    dst = OUT / name
    if dst.exists() and dst.stat().st_size > 0:
        print(f"  {name}: present — skip")
        return 0
    with urllib.request.urlopen(BASE + name) as r:
        data = r.read()
    dst.write_bytes(data)
    print(f"  {name}: {len(data):,} bytes")
    return len(data)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "VERSION").write_text(VERSION + "\n")
    total = sum(_fetch(name) for name in CORE)

    # Resolve each runtime package to its file from the (now-present) lock and
    # fetch it, so loadPackage() finds it locally at the self-hosted indexURL.
    lock = json.loads((OUT / "pyodide-lock.json").read_text())
    pkgs = lock.get("packages", {})
    for pkg in PACKAGES:
        info = pkgs.get(pkg)
        if not info:
            print(f"  WARNING: package '{pkg}' not in lock — skipping")
            continue
        total += _fetch(info["file_name"])

    print(f"Vendored Pyodide {VERSION} (+{', '.join(PACKAGES)}) → {OUT} "
          f"(+{total:,} bytes this run)")


if __name__ == "__main__":
    main()
