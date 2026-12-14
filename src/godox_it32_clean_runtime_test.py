"""Offline F1.20 runtime regression against the actual Cortex-M4 USB and SPI hooks."""

from hashlib import shake_256
from pathlib import Path
from struct import pack, unpack_from

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_SP,
)

from godox_it32_bin_verify import USB_TEST_BASE, make_pair, usb_test_setup
from godox_x5n_replay import L, R, check, put, run

COMMON = {
    0: (b"ITFM", 32),
    0x107: (b"X5BT", 64),
    0x108: (b"X5SH", 36),
    0x10A: (b"X5RF", 12),
    0x10E: (b"X5CT", 44),
    0x111: (b"FT11", 16),
    0x113: (b"FTR4", 64),
    0x114: (b"F120", 8),
    0x115: (b"C15S", 24),
}
LAB = {
    0x116: (b"RXG4", 64),
    0x100: (b"ITDX", 56),
    0x106: (b"ITMX", 64),
    0x109: (b"X5DK", 44),
    0x10D: (b"X5WR", 24),
    0x110: (b"DCK1", 56),
    0x112: (b"FSQ2", 12),
}
CONTACT = R + 0x1D1D0
PEER = R + 0x1D183
LAST_BB = R + 0x1FDF1
TIME = R + 0x1104


def word(c, addr, size=4):
    return int.from_bytes(c.mem_read(addr, size), "little")


def packet(prefix):
    return prefix + bytes([(1 + sum(prefix)) & 255])


def frame(tag, payload, generation=1):
    check(len(payload) == 21, "wrong E8 payload size")
    return packet(bytes([0xE8, tag, generation]) + payload)


class Replay:
    def __init__(self, image, engineering):
        self.image, self.engineering = image, engineering
        self.rev = 0x19 if engineering else 0x18
        _, self.link = make_pair(image, image[0xA0000:0xA8000])
        self.c = c = self.link.lamp
        check(
            word(c, PEER, 1) == word(c, LAST_BB, 1) == self.rev and word(c, PEER - 1, 1) == 1,
            "embedded X5 and lamp did not pair",
        )
        c.mem_map(0xE000E000, 4096)
        c.mem_map(USB_TEST_BASE, 0x2000)
        for addr, value in ((0x9F2, 0), (0x1D180, 1), (0x828, 0), (0xAF9, 0), (0xB44, 1), (0x9D, 16)):
            put(c, R + addr, value)
        put(c, R + 0xB42, 495, 2)
        put(c, R + 0xBD8, 168000000, 4)
        put(c, TIME, 100, 4)
        # USB-powered entry, PB15 high. The cold entry accepts the native R1.
        c.reg_write(UC_ARM_REG_R1, 0x8000)
        run(c, L + 0x9122C)
        self.data = bytearray()
        self.in_setup = False
        self.write_rejections = 0
        self.sp = c.reg_read(UC_ARM_REG_SP)
        c.hook_add(UC_HOOK_MEM_WRITE, self.observe)
        self.read(0x114, allowed=False)
        self.setup(0, 9, 1)

    def observe(self, cpu, access, addr, size, value, data):
        if not self.in_setup:
            return
        if addr == USB_TEST_BASE + 0x1000:
            self.data.extend(value.to_bytes(size, "little"))
        # In addition to checking STALL, catch changes even when the IRQ
        # rejects a command only *after* storing its arguments.
        if not (
            self.sp - 1024 <= addr
            and addr + size <= self.sp
            or R + 0x1FE00 <= addr
            and addr + size <= R + 0x1FE2C
            or USB_TEST_BASE <= addr
            and addr + size <= USB_TEST_BASE + 0x2000
        ):
            raise RuntimeError(f"USB handler modified non-USB state at {addr:#x}")

    def setup(self, kind, request, value, *, allowed=True, index=0, length=0):
        self.data.clear()
        self.in_setup = True
        try:
            ok = usb_test_setup(self.c, self.image, kind, request, value, index=index, length=length)
        finally:
            self.in_setup = False
        check(ok == allowed and (ok or not self.data), f"EP0 {request:#x}/{value:#x}, STALL={not ok}")
        return bytes(self.data)

    def read(self, selector, *, allowed=True, index=0, length=64):
        return self.setup(0xC0, 0x51, selector, allowed=allowed, index=index, length=length)

    def receive(self, data):
        self.link.ack.clear()
        for byte in data:
            self.c.reg_write(UC_ARM_REG_R0, byte)
            run(self.c, L + 0x1C9B8)
        return bytes(self.link.ack)

    def status(self):
        expected = COMMON | (LAB if self.engineering else {})
        for selector in (0, 1, *range(0x100, 0x128)):
            reply = self.read(selector, allowed=selector in expected)
            if selector in expected:
                check((reply[:4], len(reply)) == expected[selector], f"bad layout for {selector:#x}")
        check(self.read(0x114) == b"F120" + bytes([5, self.rev, int(self.engineering), 0]), "identity")
        state = self.read(0x115)
        check(state[4:14] == bytes((1, 0, 0, 1, 2, 1, self.rev, self.rev, 1, 0)), ("wrong C15S", state))
        for i, addr in enumerate((0xB70, 0xB77, 0xB1C, 0xAE3, 0xACA)):
            put(self.c, R + addr, 0xAA)
            check(self.read(0x115)[13] == 1 << i, "wrong inhibit bit")
            put(self.c, R + addr, 0)
        self.setup(0x40, 0x51, 0x115, allowed=False)
        self.setup(0x40, 0x51, 0x116, allowed=False)
        self.read(0x116, index=1, allowed=False)
        check(unpack_from("<I", self.read(0x107), 12)[0] == 0x8000, "lost cold PB sample")
        p = self.read(0x113)
        check(
            p[4:7] == bytes([self.rev, self.rev, 0]) and p[7] & 0x70 == 0x70,
            "wrong revision, LCD or pairing flags",
        )
        put(self.c, PEER, self.rev ^ 1)
        check(not self.read(0x113)[7] & 0x40, "sibling X5 seen as paired")
        put(self.c, PEER, self.rev)
        for kwargs in (dict(index=1), dict(length=0)):
            self.read(0x114, allowed=False, **kwargs)
        self.setup(0x40, 0x51, 0x114, allowed=False)
        self.read(0xFFFF, allowed=False)

    def reject_writes(self, sequence):
        for peer in (self.rev, 0x0B):
            put(self.c, PEER, peer)
            for command in (0x5100, 0x5109, 0x5110, 0x5111, 0x5120, 0x5121):
                self.setup(0x40, 0x52, command, allowed=False, index=sequence if command == 0x5120 else 0)
                self.write_rejections += 1
        put(self.c, PEER, self.rev)

    def meter(self):
        c = self.c
        for addr, value in ((0xE000EDFC, 1 << 24), (0xE0001000, 1), (0x40020410, 0)):
            put(c, addr, value, 4)
        for reg, value in ((UC_ARM_REG_R8, 0x40020000), (UC_ARM_REG_R9, 1), (UC_ARM_REG_R10, 0x10000)):
            c.reg_write(reg, value)
        depth = 8 if self.engineering else 1
        # The same two live entry points report D (release), R (radio STOP)
        # and L (timer). Sequence nine wraps both history sizes.
        for sequence, cause in enumerate((1, 3, 2) * 3, 1):
            put(c, R + 0x1D181, 1 if cause == 1 else 2)
            tick, us = sequence * 50000, 60 + sequence
            put(c, 0xE0001004, tick, 4)
            run(c, L + 0x9120C)
            put(c, 0xE0001004, tick + 168 * us, 4)
            c.reg_write(UC_ARM_REG_R0, 0x10000 if cause == 2 else 0)
            run(c, L + 0x91210)
            put(c, R + 0x1D181, 0)
            h, shot = self.read(0), self.read(1)
            check(
                h[19] == min(sequence, depth) and unpack_from("<I", h, 8)[0] == sequence,
                "wrong meter depth or sequence",
            )
            check(
                len(shot) == 40
                and unpack_from("<II", shot) == (sequence, 168 * us)
                and shot[30:32] == bytes([1, cause]),
                "bad gate timing or cause",
            )
            last = cause << 28 | 495 << 16 | 10 * us
            if cause == 1:
                dock = last
                # Valid measured wired shot and current sequence, the former
                # 0x5120 preconditions, must not restore the one-shot setting.
                self.reject_writes(sequence)
            check(
                self.read(0x111)[8:] == pack("<II", last, dock) == c.mem_read(R + 0x1D210, 8),
                "power last/dock record moved or changed",
            )
        for i in range(1, depth + 1):
            check(unpack_from("<I", self.read(i))[0] == 10 - i, "shot history order")
        self.read(depth + 1, allowed=False)
        return depth

    def wake(self):
        c = self.c
        payload = bytearray(21)
        payload[4:12] = pack("<HHHBB", 0xA5, 277, 11, 1, 1)
        payload[14] = 1
        event = frame(0xE1, payload)
        d0, e8, accepted = (word(c, R + i) for i in (0x1FDC4, 0x1FDD8, 0x1FDDC))
        # Simulate a peer already mid-frame while the native parser is busy.
        # Even an all-D0 suffix must be swallowed until the next request.
        put(c, R + 0xA07, 1)
        check(not self.receive(b"\xe8") and word(c, CONTACT + 29, 1) == 24, "E8 skip flag")
        put(c, R + 0xA07, 0)
        check(not self.receive(b"\xd0" * 24) and not word(c, CONTACT + 29, 1), "leaked E8 suffix")
        reply = self.receive(b"\xd0")
        check(
            len(reply) == 24
            and (0xD1 + sum(reply[:-1])) & 255 == reply[-1]
            and word(c, R + 0x1FDC4) == d0 + 1,
            "D0 reply or counter lost",
        )
        put(c, LAST_BB, self.rev ^ 1)
        self.receive(event)
        put(c, LAST_BB, self.rev)
        self.receive(frame(0xE0, payload))
        self.receive(frame(0xE1, payload, 2))
        check(not self.receive(event[:-1] + bytes([event[-1] ^ 1])), "bad E1 acknowledged")
        check(not word(c, CONTACT), "old, invalid or mismatched E1 published")
        check(self.receive(event) == b"\xe8" and word(c, CONTACT) == 1, "missing E1 ACK/record")
        check(
            (word(c, R + 0x1FDD8), word(c, R + 0x1FDDC)) == (e8 + 6, accepted + 5),
            "lost E8 attempt or admission counter",
        )
        page = self.read(0x10E)
        check(
            page[20:42] == bytes([self.rev]) + payload and unpack_from("<II", page, 8) == (1, 100),
            "wrong E1 host data",
        )
        lights = []

        def backlight(cpu, *args):
            lights.append(1)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        h = c.hook_add(UC_HOOK_CODE, backlight, begin=0x080156A0, end=0x080156A0)
        for _ in range(15):
            run(c, L + 0x231A8)
        p = self.read(0x113)
        check(lights == [1] and not p[7] & 16 and not word(c, R + 0x9D, 1) & 16, "LCD stayed off")
        check(
            unpack_from("<4H", p, 28) == (1, 0, 1, 0)
            and p[59] == 1
            and unpack_from("<IIHH", p, 44) == (1, 100, 277, 11),
            "wake/ADC status lost",
        )
        put(c, R + 0x9D, 16)
        for _ in range(20):
            run(c, L + 0x231A8)
        c.hook_del(h)
        check(lights == [1] and not word(c, R + 0x1D181, 1), "stale E1 or unexpected exposure")

    def expiry(self):
        c = self.c
        for busy in (0, 1):
            d0 = word(c, R + 0x1FDC4)
            put(c, R + 0xA07, busy)
            check(not self.receive(b"\xe8"), "partial E8 generated a reply")
            put(c, R + 0xA07, 0)
            put(c, TIME, word(c, TIME) + 40, 4)
            reply = self.receive(b"\xd0")
            check(
                len(reply) == 24
                and (0xD1 + sum(reply[:-1])) & 255 == reply[-1]
                and word(c, R + 0x1FDC4) == d0 + 1
                and not word(c, CONTACT + 29, 1)
                and not word(c, R + 0xA05, 1),
                "first D0 after E8 timeout not counted",
            )

    def snapshots(self):
        c = self.c
        c.reg_write(UC_ARM_REG_R4, 3)
        c.reg_write(UC_ARM_REG_R5, 0)
        run(c, L + 0x23034, L + 0x23038)
        if self.engineering:
            check(
                unpack_from("<III", self.read(0x10D), 8) == (1, 100, 3),
                "local body wake record lost with E0",
            )
        else:
            check(not word(c, R + 0x1D1C0), "photo image logged the body wake history")
        snapshot = bytes(range(1, 97)) + b"\xaa\x01" + bytes(range(6)) + b"\0"
        for generation, extension in ((6, 0xA9), (7, 0xAA)):
            body = snapshot[:96] + bytes([extension]) + snapshot[97:]
            for i in range(5):
                reply = self.receive(frame(0xD0 + i, body[i * 21 : i * 21 + 21], generation))
                check(reply == b"\xe8", "checksum-valid E8 lost ACK")
                if i < 4 or generation == 6:
                    self.read(0x101, allowed=False)
        for i in range(5):
            page = self.read(0x101 + i, allowed=self.engineering)
            if self.engineering:
                check(
                    len(page) == 36
                    and page[12:] == bytes([0xD0 + i, 7]) + snapshot[i * 21 : i * 21 + 21] + b"\0",
                    "bad D0..D4 snapshot",
                )
        if not self.engineering:
            check(
                not word(c, R + 0x1FEFC, 1) and not word(c, R + 0x1FEE0),
                "photo image staged or published a full SPI snapshot",
            )

    def screen(self):
        c = self.c
        self.read(0x8000, allowed=False)
        base = R + 0x1F94
        pixels = shake_256(b"FTTL F1.20 RGB565").digest(320 * 172 * 2)
        c.mem_write(base, pixels)
        c.mem_write(R + 0x1F28, pack("<4I", base, 0, base, 320 * 172))
        c.mem_write(R + 0x1F44, pack("<6I", (172 << 16) | 320, 0, 0, R + 0x1F28, 2, 0x08036C89))
        tiles = len(pixels) // 64
        if self.engineering:
            check(unpack_from("<I", self.read(0x110), 12)[0] == 1, "valid screen rejected")
            check(b"".join(self.read(0x8000 + i) for i in range(tiles)) == pixels, "RGB565 mismatch")
            check(c.mem_read(base, len(pixels)) == pixels, "framebuffer changed")
        else:
            self.read(0x8000, allowed=False)
            self.read(0x8000 + tiles - 1, allowed=False)
        self.read(0x8000 + tiles, allowed=False)
        self.read(0x8000, length=63, allowed=False)
        self.read(0x8000, index=1, allowed=False)
        put(c, R + 0x1F28, base + 2, 4)
        self.read(0x8000, allowed=False)
        return tiles if self.engineering else 0

    def d1_flags(self):
        c = self.c
        # D1[2].7 authorizes wired FTTL. D1[3].7 is shared by E1 and the
        # engineering recorder. D1[3].6 was the removed Q probe.
        for peer, phase, clock, wifi, flags in (
            (self.rev ^ 1, 3, 0, 0, 0),
            (self.rev, 3, 1, 0, 0x0080),
            (self.rev, 1, 0, 0, 0x0080),
            (self.rev, 2, 0, 0, 0x0080),
            (self.rev, 3, 0, 4, 0x8000),
            (self.rev, 3, 0, 0, 0x8080),
        ):
            for addr, val in ((PEER, peer), (R + 0xA03, phase), (R + 0xBB, clock), (R + 0x828, wifi)):
                put(c, addr, val)
            data = self.receive(b"\xd0")
            check(
                len(data) == 24
                and (0xD1 + sum(data[:-1])) & 255 == data[-1]
                and unpack_from("<H", data, 2)[0] & 0xC080 == flags,
                f"bad D1 for peer {peer:#x}, phase {phase}, clock {clock}, wireless {wifi}",
            )

    def boot(self):
        c = self.c
        # The BA/BB exchange ran on both CPUs. A corrupted BB cannot update
        # the accepted revision or its USB record.
        before = self.read(0x108)
        check(before[28:31] == bytes([0xBB, 1, self.rev]), "valid BB ACK was not retained")
        bad = packet(bytes([0xBB, self.rev ^ 1]))
        check(
            not self.receive(bad[:-1] + bytes([bad[-1] ^ 1]))
            and self.read(0x108) == before
            and unpack_from("<H", self.read(0x10A), 10)[0] == 1,
            "BB checksum fault was lost",
        )
        # The first C4 can provide the brand. Reject the combination of a
        # different brand's phase-one C4 and a valid Nikon phase-two C4.
        for phase, payload, crc, count, nikon in (
            (1, 1, 0xC6, 1, 0),
            (2, 2, 0xC7, 2, 0),
            (1, 2, 0xC6, 2, 0),
            (1, 2, 0xC7, 3, 1),
        ):
            put(c, R + 0xBC, 0)
            put(c, R + 0xA03, phase)
            ack = self.receive(bytes([0xC4, payload, crc]))
            check(
                ack == (b"\xc4" if crc == payload + 0xC5 else b"")
                and unpack_from("<II", self.read(0x108), 16) == (count, nikon)
                and word(c, R + 0x1FDA0) == nikon,
                "invalid C4 supplied phase-one authorization",
            )

        delays = []

        def no_reply(cpu, pc, size, data):
            if pc == 0x08036BB8:
                delays.append(cpu.reg_read(UC_ARM_REG_R0))
            cpu.reg_write(UC_ARM_REG_R0, 0)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        # Mock only the native delay and failed native poll. The extension's
        # eligibility decisions and bounded polling loop execute on the image.
        for addr in (0x08036BB8, 0x0801D728):
            c.hook_add(UC_HOOK_CODE, no_reply, begin=addr, end=addr)
        put(c, R + 0xA4C, 0)
        for peer in (*range(0x1B), 255):
            put(c, PEER, peer)
            put(c, R + 0x1FE58, 9, 4)
            put(c, R + 0x1FE70, 0, 4)
            delays.clear()
            wanted = 1000 if peer == 0 or 2 <= peer <= 0x19 and peer != self.rev else 0
            check(
                run(c, L + 0x91230) == 0 and delays == [5] * wanted and word(c, R + 0x1FE72, 2) == wanted,
                f"boot wait mismatch for peer {peer:#x}",
            )


def verify(image, *, engineering: bool):
    """Exercise only the supplied image and its own X5. No archive or device required."""
    if isinstance(image, (str, Path)):
        image = Path(image).read_bytes()
    sim = Replay(bytes(image), engineering)
    sim.status()
    sim.d1_flags()
    sim.wake()
    sim.snapshots()
    sim.expiry()
    depth = sim.meter()
    tiles = sim.screen()
    sim.boot()
    return dict(
        identity=sim.read(0x114).hex(),
        history_depth=depth,
        lcd_tiles=tiles,
        blocked_vendor_writes=sim.write_rejections,
        wired_wake=1,
        spi_pages=5 if engineering else 0,
        c4_frames=4,
        boot_peer_cases=26,
    )
