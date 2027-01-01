"""Unicorn replay of the round V1.02 X5 startup, parser, gate and updater.

The lamp executes instructions from the supplied package. We provide GPIO
levels, SPI bytes and bootloader replies. Delay loops and the upgrade screen
are skipped. Upgrade traffic is caught at the native packet transmitter.
No device access and no USB or optical acceptance.
"""
from struct import pack, unpack_from

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R11,
    UC_ARM_REG_SP,
)
from godox_x5n_replay import L, R, board, check, put, run

PB = 0x40020400
SPI = 0x40013000
BOOT = R + 0x1FE40
FILM = R + 0x1D1C0
MS = L + 0x2AB70
US = L + 0x2ABE0
SENDER = L + 0x1DEF0
GATE = L + 0x116CC


def val(c, addr, size=1):
    return int.from_bytes(c.mem_read(addr, size), "little")


def resume(c):
    c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))


def startup_pins(image):
    """Run the GPIO initializer, PB5 sample, selected pulse and pull-up restore."""
    for sync in (0, 32):
        c = board(L, image)
        c.mem_map(0xE000E000, 4096)
        put(c, PB + 16, 64 | sync, 4)
        for addr in (MS, US):
            c.hook_add(UC_HOOK_CODE, lambda c, *_: resume(c), begin=addr, end=addr)
        run(c, L + 0x49AF2, L + 0x49B26)
        check(val(c, PB, 4) & 0x3FC0 == 0x280 and val(c, PB + 32, 4) & 0xFF000 == 0x55000,
              "PB3/PB4 must be AF5 and PB5/PB6 inputs")
        check(val(c, PB + 12, 4) & 0x3C00 == 0x1400, "PB5/PB6 pull-ups not restored")
        check(val(c, 0x4001380C, 4) & 0xFF0 == 0x110 and val(c, 0x40013C00, 4) & 0x60 == 0x60
              and val(c, 0x40013C08, 4) & 0x60 == 0x40 and val(c, 0x40013C0C, 4) & 0x60 == 0x60
              and val(c, 0xE000E100, 4) & (1 << 23), "PB5 falling and PB6 both-edge EXTI9_5")
        check(val(c, BOOT + 12, 4) == 64 | sync, "raw PB5/PB6 cold sample")


class Boot:
    def __init__(self, image, *, sync_high=True, battery=True, set_released=True):
        c = self.cpu = board(L, image)
        c.mem_map(0xE000E000, 4096)
        self.ack, self.pulses, self.delays, self.packets = [], [], [], []
        self.gates, self.waits, self.arrival = [], 0, None
        self.accept = True
        for addr, n in ((R + 0x167C, SPI), (SPI + 8, 2), (R + 0x1650, 0x40003000),
                        (0x40020010, 16 * battery), (PB + 16, 64 + 32 * sync_high),
                        (0x40020810, 0x2002 + 0x4000 * set_released), (0x40021C10, int(not battery))):
            put(c, addr, n, 4)
        for off, n in ((0x9F2, 1), (0xA03, 1), (0xB6E, 0x7B)):
            put(c, R + off, n)
        # +32C30, +47414 and +55848 are UI / progress helpers of the updater.
        for addr in (MS, US, SENDER, GATE, L + 0x32C30, L + 0x47414, L + 0x55848):
            c.hook_add(UC_HOOK_CODE, self.call, begin=addr, end=addr)
        for addr in (SPI + 12, PB + 24, 0x40020018, 0x40020818):
            c.hook_add(UC_HOOK_MEM_WRITE, self.observe, begin=addr, end=addr)
        # Deliberately contradict r0 using r1 (square sample) and bit 15.
        sample = 0x20 if sync_high else 0x8000
        c.reg_write(UC_ARM_REG_R0, sample)
        c.reg_write(UC_ARM_REG_R1, sample ^ 0x8020)
        run(c, L + 0x49B10, L + 0x49B1A)
        check(bytes(c.mem_read(BOOT, 8)) == b"X5BT\1\0\x40\0" and val(c, BOOT + 12, 4) == sample,
              "X5BT header or GPIOB sample")
        flags = val(c, BOOT + 24, 4)
        check(flags & 0x19 == battery + 8 * set_released + 16 * (not sync_high), "round key/USB inputs")
        self.expected = [] if sync_high else [0x400000, 64, 0x400000, 64]
        check(self.pulses == self.expected and self.delays == ([] if sync_high else [6, 1, 6]),
              ("unexpected PB6 cold pulse", self.pulses, self.delays))

    def observe(self, c, access, addr, size, value, _):
        if addr == SPI + 12:
            self.ack.append(value & 255)
        elif addr == PB + 24:
            self.pulses.append(value)
        else:
            raise AssertionError(f"unexpected output {addr:#x}={value:#x} in dock startup")

    def call(self, c, addr, size, _):
        arg = c.reg_read(UC_ARM_REG_R0)
        if addr == GATE:
            self.gates.append(val(c, R + 0xA4C))
            return  # run the actual native poll and readiness check
        if addr == MS:
            self.delays.append(arg)
            if arg == 5:
                self.waits += 1
                if self.arrival == self.waits:
                    c.emu_stop()
                    return
        elif addr == SENDER:
            payload = bytes(c.mem_read(arg, c.reg_read(UC_ARM_REG_R1)))
            self.packets.append(payload)
            if payload[0] == 0xC8:
                put(c, R + 0xA4E, int(self.accept))
            if payload[0] in (0xC8, 0xC1):
                put(c, R + 0xA4F, 0)
            if payload[0] == 0xC5:
                put(c, R + 0xA4D, 1)
            c.reg_write(UC_ARM_REG_R0, 0)
        resume(c)

    def receive(self, opcode, arg=None, *, bad=False):
        c = self.cpu
        self.ack.clear()
        data = [opcode] if arg is None else [opcode, arg, ((opcode + arg + 1) & 255) ^ int(bad)]
        for byte in data:
            c.reg_write(UC_ARM_REG_R0, byte)
            run(c, L + 0x1C970)
        return bytes(self.ack)

    def identify(self, rev, *, bad=False):
        check(self.receive(0xBA, 0x20) == b"\xba" and val(self.cpu, R + 0xBC) == 2, "BA Nikon")
        ack = self.receive(0xBB, rev, bad=bad)
        if not bad:
            check(val(self.cpu, R + 0x1FDF1) == rev, "wire revision lost")
        return ack

    def gate(self, *, arrival=None):
        c = self.cpu
        self.arrival = arrival
        c.reg_write(UC_ARM_REG_R11, 1)
        sp = c.reg_read(UC_ARM_REG_SP)
        end = L + 0x49BC4
        c.emu_start((L + 0x49BB0) | 1, end, count=800000)
        if arrival is not None:
            check(c.reg_read(UC_ARM_REG_PC) == MS and val(c, R + 0xA03) == 1, "missed C4 injection")
            saved = c.context_save()
            check(self.receive(0xC4, 2) == b"\xc4", "late C4 ACK")
            c.context_restore(saved)
            c.emu_start(c.reg_read(UC_ARM_REG_LR) | 1, end, count=800000)
        check(c.reg_read(UC_ARM_REG_PC) == end and c.reg_read(UC_ARM_REG_SP) == sp, "native gate exit")
        check(val(c, R + 0xA03) == 2 and val(c, R + 0xA10) == 1, "native phase transition")
        check(val(c, BOOT + 44, 4) == val(c, R + 0xA53), "gate latch mismatch")
        check(val(c, BOOT + 48, 4) == self.waits << 16, "wait counter")
        return val(c, R + 0xA53)

    def send(self, *, accept=True):
        self.accept = accept
        run(self.cpu, L + 0x49C24, L + 0x49C28, count=5000000)
        check(self.pulses == self.expected, "extra PB6 pulse after entry")
        return self.packets


def transfer(image, rev, *, accept=True, arrival=None):
    m = Boot(image, sync_high=False)
    if rev is not None:
        check(m.identify(rev) == b"\xbb", "upgrade candidate BB not acknowledged")
    if arrival is None:
        check(m.receive(0xC4, 2) == b"\xc4", "Nikon C4 ignored")
    check(m.gate(arrival=arrival) == 1, "stage-1 C4 did not latch")
    check(m.gates == ([1] if arrival is None else [0, 1]), "native gate recheck")
    packets = m.send(accept=accept)
    raw = image[0xA0000:0xA8000]
    offer = b"\xc8" + pack("<IH", sum(raw), len(raw))
    if not accept:
        check(packets == [offer, b"\xc5\1"], "bootloader decline")
        return
    check([p[0] for p in packets] == [0xC8] + ([0xC0] * 16 + [0xC1]) * 32 + [0xC3, 0xC5],
          "upgrade packet sequence")
    check(packets[0] == offer and packets[-2:] == [b"\xc3\1", b"\xc5\1"], "offer / finalization")
    segments = [p for p in packets if p[0] == 0xC0]
    for i, p in enumerate(segments):
        check(len(p) == 70 and unpack_from("<HB", p, 1) == (i, 64)
              and unpack_from("<H", p, 68)[0] == 1 + sum(p[:68]), f"segment {i}")
    check(b"".join(p[4:68] for p in segments) == raw, "payload differed from packaged X5 N")
    for i, p in enumerate(p for p in packets if p[0] == 0xC1):
        check(p[1:] == pack("<I", sum(raw[i * 1024:(i + 1) * 1024])), f"block {i}")


def boot_decision(image, target, rev):
    """Run the packaged X5 reset decision and its actual BA/BB frame builder.

    A nonmatching version is a test input to the same sender. Only the
    version argument changes. The radio and X5 bootloader are not simulated.
    """
    from godox_x5n_replay import B, X, Link, shoe
    u = shoe(image[0xA0000:0xA8000])
    link = Link(u, image, initialize_lamp=True, round_body=True)
    u.mem_map(0xE000E000, 4096)
    put(u, B + 16, 1, 4)
    put(u, R + 0x143, 1)
    put(u, R + 0x137, 1)
    resets = []

    def identity(c, *_):
        check(c.reg_read(UC_ARM_REG_R1) == target, "wrong packaged BB version")
        if rev != target:
            c.reg_write(UC_ARM_REG_R1, rev)

    u.hook_add(UC_HOOK_CODE, identity, begin=X + 0x3AB4, end=X + 0x3AB4)
    u.hook_add(UC_HOOK_MEM_WRITE, lambda c, t, a, n, v, _: resets.append(v),
               begin=0xE000ED0C, end=0xE000ED0C)
    run(u, X + 0x3AAA, X + (0x3B92 if rev == target else 0x3AEE))
    frames = [b"\xba\x20\xdb", bytes((0xBB, rev, (0xBC + rev) & 255))]
    replies = [0xBA, 0xFF if rev == target else 0xBB]
    check(link.transactions == [(f, (a,), 8) for f, a in zip(frames, replies)],
          "BA/BB cold exchange")
    check(not link.pb7, "sync output during X5 startup")
    check(resets == ([] if rev == target else [0x05FA0004]), ("unexpected X5 reset", rev, resets))
    return dict(wire=b"".join(frames).hex(), replies=bytes(replies).hex(), reset=bool(resets))


def test(image, engineering):
    target = 0x18 + int(engineering)
    sibling = target ^ 1
    check(all(image[0xA0000 + p] == target for p in (0x3AB2, 0x4C1E)), "X5 image mismatch")
    startup_pins(image)
    decisions = {f"BB{rev:02X}": boot_decision(image, target, rev) for rev in (4, target, sibling)}
    # D1 uses the native 04 compatibility field, but only the matching
    # revision may advertise film. E8 transport waits for normal running.
    checks = 0
    for rev in (4, target, sibling):
        m = Boot(image)
        c = m.cpu
        m.identify(rev)
        check(val(c, R + 0xA21) == 4 and val(c, FILM + 3) == rev, "compatibility or peer byte")
        for phase in (1, 2, 3):
            put(c, R + 0xA03, phase)
            for armed in (0, 1):
                put(c, FILM, armed)
                d = m.receive(0xD0)
                check(len(d) == 24 and d[-1] == (0xD1 + sum(d[:-1])) & 255, "D1 checksum")
                check(d[2] & 0xC0 == 128 * (rev == target and armed), "mixed dock authorized")
                check(d[3] & 0xC0 == 128 * (rev == target and phase == 3), "diagnostic marker")
                checks += 1
        for phase, inhibit in ((1, 1), (2, 1), (3, 1), (3, 0)):
            put(c, R + 0xA03, phase)
            put(c, R + 0xA10, inhibit)
            check(m.identify(rev) == (b"\xff" if inhibit else b"\xbb"), "inhibit or runtime BB")
            checks += 1

    # Exercise the actual V1.02 sender through both successful paths. A
    # loader may also issue C4 without a BB. Test its decline response.
    transfer(image, 4)
    transfer(image, sibling, arrival=180)
    transfer(image, None, accept=False)
    blocked = 0
    for rev in (4, sibling, target):
        for options in ({}, {"battery": False}, {"set_released": False}):
            m = Boot(image, **options)
            m.identify(rev)
            check(m.gate() == 0 and not m.send(), "BB alone triggered an upgrade")
            check(m.waits == (1000 if rev != target and not options else 0), "unbounded wait")
            blocked += 1
        for fault in ("checksum", "sticky", "no_image", "post_brand", "post_latch", "post_image"):
            m = Boot(image)
            c = m.cpu
            m.identify(rev)
            if fault == "sticky":
                put(c, R + 0xA4C, 1)
            else:
                bad = fault == "checksum"
                check(m.receive(0xC4, 2, bad=bad) == (b"" if bad else b"\xc4"), "C4 validation")
            if fault == "no_image":
                put(c, R + 0xB6E, 0)
            check(m.gate() == int(rev != target and fault.startswith("post_")), "gate guard")
            if fault.startswith("post_"):
                put(c, R + {"post_brand": 0xBC, "post_latch": 0xA53, "post_image": 0xB6E}[fault], 0)
            check(not m.send(), ("unexpected upgrade", rev, fault))
            blocked += 1

    for rev in (0, 1, target, 0x1A, 0xFF):
        m = Boot(image)
        m.identify(rev)
        m.receive(0xC4, 2)
        check(m.gate() == 0 and not m.send(), "unsupported or already installed X5")
        blocked += 1

    m = Boot(image)
    check(not m.identify(target, bad=True) and not val(m.cpu, FILM + 2)
          and not val(m.cpu, R + 0x1FDF1), "bad BB changed identity")
    check(m.gate() == 0 and not m.send(), "bad BB triggered upgrade")
    blocked += 1
    m = Boot(image)
    check(m.gate() == 0 and not m.send() and m.waits == 0, "empty dock changed startup")
    blocked += 1
    return dict(target=f"BB{target:02X}", startup=decisions, status_checks=checks,
                blocked=blocked, transfers=["BB04", f"BB{sibling:02X}"], segments_each=512,
                blocks_each=32, declined=1, physical=False)
