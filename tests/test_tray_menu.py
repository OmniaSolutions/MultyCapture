"""Opening the tray menu stops the recording from watching.

Stopping a recording from the tray used to put "Stop recording" in the
document, with a screenshot of MultyCapture's own menu over the user's work.
The recorder drops events landing on our own windows by pid, but a menu is a
popup: under X11 it need not become the active window, so nothing in the
recorder can see it. The tray says so directly, on aboutToShow.
"""

from __future__ import annotations


class _Recorder:
    """Enough of a Recorder to answer the tray."""

    def __init__(self):
        self.is_suspended = False
        self.is_running = True
        self.event_count = 0
        self.session_dir = "/nowhere"
        self.discarded = 0

    def discard_last_click(self, *a, **k):
        self.discarded += 1
        return True

    def stop(self):
        self.is_running = False

    def suspend(self):
        self.is_suspended = True

    def resume(self):
        self.is_suspended = False


def _recording(tray) -> _Recorder:
    rec = _Recorder()
    tray._recorder = rec
    tray._recording = True
    return rec


def test_opening_the_menu_suspends_the_recording(tray):
    rec = _recording(tray)
    tray.menu.aboutToShow.emit()
    assert rec.is_suspended


def test_closing_the_menu_resumes_it(tray):
    rec = _recording(tray)
    tray.menu.aboutToShow.emit()
    tray.menu.aboutToHide.emit()
    assert not rec.is_suspended


def test_the_menu_is_harmless_when_nothing_is_recording(tray):
    """The menu is used far more often outside a recording than during one."""
    tray._recorder = None
    tray._recording = False
    tray.menu.aboutToShow.emit()
    tray.menu.aboutToHide.emit()      # must not raise


def test_a_suspension_left_behind_is_released_by_the_state_poll(tray):
    """aboutToHide not arriving would silently record nothing ever again.

    The poll already runs every 400ms to notice a hotkey stop; it re-asserts
    resume() when the menu is not on screen.
    """
    rec = _recording(tray)
    tray.menu.aboutToShow.emit()
    assert rec.is_suspended

    tray._poll_state()                # menu is not visible in an offscreen test
    assert not rec.is_suspended


def test_the_poll_does_not_resume_while_the_menu_is_open(tray, monkeypatch):
    rec = _recording(tray)
    tray.menu.aboutToShow.emit()
    monkeypatch.setattr(tray.menu, "isVisible", lambda: True)

    tray._poll_state()
    assert rec.is_suspended


# --------------------------------------------------------------------------- #
# the click that reaches the tray icon itself
# --------------------------------------------------------------------------- #

def test_opening_the_menu_takes_back_the_click_that_opened_it(tray):
    """It landed on the panel, so the recorder wrote it as the user's own."""
    rec = _recording(tray)
    tray.menu.aboutToShow.emit()
    assert rec.discarded == 1


def test_the_click_is_taken_back_before_capture_is_suspended(tray):
    """Suspending first would not help: the click is already on disk."""
    rec = _recording(tray)
    order = []
    rec.discard_last_click = lambda *a, **k: order.append("discard")
    rec.suspend = lambda: order.append("suspend")

    tray.menu.aboutToShow.emit()
    assert order == ["discard", "suspend"]


def test_stopping_from_the_icon_takes_back_the_click_that_stopped_it(tray):
    from PySide6.QtWidgets import QSystemTrayIcon

    rec = _recording(tray)
    tray._on_activated(QSystemTrayIcon.Trigger)
    assert rec.discarded == 1


def test_starting_from_the_icon_has_nothing_to_take_back(tray):
    """No recording is running, so that click was never captured."""
    from PySide6.QtWidgets import QSystemTrayIcon

    tray._recorder = None
    tray._recording = False
    tray.start_delay = 5
    tray._on_activated(QSystemTrayIcon.Trigger)      # must not raise
    tray._countdown.stop()
    tray.stop_recording()
