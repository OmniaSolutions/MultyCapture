"""A notification is drawn on the screen we are photographing.

"Recording started" was posted after Recorder.start() had already gone live,
with a four-second life. Measured on a real session: it is in shots 1, 2 and 3
of 14 — the first 3.8 seconds — sitting over the user's work in the top-right
corner of every early screenshot, camera icon and all.

So the popup is not merely moved or shortened. Nothing pops while a recording
is live, and the message that announces the countdown is given a life shorter
than the countdown, so it is gone before the first shot is taken.
"""

from __future__ import annotations

import pytest

from multycapture.gui import notify


@pytest.fixture
def sent(tray, monkeypatch):
    """Everything that would have reached the notification service."""
    posted: list[tuple[str, str, int]] = []
    monkeypatch.setattr(notify.sys, "platform", "linux")
    monkeypatch.setattr(
        notify, "send",
        lambda title, msg, timeout_ms=notify.DEFAULT_TIMEOUT_MS: (
            posted.append((title, msg, timeout_ms)) or True
        ),
    )
    return posted


def test_nothing_pops_while_a_recording_is_live(tray, sent):
    tray._recording = True
    tray._notify("Recording stopped", "14 events saved")
    assert sent == []


def test_the_words_still_reach_the_tooltip(tray, sent):
    """Suppressed, not lost: the tooltip is not on the screen being captured."""
    tray._recording = True
    tray._notify("Something", "happened")
    assert tray.tray.toolTip() == "Something — happened"


def test_popups_work_again_once_the_recording_ends(tray, sent):
    tray._recording = False
    tray._notify("Document ready", "/tmp/x.docx")
    assert [(t, m) for t, m, _ in sent] == [("Document ready", "/tmp/x.docx")]


def test_the_countdown_message_expires_before_capture_begins(tray, sent):
    """Otherwise it is still on screen when the first screenshot is taken."""
    tray.start_delay = 5
    tray.start_recording()
    tray._countdown.stop()               # do not actually start recording

    assert len(sent) == 1
    _, _, timeout_ms = sent[0]
    assert timeout_ms < tray.start_delay * 1000, (
        "the countdown popup outlives the countdown and lands in shot 1"
    )


def test_a_short_delay_gets_a_correspondingly_short_message(tray, sent):
    """A 2s delay with the old fixed 4s life put the popup in the recording."""
    tray.start_delay = 2
    tray.start_recording()
    tray._countdown.stop()

    assert sent[0][2] <= 2000


def test_the_countdown_message_names_the_stop_hotkey(tray, sent):
    """So stopping needs neither the menu nor another popup."""
    tray.start_delay = 5
    tray.start_recording()
    tray._countdown.stop()

    assert "Ctrl+Alt+Q" in sent[0][1]


def test_going_live_announces_nothing(tray, sent, monkeypatch):
    """_begin() posted "Recording started" — the popup that was in the shots."""
    class _Recorder:
        def __init__(self, *a, **k): pass
        def start(self): return None
        is_running = True

    monkeypatch.setattr("multycapture.gui.tray.Recorder", _Recorder)
    tray._begin()

    assert sent == []
    assert tray._recording
    assert tray.tray.toolTip() == "MultyCapture — recording"


def test_a_failure_to_start_is_still_announced(tray, sent, monkeypatch):
    """The suppression must not swallow the one message that matters."""
    class _Recorder:
        def __init__(self, *a, **k): pass
        def start(self): raise RuntimeError("no X11 display")

    monkeypatch.setattr("multycapture.gui.tray.Recorder", _Recorder)
    tray._begin()

    assert [t for t, _, _ in sent] == ["MultyCapture — could not start"]
    assert not tray._recording
