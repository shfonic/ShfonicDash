"""No widget may draw a chamfered outline and a rounded rect on the same rect.

This mistake was made three times while converting the screens — the settings
buttons, the pre-session focus chip and the history filter chips — because
adding the new shape without deleting the old border draw leaves both, and the
result still looks deliberate at a glance. Each instance was found by eye, once
by the user, so it is worth a test rather than more care.

The check joins wrapped calls into single statements first: the first version
of it scanned line by line and missed the history chips precisely because the
`draw_chamfered` call spanned two lines, pushing `border_radius` out of the
window.
"""
import os
import re

_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    'src')


def _statements(text: str):
    """(line number, statement) with wrapped calls joined, by paren depth."""
    out, buf, depth, start = [], '', 0, 0
    for n, line in enumerate(text.split('\n'), 1):
        stripped = line.strip()
        if not buf:
            start = n
        buf = f'{buf} {stripped}' if buf else stripped
        depth += line.count('(') - line.count(')')
        if depth <= 0:
            if buf:
                out.append((start, buf))
            buf, depth = '', 0
    return out


def _offenders():
    found = []
    for root, _, files in os.walk(_SRC):
        for fn in sorted(files):
            if not fn.endswith('.py'):
                continue
            path = os.path.join(root, fn)
            stmts = _statements(open(path).read())
            for i, (line_no, stmt) in enumerate(stmts):
                m = re.search(r'draw_chamfered\(\s*\w+,\s*([\w.\[\]"\']+)', stmt)
                if not m:
                    continue
                target = m.group(1)
                # Look at the next few statements for a rounded draw on the
                # same rect, stopping at the next chamfer.
                for line2, nxt in stmts[i + 1:i + 6]:
                    if 'draw_chamfered' in nxt:
                        break
                    if 'border_radius' not in nxt:
                        continue
                    if re.search(rf'draw\.rect\([^,]+,[^,]+,\s*{re.escape(target)}\s*,', nxt):
                        rel = os.path.relpath(path, _SRC)
                        found.append(f'{rel}:{line2} — {target}')
    return found


def test_no_widget_draws_two_shapes_on_one_rect():
    offenders = _offenders()
    assert not offenders, (
        "chamfered outline and rounded rect drawn on the same rect — delete "
        "the old border draw and pass the state colour/width to "
        "draw_chamfered instead:\n  " + "\n  ".join(offenders))


def test_the_check_can_see_through_a_wrapped_call():
    """Guards the detector itself: the bug it exists to catch was originally
    missed because the call wrapped across lines."""
    sample = (
        "DS.draw_chamfered(s, rect, DS.BORDER,\n"
        "                  (0, 18, 0, 18), glass=True)\n"
        "pygame.draw.rect(s, c, rect, width=1,\n"
        "                 border_radius=14)\n"
    )
    stmts = _statements(sample)
    assert len(stmts) == 2
    assert 'border_radius' in stmts[1][1]
    assert 'glass=True' in stmts[0][1]
