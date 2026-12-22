"""The panel's "Logo colour": the main colour of the platform logo, and the shades the panel needs from it."""


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in rgb)


def _rgb(hex_):
    hex_ = hex_.lstrip("#")
    return tuple(int(hex_[i:i + 2], 16) for i in (0, 2, 4))


def logo_color(file):
    """The most common bright colour in the logo (greys, white, black and see-through parts left out); "" if none."""
    from collections import Counter

    from PIL import Image

    try:
        file.seek(0)
        im = Image.open(file).convert("RGBA")
        im.thumbnail((160, 160))
    except Exception:  # not a picture we can read (e.g. SVG): keep the chosen colours
        return ""
    buckets, sums = Counter(), {}
    for r, g, b, a in im.getdata():
        if a < 200 or max(r, g, b) - min(r, g, b) < 40 or max(r, g, b) < 60:
            continue
        key = (r // 16, g // 16, b // 16)
        buckets[key] += 1
        s = sums.setdefault(key, [0, 0, 0])
        s[0] += r
        s[1] += g
        s[2] += b
    if not buckets:
        return ""
    key, n = buckets.most_common(1)[0]
    return _hex(v / n for v in sums[key])


def _lum(rgb):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _mix(rgb, other, amount):
    return tuple(a + (b - a) * amount for a, b in zip(rgb, other))


def tint_css(hex_):
    """CSS variables for buttons, links and highlights. The colour is deepened just enough for white text on it to read."""
    base = _rgb(hex_)
    primary = base
    for _ in range(40):
        if (1.05) / (_lum(primary) + 0.05) >= 4.5:
            break
        primary = _mix(primary, (0, 0, 0), 0.03)
    p = _hex(primary)
    r, g, b = (round(v) for v in primary)
    return (f"--primary:{p};--primary-600:{_hex(_mix(primary, (0, 0, 0), .15))};"
            f"--primary-100:{_hex(_mix(base, (255, 255, 255), .82))};--primary-50:{_hex(_mix(base, (255, 255, 255), .92))};"
            f"--ring:0 0 0 3px rgba({r},{g},{b},.22);--brand:{hex_}")
