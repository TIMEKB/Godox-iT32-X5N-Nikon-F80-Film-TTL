"""FTTL F1.20, actual ARM gate and radio bit sequences, no hardware access.

The emulated peripheral clocks are deliberately synthetic. No camera, optical
energy, RF propagation or calibrated oscillator measurements are claimed.
"""

from contextlib import contextmanager
from unittest.mock import patch
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_R8, UC_ARM_REG_PRIMASK, UC_ARM_REG_SP
import godox_it32_clean_ui as ui
from godox_it32_clean_status import decode_status
import godox_it32_clean_native as t
import godox_it32_bin_verify as v
import godox_it32_power_read as power
from godox_x5n_replay import L, R, put, run, check
from godox_x5n_receiver_test import USB, val
from godox_it32_fttl_ui import check_fttl_menu

CSR = 0xE000E010
DWT = 0xE0001004
PA = 0x40020018
PC = 0x40020818
IRQ = 0x40013C14
TICK = 168
NOMINAL = 3500
MAX_READY = 4272


def full_limit(adc):
    """Independent expectation from stock 1/1 at the native ready threshold."""
    return 3500 * 495**2 // adc**2 if 448 <= adc < 495 else 3500


def mounted(tenths, adc=495, cause=1):
    return (cause << 28) | (adc << 16) | tenths


def limit(w, adc):
    if not w or w == 0xFFFFFFFF:
        return full_limit(adc)
    v = min(495, w >> 16 & 4095)
    n = min(adc, 495) if 0 < adc <= 1023 else v
    tenths = min(10 * full_limit(adc), max(10, ((w & 65535) * v * v + n * n // 2) // (n * n)))
    return tenths / 10 if tenths % 10 else tenths // 10


def reload_us(goal):
    """The fallback timer rounds the fractional target UP to a whole microsecond."""
    return (round(goal * 10) + 9) // 10


def timed_cause(goal, adc=495):
    return "reference_cap" if goal < full_limit(adc) else "timer_limit"


DEFAULT_ANCHOR = mounted(1250)
KEYS = bytes((-2 * n) & 255 for n in range(-9, 10))


def fixture(image, engineering, *, fec=0, wireless=True, anchor=0, voltage=507):
    raw = image[0xA0000:0xA8000]
    u, link = v.make_pair(image, raw)
    c = link.lamp
    c.mem_write(R + 0xDE, KEYS)
    put(c, R + 0x9F2, 0)
    check_fttl_menu(c, [True], onboard_setting=v.BODY_SETTING)
    put(c, ui.STATE, anchor, 4)
    v.prepare_exposure(c, 0, voltage)
    t.timing_fixture(c)
    put(c, R + (0xB2C if wireless else 0xB22), KEYS[9 + fec])
    d1 = v.status_poll(u, link)
    check(d1[2] & 128, "FTTL not armed on real D1")
    if wireless:
        put(c, t.WIRELESS_MODE, 4)
    put(c, t.LCD, 16)
    return u, link, c, USB(c, image)


def radio_input(c, data):
    c.mem_write(R + 0x863, data)
    c.reg_write(UC_ARM_REG_R4, t.WIRELESS_MODE)
    c.reg_write(UC_ARM_REG_R6, R + 0x863)
    c.reg_write(UC_ARM_REG_R8, R + 0xA4)
    run(c, L + 0x16F54, L + 0x17072, count=4000000)


class Radio:
    """A GPIO slave. Decode real SCK/MOSI, emulate MISO and end-of-packet.

    The synthetic SysTick advances in one-us polling steps before the IRQ and
    in programmable fractional steps per timer read during a transaction.
    Each timer read can also be forced to be the last one.
    """

    def __init__(
        self,
        c,
        arrival,
        payload,
        *,
        rxbytes=4,
        half=24,
        force=None,
        force_dwt=None,
        force_goal=NOMINAL,
        stuck=False,
        prebusy=False,
        sfd=False,
        follow=None,
        seed=1000,
        lead=0,
        entry=0,
        tail=0,
        post=0,
        poll=0,
        mhz=TICK,
        stalled=False,
        dwt=True,
    ):
        self.arrival = arrival
        self.payload = payload
        self.rxbytes = rxbytes
        self.half = half
        self.force = force
        self.force_dwt = force_dwt
        self.force_goal = force_goal
        self.stuck = stuck
        self.prebusy = prebusy
        self.sfd = sfd
        self.active = self.selected = self.clock = self.mosi = False
        self.edges = []
        self.loads = []
        self.frames = []
        self.elapsed = self.queries = 0
        self.ready = self.expired = False
        self.forced_at = None
        self.serial = False
        self.follow = follow
        self.expired_polls = 0
        self.seed, self.lead, self.entry, self.tail = seed, lead, entry, tail
        self.post, self.poll, self.after_low_reads = post, poll or mhz, 0
        self.elapsed = entry
        self.mhz = mhz
        self.stalled = stalled
        self.dwt = dwt
        self.reads = 0
        put(c, R + 0xBB, int(mhz == 56))
        put(c, R + 0xBD8, mhz * 1000000, 4)
        put(c, 0xE0001000, int(dwt), 4)
        put(c, DWT, seed, 4)
        # Only skip the OEM wall-clock delay primitive. Native strobes and
        # every command/data clock on the fast path must execute in ARM.
        c.ctl_remove_cache(L + 0x2AC28, L + 0x2AC84)
        t.stub(c, L + 0x2AC28, t.resume)
        for addr in (PA, PC, IRQ, CSR + 4):
            c.hook_add(UC_HOOK_MEM_WRITE, self.write, begin=addr, end=addr)
        for addr in (PC - 8, CSR, CSR + 8, IRQ, DWT):
            c.hook_add(UC_HOOK_MEM_READ, self.read, begin=addr, end=addr)

    def write(self, c, access, addr, size, b, ctx):
        if addr == CSR + 4:
            self.loads.append(b)
        elif addr == IRQ and b & 256:
            if self.active:
                self.serial = True
            self.ready = False
        elif addr == PC:
            if b & 0x80000000:
                check(not self.selected, "CS already low")
                self.selected = True
                self.frames.append([0, 0])
            if b & 0x8000:
                self.selected = False
                if self.follow and self.frames[-1] == [0xFF, 40]:
                    self.arrival, self.payload = self.follow
                    self.follow = None
                    self.serial = False
        elif addr == PA:
            if b in (1, 0x10000):
                self.edges.append((b, self.elapsed))
                self.active = b == 1
                check(c.reg_read(UC_ARM_REG_PRIMASK) == 1, "unmasked gate")
                if self.dwt:
                    self.set_clock(c, 0 if self.active else self.tail)
            if b & 0x4000:
                self.mosi = True
            if b & 0x40000000:
                self.mosi = False
            if b & 0x20000000:
                self.clock = False
            if b & 0x2000:
                check(self.selected and not self.clock, "invalid SCK")
                self.clock = True
                rec = self.frames[-1]
                if rec[1] < 8:
                    rec[0] = rec[0] * 2 + int(self.mosi)
                rec[1] += 1

    def set_clock(self, c, extra=0):
        cycles = self.seed + self.lead + self.elapsed + extra
        put(c, DWT, cycles & 0xFFFFFFFF, 4)

    def read(self, c, access, addr, size, b, ctx):
        if addr == DWT and self.edges and not self.active and self.dwt:
            self.after_low_reads += 1
            if self.after_low_reads >= 2:
                self.set_clock(c, self.tail + self.post)
        elif addr == CSR:
            self.reads += 1
            check(self.reads <= 2500 + MAX_READY * self.mhz // self.poll, "no bounded gate exit")
            self.elapsed += self.half if self.serial else self.poll
            if self.serial:
                self.queries += 1
                if self.force == self.queries:
                    self.forced_at = tuple(self.frames[-1])
                    self.elapsed = self.loads[-1]
                if self.force_dwt == self.queries:
                    self.forced_at = tuple(self.frames[-1])
                    self.elapsed = self.mhz * self.force_goal - self.lead
            if self.arrival and self.elapsed >= self.arrival * self.mhz and not self.serial:
                self.ready = True
            if self.elapsed >= self.loads[-1] and not self.stalled:
                self.elapsed = self.loads[-1]
                self.expired = True
                self.expired_polls += 1
            put(c, CSR, 0x10005 if self.expired else 5, 4)
            if self.dwt:
                self.set_clock(c)
        elif addr == CSR + 8:
            put(c, addr, max(0, self.loads[-1] - self.elapsed), 4)
        elif addr == IRQ:
            put(c, addr, 256 if self.ready else 0, 4)
        elif addr == PC - 8:
            data = 256 if self.sfd and self.active else 0
            if self.selected:
                cmd, n = self.frames[-1]
                if n == 0 and (self.stuck if self.active else self.prebusy):
                    data |= 0x4000
                if n > 8:
                    i = (n - 9) // 8
                    stream = bytes([self.rxbytes]) if cmd == 0xFB else self.payload
                    check(i < len(stream), ("unplanned read", cmd, i))
                    if stream[i] & (128 >> ((n - 9) % 8)):
                        data |= 0x4000
            put(c, addr, data, 4)


def case(
    image,
    engineering,
    stop,
    *,
    anchor=DEFAULT_ANCHOR,
    fec=0,
    voltage=507,
    payload=None,
    expected=None,
    seq=4,
    mask=0,
    **radio,
):
    u, link, c, usb = fixture(image, engineering, anchor=anchor, fec=fec, voltage=voltage)
    cap = limit(anchor, voltage)
    timer = reload_us(cap)
    board = Radio(c, stop, payload or t.wire(0xE2, seq), **radio)
    c.reg_write(UC_ARM_REG_PRIMASK, mask)
    saved = val(c, R + 0xB5C, 2), c.reg_read(UC_ARM_REG_SP)
    radio_input(c, t.wire(0xE1, seq))
    check((val(c, R + 0xB5C, 2), c.reg_read(UC_ARM_REG_SP)) == saved, "gate/SP not restored")
    check(
        c.reg_read(UC_ARM_REG_PRIMASK) == mask and not board.selected and not board.clock,
        ("restore SPI or IRQ", board.frames, mask),
    )
    if radio.get("prebusy"):
        check(not board.edges and not board.loads, "prebusy gate")
        return {}
    check(
        board.edges == [(1, 0), (65536, board.elapsed)] and board.loads == [timer * TICK],
        ("active gate", board.edges, board.loads, cap),
    )
    check(board.frames[:3] == [[0x36, 8], [0x3A, 8], [0x34, 8]], ("strobes", board.frames))
    check(board.expired_polls == int(board.expired), "consumed COUNTFLAG twice")
    timed = board.expired or board.elapsed >= (round(cap * 10) * TICK + 5) // 10
    if expected is not None:
        check((not timed) == expected, ("unexpected cause", cap, stop, board.frames, board.elapsed))
    if not timed:
        check(
            board.frames[3:] == [[0xFB, 16], [0xFF, 40]] * (2 if radio.get("follow") else 1),
            ("truncated STOP", board.frames),
        )
    p = bytes(usb.ctrl_transfer(0xC0, 0x51, 0x113, 0, 64, timeout=1200))
    status = decode_status(p, revision=0x18 + engineering)
    plan = status["last_rx_arm"]
    check(
        plan
        and plan["ceiling_us"] == cap
        and plan["timer_us"] == timer
        and status["rx_arms"] == 1
        and plan["adc"] == voltage,
        ("RX cap", plan, anchor, voltage),
    )
    check(
        val(c, ui.STATE) == anchor and status["locked_rx"] == (anchor not in (0, 0xFFFFFFFF)),
        "RX rewrote reference",
    )
    actual = power.read_power(usb)["last_fttl"]
    end = (timed_cause(cap, voltage) if board.elapsed < full_limit(voltage) * TICK else "timer_limit") if timed else "radio_stop"
    check(
        actual and actual["cause"] == end and abs(actual["gate_us"] - board.elapsed / TICK) < 0.11,
        ("incorrect USB", actual, board.elapsed, board.frames, board.queries),
    )
    return dict(
        fec=fec,
        stop=stop,
        cap=cap,
        timer_us=timer,
        gate_ticks=board.elapsed,
        queries=board.queries,
        end=end,
        interrupted=board.forced_at,
    )


def wired(image, engineering, stop, *, fec=0, anchor=0, capture=False, voltage=507, mhz=TICK):
    u, link, c, usb = fixture(image, engineering, anchor=anchor, fec=fec, wireless=False, voltage=voltage)
    check(mhz in (168, 56), "unsupported test clock")
    put(c, R + 0xBB, int(mhz == 56))
    put(c, R + 0xBD8, mhz * 1_000_000, 4)
    cap = full_limit(voltage)
    end = min(cap, stop or cap)

    def clock(cpu, access, addr, size, value, data):
        if value == 0x10000:
            put(cpu, DWT, 1000 + end * mhz, 4)

    handle = c.hook_add(UC_HOOK_MEM_WRITE, clock, begin=PA, end=PA)
    edges = v.sync_edge(u, link, stop, None, True, True, sample_pc=v.SHOE_POLL_GPIO)
    check(edges[0] == (0, 0) and edges[-1] == (1, stop or 20_000), ("PB7", edges))
    result = v.lamp(c, edges[-1][1], expected_limit=cap)
    check(result["ticks"] == end and result["timer"] == [cap * mhz], ("wired gate", result))
    reading = power.read_power(usb)
    actual = reading["last_fttl"]
    check(
        actual
        and actual["gate_us"] == end
        and actual["cause"] == ("timer_limit" if end == cap else "dock_release"),
        ("wired cause", actual, end),
    )
    check((reading["last_dock_release"] == actual) == (end < cap), ("false dock reference", reading))
    p = bytes(usb.ctrl_transfer(0xC0, 0x51, 0x113, 0, 64, timeout=1200))
    status = decode_status(p, revision=0x18 + engineering)
    check(
        status["last_mounted"] == actual
        and status["last_live"] == actual
        and not status["rx_arms"]
        and not status["locked_rx"],
        ("dock capture", status),
    )
    if capture:
        c.hook_del(handle)
        return c, usb
    return end


def full_power_paths(image, engineering):
    """Independent normal M 1/1 oracle, short STOP, RF, and fallback at both clocks."""
    rows = []
    for adc in (448, 449, 450, 460, 475, 490, 494, 495, 504, 509):
        full = full_limit(adc)
        for mhz in (56, 168):
            check(wired(image, engineering, None, voltage=adc, mhz=mhz) == full, "dock clipped")
        check(wired(image, engineering, full - 1, voltage=adc) == full - 1, "late dock STOP")
        rf = case(image, engineering, None, voltage=adc, anchor=0, expected=False)
        early = case(image, engineering, full-100, voltage=adc,
                     anchor=mounted(full*10, adc, 2), expected=True)
        check(rf["cap"] == full and early["cap"] == full and early["end"] == "radio_stop",
              ("wrong full radio ceiling", rf, early))
        rows.append((adc, full))
    return {"adc_and_1_1_us": rows, "wired_clocks_mhz": [56, 168], "paths": 5 * len(rows)}


def interlocks(im, engineering):
    matrix = [
        (0xBC, 1),
        (0xBC, 3),
        (0xBC, 255),
        (0x1D180, 2),
        (0x1D183, 0x14),
        (0x1D183, 0x19 - engineering),
        (0x1D182, 0),
        (0x1D180, 0),
        (0xA5, 0x80),
        (0x828, 0),
        (0xAF9, 1),
        (0xAF9, 2),
        (0xAF9, 0x10),
        (0x1D181, 1),
        (0xB70, 1),
        (0xB77, 1),
        (0xB1C, 1),
        (0xB44, 0),
        (0xAE3, 1),
        (0xACA, 1),
    ]
    for addr, value in matrix:
        u, link, c, usb = fixture(im, engineering, anchor=0)
        b = Radio(c, 20, t.wire(0xE2, 4))
        put(c, R + addr, value)
        radio_input(c, t.wire(0xE1, 4))
        check(
            not b.edges and not b.loads and not power.read_power(usb)["last_fttl"],
            ("unwanted pulse", hex(addr), value),
        )
    u, l, c, usb = fixture(im, engineering, anchor=0)
    # A bad start and a stray stop must not consume a valid sequence.
    b = Radio(c, 20, t.wire(0xE2, 0))
    data = t.wire(0xE1, 0)
    put(c, t.TIME, 0xFFFFFF00, 4)
    radio_input(c, t.wire(0xE2, 0))
    radio_input(c, data[:3] + bytes([data[3] ^ 1]))
    # This entry is reached only after the stock D5 dispatch. Vary all
    # remaining bits, then prove the good start with the same ID still works.
    for bit in range(8, 32):
        damaged = (int.from_bytes(data, "little") ^ (1 << bit)).to_bytes(4, "little")
        radio_input(c, damaged)
        check(not b.edges and not b.loads, ("damaged radio START", bit))
    check(not b.edges and not b.loads, "stray pulse")
    radio_input(c, data)
    first = power.read_power(usb)
    check(len(b.edges) == 2 and first["last_fttl"]["cause"] == "radio_stop", "first START")
    for ms in (0xFFFFFF01, 0xFFFFFFFF, 0, 243):
        put(c, t.TIME, ms, 4)
        radio_input(c, data)
        check(len(b.edges) == 2 and power.read_power(usb) == first, "re-armed duplicate START")
    return len(matrix) + 7


@contextmanager
def transient(c):
    own = c.hook_add
    hooks = []

    def add(*args, **kwargs):
        h = own(*args, **kwargs)
        hooks.append(h)
        return h

    with patch.object(c, "hook_add", add):
        try:
            yield
        finally:
            for h in reversed(hooks):
                c.hook_del(h)


def transition_test(image, engineering):
    """Execute actual gate and UI handlers in one lamp RAM across role changes."""
    from godox_it32_clean_status import Reader

    u, link, c, usb = fixture(image, engineering, wireless=False)
    ref = Reader(usb)
    seq = 0
    owners = []

    def verify_ring(target):
        owners.append(target)
        if not engineering:
            return
        s = ref.capture()
        records = s["engineering"]["history"]
        check(
            [r.get("rx_arm", {}).get("ceiling_us") for r in records] == owners[:-9:-1],
            ("wrong plan after role change or ring wrap", owners, records),
        )
        last_rx = max(i for i, x in enumerate(owners, 1) if x is not None)
        check(s["engineering"]["rx_timing"]["seq"] == last_rx, "re-dock moved timing to a different gate")

    def start(role):
        t.timing_fixture(c)
        put(c, t.WIRELESS_MODE, role)
        put(c, t.BODY_SHOE_BRAND, 0 if role else 2)
        put(c, t.LCD, 0)
        put(c, R + 0xB44, 1)
        put(c, R + 0x82A, 10)
        put(c, R + 0xB8, 0)
        put(c, R + 0xBE3, 2 if role else 0)
        put(c, R + 0xBDE, 0)
        put(c, R + 0xA23, 0)
        put(c, R + 0x109, 1)
        put(c, R + 0x10A, 0)
        put(c, R + 0x820, 0)

    def status():
        return ref.snapshot()["reference"]

    def dock(end):
        start(0)

        def clock(cpu, access, addr, size, value, data):
            if value == 0x10000:
                put(cpu, DWT, 1000 + (end or NOMINAL) * TICK, 4)

        with transient(c):
            c.hook_add(UC_HOOK_MEM_WRITE, clock, begin=PA, end=PA)
            out = v.lamp(c, end, expected_limit=NOMINAL)
            check(out["ticks"] == (end or NOMINAL), ("wired gate", out))
        d = status()
        verify_ring(None)
        check(
            d["last_mounted"]
            and d["last_mounted"]["gate_us"] == (end or NOMINAL)
            and not d["trim_thirds"]
            and not d["locked_rx"]
            and not val(c, R + 0x820, 1),
            ("mounted reference", d),
        )
        return val(c, ui.STATE)

    def fire(stop, want, thirds=0):
        nonlocal seq
        seq += 1
        start(4)
        w = val(c, ui.STATE)
        with transient(c):
            b = Radio(c, stop, t.wire(0xE2, seq))
            radio_input(c, t.wire(0xE1, seq))
        rec = status()
        verify_ring(want)
        plan = rec["last_rx_arm"]
        check(
            b.loads == [reload_us(want) * TICK]
            and len(b.edges) == 2
            and rec["rx_arms"] == seq
            and plan["ceiling_us"] == want
            and plan["trim_thirds"] == thirds
            and rec["trim_thirds"] == thirds
            and rec["locked_rx"] == bool(w)
            and plan["timer_us"] == reload_us(want)
            and rec["last_live"]["cause"] == ("radio_stop" if stop else timed_cause(want))
            and rec["last_mounted"] == plan["reference"]
            and w == val(c, ui.STATE),
            ("RX sequence", seq, w, b.loads, rec),
        )
        return rec

    fire(None, NOMINAL)
    anchor = dock(69)
    a = fire(10, 69)
    for i in range(3):
        start(0)
        check(val(c, ui.STATE) == anchor, "reattach changed reference")
        start(4)
        fire(None, 69)
    check(a["last_live"]["gate_us"] < 69, "early STOP missed")
    run(c, L + 0x11860)
    fire(None, 78, 1)
    fire(10, 78, 1)
    run(c, L + 0x893C)
    fire(None, 69)
    run(c, L + 0x893C)
    fire(None, 62, -1)
    check(dock(69) == anchor, "same-power re-dock")
    fire(None, 69)
    dock(148)
    fire(None, 148)
    dock(None)
    rec = fire(None, NOMINAL)
    check(
        rec["last_mounted"]["cause"] == "timer_limit"
        and rec["last_mounted"]["gate_us"] == NOMINAL
        and rec["last_live"]["gate_us"] == NOMINAL,
        "mixed timer limits",
    )
    return dict(
        dock=4, wireless=seq, reconnections=3, correlated_histories=len(owners) if engineering else 0
    )


def tables(image, engineering):
    """Use the stock manual timings as an independent gate oracle.
    Walk from the anchor to both dial limits, including out-of-range
    detents. Check all native step transitions under four capacitor readings."""
    levels = power.M_US
    counts = limits = 0
    with t.target(image, engineering):
        c = t.cold(image)
        t.lamp_init(c, 4)
        put(c, R + 0xB8, 0)
        put(c, R + 0xBE3, 2)
        put(c, R + 0x109, 1)
        put(c, R + 0x10A, 0)
        put(c, R + 0xBDE, 0)
        put(c, R + 0xA23, 0)
        put(c, R + 0x820, 0)
        put(c, R + 0xBD8, 168000000, 4)
        put(c, R + 0xBB, 0)
        native = val(c, R + 0xB2C, 1)
        for anchor_i, us in enumerate(levels):
            ref = mounted(us * 10)
            for adc in (460, 485, 495, 507):
                put(c, t.CAP, adc, 2)
                put(c, ui.STATE, ref, 4)
                put(c, ui.STATE + 4, 0)
                shift = 0
                for d in [0] + [1] * 10 + [-1] * 20 + [1] * 10:
                    if d:
                        run(c, L + (0x11860 if d == 1 else 0x893C))
                        shift = max(-9, -anchor_i, min(9, 21 - anchor_i, shift + d))
                    expect = (
                        min(full_limit(adc), levels[anchor_i + shift] * 495**2 // min(adc, 495) ** 2)
                        if shift
                        else limit(ref, adc)
                    )
                    got = t.invoke(c, "radio_width")
                    check(
                        got == reload_us(expect)
                        and val(c, ui.STATE + 4, 1) == shift % 256
                        and val(c, ui.STATE) == ref
                        and val(c, ui.STATE + 16, 2) == round(expect * 10)
                        and val(c, ui.STATE + 91, 1) == shift % 256,
                        ("manual step", anchor_i, adc, d, shift, expect, got),
                    )
                    counts += 1
                    limits += int(expect == full_limit(adc))
        for bad in (
            0,
            0xFFFFFFFF,
            mounted(0),
            mounted(50001),
            mounted(340, 0),
            mounted(310, 1024),
            mounted(123, 495, 3),
            mounted(123, 495, 4),
        ):
            put(c, ui.STATE, bad, 4)
            check(t.invoke(c, "radio_width") == NOMINAL, "invalid anchor used")
        # Fractional microseconds survive at zero trim. Absent ADC, ties
        # and the low end all have deterministic bounded behaviour.
        edge = 0
        for previous in (1, 460, 495, 507, 1023):
            for current in (0, 1, 455, 482, 495, 515, 1023, 65535):
                for w in (1, 284, 285, 286, 290, 300, 690, 694, 695, 696, 9999, 10409, 19999, 20000, 20001, 34999, 35000, 35001, 42720, 42999, 50000):
                    ref = mounted(w, previous)
                    put(c, t.CAP, current, 2)
                    put(c, ui.STATE, ref, 4)
                    put(c, ui.STATE + 4, 0)
                    check(
                        t.invoke(c, "radio_width") == reload_us(limit(ref, current))
                        and val(c, ui.STATE + 16, 2) == round(limit(ref, current) * 10),
                        ("rounding", w, previous, current),
                    )
                    edge += 1
        check(
            not val(c, ui.STATE + 56)
            and not val(c, R + 0x820, 1)
            and val(c, R + 0xB2C, 1) == native
            and val(c, ui.STATE + 8) == counts + 8 + edge,
            "unexpected write during RX trim",
        )
    return dict(
        nominal_steps=len(levels),
        dial_checks=counts,
        capped=limits,
        voltage_rounding=edge,
        invalid_anchors=8,
    )


def calibrated_gates(image, engineering):
    """Separate GPIO timing from reporting latency on both actual ARM images."""
    from godox_it32_clean_status import Reader, brief

    def gate(anchor, *, trim=0, arrival=None, **clocks):
        _, _, c, usb = fixture(image, engineering, anchor=anchor, voltage=505)
        put(c, ui.STATE + 4, trim & 255)
        board = Radio(c, arrival, t.wire(0xE2, 8), **clocks)
        radio_input(c, t.wire(0xE1, 8))
        reading = Reader(usb).capture()
        plan = reading["reference"]["last_rx_arm"]
        shot = reading["last_shot"]
        check(board.loads == [plan["timer_us"] * board.mhz] and len(board.edges) == 2, "timer load")
        check(
            not board.clock and not board.selected and val(c, ui.STATE) == anchor, "SPI cleanup or anchor"
        )
        if engineering:
            e = reading["engineering"]
            rx = e["rx_timing"]
            check(
                rx["end"] == shot["end"]
                and e["history"][0]["rx_arm"] == rx["rx_arm"]
                and all(plan[key] == value for key, value in rx["rx_arm"].items()),
                "timing owner",
            )
            if board.dwt:
                check(
                    abs(rx["gate_us"] - shot["us"]) < 0.006
                    and abs(rx["tail_us"] - board.tail / board.mhz) < 0.001
                    and abs(rx["entry_us"] - (board.lead + board.entry) / board.mhz) < 0.001,
                    "DWT checkpoints",
                )
        return board, reading, shot

    # V3 hardware: 393 ticks before LOAD/VAL, 1836 more entering
    # the polling path. Inject different software delays AFTER PA0.
    # The same low edge must be reported regardless of the logging cost.
    cases = 0
    worst = 0.0
    for previous in (290, 310, 340, 370, 410, 690, 1047, 1056, 1164, 2180, 3650, 9490):
        target = previous / 10
        for poll in (21, 31, 47):
            durations = []
            for post in (0, 1871, 6197):
                b, r, shot = gate(
                    mounted(previous, 510),
                    seed=0xFFFFF000,
                    lead=393,
                    entry=1836,
                    tail=3,
                    poll=poll,
                    post=post,
                )
                elapsed = 393 + b.elapsed + 3
                deadline = (previous * TICK + 5) // 10
                check(
                    deadline <= elapsed <= deadline + poll + 3
                    and shot["end"] == "reference_cap"
                    and "达到设定功率" in brief(r)
                    and "灯内超时停止" not in brief(r)
                    and "已达最大闪光时长" not in brief(r)
                    and round(elapsed / TICK, 2) == shot["us"]
                    and not b.expired,
                    ("PA0 gate", shot, target, poll, post),
                )
                if engineering:
                    diag = r["engineering"]["rx_timing"]
                    check(
                        diag["deadline_cycles"] == deadline
                        and abs(diag["after_gpio_us"] - post / TICK) < 0.001
                        and abs(diag["before_timer_est_us"] - 393 / TICK) < 0.001
                        and abs(diag["tail_us"] - 3 / TICK) < 0.001,
                        ("edge diagnostics", diag),
                    )
                durations.append(elapsed)
                worst = max(worst, abs(elapsed / TICK - target))
                cases += 1
            check(len(set(durations)) == 1, "post-gate code changed measured light duration")
    # Vary latency before the polling loop without restarting the deadline.
    for split in (0, 250, 2850, 5450, 5681):
        b, r, s = gate(mounted(1164, 510), lead=split, poll=21, entry=57)
        check(
            s["end"] == "reference_cap" and 116.39 <= s["us"] <= 116.53 and b.loads == [117 * TICK],
            ("pre-loop latency", split, s, b.loads),
        )
    anchor = mounted(1164, 510)
    for clock in (56, 168):
        b, r, s = gate(anchor, mhz=clock, arrival=4, seed=0xFFFFFF00, post=6197)
        check(
            s["end"] == "radio_stop" and b.loads == [clock * 117] and "无线 STOP" in brief(r),
            "early STOP overwritten",
        )
        for hard in (0, mounted(35040, 510, 2), mounted(35000)):
            for stalled in (False, True):
                b, r, s = gate(hard, mhz=clock, lead=clock * 34, seed=0xFFFE0000, stalled=stalled)
                check(
                    b.expired_polls == 0
                    and s["us"] == NOMINAL
                    and s["end"] == "timer_limit"
                    and "已达最大闪光时长" in brief(r)
                    and "灯内超时停止" not in brief(r)
                    and r["reference"]["last_live"]["cause"] == "timer_limit",
                    ("absolute guard", s),
                )
        for seed in (0, 0xFFFFFFFF):
            for w, cap in ((0, NOMINAL), (mounted(1047, 510), 105)):
                b, _, s = gate(w, mhz=clock, dwt=False, seed=seed)
                check(
                    b.expired_polls == 1
                    and b.elapsed == cap * clock
                    and s["us"] is None
                    and s["end"] == timed_cause(cap),
                    "missing DWT fallback",
                )
        for goal in (9490, 9495, 9499, 9500, 9501, 34990, 34995, 34999, 35000):
            b, r, s = gate(mounted(goal), mhz=clock, poll=5, lead=2 * clock)
            check(
                s["end"] == timed_cause(goal / 10) and abs(s["us"] - goal / 10) < 0.1,
                ("RX cap boundary", clock, goal, s),
            )
        for short in (1, 29, 31, 34, 37, 38, 41):
            b, _, s = gate(mounted(short * 10), mhz=clock)
            check(b.loads == [short * clock] and s["end"] == "reference_cap", "short gate underflow")
    # Both deadlines can interrupt at every bit. Test a local target
    # with SysTick stalled, then the native 1/1 ceiling independently.
    for n in range(1, 118):
        for target in (106, NOMINAL):
            b, _, s = gate(
                mounted(target * 10), arrival=1, force_dwt=n, lead=5 * TICK, stalled=True, force_goal=target
            )
            check(
                b.queries == n
                and b.forced_at
                and not b.expired
                and s["us"] == target
                and s["end"] == timed_cause(target),
                ("DWT failed to preempt STOP", target, n, b.queries, s),
            )
    return dict(
        edge_delay_checks=cases,
        simulated_max_error_us=round(worst, 4),
        poll_cycles=[21, 31, 47],
        simulated_after_gpio_cycles=[0, 1871, 6197],
        start_variants=5,
        dwt_spi_cut_points=117,
        deadlines_per_point=2,
        clocks_mhz=[56, 168],
        short_width_cases=7,
        optical_measurement=False,
    )


def cross_profile(images):
    """Re-evaluate both profiles at every FEC step around the local cutoff.

    Absolute units here are synthetic. Model 117 reads from IRQ to the final
    confirmation, compare against the timer independently of the decoded cause.
    """
    counts = {"timer_limit": 0, "reference_cap": 0, "radio_stop": 0, "wired": 0}

    def paired(tick, half, **parameters):
        serial = sum(counts.values()) - counts["wired"]
        outcomes = [
            case(images[e], e, tick, half=half, seq=(7 + 53 * serial) & 255, mask=serial & 1, **parameters)
            for e in (False, True)
        ]
        a, b = outcomes
        check(a == b, ("RF profile disagreement", a, b))
        gate = a["gate_ticks"]
        limit = reload_us(a["cap"]) * TICK
        wanted = min(limit, tick * TICK + half * 117) if tick else limit
        check(
            gate == wanted and a["end"] == (timed_cause(a["cap"]) if gate == limit else "radio_stop"),
            ("wrong RF timing", tick, half, a),
        )
        counts[a["end"]] += 1
        return gate

    for fec in range(-9, 10):
        cap = (29, 31, 34, 37, 41, 45, 49, 54, 62, 69, 78, 92, 106, 125, 152, 180, 218, 490, NOMINAL)[fec + 9]
        for half in (12, 24, 48):
            timer = reload_us(cap)
            boundary = timer - (half * 117) // TICK
            arrivals = sorted(
                {
                    max(1, k)
                    for k in (
                        boundary - 2,
                        boundary - 1,
                        boundary,
                        boundary + 1,
                        timer - 1,
                        timer // 2,
                        1,
                        timer,
                        timer + 1,
                        cap,
                    )
                }
            )
            samples = [paired(tick, half, fec=fec, anchor=mounted(10 * cap)) for tick in arrivals]
            check(samples == sorted(samples), "STOP boundary order")
        for tick in (NOMINAL - 1, NOMINAL, NOMINAL + 1):
            a, b = [wired(images[e], e, tick, fec=fec) for e in (False, True)]
            check(a == b, ("wired profile disagreement", fec, tick, a, b))
            counts["wired"] += 1
    for tick in (1, 2, 462, 901, 932, 933, 934, 949, 950, 951, 1001, 2001, 3400, 3483, 3484, 3499, 3500, 3501, None):
        paired(tick, 24, anchor=0)
    check(
        counts["radio_stop"] > 60
        and counts["reference_cap"] > 200
        and counts["timer_limit"] > 10
        and counts["wired"] == 57,
        ("boundary coverage", counts),
    )
    return dict(
        wired=counts["wired"],
        rf_stop=counts["radio_stop"],
        rf_timer=counts["timer_limit"],
        rf_power=counts["reference_cap"],
        identical_pairs=sum(counts.values()),
        synthetic=True,
    )


def verify(image, *, engineering):
    def test(stop, **kwargs):
        return case(image, engineering, stop, **kwargs)

    # Every bit and the entire CS setup/hold path can independently time out.
    polls = test(12, expected=True)["queries"]
    check(polls >= 112, "missing per-bit timer reads")
    for n in range(1, polls + 1):
        out = test(12, force=n, mask=n % 2, expected=False)
        check(out["queries"] == n and out["interrupted"] is not None, ("deadline", n))
    for kwargs in (
        dict(stuck=True),
        dict(prebusy=True),
        dict(sfd=True),
        dict(rxbytes=0x84),
        *(dict(rxbytes=n) for n in range(4)),
    ):
        test(11, expected=False, **kwargs)
    good = t.wire(0xE2, 4)
    for bit in range(32):
        bad = (int.from_bytes(good, "little") ^ (1 << bit)).to_bytes(4, "little")
        test(11, payload=bad, expected=False)
    stale = t.wire(0xE2, 3)
    test(11, payload=stale, expected=False)
    test(11, payload=stale, follow=(51, good), expected=True)
    test(11, payload=stale, follow=(112, good), expected=False)
    for n in [0, 1, 0x7F, 0x80, 0xFE, 0xFF]:
        test(25, seq=n, expected=True)
    for w, expected in [
        (0, NOMINAL),
        (0xFFFFFFFF, NOMINAL),
        (mounted(10400, 495, 2), 1040),
        (mounted(35000, 495, 2), NOMINAL),
        (mounted(35060, 495, 2), NOMINAL),
        (mounted(1480), 148),
        (mounted(1060), 106),
        (mounted(290), 29),
        (mounted(1), 1),
        (mounted(9495), 949.5),
    ]:
        if w == mounted(9495):
            # Exercise the half-us target on a sufficiently fine clock.
            check(test(None, anchor=w, poll=84)["cap"] == expected, "fractional ceiling")
        else:
            check(test(None, anchor=w, expected=False)["cap"] == expected, "wrong RX ceiling")
    check(wired(image, engineering, None, anchor=mounted(290)) == NOMINAL, "RX cap leaked to wired")
    for adc in (460, 470, 480, 490, 495, 500, 507):
        test(None, anchor=mounted(1060, 490), voltage=adc, expected=False)
    points = []
    for tick, a, b in ((79, 1, 2), (109, 2, 3)):
        result = [test(tick, fec=n, anchor=mounted(4620), expected=True) for n in (a, b)]
        check(result[0]["gate_ticks"] == result[1]["gate_ticks"], "regressing FEC")
        points.append(result)
    pair = [test(s, expected=True) for s in (57, 58)]
    check(pair[1]["gate_ticks"] - pair[0]["gate_ticks"] == TICK, "57/58 step")
    points.append(pair)
    # Deliberately vary the simulated SPI rate. Same-clock STOP may be
    # capped, but increasing the cap must never shorten the gate.
    cases = 0
    for half in (12, 24, 48):
        for arrival in (57, 58, 79, 109, None):
            results = [test(arrival, fec=f, half=half) for f in range(-9, 10)]
            ticks = [r["gate_ticks"] for r in results]
            check(len(set(ticks)) == 1, ("FEC leaked into FTTL", half, arrival, ticks))
            cases += len(ticks)
    for f in range(-9, 10):
        check(wired(image, engineering, 148, anchor=0, fec=f) == 148, "FTTL FEC dock")
        check(wired(image, engineering, None, anchor=0, fec=f) == NOMINAL, "FTTL timer dock")
        check(test(148, fec=f, anchor=0, expected=True)["cap"] == NOMINAL, "FTTL FEC RX")
        for s in (None, 41, 148):
            wired(image, engineering, s, fec=f)
            cases += 1
    # End-to-end arrival sweep for a short locked reference.
    sweep = [test(s)["gate_ticks"] for s in range(1, 130)]
    check(
        sweep == sorted(sweep) and max(b - a for a, b in zip(sweep, sweep[1:])) <= TICK,
        "discontinuity on moving STOP",
    )
    return dict(
        full_power=full_power_paths(image, engineering),
        transitions=transition_test(image, engineering),
        calibration=calibrated_gates(image, engineering),
        dial=tables(image, engineering),
        arm_bits=True,
        forced_expiry_points=polls,
        bad_stop_bits=32,
        bad_start_payload_bits=24,
        stale_then_valid=True,
        spi_fault_cases=8,
        interlocks=interlocks(image, engineering),
        locked_sweep_cases=cases,
        fttl_fec_cases=57,
        arrival_sweep=len(sweep),
        original_counterexamples=points,
        nominal_cycles_per_tick=TICK,
        timing_model="Synthetic SysTick and FIFO, not calibrated optical or radio delay.",
    )
