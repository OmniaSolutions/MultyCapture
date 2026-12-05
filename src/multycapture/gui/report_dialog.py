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
