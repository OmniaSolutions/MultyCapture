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
    AncestorInfo, CaptureConfig, CaptureMode, ClickDetail, ElementInfo, Event,
    EventType, MouseAction, MouseButton, Point, Rect, Session, WindowInfo,
)
from multycapture.platform.windows_uia import walk_ancestors

APP = WindowInfo("Orders", "app", 4321, Rect(0, 0, 800, 600))
SAVE = ElementInfo(
    source="uia", name="Save", automation_id="SaveButton", control_type="Button",
    class_name="Button", framework="Win32", pid=4321, rect=Rect(10, 10, 80, 24),
    runtime_id=[42, 7],
    ancestors=[AncestorInfo("Orders", "", "Window", "#32770")],
    ancestors_complete=True,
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


def test_an_element_without_ancestors_in_the_file_does_not_claim_a_complete_chain():
    """Absent means not read, which is not the same as "no containers"."""
    d = SAVE.to_dict()
    del d["ancestors"], d["ancestors_complete"]
    element = ElementInfo.from_dict(d)
    assert element.ancestors == []
    assert element.ancestors_complete is False


def test_a_session_written_before_modes_existed_is_a_documentation_one():
    assert CaptureConfig.from_dict({}).mode == CaptureMode.DOCUMENTATION
    assert CaptureConfig.from_dict({"mode": "test"}).mode == CaptureMode.TEST


# --------------------------------------------------------------------------- #
# the ancestor walk
# --------------------------------------------------------------------------- #
# A chain of names standing in for UIA elements: "root" is the desktop.

_TREE = {"button": "pane", "pane": "window", "window": "root", "root": None}


def _named(name):
    return AncestorInfo(name, "", "", "")


def test_the_walk_climbs_to_the_window_and_leaves_the_desktop_out():
    chain, complete = walk_ancestors(
        "button", parent_of=_TREE.get, is_root=lambda e: e == "root", describe=_named,
    )
    assert [a.name for a in chain] == ["pane", "window"]
    assert complete


def test_the_walk_stops_on_its_budget_and_says_so():
    """Each parent costs a round trip; a deep or slow tree must not hold the hook."""
    now = [0.0]

    def slow_parent(e):
        now[0] += 0.1                                   # 100 ms per level
        return _TREE[e]

    chain, complete = walk_ancestors(
        "button", parent_of=slow_parent, is_root=lambda e: e == "root",
        describe=_named, budget_s=0.15, clock=lambda: now[0],
    )
    assert [a.name for a in chain] == ["pane", "window"]  # started at 0.0 and 0.1
    assert not complete


def test_a_parent_missing_short_of_the_desktop_is_not_a_complete_chain():
    """What UIA answers once the element's window has closed: no parent, no error."""
    gone = {"button": "pane", "pane": None}
    chain, complete = walk_ancestors(
        "button", parent_of=gone.get, is_root=lambda e: e == "root", describe=_named,
    )
    assert [a.name for a in chain] == ["pane"]
    assert not complete


def test_a_failing_provider_ends_the_walk_incomplete():
    def parent_of(e):
        if e == "pane":
            raise OSError("provider gone")
        return _TREE[e]

    chain, complete = walk_ancestors(
        "button", parent_of=parent_of, is_root=lambda e: e == "root", describe=_named,
    )
    assert [a.name for a in chain] == ["pane"]
    assert not complete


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
    rec._on_release(keyboard.KeyCode.from_char("a"))   # a key still down belongs to the click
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
    """A real Win32 button in a window of its own, on a thread that pumps messages.

    UI Automation answers by asking the window's thread; a window on the test's
    own thread would deadlock the lookup, so it lives on another one.
    """

    TEXT = "MultyCapture probe"
    WINDOW_TEXT = "MultyCapture probe window"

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
        WS_POPUP, WS_VISIBLE, WS_CHILD = 0x80000000, 0x10000000, 0x40000000
        x, y, w, h = self.rect
        window = user32.CreateWindowExW(
            WS_EX_TOPMOST, "#32770", self.WINDOW_TEXT, WS_POPUP | WS_VISIBLE,
            x, y, w, h, None, None, None, None,
        )
        assert window, "CreateWindowExW failed (window)"
        hwnd = user32.CreateWindowExW(
            0, "BUTTON", self.TEXT, WS_CHILD | WS_VISIBLE,
            0, 0, w, h, window, None, None, None,
        )
        assert hwnd, "CreateWindowExW failed (button)"
        self.hwnd = hwnd
        self.thread_id = kernel32.GetCurrentThreadId()
        self.ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.DestroyWindow(window)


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
def test_uia_reads_the_chain_up_to_the_window_without_the_desktop(uia_backend):
    with _ProbeButton() as probe:
        element = uia_backend.element_at(*probe.center)
    assert element is not None
    assert [(a.name, a.class_name) for a in element.ancestors] == [
        (_ProbeButton.WINDOW_TEXT, "#32770"),
    ]
    assert element.ancestors_complete


@windows_only
def test_a_walk_cut_short_in_the_hook_is_finished_on_another_thread(uia_backend, monkeypatch):
    """The writer thread resumes it, with the elements the hook thread found."""
    from multycapture.platform import windows_uia
    monkeypatch.setattr(windows_uia, "HOOK_WALK_BUDGET_S", -1.0)   # no time at all
    with _ProbeButton() as probe:
        element = uia_backend.element_at(*probe.center)
        assert element is not None
        assert element.ancestors == [] and not element.ancestors_complete
        assert element.resume_walk is not None
        t = threading.Thread(target=element.resume_walk)
        t.start()
        t.join(timeout=10.0)
    assert [(a.name, a.class_name) for a in element.ancestors] == [
        (_ProbeButton.WINDOW_TEXT, "#32770"),
    ]
    assert element.ancestors_complete
    assert element.resume_walk is None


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


class _ClosingDialog:
    """tests/_closing_dialog.py in a child process: OK closes it at once."""

    def __init__(self):
        self.rect = (200, 200, 320, 200)
        self.hwnd = None
        self.center = None
        self.closed = threading.Event()
        self._ready = threading.Event()
        self._proc = None

    def __enter__(self):
        import subprocess
        script = os.path.join(os.path.dirname(__file__), "_closing_dialog.py")
        self._proc = subprocess.Popen(
            [sys.executable, script, *map(str, self.rect)],
            stdout=subprocess.PIPE, text=True,
        )
        threading.Thread(target=self._read, daemon=True).start()
        assert self._ready.wait(10.0), "closing dialog never appeared"
        _require_on_top(self.hwnd, self.center)
        return self

    def __exit__(self, *exc):
        self._proc.kill()
        self._proc.wait(timeout=10.0)

    def _read(self):
        for line in self._proc.stdout:
            if line.startswith("ready "):
                _, hwnd, x, y = line.split()
                self.hwnd, self.center = int(hwnd), (int(x), int(y))
                self._ready.set()
            elif line.strip() == "closed":
                self.closed.set()


@windows_only
def test_a_click_that_closes_its_dialog_still_records_the_dialog(tmp_path):
    """End to end: real hooks, a real click, the window gone right after it.

    Read after the click, the chain would be empty, without an error; read in
    the hook, before the application sees the click, it names the dialog. Also
    times the whole click handler, which is what runs inside the hook.
    """
    rec = Recorder(root=str(tmp_path / "captures"), config=CaptureConfig(mode=CaptureMode.TEST))
    in_hook = []
    handler = rec._on_click

    def timed(x, y, button, pressed):                   # pynput passes what the signature asks for
        start = time.perf_counter()
        handler(x, y, button, pressed)
        in_hook.append(time.perf_counter() - start)

    rec._on_click = timed
    with _ClosingDialog() as dialog:
        writer = rec.start()
        try:
            pointer = mouse.Controller()
            pointer.position = dialog.center
            pointer.click(mouse.Button.left)
            assert dialog.closed.wait(5.0), "the click never reached the dialog"
        finally:
            rec.stop()

    clicks = [e for e in SessionReader(str(writer.dir)).events() if e.type == EventType.CLICK]
    assert len(clicks) == 1
    element = clicks[0].element
    assert element is not None and element.name == "OK"
    assert [a.name for a in element.ancestors] == ["MultyCapture closing dialog"]
    assert element.ancestors_complete
    print(f"click handler in the hook: {max(in_hook) * 1000:.0f} ms")
    assert max(in_hook) < 1.0
