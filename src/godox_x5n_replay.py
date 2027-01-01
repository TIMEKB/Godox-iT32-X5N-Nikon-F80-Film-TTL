"""Shared V1.18 helper for FTTL F1.0. Historical entry points omitted."""


from struct import unpack_from

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_READ, UC_HOOK_CODE

from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1

from godox_x5n_inspect import SHOE_OFFSET, SIZE

X, L, R, A, B = 0x08002000, 0x0800c000, 0x20000000, 0x48000000, 0x48000400

END = 0x08110000

def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)

def put(cpu, addr, n, size=1):
    cpu.mem_write(addr, int(n).to_bytes(size, "little"))

def board(base, image):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.mem_map(base, (len(image)+4095) & ~4095)
    cpu.mem_write(base, image)
    cpu.mem_map(R, 0x20000)
    cpu.mem_map(0x40000000, 0x30000)
    cpu.mem_map(A, 0x1000)
    cpu.reg_write(UC_ARM_REG_SP, int.from_bytes(image[:4], 'little'))
    return cpu

def run(cpu, start, end=END, *, count=400000):
    cpu.reg_write(UC_ARM_REG_LR, END | 1)
    cpu.emu_start(start | 1, end, count=count)
    check(cpu.reg_read(UC_ARM_REG_PC) == end, f"unexpected stop from {start:#x}")
    return cpu.reg_read(UC_ARM_REG_R0)

def shoe(image):
    cpu = board(X, image)
    # Execute the original scatter loader, stopping before C library initialization.
    run(cpu, X+0xb4, X+0x11c)
    return cpu

def table(cpu):
    return [bytes(cpu.mem_read(R+0x247+6*i, 6)) for i in range(22)]

class Link:
    """Connect GPIO register writes to a second MCU, at byte boundaries only."""
    def __init__(self, cpu, main, flip=False, *, initialize_lamp=False, round_body=False):
        self.lamp = board(L, main)
        if initialize_lamp:
            self.lamp.mem_map(0x10000000, 0x10000)  # CCM cleared by the scatter loader
            run(self.lamp, L+0x188, L+0x262)
        spi,handle,self.receiver = ((0x40013000,0x167c,L+0x1c970) if round_body else
                                    (0x40003800,0x1638,L+0x1c9b8))
        put(self.lamp, R+handle, spi, 4)
        put(self.lamp, spi+8, 2, 4)  # SPI transmit buffer ready
        put(self.lamp, R+0x9ec+6, 1)       # avoid unrelated wake-up path
        put(self.lamp, R+0x9ec+0x17, 1)  # allow BA to choose the brand
        self.transactions = []
        self.frame = bytearray()
        self.ack = []
        self.edges = []
        self.pb7 = []
        self.flag = self.shift = self.bit = self.rx = self.dat = 0
        self.flip_bit = lambda frame: flip and len(frame) == 9
        self.lamp.hook_add(UC_HOOK_MEM_WRITE, self.reply, begin=spi+12, end=spi+12)
        cpu.hook_add(UC_HOOK_MEM_WRITE, self.write, begin=A, end=B+0x28)
        cpu.hook_add(UC_HOOK_MEM_READ, self.read, begin=B+0x10, end=B+0x10)

    def reply(self, cpu, access, addr, size, val, ctx):
        self.ack.append(val & 255)

    def write(self, cpu, access, addr, size, val, ctx):
        if addr in (A+0x18, A+0x28) and val & 0x8000:
            self.flag = (addr == A+0x28)
            self.edges.append(int(not self.flag))
            if self.flag:
                self.frame = bytearray()
                self.rx = self.shift = self.bit = 0
                self.ack.clear()
            elif self.bit:
                self.transactions.append((bytes(self.frame), tuple(self.ack), self.rx))
                self.bit = 0
        if addr not in (B+0x18, B+0x28):
            return
        high = int(addr == B+0x18)
        if val & 128:
            self.pb7.append(high)
        if val & 32:
            self.dat = high
        if not (self.flag and high and val & 8):
            return
        if (int.from_bytes(cpu.mem_read(B, 4), 'little') >> 10) & 3 != 1:
            return
        self.shift = ((self.shift << 1) | self.dat) & 255
        self.bit += 1
        if self.bit % 8 == 0:
            self.frame.append(self.shift)
            byte = self.shift ^ int(self.flip_bit(self.frame))
            self.lamp.reg_write(UC_ARM_REG_R0, byte)
            run(self.lamp, self.receiver)

    def read(self, cpu, access, addr, size, val, ctx):
        if self.flag:
            # Deliver each byte written to the lamp SPI in order. A transaction
            # with no reply reads back the pull-up level for one byte.
            reply = self.ack or [255]
            index, shift = divmod(self.rx, 8)
            check(index < len(reply), "extra response bit")
            bit = (reply[index] >> (7-shift)) & 1
            put(cpu, addr, 1 | (bit << 5), 4)
            self.rx += 1

def replay(raw, main, data, flip=False, *, initialize_lamp=False, round_body=False):
    u = shoe(raw)
    link = Link(u, main, flip, initialize_lamp=initialize_lamp, round_body=round_body)
    put(u, B+0x10, 1, 4)  # PB0 ready
    put(u, R+0x143, 1)
    put(u, R+0x137, 1)
    put(u, R+0x1af, 0x10)  # parser waiting for opcode
    put(u, R+0x1c4, 1)     # SPI reconfiguration already complete
    u.mem_write(R+0x16a, b'0'*5)  # same as initialization at 0x5682
    put(u, R+0x4b4, 0x40013000, 4)
    put(u, 0x40013008, 1, 4)
    run(u, X+0x3aaa, X+0x3aba)  # BA 20 then BB 04
    check(link.lamp.mem_read(R+0xbc, 1)[0] == 2, "BA did not select brand 2")
    for byte in data:
        put(u, 0x4001300c, byte, 4)
        run(u, X+0x403c)
    return u, link

def sync(u, link, branch, high=False, release=False):
    """Inject EXTI11, then run just the PA11 sample block of TIM14 twice."""
    put(u, R+0x137, branch)
    put(u, 0x40010414, 1 << 11, 4)
    put(u, A+0x10, int(high) << 11, 4)
    waits = []
    def delay(cpu, pc, size, ctx):
        waits.append(cpu.reg_read(UC_ARM_REG_R0))
        if release:
            put(cpu, A+0x10, 1 << 11, 4)
    for pc in (0xc06, 0xf80):
        u.hook_add(UC_HOOK_CODE, delay, begin=X+pc, end=X+pc)
    run(u, X+0xf10)
    irq = tuple(link.pb7)
    polls = []
    for level in (0, 1):
        put(u, A+0x10, level << 11, 4)
        n = len(link.pb7)
        run(u, X+0x577e, X+0x5798)
        polls.append(tuple(link.pb7[n:]))
    return irq, waits, polls

def replay_shoe_update(main, receiver_request):
    """Capture the lamp's Nikon updater messages with a simulated X5 bootloader."""
    cpu = board(L, main)
    send = 0x08029F38
    # Replace delays, UI and the physical transport in this virtual CPU only.
    for address in (0x08036BB8, 0x08036C28, 0x0803EC74, 0x0805348C, 0x08061AB4):
        cpu.mem_write(address, bytes.fromhex("7047"))  # bx lr
    cpu.mem_write(send, bytes.fromhex("00207047"))  # return 0 (sent)
    put(cpu, R + 0xBC, 2)                  # Nikon accessory
    put(cpu, R + 0xA4C, 1)                 # accessory ready
    put(cpu, R + 0xA53, receiver_request is not None)
    put(cpu, R + 0xB6C, 0x7B)               # valid lamp boot marker
    put(cpu, R + 0x160C, 0x40003000, 4)     # watchdog register pointer
    packets = []

    def capture(c, address, size, context):
        start = c.reg_read(UC_ARM_REG_R0)
        length = c.reg_read(UC_ARM_REG_R1)
        packet = bytes(c.mem_read(start, length))
        packets.append(packet)
        if packet[0] == 0xC8:
            put(c, R + 0xA4E, bool(receiver_request))  # C9 asks for or declines payload
        if packet[0] in (0xC8, 0xC1):
            put(c, R + 0xA4F, 0)                # C9 or C2 reply completes the wait
        if packet[0] == 0xC5:
            put(c, R + 0xA4D, 1)                # C7 exit acknowledgement

    cpu.hook_add(UC_HOOK_CODE, capture, begin=send, end=send)
    run(cpu, L + 0x32714, count=5000000)
    return packets

def verify_shoe_update(main):
    raw = main[SHOE_OFFSET:SHOE_OFFSET + SIZE]
    offer = b"\xC8" + sum(raw).to_bytes(4, "little") + SIZE.to_bytes(2, "little")
    check(replay_shoe_update(main, None) == [], "unexpected offer without a request")
    check(replay_shoe_update(main, False) == [offer, b"\xC5\x01"],
          "Nikon bootloader declined but sender did not exit")

    packets = replay_shoe_update(main, True)
    segment_count, block_count = SIZE // 64, SIZE // 1024
    sequence = [0xC8] + ([0xC0] * 16 + [0xC1]) * block_count + [0xC3, 0xC5]
    check([packet[0] for packet in packets] == sequence, "wrong update command sequence")
    check(packets[0] == offer and packets[-2:] == [b"\xC3\x01", b"\xC5\x01"],
          "wrong update offer or completion frame")
    segments = [packet for packet in packets if packet[0] == 0xC0]
    blocks = [packet for packet in packets if packet[0] == 0xC1]
    for index, segment in enumerate(segments):
        check(len(segment) == 70 and unpack_from("<HB", segment, 1) == (index, 64)
              and unpack_from("<H", segment, 68)[0] == 1 + sum(segment[:68]),
              f"wrong segment header or checksum at {index}")
    check(b"".join(segment[4:68] for segment in segments) == raw, "wrong X5 N payload")
    for index, block in enumerate(blocks):
        start = index * 1024
        check(block[1:] == sum(raw[start:start + 1024]).to_bytes(4, "little"),
              f"wrong block checksum at {index}")
    print(f"PASS: {offer.hex(' ')}; {segment_count} segments and {block_count} block checksums")
    print("The receiver replies are simulated. No device I/O or installation verification.")
