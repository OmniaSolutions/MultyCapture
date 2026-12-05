"""Keys held during a click reach the sentence and survive the file.

A Ctrl+click and a click do different things in most applications, so the
step has to say which one the user did, and a run of each must not be merged
into one "Click (3×)".
"""

from __future__ import annotations

import datetime

from multycapture.generate import steps
from multycapture.generate.condense import condense
from multycapture.model import (
    ClickDetail, Event, EventType, MouseAction, MouseButton, Point, Rect,
    Session, WindowInfo,
)

_WINDOW = WindowInfo("Viewer", "chrome", 7, Rect(0, 0, 800, 600))


def _click(seq: int, keys: list[str], button=MouseButton.LEFT, at=(100, 100)) -> Event:
    return Event(
        seq=seq, t=seq * 0.5, ts=datetime.datetime.now().isoformat(),
        type=EventType.CLICK, screenshot=f"shots/{seq:06d}.png",
        mouse=Point(*at), monitor=0, window=_WINDOW, mouse_rel=None,
        detail=ClickDetail(button, MouseAction.DOWN, 1, keys),
    )


def _session() -> Session:
    return Session(id="s", created_at="2026-10-16T12:00:00", os="test", app_version="test")


def test_describe_puts_the_keys_in_front_of_the_verb():
    assert steps.describe(_click(1, ["ctrl"])) == "Ctrl+click in “Viewer”."
    assert steps.describe(_click(1, ["ctrl", "shift"], MouseButton.RIGHT)) == (
        "Ctrl+Shift+right-click in “Viewer”."
    )
    assert steps.describe(_click(1, ["b"])) == "B+click in “Viewer”."
    assert steps.describe(_click(1, [])) == "Click in “Viewer”."


def test_condense_keeps_a_keyed_click_apart_from_a_plain_one():
    out = condense(_session(), [_click(1, []), _click(2, ["ctrl"]), _click(3, [])])
    assert [s.instruction for s in out] == [
        "Click in “Viewer”.", "Ctrl+click in “Viewer”.", "Click in “Viewer”.",
    ]


def test_condense_still_merges_the_same_keyed_click():
    out = condense(_session(), [_click(1, ["shift"]), _click(2, ["shift"])])
    assert [s.instruction for s in out] == ["Shift+double-click in “Viewer”."]
    out = condense(_session(), [_click(i, ["shift"]) for i in (1, 2, 3)])
    assert [s.instruction for s in out] == ["Shift+click in “Viewer” (3×)."]


def test_condense_wording_of_plain_clicks_is_unchanged():
    assert [s.instruction for s in condense(_session(), [_click(1, []), _click(2, [])])] == [
        "Double-click in “Viewer”."
    ]
    right = [_click(i, [], MouseButton.RIGHT) for i in (1, 2)]
    assert [s.instruction for s in condense(_session(), right)] == [
        "Right-click in “Viewer” (2×)."
    ]


def test_keys_round_trip_and_an_older_file_reads_as_none_held():
    detail = ClickDetail(MouseButton.LEFT, MouseAction.DOWN, 1, ["ctrl", "b"])
    assert ClickDetail.from_dict(detail.to_dict()) == detail
    old = {"button": "left", "action": "down", "click_count": 1}
    assert ClickDetail.from_dict(old).keys == []
