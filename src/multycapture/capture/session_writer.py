"""Writes a capture session to disk per docs/CAPTURE_SPEC.md.

Layout produced::

    <root>/session_<YYYYMMDD_HHMMSS>/
        session.json      (written on start, rewritten on close with totals)
        events.jsonl       (appended, one JSON object per line)
        shots/NNNNNN.png

The writer owns the ``seq`` counter and screenshot filenames so they always stay
in lock-step. It is deliberately dumb: it does not know how events are produced,
only how they are persisted.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional, TYPE_CHECKING

from ..model import Event, Session

if TYPE_CHECKING:
    from PIL.Image import Image


class SessionWriter:
    def __init__(self, session: Session, root: os.PathLike | str) -> None:
        self.session = session
        self.dir = Path(root) / session.id
        self.shots_dir = self.dir / "shots"
        self._events_fh = None
        self._seq = 0
        # Enough to take the last line back: its size in bytes, and the event it
        # held. Counted rather than read from tell(), which returns an opaque
        # cookie on a text file and is not a byte offset to truncate to.
        self._bytes_written = 0
        self._last_line_bytes = 0
        self._last_event: Optional[Event] = None

    # ------------------------------------------------------------------ #
    # lifecycle
    # ------------------------------------------------------------------ #
    def open(self) -> "SessionWriter":
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        self._write_session_json()
        # line-buffered append so each event hits disk promptly (crash-safe).
        events = self.dir / "events.jsonl"
        # From the file's size, not from zero: the mode is append, and a writer
        # opened over an existing file would otherwise truncate away somebody
        # else's events the first time one of ours was taken back.
        self._bytes_written = events.stat().st_size if events.exists() else 0
        self._events_fh = open(events, "a", encoding="utf-8", buffering=1)
        return self

    def close(self) -> None:
        if self._events_fh is not None:
            self._events_fh.flush()
            os.fsync(self._events_fh.fileno())
            self._events_fh.close()
            self._events_fh = None
        # rewrite session.json with end time + total, from model state.
        self._write_session_json()

    def __enter__(self) -> "SessionWriter":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ #
    # writing
    # ------------------------------------------------------------------ #
    def next_seq(self) -> int:
        """Reserve and return the next sequence number."""
        self._seq += 1
        return self._seq

    def shot_path_for(self, seq: int) -> Path:
        return self.shots_dir / f"{seq:06d}.png"

    def save_shot(self, image: "Image", seq: int) -> str:
        """Persist a screenshot for ``seq``; return its session-relative path."""
        path = self.shot_path_for(seq)
        image.save(path, format="PNG")
        return f"shots/{path.name}"

    def append_event(self, event: Event) -> None:
        """Append one event as a JSON line and update the running count."""
        assert self._events_fh is not None, "SessionWriter not open"
        line = json.dumps(event.to_dict(), ensure_ascii=False) + "\n"
        self._events_fh.write(line)
        self._last_line_bytes = len(line.encode("utf-8"))
        self._bytes_written += self._last_line_bytes
        self._last_event = event
        self.session.event_count = event.seq

    @property
    def last_event(self) -> Optional[Event]:
        """The most recent event, while it can still be taken back."""
        return self._last_event

    def discard_last_event(self) -> Optional[Event]:
        """Unwrite the most recent event and delete its screenshot.

        For the click that operates MultyCapture itself. Clicking the tray icon
        does not change the active window, so nothing in the recorder can tell
        it from a click on the user's application -- the tray knows, but only a
        moment later, by which time the event and its screenshot are on disk.

        The sequence number is released too, so the next event takes it and the
        numbering stays contiguous with the screenshot filenames.
        """
        if self._last_event is None or self._events_fh is None:
            return None
        event = self._last_event
        self._last_event = None

        self._events_fh.flush()
        self._bytes_written -= self._last_line_bytes
        os.truncate(self._events_fh.fileno(), self._bytes_written)
        self._last_line_bytes = 0

        if event.screenshot:
            try:
                (self.dir / event.screenshot).unlink()
            except OSError:
                pass          # already gone, or never written: nothing to undo

        self._seq = event.seq - 1
        self.session.event_count = self._seq
        return event

    # ------------------------------------------------------------------ #
    # internals
    # ------------------------------------------------------------------ #
    def _write_session_json(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / "session.json.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.session.to_dict(), fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.dir / "session.json")  # atomic on Windows + POSIX
