"""Smooth shapes, icons and the background picture, drawn with Pillow."""
from PIL import Image, ImageDraw, ImageOps, ImageTk

_cache = {}


def _photo(im):
    return ImageTk.PhotoImage(im)


def rgba(color, alpha=255):
    return (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16), alpha)


def round_img(w, h, r, fill, outline=None, bw=2, ss=4):
    """A rounded rectangle with smooth (anti-aliased) edges."""
    key = ("r", w, h, r, fill, outline, bw)
    if key not in _cache:
        im = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        ImageDraw.Draw(im).rounded_rectangle(
            (0, 0, w * ss - 1, h * ss - 1), r * ss,
            fill=rgba(fill) if fill else None,
            outline=rgba(outline) if outline else None, width=bw * ss)
        _cache[key] = _photo(im.resize((w, h), Image.LANCZOS))
    return _cache[key]


def shade(w, h, color, alpha, r=6):
    """A translucent rounded patch (used for table rows, so the picture shows through)."""
    if len(_cache) > 600:
        for k in [k for k in _cache if k[0] == "s"][:200]:
            del _cache[k]
    w, h = max(1, int(w)), max(1, int(h))
    key = ("s", w, h, color, alpha, r)
    if key not in _cache:
        ss = 3
        im = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        ImageDraw.Draw(im).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), r * ss,
                                             fill=rgba(color, alpha))
        _cache[key] = _photo(im.resize((w, h), Image.LANCZOS))
    return _cache[key]


def icon_img(kind, size=32, ss=4):
    """Round icons: 'globe', 'skip', 'dollar' and 'help' (the last two get a symbol drawn on top)."""
    key = ("i", kind, size)
    if key in _cache:
        return _cache[key]
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if kind == "globe":
        c, w = rgba("#5ab4ff"), max(2, S // 15)
        d.ellipse((w, w, S - w, S - w), outline=c, width=w)
        d.ellipse((S * 0.33, w, S * 0.67, S - w), outline=c, width=w)
        R = S / 2 - w
        for dy in (-0.45, 0, 0.45):
            half = (R * R - (dy * R) ** 2) ** 0.5
            y = S / 2 + dy * R
            d.line((S / 2 - half, y, S / 2 + half, y), fill=c, width=w)
    elif kind == "skip":
        d.ellipse((0, 0, S - 1, S - 1), fill=rgba("#2fbf71"))
        white = (255, 255, 255, 255)
        d.polygon([(S * .30, S * .27), (S * .30, S * .73), (S * .60, S * .50)], fill=white)
        d.rounded_rectangle((S * .65, S * .27, S * .71, S * .73), S * .02, fill=white)
    else:
        d.ellipse((0, 0, S - 1, S - 1), fill=rgba({"dollar": "#ffd54a", "help": "#3b3b43"}[kind]))
    _cache[key] = _photo(im.resize((size, size), Image.LANCZOS))
    return _cache[key]


def load_source(path):
    """The blurred background picture; a dark red glow is used if the file is missing."""
    try:
        return Image.open(path).convert("RGB")
    except Exception:
        base = Image.new("RGB", (640, 360), (22, 7, 9))
        glow = Image.new("RGB", (640, 360), (120, 22, 26))
        mask = ImageOps.invert(Image.radial_gradient("L")).resize((640, 360))
        return Image.composite(glow, base, mask)


def render_background(src, W, H, panels, alpha=165):
    """Fill the window with the picture and draw the dark rounded panels on top."""
    scale = max(W / src.width, H / src.height)
    big = src.resize((int(src.width * scale) + 1, int(src.height * scale) + 1), Image.BILINEAR)
    x, y = (big.width - W) // 2, (big.height - H) // 2
    im = big.crop((x, y, x + W, y + H)).convert("RGBA")
    ss = 2
    ov = Image.new("RGBA", (W * ss, H * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for x1, y1, x2, y2 in panels:
        d.rounded_rectangle((x1 * ss, y1 * ss, x2 * ss, y2 * ss), 18 * ss, fill=(8, 8, 10, alpha),
                            outline=(255, 255, 255, 28), width=ss)
    ov = ov.resize((W, H), Image.LANCZOS)
    return _photo(Image.alpha_composite(im, ov))
