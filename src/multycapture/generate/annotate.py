"""Screenshot preparation for documents: mark the action point and shrink.

Uses the mouse position stored on each event to draw a highlight ring where the
user clicked or scrolled, and beside it a small mouse glyph with the button that
was used filled in — a ring alone cannot tell a left-click from a right-click.
Keys held during a click are drawn as key caps under that glyph ([Ctrl] [B]).
Then downscales and re-encodes so embedded images stay a sensible size in the
output document.
"""

from __future__ import annotations

import io
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image

# One accent colour for everything the reader is meant to look at.
_ACCENT = (255, 48, 24)
_EDGE = (24, 24, 24)
_BODY = (255, 255, 255)

# Glyphs ``highlight_point`` knows how to draw. Anything else draws the ring
# alone, so an event type added later degrades rather than raises.
MARKERS = (
    "left", "right", "middle",
    "scroll_up", "scroll_down", "scroll_left", "scroll_right",
)

_WHEEL_MARKERS = frozenset(m for m in MARKERS if m == "middle" or m.startswith("scroll_"))


def _draw_arrow(draw, direction: str, box: tuple[float, float, float, float], pad: float) -> None:
    """A solid triangle just outside the mouse body, pointing the way of the scroll."""
    x0, y0, x1, y1 = box
    a = pad * 0.8          # width across the arrow's base
    gap = pad * 0.15
    cx = (x0 + x1) / 2
    cy = (y0 + y1) / 2

    if direction == "up":
        pts = [(cx, y0 - gap - a * 0.8), (cx - a / 2, y0 - gap), (cx + a / 2, y0 - gap)]
    elif direction == "down":
        pts = [(cx, y1 + gap + a * 0.8), (cx - a / 2, y1 + gap), (cx + a / 2, y1 + gap)]
    elif direction == "left":
        pts = [(x0 - gap - a * 0.8, cy), (x0 - gap, cy - a / 2), (x0 - gap, cy + a / 2)]
    else:
        pts = [(x1 + gap + a * 0.8, cy), (x1 + gap, cy - a / 2), (x1 + gap, cy + a / 2)]

    draw.polygon(pts, fill=_ACCENT + (255,), outline=_EDGE + (255,))


def _mouse_glyph(w: int, marker: str) -> "Image":
    """A mouse seen from above, on its own transparent canvas.

    ``w`` is the width of the mouse body; the canvas is padded around it to hold
    the drop shadow and the scroll arrow.
    """
    from PIL import Image, ImageChops, ImageDraw

    h = round(w * 1.55)
    pad = round(w * 0.75)
    canvas = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    x0, y0 = float(pad), float(pad)
    x1, y1 = float(pad + w), float(pad + h)
    cx = x0 + w / 2
    waist = y0 + h * 0.44          # where the buttons end and the body begins
    line = max(2, round(w / 12))
    radius = w / 2

    # A soft drop shadow, so the glyph reads on a light or a dark screenshot.
    draw.rounded_rectangle(
        [x0 + line, y0 + line, x1 + line, y1 + line],
        radius=radius, fill=(0, 0, 0, 60),
    )
    draw.rounded_rectangle(
        [x0, y0, x1, y1], radius=radius,
        fill=_BODY + (240,), outline=_EDGE + (255,), width=line,
    )

    # The button that was pressed, clipped to the rounded body so the fill does
    # not spill out of the corners.
    shade = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shade)
    if marker == "left":
        sdraw.rectangle([x0, y0, cx, waist], fill=_ACCENT + (235,))
    elif marker == "right":
        sdraw.rectangle([cx, y0, x1, waist], fill=_ACCENT + (235,))
    if shade.getbbox() is not None:
        mask = Image.new("L", canvas.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=255)
        shade.putalpha(ImageChops.multiply(shade.getchannel("A"), mask))
        canvas.alpha_composite(shade)

    # The split between the buttons, and the line they end at.
    draw.line([(cx, y0 + line), (cx, waist)], fill=_EDGE + (255,), width=line)
    draw.line([(x0 + line, waist), (x1 - line, waist)], fill=_EDGE + (255,), width=line)

    # The wheel sits on the split, and is filled for a scroll or a middle-click.
    ww = max(2, round(w * 0.2))
    draw.rounded_rectangle(
        [cx - ww / 2, y0 + h * 0.14, cx + ww / 2, waist - h * 0.06],
        radius=ww / 2,
        fill=(_ACCENT if marker in _WHEEL_MARKERS else _BODY) + (255,),
        outline=_EDGE + (255,), width=max(1, line // 2),
    )

    if marker.startswith("scroll_"):
        _draw_arrow(draw, marker.split("_", 1)[1], (x0, y0, x1, y1), pad)

    return canvas


def _key_caps(keys: list[str], cap_height: int) -> "Image":
    """A row of key caps, one per label, on a transparent canvas."""
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(size=max(8, round(cap_height * 0.55)))
    line = max(1, round(cap_height / 14))
    pad_x = round(cap_height * 0.3)
    gap = round(cap_height * 0.2)
    shadow = line + 1

    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    widths = []
    for label in keys:
        left, _, right, _ = probe.textbbox((0, 0), label, font=font)
        widths.append(max(cap_height, right - left + 2 * pad_x))

    canvas = Image.new(
        "RGBA",
        (sum(widths) + gap * (len(keys) - 1) + shadow, cap_height + shadow),
        (0, 0, 0, 0),
    )
    draw = ImageDraw.Draw(canvas)
    radius = cap_height * 0.2
    x = 0
    for label, w in zip(keys, widths):
        draw.rounded_rectangle(
            [x + shadow, shadow, x + w - 1 + shadow, cap_height - 1 + shadow],
            radius=radius, fill=(0, 0, 0, 60),
        )
        draw.rounded_rectangle(
            [x, 0, x + w - 1, cap_height - 1], radius=radius,
            fill=_BODY + (240,), outline=_EDGE + (255,), width=line,
        )
        draw.text(
            (x + w / 2, cap_height / 2), label, font=font, anchor="mm",
            fill=_EDGE + (255,),
        )
        x += w + gap
    return canvas


def _place_glyph(
    overlay: "Image", x: int, y: int, r_outer: int, marker: str,
    keys: Optional[list[str]] = None,
) -> None:
    """Composite the glyph beside the ring, never over it and never off the image.

    Key caps, when there are any, hang under the mouse and move with it.
    """
    from PIL import Image

    width, height = overlay.size
    mouse_w = max(20, round(r_outer * 1.15))
    glyph = _mouse_glyph(mouse_w, marker)
    if keys:
        caps = _key_caps(keys, cap_height=round(mouse_w * 0.9))
        pad = round(mouse_w * 0.75)          # _mouse_glyph's margin
        top = glyph.height - pad + round(pad * 0.3)
        both = Image.new(
            "RGBA",
            (max(glyph.width, pad + caps.width), max(glyph.height, top + caps.height)),
            (0, 0, 0, 0),
        )
        both.alpha_composite(glyph)
        both.alpha_composite(caps, dest=(pad, top))
        if both.width <= width and both.height <= height:
            glyph = both            # else the mouse alone still fits
    gw, gh = glyph.size
    if gw > width or gh > height:
        return          # too small an image to carry a legible glyph

    offset = round(r_outer * 0.45)
    gx, gy = x + offset, y + offset
    if gx + gw > width:
        gx = x - offset - gw        # flip to the other side rather than clip
    if gy + gh > height:
        gy = y - offset - gh
    gx = max(0, min(gx, width - gw))
    gy = max(0, min(gy, height - gh))

    overlay.alpha_composite(glyph, dest=(int(gx), int(gy)))


def highlight_point(
    image: "Image", x: int, y: int, marker: Optional[str] = None,
    keys: Optional[list[str]] = None,
) -> "Image":
    """Draw a translucent highlight ring centred on (x, y) in image pixels.

    ``marker`` — one of ``MARKERS`` — adds the mouse glyph next to the ring,
    and ``keys`` (labels such as "Ctrl") the key caps under it.
    """
    from PIL import Image, ImageDraw

    base = image.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    r_outer = max(18, min(base.size) // 30)   # scale ring to image size
    r_inner = int(r_outer * 0.62)

    # soft glow + solid ring, in an attention-grabbing red-orange
    draw.ellipse(
        [x - r_outer, y - r_outer, x + r_outer, y + r_outer],
        fill=(255, 64, 32, 60),
    )
    for width, alpha in ((6, 255), (10, 90)):
        draw.ellipse(
            [x - r_inner, y - r_inner, x + r_inner, y + r_inner],
            outline=(255, 48, 24, alpha), width=width,
        )

    if marker in MARKERS:
        _place_glyph(overlay, x, y, r_outer, marker, keys)

    return Image.alpha_composite(base, overlay).convert("RGB")


def prepare_for_doc(
    image: "Image",
    point: Optional[tuple[int, int]] = None,
    max_width: int = 1200,
    jpeg_quality: int = 82,
    marker: Optional[str] = None,
    keys: Optional[list[str]] = None,
) -> io.BytesIO:
    """Annotate (optional), downscale to ``max_width``, encode to JPEG bytes.

    Returns a rewound BytesIO suitable for ``python-docx``'s ``add_picture``.
    """
    from PIL import Image

    img = image
    if point is not None:
        img = highlight_point(img, point[0], point[1], marker, keys)

    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize(
            (max_width, max(1, round(img.height * ratio))),
            Image.LANCZOS,
        )

    if img.mode != "RGB":
        img = img.convert("RGB")

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
    buf.seek(0)
    return buf
