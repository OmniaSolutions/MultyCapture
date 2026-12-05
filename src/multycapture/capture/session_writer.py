"""Writes a capture session to disk per docs/CAPTURE_SPEC.md.

Layout produced::

    <root>/session_<YYYYMMDD_HHMMSS>/
        session.json      (written on start, rewritten on close with totals)
        events.jsonl       (appended, one JSON object per line)
        shots/NNNNNN.png

The writer owns the ``seq`` counter and screenshot filenames so they always stay
in lock-step. It is deliberately dumb: it does not know how events are produced,
only how they are persisted.

The recorder hands events over with :meth:`SessionWriter.submit`, from inside
the input hook, and a thread of the writer's own encodes the PNG and appends the
line. Saving a screenshot took 214-334 ms on a VM, and Windows silently removes
a low-level hook that takes more than a second. Lines are written in submission
order; :meth:`SessionWriter.flush` waits for everything submitted so far.
"""

from __future__ import annotations

import json
import os
import queue
import threading
from pathlib import Path
from typing import Callable, Optional, TYPE_CHECKING

from .. import logs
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
        self._queue: queue.Queue = queue.Queue()
        self._worker: Optional[threading.Thread] = None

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
        self._worker = threading.Thread(
            target=self._drain, name="multycapture-writer", daemon=True
        )
        self._worker.start()
        return self

    def close(self) -> None:
        if self._worker is not None:
            self._queue.put(None)           # after everything already submitted
            self._worker.join()
            self._worker = None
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

    def submit(
        self,
        event: Event,
        image: Optional["Image"] = None,
        before_write: Optional[Callable[[Event], None]] = None,
    ) -> None:
        """Persist ``event`` on the writer thread; return at once.

        ``image`` becomes the event's screenshot; if saving it fails the event
        is still written, with ``screenshot`` null. ``before_write`` runs on the
        writer thread first, for work that can finish the event but must not
        hold up the hook.
        """
        self._queue.put((event, image, before_write))

    def flush(self) -> None:
        """Block until every submitted event is on disk."""
        if self._worker is not None:
            self._queue.join()

    def _drain(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                event, image, before_write = item
                if before_write is not None:
                    try:
                        before_write(event)
                    except Exception:
                        logs.get("capture").exception("finishing event %d failed", event.seq)
                if image is not None:
                    try:
                        event.screenshot = self.save_shot(image, event.seq)
                    except Exception:
                        event.screenshot = None     # the event is recorded anyway
                self.append_event(event)
            except Exception:
                # One lost event, logged; a dead worker would lose all the rest.
                logs.get("capture").exception("writing an event failed")
            finally:
                self._queue.task_done()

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
        """The most recent event written, while it can still be taken back.

        One still on the writer thread is not here yet: :meth:`flush` first.
        """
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
        self.flush()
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
