"""One-bit LVGL faces for the iT32R Film screen. No extra RAM or runtime fonts.

The small subset in it32r_pixel_glyphs.txt is from GNU Unifont 15.1.04 (default)
OTF (sha256 27c83ca235c3ab99d5d35df35d78b5ac4018421a4287b1b4ea657b2299996d38).
Copyright © 1998-2023 Roman Czyborra, Paul Hardy, Qianqian Fang, Andrew Miller,
Johnnie Weaver, David Corbett, Nils Moskopp, Rebecca Bettencourt, Minseo Lee, Ho-Seok Ee,
et al. SIL Open Font License 1.1, see ../FONT-LICENSE.txt.
Each line is character, advance and 16 binary rows packed as big-endian hex.
Readouts use the same source glyphs. The FTTL mark and film art stay custom.
"""

from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory

import godox_it32_clean_font as shared
from godox_it32_body_build import branch, replace_at
from godox_it32_llvm import compile_hal
from godox_it32r_ui import FONT_MAP, L

SET_SITE = 0x332FC
SET_CODE, SET_END = 0x93AE0, 0x94000
LED_HOOKS = (
    (SET_SITE, "08f0b4fa", 0),  # SET release
    (0x33268, "08f0fefa", 0),  # SET release while editing brightness
    (0x33352, "09f093f9", 20),  # SET after touching the slider (not editing)
    (0x23182, "75f05cfa", 16),  # foreground +9863E, after the FTTL inputs are sampled
    (0x518D0, "cef7bcfb", 4),  # layout after creating all controls
    (0x49506, "d6f7a1fd", 8),  # native light state refresh
    (0x1FD8A, "1bf03dfd", 12),  # model key input
    (0x1FCA2, "1bf0b1fd", 12),  # blanking key input
)
# V1.02 LED page only. Both top keys share the height in r7. Six pixels
# between the keys and around the bottom track, including its focus ring.
LED_LAYOUT = (
    (0x515C0, "3427", "5827"),          # height 52 -> 88
    (0x5171C, "30224ff49371", "3c224ff49771"),  # 294 x 48 -> 302 x 60
    (0x517BA, "1c23", "2f23"),          # center y 114 -> 133
    (0x51852, "3022fb21", "3c22ff21"),  # inner track 251 x 48 -> 255 x 60
)


def install_led_shortcut(out, revision):
    """Use only the free space between the meter and the mode selector."""
    if revision not in (0x18, 0x19):
        raise ValueError("Unexpected X5 N profile")
    source = Path(__file__).resolve().with_name("it32_film_led.c")
    with TemporaryDirectory() as folder:
        unit = Path(folder, "led.c")
        unit.write_text(f'#define IT32R 1\n#define PEER_N {revision}U\n#include "{source}"\n')
        code = compile_hal(source=unit, vma=L + SET_CODE)
    if not code or SET_CODE + len(code) > SET_END:
        raise ValueError(f"LED controls need {len(code)} bytes in {SET_END - SET_CODE} slot")
    replace_at(out, SET_CODE, b"\xff" * len(code), code)
    for site, expected, entry in LED_HOOKS:
        branch(out, site, SET_CODE + entry, expected)
    for site, expected, replacement in LED_LAYOUT:
        replace_at(out, site, bytes.fromhex(expected), bytes.fromhex(replacement))


def mask(width, height, test):
    return ["".join("1" if test(x, y) else "0" for x in range(width)) for y in range(height)]


def face(out, pos, limit, height, letters, fallback=0):
    # Use the stock LVGL sparse character map, 1 bpp, aligned glyph streams.
    bmp = bytearray()
    desc = bytearray(16)
    letters = dict(sorted(letters.items()))
    chars = "".join(letters)
    for char, rows in letters.items():
        h, w = len(rows), len(rows[0])
        if not all(len(r) == w and set(r) <= {"0", "1"} for r in rows) or h > height:
            raise ValueError(f"Bad film glyph {char!r}")
        advance = w
        left = min((r.find("1") for r in rows if "1" in r), default=0)
        right = max((r.rfind("1") for r in rows if "1" in r), default=0) + 1
        rows = [r[left:right] for r in rows]
        w = right - left
        desc.extend(pack("<IIHHhh", len(bmp), advance * 16, w, h, left, (height - h) // 2))
        s = "".join(rows) + "0" * (-(w * h) % 8)
        bmp.extend(int(s[i : i + 8], 2) for i in range(0, len(s), 8))
    fmt = L + pos + 24
    cmap = fmt + 24
    dsc = cmap + 20
    uni = dsc + len(desc)
    bits = uni + len(chars) * 2
    data = (
        pack("<IIhhIII", 0x08047A1D, 0x08047921, height, 0, 0x1FF00, fmt, fallback)
        + pack("<IIIIHHI", bits, dsc, cmap, 0, 0, (1 << 9) | 1, 0)
        + pack("<IHHIIHBx", ord(chars[0]), ord(chars[-1]) - ord(chars[0]) + 1, 1, uni, 0, len(chars), 3)
        + desc
        + b"".join(pack("<H", ord(c) - ord(chars[0])) for c in chars)
        + bmp
    )
    if pos + len(data) > limit:
        raise ValueError(f"Film font +{pos:x} needs {len(data)} bytes in {limit - pos} slot")
    replace_at(out, pos, b"\xff" * len(data), data)


def unifont():
    """Unmodified bitmaps on a 16-row cell, with 8/16-pixel advances."""
    text = {}
    for row in Path(__file__).with_name("it32r_pixel_glyphs.txt").read_text().splitlines():
        c, w, data = row.split()
        width = int(w)
        if c in text or width not in (8, 16) or len(data) != 4 * width:
            raise ValueError(f"Unexpected Unifont cell {c!r}")
        bits = f"{int(data, 16):0{16 * width}b}"
        text[c] = [bits[i : i + width] for i in range(0, len(bits), width)]
    return text


def _weight(row):
    # Extend each stroke right by one pixel using a spare column.
    bits = int(row, 2)
    return f"{(bits << 1) | bits:0{len(row) + 1}b}"


def readout(source):
    # Unifont ASCII has a common cap line and baseline on rows 4..13.
    # Crop side bearings only; the decimal point must remain on the baseline.
    glyphs = {}
    for char in "0123456789/.-+<":
        rows = source[char][4:14]
        left = min(r.index("1") for r in rows if "1" in r)
        right = max(r.rfind("1") for r in rows) + 1
        scale = 2 if char == "/" else 3
        pixels = ["".join(bit * scale for bit in row[left:right]) for row in rows]
        glyphs[char] = ["0" + _weight(row) + "0" for row in pixels for _ in range(3)]
    return glyphs


def captions(source):
    text = {" ": ["00000"] * 16}
    for char, rows in source.items():
        spacing = "00" if len(rows[0]) == 16 else "0"
        text[char] = [_weight(row) + spacing for row in rows]
    return text


def install_fonts(out):
    # The shared caption bank is private to FTTL. Omit that one bank during
    # the original font installation, keeping OEM fallbacks and merit art.
    shared.apply(out, addresses=FONT_MAP, custom_caption=True)
    source = unifont()
    face(out, shared.CAPTION, shared.LARGE, 20, captions(source), fallback=0x0806A9D0)
    face(out, 0x90C00, 0x91200, 37, readout(source))

    def head(n):
        return {
            "F": mask(
                12 * n,
                15 * n,
                lambda x, y: (
                    1 * n <= x < 4 * n
                    or 1 * n <= x < 11 * n
                    and y < 3 * n
                    or 1 * n <= x < 10 * n
                    and 6 * n <= y < 9 * n
                ),
            ),
            "T": mask(13 * n, 15 * n, lambda x, y: 5 * n <= x < 8 * n or 1 * n <= x < 12 * n and y < 3 * n),
            "L": mask(12 * n, 15 * n, lambda x, y: 1 * n <= x < 4 * n or 1 * n <= x < 11 * n and y >= 12 * n),
        }

    face(out, 0x90000, 0x90100, 16, head(1))
    face(out, 0x90100, 0x90440, 34, head(2))

    def strip(x, y):
        y = min(y, 105 - y)
        hole = 5 <= x <= 14 and 3 <= y <= 9 and not (x in (5, 14) and y in (3, 9))
        edge = x < 3 or (x == 3 and y == 11)
        return not hole and (y < 11 or edge)

    # Eight perforations on each edge of each frame. Tile once, use twice.
    left = mask(20, 106, strip)
    mid = mask(20, 106, lambda x, y: min(y, 105 - y) < 11 and strip(x, y))
    face(out, 0x9B000, 0x9B400, 106, {"l": left, "m": mid, "r": [row[::-1] for row in left]})
    edge = mask(16, 32, lambda x, y: not (4 <= x <= 11 and 3 <= min(y, 31 - y) <= 7))
    face(out, 0x90700, 0x90900, 32, {"l": edge, "m": ["1" * 16] * 32})
    face(
        out,
        0x8FF00,
        0x90000,
        10,
        {
            "a": mask(15, 10, lambda x, y: 6 <= x <= 7 and y >= 6),
            "b": mask(15, 10, lambda x, y: 6 <= x <= 7 and y >= 2),
            "c": mask(15, 10, lambda x, y: abs(x - 7) <= min(5, (10 - y) // 2)),
        },
    )
