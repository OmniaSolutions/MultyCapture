"""PySide6 system-tray control for MultyCapture.

A tray icon drives recording: Start (after a configurable countdown), Stop, choose
the start delay and what the recording is for (documentation or test), generate
a .docx, and quit. The icon colour reflects state — idle
(blue), counting down (amber, with the seconds remaining drawn on it), and
recording (red) — the application's camera mark, tinted; see .tray_icon.

Two routes produce a document, both opening it in the system's default editor
when it is done:

* automatically when a recording stops, written to the user's documents folder
  — on by default, switched off with "Generate .docx when recording stops";
* on demand via "Generate .docx…", which asks where to put the file first and
  only then builds it.

When a finish action is given (``--on-finish``, see :mod:`..finish`), the
program is started once the recording is over: after the automatic document,
with its path, or at once when there is none.

In *report mode* (``mc report``) the tray is started by another program so
that its user can report a problem: the recording starts by itself after the
countdown, the menu offers only Stop and Cancel, the user is asked to describe
the problem when it stops, the document is built on a blank page and not
opened, the finish action gets the recording and the description, and the
tray quits.

Both routes answer the template question the same way: the "Template" submenu
either names the .docx to build on (or an explicit blank document), in which
case nothing is asked, or leaves it at "ask every time" and the chooser opens.

The Recorder already runs its input hooks on background threads, so it coexists
with the Qt event loop: the tray just calls ``start()`` / ``stop()`` and polls
``is_running`` so a hotkey-triggered stop is reflected in the UI too.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer, QSettings
from PySide6.QtGui import QAction, QActionGroup, QIcon
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QInputDialog, QMenu, QMessageBox, QSystemTrayIcon,
)

from .. import ai, finish, logs, paths, templates
from ..ai import credentials, providers
from ..ai import rewrite as ai_rewrite
from ..capture import Recorder, SessionReader
from ..model import CaptureConfig, CaptureMode
from . import ai_dialog, notify, report_dialog, tray_icon
from .template_dialog import ask as ask_template

#: The user guide, on the web rather than the copy shipped beside the program.
#:
#: Pointed at ``main`` and not at the installed version's tag: a tag that has
#: not been pushed yet gives every user of that build a 404, and being one
#: release ahead is a far smaller problem than a help link that goes nowhere.
DOCS_URL = "https://github.com/OmniaSolutions/MultyCapture/blob/main/docs/USER_GUIDE.md"

# Preset start-delay choices (seconds) offered in the menu.
_DELAY_PRESETS = [0, 3, 5, 10]
_DEFAULT_DELAY = 5

# Build and open a document as soon as a recording stops, unless switched off.
_DEFAULT_AUTO_DOC = True

# Recording modes offered in the menu, stored under "capture_mode".
_MODE_LABELS = {CaptureMode.DOCUMENTATION: "Documentation", CaptureMode.TEST: "Test"}

# Template selection modes, stored under "template_mode".
_ASK = "ask"      # put the question to the user each time (the default)
_BLANK = "blank"  # always start from an empty document, never ask
_FILE = "file"    # always start from "template_file", never ask

_IDLE = "#3b82f6"       # blue
_COUNTDOWN = "#f59e0b"  # amber
_RECORDING = "#ef4444"  # red


class TrayApp:
    def __init__(
        self,
        root: Optional[str] = None,
        on_finish: Optional[str] = None,
        context: Optional[dict] = None,
        report: bool = False,
        description: str = "",
    ) -> None:
        # Resolved here rather than as a default argument so tests can point it
        # somewhere else without the module-import-time value getting baked in.
        self.root = root if root is not None else str(paths.captures_dir())
        # The program a finished recording is handed to, and what it is told
        # besides the recording itself; given on the command line, not stored.
        self.on_finish = on_finish
        self.context = context or {}
        # (session dir, event count) waiting for its document to be built
        self._finish_pending: Optional[tuple[str, int]] = None
        # Report mode: one recording for another program, then quit. What the
        # user wrote about the problem goes to the finish action with it;
        # ``description`` is what they had written before the recording.
        if report and not on_finish:
            raise ValueError("a report needs a finish action: the program that sends it")
        self.report = report
        self._description = description if report else ""
        self.settings = QSettings("MultyCapture", "MultyCapture")
        self.start_delay = int(self.settings.value("start_delay", _DEFAULT_DELAY))
        self.auto_doc = self.settings.value("auto_doc", _DEFAULT_AUTO_DOC, type=bool)
        # What a recording is for; a test recording also names the clicked
        # control. An unknown stored value (a later version's mode) falls back.
        try:
            self.capture_mode = CaptureMode(self.settings.value("capture_mode", CaptureMode.DOCUMENTATION.value))
        except ValueError:
            self.capture_mode = CaptureMode.DOCUMENTATION
        # Which .docx to build on. "ask" (the default) means put the question to
        # the user every time; the other two answer it in advance.
        self.template_mode = self.settings.value("template_mode", _ASK) or _ASK
        self.template_file: Optional[str] = self.settings.value("template_file") or None
        # AI rewording: off unless asked for, since it sends the captured text
        # somewhere unless the chosen backend is the local one.
        self.ai_enabled = self.settings.value("ai_enabled", False, type=bool)
        self.ai_provider = self.settings.value("ai_provider", providers.DEFAULT_ID)
        self.ai_model = self.settings.value("ai_model", "") or ""
        self.ai_base_url = self.settings.value("ai_base_url", "") or ""
        self.ai_prompt = self.settings.value("ai_prompt", "") or ai.DEFAULT_PROMPT
        # remembered destination for "Generate .docx…" (None until first use)
        self._last_doc_dir: Optional[str] = self.settings.value("last_doc_dir") or None
        if report:
            # A report always comes with its document, built without a question
            # and without sending anything to an AI backend; nothing is stored,
            # so the user's own tray keeps its settings.
            self.auto_doc = True
            self.ai_enabled = False

        self._recorder: Optional[Recorder] = None
        self._recording = False
        self._counting = False
        self._remaining = 0
        self._doc_thread: Optional[threading.Thread] = None
        # (succeeded, path-or-error, open-when-done), handed from worker to UI
        self._doc_result: Optional[tuple[bool, str, bool]] = None
        # set by the rewrite pass when it could not do its job
        self._ai_warning: Optional[str] = None

        self.tray = QSystemTrayIcon()
        self.tray.setIcon(self._icon(_IDLE))
        self.tray.setToolTip("MultyCapture — idle")
        self.tray.activated.connect(self._on_activated)

        self._build_menu()
        self.tray.show()

        # countdown timer (1s ticks) and a state-poll timer (hotkey-stop detection)
        self._countdown = QTimer()
        self._countdown.setInterval(1000)
        self._countdown.timeout.connect(self._tick)

        self._poll = QTimer()
        self._poll.setInterval(400)
        self._poll.timeout.connect(self._poll_state)
        self._poll.start()

        if report:
            self._report_menu()
            # Once the event loop runs, since the countdown is driven by it. A
            # timer of our own rather than singleShot, so it can be stopped.
            self._report_start = QTimer()
            self._report_start.setSingleShot(True)
            self._report_start.timeout.connect(self.start_recording)
            self._report_start.start(0)

    # ------------------------------------------------------------------ #
    # menu
    # ------------------------------------------------------------------ #
    def _build_menu(self) -> None:
        self.menu = QMenu()

        # Operating the tray is not part of the procedure being recorded. The
        # menu is a popup and need not become the active window, so the
        # recorder's own-window test cannot see it; it is told directly.
        self.menu.aboutToShow.connect(self._suspend_capture)
        self.menu.aboutToHide.connect(self._resume_capture)

        self.act_start = QAction("Start recording", self.menu)
        self.act_start.triggered.connect(self.start_recording)
        self.menu.addAction(self.act_start)

        self.act_stop = QAction("Stop recording", self.menu)
        self.act_stop.triggered.connect(self.stop_recording)
        self.act_stop.setEnabled(False)
        self.menu.addAction(self.act_stop)

        self.menu.addSeparator()

        # start-delay submenu
        self.delay_menu = self.menu.addMenu("Start delay")
        self._delay_group = QActionGroup(self.menu)
        self._delay_group.setExclusive(True)
        self._delay_actions: dict[int, QAction] = {}
        for secs in _DELAY_PRESETS:
            act = QAction(self._delay_label(secs), self.menu, checkable=True)
            act.triggered.connect(lambda _=False, s=secs: self.set_delay(s))
            self._delay_group.addAction(act)
            self.delay_menu.addAction(act)
            self._delay_actions[secs] = act
        self.delay_menu.addSeparator()
        self.act_custom_delay = QAction("Custom…", self.menu)
        self.act_custom_delay.triggered.connect(self._ask_custom_delay)
        self.delay_menu.addAction(self.act_custom_delay)
        self._refresh_delay_checks()

        # Fixed for the whole session (it is written into session.json), so
        # the submenu is disabled from Start until the recording is over.
        self.mode_menu = self.menu.addMenu("Recording mode")
        self._mode_group = QActionGroup(self.menu)
        self._mode_group.setExclusive(True)
        self._mode_actions: dict[CaptureMode, QAction] = {}
        for mode, label in _MODE_LABELS.items():
            act = QAction(label, self.menu, checkable=True)
            act.triggered.connect(lambda _=False, m=mode: self.set_capture_mode(m))
            self._mode_group.addAction(act)
            self.mode_menu.addAction(act)
            self._mode_actions[mode] = act
        self._refresh_mode_checks()

        self.menu.addSeparator()

        self.act_doc = QAction("Generate .docx…", self.menu)
        self.act_doc.triggered.connect(self.generate_doc)
        self.menu.addAction(self.act_doc)

        self.act_auto_doc = QAction("Generate .docx when recording stops",
                                    self.menu, checkable=True)
        self.act_auto_doc.setChecked(self.auto_doc)
        self.act_auto_doc.toggled.connect(self.set_auto_doc)
        self.menu.addAction(self.act_auto_doc)

        # Rebuilt each time it opens: templates are just files in a folder, so
        # one dropped in while the app runs should show up without a restart.
        self.template_menu = self.menu.addMenu("Template")
        self.template_menu.aboutToShow.connect(self._rebuild_template_menu)
        self._rebuild_template_menu()

        self.ai_menu = self.menu.addMenu("AI")
        self.act_ai = QAction("Improve the wording", self.ai_menu, checkable=True)
        self.act_ai.setChecked(self.ai_enabled)
        self.act_ai.toggled.connect(self.set_ai_enabled)
        self.ai_menu.addAction(self.act_ai)
        self.act_ai_settings = QAction("Backend…", self.ai_menu)
        self.act_ai_settings.triggered.connect(self._configure_ai)
        self.ai_menu.addAction(self.act_ai_settings)

        self.menu.addSeparator()
        self.act_log = QAction("Open log", self.menu)
        self.act_log.triggered.connect(self._open_log)
        self.menu.addAction(self.act_log)
        self._refresh_ai_title()

        self.act_open = QAction("Open captures folder", self.menu)
        self.act_open.triggered.connect(self._open_captures)
        self.menu.addAction(self.act_open)

        self.act_help = QAction("?", self.menu)
        self.act_help.setToolTip(DOCS_URL)
        self.act_help.triggered.connect(self._open_help)
        self.menu.addAction(self.act_help)

        self.menu.addSeparator()

        self.act_quit = QAction("Quit", self.menu)
        self.act_quit.triggered.connect(self.quit)
        self.menu.addAction(self.act_quit)

        self.tray.setContextMenu(self.menu)

    def _report_menu(self) -> None:
        """Report mode: Stop and Cancel, nothing else to choose or open."""
        for action in self.menu.actions():
            action.setVisible(False)
        self.act_stop.setText("Stop and describe the problem")
        self.act_stop.setVisible(True)
        self.act_cancel = QAction("Cancel the report", self.menu)
        self.act_cancel.triggered.connect(self.cancel_report)
        self.menu.addAction(self.act_cancel)

    def cancel_report(self) -> None:
        """Stop without handing anything over; the recording stays on disk."""
        if self._counting:
            self._countdown.stop()
            self._counting = False
        session_dir = None
        if self._recording and self._recorder is not None:
            session_dir = self._recorder.session_dir
            self._recorder.stop()
            self._recording = False
        self._reset_idle()
        kept = f"The recording is kept in {session_dir}." if session_dir else "Nothing was recorded."
        self._notify("Report cancelled", kept)
        self._end_report()

    def _end_report(self) -> None:
        """Report mode is one recording: once it is handed over (or not), quit."""
        self.quit()

    @staticmethod
    def _delay_label(secs: int) -> str:
        return "No delay" if secs == 0 else f"{secs} seconds"

    def _refresh_delay_checks(self) -> None:
        # tick the matching preset; if the delay is custom, none are ticked
        for secs, act in self._delay_actions.items():
            act.setChecked(secs == self.start_delay)
        self.delay_menu.setTitle(f"Start delay ({self.start_delay}s)")

    # ------------------------------------------------------------------ #
    # delay setting
    # ------------------------------------------------------------------ #
    def set_delay(self, secs: int) -> None:
        self.start_delay = max(0, int(secs))
        self.settings.setValue("start_delay", self.start_delay)
        self._refresh_delay_checks()

    def _ask_custom_delay(self) -> None:
        value, ok = QInputDialog.getInt(
            None, "MultyCapture — start delay",
            "Seconds to wait before recording begins:",
            self.start_delay, 0, 600, 1,
        )
        if ok:
            self.set_delay(value)

    def _refresh_mode_checks(self) -> None:
        for mode, act in self._mode_actions.items():
            act.setChecked(mode == self.capture_mode)
        self.mode_menu.setTitle(f"Recording mode ({_MODE_LABELS[self.capture_mode]})")

    def set_capture_mode(self, mode: CaptureMode) -> None:
        self.capture_mode = CaptureMode(mode)
        self.settings.setValue("capture_mode", self.capture_mode.value)
        self._refresh_mode_checks()

    def set_auto_doc(self, on: bool) -> None:
        self.auto_doc = bool(on)
        self.settings.setValue("auto_doc", self.auto_doc)

    # ------------------------------------------------------------------ #
    # template setting
    # ------------------------------------------------------------------ #
    def _rebuild_template_menu(self) -> None:
        self.template_menu.clear()
        self._template_group = QActionGroup(self.template_menu)
        self._template_group.setExclusive(True)

        def entry(text: str, mode: str, path: Optional[str] = None) -> None:
            act = QAction(text, self.template_menu, checkable=True)
            act.setChecked(
                self.template_mode == mode
                and (mode != _FILE or self.template_file == path)
            )
            act.triggered.connect(
                lambda _=False, m=mode, p=path: self.set_template(m, p)
            )
            self._template_group.addAction(act)
            self.template_menu.addAction(act)

        entry("Ask every time", _ASK)
        entry("Blank document", _BLANK)

        found = templates.available()
        if found:
            self.template_menu.addSeparator()
            for path in found:
                entry(templates.label(path), _FILE, str(path))

        self.template_menu.addSeparator()
        act_open = QAction("Open templates folder…", self.template_menu)
        act_open.triggered.connect(self._open_templates)
        self.template_menu.addAction(act_open)

        self.template_menu.setTitle(f"Template ({self._template_label()})")

    def _template_label(self) -> str:
        if self.template_mode == _BLANK:
            return "blank document"
        if self.template_mode == _FILE and self.template_file:
            return templates.label(Path(self.template_file))
        return "ask every time"

    def set_template(self, mode: str, path: Optional[str] = None) -> None:
        self.template_mode = mode
        self.template_file = path
        self.settings.setValue("template_mode", mode)
        self.settings.setValue("template_file", path or "")
        self.template_menu.setTitle(f"Template ({self._template_label()})")

    def _resolve_template(self) -> tuple[bool, Optional[str]]:
        """Decide the template. Returns ``(go ahead, template or None)``.

        The rule is the same on both routes to a document: a configured
        template is used without asking, and no configured template means the
        question gets asked.
        """
        if self.template_mode == _BLANK or self.report:
            return True, None
        if self.template_mode == _FILE and self.template_file:
            if Path(self.template_file).is_file():
                return True, self.template_file
            # Configured template has since been deleted or renamed. Don't fail
            # the document over it — fall through and ask.
            self._notify(
                "Template not found",
                f"{Path(self.template_file).name} is gone — pick another.",
                QSystemTrayIcon.Warning,
            )
        return ask_template(templates.available())

    def _open_templates(self) -> None:
        webbrowser.open(paths.ensure(paths.templates_dir()).as_uri())

    def _open_log(self) -> None:
        """Show the log, which is where a failed rewrite left its reply."""
        target = logs.log_file()
        if not target.exists():
            self._notify("No log yet", "Nothing has been written to it.")
            return
        self._open_in_editor(str(target))

    # ------------------------------------------------------------------ #
    # AI setting
    # ------------------------------------------------------------------ #
    def _refresh_ai_title(self) -> None:
        label = next(
            (lbl for pid, lbl, _ in providers.CATALOG if pid == self.ai_provider),
            self.ai_provider,
        )
        self.ai_menu.setTitle(f"AI ({label})" if self.ai_enabled else "AI (off)")

    def set_ai_enabled(self, on: bool) -> None:
        self.ai_enabled = bool(on)
        self.settings.setValue("ai_enabled", self.ai_enabled)
        self._refresh_ai_title()

    def _configure_ai(self) -> None:
        saved, values = ai_dialog.ask_settings(
            self.ai_provider, self.ai_model, self.ai_base_url
        )
        if not saved:
            return
        self.ai_provider = values["provider"]
        self.ai_model = values["model"]
        self.ai_base_url = values["base_url"]
        for key, value in (
            ("ai_provider", self.ai_provider),
            ("ai_model", self.ai_model),
            ("ai_base_url", self.ai_base_url),
        ):
            self.settings.setValue(key, value)

        # The key is the one thing that does not go into settings.
        if values["api_key"]:
            try:
                credentials.store(self.ai_provider, values["api_key"])
            except RuntimeError as exc:
                self._notify("Could not store the key", str(exc),
                             QSystemTrayIcon.Warning)
        self._refresh_ai_title()

    def _resolve_rewrite(self, session_dir: str):
        """Build the rewording pass, asking the user to confirm the wording.

        Returns ``(go ahead, callable or None)``. The dialog runs here, on the
        UI thread, before any worker starts — a dialog cannot be opened from
        the thread that generates the document.
        """
        if not self.ai_enabled:
            return True, None

        try:
            reader = SessionReader(session_dir)
            session = reader.load_session()
            # Counting steps needs no screenshots, so this is cheap enough to
            # do here just to tell the user how much is about to be sent.
            from ..generate.condense import condense
            step_count = len(condense(session, reader.events()))
        except Exception:
            step_count = 0

        # Built before the dialog, because only the configured instance knows
        # whether the text actually stays on this machine: Ollama pointed at
        # another box on the network is not local, whatever the menu says.
        provider = providers.build(
            self.ai_provider,
            model=self.ai_model or None,
            api_key=credentials.get(self.ai_provider),
            base_url=self.ai_base_url or None,
        )

        entry = next(
            (e for e in providers.CATALOG if e[0] == self.ai_provider), None
        )
        label = entry[1] if entry else self.ai_provider
        local = bool(getattr(provider, "is_local", False))

        proceed, instructions, remember = ai_dialog.ask(
            self.ai_prompt, step_count, label, local
        )
        if not proceed:
            return False, None
        if remember:
            self.ai_prompt = instructions
            self.settings.setValue("ai_prompt", instructions)

        def rewrite(step_list, label_map) -> None:
            # Never raises: a document with the original wording beats no
            # document at all, so a failed or rejected rewrite is reported
            # afterwards and the steps are left as they were. What the model
            # actually replied goes to the log — see multycapture.logs.
            try:
                ai_rewrite.improve(provider, instructions, step_list, label_map)
            except (providers.ProviderError, ai.RewriteRejected) as exc:
                self._ai_warning = f"{exc} (see the log)"
            except Exception as exc:  # unforeseen failure
                logs.get("ai").exception("rewrite failed unexpectedly")
                self._ai_warning = f"AI rewrite failed: {exc} (see the log)"

        return True, rewrite

    # ------------------------------------------------------------------ #
    # recording lifecycle
    # ------------------------------------------------------------------ #
    def start_recording(self) -> None:
        if self._recording or self._counting:
            return
        self.act_start.setEnabled(False)
        self.act_stop.setEnabled(True)
        self.mode_menu.setEnabled(False)
        if self.start_delay <= 0:
            self._begin()
            return
        self._counting = True
        self._remaining = self.start_delay
        self._update_countdown_icon()
        # Given a life shorter than the countdown: a notification is drawn on
        # the very screen that is about to be photographed. The hotkey is named
        # here so stopping needs neither the menu nor a second popup.
        self._notify(
            "Recording",
            f"Starting in {self._remaining}s — Ctrl+Alt+Q stops it",
            timeout_ms=max(1000, (self.start_delay - 1) * 1000),
        )
        self._countdown.start()

    def _tick(self) -> None:
        self._remaining -= 1
        if self._remaining > 0:
            self._update_countdown_icon()
        else:
            self._countdown.stop()
            self._counting = False
            self._begin()

    def _begin(self) -> None:
        try:
            self._recorder = Recorder(root=self.root, config=CaptureConfig(mode=self.capture_mode))
            self._recorder.start()
        except Exception as exc:  # platform error, etc.
            self._recording = False
            self._reset_idle()
            self._notify("MultyCapture — could not start", str(exc),
                         QSystemTrayIcon.Critical)
            if self.report:
                self._end_report()
            return
        self._recording = True
        self.tray.setIcon(self._icon(_RECORDING))
        # No popup here. This one spent four seconds on top of the user's work
        # and appeared in the first three screenshots of every recording. The
        # red icon and the tooltip say the same thing without being in shot.
        self.tray.setToolTip("MultyCapture — recording")

    def stop_recording(self) -> None:
        # cancel a pending countdown
        if self._counting:
            self._countdown.stop()
            self._counting = False
            self._reset_idle()
            self._notify("Cancelled", "Recording did not start.")
            if self.report:
                self._end_report()
            return
        if not self._recording or self._recorder is None:
            self._reset_idle()
            return
        count = self._recorder.event_count
        session_dir = self._recorder.session_dir
        self._recorder.stop()
        self._recording = False
        self._reset_idle()
        self._recording_over(session_dir, count, "Recording stopped")

    def _recording_over(self, session_dir, count: int, title: str) -> None:
        """Everything that follows a recording, however it was stopped."""
        self._notify(title, f"{count} events saved to {session_dir}")
        if self.report:
            description = report_dialog.ask(count, description=self._description)
            if description is None:
                self._notify("Report cancelled", f"The recording is kept in {session_dir}.")
                self._end_report()
                return
            self._description = description
        document_coming = self._maybe_auto_doc(session_dir, count)
        if not self.on_finish:
            return
        if document_coming:
            # handed over by _check_doc_result, with the document
            self._finish_pending = (str(session_dir), count)
        else:
            self._run_finish(str(session_dir), count, None)

    def _run_finish(self, session_dir: str, count: int, document: Optional[str]) -> None:
        """Start the finish action; a failure is told, never raised."""
        try:
            finish.run(self.on_finish, session_dir, count, document, self.context,
                       self._description)
        except finish.FinishActionError as exc:
            self._notify("Could not hand the recording over", str(exc),
                         QSystemTrayIcon.Warning)
        if self.report:
            self._end_report()

    def _reset_idle(self) -> None:
        self.tray.setIcon(self._icon(_IDLE))
        self.tray.setToolTip("MultyCapture — idle")
        self.act_start.setEnabled(True)
        self.act_stop.setEnabled(False)
        self.mode_menu.setEnabled(True)

    def _suspend_capture(self) -> None:
        if self._recording and self._recorder is not None:
            # The click that opened this menu was on the panel, not on us, so
            # the recorder wrote it as the user's own. Take it back first.
            self._recorder.discard_last_click()
            self._recorder.suspend()

    def _resume_capture(self) -> None:
        if self._recording and self._recorder is not None:
            self._recorder.resume()

    def _poll_state(self) -> None:
        # A menu that closed without aboutToHide — or a suspend left behind by
        # any other path — would silently record nothing for the rest of the
        # session. resume() is idempotent, so re-asserting it here is free.
        if (
            self._recording
            and self._recorder is not None
            and self._recorder.is_suspended
            and not self.menu.isVisible()
        ):
            self._recorder.resume()

        # detect a stop that came from the recorder's own hotkey
        if self._recording and self._recorder is not None and not self._recorder.is_running:
            count = self._recorder.event_count
            session_dir = self._recorder.session_dir
            self._recording = False
            self._reset_idle()
            self._recording_over(session_dir, count, "Recording stopped (hotkey)")
        self._check_doc_result()

    # ------------------------------------------------------------------ #
    # docx generation (off the UI thread)
    # ------------------------------------------------------------------ #
    def generate_doc(self) -> None:
        """Ask where the document should go, then build it there and open it."""
        if self._doc_thread and self._doc_thread.is_alive():
            self._notify("Please wait", "A document is already being generated.")
            return
        try:
            session_dir = Path(SessionReader.latest(self.root).dir)
        except FileNotFoundError:
            self._notify("No sessions", "Record something first.",
                         QSystemTrayIcon.Warning)
            return

        # What to build on, then where to put it.
        proceed, template = self._resolve_template()
        if not proceed:
            return  # cancelled at the template step

        proceed, rewrite = self._resolve_rewrite(str(session_dir))
        if not proceed:
            return  # cancelled at the wording step

        # Ask first, build second: the .docx is assembled straight into the
        # chosen folder rather than written somewhere else and moved.
        start_at = self._last_doc_dir or str(paths.ensure(paths.documents_dir()))
        folder = QFileDialog.getExistingDirectory(
            None, "MultyCapture — save the document in…", start_at,
        )
        if not folder:
            return  # cancelled
        self._last_doc_dir = folder
        self.settings.setValue("last_doc_dir", folder)

        # the session directory is named for the session id
        out = Path(folder) / f"{session_dir.name}.docx"
        self._start_doc_job(str(session_dir), str(out), template, rewrite)

    def _maybe_auto_doc(self, session_dir, count: int) -> bool:
        """Generate and open a document for a just-finished recording.

        Returns whether a document is on its way.
        """
        if not self.auto_doc:
            return False
        if count <= 0:
            # nothing was captured; an empty document is worse than none
            self._notify("Nothing captured", "No events recorded, so no document.")
            return False
        proceed, template = self._resolve_template()
        if not proceed:
            return False  # cancelled at the template step
        proceed, rewrite = self._resolve_rewrite(str(session_dir))
        if not proceed:
            return False  # cancelled at the wording step
        return self._start_doc_job(str(session_dir), None, template, rewrite)

    def _start_doc_job(
        self, session_dir: str, out_path: Optional[str],
        template: Optional[str] = None, rewrite=None,
    ) -> bool:
        """Build a .docx on a worker thread; return whether it started.

        ``out_path`` of ``None`` sends it to the user's documents folder.
        """
        if self._doc_thread and self._doc_thread.is_alive():
            self._notify("Please wait", "A document is already being generated.")
            return False
        self._notify("Generating .docx", "This can take a moment…")

        def worker():
            try:
                from ..generate import generate_docx
                out = generate_docx(
                    session_dir, out_path, template=template, rewrite=rewrite
                )
                # a report's document goes to the finish action, not to the editor
                self._doc_result = (True, str(out), not self.report)
            except Exception as exc:
                self._doc_result = (False, str(exc), False)

        self._doc_thread = threading.Thread(target=worker, daemon=True)
        self._doc_thread.start()
        return True

    def _check_doc_result(self) -> None:
        if self._doc_result is None:
            return
        ok, payload, open_when_done = self._doc_result
        self._doc_result = None
        if ok:
            warning, self._ai_warning = self._ai_warning, None
            if warning:
                # The document exists; only the rewording didn't happen.
                self._notify("Document ready (original wording)", warning,
                             QSystemTrayIcon.Warning)
            else:
                self._notify("Document ready", payload)
            if open_when_done:
                self._open_in_editor(payload)
        else:
            self._notify("Generation failed", payload, QSystemTrayIcon.Critical)
        if self._finish_pending is not None:
            # The finish action waited for this document; without it, the
            # recording is still worth handing over.
            session_dir, count = self._finish_pending
            self._finish_pending = None
            self._run_finish(session_dir, count, payload if ok else None)

    def _open_in_editor(self, path: str) -> None:
        """Hand the file to whatever the desktop uses for .docx."""
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # noqa: SIM115 - Windows-only API
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as exc:  # no handler registered, xdg-open missing, …
            # the document exists either way, so this is not a failure
            webbrowser.open(Path(path).as_uri())
            self._notify("Could not open the document", str(exc),
                         QSystemTrayIcon.Warning)

    # ------------------------------------------------------------------ #
    # misc
    # ------------------------------------------------------------------ #
    def _open_help(self) -> None:
        """Open the user guide in the browser.

        The guide lives on the web rather than in the installed files: it is
        the one document that has to be readable when the application will not
        start — a Wayland session, a bundle that refuses to run — and a local
        copy is no use then.
        """
        try:
            opened = webbrowser.open(DOCS_URL)
        except Exception:      # no browser, no DISPLAY, a broken BROWSER var
            opened = False
        if not opened:
            # Not a failure worth an error icon: show the address so it can be
            # typed or copied somewhere else.
            self._notify("Documentation", DOCS_URL, QSystemTrayIcon.Warning)

    def _open_captures(self) -> None:
        path = Path(self.root).resolve()
        path.mkdir(parents=True, exist_ok=True)
        webbrowser.open(path.as_uri())

    def _on_activated(self, reason) -> None:
        # left-click toggles start/stop for convenience
        if reason == QSystemTrayIcon.Trigger:
            if self._recording and self._recorder is not None:
                # The click that stopped the recording is not part of it.
                self._recorder.discard_last_click()
            if self._recording or self._counting:
                self.stop_recording()
            elif not self.report:
                # a report is one recording: a click while its description is
                # asked must not start another
                self.start_recording()

    def quit(self) -> None:
        if self._recording and self._recorder is not None:
            self._recorder.stop()
        self.tray.hide()
        QApplication.instance().quit()

    def _notify(self, title: str, msg: str, icon=QSystemTrayIcon.Information,
                timeout_ms: int = notify.DEFAULT_TIMEOUT_MS) -> None:
        """Say something, without costing the icon or landing in a screenshot.

        The tooltip always carries it. The popup goes through the notification
        service directly on Linux: routing it through the tray icon there puts
        the item into NeedsAttention and the panel replaces our mark with
        ``dialog-information`` permanently. See :mod:`.notify`.

        While a recording is live there is no popup at all. Whatever we draw on
        the screen is drawn on the screen being photographed, and it belongs to
        us rather than to the procedure being documented. This is a guard on
        every message rather than on the one that caused it, because the next
        one added would have been in shot too.
        """
        self.tray.setToolTip(f"{title} — {msg}")

        if self._recording:
            return
        if notify.send(title, msg, timeout_ms):
            return
        if notify.uses_tray_message() and QSystemTrayIcon.supportsMessages():
            self.tray.showMessage(title, msg, icon, timeout_ms)

    # ------------------------------------------------------------------ #
    # icons (drawn per state — see .tray_icon)
    # ------------------------------------------------------------------ #
    def _update_countdown_icon(self) -> None:
        self.tray.setIcon(self._icon(_COUNTDOWN, text=str(self._remaining)))
        self.tray.setToolTip(f"MultyCapture — starting in {self._remaining}s")

    @staticmethod
    def _icon(color: str, text: Optional[str] = None) -> QIcon:
        """The camera mark tinted for the current state.

        Idle is blue, counting down amber with the seconds in the lens, and
        recording red — so the state reads at a glance without a tooltip.
        """
        return tray_icon.build(color, text)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="mc-tray", description="MultyCapture tray")
    finish.add_arguments(parser)
    parser.add_argument(
        "--report", action="store_true",
        help="record one problem report for the --on-finish program, then quit",
    )
    parser.add_argument(
        "--description", metavar="TEXT", default="",
        help="with --report: what the user already wrote about the problem",
    )
    # Qt takes options of its own (-style, -platform …): leave them to it.
    args, qt_args = parser.parse_known_args(sys.argv[1:] if argv is None else argv)

    app = QApplication.instance() or QApplication([sys.argv[0], *qt_args])
    app.setQuitOnLastWindowClosed(False)  # tray-only app, no windows

    try:
        context = finish.read_context(args.context) if args.context else None
    except finish.FinishActionError as exc:
        QMessageBox.critical(None, "MultyCapture", str(exc))
        return 2
    if args.report and not args.on_finish:
        QMessageBox.critical(None, "MultyCapture",
                             "A report needs --on-finish: the program that sends it.")
        return 2

    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, "MultyCapture",
                             "No system tray is available on this system.")
        return 1

    tray = TrayApp(on_finish=args.on_finish, context=context,  # noqa: F841 - kept alive by the event loop
                   report=args.report, description=args.description)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
