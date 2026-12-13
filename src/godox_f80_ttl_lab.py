"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""

import struct

from pathlib import Path

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE

from unicorn.arm_const import UC_ARM_REG_PRIMASK

from godox_x5n_replay import X, L, R, A, B, END, run, put, check, replay, UC_ARM_REG_PC, UC_ARM_REG_LR

IDR, GATE, CSR = 0x40020410, 0x40020018, 0xE000E010

X_CODE = bytes.fromhex(
    "094b3869184040280cd13069c00509d48022b262054938691840402801d10139f9d1b2617047000040080000881300000000000000000000000000000000000004490978012904d0012802d1714614310847704780200108000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000044800780128abd0002280213046024b18470000802001087b2f0008"
)

L_CODE = bytes.fromhex(
    "0548006810f4004f02d1c8f8189070470ef1940e7047000010040240"
).ljust(64, b"\0") + bytes.fromhex("0449286910f4803f03d1086810f4004ff7d0704710040240")

X_ASM = r"""
.syntax unified
.cpu cortex-m0
.thumb
@ X5 N test code at virtual address X + 0x10000, called at X + 0x0F74.
@ r6=GPIOB r7=GPIOA. Simulated PA6=Q and PA11=X, both active low.
@ Require Q inactive AND X active, then use Q or X release to end sync.
poll_entry:
ldr r3, =0x840
ldr r0, [r7, #16]
ands r0, r3
cmp r0, #64
bne exit
ldr r0, [r6, #16]
lsls r0, #23
bmi exit
movs r2, #128
str r2, [r6, #40]
ldr r1, =5000
poll:
ldr r0, [r7, #16]
ands r0, r3
cmp r0, #64
bne done
subs r1, #1
bne poll
done:
str r2, [r6, #24]
exit:
bx lr
.ltorg
.org 0x40
@ Optional branch-selection experiment only. Never infer a camera model from PB0.
@ X+0x10080 is an emulator-only switch, not an actual firmware setting.
ldr r1, =0x08012080
ldrb r1,[r1]
cmp r1,#1
beq direct
cmp r0,#1
bne direct
mov r1, lr
adds r1,#0x14
bx r1
direct:
bx lr
.ltorg
.org 0xa0
@ Only route an explicitly selected film exposure through the new polling loop.
@ Restores the three displaced instructions when film mode is off.
ldr r0, =0x08012080
ldrb r0, [r0]
cmp r0, #1
beq poll_entry
movs r2, #0
movs r1, #128
mov r0, r6
ldr r3, =0x08002f7b
bx r3
.ltorg
"""

L_ASM = r"""
.syntax unified
.cpu cortex-m4
.thumb
@ Test code at virtual address L + 0x100000. Original registers at 0x13444.
@ Do not start if the sync line was already released during the startup delay.
ldr r0, =0x40020410
ldr r0, [r0]
tst.w r0, #0x8000
bne cancelled
str.w r9, [r8, #24]
bx lr
cancelled:
add.w lr, lr, #0x94
bx lr
.ltorg
.org 0x40
@ Called at 0x134C0. Always preserve the stock SysTick limit.
ldr r1, =0x40020410
poll:
ldr r0, [r5, #16]
tst.w r0, #0x10000
bne done
ldr r0, [r1]
tst.w r0, #0x8000
beq poll
done:
bx lr
.ltorg
"""

FILM_CODE = bytes.fromhex(
    "1948017801292bd118490978022927d11749097821bb1749097811f0030f1fd111f0100f1ed114490978d9b94188c9b140f6ac52914215d82de9f041eff3108772b606460d4c25882180012171700c4b984700207070258087f31088bde8f081084b18477047000000c41008bc000020e30a0020f90a0020ca0a00205c0b00200df201082d6701080000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000348007808b103480047c8f81890704701c4100801c01008000000000000000000000000000000000000000000000000000000000000000000000000000000000448007808b104480047286910f4803ffbd0704701c4100841c01008000000000000000000000000000000000000000000000000000000000000000000000000dff810c09cf800c01cf0ff0f00d162b6bde8f09f01c41008"
)

FILM_ASM = r"""


.syntax unified
.cpu cortex-m4
.thumb
@ Film TTL experiment. Linked for virtual address L+0x100200.
@ An explicit simulation setting arms the legacy mode. It is not auto-detection.
ldr r0, =0x0810c400
ldrb r1, [r0]
cmp r1, #1
bne stock
ldr r1, =0x200000bc
ldrb r1, [r1]
cmp r1, #2
bne stock
ldr r1, =0x20000ae3
ldrb r1, [r1]
cbnz r1, stock
ldr r1, =0x20000af9
ldrb r1, [r1]
tst.w r1, #3
bne stock
@ Keep the experiment to the ordinary single-flash path.
tst.w r1, #0x10
bne exit
ldr r1, =0x20000aca
ldrb r1, [r1]
cbnz r1, exit
ldrh r1, [r0, #2]
cbz r1, exit
movw r2, #3500
cmp r1, r2
bhi exit
push.w {r4-r8, lr}
mrs r7, primask
cpsid i
mov r6, r0
ldr r4, =0x20000b5c
ldrh r5, [r4]
strh r1, [r4]
movs r1, #1
strb r1, [r6, #1]
ldr r3, =0x0801f20d
blx r3
movs r0, #0
strb r0, [r6, #1]
strh r5, [r4]
msr primask, r7
pop.w {r4-r8, pc}
stock:
ldr r3, =0x0801672d
bx r3
exit:
bx lr
.ltorg
.org 0x100
@ Original PA0 gate start replaced by a conditional check.
ldr r0, =0x0810c401
ldrb r0, [r0]
cbz r0, ordinary_start
ldr r0, =0x0810c001
bx r0
ordinary_start:
str.w r9, [r8, #24]
bx lr
.ltorg
.org 0x140
@ Original wait remains in force except for a film TTL exposure.
ldr r0, =0x0810c401
ldrb r0, [r0]
cbz r0, ordinary_wait
ldr r0, =0x0810c041
bx r0
ordinary_wait:
ldr r0, [r5, #16]
tst.w r0, #0x10000
beq ordinary_wait
bx lr
.ltorg
.org 0x180
@ Hold the interrupt mask until the film wrapper restores its temporary state.
ldr r12, =0x0810c401
ldrb.w r12, [r12]
tst.w r12, #0xff
bne return_to_caller
cpsie i
return_to_caller:
pop.w {r4-r12, pc}
.ltorg
"""

FILM_ROUTER = L + 0x100200

FILM_SETTINGS = L + 0x100400

def check_asm(folder):
    from godox_f80_native_menu import MENU_ASM, MENU_CODE
    from godox_f80_status_link import LAMP_ASM, LAMP_CODE, SHOE_ASM, SHOE_CODE
    from subprocess import run as command
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        for asm, code in [
            (X_ASM, X_CODE),
            (L_ASM, L_CODE),
            (FILM_ASM, FILM_CODE),
            (MENU_ASM, MENU_CODE),
            (LAMP_ASM, LAMP_CODE),
            (SHOE_ASM, SHOE_CODE),
        ]:
            obj, out = Path(d) / "entry.o", Path(d) / "entry.text"
            command(
                [
                    folder / "llvm-mc",
                    "-triple",
                    "thumb-none-eabi",
                    "-filetype=obj",
                    "-o",
                    obj,
                ],
                input=asm.encode(),
                check=True,
            )
            command(
                [folder / "llvm-objcopy", "-O", "binary", "-j", ".text", obj, out],
                check=True,
            )
            check(out.read_bytes() == code, "assembly mismatch")
    print("PASS: all six exposure, menu and status-link Thumb blocks match LLVM output")

def call(cpu, addr, target, original, tail=b""):
    # Forward Thumb BL within 4 MiB, S=I1=I2=0. Verify before changing emulated memory.
    before = bytes.fromhex(original)
    delta = target - addr - 4
    check(0 <= delta < 0x400000 and not delta % 2, "branch range")
    ins = (
        struct.pack("<HH", 0xF000 | delta >> 12, 0xF800 | ((delta >> 1) & 2047)) + tail
    )
    check(
        len(ins) == len(before) and cpu.mem_read(addr, len(ins)) == before,
        "unexpected stock code",
    )
    cpu.mem_write(addr, ins)
    cpu.ctl_remove_cache(addr, addr + len(ins))

def extensions(u, v, which):
    if which in ("both", "shoe", "unguarded"):
        dest = X + 0x10000
        u.mem_map(dest, 4096)
        u.mem_write(dest, X_CODE)
        call(
            u, X + 0xF74, dest, "002280213046", bytes.fromhex("09e0")
        )  # return to 0xF8E
    if which in ("both", "body", "unguarded"):
        dest = L + 0x100000
        v.mem_map(dest, 4096)
        v.mem_write(dest, L_CODE)
        if which != "unguarded":
            call(v, L + 0x13444, dest, "c8f81890")
        call(v, L + 0x134C0, dest + 64, "286910f4803ffbd0", bytes.fromhex("00bf00bf"))

def install_film_shoe(u, *, enabled=True):
    dest = X + 0x10000
    u.mem_map(dest, 4096)
    u.mem_write(dest, X_CODE)
    put(u, dest + 0x80, int(enabled))
    call(u, X + 0xF74, dest + 0xA0, "002280213046", bytes.fromhex("09e0"))
    call(u, X + 0xF2C, dest + 0x40, "012809d0")

def install_film_lamp(v, limit, *, enabled=True):
    # The setting and ceiling live only in emulated memory.
    dest = L + 0x100000
    v.mem_map(dest, 4096)
    v.mem_write(dest, L_CODE)
    v.mem_write(FILM_ROUTER, FILM_CODE)
    put(v, FILM_SETTINGS, int(enabled))
    put(v, FILM_SETTINGS + 2, limit, 2)
    call(v, L + 0xC330, FILM_ROUTER, "fef7fcf9")
    call(v, L + 0x13444, FILM_ROUTER + 0x100, "c8f81890")
    call(
        v,
        L + 0x134C0,
        FILM_ROUTER + 0x140,
        "286910f4803ffbd0",
        bytes.fromhex("00bf00bf"),
    )

    call(v, L + 0x134EC, FILM_ROUTER + 0x180, "62b6bde8f09f", bytes.fromhex("00bf"))

def word(cpu, a, n=2):
    return int.from_bytes(cpu.mem_read(a, n), "little")

def sample_connection(u, level):
    put(u, B + 16, int(level), 4)
    run(u, X + 0x428C)
    return word(u, R + 0x137, 1)

def reset_spi_fixture(u):
    # Let 0x4E48 run the original SPI teardown and set GPIO modes itself.
    u.mem_map(0xE000E000, 4096)
    put(u, R + 0x1C4, 0)

def direct_route(u):
    reset_spi_fixture(u)
    # Start one observation before the transition. Also exercise the full
    # transition independently in routing_test, without preloading the count.
    put(u, R + 0x1C8, 499, 2)
    check(sample_connection(u, 0) == 0, "expected PB0 low timeout")
    check(sample_connection(u, 0) == 0, "unstable direct branch")
    check(word(u, A, 4) >> 10 & 0x3F == 0x11, "PA5/PA7 output, PA6 input")
    check(word(u, A, 4) >> 12 & 3 == 0 and not word(u, 0x40010400, 4) & 64, "PA6 input")

def sync_edge(u, link, q, x_end, connected, x, *, setup=True, sample_pc=X + 0x10016):
    # Step 0 is the pre-sync check, positive steps are actual X5 polling iterations.
    count = 0
    edges = []

    def sample(cpu, access, addr, size, value, ctx):
        nonlocal count
        pc = cpu.reg_read(UC_ARM_REG_PC)
        if pc == sample_pc:
            count += 1
        level = 0 if q is not None and q <= count else 64
        if not x or (x_end is not None and x_end <= count):
            level |= 0x800
        put(cpu, A + 16, level, 4)

    def edge(cpu, access, addr, size, value, ctx):
        if value & 128 and addr in (B + 24, B + 40):
            edges.append((int(addr == B + 24), count))

    if setup:
        direct_route(u)
    put(u, B + 16, word(u, B + 16, 4) & 1 | (0 if connected else 256), 4)
    put(u, 0x40010414, 2048, 4)
    u.hook_add(UC_HOOK_MEM_READ, sample, begin=A + 16, end=A + 16)
    u.hook_add(UC_HOOK_MEM_WRITE, edge, begin=B + 24, end=B + 40)
    run(u, X + 0xF10)
    check([e[0] for e in edges] == link.pb7, "PB7 observation mismatch")
    check(link.pb7 in ([], [0, 1]), "invalid X waveform")
    return edges

def lamp(
    v,
    release,
    *,
    high=False,
    lag=0,
    stride=1,
    early=False,
    feedback=None,
    expected_limit=None,
):
    # Model a bounded virtual SysTick. Each CTRL poll advances one model sample.
    # No cycle equivalence across CPUs, no assumption of a physical microsecond.
    writes, loads, reads = [], [], []
    ticks = 0
    budget = word(v, R + 0xB5C) if expected_limit is None else expected_limit
    scale = 56 if word(v, R + 0xBB, 1) == 1 else 168
    check(0 < budget <= 5500, "duration outside model")

    def gpio(cpu, access, addr, size, val, ctx):
        # Use the first two PB15 reads as startup checks in the primary route.
        # A separate check before PA0 catches release during startup.
        phase = (ticks * stride + lag) if writes else (lag if len(reads) >= 2 else 0)
        reads.append(phase)
        released = (
            high
            or (early and bool(writes))
            or (release is not None and phase >= release)
            or (feedback and feedback.released)
        )
        put(cpu, IDR, 0x8000 if released else 0, 4)

    def counter(cpu, access, addr, size, val, ctx):
        nonlocal ticks
        if feedback:
            feedback.expose(bool(writes and writes[-1][0] == 1))
        ticks += 1
        check(ticks <= budget + 1, "counter overrun")
        check(len(loads) == 1 and loads[0] > 0, "missing SysTick load")
        put(cpu, CSR, 5 | (65536 if ticks * scale >= loads[0] else 0), 4)

    def capture(cpu, access, addr, size, val, ctx):
        if addr == CSR + 4:
            loads.append(val)
        if addr == GATE:
            writes.append(
                (
                    val,
                    ticks,
                    cpu.reg_read(UC_ARM_REG_PC) - L,
                    cpu.reg_read(UC_ARM_REG_PRIMASK),
                )
            )
            if early and val == 1:
                put(cpu, IDR, 0x8000, 4)

    put(v, IDR, 0x8000 if high else 0, 4)
    put(v, 0x40013C14, 0x8000, 4)
    v.hook_add(UC_HOOK_MEM_READ, gpio, begin=IDR, end=IDR)
    v.hook_add(UC_HOOK_MEM_READ, counter, begin=CSR, end=CSR)
    for addr in (GATE, CSR + 4):
        v.hook_add(UC_HOOK_MEM_WRITE, capture, begin=addr, end=addr)
    v.reg_write(UC_ARM_REG_LR, END | 1)
    v.emu_start((L + 0xA86C) | 1, END, count=1300000)
    check(
        v.reg_read(UC_ARM_REG_PC) == END and v.reg_read(UC_ARM_REG_PRIMASK) == 0,
        "body ISR exit",
    )
    if writes:
        check(
            [a[0] for a in writes] == [1, 65536] and all(a[3] for a in writes),
            "unexpected gate shape",
        )
        check(
            loads == [budget * (56 if word(v, R + 0xBB, 1) == 1 else 168)],
            "stock timer changed",
        )
        check(0 < ticks <= budget, "gate outside original bound")
    else:
        check(not loads and not ticks, "timer started without pulse")
    return dict(ticks=ticks, gate=writes, timer=loads, samples=len(reads))

def shot(
    raw,
    main,
    q=None,
    *,
    which="both",
    power=20,
    voltage=495,
    clk=0,
    x=True,
    x_end=None,
    connected=True,
    high=False,
    lag=0,
    stride=1,
    broken=False,
    routing=(1, 0),
):
    check(
        0 <= power <= 80 and 0 < voltage <= 1023 and stride > 0 and lag >= 0,
        "invalid fixture",
    )
    u, c = replay(raw, main, b"")  # only BA/BB identification, no D3 or D4
    check([p[0][0] for p in c.transactions] == [0xBA, 0xBB], "unexpected setup")
    v = c.lamp
    extensions(u, v, which)
    put(v, R + 0x9F2, routing[0])
    put(v, R + 0xA23, routing[1])
    for a, n in [(0xA4, 12), (0xAF9, 1), (0xB05, power), (0xBB, clk)]:
        put(v, R + a, n)
    prepare(v, voltage)
    ceiling = word(v, R + 0xB5C)
    edges = sync_edge(u, c, q, x_end, connected, x)
    result = dict(
        ceiling=ceiling,
        ready=word(v, R + 0xB44, 1),
        edges=edges,
        ticks=0,
        gate=[],
        timer=[],
        samples=0,
    )
    if edges:
        # Stock X5 busy-wait is not a Q sampler. Treat its sync as held for this window.
        release = (
            edges[-1][1]
            if which in ("shoe", "both", "unguarded") and not broken
            else None
        )
        result.update(lamp(v, release, high=high, lag=lag, stride=stride))
    return result

def prepare(v, voltage):
    v.mem_map(0xE000E000, 4096)
    for entry in (0x13668, 0x13530, 0x13B00):
        run(v, L + entry)
    run(v, L + 0x49B06, L + 0x49B12)
    check(
        word(v, 0x40020000, 4) & 3 == 1
        and word(v, 0x40013814, 4) >> 12 == 1
        and word(v, 0x40013C0C, 4) & 0x8000
        and not word(v, 0x40013C08, 4) & 0x8000
        and word(v, 0x40013C00, 4) & 0x8000,
        "GPIO and EXTI setup",
    )
    put(v, IDR, 0x8000, 4)
    for i in range(4):
        put(v, R + 0x14D4 + 24 * i, voltage * 4, 4)  # synthesized 12-bit ADC samples
    run(v, L + 0x30BE8)
    check(word(v, R + 0xB42) == voltage, "ADC fixture mismatch")

class Meter:
    """Integrate a synthetic scene only while the lamp CPU actually drives PA0.
    One X5 polling iteration per lamp sample is a scenario, not a clock model.
    """

    def __init__(self, u, c, gain, threshold, latency):
        self.u, self.c = u, c
        self.gain, self.threshold, self.latency = gain, threshold, latency
        self.energy = self.samples = 0
        self.crossing = None
        self.loop = X + 0x10016
        self.released = False
        direct_route(u)
        put(u, A + 16, 64, 4)
        put(u, 0x40010414, 2048, 4)
        run(u, X + 0xF10, self.loop)
        check(c.pb7 == [0], "X5 did not initiate exposure")

    def expose(self, on):
        check(on and not self.released, "invalid exposure sequence")
        self.samples += 1
        self.energy += self.gain
        if self.energy >= self.threshold and self.crossing is None:
            self.crossing = self.samples
        if self.crossing is not None and self.samples >= self.crossing + self.latency:
            put(self.u, A + 16, 0, 4)
        # One unrolled X5 polling pass, exactly six Thumb instructions while waiting.
        self.u.emu_start(self.loop | 1, END, count=6)
        pc = self.u.reg_read(UC_ARM_REG_PC)
        if pc != self.loop:
            self.u.emu_start(pc | 1, END, count=1000)
            check(
                self.u.reg_read(UC_ARM_REG_PC) == END and self.c.pb7 == [0, 1],
                "X5 release failed",
            )
            self.released = True

    def finish(self):
        if not self.released:
            put(self.u, A + 16, 0x840, 4)  # X released after time limit
            self.u.emu_start(self.loop | 1, END, count=1000)
            check(
                self.u.reg_read(UC_ARM_REG_PC) == END and self.c.pb7 == [0, 1],
                "X5 did not finish",
            )

def scene(raw, main, aperture_sq, reflectance, latency=0, power=10, *, film=False):
    u, c = replay(raw, main, b"")
    v = c.lamp
    if film:
        install_film_shoe(u)
        install_film_lamp(v, 365)
    else:
        extensions(u, v, "both")
    for a, n in [(0xA4, 12), (0xAF9, 0 if film else 1), (0xB05, power)]:
        put(v, R + a, n)
    prepare(v, 495)
    if film:
        check(
            word(v, R + 0xB5C) == 0,
            "TTL pre-test unexpectedly received a power setting",
        )
    # Arbitrary units. Multiplying the target by aperture area denominator avoids floats.
    meter = Meter(u, c, reflectance, 4 * aperture_sq, latency)
    out = lamp(v, None, feedback=meter, expected_limit=365 if film else None)
    if film:
        check(
            word(v, FILM_SETTINGS + 1, 1) == 0 and word(v, R + 0xB5C) == 0,
            "film state leaked",
        )
        check(out["gate"][-1][2] == 0x134C8, "TTL did not use STOP-aware flash")
    meter.finish()
    check(meter.samples == out["ticks"] and meter.samples > 0, "missing body pulse")
    return (
        meter.crossing,
        out["ticks"],
        meter.energy / meter.threshold,
        out["timer"][0] // 168,
    )

def digital(
    raw, main, p, voltage=495, *, film_installed=False, initialize_lamp=False,
    trace=False,
):
    u, c = replay(raw, main, b"", initialize_lamp=initialize_lamp)
    v = c.lamp
    v.mem_map(0xE0001000, 4096)  # DWT cycle counter used by on-image diagnostics.
    if film_installed:
        install_film_shoe(u, enabled=False)
        install_film_lamp(v, 365, enabled=False)
    put(v, R + 0x9F2, 0)
    for byte in (0xD3, 0, p, 0):
        put(u, 0x4001300C, byte, 4)
        run(u, X + 0x403C)
    check(c.ack == [0xB6] and word(v, R + 0xAE3, 1) == 1, "Nikon B6 missing")
    if film_installed:
        put(u, A + 16, 0, 4)
        put(u, 0x40010414, 2048, 4)
        run(u, X + 0xF10)
        check(c.pb7 == [0], "disabled film code altered i-TTL X sync")
        put(u, A + 16, 2048, 4)
        run(u, X + 0x577E, X + 0x5798)
        check(c.pb7 == [0, 1], "disabled film code altered i-TTL X release")
    put(v, R + 0xA4, 12)
    prepare(v, voltage)
    idx = word(v, R + 0xB88, 1)
    n = word(v, R + 0xB5C)
    out = lamp(v, None, early=True)
    check(
        out["samples"] == 2 + int(trace)
        and out["ticks"] == n
        and out["gate"][-1][2] == 0x39C6,
        "digital baseline diverged",
    )
    return idx, n

def check_menu_glyphs(v):
    from godox_f80_native_menu import TITLE, TITLE_FONT
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1

    context = v.context_save()
    try:
        get_bitmap = word(v, TITLE_FONT + 4, 4)
        for char in set(TITLE.decode("ascii").replace(" ", "")):
            v.reg_write(UC_ARM_REG_R0, TITLE_FONT)
            v.reg_write(UC_ARM_REG_R1, ord(char))
            address = run(v, get_bitmap & ~1)
            check(L < address < L + 0xA0000, f"missing native glyph for {char!r}")
    finally:
        v.context_restore(context)
