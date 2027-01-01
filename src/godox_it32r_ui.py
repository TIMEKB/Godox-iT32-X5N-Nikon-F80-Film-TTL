"""Source-level port of the existing FTTL UI to the iT32R V1.02 application.

The stock CJK/LVGL callbacks, table addresses and object pointers below refer
to the original round image loaded at 0x0800c000. The executable, glyph and
radio extension slots are in the erased gap and keep their original VMAs.
"""

import re
from struct import unpack_from

L = 0x0800C000

# Square build site -> (round file offset, expected *stock* bytes).
# +09144 is first handled by the mode storage trampoline, then by defaults.
SITES = {
    0x0887A: (0x087E6, "80f84f10"),
    0x08BF2: (0x08B5E, "19f0abfb"),
    0x08C1C: (0x08B88, "19f096fb"),
    0x09144: (0x090A8, "2de9f04f"),
    0x09CAC: (0x09C12, "41f01001"),
    0x09CC8: (0x09C2E, "9bf800101878"),
    0x112CC: (0x11270, "48f01008"),
    0x11B2A: (0x11ABE, "10f0fbfb"),
    0x11B50: (0x11AE4, "10f0e8fb"),
    0x12120: (0x12162, "b74db74e"),
    0x17A18: (0x17A2C, "1cf08afe"),
    0x1A05E: (0x1A062, "24f057fd"),
    0x1A23C: (0x1A240, "09f00aff"),
    0x1A398: (0x1A39C, "f0f7d4ff"),
    0x1A3C6: (0x1A3CA, "38f00fff"),
    0x1AA34: (0x1AA38, "41f01001"),
    0x1D9AE: (0x1D966, "40f01000"),
    0x1E82A: (0x1E816, "03f04ffd"),
    0x1E8A8: (0x1E894, "03f010fd"),
    0x1EA72: (0x1EA5E, "34f0c5fb"),
    0x20DA2: (0x20D8E, "01f093fa"),
    0x20E20: (0x20E0C, "01f054fa"),
    0x231AA: (0x23182, "def7e7f8"),
    0x242EC: (0x2424C, "28f0e2ff"),
    0x248D8: (0x248D0, "87f87400"),
    0x297A2: (0x29762, "907b0228"),
    0x2F2D0: (0x2F288, "0ff044fc"),
    0x484BA: (0x48442, "dbf709fe"),
    0x4A07E: (0x4A002, "c4f8d800"),
    0x4A0C8: (0x4A04C, "f4f762fd"),
    0x4A676: (0x4A5FA, "f4f78bfa"),
    0x4D4FA: (0x4D47E, "bdf763ff"),
}

FONT_MAP = {
    0x08047A95: 0x08047A1D,  # glyph descriptor callback
    0x08047999: 0x08047921,  # glyph bitmap callback
    0x0806AC48: 0x0806A9D0,  # 20 px body text
    0x0806B22C: 0x0806AFB4,  # mode heading
    0x0807BEE4: 0x0807BB44,  # quick mode fallback
    0x0807CBD4: 0x0807C834,  # quick mode tile
    0x08090AF0: 0x08090764,  # small numbers
}
ROM_MAP = {
    0x0809BF00: 0x0809BF00,  # Film EV scale in the verified application gap
    **FONT_MAP,
    0x0800D355: 0x0800D355,
    0x08015F51: 0x08015EB5,
    0x08017491: 0x08017349,
    0x08023073: 0x08023137,  # native D5/E3 exit
    0x080262D0: 0x080262D4,
    0x0802E2D9: 0x0802E2B9,
    0x080300F9: 0x08030059,
    0x0803B474: 0x0803B42C,
    0x080407BD: 0x08040745,
    0x0804AB8D: 0x0804AB15,
    0x0804B793: 0x0804B71B,
    0x0804B8CB: 0x0804B853,
    0x0804C0BF: 0x0804C047,
    0x0804FEED: 0x0804FE75,
    0x0804FF05: 0x0804FE8D,
    0x08056408: 0x0805638C,
    0x0805699C: 0x08056920,
    0x0805745D: 0x080573E1,
    0x08059291: 0x08059215,
    0x0805F3A1: 0x0805F1ED,
    0x080628C0: 0x0806264A,  # bank 0 at +15530, stride 81 halfwords
    0x08015CCF: 0x08015C35,  # mode resume
    0x08015D0D: 0x08015C73,  # mode animate
    **{L + old + 5: L + SITES[old][0] + 5
       for old in (0x09CAC, 0x112CC, 0x1AA34, 0x1D9AE, 0x297A2)},
    # References in comments and offline fixtures.
    0x08015B80: 0x08015AE4,
    0x08015C94: 0x08015BF8,
    0x08023B70: 0x08023B84,
    0x08023EE0: 0x08023EF4,
    0x080479D8: 0x08047960,
    0x0806019C: 0x0805FFE8,
    0x08061B6C: 0x08061900,
}
RAM_MAP = {
    **{v: v for v in (
        0x20000078, 0x20000086, 0x2000009D, 0x200000A4, 0x200000BC,
        0x200000D8, 0x200000DE, 0x20000120, 0x20000820, 0x20000828,
        0x2000095D, 0x20000CB8,
    )},
    **{v: v + 2 for v in (
        0x20000AE8, 0x20000AF1, 0x20000AF9, 0x20000B1C, 0x20000B2C,
        0x20000B3C, 0x20000B42, 0x20000B70, 0x20000B77,
    )},
    0x20000BDE: 0x20000BE2,
    0x20000BE3: 0x20000BE7,
    0x20001104: 0x20001100,  # +47398: increment [0x200010fc + 4]
    **{v: v + 0x44 for v in (
        0x200011A8, 0x200011F4, 0x2000152C, 0x2000153A, 0x20001854,
        0x20001910, 0x20001968, 0x200019B4, 0x20001BA8,
    )},
}


def check_stock_ui(stock: bytes) -> None:
    """Verify the stock assumptions before installing any other hooks."""
    for at, expected in SITES.values():
        if not stock.startswith(bytes.fromhex(expected), at):
            raise ValueError(f"unexpected V1.02 UI instruction at {at:#x}")
    for face, height, baseline in (
        (0x0806A9D0, 22, 4), (0x0806AFB4, 16, 0), (0x0807BB44, 35, 3),
        (0x0807C834, 34, 0), (0x08090764, 26, 3),
    ):
        if (unpack_from("<IIhh", stock, face - L) != (0x08047A1D, 0x08047921, height, baseline)
                or unpack_from("<I", stock, face - L + 20)[0]):
            raise ValueError(f"unexpected V1.02 font at {face:#x}")
    for address in (0x080262D4, 0x0803B42C, 0x0805638C, 0x08056920):
        if not stock.startswith(b"TTL\0", address - L):
            raise ValueError(f"unexpected V1.02 caption at {address:#x}")
    table = unpack_from("<162H", stock, 0x0806264A - L)
    if (table[:81] != table[81:] or table[10:81:10] != (29, 37, 49, 69, 106, 180, 365, 3500)
            or any(a > b for a, b in zip(table[:80], table[1:81]))):
        raise ValueError("unexpected V1.02 manual timer banks")


def _rewrite_address(token: re.Match) -> str:
    v = int(token[0], 16)
    if 0x2001D180 <= v < 0x2001D380:
        return f"0x{v + 0x40:08x}"
    if L <= v < L + 0x90000:
        addresses = ROM_MAP
    elif 0x20000000 <= v < 0x2001FC00:
        addresses = RAM_MAP
    else:
        return token[0]
    if v not in addresses:
        raise ValueError(f"unmapped iT32 UI address {v:#x}")
    return f"0x{addresses[v]:08x}"


def _once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"unexpected F1.0 UI source near {old!r}")
    return text.replace(old, new)


def transform(text: str) -> str:
    """Relocate one original expanded UI source, before assembly or C compilation."""
    if "key_sample:" in text:
        # PC13 / PC1 / PC14 have already been combined into r4. With the new
        # allocation r7 is a live zero. Borrow r6 until its displaced load.
        text = _once(text, "ldr r7,=0x2001d274", "ldr r6,=0x2001d274")
        text = _once(text, "strb r4,[r7]", "strb r4,[r6]")
        text = _once(text, "ldr r7,=0x20000078", "ldr r6,=0x20000078")
    if "header_init:" in text:
        # r4 changed by +4 but the absolute header handle remains 0x20000cb8.
        text = _once(text, "str.w r0,[r4,#0xdc]", "str.w r0,[r4,#0xd8]")
    if "sync_site_0:" in text:
        # +9c12 ORRs the mode in r1. The following native STRB consumes r1,
        # while +9bf8 consumes r0 as the selected style. Preserve both roles.
        start = text.index("sync_site_0:")
        end = text.index("sync_site_1:", start)
        block = _once(text[start:end], "str r1, [sp, #4]", "str r1, [sp]")
        block = _once(block, "orr r0, r0, #0x10", "orr r1, r1, #0x10")
        text = text[:start] + block + text[end:]
    return re.sub(r"0x[0-9a-fA-F]{7,8}(?![0-9a-fA-F])", _rewrite_address, text)

def film_transform(text: str) -> str:
    """Select the round-only LCD variant without changing the standard build."""
    text = transform(text)
    if "rx_value:" in text:
        start = text.index("rx_value:")
        end = text.index(".thumb_func", start)
        if "bl rx_display_byte" not in text[start:end] or "0x08030059" not in text[start:end]:
            raise ValueError("unexpected native RX display wrapper")
        return text[:start] + "rx_value:\n    b.w round_rx\n" + text[end:]
    if "static void dock_card(" in text:
        # These two functions are used only by the iT32R display variant.
        return ("#define IT32R_FILM_UI 1\n"
                "#define RX_RENDER 0x08030059U\n"
                "#define SET_TRACK 0x0804fd51U\n" + text)
    return text
