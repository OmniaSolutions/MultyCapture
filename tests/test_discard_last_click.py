"""The click that operates MultyCapture is taken back off the disk.

The tray icon lives in the panel, and clicking a panel does not change the
active window — so the click that stops a recording is attributed to whatever
the user was working in and looks exactly like their own. Measured on a real
session: event 14 of 14, "click, Terminal", was the click on the tray icon that
ended the recording.

Nothing in the recorder can know that at the time. The tray knows a moment
later, once Qt delivers the activation, and by then the event and its
screenshot are already written. So it asks for them back.
"""

from __future__ import annotations

import datetime
import json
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

APP = WindowInfo("Orders", "app", 4321, Rect(0, 0, 800, 600))


class _Backend:
    def get_active_window(self):
        return APP

    def get_cursor_pos(self):
        return Point(10, 20)


class _Grabber:
    def grab(self, region):
        return Image.new("RGB", (40, 30), (200, 200, 200))


class _Char:
    def __init__(self, char: str):
        self.char = char


@pytest.fixture
def recorder(tmp_path):
    rec = Recorder(
        root=str(tmp_path / "captures"),
        config=CaptureConfig(
            shot_scope=ShotScope.MONITOR, keyboard_mode=KeyboardMode.CONSOLIDATE
        ),
        backend=_Backend(),
        grabber=_Grabber(),
    )
    session = Session(
        id="session_20260824_100000",
        created_at=datetime.datetime.now().isoformat(),
        os="test", app_version="test",
        capture_config=rec.config,
    )
    rec._writer = SessionWriter(session, rec.root).open()
    rec._start_mono = time.monotonic()
    yield rec
    rec._writer.close()


def _click(rec, x=10, y=20):
    rec._on_click(x, y, mouse.Button.left, True)


def _events(rec):
    rec._writer.flush()             # lines are written on the writer thread
    return list(SessionReader(str(rec._writer.dir)).events())


# --------------------------------------------------------------------------- #
# the recorder's decision
# --------------------------------------------------------------------------- #

def test_the_last_click_can_be_taken_back(recorder):
    _click(recorder)
    _click(recorder)
    assert recorder.discard_last_click() is True
    assert [e.seq for e in _events(recorder)] == [1]


def test_its_screenshot_goes_with_it(recorder):
    _click(recorder)
    shot = recorder._writer.dir / _events(recorder)[0].screenshot
    assert shot.exists()

    recorder.discard_last_click()
    assert not shot.exists()


def test_the_sequence_number_is_released(recorder):
    """Numbers name the screenshot files; a gap reads as a missing file."""
    _click(recorder)
    _click(recorder)
    recorder.discard_last_click()
    _click(recorder)

    events = _events(recorder)
    assert [e.seq for e in events] == [1, 2]
    for e in events:
        assert (recorder._writer.dir / e.screenshot).exists()


def test_the_file_is_left_valid_json_lines(recorder):
    """Truncation must land on a line boundary, not inside one."""
    _click(recorder)
    _click(recorder)
    recorder.discard_last_click()

    text = (recorder._writer.dir / "events.jsonl").read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert [json.loads(line)["seq"] for line in text.splitlines()] == [1]


def test_a_keystroke_is_not_mistaken_for_the_tray_click(recorder):
    """If the last thing was typing, the tray click was never recorded."""
    recorder._on_press(keyboard.Key.enter)
    assert recorder.discard_last_click() is False
    assert len(_events(recorder)) == 1


def test_an_old_click_is_left_alone(recorder):
    """The user's own last action must not be what disappears."""
    _click(recorder)
    recorder._start_mono -= 10          # that click is now 10s in the past
    assert recorder.discard_last_click(max_age_s=3.0) is False
    assert len(_events(recorder)) == 1


def test_nothing_recorded_yet_is_not_an_error(recorder):
    assert recorder.discard_last_click() is False


def test_only_the_most_recent_event_can_go(recorder):
    """Twice in a row must not eat the event before it."""
    _click(recorder)
    _click(recorder)
    assert recorder.discard_last_click() is True
    assert recorder.discard_last_click() is False
    assert [e.seq for e in _events(recorder)] == [1]


def test_a_recorder_being_stopped_keeps_what_it_has(recorder):
    _click(recorder)
    recorder._stopping = True
    assert recorder.discard_last_click() is False


# --------------------------------------------------------------------------- #
# the writer's mechanics
# --------------------------------------------------------------------------- #

def test_a_writer_reopened_over_existing_events_truncates_only_its_own(tmp_path):
    """The byte count starts from the file's size, not from zero."""
    session = Session(
        id="session_20260824_110000",
        created_at=datetime.datetime.now().isoformat(),
        os="test", app_version="test",
    )
    writer = SessionWriter(session, tmp_path).open()
    seq = writer.next_seq()
    writer.save_shot(Image.new("RGB", (4, 4)), seq)
    from multycapture.model import ClickDetail, MouseAction, MouseButton
    first = _event(seq)
    writer.append_event(first)
    writer.close()

    again = SessionWriter(session, tmp_path).open()
    again._seq = 1
    second = _event(again.next_seq())
    again.append_event(second)
    assert again.discard_last_event() is not None
    again.close()

    lines = (again.dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["seq"] for line in lines] == [1]


def _event(seq: int):
    from multycapture.model import ClickDetail, Event, MouseAction, MouseButton
    return Event(
        seq=seq, t=float(seq), ts=datetime.datetime.now().isoformat(),
        type=EventType.CLICK, screenshot=f"shots/{seq:06d}.png",
        mouse=Point(1, 2), monitor=0, window=APP, mouse_rel=None,
        detail=ClickDetail(MouseButton.LEFT, MouseAction.DOWN),
    )
