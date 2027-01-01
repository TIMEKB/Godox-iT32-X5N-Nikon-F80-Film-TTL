"""Offline Cortex-M4 tests for iT32R V1.02 EXTI10, SPI and FTTL gate control.

Drive the stock PA10 ISR and every MOSI/MISO bit, from receipt of the START
frame through the firmware's STOP decision and the stock radio rearm. GPIO
levels, SysTick and DWT are synthetic. No peripheral hardware is opened.
"""

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK, UC_ARM_REG_SP

from godox_x5n_replay import board, check, put, run, L, R

PA = 0x40020018
IRQ = 0x40013C14
CSR = 0xE000E010
DWT = 0xE0001004
FILM = R + 0x1D1C0
POWER = R + 0x1D250
ANCHOR = POWER + 8
TICK = R + 0x1100
START = bytes.fromhex("d5 e1 04 42")
STOP = bytes.fromhex("d5 e2 04 41")
REFERENCE = 0x10000000 | 495 << 16 | 1250  # previously measured 125.0 us


def word(c, addr, n=4):
    return int.from_bytes(c.mem_read(addr, n), "little")


class Radio:
    def __init__(self, image, engineering, *, arrival=12, payload=STOP, mhz=168,
                 anchor=REFERENCE, adc=495, rxbytes=4, force=0, busy=None,
                 hold_packet=False, mask=0, dwt=True, systick=True, cpu=None):
        c = self.cpu = board(L, image) if cpu is None else cpu
        c.mem_map(0xE0001000, 4096)
        c.mem_map(0xE000E000, 4096)
        self.mask, self.mhz = mask, mhz
        self.arrival, self.payload, self.rxbytes = arrival, payload, rxbytes
        self.busy, self.hold_packet = busy, hold_packet
        self.dwt, self.systick, self.force = dwt, systick, force
        self.frames, self.gate, self.loads = [], [], []
        self.clock = self.mosi = self.selected = self.active = False
        self.pending = self.serial = False
        self.elapsed = self.polls = self.expiries = 0
        for off, b in ((0xA4, 12), (0xBC, 2), (0xBB, int(mhz == 56)), (0x828, 4), (0xB46, 1)):
            put(c, R + off, b)
        c.mem_write(FILM, bytes((1, 0, 1, 0x18 + engineering)))
        put(c, ANCHOR, anchor, 4)
        put(c, R + 0xB44, adc, 2)
        put(c, R + 0xB5E, 271, 2)
        put(c, R + 0xBDC, mhz * 1000000, 4)
        put(c, 0xE000EDFC, 1 << 24, 4)
        put(c, DWT - 4, int(dwt), 4)
        put(c, DWT, 0xFFFFFE00, 4)
        put(c, TICK, 0xFFFFFF00, 4)
        c.reg_write(UC_ARM_REG_PRIMASK, mask)
        # Omit only the OEM wall-clock delay loop, not the SPI or pulse code.
        delay = L + 0x2ABE0
        c.hook_add(UC_HOOK_CODE, self.delay, begin=delay, end=delay)
        for address in (IRQ, PA, PA + 0x800, CSR + 4):
            c.hook_add(UC_HOOK_MEM_WRITE, self.write, begin=address, end=address)
        for address in (IRQ, PA - 8, CSR, CSR + 8):
            c.hook_add(UC_HOOK_MEM_READ, self.read, begin=address, end=address)

    @staticmethod
    def delay(c, *_):
        c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

    def write(self, c, access, addr, size, b, ctx):
        if addr == IRQ:
            if b & 1024:
                self.serial = self.active
                self.pending = False
            return
        if addr == CSR + 4:
            self.loads.append(b)
            return
        check(addr == PA, "unexpected GPIOC radio transaction")
        if b in (0x80, 0x800000):
            check(c.reg_read(UC_ARM_REG_PRIMASK) == 1, "unmasked PA7 edge")
            self.active = b == 0x80
            self.gate.append((b, self.elapsed))
        elif b == 0x1000000:
            check(not self.selected, "double CS assertion")
            self.selected = True
            self.frames.append([0, 0])
        elif b == 0x100:
            check(not self.clock, "CS released while SCK high")
            self.selected = False
        elif b in (0x4000, 0x40000000):
            self.mosi = b == 0x4000
        elif b == 0x20000000:
            self.clock = False
        elif b == 0x2000:
            check(self.selected and not self.clock, "invalid SCK")
            self.clock = True
            f = self.frames[-1]
            if f[1] < 8:
                f[0] = (f[0] << 1) | int(self.mosi)
            f[1] += 1
        else:
            check(b == 0x80000, ("unexpected GPIOA write", hex(b)))

    def read(self, c, access, addr, size, b, ctx):
        if addr == IRQ:
            put(c, IRQ, 1024 if self.pending else 0, 4)
        elif addr == PA - 8:
            level = 1024 if self.active and self.hold_packet else 0
            if self.selected:
                cmd, n = self.frames[-1]
                if n == 0 and ((self.busy == "stop" and self.active) or
                               (self.busy == "start" and len(self.frames) == 2)):
                    level |= 512
                if n > 8:
                    data = bytes([self.rxbytes]) if cmd == 0xFB else (
                        self.payload if self.active else self.start
                    )
                    bit = n - 9
                    if data[bit // 8] & (128 >> (bit % 8)):
                        level |= 512
            put(c, addr, level, 4)
        elif addr == CSR + 8:
            put(c, addr, max(0, self.loads[-1] - self.elapsed), 4)
        elif addr == CSR:
            check(self.active and len(self.loads) == 1, "unexpected timer read")
            self.elapsed += 24 if self.serial else self.mhz
            if self.serial:
                self.polls += 1
                if self.polls == self.force:
                    self.elapsed = self.loads[-1]
            elif self.arrival and self.elapsed >= self.arrival * self.mhz:
                self.pending = True
            expired = self.systick and self.elapsed >= self.loads[-1]
            if expired:
                self.elapsed = self.loads[-1]
                self.expiries += 1
            put(c, CSR, 5 | (0x10000 if expired else 0), 4)
            if self.dwt:
                put(c, DWT, (0xFFFFFE00 + self.elapsed) & 0xFFFFFFFF, 4)

    def receive(self, start=START):
        c = self.cpu
        self.start = start
        self.pending = True
        saved = c.reg_read(UC_ARM_REG_SP), c.reg_read(UC_ARM_REG_PRIMASK), word(c, R + 0xB5E, 2)
        owner = word(c, FILM + 1, 1)
        anchor = word(c, ANCHOR)
        run(c, L + 0xA7E0, count=1000000)
        check(not self.clock and not self.selected and not self.pending, "SPI/EXTI left active")
        check(self.frames[-2:] == [[0x3A, 8], [0x34, 8]], ("native rearm", self.frames))
        check(saved == (c.reg_read(UC_ARM_REG_SP), c.reg_read(UC_ARM_REG_PRIMASK),
                        word(c, R + 0xB5E, 2)), "lost native timing, IRQ mask or stack")
        check(word(c, FILM + 1, 1) == owner and word(c, ANCHOR) == anchor, "changed owner or reference")
        check(self.expiries <= 1, "consumed COUNTFLAG twice")
        return self

    def verify(self, cause, us=125):
        check(self.frames[:4] == [[255, 40], [54, 8], [58, 8], [52, 8]], ("RF startup", self.frames))
        check(self.loads == [us * self.mhz], ("timer reload", us, self.loads))
        check(self.gate == [(128, 0), (0x800000, self.elapsed)], ("gate edges", self.gate))
        if cause == 3:
            check(self.frames[4:6] == [[251, 16], [255, 40]] and self.elapsed < self.loads[0],
                  ("STOP was not completed", self.frames, self.elapsed))
        else:
            check(self.elapsed == self.loads[0], ("unexpected cutoff", self.elapsed, self.loads))
        record = word(self.cpu, POWER)
        if self.dwt:
            check(record >> 28 == cause, ("cutoff reason", hex(record), cause))
            check((record & 65535) == (10 * self.elapsed + self.mhz // 2) // self.mhz, "reported width")
        else:
            check(record == 0xFFFFFFFF, "missing DWT reported as a measured width")
        return self


def test(image, engineering):
    """Exercise both deadlines at every point in a valid radio transaction."""
    def case(**kwargs):
        return Radio(image, engineering, **kwargs).receive()

    first = case().verify(3)
    polls = first.polls
    check(polls >= 112, "per-bit timer checks missing")
    for i in range(1, polls + 1):
        for systick in (True, False):
            simulated = case(force=i, systick=systick, mask=i % 2).verify(4)
            check(simulated.polls == i, ("late expiry", i, simulated.polls))
    for bit in range(32):
        bad = (int.from_bytes(STOP, "little") ^ (1 << bit)).to_bytes(4, "little")
        case(payload=bad).verify(4)
    for opts in (dict(hold_packet=True), dict(busy="stop"), dict(arrival=None),
                 *(dict(rxbytes=n) for n in (0, 1, 2, 3, 0x84))):
        case(**opts).verify(4)
    check(not case(busy="start").gate, "MISO busy before pulse")
    for mhz in (56, 168):
        case(mhz=mhz).verify(3)
        case(mhz=mhz, arrival=None, dwt=False).verify(4)
        case(mhz=mhz, arrival=None, systick=False).verify(4)
        for adc in (448, 490, 495, 507):
            full = 3500 * 495**2 // min(495, adc)**2
            case(mhz=mhz, arrival=None, anchor=0, adc=adc).verify(2, full)
    guards = ((0xBC, 3), (0x1D1C0, 2), (0x1D1C0, 0), (0x1D1C1, 1),
              (0x1D1C2, 0), (0x1D1C3, 0x19 - engineering), (0x828, 0),
              (0xAFB, 1), (0xAFB, 2), (0xAFB, 16), (0xB46, 0), (0xB72, 1),
              (0xB79, 1), (0xB1E, 1), (0xAE5, 1), (0xACC, 1), (0xA5, 128))
    for off, value in guards:
        sim = Radio(image, engineering)
        put(sim.cpu, R + off, value)
        sim.receive()
        check(not sim.gate and not sim.loads, ("bypassed RF guard", hex(off)))
    for bit in range(8, 32):
        damaged = (int.from_bytes(START, "little") ^ (1 << bit)).to_bytes(4, "little")
        check(not Radio(image, engineering).receive(damaged).gate, ("bad START", bit))
    check(not Radio(image, engineering).receive(STOP).gate, "stray STOP fired")
    for tick in (0xFFFFFF01, 0xFFFFFFFF, 0, 243):
        put(first.cpu, TICK, tick, 4)
        first.receive()
        check(len(first.gate) == 2, "repeated sequence fired within 500 ms")
    return dict(synthetic=True, native_exti=10, clocks_mhz=[56, 168],
                forced_systick_polls=polls, forced_dwt_polls=polls, guards=len(guards),
                bad_start_bits=24, bad_stop_bits=32, duplicate_across_wrap=4)
