"""Screenshots are saved off the input hook, and nothing is lost on the way.

On Windows pynput runs the recorder's callbacks inside the low-level hook, and
Windows silently removes a hook that takes longer than a second. Measured on a
VM, a click spent 300-500 ms there, two thirds of it saving the PNG. The hook
now grabs the screen and hands the rest to the session writer's thread; these
tests hold that thread to what the synchronous writer guaranteed: every event
written, in order, with its screenshot or an honest null, and the tray's
take-back still exact.
"""

from __future__ import annotations

import datetime
import threading
import time

from PIL import Image
from pynput import mouse

from multycapture.capture import SessionReader
from multycapture.capture.recorder import Recorder
from multycapture.capture.session_writer import SessionWriter
from multycapture.model import (
    AncestorInfo, CaptureConfig, CaptureMode, ElementInfo, EventType, Point,
    Rect, Session, WindowInfo,
)

APP = WindowInfo("Orders", "app", 4321, Rect(0, 0, 800, 600))


class _Backend:
    def __init__(self, element=None):
        self.element = element

    def get_active_window(self):
        return APP

    def get_cursor_pos(self):
        return Point(10, 20)

    def prepare_element_lookup(self):
        pass

    def element_at(self, x, y):
        return self.element


class _Grabber:
    def grab(self, region):
        return Image.new("RGB", (40, 30), (200, 200, 200))


class _SlowWriter(SessionWriter):
    """Saves like the real one, after ``delays`` seconds — one per shot, in turn."""

    def __init__(self, *args, delays=(), fail=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.delays = list(delays)
        self.fail = fail
        self.saving = threading.Event()

    def save_shot(self, image, seq):
        self.saving.set()
        if self.delays:
            time.sleep(self.delays.pop(0))
        if self.fail:
            raise OSError("disk full")
        return super().save_shot(image, seq)


def _recorder(tmp_path, backend=None, mode=CaptureMode.DOCUMENTATION, **writer_kwargs):
    rec = Recorder(
        root=str(tmp_path / "captures"),
        config=CaptureConfig(mode=mode),
        backend=backend or _Backend(),
        grabber=_Grabber(),
    )
    session = Session(
        id="session_20261015_120000",
        created_at=datetime.datetime.now().isoformat(),
        os="test", app_version="test", capture_config=rec.config,
    )
    rec._writer = _SlowWriter(session, rec.root, **writer_kwargs).open()
    rec._start_mono = time.monotonic()
    return rec


def _click(rec, x=10, y=20):
    rec._on_click(x, y, mouse.Button.left, True)


def _events(rec):
    rec._writer.close()
    return list(SessionReader(str(rec._writer.dir)).events())


def test_a_slow_save_does_not_hold_the_click(tmp_path):
    rec = _recorder(tmp_path, delays=[0.5])
    start = time.perf_counter()
    _click(rec)
    held = time.perf_counter() - start
    assert held < 0.2, f"the click handler waited {held:.2f} s for the save"
    [event] = _events(rec)
    assert event.screenshot == "shots/000001.png"
    assert (rec._writer.dir / event.screenshot).exists()


def test_events_are_written_in_the_order_they_happened(tmp_path):
    """The first save is the slowest; it must still be the first line."""
    rec = _recorder(tmp_path, delays=[0.3, 0.0, 0.1])
    for x in (1, 2, 3):
        _click(rec, x=x)
    assert [(e.seq, e.mouse.x) for e in _events(rec)] == [(1, 1), (2, 2), (3, 3)]


def test_a_failed_save_still_records_the_event_without_a_screenshot(tmp_path):
    rec = _recorder(tmp_path, fail=True)
    _click(rec)
    [event] = _events(rec)
    assert event.type == EventType.CLICK
    assert event.screenshot is None


def test_the_tray_click_can_be_taken_back_while_its_save_is_still_running(tmp_path):
    """The tray asks for the click back a moment after it: often mid-save."""
    rec = _recorder(tmp_path, delays=[0.0, 0.5])
    _click(rec, x=1)
    _click(rec, x=2)
    assert rec._writer.saving.wait(1.0)
    assert rec.discard_last_click() is True
    events = _events(rec)
    assert [e.mouse.x for e in events] == [1]
    assert not (rec._writer.dir / "shots" / "000002.png").exists()


def test_a_cut_short_walk_is_finished_off_the_hook_before_the_line_is_written(tmp_path):
    ran_on = []

    def resume():
        ran_on.append(threading.current_thread().name)
        element.ancestors = element.ancestors + [AncestorInfo("Inventor", "", "Window", "")]
        element.ancestors_complete = True
        element.resume_walk = None

    element = ElementInfo(
        source="uia", name="Semplifica", automation_id="", control_type="Button",
        class_name="", framework="", pid=1, rect=None,
        ancestors=[AncestorInfo("Ribbon", "", "Pane", "")], ancestors_complete=False,
    )
    element.resume_walk = resume
    rec = _recorder(tmp_path, backend=_Backend(element), mode=CaptureMode.TEST)
    _click(rec)
    [event] = _events(rec)
    assert ran_on == ["multycapture-writer"]
    assert [a.name for a in event.element.ancestors] == ["Ribbon", "Inventor"]
    assert event.element.ancestors_complete


def test_a_failing_resume_still_writes_the_event_as_it_was(tmp_path):
    def resume():
        raise RuntimeError("provider gone")

    element = ElementInfo(
        source="uia", name="OK", automation_id="", control_type="Button",
        class_name="", framework="", pid=1, rect=None, ancestors_complete=False,
    )
    element.resume_walk = resume
    rec = _recorder(tmp_path, backend=_Backend(element), mode=CaptureMode.TEST)
    _click(rec)
    [event] = _events(rec)
    assert event.element.name == "OK"
    assert event.element.ancestors_complete is False


def test_closing_waits_for_every_submitted_event(tmp_path):
    rec = _recorder(tmp_path, delays=[0.2, 0.2])
    _click(rec, x=1)
    _click(rec, x=2)
    assert len(_events(rec)) == 2


def test_closing_twice_is_harmless(tmp_path):
    rec = _recorder(tmp_path)
    _click(rec)
    rec._writer.close()
    rec._writer.close()
    assert len(list(SessionReader(str(rec._writer.dir)).events())) == 1
