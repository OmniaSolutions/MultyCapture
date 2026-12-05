"""Hand a finished recording to another program.

When a recording is over, MultyCapture can start a program of the user's
choosing — the *finish action* — and tell it where everything is. It writes
``finish.json`` (the *manifest*) into the session folder and starts the
program with the manifest's path as its only argument, then lets it run on its
own: MultyCapture neither waits for it nor reads what it does.

The program is separate on purpose. It may be closed source while MultyCapture
is GPL, written in any language, and built by any tool; a crash in it cannot
take the recorder down; and a frozen MultyCapture could not import a Python
plugin installed beside it anyway. The manifest is the whole contract, and its
fields are specified in ``docs/CAPTURE_SPEC.md``.

``context`` is passed through untouched: whoever starts MultyCapture (a program
that wants its users to report a problem, say) puts there what the finish
action needs to know — product, version, the error being reported — and
MultyCapture never reads it.

No Qt here: the tray and the CLI both use it.
"""

from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from . import logs
from ._version import VERSION

#: The manifest's file name, inside the session folder.
MANIFEST_NAME = "finish.json"

#: Raised when a field changes meaning or goes; a new field leaves it alone.
MANIFEST_VERSION = 1


class FinishActionError(Exception):
    """The finish action could not be started, or its context not read."""


def add_arguments(parser) -> None:
    """``--on-finish`` and ``--context``: the same options on ``mc record``, ``mc tray`` and ``mc-tray``."""
    parser.add_argument(
        "--on-finish", metavar="PROGRAM", default=None,
        help="when a recording is over, start PROGRAM with the path of the "
             "session's finish.json as its only argument",
    )
    parser.add_argument(
        "--context", metavar="FILE", default=None,
        help="a JSON object put as it is into finish.json, for the --on-finish program",
    )


def read_context(path: str | os.PathLike) -> dict[str, Any]:
    """The JSON object in ``path``, for the manifest's ``context``.

    Raises :class:`FinishActionError` when the file cannot be read or does not
    hold a JSON object: a context that silently became ``{}`` would send a
    report without the very facts it was started to carry.
    """
    try:
        with open(path, encoding="utf-8") as stream:
            value = json.load(stream)
    except (OSError, ValueError) as exc:
        raise FinishActionError(f"cannot read the context file {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise FinishActionError(f"the context file {path} does not hold a JSON object")
    return value


def build_manifest(
    session_dir: str | os.PathLike,
    event_count: int,
    document: Optional[str | os.PathLike] = None,
    context: Optional[dict[str, Any]] = None,
    description: str = "",
) -> dict[str, Any]:
    """What the finish action is told about the recording; every path absolute.

    ``description`` is what the user wrote about the problem (``mc report``).
    """
    session = Path(session_dir).resolve()
    return {
        "manifest_version": MANIFEST_VERSION,
        "app": "MultyCapture",
        "app_version": VERSION,
        "finished_at": datetime.datetime.now().isoformat(),
        "session_dir": str(session),
        "session_json": str(session / "session.json"),
        "events_jsonl": str(session / "events.jsonl"),
        "shots_dir": str(session / "shots"),
        "event_count": int(event_count),
        "document": str(Path(document).resolve()) if document else None,
        "log": str(logs.log_file()),
        "context": dict(context) if context else {},
        "description": description or "",
    }


def write_manifest(session_dir: str | os.PathLike, manifest: dict[str, Any]) -> Path:
    """Write ``finish.json`` into the session folder; return its path."""
    path = Path(session_dir) / MANIFEST_NAME
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def _detached() -> dict[str, Any]:
    """Popen options so the program outlives MultyCapture and shares nothing."""
    options: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform.startswith("win"):
        options["creationflags"] = (subprocess.CREATE_NEW_PROCESS_GROUP
                                    | subprocess.DETACHED_PROCESS)
    else:
        options["start_new_session"] = True
    return options


def run(
    command: str | os.PathLike,
    session_dir: str | os.PathLike,
    event_count: int,
    document: Optional[str | os.PathLike] = None,
    context: Optional[dict[str, Any]] = None,
    description: str = "",
) -> Path:
    """Write the manifest and start ``command`` with its path; return the path.

    ``command`` is the program itself, not a command line: a path with spaces
    in it (``C:\\Program Files\\…``) needs no quoting, and nothing is ever
    handed to a shell. Raises :class:`FinishActionError` when it cannot start.
    """
    log = logs.get("finish")
    manifest = build_manifest(session_dir, event_count, document, context, description)
    try:
        path = write_manifest(session_dir, manifest)
    except OSError as exc:
        log.exception("writing %s failed", MANIFEST_NAME)
        raise FinishActionError(f"cannot write {MANIFEST_NAME}: {exc}") from exc
    try:
        subprocess.Popen([os.fspath(command), str(path)], **_detached())
    except OSError as exc:
        log.error("cannot start the finish action %s: %s", command, exc)
        raise FinishActionError(f"cannot start {command}: {exc}") from exc
    log.info("finish action %s started with %s", command, path)
    return path
