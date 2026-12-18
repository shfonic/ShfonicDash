#!/usr/bin/env python3
"""Assemble the offline web-companion PWA bundle (ROADMAP Phase 12).

The web companion (src/core/web_app.py) is normally server-rendered on the Pi.
This build packages the *same* pure-stdlib engine so it can run in the browser
under Pyodide, giving an installable, offline iPhone app hosted on shfonic.com.

What it produces under pwa/dist/ (upload this folder to the static host):

    index.html app.js sw.js manifest.webmanifest   ← the shell (from pwa/)
    py/bundle.zip                                   ← sessionlog + pure core
    app.css                                         ← web_app.APP_CSS (font-embedded)
    img/*.png                                       ← helmet / logo / app-icon
    build.json                                      ← {version, hash, files} cache key

The Python bundle is exactly what web_app imports at runtime — the whole
`sessionlog` package plus the pygame-free `core` modules it needs and the two
vendored HTML viewers. A guardrail asserts none of the bundled `core` modules
import pygame (Pyodide has no pygame), and a post-build check imports the
bundle under stock CPython to prove it is complete and self-contained.

Run:  python3 build_pwa.py
"""
import ast
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent
SRC = ROOT / "src"
PWA = ROOT / "pwa"
DIST = PWA / "dist"

# The pygame-free core modules web_app pulls at runtime + the assets it reads
# from disk. sessionlog/ is bundled whole (pure stdlib by contract).
CORE_MODULES = [
    "__init__.py",
    "web_app.py",
    "webapp_pwa.py",
    "web_fonts.py",
    "profile_data.py",
    "summary_data.py",
    "insights.py",
    "config_store.py",
    # The wheel FFB crib sheet: pure stdlib, and its table travels as a bundled
    # asset (below) so the offline app renders the same sheet the Pi does.
    "wheel_settings.py",
    # Writes the driver's notes / exclude flag into a session CSV. Pure stdlib
    # + sessionlog, so it runs under Pyodide: the offline app edits its own
    # OPFS copy and pushes the file back to the Pi (PUT /<file>.csv).
    "session_notes.py",
]
CORE_ASSETS = ["session_viewer.html", "track_viewer.html",
               "wheel_rs50_xbox.json"]
# Only images web_app actually emits under /app/img/. The header uses the
# cropped, theme-aware wordmarks (logo-{dark,light}-header.png, ~50 KB each); the
# full 1536x1024 splash lockups (logo-dark/light.png, up to 2 MB) are not served
# by the web companion, so they are left out.
IMAGES = ["app-icon.png", "helmet.png", "helmet_visor.png", "helmet_trim.png",
          "logo-dark-header.png", "logo-light-header.png"]
SHELL_FILES = ["index.html", "app.js", "sw.js", "manifest.webmanifest"]


def _version() -> str:
    ns = {}
    exec((SRC / "version.py").read_text(), ns)
    return ns["__version__"]


def _assert_pygame_free(path: pathlib.Path):
    """Fail the build if a bundled module imports pygame — Pyodide has none."""
    tree = ast.parse(path.read_text(), str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for n in names:
            if n == "pygame" or n.startswith("pygame."):
                raise SystemExit(f"BUILD FAILED: {path.name} imports pygame")


def _stage_python(stage: pathlib.Path):
    """Copy sessionlog + the pure core modules + viewers into a staging tree."""
    # sessionlog package (whole)
    shutil.copytree(SRC / "sessionlog", stage / "sessionlog",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # core: only the pygame-free modules web_app needs. `core` has no
    # __init__.py on disk (implicit namespace package); synthesize an empty one
    # so `import core.web_app` is unambiguous inside the Pyodide FS.
    (stage / "core").mkdir()
    for name in CORE_MODULES:
        src = SRC / "core" / name
        if name == "__init__.py" and not src.exists():
            (stage / "core" / "__init__.py").write_text("")
            continue
        _assert_pygame_free(src)
        shutil.copy2(src, stage / "core" / name)
    for name in CORE_ASSETS:
        shutil.copy2(SRC / "core" / name, stage / "core" / name)
    # sessionlog modules must be pygame-free too (contract) — verify.
    for py in (stage / "sessionlog").glob("*.py"):
        _assert_pygame_free(py)


def _zip_dir(folder: pathlib.Path, zip_path: pathlib.Path):
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(folder).as_posix())


def _hash_files(paths) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def _verify_bundle(bundle_zip: pathlib.Path):
    """Import the bundle under stock CPython — proves it is complete and that
    the whole graph loads without pygame (a proxy for the Pyodide load)."""
    check = (
        "import sys, zipfile, tempfile, os\n"
        f"z = zipfile.ZipFile(r'{bundle_zip}')\n"
        "d = tempfile.mkdtemp(); z.extractall(d); sys.path.insert(0, d)\n"
        "import core.web_app as w\n"
        "assert 'pygame' not in sys.modules, 'pygame loaded!'\n"
        "assert w.APP_CSS and w.APP_MANIFEST\n"
        "print('bundle imports OK, pygame-free')\n"
    )
    r = subprocess.run([sys.executable, "-c", check],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("BUILD FAILED: bundle verify\n" + r.stderr)
    print("  " + r.stdout.strip())


def main():
    version = _version()
    print(f"Building web-companion PWA bundle v{version}")

    # web_app is pygame-free, so the build can import it for CSS/manifest.
    sys.path.insert(0, str(SRC))
    from core import web_app

    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    (DIST / "py").mkdir()
    (DIST / "img").mkdir()

    # 1. Python bundle → py/bundle.zip
    stage = DIST / "_stage"
    _stage_python(stage)
    bundle = DIST / "py" / "bundle.zip"
    _zip_dir(stage, bundle)
    shutil.rmtree(stage)
    print(f"  py/bundle.zip ({bundle.stat().st_size:,} bytes)")
    _verify_bundle(bundle)

    # 2. static CSS (font-embedded, self-contained)
    (DIST / "app.css").write_text(web_app.APP_CSS, encoding="utf-8")

    # 3. images
    for name in IMAGES:
        shutil.copy2(SRC / "dashboard" / "images" / name, DIST / "img" / name)

    # 3b. self-hosted Pyodide runtime (tools/vendor_pyodide.py). Copied verbatim;
    # served by the Pi and runtime-cached by the SW (too big to block install).
    vendor = PWA / "vendor" / "pyodide"
    if vendor.is_dir():
        shutil.copytree(vendor, DIST / "pyodide")
        ver = (vendor / "VERSION").read_text().strip() if (vendor / "VERSION").exists() else "?"
        print(f"  pyodide/ ({ver}, {sum(f.stat().st_size for f in vendor.rglob('*') if f.is_file()):,} bytes)")
    else:
        print("  NOTE: pwa/vendor/pyodide missing — run tools/vendor_pyodide.py")

    # NOTE: the CA cert is deliberately NOT bundled here. It used to ship as
    # pwa/dist/cert.pem (a standing public download); it now lives only behind
    # the Pi's gated /setup wizard (one-time token, active only while the pairing
    # QR is shown). See core.log_server._serve_setup.

    # 4. shell files (authored in pwa/) — copied if present
    missing = []
    for name in SHELL_FILES:
        src = PWA / name
        if src.exists():
            shutil.copy2(src, DIST / name)
        else:
            missing.append(name)
    if missing:
        print(f"  NOTE: shell files not found (author in pwa/): {missing}")

    # 5. cache-bust manifest — hash over the SW-precached essentials plus the
    # pyodide version stamp (a Pyodide bump must bust the cache too, even though
    # its big files are runtime-cached rather than precached). sw.js is excluded
    # from the hash inputs because we stamp the hash INTO it next.
    hash_inputs = ([bundle, DIST / "app.css"]
                   + [DIST / "img" / n for n in IMAGES]
                   + [DIST / n for n in ("index.html", "app.js",
                                         "manifest.webmanifest") if (DIST / n).exists()])
    if (DIST / "pyodide" / "VERSION").exists():
        hash_inputs.append(DIST / "pyodide" / "VERSION")
    build_hash = _hash_files(hash_inputs)

    # Stamp the hash into sw.js so its BYTES change every build — iOS only runs a
    # new service worker (⇒ picks up the rebuild) when sw.js differs. Without
    # this, an unchanged sw.js would keep serving the old cached app.
    sw = DIST / "sw.js"
    if sw.exists():
        sw.write_text(f"// build: {build_hash}\n" + sw.read_text(), encoding="utf-8")

    files = sorted(str(p.relative_to(DIST)) for p in DIST.rglob("*")
                   if p.is_file() and p.name != "build.json")
    (DIST / "build.json").write_text(json.dumps(
        {"version": version, "hash": build_hash, "files": files}, indent=2))
    print(f"  build.json  hash={build_hash}  ({len(files)} files)")
    print(f"Done → {DIST}")


if __name__ == "__main__":
    main()
