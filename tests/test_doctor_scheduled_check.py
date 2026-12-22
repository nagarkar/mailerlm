"""Scheduled reply diagnostics without invoking the system's launch agents."""

import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mailerlm import api


@pytest.mark.parametrize(
    "stdout,error,loaded",
    [
        ("123\t0\tcom.nagarkar.mailerlm.replies\n", None, True),
        ("123\t0\tcom.nagarkar.mailerlm.serve\n", None, False),
        ("", OSError("unavailable"), False),
        ("", subprocess.TimeoutExpired(["launchctl", "list"], 5), False),
    ],
    ids=["loaded", "absent", "os-error", "timeout"],
)
def test_scheduled_reply_check_preserves_diagnostics(monkeypatch, stdout, error, loaded):
    run = Mock(return_value=SimpleNamespace(stdout=stdout), side_effect=error)
    monkeypatch.setattr(subprocess, "run", run)

    check = api._scheduled_reply_check()

    run.assert_called_once_with(["launchctl", "list"], capture_output=True, text=True, timeout=5)
    assert check == {
        "name": "scheduled reply check",
        "state": "ok" if loaded else "missing",
        "detail": "the launch agent is loaded"
        if loaded
        else "no launch agent runs the reply check",
        "fix": ""
        if loaded
        else "Install it: see the header of scripts/com.nagarkar.mailerlm.replies.plist",
        "required": False,
    }
