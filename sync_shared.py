"""
Sync the shared sessionlog library into the ShfonicDashCapture app.

The canonical code lives in src/sessionlog/ in this repo. ShfonicDashCapture
carries a vendored copy because Pythonista has no pip and its only sync
channel is iCloud:

    python3 sync_shared.py            # copy the vendored files over
    python3 sync_shared.py --check    # report drift, copy nothing (exit 1)

It deliberately does NOT take the whole package — it vendors
`sessionlog/debrief.py` alone (flattened to `debrief.py`, since it has to ask
the Dash's questions with the Dash's ids) plus `docs/session-log-format.md` as
the spec its tests read. It has its own drift test, but that only runs when
someone runs *that* app's suite, so a change made here can sit unnoticed;
CAPTURE_FILES puts both under --check so the drift surfaces from this repo.

The vendored copy is never edited by hand — change it here, re-sync, and
commit each repo.

**ShfonicDashCompanion (the Pythonista companion) was retired on 2026-08-24**
and this script no longer writes to it; the Pi-served web companion and the
offline PWA replaced it, and they render from `src/core/web_app.py` directly
rather than from a vendored package. `git log` has the sync code if it ever
needs reviving. The **ShfonicDash public mirror** is a different mechanism
again (a straight copy of `src/`, run only when the maintainer asks) and was
never handled here.
"""

import argparse
import hashlib
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

_PYTHONISTA = ('~/Library/Mobile Documents/iCloud~com~omz-software~Pythonista3/'
               'Documents/')

CAPTURE = os.environ.get(
    'SHFONIC_CAPTURE_DIR',
    os.path.expanduser(_PYTHONISTA + 'ShfonicDashCapture'))

# (canonical path relative to this repo, path relative to the capture app).
# Only these two — the capture app takes one module, not the package, and
# reads the format spec in its tests. See the module docstring.
CAPTURE_FILES = (
    (os.path.join('src', 'sessionlog', 'debrief.py'), 'debrief.py'),
    (os.path.join('docs', 'session-log-format.md'),
     os.path.join('tests', 'session-log-format.md')),
)


def _sha256(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def _capture_diff():
    """Drift in the capture app's two vendored files.

    Absent when that app isn't checked out on this machine — its own suite
    skips the same way — so a missing folder is silence, not a failure.
    """
    if not os.path.isdir(CAPTURE):
        return []
    problems = []
    for canonical, rel in CAPTURE_FILES:
        dst = os.path.join(CAPTURE, rel)
        if not os.path.exists(dst):
            problems.append((f'capture:{rel}', 'missing'))
        elif _sha256(dst) != _sha256(os.path.join(HERE, canonical)):
            problems.append((f'capture:{rel}', 'differs'))
    return problems


def sync():
    """The capture app's two files. Skipped when it isn't on this machine."""
    if not os.path.isdir(CAPTURE):
        print(f'  (capture app not found at {CAPTURE} — skipped)')
        return
    print(f'syncing into {CAPTURE}')
    for canonical, rel in CAPTURE_FILES:
        dst = os.path.join(CAPTURE, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(HERE, canonical), dst)
        print(f'  {rel}')


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument('--check', action='store_true',
                    help='report drift between canonical and vendored copies '
                         'without writing anything (exit 1 on drift)')
    args = ap.parse_args()

    if args.check:
        problems = _capture_diff()
        if not problems:
            print('vendored copy is in sync')
            return
        for rel, state in problems:
            print(f'  {rel}: {state}')
        sys.exit(1)

    sync()
    print('done — run the capture app\'s test suite to confirm '
          '(cd to the app folder; python3 -m pytest)')


if __name__ == '__main__':
    main()
