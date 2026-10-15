"""Test recordings name the control a click landed on.

A documentation recording knows where a click landed and, at generation time,
reads the label there with OCR — noisy ("Fron; Plane"), and only as good as
the pixels. A test recording asks the platform's accessibility API instead,
at the moment of the click, and stores what it said beside the event.

The recorder half is tested everywhere with a fake backend. The Windows half
talks to real UI Automation, against a window this test creates, so it runs
only on Windows (the VM loop and CI's Windows job).
"""

from __future__ import annotations

import datetime
import os
import sys
import threading
import time

import pytest
from PIL import Image
from pynput import keyboard, mouse

from multycapture.capture import SessionReader
from multycapture.capture.recorder import Recorder
from multycapture.capture.session_writer import SessionWriter
from multycapture.model import (
    CaptureConfig, CaptureMode, ClickDetail, ElementInfo, Event, EventType,
    MouseAction, MouseButton, Point, Rect, Session, WindowInfo,
)

APP = WindowInfo("Orders", "app", 4321, Rect(0, 0, 800, 600))
SAVE = ElementInfo(
    source="uia", name="Save", automation_id="SaveButton", control_type="Button",
    class_name="Button", framework="Win32", pid=4321, rect=Rect(10, 10, 80, 24),
    runtime_id=[42, 7],
)


class _Backend:
    def __init__(self, element=SAVE, fail=False):
        self.element = element
        self.fail = fail
        self.calls: list[str] = []

    def get_active_window(self):
        return APP

    def prepare_element_lookup(self):
        self.calls.append("prepare")

    def element_at(self, x, y):
        self.calls.append(f"element_at({x},{y})")
        if self.fail:
            raise RuntimeError("provider gone")
        return self.element


class _Grabber:
    def __init__(self, calls):
        self.calls = calls

    def grab(self, region):
        self.calls.append("grab")
        return Image.new("RGB", (40, 30), (200, 200, 200))


def _recorder(tmp_path, mode: CaptureMode, backend) -> Recorder:
    """A recorder wired to fakes. Not started: start() installs global hooks."""
    rec = Recorder(
        root=str(tmp_path / "captures"),
        config=CaptureConfig(mode=mode),
        backend=backend,
        grabber=_Grabber(getattr(backend, "calls", [])),
    )
    session = Session(
        id="session_20261015_090000",
        created_at=datetime.datetime.now().isoformat(),
        os="test", app_version="test", capture_config=rec.config,
    )
    rec._writer = SessionWriter(session, rec.root).open()
    rec._start_mono = time.monotonic()
    return rec


def _events(rec):
    rec._flush_pending()
    rec._writer.close()
    return list(SessionReader(str(rec._writer.dir)).events())


def _click(rec, x=30, y=20):
    rec._on_click(x, y, mouse.Button.left, True)


# --------------------------------------------------------------------------- #
# the data survives the file
# --------------------------------------------------------------------------- #

def test_an_element_survives_the_round_trip_through_json():
    event = Event(
        seq=1, t=0.5, ts="2026-10-15T09:00:00", type=EventType.CLICK,
        screenshot=None, mouse=Point(30, 20), monitor=0, window=APP,
        mouse_rel=None, detail=ClickDetail(MouseButton.LEFT, MouseAction.DOWN),
        element=SAVE,
    )
    assert Event.from_dict(event.to_dict()).element == SAVE


def test_an_event_written_before_elements_existed_still_reads():
    """Schema 0.1 lines have no "element" key at all."""
    old = {
        "seq": 1, "t": 0.5, "ts": "2026-08-11T14:30:25", "type": "click",
        "screenshot": None, "mouse": {"x": 1, "y": 2}, "monitor": 0,
        "window": None, "mouse_rel": None,
        "detail": {"button": "left", "action": "down", "click_count": 1},
    }
    assert Event.from_dict(old).element is None


def test_a_session_written_before_modes_existed_is_a_documentation_one():
    assert CaptureConfig.from_dict({}).mode == CaptureMode.DOCUMENTATION
    assert CaptureConfig.from_dict({"mode": "test"}).mode == CaptureMode.TEST


# --------------------------------------------------------------------------- #
# the recorder
# --------------------------------------------------------------------------- #

def test_a_test_recording_stores_the_clicked_element(tmp_path):
    rec = _recorder(tmp_path, CaptureMode.TEST, _Backend())
    _click(rec, 30, 20)
    [event] = _events(rec)
    assert event.element == SAVE
    assert "element_at(30,20)" in rec.backend.calls


def test_a_documentation_recording_never_asks(tmp_path):
    """The lookup costs time inside the input hook; only a test recording pays it."""
    rec = _recorder(tmp_path, CaptureMode.DOCUMENTATION, _Backend())
    _click(rec)
    [event] = _events(rec)
    assert event.element is None
    assert not any(c.startswith("element_at") for c in rec.backend.calls)


def test_a_failed_lookup_still_records_the_click(tmp_path):
    rec = _recorder(tmp_path, CaptureMode.TEST, _Backend(fail=True))
    _click(rec)
    [event] = _events(rec)
    assert event.type == EventType.CLICK
    assert event.element is None


def test_the_element_is_read_before_anything_is_photographed(tmp_path):
    """Pending typing is flushed — with a screenshot — when a click arrives.

    The element has to be read first: it must be the control the user clicked,
    and every millisecond spent before it is a millisecond the application
    could use to react.
    """
    rec = _recorder(tmp_path, CaptureMode.TEST, _Backend())
    rec._on_press(keyboard.KeyCode.from_char("a"))     # pending typing
    _click(rec)
    first_lookup = rec.backend.calls.index("element_at(30,20)")
    first_grab = rec.backend.calls.index("grab")
    assert first_lookup < first_grab
    assert [e.type for e in _events(rec)] == [EventType.TYPE, EventType.CLICK]


def test_typing_and_keys_carry_no_element(tmp_path):
    """Only a click has a point that means "this control"."""
    rec = _recorder(tmp_path, CaptureMode.TEST, _Backend())
    rec._on_press(keyboard.Key.enter)
    [event] = _events(rec)
    assert event.type == EventType.KEY
    assert event.element is None


# --------------------------------------------------------------------------- #
# real UI Automation (Windows only)
# --------------------------------------------------------------------------- #

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="UI Automation is Windows-only")


PROBE_RECT = (200, 200, 240, 80)                        # x, y, w, h


def _center(rect):
    x, y, w, h = rect
    return x + w // 2, y + h // 2


def _require_on_top(hwnd, point):
    """Fail, plainly, unless the probe is what a click at ``point`` would hit.

    Otherwise the lookup answers about something else: on a locked guest it
    named the lock screen ("Backstop Window"), and a test about a hung window
    passed without ever reaching it.
    """
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    hit = user32.WindowFromPoint(wintypes.POINT(*point))
    if hit != hwnd:
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hit, title, 256)
        pytest.fail(
            f"the probe window is not under {point}: {title.value!r} is. "
            "The desktop must be visible (is the screen locked?)"
        )


class _ProbeButton:
    """A real Win32 button on its own thread, which pumps messages.

    UI Automation answers by asking the window's thread; a window on the test's
    own thread would deadlock the lookup, so it lives on another one.
    """

    TEXT = "MultyCapture probe"

    def __init__(self):
        self.rect = PROBE_RECT
        self.ready = threading.Event()
        self.thread_id = 0
        self.hwnd = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    @property
    def center(self):
        return _center(self.rect)

    def __enter__(self):
        self._thread.start()
        assert self.ready.wait(5.0), "probe window never appeared"
        _require_on_top(self.hwnd, self.center)
        return self

    def __exit__(self, *exc):
        import ctypes
        WM_QUIT = 0x0012
        ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
        self._thread.join(timeout=10.0)

    def _run(self):
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        WS_EX_TOPMOST = 0x00000008
        WS_POPUP, WS_VISIBLE = 0x80000000, 0x10000000
        x, y, w, h = self.rect
        hwnd = user32.CreateWindowExW(
            WS_EX_TOPMOST, "BUTTON", self.TEXT, WS_POPUP | WS_VISIBLE,
            x, y, w, h, None, None, None, None,
        )
        assert hwnd, "CreateWindowExW failed"
        self.hwnd = hwnd
        self.thread_id = kernel32.GetCurrentThreadId()
        self.ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.DestroyWindow(hwnd)


@pytest.fixture(scope="module")
def uia_backend():
    from multycapture.platform.windows import WindowsBackend
    backend = WindowsBackend()
    backend.set_high_dpi_awareness()
    backend.prepare_element_lookup()
    return backend


@windows_only
def test_nothing_is_looked_up_before_preparation():
    """Preparation costs about a second; it must never happen inside the hook."""
    from multycapture.platform.windows_uia import UiaLookup
    assert UiaLookup().element_at(10, 10) is None


@windows_only
def test_uia_names_a_real_button(uia_backend):
    with _ProbeButton() as probe:
        element = uia_backend.element_at(*probe.center)
    assert element is not None
    assert element.source == "uia"
    assert element.name == _ProbeButton.TEXT
    assert element.control_type == "Button"
    assert element.pid == os.getpid()
    assert element.runtime_id


@windows_only
def test_uia_answers_from_any_thread(uia_backend):
    """The lookup happens on pynput's hook thread, not the one that prepared it."""
    found = []
    with _ProbeButton() as probe:
        t = threading.Thread(target=lambda: found.append(uia_backend.element_at(*probe.center)))
        t.start()
        t.join(timeout=10.0)
    assert found and found[0] is not None and found[0].name == _ProbeButton.TEXT


class _HungWindow:
    """tests/_hung_window.py in a child process: blocks when UIA asks it anything."""

    def __init__(self, hang_s: float):
        self.hang_s = hang_s
        self.rect = PROBE_RECT
        self.hwnd = None
        self.asked = threading.Event()
        self._ready = threading.Event()
        self._proc = None

    @property
    def center(self):
        return _center(self.rect)

    def __enter__(self):
        import subprocess
        script = os.path.join(os.path.dirname(__file__), "_hung_window.py")
        self._proc = subprocess.Popen(
            [sys.executable, script, *map(str, self.rect), str(self.hang_s)],
            stdout=subprocess.PIPE, text=True,
        )
        threading.Thread(target=self._read, daemon=True).start()
        assert self._ready.wait(10.0), "hung probe window never appeared"
        _require_on_top(self.hwnd, self.center)
        return self

    def __exit__(self, *exc):
        self._proc.kill()
        self._proc.wait(timeout=10.0)

    def _read(self):
        for line in self._proc.stdout:
            if line.startswith("ready "):
                self.hwnd = int(line.split()[1])
                self._ready.set()
            elif line.strip() == "asked":
                self.asked.set()


@windows_only
def test_a_hung_application_cannot_hold_the_hook(uia_backend, tmp_path):
    """UIA waits 20 s for an answer by default; the input hook is removed after 1 s.

    Timed through the recorder's whole click, not the lookup alone: that is
    what runs inside the hook.
    """
    rec = _recorder(tmp_path, CaptureMode.TEST, uia_backend)
    with _HungWindow(hang_s=3.0) as hung:
        hung.asked.clear()
        start = time.perf_counter()
        _click(rec, *hung.center)
        elapsed = time.perf_counter() - start
        assert hung.asked.wait(5.0), "UIA never asked the window: nothing was hung"
    assert elapsed < 1.0, f"a click took {elapsed:.2f} s against a hung window"
    [event] = _events(rec)
    assert event.type == EventType.CLICK
