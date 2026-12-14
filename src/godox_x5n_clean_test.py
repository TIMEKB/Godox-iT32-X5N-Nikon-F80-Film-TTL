"""Offline verification on the actual FTTL F1.20 Cortex-M0 binary.

The GPIO model emulates the radio pin, not its firmware entry points. Neither
the old FIFO stub nor the old strobe stub is used. No physical I/O.
"""

from functools import partial
from pathlib import Path
from struct import unpack_from
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_PRIMASK
import godox_it32_shoe_build as builder
import godox_x5n_clean as clean
import godox_x5n_split_fttl as split
import godox_x5n_fttl_recognition as leds
import godox_it32_bin_verify as verify_body
from godox_x5n_inspect import images, SHOE_OFFSET, SIZE, X5N, MAIN, sha
from godox_x5n_replay import A, B, R, X, L, board, check, put, run, shoe
from godox_x5n_receiver_test import val, ADC, DMA, EXTI, test_battery as battery_cycles

ROOT = Path(__file__).resolve().parent
CS, ENABLE, MISO = 1 << 12, 1 << 13, 0x48001410
PORT_C = 0x48000800
X_PIN, Q_PIN = 0x800, 64
READY = X_PIN | Q_PIN


def build(engineering, parent=None):
    if parent is None:
        parent = next(images(ROOT / "Godox_iT32_V1.18.zip"))[1]
    stock = parent[SHOE_OFFSET : SHOE_OFFSET + SIZE]
    check(sha(parent) == MAIN and sha(stock) == X5N, "X5 donor")
    with patch.object(builder, "FTTL_SPLIT_MODE_REVISION", clean.REVISION[engineering]):
        cur = builder.build_shoe(
            stock,
            trace=True,
            trace_main=True,
            trace_late=True,
            trace_retry=True,
            trace_final=True,
            trace_latch=True,
            probe_q=True,
            probe_q_repair=True,
            long_stop=True,
            wake_trace=True,
            contact_test=True,
            split_fttl=True,
            wireless_fttl=True,
            camera_detect=True,
            split_mode_guard=True,
            photo_extension=partial(clean.photo, engineering=engineering),
        )
    return stock, cur, dict(clean.photo.sym)


def packet(event, sequence):
    return bytes([0xD5, event, sequence, 0xA7 ^ event ^ sequence])


def check_identity(stock, raw, sym, layout, engineering):
    # A changed register address or wait loop in the reused byte exchange
    # invalidates the new finite-wait argument. The whole donor is pinned.
    check(raw[0x69F8:0x6A44] == stock[0x69F8:0x6A44], "RF bit-bang code")
    for off in [
        0xEDA,
        0x4A7A,
        0x4056,
        0x4074,
        0x40B6,
        0x40DA,
        0x4836,
        0x5932,
        0x5940,
        0x54D0,
        0x4148,
        0x4158,
    ]:
        check(raw[off : off + 4] == stock[off : off + 4], f"unwanted patch at {off:x}")
    check(raw[:0xB0] == stock[:0xB0], "donor vectors")
    check(
        unpack_from("<4I", raw, 0x164) == (layout.heap, R + 0xC10, R + 0x810, R + 0x810), "heap and stack"
    )
    check(all(raw[k] == clean.REVISION[engineering] for k in (0x3AB2, 0x4C1E)), "wire revision")
    for off in [0xF14, 0x556C]:
        check((raw[off : off + 4] != stock[off : off + 4]) == engineering, "recorder hook")
    for name in ("diag_freeze", "append_rx", "late_start", "late_sample", "stop_long_elapsed"):
        check((name in sym) == engineering, "profile has wrong symbol " + name)
    end = clean.SLOT + sym["photo_end"]
    check(end <= SIZE and raw[end:] == b"\xff" * (SIZE - end), "extension limit")
    c = board(X, raw)
    c.mem_write(R, b"\xa5" * 0xC10)
    run(c, X + 0xB4, X + 0x11C)
    check(not any(c.mem_read(R + 0x610, layout.heap - R - 0x610)), "dirty SRAM after startup")
    print(
        f"PASS: X5 BB{clean.REVISION[engineering]:02X}, tail {SIZE - end} B, heap {R + 0x810 - layout.heap} B"
    )


class Radio:
    """CC2500-style SO/MISO, chip select, GPIO and write-one-to-clear EXTI."""

    def __init__(self, c, layout, *, jam=0, busy=False, stop=False, interrupt=None, status=0x20):
        self.c, self.layout = c, layout
        self.jam, self.busy, self.stop, self.interrupt = jam, busy, stop, interrupt
        self.active = self.enabled = False
        self.mosi = self.clocks = 0
        self.status = status
        self.word = self.bit = self.shift = self.reply = 0
        self.ready_reads = self.polls = self.txcount = 0
        self.pending = 0
        self.buf = bytearray()
        self.commands, self.committed = [], []
        self.injected = False
        c.mem_map(A + 4096, 4096)
        c.hook_add(UC_HOOK_MEM_WRITE, self.gpio, begin=B + 24, end=PORT_C + 40)
        c.hook_add(UC_HOOK_MEM_READ, self.miso, begin=MISO, end=MISO)
        c.hook_add(
            UC_HOOK_MEM_READ, lambda u, t, a, *_: put(u, a, self.pending, 4), begin=EXTI + 20, end=EXTI + 20
        )
        c.hook_add(UC_HOOK_MEM_WRITE, self.ack, begin=EXTI + 20, end=EXTI + 20)
        c.hook_add(UC_HOOK_CODE, self.entry, begin=X + 0x69F8, end=X + 0x69F8)
        for bad in (0x6AC4, 0x69A4, 0x6A70):
            c.hook_add(UC_HOOK_CODE, self.unbounded, begin=X + bad, end=X + bad)

    def unbounded(self, c, pc, *_):
        raise RuntimeError(f"private RF called legacy wait at {pc - X:x}")

    def ack(self, c, t, a, n, w, _):
        self.pending &= ~w

    def entry(self, c, pc, *_):
        check(self.active and self.enabled and self.bit == self.clocks == 0, "RF exchange without CS")
        self.word = c.reg_read(UC_ARM_REG_R0) & 255
        self.shift = 0
        self.reply = 0
        if self.word == 0x3D and not self.buf:
            self.polls += 1
            self.reply = self.status if self.busy or self.polls == 1 else 0

    def miso(self, c, t, a, n, w, _):
        check(self.active, "SO read while CS idle")
        if c.reg_read(UC_ARM_REG_PC) == X + 0x6A22:
            q = (self.reply >> (7 - self.bit)) & 1
            self.bit = (self.bit + 1) % 8
            if self.bit == 0:
                check(self.clocks == 8 and self.shift == self.word, "MOSI pins disagree with FIFO input")
                self.buf.append(self.shift)
                self.clocks = 0
                if self.interrupt == (len(self.commands) + 1, len(self.buf)) and not self.injected:
                    self.pending |= X_PIN
                    self.injected = True
        else:
            self.ready_reads += 1
            q = self.jam == len(self.commands) + 1
        put(c, a, q << 6, 4)

    def gpio(self, c, t, a, n, w, _):
        if self.active and a in (B + 24, B + 40):
            if w & 512:
                self.mosi = int(a == B + 24)
            if a == B + 24 and w & 0x8000:
                self.shift = self.shift * 2 + self.mosi
                self.clocks += 1
        if a in (PORT_C + 24, PORT_C + 40) and w & ENABLE:
            self.enabled = a == PORT_C + 40
        if a not in (B + 24, B + 40) or not w & CS:
            return
        if a == B + 40:
            check(not self.active, "nested CS")
            self.active = True
            self.buf.clear()
        elif self.active:
            self.active = False
            item = bytes(self.buf)
            self.commands.append(item)
            if item == b"\x35":
                self.txcount += 1
                self.polls = 0
                frame = self.commands[-2]
                check(frame[:1] == b"\x7f" and len(frame) == 5, "stale or partial TX")
                self.committed.append(frame[1:])
                if self.stop and frame[2] == 0xE1:
                    check(val(c, EXTI + 12) & 64 and not val(c, EXTI) & 64, "STOP latch before START")
                    self.pending |= Q_PIN

    def check_end(self, *, masked=0, error=0, dirty=0):
        check(not self.active and not self.enabled and not self.clocks, "RF chip select / enable left low")
        check(self.c.reg_read(UC_ARM_REG_PRIMASK) == masked, "PRIMASK not restored")
        check(not val(self.c, self.layout.split + 2, 1), "private FIFO still selected")
        check(val(self.c, self.layout.split + 7, 1) == error, "wrong RF result")
        check(val(self.c, self.layout.split + 6, 1) == dirty, "wrong FIFO recovery flag")


def config(c, layout, detached=True):
    for off, value in (
        (0x143, int(not detached)),
        (0x133, 3),
        (0x137, 0),
        (0x184, 0),
        (0x14A, 0),
        (0x1AF, 0),
        (0x31F, 0xC0 if detached else 0x89),
    ):
        put(c, R + off, value)
    put(c, A + 16, READY, 4)
    put(c, B + 16, int(detached) << 8, 4)
    put(c, layout.link + 2, 1)
    put(c, layout.split, 1)


class ADC8:
    """Invoke the real monitor with modeled ADC status and data registers."""

    def __init__(self, c, sym, layout):
        self.c, self.sym, self.layout = c, sym, layout
        self.value = 0
        for a, v in [
            (ADC + 40, 8),
            (ADC + 12, 0x200E),
            (DMA, 0xA80),
            (DMA + 8, ADC + 64),
            (DMA + 12, R + 0x2E4),
        ]:
            put(c, a, v, 4)
        c.hook_add(UC_HOOK_MEM_READ, self.read, begin=ADC, end=ADC + 64)

    def read(self, c, t, a, n, w, _):
        if val(c, ADC + 40) != 256:
            return
        cr = val(c, ADC + 8)
        if a == ADC:
            if cr == 1:
                put(c, ADC, int(self.value != "not-ready"), 4)
            if cr == 4:
                ok = self.value != "no-EOC"
                put(c, ADC, 5 if ok else 1, 4)
                put(c, ADC + 8, 1 if ok else 5, 4)
                put(c, ADC + 64, self.value if isinstance(self.value, int) else 0, 4)
            if cr == 5:
                put(c, ADC, 1, 4)
        if a == ADC + 8:
            if cr == 2 and self.value != "disable-stuck":
                put(c, a, 0, 4)
            if cr == 17:
                put(c, a, 1, 4)

    def take(self, value):
        self.value = value
        put(self.c, self.layout.store + 13, 7)
        start = self.c.reg_read(UC_ARM_REG_SP)
        run(self.c, X + clean.SLOT + self.sym["monitor"], count=45000)
        check(self.c.reg_read(UC_ARM_REG_SP) == start, "monitor stack")
        check(val(self.c, ADC + 40) == 8 and val(self.c, ADC + 12) == 0x200E, "ADC CH3 restore")


def shoot(c, radio, *, q_high=True):
    original = (0x840, 0x40, 0x800)
    for off, v in zip((0, 8, 12), original):
        put(c, EXTI + off, v, 4)
    put(c, A + 16, Q_PIN if q_high else 0, 4)
    radio.pending |= X_PIN
    sp = c.reg_read(UC_ARM_REG_SP)
    run(c, X + 0xF10, count=650000)
    check(c.reg_read(UC_ARM_REG_SP) == sp, "X IRQ stack")
    check(tuple(val(c, EXTI + off) for off in (0, 8, 12)) == original, "EXTI not restored")
    check(not radio.pending, "unacknowledged pending inputs")


def radio_tests(raw, sym, layout):
    def setup(**kwargs):
        c = shoe(raw)
        config(c, layout)
        return c, Radio(c, layout, **kwargs), ADC8(c, sym, layout)

    for mask in [0, 1]:
        c, r, adc = setup(stop=True)
        c.reg_write(UC_ARM_REG_PRIMASK, mask)
        adc.take(280)
        adc.take(280)
        r.check_end(masked=mask)
        check(r.committed == [packet(0xE3, 1)], "private E3 packet")
        # Even an M interval entirely between two ADC slots must reset
        # the hold. Do not force the divider to its sample value here.
        put(c, R + 0x14A, 1)
        put(c, layout.store + 13, 0)
        run(c, X + clean.SLOT + sym["monitor"])
        check(not val(c, layout.store + 11, 1) and not val(c, layout.store + 12, 1), "stale M hold")
        put(c, R + 0x14A, 0)
        adc.take(280)
        check(r.committed == [packet(0xE3, 1)], "old half-press candidate crossed M")
        adc.take(280)
        r.check_end(masked=mask)
        check(r.committed[-1] == packet(0xE3, 2), "TTL did not rearm")
        c.reg_write(UC_ARM_REG_PRIMASK, 0)
        shoot(c, r)
        r.check_end()
        check(r.committed[-2:] == [packet(0xE1, 3), packet(0xE2, 3)], "RF START/STOP order")
        check(val(c, layout.split, 1) == 3, "no verified green indication")
    c, r, adc = setup()
    shoot(c, r, q_high=False)
    check(not r.commands, "existing STOP allowed TX")
    put(c, R + 0x13E, 1)
    shoot(c, r)
    check(not r.commands, "native FIFO ownership ignored")
    put(c, R + 0x13E, 0)
    shoot(c, r)
    check(r.committed == [packet(0xE1, 1)] and val(c, layout.split, 1) == 1, "no-STOP path")
    c, r, adc = setup(stop=True)
    put(c, 0x4001000C, 0x100, 4)
    shoot(c, r)
    check(not r.commands, "wrong PA6 route allowed TX")
    put(c, 0x4001000C, 0, 4)
    put(c, EXTI + 16, 64, 4)
    shoot(c, r)
    check(r.committed == [packet(0xE1, 1)] and val(c, layout.split, 1) == 1, "software STOP accepted")
    for fault in range(1, 6):
        c, r, adc = setup(jam=fault)
        adc.take(280)
        adc.take(280)
        r.check_end(error=1, dirty=1)
        check(r.ready_reads == fault - 1 + 32, "bounded SO wait")
        check(not val(c, layout.store + 11, 1), "lost E3 never retries")
        r.jam = 0
        old = len(r.commands)
        adc.take(280)
        r.check_end()
        check(r.commands[old : old + 2] == [b"\x36", b"\x3b"], "dirty FIFO not flushed")
    for fault in range(1, 11):
        c, r, adc = setup(jam=fault, stop=True)
        shoot(c, r)
        r.check_end(error=1, dirty=1)
        check(val(c, layout.split, 1) == 1, "failed TX reported successful recognition")
        if fault <= 5:
            check(len(r.committed) <= 1, "failed START permitted STOP")
    # If even the two-command cleanup fails, leave the FIFO dirty and
    # suppress all data bytes until a subsequent recovery can finish.
    c, r, adc = setup(jam=1)
    adc.take(280)
    adc.take(280)
    for fault in (2, 4):
        r.jam = fault
        adc.take(280)
        r.check_end(error=1, dirty=1)
        check(not r.committed and r.commands[-1] == b"", "dirty FIFO reused")
    r.jam = 0
    adc.take(280)
    r.check_end()
    check(r.committed == [packet(0xE3, 4)], "retry after failed cleanup")
    for status, polls in [(0x20, 112), (0, 112), (0x60, 1), (0x70, 1)]:
        c, r, adc = setup(busy=True, stop=True, status=status)
        shoot(c, r)
        r.check_end(error=1)
        check(r.polls == polls and r.commands[-2:] == [b"\x36", b"\x3b"], "busy or fault RF recovery")
        check(r.committed == [packet(0xE1, 1)] and val(c, layout.split, 1) == 1, "failed START caused STOP")
    for point in ((1, 1), (1, 2), (1, 5), (2, 1), (3, 1)):
        c, r, adc = setup(stop=True, interrupt=point)
        adc.take(280)
        adc.take(280)
        r.check_end(error=1)
        check(r.injected and r.pending & X_PIN, "E3 lost pending X")
        check(r.commands[-2:] == [b"\x36", b"\x3b"] and r.polls <= 1, "X waited for wake")
        shoot(c, r)
        r.check_end()
        check(r.committed[-2:] == [packet(0xE1, 2), packet(0xE2, 2)], "post-E3 IRQ pair")
    print("PASS: bit-level RF E1/E2/E3, 15 SO faults, M/TTL rearm, X preemption, busy, CS/IRQ/EXTI restore")


def adc_guards(raw, sym, layout):
    for sig, expected in [("not-ready", 128), ("no-EOC", 129), ("disable-stuck", 130)]:
        c = shoe(raw)
        config(c, layout, False)
        adc = ADC8(c, sym, layout)
        adc.take(sig)
        check(val(c, layout.store + 14, 1) == expected, "ADC timeout code")
        writes = []
        c.hook_add(
            UC_HOOK_MEM_WRITE, lambda c, t, a, *_: writes.append(a), begin=0x40000000, end=0x4FFFFFFF
        )
        adc.take(280)
        check(not writes and not val(c, layout.store + 8, 2), "ADC timeout was not latched")
    for addr, new, value in [
        (ADC + 8, 1, 2),
        (ADC + 4, 1, 2),
        (ADC + 12, 0, 3),
        (ADC + 40, 256, 3),
        (DMA + 4, 1, 4),
        (DMA + 8, 0, 4),
        (DMA + 12, 0, 4),
        (DMA, 0, 4),
        (A + 16, 0, 0),
        (B, 1, 0),
        (R + 0x184, 1, 0),
        (R + 0x1AF, 1, 0),
        (B + 16, 0x100, 0),
        (layout.split, 0, 0),
        (layout.link + 2, 0, 0),
        (R + 0x143, 0, 0),
    ]:
        c = shoe(raw)
        config(c, layout, False)
        adc = ADC8(c, sym, layout)
        put(c, addr, new, 4 if addr >= 0x40000000 else 1)
        writes = []
        c.hook_add(
            UC_HOOK_MEM_WRITE, lambda c, t, a, *_: writes.append(a), begin=0x40000000, end=0x4FFFFFFF
        )
        # A non-native ADC configuration must remain untouched on a skip.
        put(c, layout.store + 13, 7)
        run(c, X + clean.SLOT + sym["monitor"])
        check(
            not writes and val(c, layout.store + 14, 1) == value and not val(c, layout.store + 8, 2),
            f"guard failed at {addr:#x}",
        )
    c = shoe(raw)
    config(c, layout, False)
    adc = ADC8(c, sym, layout)
    for value in (0, 179, 421, 1023, 280, 0, 0, 0, 0, 281):
        adc.take(value)
        check(not val(c, layout.store + 10, 1), "spurious wake")
    adc.take(180)
    check(val(c, layout.store + 10, 1) == 1 and val(c, layout.store + 11, 1) == 20, "half-press filter")
    print("PASS: 16 ADC guards, three latched hardware faults and ADC debounce")


def full_power_radio(raw, sym, layout):
    """Inject STOP around both the previous and current poll boundaries.

    These are executed X5 poll counts, deliberately not camera times. The
    reference is the E1/E2 sequence captured at the emulated radio pins.
    """
    cases = 0
    for source in ("latch", "level"):
        for arrival in (3600, 3601, 18000, 29999, 30000, 30001):
            c = shoe(raw)
            config(c, layout)
            radio = Radio(c, layout)
            polls = 0
            def sample(cpu, pc, size, context):
                nonlocal polls
                polls += 1
                if polls == arrival:
                    if source == "level":
                        put(cpu, A + 16, 0, 4)
                    else:
                        check(val(cpu, EXTI + 12) & Q_PIN, "PA6 latch not armed")
                        radio.pending |= Q_PIN
            pc = X + clean.SLOT + sym["split_poll_q"]
            c.hook_add(UC_HOOK_CODE, sample, begin=pc, end=pc)
            shoot(c, radio)
            radio.check_end()
            expected = [packet(0xE1, 1)]
            if arrival <= 30_000:
                expected.append(packet(0xE2, 1))
            check(polls == min(30_000, arrival) and radio.committed == expected,
                  ("RF STOP window", source, arrival, polls, radio.committed))
            cases += 1
    return cases


def active_stop(raw, layout, engineering):
    for case in (
        "fresh",
        "borrowed",
        "stale",
        "software",
        "routed",
        "invalid_clock",
        "level",
        "detached",
        "bad",
    ):
        c = shoe(raw)
        config(c, layout, False)
        put(c, R + 0x137, 0)
        put(c, R + 0x2E0, 0 if case == "invalid_clock" else 48000000, 4)
        put(c, 0x40021018, 1, 4)
        put(c, 0x4001000C, 0x100 if case == "routed" else 0, 4)
        put(c, EXTI + 16, 64 if case == "software" else 0, 4)
        put(c, EXTI + 8, 1 << 15, 4)
        falling = (1 << 15) | (Q_PIN if case in ("borrowed", "routed") else 0)
        put(c, EXTI + 12, falling, 4)
        put(c, A + 16, Q_PIN, 4)
        if case == "bad":
            put(c, R + 0x31F, 0xC9)
        state = {"pending": X_PIN | (Q_PIN if case == "stale" else 0), "polls": 0}
        edges = []

        def read(cpu, t, a, n, w, _):
            put(cpu, a, state["pending"], 4)

        def ack(cpu, t, a, n, w, _):
            state["pending"] &= ~w

        def pins(cpu, t, a, n, w, _):
            if cpu.reg_read(UC_ARM_REG_PC) == X + 0x7360:
                state["polls"] += 1
                if state["polls"] == 11:
                    if case == "level":
                        put(cpu, a, 0, 4)
                    elif case == "detached":
                        put(cpu, B + 16, 0x100, 4)
                    else:
                        state["pending"] |= Q_PIN

        def output(cpu, t, a, n, w, _):
            if a in (B + 24, B + 40) and w & 128:
                edges.append((int(a == B + 24), state["polls"]))

        c.hook_add(UC_HOOK_MEM_READ, read, begin=EXTI + 20, end=EXTI + 20)
        c.hook_add(UC_HOOK_MEM_WRITE, ack, begin=EXTI + 20, end=EXTI + 20)
        c.hook_add(UC_HOOK_MEM_READ, pins, begin=A + 16, end=A + 16)
        c.hook_add(UC_HOOK_MEM_WRITE, output, begin=B + 24, end=B + 40)
        run(c, X + 0xF10, count=650000)
        end = 20_000 if case in ("stale", "software", "routed") else 11
        expected = [] if case == "bad" else [(0, 0), (1, end)]
        check(edges == expected, f"active latch {case}: {edges} != {expected}")
        # The engineering build deliberately retains the masked latch during
        # late observation. The valid STOP and invalidation paths restore it.
        if not engineering or end != 20_000:
            check(val(c, EXTI + 12) == falling, "falling trigger not restored " + case)
        check(val(c, EXTI + 8) == 1 << 15 and not val(c, EXTI) & 64, "unrelated EXTI state")
    print(
        "PASS: wired PB7 immediate short STOP and level release, stale, software, route, detach and invalid D1"
    )


def paired(body, raw, sym, layout, engineering, *, merit=False):
    import godox_it32_clean_native as ft
    from godox_it32_clean_runtime import CONTACT_BASE

    u, link = verify_body.make_pair(body, raw)
    c = link.lamp
    check(
        val(c, ft.FILM_PEER, 1) == 1 and val(c, ft.FILM_PEER + 1, 1) == clean.REVISION[engineering],
        "BA/BB did not bind exact peer",
    )
    put(c, ft.FILM_MODE, 1)
    put(c, ft.CAP, 495, 2)
    put(c, R + 0xB44, 1)
    put(c, ft.LCD, 0 if merit else 16)
    put(c, ft.TIME, 100, 4)
    if merit:
        for off, v in [(0xB8, 0), (0xBE3, 0), (0xBDE, 0), (0xA23, 0), (0x109, 1), (0x10A, 0)]:
            put(c, R + off, v)
        for _ in range(11):
            run(c, L + 0x11860)
        check(
            val(c, ft.S + 5, 1) == 1 and val(c, ft.S + 56) == 1, "failed to open merit via 11 wheel inputs"
        )
    put(u, A + 16, READY, 4)
    put(u, B + 16, 0, 4)
    put(u, R + 0x1AF, 0)
    put(u, R + 0x137, 0)
    reply = verify_body.status_poll(u, link)
    check(
        reply[2] & 128
        and reply[3] & 128
        and val(u, layout.link + 2, 1) == 1
        and val(u, layout.split, 1) == 1,
        "matched D1 missing clean arm/capability",
    )
    adc = ADC8(u, sym, layout)
    adc.take(280)
    adc.take(277)
    put(u, layout.store, 512, 4)
    for _ in range(12):
        verify_body.status_poll(u, link)
    pages = [row[0] for row in link.transactions if row[0][:1] == b"\xe8"]
    events = [f for f in pages if f[1] == 0xE1]
    check(
        len(events) == 1 and events[0][3:24] == bytes(u.mem_read(layout.store, 21)),
        "coherent E1 contact frame",
    )
    check(
        [f[1] for f in pages if f[1] != 0xE1] == (list(range(0xD0, 0xD5)) if engineering else []),
        "unexpected diagnostic traffic",
    )
    check(val(c, CONTACT_BASE) == 1 and val(c, CONTACT_BASE + 18, 1) == 1, "E1 not accepted by body")
    lights = []
    ft.stub(c, 0x080156A0, lambda c, *_: (lights.append(1), ft.resume(c)))
    for _ in range(15):
        run(c, L + 0x231A8)
    if merit:
        check(
            not lights
            and not val(c, ft.S + 5, 1)
            and not val(c, ft.S + 7, 1)
            and val(c, ft.S + 56) == 1
            and not val(c, ft.S)
            and not val(c, ft.S + 8),
            "ADC8 half-press did not dismiss or issued a flash command",
        )
        print("PASS: 11 detents, X5 ADC8 filtered pair, E8/E1 over simulated SPI, lamp UI exit")
        return
    check(lights == [1] and not val(c, ft.LCD, 1) & 16, "E1 did not wake the selected body")

    verify_body.status_poll(u, link, corrupt=True)
    check(
        val(u, R + 0x31F, 1) & 0xC0 == 0xC0
        and not val(u, layout.link + 2, 1)
        and val(u, layout.split, 1) == 1,
        "bad D1 did not inhibit only wired control",
    )
    old = val(u, layout.store + 8, 2)
    adc.take(280)
    adc.take(280)
    check(val(u, layout.store + 8, 2) == old and not val(u, layout.store + 11, 1), "bad D1 allowed ADC")

    # Exercise the real fallback task through the first watchdog interval.
    # Corrupt the next D1 too; do not accidentally validate a recovered link.
    def corrupt(cpu, t, a, n, w, _):
        if link.flag and link.frame == b"\xd0" and link.rx == 192:
            put(cpu, a, val(cpu, a) ^ 32, 4)

    # Like sync_native_menu_to_shoe, expose the SCB priority registers on
    # both CPUs while entering the real foreground worker directly.
    for cpu in (u, c):
        cpu.mem_map(0xE000E000, 4096)
    hook = u.hook_add(UC_HOOK_MEM_READ, corrupt, begin=B + 16, end=B + 16)
    index = len(link.transactions)
    put(u, layout.store, 1024, 4)
    for _ in range(67):
        run(u, X + 0x6C46, X + 0x6C4A)
    u.hook_del(hook)
    check(
        [f[0] for f, _, _ in link.transactions[index:]] == [0xD0] and not val(u, layout.link + 2, 1),
        "invalid D1 scheduled stale E8",
    )
    put(u, B + 16, 0x100, 4)
    put(u, R + 0x143, 0)
    put(u, R + 0x133, 3)
    put(u, R + 0x14A, 0)
    r = Radio(u, layout)
    adc.take(280)
    adc.take(280)
    check(r.committed == [packet(0xE3, 1)], "detach lost remembered arm")
    put(u, R + 0x143, 1)
    put(u, B + 16, 0, 4)
    put(c, ft.FILM_MODE, 0)
    verify_body.status_poll(u, link)
    check(not val(u, layout.split, 1), "valid D1 cannot clear split authorization")
    old = val(u, layout.store + 8, 2)
    adc.take(280)
    check(val(u, layout.store + 8, 2) == old, "film off sampled ADC8")
    if not engineering:
        index = len(link.transactions)
        put(u, layout.store, 1536, 4)
        for _ in range(12):
            verify_body.status_poll(u, link)
        check(not any(f[:1] == b"\xe8" for f, _, _ in link.transactions[index:]), "film-off heartbeat")
    print("PASS: BA/BB, D1, E1 and LCD, two bad D1, detached wake, valid OFF, profile transport")


def radio_pair(image, sym, layout, engineering):
    """Feed only bytes decoded from the shoe GPIO into the paired lamp."""
    import godox_it32_clean_rx_test as rx
    import godox_it32_clean_native as ft
    from godox_it32_clean_ui import STATE

    u, link, c, usb = rx.fixture(image, engineering)
    check(val(u, layout.split, 1) == 1, "native D1 did not authorize detach")
    for off, v in [(0x143, 0), (0x133, 3), (0x137, 0), (0x14A, 0), (0x1AF, 0), (0x184, 0)]:
        put(u, R + off, v)
    put(u, A + 16, READY, 4)
    put(u, B + 16, 0x100, 4)
    tx = Radio(u, layout, stop=True)
    adc = ADC8(u, sym, layout)
    adc.take(280)
    adc.take(280)
    shoot(u, tx)
    tx.check_end()
    wake, start, stop = tx.committed
    lights = []
    ft.stub(c, 0x080156A0, lambda c, *_: (lights.append(1), ft.resume(c)))
    put(c, ft.TIME, 200, 4)
    for data in (wake, wake, wake[:3] + bytes([wake[3] ^ 1])):
        rx.radio_input(c, data)
    for _ in range(15):
        run(c, L + 0x231A8)
    status = bytes(usb.ctrl_transfer(0xC0, 0x51, 0x113, 0, 64, 1200))
    check(
        unpack_from("<4H", status, 28) == (0, 1, 1, 2) and lights == [1] and not val(c, ft.LCD, 1) & 16,
        "corrupt or duplicate E3 accepted",
    )
    check(not val(c, ft.FILM_MODE + 1, 1) and not val(c, STATE + 8), "wake caused exposure")
    radio = rx.Radio(c, 80, stop)
    rx.radio_input(c, start)
    check(
        [item[0] for item in radio.edges] == [1, 0x10000]
        and not radio.selected
        and rx.power.read_power(usb)["last_fttl"]["cause"] == "radio_stop",
        "end-to-end RF gate",
    )
    print("PASS: decoded TX bytes -> lamp E3/duplicate/CRC, E1 START and E2 GPIO STOP")


def verify(image, *, engineering, parent=None):
    """Validate both the packaged X5 image and its actual matching lamp."""
    body = Path(image).read_bytes() if isinstance(image, (str, Path)) else bytes(image)
    stock, expected, sym = build(engineering, parent)
    raw = body[SHOE_OFFSET : SHOE_OFFSET + SIZE]
    check(raw == expected, "embedded X5 mismatch")
    layout = clean.LAYOUT[engineering]
    check_identity(stock, raw, sym, layout, engineering)
    battery_cycles(raw, sym, photo=True, layout=layout)
    adc_guards(raw, sym, layout)
    radio_tests(raw, sym, layout)
    full_radio = full_power_radio(raw, sym, layout)
    active_stop(raw, layout, engineering)
    with patch.object(split, "SPLIT_STATE", layout.split):
        modes = {}
        split.test_split_keep_awake(stock, raw, mode_audit=modes)
        check(all(x[0] == x[1] for m, x in modes.items() if m & 3), "manual standby changed")
    with patch.object(leds, "SPLIT_STATE", layout.split):
        leds.test_fttl_recognition(raw, marker=sym["split_green"])
    paired(body, raw, sym, layout, engineering)
    paired(body, raw, sym, layout, engineering, merit=True)
    radio_pair(body, sym, layout, engineering)
    verify_body.test_shoe_interlocks(body, raw, split_routing=True)
    if engineering:
        limit = 3500
        verify_body.test_latched_stop(body, raw, stock, limit, long_stop=True, active_latch=True, active_polls=20_000)
        verify_body.test_trace_bridge(body, raw, limit)
        verify_body.test_trace_retry(body, raw)
        verify_body.test_late_stop(body, raw, limit, stable=True, latch=True, long_stop=True, active_polls=20_000)
    return {
        "revision": clean.REVISION[engineering],
        "rf_stop_poll_boundary_cases": full_radio,
        "sha256": sha(raw),
        "free_flash": SIZE - clean.SLOT - sym["photo_end"],
        "heap": R + 0x810 - layout.heap,
        "offsets": {
            k: clean.SLOT + sym[k]
            for k in (
                "monitor",
                "sample_x_and_stop",
                "split_tx_stop",
                "split_send",
                "rf_command",
                "rf_wait",
                "rf_yield",
                "diag_flush",
                "diag_main_tick",
            )
        },
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--engineering", action="store_true")
    args = parser.parse_args()
    print(verify(args.image, engineering=args.engineering))
