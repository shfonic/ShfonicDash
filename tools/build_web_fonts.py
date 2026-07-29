#!/usr/bin/env python3
"""Regenerate src/core/web_fonts.py — IBM Plex Mono base64-embedded for the
web companion.

The web companion (core.web_app) is styled on IBM Plex Mono. Pulling it from
Google Fonts is a hard external fetch that breaks the offline PWA, so the
Latin-subset woff2 for the four design-system weights (300/400/500/600) are
base64-embedded into web_fonts.py as data: URIs and prepended to APP_CSS.

This script downloads those woff2 (IBM Plex Mono, SIL OFL 1.1, Latin subset via
fontsource) and writes the module. Run it only when the weights/subset change:

    python3 tools/build_web_fonts.py

Requires network access (jsDelivr). The generated module is committed, so the
build itself never needs the network.
"""
import base64
import pathlib
import urllib.request

WEIGHTS = [300, 400, 500, 600]
URL = ("https://cdn.jsdelivr.net/fontsource/fonts/"
       "ibm-plex-mono@latest/latin-{w}-normal.woff2")
OUT = (pathlib.Path(__file__).resolve().parent.parent
       / "src" / "core" / "web_fonts.py")

HEADER = '''"""IBM Plex Mono, base64-embedded for the web companion.

The web companion (core.web_app) is styled on IBM Plex Mono. Loading it from
Google Fonts is a hard external fetch that breaks offline, so the Latin-subset
woff2 for the four weights the design system uses (300/400/500/600) are
base64-embedded here as data: URIs and prepended to APP_CSS. No network, no
CDN — the font is part of the served CSS and is precached by the PWA service
worker like any other asset.

Source: IBM Plex Mono (SIL Open Font License 1.1), Latin subset via fontsource.
Regenerate with tools/build_web_fonts.py. Pure data — no imports.
"""

'''


def main():
    faces = []
    for w in WEIGHTS:
        with urllib.request.urlopen(URL.format(w=w)) as r:
            data = r.read()
        if data[:4] != b"wOF2":
            raise SystemExit(f"weight {w}: not a woff2 (got {data[:4]!r})")
        faces.append((w, base64.b64encode(data).decode("ascii")))
        print(f"weight {w}: {len(data)} bytes")

    parts = [HEADER, "FONT_FACE_CSS = (\n"]
    for w, b64 in faces:
        parts.append("    \"@font-face{font-family:'IBM Plex Mono';"
                     "font-style:normal;\"\n")
        parts.append(f"    \"font-weight:{w};font-display:swap;\"\n")
        parts.append("    \"src:url(data:font/woff2;base64,"
                     f"{b64}) format('woff2');\"\n")
        parts.append("    \"}\"\n")
    parts.append(")\n")
    OUT.write_text("".join(parts), encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
