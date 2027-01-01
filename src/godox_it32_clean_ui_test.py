"""Offline FTTL F1.0 UI tests. Run the linked Thumb code and native V1.18 LVGL."""

from struct import unpack_from

from unicorn.arm_const import (
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R8,
    UC_ARM_REG_SP,
)

import godox_it32_clean_ui as clean
import godox_it32_fttl_ui as ui
from godox_it32_clean_status import decode_status
from godox_it32_clean_rx_test import mounted
from godox_it32_power_read import decode_power, M_US
import godox_it32_clean_native as t
from godox_it32_fttl_storage import test_fttl_storage as verify_fttl_storage
from godox_x5n_replay import L, R, board, check, put, run
from godox_x5n_receiver_test import val


def about(image, expected):
    """Execute both branches through the real native format call, including its stack argument."""
    from unicorn.arm_const import UC_ARM_REG_R6, UC_ARM_REG_R7

    labels = []
    for english, prefix in ((0, "固件版本: "), (1, "Version: ")):
        cpu = board(L, image)
        cpu.reg_write(UC_ARM_REG_SP, R + 0x1F000)
        cpu.reg_write(UC_ARM_REG_R6, R + 0x152C)
        cpu.reg_write(UC_ARM_REG_R7, R + 0xD8)
        put(cpu, R + 0xD8, 8)
        put(cpu, R + 0x152C + 8, english)
        run(cpu, L + 0x4F2B4, 0x0804AC0A)
        fmt = bytes(cpu.mem_read(cpu.reg_read(UC_ARM_REG_R1), 32)).split(b"\0")[0].decode()
        args = (
            cpu.reg_read(UC_ARM_REG_R2),
            cpu.reg_read(UC_ARM_REG_R3),
            val(cpu, cpu.reg_read(UC_ARM_REG_SP)),
        )
        label = fmt % args[:fmt.count("%d")]
        check(label == prefix + expected, ("body version", label, expected))
        labels.append(label)
    return labels


def stock_home(image, wifi=0, *, mode=0, chinese=True):
    """Run stock startup, LVGL object creation and flush, no injected FTTL code."""
    from godox_it32_power_read import rgb565_png

    c = board(L, image)
    c.mem_map(0x10000000, 0x10000)
    run(c, L + 0x188, L + 0x262)
    c.mem_map(0x800B000, 0x1000)
    c.mem_write(t.FLASH, b"\xff" * 0x800)
    put(c, ui.BODY_SHOE_BRAND, 2)
    run(c, L + 0x497BC)
    run(c, t.INIT_DEFAULTS)
    language = val(c, R + 0xD8, 1)
    check(language in (8, 9), "factory language slot moved")
    put(c, R + 0x152C + language, int(not chinese))
    for addr, value in (
        (ui.WIRELESS_MODE, wifi),
        (ui.NATIVE_MODE, mode),
        (ui.BODY_SHOE_BRAND, 0 if wifi else 2),
        (R + 0x109, 1),
        (R + 0x10A, 0),
        (R + 0xB8, 0),
        (R + 0xB44, 1),
    ):
        put(c, addr, value)
    put(c, t.CAP, 495, 2)
    lcd = []

    def call(off, *args):
        for i, arg in enumerate(args):
            c.reg_write(UC_ARM_REG_R0 + i, arg)
        return run(c, L + off, count=90000000)

    def flush(cpu, *_):
        lcd.append(unpack_from("<4h", cpu.mem_read(cpu.reg_read(UC_ARM_REG_R1), 8)))
        cpu.reg_write(UC_ARM_REG_PC, L + 0x36F49)

    for pc in (0x3DCD8, 0x44320, 0x44374, 0x4B4AC):
        call(pc)
    t.stub(c, 0x08036C88, flush)
    call(0x47D5A)
    call(0x42398, val(c, call(0x36F54) + 16))
    call(0x26234, 0)
    check(lcd == [(0, 0, 319, 171)], "stock LCD flush")
    return rgb565_png(bytes(c.mem_read(R + 0x1F94, 320 * 172 * 2)), 320, 172)


def factory_comparison(stock, images, screens):
    """The two profiles must keep all five native home screens pixel-identical."""
    from hashlib import sha256

    values = {"stock": about(stock, "V1.18"), "screens": {}}
    for profile, image in zip(("Photo", "Engineering"), images, strict=True):
        values[profile] = about(image, "F1.0")
    for wifi, modes in ((0, ("ttl", "m", "multi")), (4, ("ttl", "m"))):
        for mode, label in enumerate(modes):
            for zh in (True, False):
                name = f"{'rx' if wifi else 'dock'}-{label}-{'zh' if zh else 'en'}"
                original = stock_home(stock, wifi, mode=mode, chinese=zh)
                for im in images:
                    check(
                        stock_home(im, wifi, mode=mode, chinese=zh) == original,
                        ("stock LVGL mismatch", name),
                    )
                values["screens"][name] = sha256(original).hexdigest()
                if mode == 0:
                    prefix = "" if zh else "en-"
                    role = "rx" if wifi else "dock"
                    check(
                        screens[prefix + role + "-native"] == original,
                        ("FTTL overlay leaked into native TTL", name),
                    )
                    screens[prefix + "stock-" + role] = original
    return values


def _status(c):
    buf = R + 0x14000
    check(t.invoke(c, "film_usb", buf, 0x113) == 64, "FTR4 length")
    return decode_status(bytes(c.mem_read(buf, 64)), revision=t.REV)


def _corrupt(image):
    c = t.cold(image)
    t.lamp_init(c)
    old = t.serialize(c)
    put(c, clean.STATE, mounted(1060), 4)
    saved = t.serialize(c)
    check(val(c, clean.STATE) == mounted(1060) and saved != old, "saved lock")
    bad = []
    for offset in (1, *clean.JOURNAL_FIELDS):
        for bit in range(0 if offset == 1 else 1, 8):
            b = bytearray(saved)
            b[offset] ^= 1 << bit
            bad.append(bytes(b))
    for n in range(4, 80, 4):
        bad.append(saved[:n] + b"\xff" * (80 - n))
    for i, record in enumerate(bad):
        c = t.cold(image, [old, record])
        for cycle in range(2):
            status = _status(c)
            check(
                val(c, ui.FILM_MODE, 1) == 2
                and status["requires_confirmation"]
                and not any(status[k] for k in ("fttl", "locked_rx", "last_mounted", "last_live")),
                f"bad record {i}, power cycle {cycle} fell back to a longer exposure",
            )
            locked = t.serialize(c)
            check(not locked[1] & 0xE0, "fault record enabled older FTTL readers")
            c = t.cold(image, [locked])
        check(
            t.invoke(c, "film_choose") == 1 and val(c, ui.NATIVE_DIRTY, 1),
            "mode acknowledgement did not request a native save",
        )
        recovered = t.cold(image, [t.serialize(c)])
        check(
            not val(recovered, ui.FILM_MODE, 1) and not _status(recovered)["requires_confirmation"],
            "confirmation did not persist ordinary TTL",
        )
    print(f"PASS: {len(bad)} corrupt records, lock on reload and explicit TTL acknowledgement")
    return bad[8]


def _sync(image):
    c = board(L, image)
    regs = {"r0": UC_ARM_REG_R0, "r1": UC_ARM_REG_R1, "r8": UC_ARM_REG_R8}
    current = t.REV
    # Film flag, native mode, role, shoe brand, binding, revision, suppress H.
    cases = [
        (1, 0, 0, 2, 1, current, True),
        (1, 8, 0, 2, 1, current, True),
        (1, 0, 4, 0, 1, current, True),  # genuine detached RX
        (1, 0, 4, 2, 1, current, True),
        (0, 0, 0, 2, 1, current, False),
        (2, 0, 0, 2, 1, current, False),
        (1, 1, 0, 2, 1, current, False),
        (1, 2, 0, 2, 1, current, False),
        (1, 0, 3, 2, 1, current, False),
        (1, 0, 0, 1, 1, current, False),
    ]
    for wifi in (0, 4):
        cases.append((1, 0, wifi, 2, 0, current, False))
        cases.extend((1, 0, wifi, 2, 1, rev, False) for rev in (0, 0x12, 0x14, 0x15, current ^ 1))
    for film, mode, wifi, brand, peer, rev, suppress in cases:
        for addr, value in (
            (ui.FILM_MODE, film),
            (ui.NATIVE_MODE, mode),
            (ui.WIRELESS_MODE, wifi),
            (ui.BODY_SHOE_BRAND, brand),
            (ui.FILM_PEER, peer),
            (ui.FILM_PEER_REVISION, rev),
        ):
            put(c, addr, value)
        for off, _, reg in ui.SYNC_SITES:
            put(c, ui.SYNC_SELECTOR, 1)
            c.reg_write(UC_ARM_REG_R2, ui.SYNC_SELECTOR - 14)
            c.reg_write(UC_ARM_REG_R3, ui.NATIVE_MODE)
            if reg:
                c.reg_write(regs[reg], mode | 0x80)
            sp = c.reg_read(UC_ARM_REG_SP)
            run(c, L + off, L + off + 4)
            check(val(c, ui.SYNC_SELECTOR, 1) == int(not suppress), f"H selector {off:#x}")
            if reg:
                check(c.reg_read(regs[reg]) == (mode | 0x80 | (0 if suppress else 16)), f"H mode {off:#x}")
            else:
                check(c.reg_read(UC_ARM_REG_R0) == int(not suppress), "H selector reload")
            check(
                c.reg_read(UC_ARM_REG_SP) == sp and c.reg_read(UC_ARM_REG_R3) == ui.NATIVE_MODE,
                "sync hook damaged stack or pointer",
            )
    return len(cases) * len(ui.SYNC_SITES)


LABELS_ZH = {
    "PROFILE ERROR": "设置异常",
    "PAIR X5 N": "请吸合 X5 N",
    "CHECK X5 FW": "请检查 X5 固件",
    "TURN H OFF": "请关闭高速同步",
    "USE TTL": "普通 TTL",
    "FTTL OFF": "FTTL 已停用",
    "TAP USE TTL IN MENU": "下拉选择普通 TTL",
}


def _languages(image):
    """Resolve every non-ASCII character through V1.18, then cycle both native layouts."""
    c = board(L, image)
    desc = R + 0x14000
    # Include every warning in the 20 px set, even when a character is also
    # used in the separate 22 px captions. A union minus captions lost 停.
    labels = (*LABELS_ZH.values(), "分体时将使用上次闪光功率暂无合体记录使用无线基准上限µ→<")
    ui_text = sorted({ch for text in labels for ch in text if ord(ch) > 127 or ch == "<"})
    checked = 0
    letters = set()
    for face, chars, maximum in (
        (0x0806AC48, ui_text, 20),
        (0x0806B22C, ui_text, 20),
        (L + clean.font.CAPTION, "上次闪光功率闪光时长µs相机触发停止灯内超时停止达到设定功率已达最大闪光时长", 22),
        (L + clean.font.LARGE, "功德Merit+0123456789<./", 42),
    ):
        for ch in chars:
            if ord(ch) > 127:
                letters.add(ch)
            for reg, value in zip(
                (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3),
                (face, desc, ord(ch), 0),
                strict=True,
            ):
                c.reg_write(reg, value)
            check(run(c, 0x080479D8), f"missing glyph for {ch}")
            resolved, adv, w, h = unpack_from("<IHHH", c.mem_read(desc, 10))
            c.reg_write(UC_ARM_REG_R0, resolved)
            c.reg_write(UC_ARM_REG_R1, ord(ch))
            addr = run(c, 0x08047998)
            check(
                0 < adv <= maximum
                and 0 < w <= maximum + 1
                and 0 < h <= maximum + 2
                and L <= addr < L + 0xA0000
                and any(c.mem_read(addr, (w * h + 1) // 2)),
                f"blank glyph for {ch}",
            )
            checked += 1
    for lang in (0, 1):
        c = t.cold(image)
        put(c, R + 0x152C + val(c, R + 0xD8, 1), lang)
        for k in range(2):
            record = t.serialize(c)
            c = t.cold(image, [record])
            slot = val(c, R + 0xD8, 1)
            check(
                slot in (8, 9) and val(c, R + 0x152C + slot, 1) == lang,
                "native language lost after save or reboot",
            )
    return dict(glyph_checks=checked, unique_cjk=len(letters), saved_language_reboots=4)


def _panel(image, wifi, damaged, screens=None, *, chinese=True):
    """Replay real LVGL and physical control handlers, including a damaged journal."""
    from unicorn import UC_HOOK_MEM_WRITE

    c = t.cold(image, [damaged])
    language = val(c, R + 0xD8, 1)
    check(language in (8, 9), "language slot moved")
    put(c, R + 0x152C + language, int(not chinese))
    check(val(c, ui.FILM_MODE, 1) == 2, "missing fault in live UI")
    for addr, value in (
        (ui.WIRELESS_MODE, wifi),
        (ui.FILM_PEER, 1),
        (ui.FILM_PEER_REVISION, t.REV),
        (ui.BODY_SHOE_BRAND, 0 if wifi else 2),
        (R + 0x109, 1),
        (R + 0x10A, 0),
        (R + 0xB8, 0),
        (R + 0xB44, 1),
    ):
        put(c, addr, value)
    put(c, t.CAP, 495, 2)
    base = R + (0x1BA8 if wifi else 0x1968)
    fec = R + (0xB2C if wifi else 0xB22)
    lcd, writes = [], []
    # Resolve each label with the *actual* font passed to LVGL to catch
    # missing Chinese characters after a layout/face change. Use separate
    # scratch RAM so this check can never paint into the LCD buffer.
    faces = {}
    tested = set()
    scratch = 0x30000000
    c.mem_map(scratch, 4096)

    def assigned(cpu, *_):
        faces[cpu.reg_read(UC_ARM_REG_R0)] = cpu.reg_read(UC_ARM_REG_R1)

    t.stub(c, 0x0804FF04, assigned)

    def call(off, *args):
        for i, arg in enumerate(args):
            c.reg_write(UC_ARM_REG_R0 + i, arg)
        return run(c, L + off, count=90000000)

    def event(obj, code=4):
        call(0x3B8E8, obj, code, 0)

    def content(o):
        return bytes(c.mem_read(val(c, o + 36), 112)).split(b"\0")[0].decode()

    def visible(o):
        return not val(c, o + 28) & 1

    def flush(cpu, *_):
        lcd.append(unpack_from("<4h", cpu.mem_read(cpu.reg_read(UC_ARM_REG_R1), 8)))
        cpu.reg_write(UC_ARM_REG_PC, L + 0x36F49)

    def refresh():
        # Let the original cache decide whether to repaint. Calling the
        # per-screen painters directly would mask a stale mode transition.
        t.invoke(c, "film_tick")
        call(0x47D5A)
        lcd.clear()
        call(0x42398, val(c, call(0x36F54) + 16))
        call(0x26234, 0)
        check(lcd == [(0, 0, 319, 171)], "native LCD flush")

    def hook(cpu, kind, addr, size, value, data):
        writes.append((cpu.reg_read(UC_ARM_REG_PC) - L, value))

    def inputs(enabled):
        # Tap both +/- buttons, run both dial handlers and drag the slider.
        # Hidden controls are addressed directly to exercise pending events.
        previous = val(c, fec, 1)
        writes.clear()
        for off in (0x3C, 0x44):
            event(val(c, base + off))
        call(0x11860)
        call(0x0893C)
        for _ in range(2):
            event(val(c, base + 0x14), 28)
        if enabled:
            expected = (
                {0x20DA6, 0x20E24, 0x11B54, 0x8C20, 0x1A3CA}
                if wifi
                else {0x1E82E, 0x1E8AC, 0x11B2E, 0x8BF6, 0x1EA76}
            )
            check(
                {x[0] for x in writes} == expected and writes[0][1] != previous,
                f"missing original FEC event {wifi}: {writes}",
            )
        else:
            check(not writes and val(c, fec, 1) == previous, f"read-only FEC accepted input {writes}")
        put(c, fec, previous)

    for pc in (0x3DCD8, 0x44320, 0x44374, 0x4B4AC):
        call(pc)
    t.stub(c, 0x08036C88, flush)
    c.hook_add(UC_HOOK_MEM_WRITE, hook, begin=fec, end=fec)
    mode, quick, main = (val(c, a) for a in (R + 0x1908, R + 0x1910, ui.MAIN_MODE_LABEL))
    sync, h = val(c, R + 0x18E8), val(c, R + 0x18F0)
    number = val(c, base + 4)
    controls = [val(c, base + i) for i in (0x14, 0x18, 0x3C, 0x44)]

    def verify_label(o, text, tag):
        face = faces[o]
        for ch in text:
            if (face, ch) in tested or ch.isspace():
                continue
            check(call(0x3B9D8, face, scratch, ord(ch), 0), ("missing glyph", tag, hex(face), ch))
            resolved, width, bw, bh = unpack_from("<IHHH", c.mem_read(scratch, 10))
            bitmap = call(0x3B998, resolved, ord(ch))
            check(
                width and bw and bh and L <= bitmap < L + 0xA0000
                and any(c.mem_read(bitmap, (bw * bh + 1) // 2)),
                ("empty glyph", tag, hex(face), ch),
            )
            tested.add((face, ch))

    def read_only(head, value, tile, label=None):
        refresh()
        if screens is not None:
            from godox_it32_power_read import rgb565_png

            pixels = bytes(c.mem_read(R + 0x1F94, 320 * 172 * 2))
            name = ("rx-" if wifi else "dock-") + (label or head.lower().replace(" ", "-"))
            screens[name] = rgb565_png(pixels, 320, 172)
        actual = tuple(content(o) for o in (main, number, quick))
        expected = tuple(LABELS_ZH.get(s, s) if chinese else s for s in (head, value, tile))
        check(
            actual == expected and content(h) not in ("SET", "设置"),
            f"wrong read-only view: {actual}, expect {expected}",
        )
        check(not any(map(visible, controls)), "FEC control still visible")
        # The centre and quick tile override their face at runtime.
        # The stock heading can inherit its face from the native style.
        for o, text in zip((main, number, quick), actual, strict=True):
            if o != main or o in faces:
                verify_label(o, text, head)
        for o in (main, number):
            x, y, x2, y2 = unpack_from("<4h", c.mem_read(o + 20, 8))
            check(0 <= x < x2 < (224 if o == main else 320) and 0 <= y < y2 < 172, "clipped warning")
        inputs(False)

    read_only("PROFILE ERROR", "TAP USE TTL IN MENU", "USE TTL")
    event(mode)
    refresh()
    check(not val(c, ui.FILM_MODE, 1) and content(main) == "TTL", "mode tap did not acknowledge fault")
    check(content(number) == "0.0" and all(map(visible, controls)), "stock TTL failed to restore controls")
    inputs(True)
    if not wifi:
        # A stale body cannot enter film through the original mode picker.
        for peer, rev, brand in (
            (0, t.REV, 2),
            (1, 0x12, 2),
            (1, 0x14, 2),
            (1, t.REV ^ 1, 2),
            (1, t.REV, 1),
            (1, t.REV, 2),
        ):
            put(c, ui.FILM_PEER, peer)
            put(c, ui.FILM_PEER_REVISION, rev)
            put(c, ui.BODY_SHOE_BRAND, brand)
            for expected in (1, 2, 0):
                event(mode)
                check(val(c, ui.NATIVE_MODE, 1) & 3 == expected, "native TTL/M/Multi sequence")
            check(
                val(c, ui.FILM_MODE, 1) == int(peer and brand == 2 and rev == t.REV),
                "film option did not follow X5 version",
            )
    else:
        # RX keeps a stored binding without requiring an attached brand.
        put(c, ui.FILM_MODE, 1)
    # Read the native labels, hit areas and frame after each interaction.
    state = clean.STATE
    tags = []

    def decor(tag=None):
        refresh()
        refs = [val(c, state + 64 + 4 * i) for i in range(6)]
        lines = {}
        boxes = []
        for i, o in enumerate(refs):
            if not o or not visible(o):
                continue
            x, y, x2, y2 = unpack_from("<4h", c.mem_read(o + 20, 8))
            check(
                0 <= x <= x2 < 320 and 0 <= y <= y2 < 172,
                ("cropped label", wifi, tag, content(o), x, y, x2, y2),
            )
            if wifi and i == 1 and y < 25:
                check(
                    x >= 62 and x2 < 253, ("RX header touches mode or status icons", tag, content(o), x, x2)
                )
            lines[i] = content(o)
            for old_name, left, top, right, bottom in boxes:
                check(
                    right < x or bottom < y or x2 < left or y2 < top,
                    ("overlapping labels", tag, old_name, lines[i]),
                )
            boxes.append((lines[i], x, y, x2, y2))
            verify_label(o, lines[i], tag)
        if tag:
            from godox_it32_power_read import rgb565_png

            tags.append(tag)
            if screens is not None:
                pixels = bytes(c.mem_read(R + 0x1F94, 320 * 172 * 2))
                screens[("rx-" if wifi else "dock-") + tag] = rgb565_png(pixels, 320, 172)
        return lines

    def header():
        check(content(main) == content(quick) == "FTTL" and content(h) not in ("SET", "设置"), "extra mode")
        if not wifi:
            check(not visible(val(c, R + 0x19B4, 4)), "distance bar still enabled in FTTL")

    def publish(dock, latest=None):
        put(c, state, dock, 4)
        put(c, state + 4, 0, 4)
        put(c, state + 6, int(latest is not None))
        put(c, clean.POWER_STATE, latest if latest is not None else dock, 4)
        put(c, R + 0x95D, 255)

    def tr(en, zh):
        return zh if chinese else en

    def check_stop(lines, word):
        stop = {
            2: tr("Flash timer cutoff", "灯内超时停止"),
            4: tr("Power reached", "达到设定功率"),
        }.get(word >> 28, tr("Camera stop", "相机触发停止"))
        adc = word >> 16 & 4095
        bound = 3500 * 495**2 // adc**2 if 448 <= adc < 495 else 3500
        if (word & 65535) >= bound * 10 and decode_power(word)["approx_manual"] == "1/1":
            stop = tr("Max duration", "已达最大闪光时长")
        check(lines[4] == stop, ("incorrect end source", stop, lines))

    publish(0)
    blank = decor("empty")
    check(
        tr("No on-camera shot", "暂无合体记录") in blank.values() and not any(map(visible, controls)),
        ("empty reference", blank),
    )
    header()
    for lang in (int(chinese), int(not chinese)):
        put(c, R + 0x152C + language, lang)
        result = decor()
        check(("No on-camera shot" if lang else "暂无合体记录") in result.values(), "language switch stale")
    event(sync)
    check(not val(c, ui.NATIVE_MODE, 1) & 16 and not val(c, ui.SYNC_SELECTOR, 1), "HSS in FTTL")
    saved_fec = val(c, fec, 1)
    gate_writes = []
    c.hook_add(
        UC_HOOK_MEM_WRITE, lambda _, a, x, z, v, d: gate_writes.append(v), begin=0x40020018, end=0x40020018
    )
    if not wifi:
        for word, tag in [
            (mounted(690), "camera"),
            (mounted(10409, 495, 2), "limit"),
            (mounted(35281, 510, 2), "maximum"),  # F1.19 recorded 3528.1 us, raw timer limit
            (mounted(35000, 495, 1), "maximum-camera"),
            (mounted(34999, 495, 1), "near-maximum"),
            (mounted(40520, 460, 1), "adjusted"),
            (mounted(35000, 460, 1), "below-adjusted"),
            (mounted(42720, 448, 2), "maximum-low-voltage"),
            (mounted(1480, 460), "fraction"),
            (mounted(310), "third"),
            (mounted(80), "low"),
            (0xFFFFFFFF, "invalid"),
        ]:
            publish(word)
            lines = decor(tag)
            header()
            check(not any(map(visible, controls)), "dock enabled hidden controls")
            check(
                lines[0] == tr("Last power", "上次闪光功率")
                and lines[1] == tr("Duration  µs", "闪光时长 µs"),
                "measurement labels",
            )
            if word == 0xFFFFFFFF:
                check(
                    lines[2] == lines[3] == "--" and lines[4] == blank[4],
                    "invalid shot reused old measurement",
                )
                continue
            a = decode_power(word)
            check(
                lines[2] == (a["approx_manual"] or "<1/128") and lines[3] == f"{a['gate_us']:g}",
                ("wrong power", lines, a),
            )
            check_stop(lines, word)
            if tag in ("maximum", "maximum-camera", "maximum-low-voltage", "adjusted"):
                check(lines[2] == "1/1" and lines[4] == tr("Max duration", "已达最大闪光时长"), tag)
            if tag in ("near-maximum", "below-adjusted"):
                check(lines[2] == "1/1" and lines[4] == tr("Camera stop", "相机触发停止"), tag)
        publish(mounted(690))
        normal = decor()
        for off in (0x3C, 0x44, 0x14, 0x14):
            event(val(c, base + off), 28 if off == 0x14 else 4)
        check(not val(c, state + 56), "touch earned merit")

        def turn(n):
            for i in range(n):
                call((0x893C, 0x11860)[i & 1])

        put(c, t.TIME, 0xFFFFFFE0, 4)
        turn(10)
        check(
            decor("guard") == normal and val(c, state + 7, 1) == 10 and val(c, state + 56) == 0,
            "guard opened early",
        )
        call(0x11860)
        lines = decor("merit")
        check(lines == {0: "*", 1: tr("Merit+1", "功德+1")} and val(c, state + 56) == 1, ("merit", lines))
        put(c, t.TIME, 120, 4)
        check(decor("lift") == lines and val(c, state + 5, 1) == 2, "missing mallet lift")
        for i in range(23):
            call((0x893C, 0x11860)[i & 1])
        check(decor("merit-total")[1] == tr("Merit+24", "功德+24"), "missed/bounced wheel events")
        check(val(c, state) == mounted(690) and val(c, state + 4, 1) == 0, "dock wheel edited power")
        put(c, t.TIME, 5119, 4)
        check(decor() == lines | {1: tr("Merit+24", "功德+24")}, "timeout one tick early")
        put(c, t.TIME, 5120, 4)
        check(decor("expired") == normal and val(c, state + 7, 1) == 0, "5s timeout didn't clear game")
        turn(10)
        put(c, t.TIME, 10120, 4)
        call(0x893C)
        check(decor() == normal and val(c, state + 7, 1) == 1, "stale unlock sequence")
        turn(10)
        check(decor()[1].endswith("+25"), "session total lost on return")
        for n in (999, 9999, 99999, 999999):
            put(c, state + 56, n - 1, 4)
            call(0x893C)
            check(decor("merit-" + str(n))[1] == tr("Merit+", "功德+") + str(n), "misaligned large tally")
        call(0x893C)
        check(decor()[1] == tr("Merit+999999", "功德+999999"), "merit counter overflow")
        publish(mounted(690))
        check(decor() == normal, "new shot left merit showing")
    else:
        call(0x11860)
        check(not val(c, state + 4, 1), "trim without reference")
        unbound = mounted(618, 495, 3)
        publish(0, unbound)
        check_stop(decor("unlocked"), unbound)
        word = mounted(690)
        publish(word)
        lines = decor("locked")
        header()
        check(
            lines[0] == tr("Uses last on-camera power", "分体时将使用上次闪光功率")
            and lines[1] == tr("Base 1/16", "基准 1/16")
            and lines[2].endswith("69 µs"),
            ("lock info", lines),
        )
        check(all(map(visible, controls)), "RX controls not restored")

        def step(want, tag=None):
            lines = decor(tag)
            i = abs(want)
            sign = content(val(c, base + 12))
            digit = f"{i // 3}.{(0, 3, 7)[i % 3]}"
            status = _status(c)
            check(
                status["trim_thirds"] == want and val(c, state) == word and val(c, fec, 1) == saved_fec,
                ("RX value not isolated", want, status),
            )
            check(
                content(number) == digit and sign == ("\ue686" if want < 0 else "\ue685"),
                ("FEC display", want, content(number), sign),
            )
            cap = M_US[9 + want] if want else 69
            target = decode_power(mounted(10 * cap))["approx_manual"]
            check(
                lines[1] == ("1/16 → " + target if want else tr("Base 1/16", "基准 1/16")),
                ("displayed reference and target", want, lines[1]),
            )
            check(
                status["rx_ceiling_us"] == cap and lines[2].endswith(f"{cap} µs"),
                ("reference target", want, lines),
            )
            return lines

        step(0)
        for k in range(1, 11):
            call(0x11860)
            step(min(k, 9), {1: "plus", 3: "plus-one", 9: "maximum"}.get(k))
        for k in range(8, -11, -1):
            call(0x893C)
            step(max(-9, k), {-1: "minus", -9: "minimum"}.get(k))
        for _ in range(9):
            call(0x11860)
        step(0)
        event(val(c, base + 0x3C))
        step(1)
        event(val(c, base + 0x44))
        step(0)
        event(val(c, base + 0x14), 28)
        step(-1)
        event(val(c, base + 0x14), 28)
        step(-2)
        call(0x11860)
        step(-1)
        call(0x11860)
        step(0)
        check(not val(c, state + 56), "RX wheel counted merit")
        for latest, tag in [
            (mounted(582, 495, 3), "radio-stop"),
            (mounted(690, 495, 4), "local"),
        ]:
            publish(word, latest)
            lines = decor(tag)
            check(
                lines[2].endswith(f"{(latest & 65535) / 10:g} µs") and lines[1].endswith("1/16"),
                "gate overwrote lock",
            )
            check_stop(lines, latest)
        hard_limit = mounted(35000, 495, 2)
        publish(mounted(35000, 495, 2), hard_limit)
        lines = decor("limit")
        check_stop(lines, hard_limit)
        check(lines[2].endswith("3500 µs") and lines[1].endswith("1/1"), "wrong cap sample")
        # A dial change can alter the next ceiling, never the previous reason.
        call(0x893C)
        check_stop(decor(), hard_limit)
        saved_adc = val(c, t.CAP, 2)
        for latest, tag in [
            (mounted(35281, 510, 3), "maximum-radio"),
            (mounted(34999, 495, 3), "near-maximum"),
            (mounted(42761, 448, 2), "maximum-low-voltage"),
            (mounted(40519, 460, 4), "below-adjusted"),
        ]:
            publish(hard_limit, latest)
            put(c, t.CAP, 448 if (latest >> 16 & 4095) >= 495 else 510, 2)
            lines = decor(tag)
            check_stop(lines, latest)
            check(lines[2].endswith(f"{(latest & 65535) / 10:g} µs"), ("lost duration", lines))
            check((lines[4] == tr("Max duration", "已达最大闪光时长")) == tag.startswith("maximum-"), tag)
        put(c, t.CAP, saved_adc, 2)
        publish(0, hard_limit)
        check_stop(decor("maximum-no-anchor"), hard_limit)
        publish(word, mounted(690, 495, 4))
        call(0x11860)
        check_stop(decor(), mounted(690, 495, 4))
        for anchor, k, n in [
            (mounted(310), -1, "third"),
            (mounted(280), 0, "low"),
            (mounted(10409, 495, 2), -9, "long"),
        ]:
            publish(anchor)
            for _ in range(12):
                call(0x893C)
            check(_status(c)["trim_thirds"] == k, "trim exceeded native power range")
            decor(n)
        publish(mounted(310))
        call(0x11860)
        check(decor("two-fractions")[1] == "1/128+.3 → 1/128+.7", "long adjusted label")
        publish(mounted(10409, 495, 2))
        call(0x11860)
        check(val(c, state + 4, 1) == 1 and _status(c)["rx_ceiling_us"] == 3500, "no RX full power")
        check(decor()[1] == "1/2+.7 → 1/1", "full power label")
        call(0x11860)
        check(val(c, state + 4, 1) == 1, "RX override exceeded full power")
    check(
        1 not in gate_writes and val(c, fec, 1) == saved_fec,
        "screen action fired lamp or changed native FEC",
    )
    publish(mounted(1060))
    decor()
    for bound, rev, title in (
        (0, 0, "PAIR X5 N"),
        (1, 0x14, "CHECK X5 FW"),
        (1, t.REV ^ 1, "CHECK X5 FW"),
    ):
        put(c, ui.FILM_PEER, bound)
        put(c, ui.FILM_PEER_REVISION, rev)
        read_only(title, "FTTL OFF", "USE TTL")
    put(c, ui.FILM_PEER_REVISION, t.REV)
    for brand in (1, 3, 255):
        put(c, ui.BODY_SHOE_BRAND, brand)
        read_only("PAIR X5 N", "FTTL OFF", "USE TTL")
    put(c, ui.BODY_SHOE_BRAND, 0 if wifi else 2)
    put(c, ui.NATIVE_MODE, 16)
    read_only("TURN H OFF", "FTTL OFF", "USE TTL")
    put(c, ui.NATIVE_MODE, 0)
    refresh()
    check(content(main) == "FTTL" and content(h) not in ("SET", "设置"), "incorrect restored mode")
    event(mode)
    refresh()
    check(content(main) == ("FTTL" if wifi else "TTL"), "extra film mode")
    if not wifi:
        check(
            visible(val(c, R + 0x19B4)) and not decor("native"),
            "distance bar failed to return or overlay leaked",
        )
        inputs(True)
    else:
        put(c, ui.FILM_MODE, 0)
        check(not decor("native") and content(number) == "0.0", "native RX did not recover")
        inputs(True)
    check(val(c, clean.STATE) == mounted(1060), "mode or warning replaced mounted reference")


def _journal_reboot(image):
    """Use the V1.18 settings task as-is. Only the final HAL word-write is stubbed."""
    from unicorn.arm_const import UC_ARM_REG_LR

    c = t.cold(image)
    put(c, ui.NATIVE_MODE, 0)
    orig = t.serialize(c)
    c.mem_write(t.FLASH, orig)
    c.mem_write(t.RECORD, orig)
    writes = []

    def controller(cpu, address, *_):
        if address == 0x08019DBC:
            at = cpu.reg_read(UC_ARM_REG_R1)
            word = cpu.reg_read(UC_ARM_REG_R2)
            check(
                cpu.reg_read(UC_ARM_REG_R0) == 2
                and t.FLASH + 80 <= at < t.FLASH + 320
                and val(cpu, at) == 0xFFFFFFFF,
                "journal overwrite",
            )
            put(cpu, at, word, 4)
            writes.append(at)
        cpu.reg_write(UC_ARM_REG_R0, 0)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for addr in (0x08019E80, 0x08019DBC, 0x08019DA8):
        t.stub(c, addr, controller)
    put(c, ui.FILM_MODE, 1)
    put(c, clean.STATE + 56, 27183, 4)
    records = [orig]
    for anchor in (mounted(690), mounted(10409, 495, 2), 0):
        put(c, clean.STATE, anchor, 4)
        put(c, clean.STATE + 4, 3)
        put(c, R + 0x820, 0)
        run(c, 0x0801FEBC)
        check(len(writes) == 20 * (len(records) - 1), "unscheduled write")
        put(c, R + 0x820, 1)
        run(c, 0x0801FEBC)
        check(
            writes == list(range(t.FLASH + 80, t.FLASH + 80 * (len(records) + 1), 4)),
            "native record append",
        )
        rec = bytes(c.mem_read(t.FLASH + len(records) * 80, 80))
        records.append(rec)
        check(rec[:2] == b"\x5a\xa0", "FTTL flag")
        restored = t.cold(image, records)
        check(
            val(restored, ui.FILM_MODE, 1) == 1
            and val(restored, clean.STATE) == anchor
            and val(restored, clean.STATE + 4) == 0
            and not val(restored, clean.STATE + 56),
            ("incorrect reboot", hex(anchor), hex(val(restored, clean.STATE))),
        )
        put(c, R + 0x820, 1)
        run(c, 0x0801FEBC)
        check(len(writes) == 20 * (len(records) - 1), "unchanged record repeated")
    return dict(records=3, words=len(writes), trim_restored=0, merit_restored=0)


def _merit_controls(image, engineering):
    """Exercise real KeyScan, CST report parser, tick and wired sync IRQ.
    Fake the physical GPIO and I2C responses only. Release before the
    first foreground tick to verify that a short contact is latched.
    """
    from godox_it32_clean_rx_test import fixture, v
    from unicorn import UC_HOOK_MEM_WRITE

    s = clean.STATE
    cases = 0
    for active in (False, True):
        c = t.cold(image)
        t.lamp_init(c)
        put(c, s, mounted(690), 4)
        put(c, t.TIME, 0xFFFFFFF0, 4)
        gates = []
        c.hook_add(
            UC_HOOK_MEM_WRITE, lambda cpu, k, a, z, v, d: gates.append(v), begin=0x40020018, end=0x40020018
        )

        def keys(mask):
            put(c, 0x40020010, 0xFFFF ^ (0x100 * bool(mask & 1) | 0x200 * bool(mask & 4)), 4)
            put(c, 0x40020810, 0xFFFF ^ (0x1000 * bool(mask & 2)), 4)
            run(c, L + 0x120F4)
            check(val(c, R + 0x86, 2) == mask, "native keys changed")

        def read(cpu, *_):
            dest = cpu.reg_read(UC_ARM_REG_R2)
            check(cpu.reg_read(UC_ARM_REG_R3) == 15, "unexpected touch read")
            cpu.mem_write(
                dest, bytes([0, 0, down, 0, 86, 0 if down else 0xF0, 127, 0, 0, 0, 0, 0xF0, 0, 0, 0])
            )
            cpu.reg_write(UC_ARM_REG_R0, 0)
            t.resume(cpu)

        t.stub(c, L + 0x32E28, read)
        for event in (1, 2, 4, 7, "touch", "hint", "sleep", "rx", "mode", "brand", "time"):
            keys(0)
            n = val(c, s + 56)
            for _ in range(10 + int(active)):
                run(c, L + 0x11860)
            check(val(c, s + 7, 1) == 10 and val(c, s + 5, 1) == active, ("blocked turn", event, active))
            if isinstance(event, int):
                keys(event)
                keys(0)
            elif event == "touch":
                for down in (1, 0):
                    run(c, L + 0x2489C)
                    check(val(c, R + 0x13AC, 1) == down, "touch state")
            elif event == "hint":
                put(c, t.CONTACT, 1, 4)
                put(c, t.CONTACT + 4, 0xFFFFFFF0, 4)
                for i, j in ((12, 0xA5), (18, 1), (19, 20), (22, 1)):
                    put(c, t.CONTACT + i, j)
            elif event == "sleep":
                put(c, t.LCD, 16)
            elif event == "rx":
                put(c, t.WIRELESS_MODE, 4)
            elif event == "mode":
                put(c, t.NATIVE_MODE, 1)
            elif event == "brand":
                put(c, t.BODY_SHOE_BRAND, 0)
            elif event == "time":
                put(c, t.TIME, 4983, 4)
                t.invoke(c, "film_tick")
                check(
                    val(c, s + 7, 1) == 10 and bool(val(c, s + 5, 1)) == active, "early timeout across wrap"
                )
                put(c, t.TIME, 4984, 4)
            t.invoke(c, "film_tick")
            check(
                not val(c, s + 5, 1) and not val(c, s + 7, 1) and not val(c, s + 92, 1),
                ("dismissal", event),
            )
            check(
                val(c, s) == mounted(690)
                and val(c, s + 56) == n + active
                and not gates
                and not val(c, s + 8),
                ("effect changed exposure", event),
            )
            t.lamp_init(c)
            put(c, t.LCD, 0)
            put(c, t.TIME, 0xFFFFFFF0, 4)
            t.invoke(c, "film_tick")
            cases += 1
        for ready in (0, 1):
            _, _, c, _ = fixture(image, engineering, wireless=False)
            put(c, t.LCD, 0)
            put(c, R + 0xB44, ready)
            for _ in range(10 + int(active)):
                run(c, L + 0x11860)
            check(val(c, s + 7, 1) == 10, "guard before X")
            fired = v.lamp(c, 69, expected_limit=3500)
            check(fired["ticks"] == 69 * ready and val(c, s + 92, 1) == 1, "X gate skipped or blocked")
            t.invoke(c, "film_tick")
            check(
                not val(c, s + 5, 1) and not val(c, s + 7, 1) and val(c, s + 56) == active,
                "X left game or cleared score",
            )
            cases += 1
    return dict(
        cases=cases,
        guard=10,
        first_counted=11,
        exit_ms=5000,
        wrap=True,
        short_touch=True,
        keys=["power", "set", "menu"],
        full_sync_ready_and_inhibited=True,
    )


FRAMES_PER_LANGUAGE = 52
FRAME_COUNT = 2 * FRAMES_PER_LANGUAGE


def verify(image, *, engineering, screens=None):
    check(unpack_from("<I", image, clean.HEAP_BASE_LITERAL)[0] == clean.HEAP, "heap")
    check(
        all(
            x not in image for x in (b"FTTLA", b"FTA1", b"FEC ON CAMERA", "请在相机上调节闪光补偿".encode())
        ),
        "obsolete UI",
    )
    with t.target(image, engineering):
        verify_fttl_storage(image, normal_sync=True, lock_corrupt=True)
        damaged = _corrupt(image)
        sync = _sync(image)
        language_checks = _languages(image)
        merit_checks = _merit_controls(image, engineering)
        counts = {}
        for chinese in (True, False):
            views = {}
            for wifi in (0, 4):
                _panel(image, wifi, damaged, views, chinese=chinese)
            check(len(views) == FRAMES_PER_LANGUAGE, ("incomplete UI coverage", chinese, sorted(views)))
            if screens is not None:
                prefix = "" if chinese else "en-"
                screens.update({prefix + key: data for key, data in views.items()})
            counts["zh" if chinese else "en"] = len(views)
        return dict(
            sync_cases=sync,
            merit=merit_checks,
            journal=_journal_reboot(image),
            locked_records=76,
            local_fec_inputs=10,
            native_language_views=counts,
            language_checks=language_checks,
            rendered_views=["Wi-Off", "RX"],
        )
