"""The mark left on a screenshot must say which mouse button did the work.

A ring alone tells a reader where something happened, not what. These tests
pin the two halves of that: the mapping from an event to a glyph name, which is
what keeps the picture and the sentence agreeing, and the drawing itself —
that a glyph is actually painted, beside the ring rather than over it, and that
an awkward click near an edge neither raises nor falls off the image.
"""

from __future__ import annotations

import datetime

import pytest
from PIL import Image, ImageChops

from multycapture.generate import steps
from multycapture.generate.annotate import (
    MARKERS, highlight_point, prepare_for_doc,
)
from multycapture.model import (
    ClickDetail, Event, EventType, KeyDetail, MouseAction, MouseButton, Point,
    ScrollDetail, TypeDetail,
)


def _event(etype: EventType, detail) -> Event:
    return Event(
        seq=1,
        t=0.5,
        ts=datetime.datetime.now().isoformat(),
        type=etype,
        screenshot="shots/000001.png",
        mouse=Point(100, 100),
        monitor=0,
        window=None,
        mouse_rel=None,
        detail=detail,
    )


def _click(button: MouseButton) -> Event:
    return _event(EventType.CLICK, ClickDetail(button, MouseAction.DOWN, 1))


def _scroll(dx: int, dy: int) -> Event:
    return _event(EventType.SCROLL, ScrollDetail(dx, dy))


def _canvas(w: int = 400, h: int = 320) -> Image.Image:
    return Image.new("RGB", (w, h), (200, 205, 210))


# --------------------------------------------------------------------------- #
# event -> glyph name
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "button,expected",
    [(MouseButton.LEFT, "left"), (MouseButton.RIGHT, "right"), (MouseButton.MIDDLE, "middle")],
)
def test_a_click_is_marked_with_the_button_that_made_it(button, expected):
    assert steps.pointer_marker(_click(button)) == expected


@pytest.mark.parametrize(
    "dx,dy,expected",
    [(0, -1, "scroll_down"), (0, 1, "scroll_up"), (-1, 0, "scroll_right"), (1, 0, "scroll_left")],
)
def test_a_scroll_is_marked_with_its_direction(dx, dy, expected):
    assert steps.pointer_marker(_scroll(dx, dy)) == expected


def test_every_marker_the_mapping_produces_is_one_the_drawing_knows():
    events = [_click(b) for b in MouseButton] + [
        _scroll(0, -1), _scroll(0, 1), _scroll(-1, 0), _scroll(1, 0)
    ]
    for event in events:
        assert steps.pointer_marker(event) in MARKERS


def test_the_glyph_and_the_sentence_agree_about_the_direction():
    """Both come from scroll_direction; this is what stops them drifting apart."""
    for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
        event = _scroll(dx, dy)
        direction = steps.pointer_marker(event).split("_", 1)[1]
        assert f"Scroll {direction}" in steps.describe(event)


def test_events_with_no_mouse_gesture_get_no_glyph():
    assert steps.pointer_marker(_event(EventType.TYPE, TypeDetail("hello"))) is None
    assert steps.pointer_marker(_event(EventType.KEY, KeyDetail("s", ["ctrl"], "ctrl+s"))) is None


# --------------------------------------------------------------------------- #
# the drawing
# --------------------------------------------------------------------------- #

def _diff_box(a: Image.Image, b: Image.Image):
    return ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox()


def test_the_glyph_is_drawn_beside_the_ring_not_over_it():
    base = _canvas()
    plain = highlight_point(base, 200, 160)
    marked = highlight_point(base, 200, 160, "left")

    box = _diff_box(plain, marked)
    assert box is not None, "asking for a marker drew nothing"

    ring_radius = max(18, min(base.size) // 30)
    assert box[2] > 200 + ring_radius or box[3] > 160 + ring_radius, (
        "the glyph is inside the ring, where it hides what was clicked"
    )


def test_a_right_click_does_not_look_like_a_left_click():
    base = _canvas()
    left = highlight_point(base, 200, 160, "left")
    right = highlight_point(base, 200, 160, "right")
    assert _diff_box(left, right) is not None


def test_a_scroll_does_not_look_like_a_middle_click():
    base = _canvas()
    up = highlight_point(base, 200, 160, "scroll_up")
    down = highlight_point(base, 200, 160, "scroll_down")
    middle = highlight_point(base, 200, 160, "middle")
    assert _diff_box(up, down) is not None
    assert _diff_box(up, middle) is not None


@pytest.mark.parametrize("marker", MARKERS)
@pytest.mark.parametrize("point", [(5, 5), (395, 315), (5, 315), (395, 5), (200, 160)])
def test_a_click_in_any_corner_still_draws_inside_the_image(marker, point):
    """The glyph flips to the other side rather than being clipped away."""
    base = _canvas()
    marked = highlight_point(base, point[0], point[1], marker)

    assert marked.size == base.size
    box = _diff_box(base, marked)
    assert box is not None
    assert box[0] >= 0 and box[1] >= 0
    assert box[2] <= base.width and box[3] <= base.height


def test_an_unknown_marker_falls_back_to_the_ring_alone():
    """An event type added later must degrade, not raise."""
    base = _canvas()
    assert _diff_box(highlight_point(base, 200, 160), highlight_point(base, 200, 160, "drag")) is None


def test_an_image_too_small_for_a_glyph_keeps_its_ring():
    base = Image.new("RGB", (12, 10), (255, 255, 255))
    marked = highlight_point(base, 5, 5, "left")
    assert marked.size == base.size
    assert _diff_box(base, marked) is not None      # the ring is still drawn


def test_prepare_for_doc_carries_the_marker_into_the_encoded_image():
    base = _canvas(1000, 800)
    plain = prepare_for_doc(base, point=(500, 400)).getvalue()
    marked = prepare_for_doc(base, point=(500, 400), marker="right").getvalue()
    assert plain != marked


def test_prepare_for_doc_ignores_a_marker_with_no_point():
    base = _canvas(1000, 800)
    assert (
        prepare_for_doc(base, point=None).getvalue()
        == prepare_for_doc(base, point=None, marker="right").getvalue()
    )


# --------------------------------------------------------------------------- #
# keys held during a click
# --------------------------------------------------------------------------- #

def _keyed_click(keys: list[str], button: MouseButton = MouseButton.LEFT) -> Event:
    return _event(EventType.CLICK, ClickDetail(button, MouseAction.DOWN, 1, keys))


def test_the_held_keys_are_named_as_the_sentence_names_them():
    assert steps.pointer_keys(_keyed_click(["ctrl", "shift"])) == ["Ctrl", "Shift"]
    assert steps.pointer_keys(_keyed_click(["b"])) == ["B"]
    assert steps.pointer_keys(_click(MouseButton.LEFT)) == []
    assert steps.pointer_keys(_scroll(0, -1)) == []


def test_key_caps_are_drawn_beside_the_mouse():
    base = _canvas()
    mouse = highlight_point(base, 200, 160, "left")
    with_keys = highlight_point(base, 200, 160, "left", ["Ctrl"])

    box = _diff_box(mouse, with_keys)
    assert box is not None, "asking for key caps drew nothing"
    ring_radius = max(18, min(base.size) // 30)
    assert box[3] > 160 + ring_radius, "the caps are not under the mouse"


def test_different_keys_draw_different_caps():
    base = _canvas()
    ctrl = highlight_point(base, 200, 160, "left", ["Ctrl"])
    shift = highlight_point(base, 200, 160, "left", ["Shift"])
    assert _diff_box(ctrl, shift) is not None


@pytest.mark.parametrize("point", [(5, 5), (395, 315), (5, 315), (395, 5)])
def test_key_caps_stay_inside_the_image_in_any_corner(point):
    base = _canvas()
    marked = highlight_point(base, point[0], point[1], "left", ["Ctrl", "Shift"])
    assert marked.size == base.size
    box = _diff_box(highlight_point(base, point[0], point[1], "left"), marked)
    assert box is not None, "the caps were dropped although they fit"


def test_an_image_too_narrow_for_the_caps_keeps_the_mouse():
    base = _canvas(90, 200)
    mouse = highlight_point(base, 10, 10, "left")
    keyed = highlight_point(base, 10, 10, "left", ["Ctrl", "Shift", "Alt"])
    assert _diff_box(base, keyed) is not None
    assert _diff_box(mouse, keyed) is None


def test_prepare_for_doc_carries_the_keys_into_the_encoded_image():
    base = _canvas(1000, 800)
    plain = prepare_for_doc(base, point=(500, 400), marker="left").getvalue()
    keyed = prepare_for_doc(base, point=(500, 400), marker="left", keys=["Ctrl"]).getvalue()
    assert plain != keyed
