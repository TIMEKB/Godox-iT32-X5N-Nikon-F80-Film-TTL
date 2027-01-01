# /// script
# requires-python = ">=3.11"
# dependencies = ["unicorn==2.1.4", "capstone==5.0.7"]
# ///
"""Replay iT32R and X5 N instructions. No hardware. Timer ticks are synthetic."""

import json
from hashlib import md5, sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PRIMASK, UC_ARM_REG_SP

import build_it32r_fttl as fw
import godox_it32_clean_status as monitor
from godox_it32_bin_verify import SHOE_POLL_GPIO, status_poll, sync_edge, usb_test_setup
from godox_x5n_receiver_test import USB, val
from godox_x5n_replay import L, R, board, check, put, replay, run

PA, PB, CSR, DWT = 0x40020018, 0x40020410, 0xE000E010, 0xE0001004
MODE = fw.MODE


def prepare(im, adc=495, *, mhz=168, native=0, film=True):
    u, link = replay(im[fw.START : fw.END], im, b"", initialize_lamp=True, round_body=True)
    c = link.lamp
    c.mem_map(0xE000E000, 4096)
    c.mem_map(0xE0001000, 4096)
    put(c, R + 0xA03, 3)
    for off, x in ((0xA4, 12), (0xAFB, native), (0xB07, 20), (0xBB, 0)):
        put(c, R + off, x)
    for entry in (0x13694, 0x1355C, 0x13AE8):
        run(c, L + entry)
    run(c, L + 0x49A92, L + 0x49A9E)
    check(
        val(c, 0x40020000) >> 14 & 3 == 1
        and val(c, 0x4001380C) >> 4 & 15 == 1
        and val(c, 0x40013C0C) & 32
        and not val(c, 0x40013C08) & 32
        and val(c, 0x40013C00) & 32,
        "PA7, PB5",
    )
    # Two middle samples of the last channel, noise on the former square ADC slot.
    for j in range(4):
        put(c, R + 0x1524 + 24 * j, adc * 4, 4)
        put(c, R + 0x1518 + 24 * j, 0, 4)
    run(c, L + 0x30BA0)
    check(val(c, R + 0xB44, 2) == adc, "ADC6")
    put(c, R + 0x9F2, int(not film))
    if film:
        put(c, MODE, 1)
    for a, v in (
        (R + 0xBDC, mhz * 1000000),
        (0xE000EDFC, 1 << 24),
        (DWT - 4, 1),
        (DWT, 0xFFFFFE00),
        (0x4002641C, R + 0x1510),
        (0x40026414, 0),
    ):
        put(c, a, v, 4)
    put(c, R + 0xBB, int(mhz == 56))
    return u, link, c


def pulse(c, stop, mhz=168, *, cancel_at=0):
    reads, timer, edges, loads = [], [], [], []
    sp = c.reg_read(UC_ARM_REG_SP)
    prev = val(c, R + 0xB5E, 2)

    def sample(cpu, access, addr, size, n, _):
        if addr == PB:
            reads.append(len(timer))
            high = (cancel_at and len(reads) >= cancel_at) or (stop is not None and len(timer) >= stop)
            put(cpu, PB, 32 if high else 0x8000, 4)
        else:
            timer.append(1)
            check(loads and len(timer) < 6000, "missing or unbounded timer")
            put(cpu, DWT, (0xFFFFFE00 + len(timer) * mhz) & 0xFFFFFFFF, 4)
            put(cpu, CSR, 5 | (0x10000 if len(timer) * mhz >= loads[-1] else 0), 4)

    def capture(cpu, access, addr, size, n, _):
        if addr == CSR + 4:
            loads.append(n)
        elif n in (0x80, 0x800000):
            check(cpu.reg_read(UC_ARM_REG_PRIMASK) == 1, "gate with interrupts")
            edges.append((n, len(timer)))

    for a in (PB, CSR):
        c.hook_add(UC_HOOK_MEM_READ, sample, begin=a, end=a)
    for a in (PA, CSR + 4):
        c.hook_add(UC_HOOK_MEM_WRITE, capture, begin=a, end=a)
    put(c, 0x40013C14, 0x20, 4)
    run(c, L + 0xAA98, count=2000000)
    check(c.reg_read(UC_ARM_REG_SP) == sp and not c.reg_read(UC_ARM_REG_PRIMASK), "stack / IRQ restore")
    if val(c, MODE, 1):
        check(val(c, R + 0xB5E, 2) == prev and val(c, MODE + 1, 1) == 0, "duration / owner restore")
    if edges:
        check(edges == [(128, 0), (0x800000, len(timer))] and len(loads) == 1, "gate edge count")
    else:
        check(not timer and not loads, "timer without flash")
    return len(timer), loads, len(reads)


def wired(im, eng, original):
    rev = 0x18 + eng
    check(im[fw.CUT : fw.CUT + 16] == md5(im[: fw.CUT]).digest(), "checksum")
    check(im[fw.CUT + 16 :] == original[fw.CUT + 16 :], "label")
    c = board(L, im)
    c.mem_map(0x10000000, 0x10000)
    c.mem_write(MODE, b"\xa5" * (R + 0x20000 - MODE))
    run(c, L + 0x188, L + 0x262)
    check(
        not any(c.mem_read(MODE, 0x2001FF00 - MODE))
        and bytes(c.mem_read(R + 0x1FF00, 256)) == b"\xa5" * 256,
        "scatter overlaps IAP or misses state",
    )
    u, link, c = prepare(im)
    check(
        link.transactions[:2] == [(b"\xba\x20\xdb", (186,), 8), (bytes((187, rev, 188 + rev)), (255,), 8)],
        "BA/BB startup",
    )
    check(bytes(c.mem_read(MODE, 4)) == bytes([1, 0, 1, rev]), "peer")
    check(status_poll(u, link)[2] & 128 and val(u, R + 0x31F, 1) & 128, "no D1")
    status_poll(u, link, corrupt=True)
    check(val(u, R + 0x31F, 1) & 192 == 192, "corrupt D1")
    status_poll(u, link)
    edges = sync_edge(u, link, 12, None, True, True, sample_pc=SHOE_POLL_GPIO)
    check(edges == [(0, 0), (1, 12)], ("X5 Q samples", edges))
    check(pulse(c, edges[1][1])[0] == 12, "sync")
    usb = USB(c, im)
    try:
        monitor.Reader(usb)
    except ValueError:
        pass
    else:
        raise AssertionError("square reader accepted round image")
    reader = monitor.Reader(usb, round_body=True)
    check(reader.tag == fw.TAGS[eng], "tag")
    for index, expected in ((2, fw.PRODUCT), (3, fw.SERIAL)):
        usb.reply.clear()
        check(usb_test_setup(c, im, 0x80, 6, 0x300 + index, length=64), "USB descriptor")
        check(usb.reply[2 : usb.reply[0]].decode("utf-16le") == expected, "USB identity")
    check(reader.page(0x113)[:6] == b"FTR4" + bytes([rev, rev]), "USB peer")
    sample = reader.capture()
    check(
        sample["last_shot"] == {"seq": 1, "end": "dock_release", "us": 12.0}
        and sample["paired"]
        and sample["mode"] == "FTTL"
        and sample["filtered"] == 495
        and sample["raw_adc"] == 1980
        and sample["inhibits"] == []
        and sample["target"] == sample["wire"] == rev
        and bool(sample["engineering"]) == eng,
        "read-only telemetry",
    )
    if eng:
        extra = sample["engineering"]
        check(extra["pb5_count"] == 1 and "pb15_count" not in extra, "round diagnostic pin")
        put(c, R + 0xB72, 1)
        blocked = reader.capture()
        check(blocked["inhibits"] == blocked["engineering"]["inhibits"] == ["B72"], "round guard")
        put(c, R + 0xB72, 0)
    packed = val(c, fw.STATE)
    check(packed == 0x10000000 | (495 << 16) | 120, ("anchor", hex(packed)))
    inv = 0
    for mhz in (56, 168):
        for adc in (448, 449, 460, 480, 494, 495, 507):
            limit = 3500 * 495**2 // min(495, adc) ** 2
            for stop in (0, 1, 9, 29, 162, limit - 1, limit, limit + 5, None):
                _, _, c = prepare(im, adc, mhz=mhz)
                t, load, _ = pulse(c, stop, mhz)
                goal = min(limit, stop if stop is not None else limit)
                check(
                    t == goal and load == ([limit * mhz] if goal else []), ("cut", mhz, adc, stop, t, load)
                )
                check(
                    val(c, fw.STATE)
                    == (((1 if goal < limit else 2) << 28 | adc << 16 | goal * 10) if goal else 0),
                    "cause",
                )
                inv += 1
    for at, n in (
        (R + 0xB46, 0),
        (R + 0xB72, 1),
        (R + 0xB79, 1),
        (R + 0xB1E, 1),
        (R + 0xAE5, 1),
        (R + 0xACC, 1),
        (R + 0xAFB, 16),
        (MODE + 2, 0),
        (MODE + 3, rev ^ 1),
        (MODE, 2),
    ):
        _, _, c = prepare(im)
        put(c, at, n)
        check(pulse(c, 12)[:2] == (0, []), ("guard", hex(at)))
    for adc in (395, 425, 447):
        _, _, c = prepare(im, adc)
        check(not val(c, R + 0xB46, 1) and pulse(c, 12)[:2] == (0, []), "unready")
    target = 0x9120C
    _, _, c = prepare(im)

    def release(cpu, *args):
        put(cpu, PB, 32, 4)

    # Drop sync at the start veneer, after the stock IRQ accepted the falling edge.
    c.hook_add(UC_HOOK_CODE, release, begin=L + target, end=L + target)
    put(c, PB, 0, 4)
    put(c, 0x40013C14, 32, 4)
    outputs = []
    c.hook_add(UC_HOOK_MEM_WRITE, lambda *x: outputs.append(x[4]), begin=PA, end=PA)
    run(c, L + 0xAA98, count=2000000)
    check(128 not in outputs and not val(c, fw.STATE), "late cancellation")
    native = {}
    for n, name in enumerate(("TTL", "M", "Multi")):

        def baseline(d, n=n):
            u, l, c = prepare(d, native=n, film=False)
            check(not status_poll(u, l)[2] & 128, "stock mode armed")
            return pulse(c, None)[:2]

        stock = baseline(original)
        check(stock == baseline(im), ("stock mismatch", name, stock))
        native[name] = stock
    return {
        "wired_cutoffs": inv,
        "inhibits": 13,
        "late_cancel": True,
        "handshake": edges,
        "usb": reader.tag.hex(),
        "usb_shot": sample["last_shot"],
        "ordinary_ticks": native,
    }


def screen_redraw_cases(reader, frame, path):
    """Replay transient clears and mode changes without a physical USB device."""
    real_page = reader.page
    for case in ("transient", "unstable", "short", "different_frames", "mode"):
        target = path.with_name(case + ".png")
        hits = 0

        def page(sel):
            nonlocal hits
            if sel < 0x8000:
                data = real_page(sel)
                if sel == 0x113 and case == "mode" and hits:
                    return data[:7] + bytes([data[7] ^ 0x20]) + data[8:]
                return data
            start = (sel - 0x8000) * 64
            data = frame[start:start + 64]
            if sel == 0x8000 + 309:
                hits += 1
                if case == "short":
                    return data[:-1]
                if case == "different_frames":
                    return bytes([(hits - 1) // 2]) * 64
                if (case == "transient" and hits == 2) or (case == "unstable" and hits % 2):
                    return bytes([data[0] ^ 1]) + data[1:]
            return data

        reader.page = page
        try:
            reader.screen(target)
        except ValueError:
            check(case != "transient" and hits and not target.exists(), ("invalid rejection", case))
        else:
            check(case == "transient" and hits == 6, ("unexpected acceptance", case))
            check(target.read_bytes() == path.read_bytes(), "redraw altered captured pixels")
        finally:
            reader.page = real_page


def read_screen(im, eng):
    from godox_it32r_ui_test import Panel

    panel = Panel(im, 0, "zh", charge=True)
    frame = panel.refresh()
    panel.c.mem_map(0xE000E000, 4096)
    panel.c.mem_map(0xE0001000, 4096)
    reader = monitor.Reader(USB(panel.c, im), round_body=True)
    with TemporaryDirectory() as out:
        path = Path(out) / "charge.png"
        if eng:
            reader.screen(path)
            check(path.read_bytes() == monitor.power.rgb565_png(frame, 320, 172), "USB vs LVGL")
            screen_redraw_cases(reader, frame, path)
            return {
                "matched_frames": 2,
                "tiles_per_frame": 1720,
                "sha256": sha256(path.read_bytes()).hexdigest(),
            }
        try:
            reader.screen(path)
        except ValueError:
            check(not path.exists(), "unexpected Photo dump")
            return {"photo_screen_disabled": True}
        raise AssertionError("Photo did not reject screen command")


def equal(a, b):
    return sum(x == y for x, y in zip(a, b, strict=True))


def main(stock_path, output=None):
    from godox_it32r_gpio_test import test as gpio

    from godox_it32r_boot_test import test as boot
    from godox_it32r_radio_test import test as radio
    from godox_it32r_ui_test import test as ui

    stock = fw.factory(stock_path)
    fw.verify_stock(stock)
    for bad in (stock[:-1], stock[:-1] + bytes([stock[-1] ^ 1])):
        try:
            fw.verify_stock(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("wrong stock accepted")
    reference = gpio(stock)
    report = {
        "baseline": fw.LABEL,
        "sha256": fw.STOCK,
        "release": "iT32R Film TTL F1.0",
        "physical_tests": False,
        "method": "Cortex-M4 instruction replay with synthetic inputs, GPIO, clocks, SPI, LCD and USB. No device writes or physical tests.",
        "stock_rejections": 2,
        "stock_gpio": reference,
        "profiles": {},
    }
    files = {}
    for eng in (True, False):
        name = fw.NAMES[eng]
        im = fw.build(stock, engineering=eng)
        files[name] = im
        fw.clean.targets.check_image(im, model="it32r", engineering=eng)
        fw.ui._entry.cache_clear()
        check(im == fw.build(stock, engineering=eng), "round rebuild")
        from godox_it32r_film import LED_HOOKS, LED_LAYOUT, SET_CODE, SET_END
        previous = fw.build(stock, engineering=eng, film_led=False)
        recovered = bytearray(im)
        for site, expected, _ in (*LED_HOOKS, *LED_LAYOUT):
            raw = bytes.fromhex(expected)
            check(previous[site:site + len(raw)] == raw and im[site:site + len(raw)] != raw,
                  ("LED site mismatch", hex(site)))
            recovered[site:site + len(raw)] = raw
        recovered[SET_CODE:SET_END] = b"\xff" * (SET_END - SET_CODE)
        recovered[fw.CUT:fw.CUT+16] = previous[fw.CUT:fw.CUT+16]
        check(recovered == previous
              and im[fw.CUT:fw.CUT+16] == md5(im[:fw.CUT]).digest(), "unexpected LED delta")
        check(
            im[fw.END : fw.CUT] == stock[fw.END : fw.CUT] and im[0x21B10:0x21B12] == bytes.fromhex("00bf"),
            "layout",
        )
        for a, b in (
            (0x1BB4, 0x1C00),
            (0xA874, 0xA936),
            (0xC200, 0xC7A0),
            (0xCA20, 0xCBC0),
            (0x1355C, 0x13694),
            (0x14AEC, 0x14C70),
            (0x24894, 0x248D0),  # F1.0 hooks the UI state store at +248D0.
            (0x248D4, 0x24A00),
            (0x29960, 0x29BD0),
        ):
            check(im[a:b] == stock[a:b], ("changed OEM range", hex(a)))
        result = {
            "bytes": len(im),
            "sha256": sha256(im).hexdigest(),
            "rebuilt_equal": True,
            "shoe_sha256": sha256(im[fw.START : fw.END]).hexdigest(),
            "changed_prefix_bytes": 0x8FEE4 - equal(im[:0x8FEE4], stock[:0x8FEE4]),
            "changed_gap_bytes": fw.START - 0x8FEE4 - im[0x8FEE4 : fw.START].count(255),
        }
        for label, fn in (
            ("gpio", lambda img, _: gpio(img)),
            ("wired", lambda img, profile: wired(img, profile, stock)),
            ("screen", read_screen),
            ("boot", boot),
            ("radio", radio),
            ("ui", lambda img, profile: ui(img, profile, stock=stock, film_ui=True, film_led=True)),
        ):
            print(name, label, flush=True)
            result[label] = fn(im, eng)
        check(result["gpio"] == reference, "round GPIO behavior differs from stock")
        report["profiles"][name] = result
    if output is not None:
        files["OFFLINE-iT32R.json"] = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode()
        if not output.is_dir() or any((output / k).exists() or (output / k).is_symlink() for k in files):
            raise SystemExit("Choose an existing output directory with no previous copies.")
        for name, data in files.items():
            with (output / name).open("xb") as f:
                f.write(data)
    print("PASS: iT32R Photo and Engineering (offline)")


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--stock", type=Path, required=True, help="original iT32R V1.02 ZIP or BIN")
    parser.add_argument("--output", type=Path, help="existing directory for two BINs and report")
    args = parser.parse_args()
    main(args.stock, args.output)
