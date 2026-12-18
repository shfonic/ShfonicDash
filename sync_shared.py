"""
Sync shared files into the apps that vendor copies of them.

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

**ShfonicDashRim** (the steering-wheel rim display firmware) vendors
`docs/rim-protocol.md` alone. It is a C++/PlatformIO repo that shares no
Python with this one, but both ends have to agree on a byte layout, and a
wire format that drifts fails in the most expensive way available: silently,
with plausible-looking numbers on a display in a moving car. Same reasoning
as the capture app's copy of the session-log spec.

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


RIM = os.environ.get(
    'SHFONIC_RIM_DIR',
    os.path.join(os.path.dirname(HERE), 'ShfonicDashRim'))

# (canonical path relative to this repo, path relative to the rim repo).
RIM_FILES = (
    (os.path.join('docs', 'rim-protocol.md'),
     os.path.join('docs', 'rim-protocol.md')),
)


def _sha256(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


# Every vendor, as (label, destination root, files). One loop over this
# rather than a function per app: the third copy of the same ten lines is
# where the two would start behaving differently.
VENDORS = (
    ('capture', CAPTURE, CAPTURE_FILES),
    ('rim', RIM, RIM_FILES),
)


def _capture_diff():
    """Drift in every vendored file, across every vendor.

    A vendor that isn't checked out on this machine is skipped — its own
    suite skips the same way — so a missing folder is silence, not a failure.
    """
    problems = []
    for label, root, files in VENDORS:
        if not os.path.isdir(root):
            continue
        for canonical, rel in files:
            dst = os.path.join(root, rel)
            if not os.path.exists(dst):
                problems.append((f'{label}:{rel}', 'missing'))
            elif _sha256(dst) != _sha256(os.path.join(HERE, canonical)):
                problems.append((f'{label}:{rel}', 'differs'))
    return problems


def sync():
    """Copy every vendored file out. Vendors not on this machine are skipped."""
    for label, root, files in VENDORS:
        if not os.path.isdir(root):
            print(f'  ({label} not found at {root} — skipped)')
            continue
        print(f'syncing into {root}')
        for canonical, rel in files:
            dst = os.path.join(root, rel)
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
