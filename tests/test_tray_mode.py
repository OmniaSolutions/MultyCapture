"""Choosing what a recording is for, from the tray and from the command line.

A test recording also stores the control under every click (model.CaptureMode).
The tray used to start every recording with the default configuration, so the
mode could not be reached outside the tests; these hold the menu, the stored
choice and the recorder it starts to that.
"""

from __future__ import annotations

import datetime

from PIL import Image
from PySide6.QtCore import QSettings

from multycapture.capture.session_writer import SessionWriter
from multycapture.cli import build_parser
from multycapture.generate import generate_docx
from multycapture.model import (
    AncestorInfo, CaptureConfig, CaptureMode, ClickDetail, ElementInfo, Event,
    EventType, MouseAction, MouseButton, Point, Rect, Session, WindowInfo,
)


class _Recorder:
    made: list[dict] = []

    def __init__(self, *a, **k):
        _Recorder.made.append(k)

    def start(self):
        return None

    is_running = True
    event_count = 0
    session_dir = "/nowhere"

    def stop(self):
        pass


def test_documentation_is_the_default(tray):
    assert tray.capture_mode == CaptureMode.DOCUMENTATION
    assert tray.mode_menu.title() == "Recording mode (Documentation)"
    checked = [a.text() for a in tray.mode_menu.actions() if a.isChecked()]
    assert checked == ["Documentation"]


def test_the_choice_is_shown_and_remembered(tray):
    tray._mode_actions[CaptureMode.TEST].trigger()
    assert tray.capture_mode == CaptureMode.TEST
    assert tray.mode_menu.title() == "Recording mode (Test)"
    tray.settings.sync()
    assert QSettings("MultyCapture", "MultyCapture").value("capture_mode") == "test"


def test_a_stored_mode_this_version_does_not_know_falls_back(qapp, capture):
    from multycapture.gui.tray import TrayApp

    QSettings("MultyCapture", "MultyCapture").clear()
    QSettings("MultyCapture", "MultyCapture").setValue("capture_mode", "replay")
    app = TrayApp(root=str(capture[0]))
    try:
        assert app.capture_mode == CaptureMode.DOCUMENTATION
    finally:
        app.tray.hide()


def test_the_recorder_is_started_in_the_chosen_mode(tray, monkeypatch):
    monkeypatch.setattr("multycapture.gui.tray.Recorder", _Recorder)
    _Recorder.made.clear()
    tray.set_capture_mode(CaptureMode.TEST)
    tray._begin()
    [kwargs] = _Recorder.made
    assert kwargs["config"].mode == CaptureMode.TEST


def test_the_mode_cannot_change_while_a_recording_is_on_its_way(tray, monkeypatch):
    """The mode is written into session.json: it holds for the whole session."""
    monkeypatch.setattr("multycapture.gui.tray.Recorder", _Recorder)
    tray.start_delay = 5
    tray.start_recording()
    assert not tray.mode_menu.isEnabled()          # counting down
    tray.stop_recording()
    assert tray.mode_menu.isEnabled()              # cancelled

    tray.start_delay = 0
    tray.start_recording()
    assert not tray.mode_menu.isEnabled()          # recording
    tray.stop_recording()
    assert tray.mode_menu.isEnabled()


def test_mc_record_takes_the_mode():
    parser = build_parser()
    assert parser.parse_args(["record"]).mode == "documentation"
    assert parser.parse_args(["record", "--mode", "test"]).mode == "test"


def test_a_test_recording_still_makes_a_document(tmp_path):
    """The tray generates the .docx after a test recording as after any other."""
    session = Session(
        id="session_20261016_120000",
        created_at=datetime.datetime.now().isoformat(),
        os="test", app_version="test",
        capture_config=CaptureConfig(mode=CaptureMode.TEST),
    )
    writer = SessionWriter(session, tmp_path / "captures").open()
    for i, element in enumerate([
        ElementInfo(source="uia", name="OK", automation_id="1", control_type="Button",
                    class_name="Button", framework="Win32", pid=1, rect=Rect(10, 10, 60, 30),
                    ancestors=[AncestorInfo("Orders", "", "Window", "#32770")],
                    ancestors_complete=True),
        None,                                       # a click where nothing was found
    ]):
        seq = writer.next_seq()
        writer.append_event(Event(
            seq=seq, t=float(i), ts=datetime.datetime.now().isoformat(),
            type=EventType.CLICK,
            screenshot=writer.save_shot(Image.new("RGB", (400, 300), (30, 90, 200)), seq),
            mouse=Point(30, 20), monitor=0,
            window=WindowInfo("Orders", "app", 1, Rect(0, 0, 400, 300)),
            mouse_rel=None, detail=ClickDetail(MouseButton.LEFT, MouseAction.DOWN),
            element=element,
        ))
    writer.close()

    out = generate_docx(str(writer.dir), out_path=str(tmp_path / "test.docx"),
                        read_click_labels=False, describe_outcomes=False)
    assert out.exists() and out.stat().st_size > 0
