"""Report mode (``mc report``): one recording for another program.

The tray starts recording by itself, offers only Stop and Cancel, asks the user
to describe the problem, builds the document without opening it, hands
everything to the finish action and quits.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from multycapture import cli, finish
from multycapture.gui import report_dialog

from conftest import SESSION_ID, wait_for_doc

PROGRAM = "/opt/reporter/report"
CONTEXT = {"product": "CoreBom", "error": "the part could not be saved"}


@pytest.fixture
def report(qapp, capture, monkeypatch):
    """A tray in report mode, its automatic start stopped, quitting recorded."""
    from multycapture.gui.tray import TrayApp

    QSettings("MultyCapture", "MultyCapture").clear()
    root, _ = capture
    app = TrayApp(root=str(root), on_finish=PROGRAM, context=CONTEXT, report=True)
    app.start_was_scheduled = app._report_start.isActive()
    app._report_start.stop()        # no real input hooks in a test
    app.opened: list[str] = []
    app._open_in_editor = app.opened.append
    app.quits = 0

    def quit_():
        app.quits += 1

    app.quit = quit_
    app.handed: list[tuple] = []
    monkeypatch.setattr(finish, "run",
                        lambda *args: app.handed.append(args) or Path(args[1]) / finish.MANIFEST_NAME)
    yield app
    app.tray.hide()


def described(monkeypatch, text):
    """The user answers the description dialog with ``text`` (None: Cancel)."""
    asked: list[int] = []
    monkeypatch.setattr(report_dialog, "ask", lambda count, parent=None, description="": asked.append(count) or text)
    return asked


class FakeRecorder:
    event_count = 2
    is_running = True
    is_suspended = False

    def __init__(self, session_dir):
        self.session_dir = session_dir
        self.stopped = False

    def stop(self):
        self.stopped = True
        self.is_running = False

    def discard_last_click(self):
        pass


# --------------------------------------------------------------------------- #
# what the user sees
# --------------------------------------------------------------------------- #
def test_it_starts_by_itself_and_offers_only_stop_and_cancel(report):
    assert report.start_was_scheduled
    visible = [a.text() for a in report.menu.actions() if a.isVisible() and not a.isSeparator()]
    assert visible == ["Stop and describe the problem", "Cancel the report"]


def test_it_asks_no_template_and_sends_nothing_to_an_ai(report):
    assert report._resolve_template() == (True, None)
    assert report.ai_enabled is False
    assert report.auto_doc is True
    # the user's own tray settings are not touched
    assert QSettings("MultyCapture", "MultyCapture").value("auto_doc") is None


def test_a_report_needs_a_program_to_send_it(qapp, capture):
    from multycapture.gui.tray import TrayApp

    root, _ = capture
    with pytest.raises(ValueError):
        TrayApp(root=str(root), report=True)


# --------------------------------------------------------------------------- #
# when it stops
# --------------------------------------------------------------------------- #
def test_described_documented_handed_over_and_gone(report, capture, monkeypatch, documents_dir):
    _, session_dir = capture
    asked = described(monkeypatch, "Saving the part does nothing.")
    report._recording_over(str(session_dir), 2, "Recording stopped")
    assert asked == [2]
    assert report.handed == []                  # the document comes first
    assert wait_for_doc(report)
    document = str(documents_dir / f"{SESSION_ID}.docx")
    assert report.handed == [(PROGRAM, str(session_dir), 2, document, CONTEXT,
                              "Saving the part does nothing.")]
    assert report.opened == []                  # the document is not opened
    assert report.quits == 1


def test_cancelling_the_description_cancels_the_report(report, capture, monkeypatch):
    _, session_dir = capture
    described(monkeypatch, None)
    report._recording_over(str(session_dir), 2, "Recording stopped")
    assert report.handed == []
    assert report._doc_thread is None
    assert report.quits == 1
    assert Path(session_dir).is_dir()           # the recording is kept


def test_an_empty_recording_still_carries_the_description(report, capture, monkeypatch):
    _, session_dir = capture
    described(monkeypatch, "It crashed before I could click anything.")
    report._recording_over(str(session_dir), 0, "Recording stopped")
    assert report.handed == [(PROGRAM, str(session_dir), 0, None, CONTEXT,
                              "It crashed before I could click anything.")]
    assert report.quits == 1


def test_a_program_that_cannot_start_still_ends_the_report(report, capture, monkeypatch, tmp_path):
    _, session_dir = capture
    described(monkeypatch, "")
    monkeypatch.undo()                          # the real finish.run, and a missing program
    described(monkeypatch, "")
    report.on_finish = str(tmp_path / "no-such-program")
    report.auto_doc = False
    told: list[tuple] = []
    report._notify = lambda *args: told.append(args)
    report._recording_over(str(session_dir), 2, "Recording stopped")
    assert told[-1][0] == "Could not hand the recording over"
    assert report.quits == 1


def test_the_hotkey_stop_goes_the_same_way(report, capture, monkeypatch):
    _, session_dir = capture
    described(monkeypatch, "Wrong total.")
    report.auto_doc = False
    report._recorder, report._recording = FakeRecorder(session_dir), True
    report._recorder.is_running = False         # stopped by Ctrl+Alt+Q
    report._poll_state()
    assert report.handed == [(PROGRAM, str(session_dir), 2, None, CONTEXT, "Wrong total.")]
    assert report.quits == 1


# --------------------------------------------------------------------------- #
# leaving without a report
# --------------------------------------------------------------------------- #
def test_cancel_stops_and_hands_nothing_over(report, capture):
    _, session_dir = capture
    recorder = FakeRecorder(session_dir)
    report._recorder, report._recording = recorder, True
    report.cancel_report()
    assert recorder.stopped
    assert report.handed == []
    assert report.quits == 1


def test_stopping_during_the_countdown_ends_it(report):
    report._counting = True
    report.stop_recording()
    assert report.quits == 1


def test_a_click_while_asking_does_not_start_another(report, monkeypatch):
    from PySide6.QtWidgets import QSystemTrayIcon

    started: list[bool] = []
    monkeypatch.setattr(report, "start_recording", lambda: started.append(True))
    report._on_activated(QSystemTrayIcon.Trigger)
    assert started == []


# --------------------------------------------------------------------------- #
# the dialog, the manifest, the command line
# --------------------------------------------------------------------------- #
def test_the_dialog(qapp):
    dialog = report_dialog.ReportDialog(3)
    assert dialog.windowTitle() == "MultyCapture — report a problem"
    dialog.text.setPlainText("  The total is wrong.\n")
    assert dialog.description() == "The total is wrong."
    assert "1 action was" in report_dialog.ReportDialog(1).findChild(
        report_dialog.QLabel).text()


def test_what_was_already_written_is_there_to_complete(qapp):
    dialog = report_dialog.ReportDialog(3, description=" I pressed Save.\n")
    assert dialog.description() == "I pressed Save."
    assert "confirm it" in dialog.findChild(report_dialog.QLabel).text()
    dialog.text.insertPlainText(" Twice.")      # the cursor is at the end
    assert dialog.description() == "I pressed Save. Twice."
    empty = report_dialog.ReportDialog(3)       # kept: the label dies with it
    assert "Describe the problem" in empty.findChild(report_dialog.QLabel).text()


def test_the_tray_asks_with_what_was_already_written(report, capture, monkeypatch):
    _, session_dir = capture
    shown: list[str] = []
    monkeypatch.setattr(report_dialog, "ask",
                        lambda count, parent=None, description="": shown.append(description) or None)
    report._description = "I pressed Save."
    report._recording_over(str(session_dir), 2, "Recording stopped")
    assert shown == ["I pressed Save."]


def test_the_dialog_says_what_is_sent(qapp):
    dialog = report_dialog.ReportDialog(3)  # kept: the label dies with it
    notice = dialog.findChild(report_dialog.QLabel, "privacy")
    assert notice is not None
    text = notice.text()
    for what in ("screenshot of the whole screen", "text typed", "password",
                 "this description", "logs", "Cancel sends nothing"):
        assert what in text


def test_the_manifest_carries_the_description(capture):
    _, session_dir = capture
    assert finish.build_manifest(session_dir, 2, description="Wrong total.")["description"] == "Wrong total."
    assert finish.build_manifest(session_dir, 2)["description"] == ""


def test_mc_report(monkeypatch, tmp_path, capsys):
    import multycapture.gui.tray as tray_module

    seen: list = []
    monkeypatch.setattr(tray_module, "main", lambda argv=None: seen.append(argv) or 0)

    assert cli.main(["report"]) == 2            # nobody to send it to
    assert "--on-finish" in capsys.readouterr().err

    context = tmp_path / "context.json"
    context.write_text('{"product": "OdooPLM"}')
    assert cli.main(["report", "--on-finish", "report.exe", "--context", str(context)]) == 0
    assert seen == [["--report", "--on-finish", "report.exe", "--context", str(context)]]

    seen.clear()
    assert cli.main(["report", "--on-finish", "report.exe", "--description=- it\nfails"]) == 0
    assert seen == [["--report", "--on-finish", "report.exe", "--description=- it\nfails"]]

    broken = tmp_path / "broken.json"
    broken.write_text("[1]")
    with pytest.raises(SystemExit):              # stopped before anything is recorded
        cli.main(["report", "--on-finish", "report.exe", "--context", str(broken)])
