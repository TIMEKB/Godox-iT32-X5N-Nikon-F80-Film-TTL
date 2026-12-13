"""Shared F1.18 FTTL-only Unicorn fixtures. No live device access."""

from contextlib import contextmanager
from unittest.mock import patch
import sys
from hashlib import sha256
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_R0,
    UC_ARM_REG_R4,
    UC_ARM_REG_R6,
    UC_ARM_REG_R8,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
)
import godox_it32_clean_ui as ui
import godox_it32_bin_verify as v
from godox_x5n_replay import board, check, put, run, R, L
from godox_x5n_receiver_test import USB, val
from godox_it32_fttl_ui import FILM_MODE, FILM_PEER, BODY_SHOE_BRAND, NATIVE_MODE, WIRELESS_MODE
from godox_it32_fttl_storage import INIT_DEFAULTS

S = ui.STATE
CONTACT = ui.CONTACT
LCD = R + 0x9D
TIME = R + 0x1104
RECORD = R + 0x11A8
FLASH = 0x800B800
CAP = R + 0xB42


def invoke(cpu, fn, *args):
    for i, x in enumerate(args):
        cpu.reg_write(UC_ARM_REG_R0 + i, x)
    return run(cpu, L + SYMBOLS[fn])


def resume(c, *_):
    c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))


def stub(c, addr, fn):
    return c.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)


def lamp_init(c, wifi=0):
    for addr, n in [
        (FILM_MODE, 1),
        (FILM_PEER, 1),
        (FILM_PEER + 1, REV),
        (BODY_SHOE_BRAND, 2),
        (NATIVE_MODE, 0),
        (WIRELESS_MODE, wifi),
        (R + 0xB44, 1),
    ]:
        put(c, addr, n)
    put(c, CAP, 495, 2)


REV = None
SYMBOLS = {}


@contextmanager
def target(im, engineering):
    with patch.multiple(
        sys.modules[__name__],
        REV=ui.REVISIONS[engineering],
        SYMBOLS=ui.symbols(im, engineering=engineering),
    ):
        yield


def radio_input(c, data, end=0x17072):
    fifo = R + 0x863
    c.mem_write(fifo, data)
    c.reg_write(UC_ARM_REG_R4, WIRELESS_MODE)
    c.reg_write(UC_ARM_REG_R6, fifo)
    c.reg_write(UC_ARM_REG_R8, R + 0xA4)
    run(c, L + 0x16F54, L + end, count=40000)


def cold(im, records=()):
    c = board(L, im)
    c.mem_map(0x10000000, 0x10000)
    c.mem_write(S, b"\xff" * (ui.HEAP - S))
    run(c, L + 0x188, L + 0x262)
    check(bytes(c.mem_read(S, 96)) == bytes(96), "FTTL state not cleared at startup")
    c.mem_map(0x800B000, 0x1000)
    c.mem_write(FLASH, b"\xff" * 0x800)
    for i, b in enumerate(records):
        c.mem_write(FLASH + i * 80, bytes(b))
    if records:
        run(c, 0x80239B0)
    else:
        put(c, BODY_SHOE_BRAND, 2)
        run(c, L + 0x497BC)
        run(c, INIT_DEFAULTS)
    return c


def serialize(c):
    c.reg_write(UC_ARM_REG_R0, RECORD + 80)
    run(c, 0x8014664)
    return bytes(c.mem_read(RECORD + 80, 80))


def wire(kind, seq):
    return bytes((0xD5, kind, seq, kind ^ seq ^ 0xA7))


def timing_fixture(c):
    for addr, n in (
        (R + 0xBD8, 168000000),
        (0xE000EDFC, 1 << 24),
        (0xE0001000, 1),
        (0xE0001004, 1000),
        (0x4002641C, R + 0x14CC),
        (0x40026414, 15),
        (R + 0x14CC + 8 * 4, 1980),
    ):
        put(c, addr, n, 4)


def test_wake_policy(im, raw, *, read_status):
    """Exercise display-only side effects, binding, tick wrap and stale data."""
    u, link = v.make_pair(im, raw)
    c = link.lamp
    lamp_init(c)
    dev = USB(c, im)
    c.mem_map(0xE000E000, 4096)
    timing_fixture(c)
    put(c, TIME, 100, 4)
    lights = []
    flashes = []
    stub(c, 0x080156A0, lambda c, *_: (lights.append(1), resume(c)))
    c.hook_add(
        UC_HOOK_MEM_WRITE, lambda c, t, a, n, z, x: flashes.append(z), begin=0x40020018, end=0x40020018
    )

    def poll():
        for _ in range(15):
            run(c, L + 0x231A8)

    def frame(n, *, time=100, live=20, source=0xA5, status=1, stamp=None):
        put(c, CONTACT, n, 4)
        put(c, CONTACT + 4, time, 4)
        put(c, CONTACT + 12, source)
        put(c, CONTACT + 18, stamp if stamp is not None else n & 255)
        put(c, CONTACT + 19, live)
        put(c, CONTACT + 22, status)
        poll()

    put(c, LCD, 16)
    frame(1, source=0)
    frame(2, status=2)
    frame(3, live=0)
    frame(4, time=0xFFFFFD10)
    check(not lights, "stale, idle or invalid wired event woke LCD")
    for k, (a, b) in enumerate(
        [
            (FILM_MODE, 0),
            (FILM_PEER, 0),
            (FILM_PEER + 1, 0x12),
            (NATIVE_MODE, 1),
            (NATIVE_MODE, 2),
            (NATIVE_MODE, 0x10),
            (WIRELESS_MODE, 2),
            (BODY_SHOE_BRAND, 4),
            (R + 0xB77, 1),
            (FILM_MODE + 1, 1),
            (R + 0xB1C, 1),
        ],
        5,
    ):
        prev = val(c, a, 1)
        put(c, a, b)
        frame(k)
        put(c, a, prev)
        check(not lights, ("wrong wake guard", hex(a)))
    frame(256, time=0xFFFFFFF1)
    check(len(lights) == 1, "timestamp wrap/FTTL docked wake")
    put(c, R + 0x120, 567, 4)
    frame(257, stamp=0)
    check(val(c, R + 0x120) == 567, "same activity held screen indefinitely")
    frame(258, stamp=1)
    check(val(c, R + 0x120) == 0 and len(lights) == 1, "already-on display timeout")
    put(c, WIRELESS_MODE, 4)
    put(c, LCD, 16)
    radio_input(c, wire(0xE3, 12))
    put(c, TIME, 451, 4)
    poll()
    check(len(lights) == 1, "stale RF hint woke screen")
    radio_input(c, wire(0xE3, 13))
    poll()
    check(len(lights) == 2, "no RF wake while FTTL active")
    put(c, LCD, 16)
    radio_input(c, wire(0xE3, 13))
    poll()
    put(c, TIME, 2451, 4)
    radio_input(c, wire(0xE3, 13))
    poll()
    check(len(lights) == 3 and 1 not in flashes and not val(c, S + 8), "duplicate or unintended flash")
    report = read_status(dev)
    check(
        report["mode"] == "FTTL"
        and report["fttl"]
        and report["ready"]
        and report["wake"]["wired"] == 2
        and report["wake"]["rf"] == 3
        and report["wake"]["lcd_requests"] == 3
        and report["wake"]["rf_rejected"] == 1
        and report["separate_gate_record"]["shot_count"] == 0,
        "USB display/event counters",
    )
    for kind, index, length in ((0x40, 0, 64), (0xC0, 1, 64), (0xC0, 0, 0)):
        check(
            not v.usb_test_setup(c, im, kind, 0x51, 0x113, index=index, length=length),
            "invalid FTTL USB request",
        )
    print(
        "PASS: FTTL wired/RX LCD off, timeout refresh, 11 guards, stale and duplicate hints, clock wrap, no firing, full USB"
    )


def test_photocell(im, *, stock):
    """Trace the actual square-head optical input and both ADC sequencers.
    This checks software handling only. No photometric response is assumed."""
    from godox_x5n_inspect import MAIN

    check(sha256(stock).hexdigest() == MAIN, "wrong photocell control")
    for offset, end in [
        (0xA958, 0xAA24),
        (0x22D94, 0x22DE8),
        (0x4BA20, 0x4BA78),
        (0x13530, 0x1360C),
        (0x281D8, 0x282D0),
    ]:
        check(im[offset:end] == stock[offset:end], ("changed optical/ADC code at", hex(offset)))
    gpio = 0x40020800
    exti = 0x40013C00
    adc = 0x40012000
    for image in (stock, im):
        for wifi in (0, 4):
            c = board(L, image)
            c.mem_map(0xE000E000, 0x2000)
            check(val(c, L + 4 * (16 + 8)) == 0x08016959, "wrong EXTI2 vector")
            stub(c, L + 0x2AC28, resume)  # us delay
            for addr, n in ((NATIVE_MODE, 1), (WIRELESS_MODE, wifi), (R + 0xB83, 1), (R + 0xA4, 4)):
                put(c, addr, n)
            for off in (0x13530, 0x281D8):
                run(c, L + off)
                channels = [(val(c, adc + 0x34) >> (5 * i)) & 31 for i in range(6)]
                check(
                    channels == [1, 3, 4, 6, 7, 10] and val(c, adc + 0x2C) >> 20 & 15 == 5,
                    ("unexpected ADC ranks", channels),
                )
            run(c, L + 0x22D94)
            check(val(c, gpio) & 48 == 0 and val(c, gpio + 12) & 48 == 16, "PC2 input/pull-up")
            check(
                val(c, 0x40013808) & 0xF00 == 0x200
                and val(c, exti) & 4
                and val(c, exti + 12) & 4
                and not val(c, exti + 8) & 4,
                "PC2 EXTI2 falling route",
            )
            calls = []
            reads = []
            stub(c, L + 0xC1F4, lambda c, *_: (calls.append(1), resume(c)))
            c.hook_add(
                UC_HOOK_MEM_READ, lambda c, t, a, *_: reads.append(a), begin=0x40000000, end=0x4002FFFF
            )

            def optical_edge(mode, high=0):
                put(c, R + 0x152C, mode)
                put(c, gpio + 16, high * 4, 4)
                put(c, exti + 20, 4, 4)
                run(c, L + 0xA958)
                return len(calls)

            check(
                optical_edge(0) == 0 and optical_edge(1, 1) == 0 and optical_edge(1) == 1,
                "optical OFF/high/S1 discrimination",
            )
            check(optical_edge(2) == 1 and val(c, R + 0xB64, 2) == 10000, "S2 ignored first pre-flash")
            put(c, R + 0xB64, 9400, 2)
            check(optical_edge(2) == 2 and not val(c, R + 0xB64, 2), "S2 main pulse")
            check(set(reads) == {gpio + 16, exti + 20}, ("unexpected S1/S2 inputs", reads))
            put(c, NATIVE_MODE, 0)
            if image == im:
                lamp_init(c, wifi)
            run(c, L + 0x22D94)
            check(not val(c, exti) & 4 and optical_edge(1) == 2, "S1 leaked into TTL/FTTL")
    print(f"PASS: stock vs BB{REV:02X} PC2/EXTI2, OFF/S1/S2, no optical firing in FTTL, Wi-Off and RX")
    print("PASS: both native ADC schedules read 1,3,4,6,7,10 only. No ADC12 brightness data inferred")
