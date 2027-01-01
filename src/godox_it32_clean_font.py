"""Supplement only missing iT32 CJK glyphs, using V1.18's native LVGL renderer."""

from functools import lru_cache
from pathlib import Path
from hashlib import sha256
from struct import pack, unpack_from
from godox_it32_body_build import replace_at

ORIGIN = 0x0800C000
# BB15 keeps the four faces and the short caption extension in spare regions.
# The dock readouts have their own faces; no changes to OEM numerals.
SLOT = 0x9B780
CAPTION = 0x9D800
LARGE = 0x9EA00
EXTRA = 0x97500
CAPTION_EXTRA = 0x9AB80
CAPTION_MAX = 0x95900  # free space after the idle icon, before the divider
WARNING = 0x95C40  # 20 px fallback for the native FTTL off message
SIZES = (
    (20, 500, "<µ→上下件体使准分功合同吸固基将已常异录拉择无时普暂查检次步率用线记请选通速闭限高"),
    (22, 590, "sµ上停光内功发时机次止灯率相触超长闪"),
    (42, 675, "+./0123456789<Me"),
    (42, 675, "irt功德"),
    (22, 590, "到定设达"),
    (22, 590, "大已最"),
    (20, 500, "停"),
)
TABLE = Path(__file__).with_name("it32_clean_glyphs.txt")
DIGEST = "78f6bdbabcd8c3a8bafea1d1068fef2a76a0db3eb305867d5dced32b71588c31"
PARENT = "f90dc2975be56ee172ab57262a70b592786fd4b971982369cd255513a3dda7fa"


def rasterize(fontfile):
    """Optional regeneration only. Pillow 13.0.0 with FreeType 2.14.3, weights in SIZES."""
    from PIL import ImageFont

    # Both Noto SC font files reproduced all 86 original glyphs byte for byte.
    if sha256(Path(fontfile).read_bytes()).hexdigest() not in (
        PARENT, "a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da"
    ):
        raise ValueError("expected NotoSansSC-VariableFont_wght.ttf")
    rows = []
    for size, weight, chars in SIZES:
        font = ImageFont.truetype(str(fontfile), size)
        font.set_variation_by_axes([weight])
        for char in chars:
            mask, (x, y) = font.getmask2(char, mode="L", anchor="ls")
            # Crop bearings once at build time. The renderer still receives
            # each glyph's real baseline and side bearings.
            left, top, right, bottom = mask.getbbox()
            mask = mask.crop((left, top, right, bottom))
            x += left
            y += top
            w, h = mask.size
            rows.append(
                f"{char} {size} {w} {h} {x} {-y - h} "
                + "".join(format((p + 8) // 17, "x") for p in bytes(mask))
            )
    return ("\n".join(rows) + "\n").encode()


def _lvgl(start, size, chars, values, *, fallback=0):
    # Sparse tiny cmap (type 3), 4-bit uncompressed pixels. No kerning,
    # cache, dynamic storage, font callbacks or writable state of our own.
    if not chars or chars != "".join(sorted(set(chars))):
        raise ValueError("CJK cmap not sorted")
    bitmap = bytearray()
    desc = bytearray(16)
    indices = bytearray()
    for letter in chars:
        w, h, x, y, pixels = values[(size, letter)]
        if (
            len(pixels) != w * h
            or not 0 < w <= size + 1
            or not 0 < h <= size + 2
            or not any(c != "0" for c in pixels)
        ):
            raise ValueError("bad CJK glyph dimensions or pixels")
        advance = {"µ": 12, "<": 14, "|": 2}.get(letter, size)
        if size == 22:
            advance = {"s": 11, "µ": 14}.get(letter, 22)
        if size == 42:
            advance = {".": 14, "/": 16, "M": 36, "e": 24, "i": 13, "r": 18, "t": 17}.get(
                letter, 25 if ord(letter) < 128 else 42
            )
        desc.extend(pack("<IIHHhh", len(bitmap), advance * 16, w, h, x, y))
        bitmap.extend(bytes.fromhex(pixels + ("0" if (w * h) % 2 else "")))
        indices.extend(pack("<H", ord(letter) - ord(chars[0])))
    data = start + 24
    cmap = data + 24
    dsc = cmap + 20
    uni = dsc + len(desc)
    bits = uni + len(indices)
    height, baseline = {42: (48, 9), 22: (26, 6)}.get(size, (size + 2, 4))
    font = pack("<IIhhIII", 0x08047A95, 0x08047999, height, baseline, 0x1FF00, data, fallback)
    fmt = pack("<IIIIHHI", bits, dsc, cmap, 0, 0, (4 << 9) | 1, 0)
    mapping = pack("<IHHIIHBx", ord(chars[0]), ord(chars[-1]) - ord(chars[0]) + 1, 1, uni, 0, len(chars), 3)
    return font + fmt + mapping + desc + indices + bitmap


def apply(out, *, addresses=None, custom_caption=False):
    addresses = addresses or {}
    callbacks = tuple(addresses.get(a, a) for a in (0x08047A95, 0x08047999))
    content = TABLE.read_bytes()
    if sha256(content).hexdigest() != DIGEST:
        raise ValueError("CJK font digest mismatch")
    values = {}
    for row in content.decode().splitlines():
        letter, size, w, h, x, y, pixels = row.split()
        values[(int(size), letter)] = (int(w), int(h), int(x), int(y), pixels)
    if len(values) != sum(len(chars) for _, _, chars in SIZES):
        raise ValueError("unexpected glyph count")
    # ASCII punctuation in the 22-pixel titles can fall through to the
    # standard 20-pixel text font. Keep the new big numbers local to FTTL.
    stock = addresses.get(0x0806AC48, 0x0806AC48)
    if unpack_from("<IIhh", out, stock - ORIGIN) != (*callbacks, 22, 4):
        raise ValueError("wrong V1.18 font face")
    replace_at(out, stock - ORIGIN + 20, b"\0" * 4, pack("<I", ORIGIN + SLOT))
    windows = (
        (SLOT, CAPTION, ORIGIN + WARNING),
        (CAPTION, LARGE, ORIGIN + CAPTION_EXTRA),
        (LARGE, 0xA0000, ORIGIN + EXTRA),
        (EXTRA, 0x98000, 0),
        (CAPTION_EXTRA, 0x9B000, ORIGIN + CAPTION_MAX),
        (CAPTION_MAX, WARNING, stock),
        (WARNING, 0x95E00, 0),
    )
    for (size, _, chars), (at, end, fallback) in zip(SIZES, windows, strict=True):
        if custom_caption and at == CAPTION:
            continue
        payload = _lvgl(ORIGIN + at, size, chars, values, fallback=fallback)
        if at + len(payload) > end:
            raise ValueError(f"Font slot at {at:#x} short by {at + len(payload) - end} bytes")
        replace_at(out, at, b"\xff" * len(payload), payload)
    for at, blob, end in [
        (0x94600, _fish(False), CAPTION_MAX),
        (0x96200, _fish(True), EXTRA),
        (0x95E00, _lvgl(ORIGIN + 0x95E00, 72, "|", {(72, "|"): (2, 70, 0, -1, "ff" * 70)}), 0x96000),
    ]:
        if at + len(blob) > end:
            raise ValueError("decorations exceed UI slots")
        replace_at(out, at, b"\xff" * len(blob), blob)
    if addresses:
        # Only the native callbacks and the terminal fallback are board specific.
        for at in [w[0] for w in windows] + [0x94600, 0x96200, 0x95E00]:
            if custom_caption and at == CAPTION:
                continue
            replace_at(out, at, pack("<II", 0x08047A95, 0x08047999), pack("<II", *callbacks))


@lru_cache(maxsize=2)
def _fish(strike):
    """Original 96-pixel mokugyo. Rasterise two LVGL glyphs with 4x4 coverage."""
    scale = 4
    n = 96 * scale
    pix = bytearray(n * n)

    def oval(x, y, w, h, tone):
        xx, yy, rx, ry = [round(a * scale) for a in (x, y, w, h)]
        for r in range(max(0, yy - ry), min(n, yy + ry + 1)):
            for c in range(max(0, xx - rx), min(n, xx + rx + 1)):
                if (2 * c + 1 - 2 * xx) ** 2 * ry**2 + (
                    2 * r + 1 - 2 * yy
                ) ** 2 * rx**2 <= 4 * rx**2 * ry**2:
                    pix[r * n + c] = tone

    def dot(x, y, size, tone):
        oval(x, y, size, size, tone)

    def stroke(tone, diameter, *points):
        for (a, b), (u, v) in zip(points, points[1:]):
            steps = 1 + int(max(abs(u - a), abs(v - b)) * 2)
            for k in range(steps + 1):
                dot(a + (u - a) * k / steps, b + (v - b) * k / steps, diameter / 2, tone)

    def arc(tone, diameter, p, q, r):
        stroke(
            tone,
            diameter,
            *[
                tuple(
                    (x * (32 - i) ** 2 + 2 * y * i * (32 - i) + z * i**2) / 1024 for x, y, z in zip(p, q, r)
                )
                for i in range(33)
            ],
        )

    # Oval cushion, lathe grooves, rim highlights and carved resonating slot.
    oval(47, 82, 37, 9, 8)
    oval(47, 80, 37, 8, 13)
    oval(47, 79, 34, 6, 3)
    oval(47, 57, 42, 29, 0)
    oval(47, 55, 40, 29, 15)
    oval(47, 55, 37.3, 26.4, 3)
    oval(47, 54, 35.7, 24.5, 10)
    oval(44, 51, 32.7, 21.5, 12)
    arc(15, 2.6, (21, 46), (30, 32), (49, 33))
    arc(9, 1.3, (68, 42), (76, 48), (76, 57))
    arc(6, 1.3, (25, 68), (39, 80), (61, 71))
    arc(5, 1.2, (38, 69), (57, 75), (69, 65))
    arc(0, 7, (5, 49), (21, 63), (49, 57))
    dot(52, 56, 9, 0)
    dot(52, 56, 6.8, 4)
    arc(14, 1.6, (13, 60), (29, 69), (47, 62))
    dot(31, 49, 3.9, 3)
    dot(31, 49, 1.8, 15)
    # The hammer and motion marks use different poses for contact and lift.
    x, y = (56, 22) if strike else (60, 13)
    end = (91, 6) if strike else (91, 23)
    stroke(0, 9, (x, y), end)
    stroke(13, 5, (x, y), end)
    dot(x, y, 12, 0)
    dot(x, y, 9.5, 15)
    dot(x + 1, y + 1, 7.5, 10)
    dot(x - 2, y - 3, 2.5, 15)
    if strike:
        stroke(15, 2.5, (31, 13), (36, 20))
        stroke(14, 2.5, (19, 23), (27, 26))
        stroke(15, 2.6, (78, 29), (85, 26))
    else:
        stroke(12, 2, (39, 12), (35, 18))
        stroke(14, 2, (46, 7), (43, 13))
    rows = []
    for r in range(0, n, scale):
        for col in range(0, n, scale):
            total = sum(sum(pix[j * n + col : j * n + col + scale]) for j in range(r, r + scale))
            rows.append(format((total + 8) // 16, "x"))
    slot = 0x96200 if strike else 0x94600
    return _lvgl(ORIGIN + slot, 96, "*", {(96, "*"): (96, 96, 0, -3, "".join(rows))})
