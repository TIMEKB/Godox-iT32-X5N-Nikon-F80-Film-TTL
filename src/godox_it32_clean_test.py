"""Rebuild FTTL F1.0 from a square V1.18 original and replay both MCUs.
No hardware I/O. No lab images or diagnostic logs required.
"""

import argparse
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import platform
from struct import pack, unpack_from
from tempfile import TemporaryDirectory

import capstone
import unicorn
import godox_it32_clean as c
import godox_it32_film_led_test as led
import godox_it32_clean_runtime_test as runtime
import godox_it32_clean_ui_test as views
import godox_it32_clean_rx_test as radio
import godox_it32_clean_status as monitor
import godox_x5n_clean_test as substrate
import godox_it32_clean_native as native
import godox_it32_bin_verify as v
from godox_x5n_replay import A, B, R, check, put, verify_shoe_update


def expect_bad(function, *args):
    try:
        function(*args)
    except ValueError:
        return
    raise AssertionError(f"accepted invalid case for {function.__name__}")


def identity(stock, imgs):
    check(len(imgs) == 2 and imgs[0] != imgs[1], "two separate images")
    for malformed in (0, 1, 9, 42721, 65535, (48 << 10) | 116):
        expect_bad(monitor.rx_plan, malformed)
    expect_bad(monitor.rx_history, bytes(64), 0, [])
    expect_bad(monitor.rx_history, b"RXG4" + bytes(60), 1, [])
    expect_bad(monitor.rx_history, b"RXG4" + pack("<5I", 0, 0, 0, 0, 8) + bytes(40), 0, [])
    for eng in (False, True):
        im = imgs[eng]
        c.validate(im, stock, engineering=eng)
        c.pinned(im, engineering=eng)
        for bad in (
            stock,
            im[:-1],
            im + b"\0",
            imgs[not eng],
            im[:0xA0000] + imgs[not eng][0xA0000:0xA8000] + im[0xA8000:],
        ):
            expect_bad(lambda data: c.pinned(data, engineering=eng), bad)
        expect_bad(lambda data: c.build(data, engineering=eng), im)
    for k in (None, 0, 1, "0", "Photo"):
        expect_bad(lambda key: c.build(stock, engineering=key), k)


def layout(stock, image, eng):
    def heap(idx):
        start, sp, end, limit = unpack_from("<4I", image, idx)
        old = unpack_from("<4I", stock, idx)
        check(
            old[0] < start < end == limit < sp and (sp, end, limit) == old[1:],
            "changed stack or invalid heap",
        )
        return end - start

    lamp, x5 = heap(0x2B0), heap(0xA0164)
    check((lamp, x5) == (264, 208 if eng else 440), "heap sizes")
    for offset in (0x90400, 0x90600):
        check(
            image[offset : offset + 64] == b"\xff" * 64 and image[offset + 64 : offset + 68] != b"\xff" * 4,
            "retired vs live paths",
        )
    check(image[0x21B26:0x21B28] == b"\0\xbf", "Nikon docked modelling entry")
    check(image[0xA6AB4:0xA6AE8] == stock[0xA6AB4:0xA6AE8], "stock shared SPI helper was changed")
    for off in range(0x90274, 0xA0000, 4):
        check(not c.ui.HEAP <= unpack_from("<I", image, off)[0] < 0x2001D358, "stale aligned state address")
    spans = (0, 0x90274, 0xA0000, 0xA7264, 0xA8000, 0xE1000, 0xE1010, 0xE1028)
    diff = {
        f"{a:06x}..{b - 1:06x}": sum(x != y for x, y in zip(image[a:b], stock[a:b], strict=True))
        for a, b in zip(spans, spans[1:])
    }
    return dict(
        image_size=len(image),
        lamp_heap=lamp,
        x5_heap=x5,
        diff_bytes=diff,
        diff_total=sum(diff.values()),
        internal_label=c.kit.g3_label(image),
        sha256=sha256(image).hexdigest(),
        x5_sha256=sha256(image[0xA0000:0xA8000]).hexdigest(),
    )


def firmware(image, stock, eng):
    raw = image[0xA0000:0xA8000]
    rev = c.REV[eng]
    v.test_initialization(image, raw)
    v.test_menu_and_exposure(image, raw, radio.NOMINAL)
    v.test_shoe_revision(image, raw, stock[0xA0000:0xA8000], radio.NOMINAL, trace=True, probe_revision=rev)
    ordinary = {}
    for n, mode in enumerate(("TTL", "M", "Multi")):
        # Compare measured simulated ticks and hardware timer loads, not
        # the hook PCs. The metered TTL and M entries have different PCs.
        reference = v.stock_pulse(stock, stock[0xA0000:0xA8000], n)
        present = v.stock_pulse(image, raw, n)
        check(reference[:2] == present[:2], f"changed stock {mode} timer")
        ordinary[mode] = dict(ticks=present[0], loads=present[1])
    v.test_meter_path(image, raw, radio.NOMINAL)
    v.test_fttl_normal_sync(image, raw, peer_revision=rev)
    v.test_idle_policy(image, stock, raw, rev)
    v.test_upgrade_handshake(image, raw, rev, boot_rx_fast=True)
    # The simulated sticky flag without an authenticated stage-1 C4 must not be enough.
    v.test_x5_loader_gate(image, automatic=True, cold_send=False)
    v.test_extended_upgrade_window(image, rev, cold_send=True)
    verify_shoe_update(image)
    if eng:
        v.test_dock_screen(image, raw, peer_revision=rev)

    def read_status(dev):
        p = monitor.Reader(dev).snapshot()
        return dict(
            p["reference"],
            mode=p["mode"],
            ready=p["ready"],
            separate_gate_record=dict(shot_count=p["shots"]),
        )

    with native.target(image, eng):
        native.test_photocell(image, stock=stock)
        native.test_wake_policy(image, raw, read_status=read_status)
    return dict(
        x5_segments=512,
        x5_block_checks=32,
        stock_photocell=True,
        unchanged_native_timers=ordinary,
        valid_and_invalid_c4_peers=[f"BB{r:02X}" for r in range(2, 26) if r != rev],
        boot_without_valid_c4="no send",
    )


def consistency(image, eng):
    """Exercise state transitions at USB transaction boundaries, with no real devices."""
    u, link, cpu, usb = radio.fixture(image, eng, anchor=radio.mounted(690))
    reader = monitor.Reader(usb)
    if eng:
        # Change a setting in the gap after interpreted state and before raw pages.
        take = reader._snapshot

        def change():
            result = take()
            put(cpu, c.ui.STATE + 4, 2)
            return result

        reader._snapshot = change
        captured = reader.capture()
        raw = bytes.fromhex(captured["engineering"]["raw_last_pages"]["113"])
        check(
            captured["reference"]["trim_thirds"]
            == monitor.decode_status(raw, revision=0x19)["trim_thirds"]
            == 2,
            "mixed USB dial settings",
        )

        def alternate():
            result = take()
            put(cpu, native.WIRELESS_MODE, 0 if result[0]["role"] == 4 else 4)
            return result

        reader._snapshot = alternate
        expect_bad(reader.capture)
        reader._snapshot = take
        put(cpu, native.WIRELESS_MODE, 4)

    put(cpu, c.ui.STATE + 4, 2)
    board = radio.Radio(cpu, None, native.wire(0xE2, 8))
    radio.radio_input(cpu, native.wire(0xE1, 8))
    first = reader.capture()
    check(first["shots"] == 1 and first["reference"]["last_rx_arm"]["trim_thirds"] == 2, "RX reset setup")
    with native.target(image, eng):
        native.invoke(cpu, "film_defaults")
    after = reader.capture()
    check(
        not any(
            after["reference"][k]
            for k in ("last_rx_arm", "rx_arms", "trim_thirds", "last_mounted", "last_live")
        )
        and after["shots"] == 1
        and after["last_shot"] == first["last_shot"]
        and len(board.edges) == 2,
        "reset lost shot history or left live FTTL settings",
    )
    if eng:
        check(
            after["engineering"]["history"] == first["engineering"]["history"], "history changed on reset"
        )
    return dict(
        reset_preserves_gate_history=True,
        reset_invalidates_prior_arm=True,
        raw_vs_decoded_hotplug_races=2 if eng else 0,
    )


def idle_cases(first, rev):
    """The automatic post-write check must start with a clean boot session."""

    class Timeline:
        def __init__(self, kind):
            self.rev = rev
            self.clock = 0
            self.kind = kind

        def snapshot(self):
            now = dict(first, d0=first["d0"] + self.clock, e1=first["e1"] + self.clock)
            if self.kind == "prior":
                now["shots"] = 1
            elif self.kind == "prior_arm":
                now["reference"] = dict(first["reference"], rx_arms=1)
            elif self.kind == "not_ready":
                now["ready"] = False
            elif self.kind == "fault" and self.clock == 4:
                now["inhibits"] = ["AE3"]
            elif self.kind == "profile":
                now["inhibits"] = ["PROFILE ERROR"]
            elif self.kind == "early_wait" and self.clock < 4:
                now["ready"] = False
            return now

        def sleep(self, _):
            self.clock += 1

        def run(self, fresh=True):
            return monitor.verify(
                self, 15, fresh=fresh, emit=lambda _: None, clock=lambda: self.clock, pause=self.sleep
            )

    for kind in ("prior", "prior_arm", "not_ready", "fault", "profile"):
        expect_bad(Timeline(kind).run)
    waiting = Timeline("early_wait")
    check(waiting.run()["ready"] and waiting.clock >= 19, "started before ready")
    check(Timeline("prior").run(False)["shots"] == 1, "post-shoot read rejected")
    return dict(post_flash_faults=5, waited_for_ready=True, ordinary_read_accepts_prior_shot=True)


def screen_cases(reader, cpu, folder):
    """Unstable partial updates are never saved as a synthetic screenshot."""
    page = reader.page
    count = 0
    file = folder / "guard.png"

    def toggle(sel):
        nonlocal count
        data = page(sel)
        if sel == 0x8000:
            count += 1
            if count == 2:
                return bytes(len(data))
        return data

    reader.page = toggle
    reader.screen(file)
    check(count == 3 and file.read_bytes() == (folder / "view.png").read_bytes(), "no stable A/B/A frame")

    def change(sel):
        if sel == 0x8001:
            put(cpu, native.WIRELESS_MODE, 4)
        return page(sel)

    reader.page = change
    file = folder / "moving.png"
    expect_bad(reader.screen, file)
    check(not file.exists(), "saved an unverified frame while detaching")
    put(cpu, native.WIRELESS_MODE, 0)

    def partial(sel):
        return b"short" if sel == 0x8003 else page(sel)

    reader.page = partial
    expect_bad(reader.screen, file)
    check(not file.exists(), "accepted a partial screen")
    reader.page = page


def readback(image, eng):
    # Physical endpoints are never opened. USB operations reach the running
    # emulated device via the same firmware control handler used on the lamp.
    u, link, cpu, usb = radio.fixture(image, eng, wireless=False)
    reader = monitor.Reader(usb, c.PROFILES[eng])
    expect_bad(monitor.Reader, usb, c.PROFILES[not eng])

    class PriorBuild:
        def ctrl_transfer(self, direction, request, selector, *args, **kwargs):
            check((direction, request, selector) == (0xC0, 0x51, 0x114), "read before identity")
            # Same About string and shoe, but the earlier build had no 20 px 停.
            return reader.tag[:4] + b"\x04" + reader.tag[5:]

    expect_bad(monitor.Reader, PriorBuild(), c.PROFILES[eng])
    expect_bad(reader.ctrl_transfer, 0x40, 0x52, 0x5120, 0, 64)
    expect_bad(reader.page, 0x10C)
    first = reader.snapshot()
    check(first["paired"] and first["mode"] == "FTTL" and not first["inhibits"], "expected normal FTTL")
    put(u, A, 1 << 10, 4)
    put(u, A + 16, 0x840, 4)
    put(u, B + 16, 0, 4)
    now = 0.0
    units = 0
    output = []

    def step(_):
        nonlocal now, units
        now += 1
        units += 1
        put(u, c.xs.LAYOUT[eng].store, units * 512, 4)
        v.status_poll(u, link)

    after = monitor.verify(reader, 32, emit=output.append, clock=lambda: now, pause=step)
    check(monitor.confirmed(first, after) and now >= 33 and len(output) >= 4, "missing progress")
    for key, val in [
        ("wire", 0x14),
        ("peer", 0x12),
        ("marker", ""),
        ("paired", False),
        ("phase", 2),
        ("role", 4),
        ("brand", 0),
        ("e1", first["e1"]),
        ("d0", first["d0"]),
        ("boot", dict(after["boot"], last_wire=0)),
    ]:
        check(not monitor.confirmed(first, {**after, key: val}), f"cached or incompatible {key}")
    for key, val in [("shots", 1), ("raw_adc", 0), ("filtered", 0), ("ready", False)]:
        expect_bad(monitor.idle_check, first, after, {**after, key: val})

    def freeze(_):
        nonlocal now
        now += 1

    expect_bad(lambda: monitor.verify(reader, 15, emit=output.append, clock=lambda: now, pause=freeze))
    with TemporaryDirectory() as work:
        name = Path(work) / "view.png"
        if eng:
            expect_bad(reader.screen, name)
            base = R + 0x1F94
            pixels = b"\x34\x12" * (320 * 172)
            cpu.mem_write(base, pixels)
            cpu.mem_write(R + 0x1F28, pack("<4I", base, 0, base, 320 * 172))
            cpu.mem_write(R + 0x1F44, pack("<6I", (172 << 16) | 320, 0, 0, R + 0x1F28, 2, 0x08036C89))
            reader.screen(name)
            check(name.read_bytes() == monitor.power.rgb565_png(pixels, 320, 172), "screen stream failed")
            expect_bad(reader.screen, name)
            screen_cases(reader, cpu, Path(work))
        else:
            expect_bad(reader.screen, name)
            check(not name.exists(), "Photo allowed readback")
    put(cpu, v.BODY_SETTING, 2)
    check(not v.lamp(cpu, 10, expected_limit=radio.NOMINAL)["gate"], "invalid profile reached wired flash")
    fault = reader.snapshot()
    check(
        fault["mode"] == "PROFILE ERROR" and "PROFILE ERROR" in fault["inhibits"] and fault["shots"] == 0,
        "damaged profile reported as ready to use",
    )
    for brand in (0, 1, 2, 3, 255):
        u, link, cpu, usb = radio.fixture(image, eng, wireless=True)
        put(cpu, R + 0xBC, brand)
        board = radio.Radio(cpu, 20, native.wire(0xE2, 4))
        rx = monitor.Reader(usb).snapshot()
        radio.radio_input(cpu, native.wire(0xE1, 4))
        valid = brand in (0, 2)
        check(
            rx["paired"] == valid and (rx["mode"] == "FTTL") == valid and bool(board.edges) == valid,
            "RX UI and gate disagree",
        )
        if valid:
            last = monitor.Reader(usb).snapshot()
            check(last["shots"] == 1 and last["last_shot"]["end"] == "radio_stop", "wrong measured end")
    log_check(image, eng)
    print(
        "PASS: live D0 and E1 required, read-only CLI, idle warnings, CRC suppression, five RX brand states and JSONL"
    )
    return dict(
        invalid_confirmations=10,
        idle_faults=4,
        post_flash=idle_cases(first, c.REV[eng]),
        snapshot_checks=consistency(image, eng),
        screen_races=3 if eng else 0,
        requires_new_d0_and_e1=True,
        monitor_time="simulated",
        receiver_brand_states=5,
    )


def log_check(image, eng, reader_module=monitor):
    sim = runtime.Replay(image, eng)

    class MockUSB:
        def ctrl_transfer(self, kind, req, sel, idx, length, timeout):
            check((kind, req, idx, length) == (0xC0, 0x51, 0, 64), "monitor attempted a write")
            return sim.read(sel)

    reader = reader_module.Reader(MockUSB())
    check(reader.capture()["shots"] == 0, "unexpected initial shot")
    sim.meter()
    sim.snapshots()
    with TemporaryDirectory() as folder:
        path = Path(folder) / "capture.jsonl"
        t = 0

        def pause(_):
            nonlocal t
            t += 1

        notices = []
        reader_module.record(reader, path, 2, clock=lambda: t, pause=pause, emit=notices.append)
        lines = [json.loads(x) for x in path.read_text().splitlines()]
        check(len(lines) == 2 and len(notices) == 1, "record lost a sample or repeated a shot")
        for p in lines:
            check(p["last_shot"] == dict(seq=9, end="timer_limit", us=69), "wrong USB shot decode")
            detail = p["engineering"]
            if eng:
                check(
                    [x["seq"] for x in detail["history"]] == list(range(9, 1, -1)),
                    "ring history attribution",
                )
                pages = detail["raw_last_pages"]
                check(
                    len(pages) == 18
                    and len(bytes.fromhex(pages["116"])) == 64
                    and all(len(bytes.fromhex(pages[f"10{n}"])) == 36 for n in range(1, 6)),
                    "lost diagnostic page",
                )
            else:
                check(detail is None, "Photo exposed engineering records")
        try:
            reader_module.record(reader, path, 1)
        except FileExistsError:
            pass
        else:
            raise AssertionError("overwrote an existing USB log")


def build_twice(stock):
    images = [c.build(stock, engineering=eng) for eng in (False, True)]
    identity(stock, images)
    c.ui._entry.cache_clear()
    for eng in (True, False):
        check(c.build(stock, engineering=eng) == images[eng], "nondeterministic or leaky build context")
    return images


def all_tests(stock, images, *, progress=print):
    identity(stock, images)
    report = dict(
        scope="offline only: native ARM/Thumb instructions and simulated endpoints",
        model="iT32 square + X5 N",
        release="Godox iT32 Film TTL F1.0",
        factory_sha256=sha256(stock).hexdigest(),
        physical_tests=False,
        read_device=False,
        flashed=False,
        tools=dict(
            python=platform.python_version(), capstone=capstone.__version__, unicorn=unicorn.__version__
        ),
        profiles={},
    )
    captured = []
    for eng in (False, True):
        name = c.PROFILES[eng]
        im = images[eng]
        screens = {}
        captured.append(screens)
        entry = report["profiles"][name] = dict(filename=c.NAMES[eng], x5=f"BB{c.REV[eng]:02X}", sha256=sha256(im).hexdigest())
        cases = [
            ("layout", lambda: layout(stock, im, eng)),
            ("v118", lambda: firmware(im, stock, eng)),
            ("runtime", lambda: runtime.verify(im, engineering=eng)),
            ("reader", lambda: readback(im, eng)),
            ("led", lambda: led.test(im, eng)),
            ("ui", lambda: views.verify(im, engineering=eng, screens=screens)),
            ("shoe", lambda: substrate.verify(im, engineering=eng, parent=stock)),
            ("radio", lambda: radio.verify(im, engineering=eng)),
        ]
        for item, fn in cases:
            progress(f"{name}  {item}")
            output = StringIO()
            with redirect_stdout(output):
                outcome = fn()
            entry[item] = outcome
            messages = [
                line.removeprefix("PASS: ").strip()
                for line in output.getvalue().splitlines()
                if line.startswith("PASS:")
            ]
            if messages:
                entry.setdefault("replays", {})[item] = messages
        check(entry["runtime"]["identity"] == c.pinned(im, engineering=eng).hex(), "USB identity")
        check(
            entry["shoe"]["heap"] == entry["layout"]["x5_heap"]
            and entry["shoe"]["sha256"] == entry["layout"]["x5_sha256"],
            "X5 consistency",
        )
    check(
        len(captured[0]) == views.FRAME_COUNT and captured[0] == captured[1],
        "LVGL views differ by build profile",
    )
    zh = {name for name in captured[0] if not name.startswith("en-")}
    en = {name[3:] for name in captured[0] if name.startswith("en-")}
    check(zh == en, ("different view coverage by language", sorted(zh ^ en)))
    progress("Cross-profile  wired and wireless cutoff boundaries")
    report["cross_profile"] = radio.cross_profile(images)
    report["same_lvgl_frames"] = {k: sha256(v).hexdigest() for k, v in sorted(captured[0].items())}
    progress("Native V1.18 vs F1.0  About and unmodified TTL, M and Multi")
    report["factory_comparison"] = views.factory_comparison(stock, images, captured[0])
    return report, captured[0]


def dump(report):
    return (
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--factory", required=True, type=Path, help="Godox square V1.18 ZIP or BIN")
    ap.add_argument("--output", type=Path, help="optional existing directory for checked BINs and report")
    args = ap.parse_args()
    stock = c.factory(args.factory)
    images = build_twice(stock)
    report, _ = all_tests(stock, images, progress=lambda x: print(x, flush=True))
    report["reproducible_builds_per_profile"] = 2
    payload = dump(report)
    if args.output:
        files = dict(zip(c.NAMES, images, strict=True), **{"OFFLINE.json": payload})
        if not args.output.is_dir() or any(
            (args.output / n).exists() or (args.output / n).is_symlink() for n in files
        ):
            raise SystemExit("Choose an existing output directory with no previous copies.")
        for name, data in files.items():
            with (args.output / name).open("xb") as f:
                f.write(data)
    for name, digest in zip(c.NAMES, c.DIGESTS, strict=True):
        print(digest, name)
    frames = len(report["same_lvgl_frames"])
    print(f"PASS: both targets, two builds each, {frames} paired LVGL frames, offline only.")


if __name__ == "__main__":
    main()
