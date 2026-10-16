"""MultyCapture must not record itself.

Two ways the tool got into its own documents. Its settings dialogs are the
active window while they are in use, so a click in one became a step — and a
key typed into the AI-credentials dialog was photographed along with it. And
stopping a recording from the tray put "Stop recording" in the procedure, with
a screenshot of our own menu covering the user's work.

The two need different answers. A dialog is a window and carries our pid. A
menu is a popup: under X11 it need not become the active window at all, so the
pid test cannot see it and the tray has to say so itself.
"""

from __future__ import annotations

import datetime
import os
import time

import pytest
from PIL import Image
from pynput import keyboard, mouse

from multycapture.capture import SessionReader
from multycapture.capture.recorder import Recorder
from multycapture.capture.session_writer import SessionWriter
from multycapture.model import (
    CaptureConfig, EventType, KeyboardMode, Point, Rect, Session, ShotScope,
    WindowInfo,
)

OTHER_APP = WindowInfo("Orders", "app", 4321, Rect(0, 0, 800, 600))
OWN_WINDOW = WindowInfo("MultyCapture — settings", "MultyCapture", os.getpid(),
                        Rect(100, 100, 400, 300))


class _Backend:
    """A backend whose active window the test can change mid-recording."""

    def __init__(self):
        self.window = OTHER_APP

    def get_active_window(self):
        return self.window

    def get_cursor_pos(self):
        return Point(10, 20)


class _Grabber:
    def __init__(self):
        self.grabs = 0

    def grab(self, region):
        self.grabs += 1
        return Image.new("RGB", (40, 30), (200, 200, 200))


class _Char:
    def __init__(self, char: str):
        self.char = char


@pytest.fixture
def recorder(tmp_path):
    """A recorder wired to fakes. Not started: start() installs global hooks."""
    rec = Recorder(
        root=str(tmp_path / "captures"),
        config=CaptureConfig(
            shot_scope=ShotScope.MONITOR, keyboard_mode=KeyboardMode.CONSOLIDATE
        ),
        backend=_Backend(),
        grabber=_Grabber(),
    )
    session = Session(
        id="session_20260824_090000",
        created_at=datetime.datetime.now().isoformat(),
        os="test", app_version="test",
        capture_config=rec.config,
    )
    rec._writer = SessionWriter(session, rec.root).open()
    rec._start_mono = time.monotonic()
    yield rec
    rec._writer.close()


def _events(rec):
    rec._flush_pending()
    rec._writer.flush()             # lines are written on the writer thread
    return list(SessionReader(str(rec._writer.dir)).events())


def _click(rec, x=10, y=20):
    rec._on_click(x, y, mouse.Button.left, True)


# --------------------------------------------------------------------------- #
# our own windows, found by pid
# --------------------------------------------------------------------------- #

def test_a_click_in_our_own_window_is_not_recorded(recorder):
    recorder.backend.window = OWN_WINDOW
    _click(recorder)
    assert _events(recorder) == []


def test_a_click_in_someone_elses_window_still_is(recorder):
    _click(recorder)
    assert [e.type for e in _events(recorder)] == [EventType.CLICK]


def test_our_own_window_is_never_photographed(recorder):
    """The screenshot must not be taken and then discarded.

    An API key typed into the AI-credentials dialog would be in that file.
    """
    recorder.backend.window = OWN_WINDOW
    _click(recorder)
    recorder._on_press(keyboard.Key.enter)
    assert recorder.grabber.grabs == 0


def test_a_key_typed_into_our_own_window_is_not_recorded(recorder):
    recorder.backend.window = OWN_WINDOW
    recorder._on_press(keyboard.Key.enter)
    assert _events(recorder) == []


def test_a_dropped_event_burns_no_sequence_number(recorder):
    """Sequence numbers name screenshot files; a gap is a missing file."""
    _click(recorder)
    recorder.backend.window = OWN_WINDOW
    _click(recorder)
    recorder.backend.window = OTHER_APP
    _click(recorder)

    assert [e.seq for e in _events(recorder)] == [1, 2]


def test_an_unknown_active_window_is_not_assumed_to_be_ours(recorder):
    """get_active_window returns None often — an empty desktop, a failed call."""
    recorder.backend.window = None
    _click(recorder)
    assert [e.type for e in _events(recorder)] == [EventType.CLICK]


# --------------------------------------------------------------------------- #
# the tray menu, which pid cannot see
# --------------------------------------------------------------------------- #

def test_suspended_input_is_dropped(recorder):
    recorder.suspend()
    _click(recorder)
    recorder._on_scroll(10, 20, 0, -2)
    recorder._on_press(_Char("x"))
    assert _events(recorder) == []


def test_resuming_records_again(recorder):
    recorder.suspend()
    _click(recorder)
    recorder.resume()
    _click(recorder)
    assert [e.type for e in _events(recorder)] == [EventType.CLICK]


def test_typing_before_the_menu_opened_is_kept(recorder):
    """Flushed at suspend, while the user's application is still the active one.

    Held instead, it would be emitted when the menu closes and attributed to
    whatever window was active by then.
    """
    for char in "hello":
        recorder._on_press(_Char(char))
    recorder.suspend()

    recorder._writer.flush()
    events = list(SessionReader(str(recorder._writer.dir)).events())
    assert [e.type for e in events] == [EventType.TYPE]
    assert events[0].detail.text == "hello"
    assert events[0].window.title == "Orders"


def test_modifiers_held_across_a_suspension_stay_tracked(recorder):
    """Ctrl down, menu opens and closes, S pressed: still ctrl+s, not s."""
    recorder._on_press(keyboard.Key.ctrl)
    recorder.suspend()
    recorder.resume()
    recorder._on_press(_Char("s"))

    assert _events(recorder)[0].detail.combo == "ctrl+s"


def test_suspend_is_idempotent_and_does_not_lose_the_buffer(recorder):
    recorder._on_press(_Char("a"))
    recorder.suspend()
    recorder.suspend()
    recorder.resume()

    events = _events(recorder)
    assert [e.detail.text for e in events if e.type == EventType.TYPE] == ["a"]


def test_a_recorder_starts_unsuspended(recorder):
    assert not recorder.is_suspended
