"""Every web_app form must be handled by the offline PWA's submit interceptor.

The two renderers share one HTML engine but not one transport. On the Pi a
`<form method=post>` posts to `core.log_server`, which is cookie-authed. In the
PWA the *same* HTML is rendered locally by Pyodide from OPFS — there is no
server behind the page, so an unintercepted form does a real network POST to
the Pi carrying no session cookie and comes back `{"error":"forbidden"}`.

That is not something either side can notice on its own: the page renders, the
button looks live, and the failure only appears on the device. So the check is
mechanical — pull every form action out of the renderer and assert the offline
app has a branch for it (v0.113.0, after the driver-notes form shipped without
one).
"""
import os
import re

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WEB_APP = os.path.join(_ROOT, "src", "core", "web_app.py")
_APP_JS = os.path.join(_ROOT, "pwa", "app.js")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _form_actions():
    """Distinct `/app/...` form actions in the renderer, f-string slots and all."""
    return sorted(set(re.findall(r'action="(/app[^"]*)"', _read(_WEB_APP))))


def _endpoint(action):
    """The action's last literal segment — `notes`, `favourite`, `save`.

    Path parameters are f-string slots (`{_esc(fn)}`), so the trailing literal
    is what identifies the endpoint on both sides.
    """
    return action.rstrip("/").rsplit("/", 1)[-1]


def test_renderer_actually_has_forms():
    """Guards the guard: a regex that silently matches nothing proves nothing."""
    assert _form_actions(), "no form actions found — has the markup changed?"


@pytest.mark.parametrize("action", _form_actions())
def test_every_form_is_intercepted_by_the_pwa(action):
    endpoint = _endpoint(action)
    app_js = _read(_APP_JS)
    assert f"/{endpoint}" in app_js, (
        f'web_app renders a form posting to "{action}", but pwa/app.js never '
        f'mentions "/{endpoint}". In the offline app that form will POST to the '
        f"Pi without a cookie and fail with 403 forbidden — add a branch to the "
        f"submit listener that handles it locally."
    )


def test_submit_listener_prevents_default_for_known_forms():
    """Each branch must call preventDefault, or the browser posts anyway."""
    app_js = _read(_APP_JS)
    listener = app_js[app_js.index('document.addEventListener("submit"'):]
    listener = listener[:listener.index("\n});")]
    assert listener.count("preventDefault") >= len(_form_actions())
