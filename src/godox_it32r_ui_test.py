"""Execute the iT32R application and LVGL in Unicorn. No device I/O.

The LCD flush is intercepted after the native renderer fills its RGB565
buffer. Synthetic input levels, journal records and shot samples exercise
the UI independently of the physical camera, LCD and energy circuit.
"""

from functools import lru_cache
from hashlib import sha256
from struct import unpack_from

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_SP,
)

import godox_it32_clean_ui as ui
from godox_it32_power_read import rgb565_png
from godox_it32r_ui import transform
from godox_x5n_replay import L, R, board, check, put, run
from godox_x5n_receiver_test import val

FILM = R + 0x1D1C0
POWER = R + 0x1D250
STATE = POWER + 8
MODE = R + 0xAFB
SYNC = R + 0x157E
ADC = R + 0xB44
SHOE = R + 0xBC
WIFI = R + 0x828
FRAME = R + 0x1FD8
JOURNAL = 0x0800B800
SHOT = 1 << 28 | 495 << 16 | 1060


def _call(c, offset, *args):
    for i, v in enumerate(args):
        c.reg_write(UC_ARM_REG_R0 + i, v)
    return run(c, L + offset, count=90000000)


def _boot(image, record=None):
    c = board(L, image)
    c.mem_map(0x10000000, 0x10000)
    c.mem_write(FILM, b"\xff" * 248)
    run(c, L + 0x188, L + 0x262)
    check(bytes(c.mem_read(FILM, 248)) == bytes(248), "startup did not clear the FTTL area")
    c.mem_map(0x0800B000, 4096)
    c.mem_write(JOURNAL, b"\xff" * 2048)
    if record is None:
        put(c, SHOE, 2)
        _call(c, 0x49744)
        _call(c, 0x090A8)
    else:
        c.mem_write(JOURNAL, record)
        _call(c, 0x179C4)
    return c


def _about(image, expected):
    result = []
    for english, prefix in enumerate(("固件版本: ", "Version: ")):
        c = board(L, image)
        c.reg_write(UC_ARM_REG_R6, R + 0x1570)
        c.reg_write(UC_ARM_REG_R7, R + 0xD8)
        put(c, R + 0xD8, 8)
        put(c, R + 0x1578, english)
        run(c, L + 0x4F232, 0x0804AB92)
        fmt = bytes(c.mem_read(c.reg_read(UC_ARM_REG_R1), 32)).split(b"\0")[0].decode()
        args = (c.reg_read(UC_ARM_REG_R2), c.reg_read(UC_ARM_REG_R3), val(c, c.reg_read(UC_ARM_REG_SP)))
        text = fmt % args[:fmt.count("%d")]
        check(text == prefix + expected, ("wrong About label", text))
        result.append(text)
    return result


def _journal(image):
    def store(c):
        _call(c, 0x085D0, R + 0x123C)
        return bytes(c.mem_read(R + 0x123C, 80))

    c = _boot(image)
    put(c, FILM, 1)
    put(c, STATE, SHOT, 4)
    record = store(c)
    restored = _boot(image, record)
    check(val(restored, FILM, 1) == 1 and val(restored, STATE) == SHOT, "record round trip")
    corrupt = []
    for i in (1, *ui.JOURNAL_FIELDS):
        for bit in range(0 if i == 1 else 1, 8):
            b = bytearray(record)
            b[i] ^= 1 << bit
            corrupt.append(bytes(b))
    corrupt.extend(record[:i] + b"\xff" * (80 - i) for i in range(4, 80, 4))
    for i, data in enumerate(corrupt):
        c = _boot(image, data)
        check(val(c, FILM, 1) == 2 and not val(c, STATE), ("accepted corrupt profile", i))
    return len(corrupt)


def _modes(image, revision):
    c = board(L, image)
    cases = [
        (1, 0, 0, 2, 1, revision, True), (1, 8, 0, 2, 1, revision, True),
        (1, 0, 4, 0, 1, revision, True), (1, 0, 4, 2, 1, revision, True),
        (0, 0, 0, 2, 1, revision, False), (2, 0, 0, 2, 1, revision, False),
        (1, 1, 0, 2, 1, revision, False), (1, 2, 0, 2, 1, revision, False),
        (1, 0, 3, 2, 1, revision, False), (1, 0, 0, 1, 1, revision, False),
    ]
    for role in (0, 4):
        cases.append((1, 0, role, 2, 0, revision, False))
        cases.extend((1, 0, role, 2, 1, rev, False) for rev in (0, 0x12, 0x14, 0x15, revision ^ 1))
    # The first selector now carries the mode in r1 and highlight style in r0.
    sites = ((0x09C12, UC_ARM_REG_R1), (0x11270, UC_ARM_REG_R8), (0x1AA38, UC_ARM_REG_R1),
             (0x1D966, UC_ARM_REG_R0), (0x29762, None))
    for film, mode, wifi, brand, peer, rev, suppress in cases:
        c.mem_write(FILM, bytes((film, 0, peer, rev)))
        put(c, MODE, mode)
        put(c, SHOE, brand)
        put(c, WIFI, wifi)
        for pos, reg in sites:
            put(c, SYNC, 1)
            c.reg_write(UC_ARM_REG_R2, SYNC - 14)
            c.reg_write(UC_ARM_REG_R3, MODE)
            c.reg_write(UC_ARM_REG_R0, 1)
            if reg is not None:
                c.reg_write(reg, mode | 128)
            sp = c.reg_read(UC_ARM_REG_SP)
            run(c, L + pos, L + pos + 4)
            check(val(c, SYNC, 1) == int(not suppress), ("sync selector", pos))
            if reg is not None:
                check(c.reg_read(reg) == mode | 128 | (0 if suppress else 16), ("sync mode", pos))
            if reg is None or pos == 0x09C12:
                check(c.reg_read(UC_ARM_REG_R0) == int(not suppress), ("sync highlight", pos))
            check(sp == c.reg_read(UC_ARM_REG_SP) and c.reg_read(UC_ARM_REG_R3) == MODE, "sync registers")
    return len(cases) * len(sites)


def _widths(image, symbols):
    c = board(L, image)
    for adc in range(1025):
        put(c, ADC, adc, 2)
        v = adc if 448 <= adc < 495 else 495
        width = _call(c, symbols["dock_width"])
        check(width == min(4272, 3500 * 495**2 // v**2), ("mounted ceiling", adc, width))
    return 1025


def _keys(image):
    for mask in range(8):
        c = board(L, image)
        low = (0x2000 if mask & 1 else 0) | (0x4000 if mask & 2 else 0) | (2 if mask & 4 else 0)
        put(c, 0x40020810, 0xFFFF ^ low, 4)
        _call(c, 0x12124)
        check(val(c, STATE + 92, 1) == mask and val(c, R + 0x86, 2) == mask, ("key mask", mask))
        put(c, 0x40020810, 0xFFFF, 4)
        _call(c, 0x12124)
        check(not val(c, R + 0x86, 2) and val(c, STATE + 92, 1) == mask, ("key release", mask))
    for value in (0, 1, 0):
        c.reg_write(UC_ARM_REG_R7, R + 0x137C)
        c.reg_write(UC_ARM_REG_R0, value)
        run(c, L + 0x248D0, L + 0x248D4)
        check(val(c, R + 0x13F0, 1) == value, "native touch store")
    check(val(c, STATE + 92, 1) == 1, "short touch not latched")
    return 8


class Panel:
    def __init__(self, image, wifi, lang, mode=0, *, charge=False):
        self.c = c = _boot(image)
        self.wifi = wifi
        self.lang = lang
        self.base = R + (0x1BEC if wifi else 0x19AC)
        self.lcd = []
        slot = val(c, R + 0xD8, 1)
        check(slot in (8, 9), "unexpected language slot")
        put(c, R + 0x1570 + slot, int(lang == "en"))
        if charge:
            # Seed the conditions consumed at +4B482. The native page selector
            # must create and activate UI 10 on its own via +4B4A0 / +4EDF4.
            put(c, R + 0xA1, val(c, R + 0xA1, 1) | 8)
            put(c, R + 1, 0)
            put(c, SHOE, 0)
        else:
            for address, v in ((WIFI, wifi), (MODE, mode), (SHOE, 0 if wifi else 2), (R + 0x109, 1),
                               (R + 0x10A, 0), (R + 0xB8, 0), (R + 0xB46, 1)):
                put(c, address, v)
            put(c, ADC, 495, 2)
        for pc in (0x3DC60, 0x442A8, 0x442FC, 0x4B430):
            _call(c, pc)
        c.hook_add(UC_HOOK_CODE, self._flush, begin=L + 0x2AC40, end=L + 0x2AC40)

    def _flush(self, c, *_):
        self.lcd.append(unpack_from("<4h", c.mem_read(c.reg_read(UC_ARM_REG_R1), 8)))
        c.reg_write(UC_ARM_REG_PC, L + 0x36ED1)

    def refresh(self):
        c = self.c
        _call(c, 0x47CE2)
        self.lcd.clear()
        _call(c, 0x42320, val(c, _call(c, 0x36EDC) + 16))
        _call(c, 0x261F4, 0)
        check(self.lcd == [(0, 0, 319, 171)], ("unexpected LCD flush", self.lcd))
        return bytes(c.mem_read(FRAME, 320 * 172 * 2))

    def labels(self, *, film_ui=False):
        c = self.c
        found = {}
        boxes = {}
        for i in range(6):
            obj = val(c, STATE + 64 + 4 * i)
            if not obj or val(c, obj + 28) & 1:
                continue
            text = bytes(c.mem_read(val(c, obj + 36), 112)).split(b"\0")[0].decode()
            left, top, right, bottom = unpack_from("<4h", c.mem_read(obj + 20, 8))
            check(0 <= left <= right < 320 and 0 <= top <= bottom < 172, ("clipping", text))
            for j, (x, y, x2, y2) in boxes.items():
                # Only the text inside each film window may cover its backing.
                # Label 0 is ordinary text on the RX page without a reference.
                if film_ui and j == 0:
                    if self.wifi == 4 and found[j] == "lmmmmmmmmmmmmml" and i == 1:
                        check(boxes[j] == (63, 32, 302, 63) and 79 <= left <= right <= 286
                              and 33 <= top <= bottom <= 62, ("RX ticket", text))
                        continue
                    if self.wifi == 0 and found[j] == "lmmmmmmrlmmmmmmr" and i in (1, 2, 3, 5):
                        start = 0 if i in (1, 2) else 160
                        check(boxes[j] == (0, 28, 319, 133) and start + 4 <= left <= right < start + 156
                              and 40 <= top <= bottom <= 121, ("film window", i, text))
                        continue
                check(right < x or bottom < y or left > x2 or top > y2, ("overlap", text))
            boxes[i] = (left, top, right, bottom)
            found[i] = text
        return found


@lru_cache(maxsize=10)
def _factory_frame(stock, wifi, lang, mode):
    return Panel(stock, wifi, lang, mode).refresh()


def _charge_screen(stock, image, engineering):
    """Compare the USB-off display only. No battery or charger model."""
    def render(data):
        panel = Panel(data, 0, "zh", charge=True)
        check(val(panel.c, R + 0xBE7, 1) == 10, "did not enter charge page")
        frame = panel.refresh()
        check(val(panel.c, R + 0xBE7, 1) == 10 and any(frame), "charge page missing")
        return frame

    original, candidate = render(stock), render(image)
    check(original == candidate, "USB charge display differs from stock V1.02")
    png = rgb565_png(original, 320, 172)
    profile = "engineering" if engineering else "photo"
    return {
        "page": 10,
        "equal_rgb565": True,
        "factory_rgb565_sha256": sha256(original).hexdigest(),
        "candidate_rgb565_sha256": sha256(candidate).hexdigest(),
        "png_sha256": sha256(png).hexdigest(),
    }


def _film_header(pixels, shift=0):
    """Check the rendered FTTL mask, including the full three-pixel stem of L."""
    ink = unpack_from("<H", pixels, 2 * (6 * 320 + 12 + shift))[0]
    check(ink != 0, "missing FTTL title")
    stems = {x + dx for x in (12, 28, 41, 50) for dx in range(3)}
    for y in range(5, 22):
        lit = stems.copy() if 6 <= y <= 20 else set()
        if 6 <= y <= 8:
            lit.update(range(12, 22), range(24, 35), range(37, 48))
        if 12 <= y <= 14:
            lit.update(range(12, 21))
        if 18 <= y <= 20:
            lit.update(range(50, 60))
        row = unpack_from("<50H", pixels, 2 * (320 * y + 11 + shift))
        check(row == tuple(ink if x in lit else 0 for x in range(11, 61)), ("FTTL title row", y))


def _film_ticket(pixels, labels, trim):
    # A correct LVGL text object can be obscured by a later-created background.
    # Check the solid strip between the perforations in the actual LCD buffer.
    check(labels.get(0) == "lmmmmmmmmmmmmml" and labels.get(5) == "EV", ("RX ticket", labels))
    scale = "".join("c" if i == 9 + trim else "b" if i % 3 == 0 else "a" for i in range(19))
    check(labels.get(3) == scale, ("RX scale", trim, labels))
    paper = unpack_from("<H", pixels, 2 * (320 * 48 + 80))[0]
    marks = sum(v != paper for y in range(37, 59)
                for v in unpack_from("<206H", pixels, 2 * (320 * y + 80)))
    check(marks >= 100, ("covered RX reference", labels[1], marks))


def _film_controls(image, engineering, symbols, lang):
    """Enter from TTL, operate the actual wheel and LVGL handlers, then exit with nonzero trim."""
    panel = Panel(image, 4, lang)
    c = panel.c
    c.mem_write(FILM, bytes((0, 0, 1, 0x18 + engineering)))
    put(c, STATE, SHOT, 4)
    put(c, POWER, SHOT, 4)
    put(c, R + 0x95D, 255)

    def obj(offset):
        return val(c, panel.base + offset)

    def text(offset):
        return bytes(c.mem_read(val(c, obj(offset) + 36), 16)).split(b"\0")[0].decode()

    def refresh():
        _call(c, symbols["film_tick"])
        return panel.refresh()

    before = refresh()
    fec = R + 0xB2E
    saved = val(c, fec, 1)
    writes = []
    c.hook_add(UC_HOOK_MEM_WRITE, lambda cpu, op, addr, size, v, data: writes.append(v), begin=fec, end=fec)
    # The reference is 1/8 at ADC 495. Read each 1/3 stop from the native V1.02 M table.
    table = unpack_from("<81H", image, 0x0806264A - L)
    limits = [table[10 + (10 * i + 1) // 3] for i in range(3, 22)]
    put(c, FILM, 1)
    seen = {}

    def verify(k):
        pixels = refresh()
        labels = panel.labels(film_ui=True)
        _film_ticket(pixels, labels, k)
        check(val(c, STATE + 4, 1) == k % 256 and val(c, STATE) == SHOT, ("RX trim", k))
        check(not writes and val(c, fec, 1) == saved, ("native FEC modified", k, writes))
        limit = limits[9 + k]
        check(_call(c, symbols["radio_width"]) == limit and val(c, STATE + 16, 2) == limit * 10,
              ("RX timing", k, limit))
        digit = f"{abs(k) // 3}.{(0, 3, 7)[abs(k) % 3]}"
        check(text(4) == digit and text(12) == ("\ue686" if k < 0 else "\ue685"), ("RX readout", k))
        check(val(c, obj(0x18) + 36) == 9 + k, ("RX slider", k))
        check(all(not val(c, obj(i) + 28) & 1 for i in (4, 12, 0x14, 0x18, 0x3C, 0x44)), "hidden RX control")
        power = f"1/{128 >> ((12 + k) // 3)}" + ("", "+.3", "+.7")[k % 3]
        target = "1/8 → " + power if k else ("基准 1/8" if lang == "zh" else "Base 1/8")
        check(labels[1] == target and labels[2].endswith(f"{limit} µs"), ("RX target", k, labels))
        digest = sha256(pixels).digest()
        check(seen.setdefault(k, digest) == digest, ("inconsistent RX frame", k))

    k = 0
    verify(k)
    directions = [1] * 10 + [-1] * 19 + [1] * 9
    for direction in directions:
        _call(c, 0x117F4 if direction > 0 else 0x088A8)
        k = max(-9, min(9, k + direction))
        verify(k)
    check(k == 0 and len(set(seen.values())) == 19, "missing RX stops")
    for offset, event, expected in ((0x3C, 4, 1), (0x44, 4, 0), (0x14, 28, -1), (0x14, 28, -2)):
        _call(c, 0x3B870, obj(offset), event, 0)
        verify(expected)
    put(c, FILM, 0)
    check(refresh() == before and not writes, "native TTL display or FEC changed on return")
    _call(c, 0x117F4)
    check(writes and val(c, fec, 1) != saved, "native TTL dial not restored")
    _call(c, 0x088A8)
    check(len(writes) == 2 and val(c, fec, 1) == saved, "native TTL dial reversal")
    return {"detents": len(directions), "levels": len(seen), "limits_us": limits,
            "touches": 4, "ttl_equal_rgb565": True}


def _led_panel(image, engineering, wifi, lang, mode=0):
    panel = Panel(image, wifi, lang, mode)
    c = panel.c
    c.mem_write(FILM, bytes((1, 0, 1, 0x18 + engineering)))
    put(c, R + 0xA4, 14)
    put(c, R + 0x1650, 0x40003000, 4)  # watchdog address for the native LVGL timer
    put(c, R + 0xAEB, 4)  # saved brightness 5
    put(c, STATE, SHOT, 4)
    put(c, POWER, SHOT, 4)
    put(c, STATE + 4, 2)
    put(c, R + 0x95D, 255)
    put(c, 0x40020810, 0xFFFF, 4)
    panel.refresh()
    return panel


def _encoder(c, ticks, pressed=False, *, animate=True):
    # Active-low PC14, native scanner and LVGL input callback. Do not
    # manufacture a click by invoking the shortcut or its target directly.
    put(c, 0x40020810, 0xBFFF if pressed else 0xFFFF, 4)
    for _ in range(ticks):
        _call(c, 0x47398, 20)
        _call(c, 0x12124)
        if animate:
            _call(c, 0x47414)
        else:
            _call(c, 0x3D510, val(c, R + 0x1CE0C))


def _led_tap(c, x, y):
    # Feed the native pointer driver at the touch sample boundary. LVGL
    # decides which object (if any) owns the press and release.
    driver = val(c, val(c, R + 0x1048))
    timer = val(c, driver + 0x14)
    for pressed in (1, 0):
        put(c, R + 0x137C, x, 2)
        put(c, R + 0x137E, y, 2)
        put(c, R + 0x1380, pressed)
        _call(c, 0x47398, 20)
        _call(c, 0x3D510, timer)
    _encoder(c, 10)


def _led_keys(panel):
    c = panel.c

    def box(offset):
        return unpack_from("<4h", c.mem_read(val(c, R + offset) + 20, 8))

    def verify(on, blank):
        pixels = panel.refresh()
        states = tuple(val(c, R + offset, 1) for offset in (0xAEA, 0x1581, 0xAF3, 0x158C))
        check(states == (on, on, blank, blank), ("LED taps", states, on, blank))
        for x, enabled in ((25, on), (184, blank)):
            color, = unpack_from("<H", pixels, (320 * 70 + x) * 2)
            check(color == (0xFD00 if enabled else 0x2124), ("LED key color", x, hex(color)))
        check(bool(val(c, val(c, R + 0x1F0C) + 28) & 1) != bool(on), "LED track visibility")

    verify(1, 0)
    for off, left in ((0x1EF4, 6), (0x1F00, 163)):
        check(box(off) == (left, 6, left + 150, 93), "LED key bounds")
        x, y, x2, y2 = box(off + 4)
        check(left < x < x2 < left + 150 and 6 < y < y2 < 93 and
              abs(x + x2 - 2 * left - 150) <= 1 and abs(y + y2 - 99) <= 1, "LED label")
        check(val(c, val(c, R + off + 8) + 28) & 1, "small switch visible")
    check(box(0x1F0C) == (9, 103, 310, 162), "LED slider bounds")
    level = val(c, R + 0xAEB, 1)
    taps = [(159, 50, 1, 0), (80, 96, 1, 0),  # gutters
            (81, 50, 0, 0), (21, 80, 1, 0),  # label, lower left
            (238, 50, 1, 1), (300, 19, 1, 0)]  # label, upper right
    for x, y, on, blank in taps:
        _led_tap(c, x, y)
        verify(on, blank)
        check(val(c, R + 0xAEB, 1) == level, ("tap changed brightness", x, y))
    return {"key_px": [151, 88], "slider_px": [302, 60], "taps_xy_on_blank": taps}


def _led_roundtrip(image, engineering, wifi, symbols):
    """PC14 release, native foreground/page dispatch and real ARM gate fixtures."""
    from godox_it32r_fttl_test import DWT, pulse
    from godox_it32r_radio_test import Radio

    panel = _led_panel(image, engineering, wifi, "zh")
    c = panel.c
    home = 2 if wifi else 0

    def byte(off):
        return val(c, R + off, 1)

    def expect(page, on, level):
        check(byte(0xBE7) == byte(0x973) == page, ("wrong LED page", page, byte(0xBE7), byte(0x973)))
        check(byte(0xAEA) == byte(0x1581) == on and byte(0xAEB) + 1 == level,
              ("light or brightness", on, level, byte(0xAEA), byte(0x1581), byte(0xAEB)))
        check(val(c, FILM, 1) == 1 and byte(0x828) == wifi and not byte(0xAFB), "lost FTTL")

    def dispatch():
        _call(c, 0x23180)  # film_tick followed by the LED foreground hook
        _call(c, 0x47CD8)  # native screen task consumes home requests
        _encoder(c, 26)
        _call(c, 0x47CD8)

    def short():
        _encoder(c, 6, True)
        _encoder(c, 3)
        dispatch()

    def activity(seq, *, stale=False, held=False):
        if wifi:
            buf = R + 0x10000
            c.mem_write(buf, bytes([0xD5, 0xE3, seq, 0xE3 ^ 0xA7 ^ seq]))
            check(_call(c, symbols["film_hint_rx"], buf) == 1, "missing radio hint")
            if stale:
                _call(c, 0x47398, 351)
        else:
            trace = R + 0x1D210
            put(c, trace, seq + int(held), 4)
            put(c, trace + 4, (val(c, R + 0x1100) - (501 if stale else 0)) & 0xFFFFFFFF, 4)
            for off, n in ((12, 0xA5), (18, seq), (19, 1), (22, 1)):
                put(c, trace + off, n)
        dispatch()

    check(symbols["foreground"] == 0x9863E, "LED foreground moved")
    _encoder(c, 2)
    short()
    expect(11, 1, 5)
    put(c, R + 0x94, 1, 4)
    _encoder(c, 2)
    expect(11, 1, 6)
    short()
    expect(home, 0, 6)
    for _ in range(160):
        _call(c, 0x14B40)
    check(not val(c, 0x40000034), "LED PWM still active after SET")
    short()
    expect(11, 1, 6)
    _led_tap(c, 207, 123)
    short()  # touch cancels LVGL editing, SET must still close
    expect(home, 0, 6)
    short()
    activity(1, stale=True)
    expect(11, 1, 6)
    activity(2)
    expect(home, 1, 6)
    short()
    expect(11, 1, 6)
    activity(2, held=True)
    expect(11, 1, 6)
    check(not val(c, R + 0x1FC00), "meter activity counted as a shot")

    # Fire only inside Unicorn. Use the same CPU that owns the displayed page.
    if wifi:
        radio = Radio(image, engineering, cpu=c, anchor=val(c, STATE))
        radio.receive().verify(3, us=152)  # 106 us reference with +2 thirds
    else:
        c.mem_map(0xE000E000, 4096)
        c.mem_map(0xE0001000, 4096)
        for addr, n in ((R + 0xBDC, 168000000), (0xE000EDFC, 1 << 24), (DWT - 4, 1),
                        (DWT, 0xFFFFFE00), (0x4002641C, R + 0x1510), (0x40026414, 0)):
            put(c, addr, n, 4)
        for off, n in ((0x9F2, 0), (0xA03, 3), (0xB07, 20)):
            put(c, R + off, n)
        check(pulse(c, 12)[0] == 12, "wired LED shot")
    check(val(c, R + 0x1FC00) == 1, "LED shot missing")
    dispatch()
    expect(home, 1, 6)
    short()
    expect(11, 1, 6)
    short()
    expect(home, 0, 6)
    return dict(set_off=True, touch_then_set_off=True, stale_ignored=True, half_keeps_light=True,
                held_ignored=True, shot_keeps_light=True, reopened_level=6, final_off=True)


def _led_controls(image, engineering, wifi, lang):
    panel = _led_panel(image, engineering, wifi, lang)
    c = panel.c
    home = 2 if wifi else 0
    samples = {}
    levels = {}

    def byte(off):
        return val(c, R + off, 1)

    def settings():
        return (val(c, STATE), val(c, POWER), val(c, STATE + 4, 1),
                val(c, FILM, 1), byte(0xB2E), byte(0xAFB), byte(0x828), byte(0x158C))

    def frame(tag):
        png = rgb565_png(panel.refresh(), 320, 172)
        name = f"it32r_led_{'engineering' if engineering else 'photo'}_{wifi}_{lang}_{tag}.png"
        samples[name] = sha256(png).hexdigest()

    def readout(n):
        group, slider = val(c, R + 0x1054), val(c, R + 0x1F0C)
        check(byte(0xBE7) == byte(0x973) == 11 and byte(0xAEA) == byte(0x1581) == 1, "LED page")
        check(_call(c, 0x3C4D4, group) == slider and val(c, group + 28, 1) & 2, "LED focus")
        label = val(c, R + 0x1F24)
        actual = bytes(c.mem_read(val(c, label + 36), 4)).split(b"\0")[0]
        check(not val(c, label + 28) & 1 and int(actual) == n == byte(0xAEB) + 1,
              ("LED value", n, actual, byte(0xAEB)))
        check(settings() == saved, ("changed camera settings", saved, settings()))
        # Let the original dimmer ramp settle in the emulated timer registers.
        for _ in range(160):
            _call(c, 0x14B40)
        compare = val(c, 0x40000034)
        check(compare == (182 if n == 1 else 140 + (n - 1) * 1120 // 9), ("PWM", n, compare))
        levels[n] = compare

    _encoder(c, 2)
    if lang == "en":
        _call(c, 0x117F4)  # FTTL home after a native wheel event, selection 6
        check(byte(0xB1C) == 6, "unexpected home selection")
    saved = settings()
    _encoder(c, 6, True)
    check(byte(0xBE7) == home and not byte(0xAEA), "LED on before SET release")
    _encoder(c, 22)
    readout(5)
    frame("open")
    n = 5
    steps = [1] * 6 + [-1] * 10 + [1]
    for i, direction in enumerate(steps):
        put(c, R + 0x94, direction & 0xFFFFFFFF, 4)
        _encoder(c, 2)
        n = max(1, min(10, n + direction))
        readout(n)
        if i == 0:
            frame("first")
        if i == 4:
            frame("max")
            number = val(c, R + 0x1F24)
            track = val(c, R + 0x1F18)
            check(val(c, number + 24, 2) < val(c, track + 20, 2), "two-digit LED level overlaps track")
    check(len(levels) == 10, "missing brightness levels")
    _call(c, 0x30DB0, 7)  # native return, including the animated screen replacement
    _encoder(c, 26)
    check(byte(0xBE7) == byte(0x973) == home and byte(0xAEA) and settings() == saved, "LED return")
    # On returning to RX the channel indicator occupies the first 43 px.
    _film_header(panel.refresh(), shift=43 if wifi else 0)
    _encoder(c, 6, True)
    _encoder(c, 22)
    readout(n)
    buttons = _led_keys(panel)
    readout(n)
    for direction in (1, -1):
        put(c, R + 0x94, direction & 0xFFFFFFFF, 4)
        _encoder(c, 2)
        n += direction
        readout(n)
    buttons["wheel_after_touch"] = [n, n + 1, n]
    put(c, R + 0xB69, 1)
    _call(c, 0x14B40)
    check(not byte(0xAEA) and not val(c, 0x40000034), "low battery did not stop LED")
    return {"steps": steps, "pwm_compare_1_to_10": [levels[i] for i in range(1, 11)],
            "reopen_level": n, "buttons": buttons, "low_battery_stop": True, "replayed_png": samples}


def _led_guards(image, engineering):
    cases = {
        "ttl": {FILM: 0}, "manual": {MODE: 1}, "multi": {MODE: 2},
        "unpaired": {FILM + 2: 0}, "wrong_peer": {FILM + 3: 0x19 - engineering},
        "busy": {FILM + 1: 1}, "sync": {MODE: 16}, "wrong_brand": {SHOE: 1},
        "locked": {R + 0xB88: 1}, "wake": {R + 0x9D: 16, R + 0xA5: 48},
        "overlay": {R + 0xDB0: 1}, "transition": {R + 0xBE2: 1}, "long": {},
        "low": {R + 0xB69: 1}
    }
    for name, fields in cases.items():
        panel = _led_panel(image, engineering, 0, "zh", fields.get(MODE, 0))
        c = panel.c
        for addr, value in fields.items():
            put(c, addr, value)
        _encoder(c, 1, animate=False)
        _encoder(c, 34 if name == "long" else 6, True, animate=False)
        _encoder(c, 2, animate=False)
        check(not val(c, R + 0xAEA, 1) and not val(c, R + 0x1581, 1), ("unwanted LED", name))
        check((val(c, R + 0xBE7, 1) == 11) == (name == "low"), ("wrong page", name))
        if name == "ttl":
            check(val(c, R + 0xB1C, 1) == 6, "stock TTL SET lost")
    return list(cases)


def _screens(image, engineering, symbols, *, stock, film_ui=False):
    rev = 0x18 + engineering
    profile = "engineering" if engineering else "photo"
    if film_ui:
        profile = "film_" + profile
    originals, samples = {}, {}
    for wifi, role in ((0, "dock"), (4, "rx")):
        for lang in ("zh", "en"):
            key = f"{role}_{lang}"
            for mode in range(2 if wifi else 3):
                frame = Panel(image, wifi, lang, mode).refresh()
                check(frame == _factory_frame(stock, wifi, lang, mode), ("stock UI changed", key, mode))
                originals[f"{key}_{mode}"] = sha256(frame).hexdigest()
            panel = Panel(image, wifi, lang)
            c = panel.c
            c.mem_write(FILM, bytes((int(bool(wifi)), 0, 1, rev)))
            if not wifi:
                tile = val(c, R + 0x194C)
                for expected in (1, 2, 0):
                    _call(c, 0x3B870, tile, 4, 0)
                    check(val(c, MODE, 1) & 3 == expected, "quick tile mode cycle")
                check(val(c, FILM, 1) == 1, "FTTL selection failed")
            cases = [
                ("empty", 0, 0),
                ("reference", SHOT, 0),
                ("maximum", 2 << 28 | 495 << 16 | 35000, 4 << 28 | 495 << 16 | 35000),
            ]
            if film_ui:
                timer = 2 << 28 | 495 << 16 | 15555
                cases.extend((("timer", timer, timer),
                              ("wide", 1 << 28 | 495 << 16 | 310, 4 << 28 | 495 << 16 | 33333)))
            for tag, ref, last in cases:
                put(c, STATE, ref, 4)
                if film_ui:
                    put(c, STATE + 4, int(bool(wifi) and tag == "wide"))
                put(c, STATE + 6, int(bool(last)))
                put(c, POWER, last or ref, 4)
                put(c, R + 0x95D, 255)
                _call(c, symbols["film_tick"])
                pixels = panel.refresh()
                labels = panel.labels(film_ui=film_ui)
                if film_ui:
                    _film_header(pixels)
                    if wifi and ref:
                        _film_ticket(pixels, labels, int(tag == "wide"))
                    elif not wifi:
                        check(labels.get(0) == "lmmmmmmrlmmmmmmr" and len(labels) == 6, ("film strip", labels))
                expected = {
                    "empty": ("暂无合体记录", "No on-camera shot"),
                    "reference": (("基准 1/8", "Base 1/8") if wifi else ("相机触发停止", "Camera stop")),
                    "maximum": ("已达最大闪光时长", "Max duration"),
                    "timer": ("灯内超时停止", "Flash timer cutoff"),
                    "wide": ("1/128+.3 → 1/128+.7" if wifi else "1/128+.3",) * 2,
                }[tag][lang == "en"]
                check(expected in labels.values(), ("wrong FTTL labels", key, tag, labels))
                name = f"it32r_ui_{profile}_{key}_{tag}.png"
                png = rgb565_png(pixels, 320, 172)
                samples[name] = sha256(png).hexdigest()
    return {"native_equal_rgb565": originals, "replayed_png": samples}


def test(image, engineering, *, stock, film_ui=True, film_led=True):
    """Bind every symbol to the actual candidate image, then run the replay."""
    import build_it32r_fttl as fw
    source = transform
    if film_ui:
        from godox_it32r_ui import film_transform
        source = film_transform
    code, symbols = ui._entry(engineering, transform=source)
    check(image[ui.APP:ui.APP + len(code)] == code, "candidate UI does not match the build")
    fw.verify_stock(stock)
    report = {
        "factory_about": _about(stock, "V1.02"),
        "about": _about(image, "F1.0"),
        "charge_screen": _charge_screen(stock, image, engineering),
        "sync_cases": _modes(image, 0x18 + engineering),
        "adc_cases": _widths(image, symbols),
        "key_masks": _keys(image),
        "invalid_journal_cases": _journal(image),
        **_screens(image, engineering, symbols, stock=stock, film_ui=film_ui),
    }
    if film_ui:
        report["film_controls"] = {
            lang: _film_controls(image, engineering, symbols, lang) for lang in ("zh", "en")
        }
    if film_led:
        report["led_guards"] = _led_guards(image, engineering)
        report["led_roundtrip"] = {
            role: _led_roundtrip(image, engineering, wifi, symbols)
            for wifi, role in ((0, "dock"), (4, "rx"))
        }
        report["led_controls"] = {
            f"{role}_{lang}": _led_controls(image, engineering, wifi, lang)
            for wifi, role in ((0, "dock"), (4, "rx")) for lang in ("zh", "en")
        }
    return report
