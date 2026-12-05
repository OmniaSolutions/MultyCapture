"""The finish action: a finished recording handed to another program.

The manifest (finish.json) is the contract with that program, so its fields are
checked one by one; the program itself is a small script that writes down the
arguments it was started with.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from multycapture import cli, finish, logs
from multycapture._version import VERSION

from conftest import SESSION_ID, wait_for_doc


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
@pytest.fixture
def action(tmp_path) -> tuple[Path, Path]:
    """A program that writes its arguments to a file: (program, that file)."""
    out = tmp_path / "action_argv.json"
    script = tmp_path / "action.py"
    script.write_text(
        "import json, sys\n"
        f"open({str(out)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
    )
    if sys.platform.startswith("win"):
        program = tmp_path / "action.bat"
        program.write_text(f'@"{sys.executable}" "{script}" %*\r\n')
    else:
        program = tmp_path / "action"
        program.write_text(f"#!{sys.executable}\n" + script.read_text())
        program.chmod(0o755)
    return program, out


def arguments_of(out: Path, timeout: float = 30.0) -> list[str]:
    """What the action was started with, once it has run."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if out.is_file() and out.read_text():
            return json.loads(out.read_text())
        time.sleep(0.05)
    raise AssertionError("the finish action never ran")


# --------------------------------------------------------------------------- #
# the manifest
# --------------------------------------------------------------------------- #
def test_the_manifest_says_where_everything_is(capture, tmp_path):
    _, session_dir = capture
    document = tmp_path / "steps.docx"
    manifest = finish.build_manifest(session_dir, 2, document, {"product": "CoreBom"})
    session = session_dir.resolve()
    assert manifest["manifest_version"] == finish.MANIFEST_VERSION == 1
    assert manifest["app"] == "MultyCapture"
    assert manifest["app_version"] == VERSION
    assert manifest["session_dir"] == str(session)
    assert manifest["session_json"] == str(session / "session.json")
    assert manifest["events_jsonl"] == str(session / "events.jsonl")
    assert manifest["shots_dir"] == str(session / "shots")
    assert manifest["event_count"] == 2
    assert manifest["document"] == str(document.resolve())
    assert manifest["log"] == str(logs.log_file())
    assert manifest["context"] == {"product": "CoreBom"}
    assert manifest["finished_at"]
    # the files it points at are the session's own
    assert Path(manifest["session_json"]).is_file()
    assert Path(manifest["events_jsonl"]).is_file()


def test_no_document_and_no_context(capture):
    _, session_dir = capture
    manifest = finish.build_manifest(session_dir, 0)
    assert manifest["document"] is None
    assert manifest["context"] == {}
    assert manifest["event_count"] == 0


def test_the_context_file(tmp_path):
    good = tmp_path / "context.json"
    good.write_text(json.dumps({"product": "OdooPLM", "error": "Traceback …"}), encoding="utf-8")
    assert finish.read_context(good) == {"product": "OdooPLM", "error": "Traceback …"}

    # a report started to carry these facts must not go without them
    for name, text in (("list.json", "[1, 2]"), ("broken.json", "{not json")):
        bad = tmp_path / name
        bad.write_text(text)
        with pytest.raises(finish.FinishActionError):
            finish.read_context(bad)
    with pytest.raises(finish.FinishActionError):
        finish.read_context(tmp_path / "missing.json")


# --------------------------------------------------------------------------- #
# starting the program
# --------------------------------------------------------------------------- #
def test_the_program_gets_the_manifest_path(capture, action):
    _, session_dir = capture
    program, out = action
    path = finish.run(program, session_dir, 2, context={"ticket": 7})
    assert path == session_dir / finish.MANIFEST_NAME
    assert arguments_of(out) == [str(path)]
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["context"] == {"ticket": 7}
    assert written["event_count"] == 2


def test_a_program_that_is_not_there(capture, tmp_path):
    _, session_dir = capture
    with pytest.raises(finish.FinishActionError):
        finish.run(tmp_path / "no-such-program", session_dir, 2)


# --------------------------------------------------------------------------- #
# the tray
# --------------------------------------------------------------------------- #
@pytest.fixture
def handed(tray, monkeypatch) -> list[tuple]:
    """What the tray hands to finish.run, instead of starting a program."""
    calls: list[tuple] = []
    monkeypatch.setattr(finish, "run",
                        lambda *args: calls.append(args) or Path(args[1]) / finish.MANIFEST_NAME)
    tray.on_finish = "/opt/reporter/report"
    tray.context = {"product": "CoreBom"}
    return calls


def test_without_a_document_it_is_handed_over_at_once(tray, capture, handed):
    _, session_dir = capture
    tray.auto_doc = False
    tray._recording_over(str(session_dir), 2, "Recording stopped")
    assert handed == [("/opt/reporter/report", str(session_dir), 2, None, {"product": "CoreBom"}, "")]


def test_with_a_document_it_waits_for_it(tray, capture, handed, documents_dir):
    _, session_dir = capture
    tray._recording_over(str(session_dir), 2, "Recording stopped")
    assert handed == []                     # not before the document exists
    assert wait_for_doc(tray)
    document = str(documents_dir / f"{SESSION_ID}.docx")
    assert handed == [("/opt/reporter/report", str(session_dir), 2, document, {"product": "CoreBom"}, "")]
    assert Path(document).is_file()


def test_a_failed_document_still_hands_it_over(tray, capture, handed, monkeypatch):
    import multycapture.generate as generate

    def broken(*args, **kwargs):
        raise RuntimeError("no room on the disk")

    monkeypatch.setattr(generate, "generate_docx", broken)
    _, session_dir = capture
    tray._recording_over(str(session_dir), 2, "Recording stopped")
    assert wait_for_doc(tray)
    assert handed == [("/opt/reporter/report", str(session_dir), 2, None, {"product": "CoreBom"}, "")]


def test_an_empty_recording_is_handed_over_too(tray, capture, handed):
    """The program may have more to report than the steps (an error message)."""
    _, session_dir = capture
    tray._recording_over(str(session_dir), 0, "Recording stopped")
    assert handed == [("/opt/reporter/report", str(session_dir), 0, None, {"product": "CoreBom"}, "")]


def test_no_action_no_hand_over(tray, capture, handed):
    _, session_dir = capture
    tray.on_finish = None
    tray.auto_doc = False
    tray._recording_over(str(session_dir), 2, "Recording stopped")
    assert handed == []


def test_both_ways_of_stopping_go_the_same_way(tray, capture, monkeypatch):
    """The menu's Stop and the stop hotkey (seen by the poll) both end in _recording_over."""
    _, session_dir = capture
    seen: list[tuple] = []
    monkeypatch.setattr(tray, "_recording_over", lambda *args: seen.append(args))

    class Recorder:
        event_count = 2
        is_running = True
        is_suspended = False

        def __init__(self):
            self.session_dir = session_dir

        def stop(self):
            self.is_running = False

    tray._recorder, tray._recording = Recorder(), True
    tray.stop_recording()
    tray._recorder, tray._recording = Recorder(), True
    tray._recorder.is_running = False       # the hotkey stopped it
    tray._poll_state()
    assert seen == [(session_dir, 2, "Recording stopped"),
                    (session_dir, 2, "Recording stopped (hotkey)")]


def test_a_program_that_cannot_start_is_told(tray, capture, tmp_path):
    _, session_dir = capture
    told: list[tuple] = []
    tray._notify = lambda *args: told.append(args)
    tray.on_finish = str(tmp_path / "no-such-program")
    tray.auto_doc = False
    tray._recording_over(str(session_dir), 2, "Recording stopped")
    assert told[-1][0] == "Could not hand the recording over"


# --------------------------------------------------------------------------- #
# the command line
# --------------------------------------------------------------------------- #
def test_the_options_on_every_command():
    parser = cli.build_parser()
    for command in ("record", "tray"):
        args = parser.parse_args([command, "--on-finish", "report.exe", "--context", "c.json"])
        assert (args.on_finish, args.context) == ("report.exe", "c.json")


def test_mc_tray_passes_them_on(monkeypatch):
    import multycapture.gui.tray as tray_module

    seen: list = []
    monkeypatch.setattr(tray_module, "main", lambda argv=None: seen.append(argv) or 0)
    assert cli.main(["tray", "--on-finish", "report.exe", "--context", "c.json"]) == 0
    assert seen == [["--on-finish", "report.exe", "--context", "c.json"]]
