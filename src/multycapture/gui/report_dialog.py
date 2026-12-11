"""The "describe the problem" question asked when a report recording stops.

Kept out of :mod:`.tray`, like the template chooser, so it can be exercised
without standing up a tray icon.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout,
)


PRIVACY_NOTICE = (
    "What Send sends: the screenshot of the whole screen taken at every "
    "action, the text typed while recording (a password too, if one was "
    "typed) and this description. The program that asked for the report may "
    "add its own logs and information about this computer. Cancel sends "
    "nothing: the recording stays on this computer."
)


class ReportDialog(QDialog):
    """A few lines on what went wrong, then Send or Cancel.

    The text may stay empty: the recording, and whatever the program that
    asked for the report put in its context, may say enough on their own.
    """

    def __init__(self, event_count: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("MultyCapture — report a problem")
        self.setMinimumWidth(460)
        # Asked right after the recording stopped: it must not open behind
        # the application the user was just working in.
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)

        layout = QVBoxLayout(self)
        # events, not the steps of the document: those are condensed later
        actions = "1 action was" if event_count == 1 else f"{event_count} actions were"
        intro = QLabel(
            f"{actions} recorded. Describe the problem: what you were doing, "
            "what you expected and what happened instead."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("What went wrong?")
        layout.addWidget(self.text)

        # What leaves the computer, said before Send (Matteo, 2026-12-11).
        # Nothing filters the recording: a password typed while it ran is in
        # it. The program the report is handed to (finish) decides what it
        # adds; OmniaProblemReport adds its logs and the system's events.
        self.privacy = QLabel(PRIVACY_NOTICE)
        self.privacy.setObjectName("privacy")
        self.privacy.setWordWrap(True)
        layout.addWidget(self.privacy)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self)
        buttons.button(QDialogButtonBox.Ok).setText("Send")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.text.setFocus()

    def description(self) -> str:
        return self.text.toPlainText().strip()


def ask(event_count: int, parent=None) -> Optional[str]:
    """The user's description, or ``None`` when the report was cancelled."""
    dialog = ReportDialog(event_count, parent)
    dialog.raise_()
    dialog.activateWindow()
    if dialog.exec() != QDialog.Accepted:
        return None
    return dialog.description()
