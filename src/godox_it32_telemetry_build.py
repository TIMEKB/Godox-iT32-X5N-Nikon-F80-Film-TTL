"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""
import json

from contextvars import ContextVar

from pathlib import Path

from struct import pack

from tempfile import TemporaryDirectory

from godox_it32_llvm import compile_hal

from godox_it32_body_build import (
    FILM_ACTIVE, Q_PROBE_REPAIR_REVISION, Q_PROBE_REVISION, SCATTER_TABLE, branch, replace_at,
)

from godox_it32_shoe_build import (
    TRACE_CONTACT_REVISION, TRACE_LONG_STOP_REVISION, TRACE_SPLIT_FTTL_REVISION, TRACE_WAKE_REVISION,
    FTTL_CAMERA_DETECT_REVISION, FTTL_SPLIT_MODE_REVISION, WIRELESS_FTTL_REVISION,
)

from godox_x5n_replay import L

HERE = Path(__file__).resolve().parent

START = 0x91200

END = 0xA0000

USB_VECTOR = 0x14C

USB_IRQ_ENTRY = START + 20

TRACE_SPI_ENTRY = START + 32

TRACE_EXTI_ENTRY = START + 36

TRACE_COMMIT_ENTRY = START + 40

X5_BOOT_ENTRY = START + 44

X5_GATE_ENTRY = START + 48

X5_SEND_ENTRY = START + 52

UPGRADE_ACK_ENTRY = START + 56

DOCK_WARM_PULSE_ENTRY = START + 60

BOOT_RX_FAST_POST = START + 64

BOOT_RX_FAST_BAD_SUM = START + 68

RUNTIME_X5_SLEEP_D1 = START + 72

WAKE_RESUME_ENTRY = START + 72

CLEAN_RUNTIME = ContextVar("it32_clean_runtime", default=None)

ASSEMBLY = """
.syntax unified
.cpu cortex-m4
.thumb
.pushsection .text.entry,"ax",%progbits
.balign 4
b.w meter_task
b.w legacy_start
b.w legacy_end
b.w single_start
b.w single_end
b.w it32_film_usb_irq
b.w adc_start
b.w adc_done

.thumb_func
meter_task:
    push {r4, lr}
    ldr r4, =0x08031815
    blx r4
    push {r0-r3, r12, lr}
    bl it32_film_meter_tick
    bl it32_film_usb_tick
    pop {r0-r3, r12, lr}
    pop {r4, pc}

.thumb_func
legacy_start:
    push {r4, lr}
    ldr r4, =0x08036c29
    blx r4
    push {r0-r3, r12, lr}
    movs r0, #0
    bl it32_film_meter_start
    pop {r0-r3, r12, lr}
    pop {r4, pc}

.thumb_func
legacy_end:
    mov.w r0, #0x10000
    str r0, [r2, #24]
    push {r0-r3, r12, lr}
    movs r0, #0
    bl it32_film_meter_stop
    pop {r0-r3, r12, pc}

.thumb_func
single_start:
    push {r0-r3, r12, lr}
    ldr r0, =FILM_ACTIVE
    ldrb r0, [r0]
    cbz r0, ordinary
    ldr r1, =0x40020410
    ldr r1, [r1]
    tst r1, #0x8000
    bne cancel
    movs r0, #1
    bl it32_film_meter_start
    ldr r1, =0x40020410
    ldr r1, [r1]
    tst r1, #0x8000
    beq enable_gate
    bl it32_film_meter_cancel
cancel:
    pop {r0-r3, r12, lr}
    add.w lr, lr, #0x94
    bx lr
ordinary:
    movs r0, #2
    bl it32_film_meter_start
enable_gate:
    str.w r9, [r8, #24]
    pop {r0-r3, r12, pc}

.thumb_func
single_end:
    str.w r10, [r8, #24]
    push {r0-r3, r12, lr}
    ldr r1, =FILM_ACTIVE
    ldrb r1, [r1]
    cbz r1, ordinary_end
    tst r0, #0x10000
    ite eq
    moveq r0, #1
    movne r0, #2
    b report_end
ordinary_end:
    movs r0, #0
report_end:
    bl it32_film_meter_stop
    pop {r0-r3, r12, pc}

.thumb_func
adc_start:
    push {r4, lr}
    movs r4, #0
    ldr r12, =0x200014cc
    cmp r2, r12
    bne native_start
    cmp r3, #24
    it eq
    moveq r4, #1
native_start:
    ldr r12, =0x08019b3d
    blx r12
    cbnz r0, dma_return
    cbz r4, dma_return
    push {r0-r3}
    bl it32_film_meter_adc_batch_begin
    pop {r0-r3}
dma_return:
    pop {r4, pc}

.thumb_func
adc_done:
    push {r0-r3, r12, lr}
    bl it32_film_meter_tick
    pop {r0-r3, r12, lr}
    push {r4, lr}
    mov r2, r0
    ldr r12, =0x0800c7ef
    bx r12
.ltorg
.popsection
"""

TRACE_ASSEMBLY = """
.thumb_func
trace_spi:
    push {r0-r3, r12, lr}
    bl it32_film_trace_rx
    cmp r0, #0
    pop {r0-r3, r12, lr}
    bne handled
    push.w {r3-r11, lr}
    ldr r12, =0x080289bd
    bx r12
handled:
    bx lr

.thumb_func
trace_sync_irq:
    push {r0-r3, r12, lr}
    bl it32_film_trace_sync_irq
    pop {r0-r3, r12, lr}
    push.w {r4-r8, lr}
    ldr r12, =0x08016871
    bx r12

.thumb_func
trace_commit:
    push {r0-r3, r12, lr}
    bl it32_film_trace_commit
    pop {r0-r3, r12, lr}
    ldrb r1, [r4]
    cmp r1, #0xe0
    bx lr
"""

X5_BOOT_ASSEMBLY = """
.thumb_func
trace_boot_entry:
    mov r0, r1
    b.w it32_film_x5_boot_entry
"""

UPGRADE_TRACE_ASSEMBLY = """
.thumb_func
trace_upgrade_ack:
    push {r0-r5, r12, lr}
    mrs r4, apsr
    ldr r12, =0x0805f4b9
    blx r12
    mov r0, r1
    bl it32_film_trace_upgrade_ack
    msr apsr_nzcvq, r4
    pop {r0-r5, r12, pc}
"""

DOCK_TRACE_ASSEMBLY = """
.thumb_func
trace_warm_pulse:
    push {r0-r5, r12, lr}
    mrs r4, apsr
    bl it32_film_trace_warm_pulse
    msr apsr_nzcvq, r4
    pop {r0-r5, r12, lr}
    ldr pc, =0x0803e6b1
"""

BOOT_RX_FAST_ASSEMBLY = """
.thumb_func
trace_spi_fast:
    ldr r12, =0x20000a05
    ldrb.w r1, [r12]
    cbz r1, trace_fast_idle
    ldr r12, =0x20001420
    ldrb.w r1, [r12]
    cmp r1, #0xe8
    beq.w trace_spi
trace_fast_native:
    push.w {r3-r11, lr}
    ldr pc, =0x080289bd

trace_fast_idle:
    cmp r0, #0xe8
    beq.w trace_spi
    cmp r0, #0xd0
    beq.w trace_spi
    ldr r12, =0x2001fdc0
    ldr.w r1, [r12]
    adds r1, #1
    str.w r1, [r12]
    strb.w r0, [r12, #48]
    sub.w r1, r0, #0xb6
    cmp r1, #(0xc9 - 0xb6)
    bhi trace_fast_native
    adr r12, trace_fast_count_offsets
    ldrb.w r1, [r12, r1]
    cmp r1, #0
    beq trace_fast_native
    ldr r12, =0x2001fdc0
    ldr.w r2, [r12, r1]
    adds r2, #1
    str.w r2, [r12, r1]
    cmp r0, #0xbb
    bne trace_fast_native
    ldr r12, =0x20000a07
    ldrb.w r1, [r12]
    cmp r1, #0
    beq trace_fast_native
    ldr r12, =0x2001fe2c
    ldrh.w r1, [r12]
    adds r1, #1
    strh.w r1, [r12]
    b trace_fast_native

.balign 4
trace_fast_count_offsets:
    .byte 20, 0, 0, 0, 12, 16, 0, 0, 0, 0
    .byte 0, 0, 44, 0, 32, 0, 0, 36, 0, 40

.thumb_func
trace_fast_bad_sum:
    ldrb r0, [r4]
    cmp r0, #0xbb
    bne 1f
    ldr r12, =0x2001fe2c
    ldrh.w r0, [r12, #2]
    adds r0, #1
    strh.w r0, [r12, #2]
1:
    ldr pc, =0x08029e63

.thumb_func
trace_fast_post:
    ldrb r0, [r4]
    cmp r0, #0xba
    beq 1f
    cmp r0, #0xbb
    beq 1f
    cmp r0, #0xc4
    beq 1f
    cmp r0, #0xc7
    beq 1f
    cmp r0, #0xe8
    bne 2f
1:
    push {r0-r3, r12, lr}
    mov r0, r10
    bl it32_film_trace_after_reply
    pop {r0-r3, r12, lr}
2:
    mov.w r10, #0
    ldrb r0, [r4]
    and.w r1, r0, #0xf0
    ldr pc, =0x08028daf
"""

def idle_rx_assembly(source):
    # D0 is a one-byte request. At index zero an E8 cannot be pending, so
    # enter the native handler after the same diagnostic counters, without
    # the C interrupt prologue/timeout check. Keep all in-frame D0 bytes in
    # the original parser. The post-ACK hook never changes AE3 or other guards.
    old = "    cmp r0, #0xd0\n    beq.w trace_spi\n"
    if source.count(old) != 1 or source.count("trace_fast_post:\n    ldrb r0, [r4]") != 1:
        raise ValueError("unexpected idle receiver assembly")
    source = source.replace(old, """    cmp r0, #0xd0
    bne trace_other_idle
    ldr r1, =0x2001fdc0
    ldr r2, [r1]
    adds r2, #1
    str r2, [r1]
    strb r0, [r1, #48]
    ldr r2, [r1, #4]
    adds r2, #1
    str r2, [r1, #4]
    ldr r2, =0x200000bc
    ldrb r2, [r2]
    cmp r2, #2
    bne trace_fast_native
    ldr r2, =0x2001d182
    ldrb r2, [r2]
    cmp r2, #1
    bne trace_fast_native
    ldr r2, [r1, #8]
    adds r2, #1
    str r2, [r1, #8]
    b trace_fast_native
trace_other_idle:
""")
    # R6 points at the stock 0x200009ec state. Only frames which reached
    # the real B1..B9 / [r6+6]==0 latch path count, not idle opcode bytes.
    return source.replace("trace_fast_post:\n    ldrb r0, [r4]", """trace_fast_post:
    ldrb r0, [r4]
    subs r1, r0, #0xb1
    cmp r1, #9
    bhs trace_other_valid
    ldrb r1, [r6, #6]
    cbnz r1, trace_other_valid
    ldr r1, =0x2001d19c
    ldrh r0, [r1]
    adds r0, #1
    strh r0, [r1]
    ldr r0, =0x200000bb
    ldrb r0, [r0]
    strb r0, [r1, #2]
    ldr r0, =0x20000ae3
    ldrb r0, [r0]
    strb r0, [r1, #3]
    ldrb r0, [r4]
    strb r0, [r1, #4]
trace_other_valid:""")

def trace_assembly(source):
    source = source.replace(
        "b.w adc_done\n",
        "b.w adc_done\nb.w trace_spi\nb.w trace_sync_irq\nb.w trace_commit\n",
    ).replace(
        "    bl it32_film_usb_tick\n",
        "    bl it32_film_trace_tick\n    bl it32_film_usb_tick\n",
    ).replace(
        "report_end:\n    bl it32_film_meter_stop\n",
        "report_end:\n    push {r0, r1}\n    bl it32_film_meter_stop\n"
        "    pop {r0, r1}\n    bl it32_film_trace_gate_end\n",
    )
    return source.replace(".ltorg\n.popsection", TRACE_ASSEMBLY + ".ltorg\n.popsection")

WAKE_RESUME_ASSEMBLY = """
.thumb_func
trace_wake_body_resume:
    push {r0-r5, r12, lr}
    mrs r5, apsr
    push {r4, r5}
    mov r0, r4
    bl it32_film_wake_body_resume
    pop {r4, r5}
    msr APSR_nzcvqg, r5
    pop {r0-r5, r12, lr}
    ldr r0, =0x20000b8e
    strb r5, [r0]
    bx lr
"""

def compile_meter(*, trace=False, trace_main=False, x5_loader=False, x5_auto=False,
                  probe_q=False, upgrade_trace=False, probe_q_repair=False, dock_trace=False,
                  boot_rx_fast=False, runtime_x5=False, runtime_x5_oem=False, long_stop=False,
                  wake_trace=False, contact_test=False, split_routing=False, wireless_fttl=False,
                  camera_detect=False, reference_compensation=False, dock_screen=False, split_mode_guard=False,
                  quiet_idle=False):
    runtime = CLEAN_RUNTIME.get()
    if runtime is not None:
        if runtime_x5 or runtime_x5_oem:
            raise ValueError("Clean builds do not expose runtime accessory programming")
        return runtime.compile_meter()
    if quiet_idle and not (split_mode_guard and boot_rx_fast and dock_screen and not runtime_x5):
        raise ValueError("idle diagnostics require the paired BB11 build")
    if runtime_x5_oem and not runtime_x5:
        raise ValueError("OEM X5 wake requires runtime maintenance")
    if upgrade_trace and not (trace and trace_main and x5_loader):
        raise ValueError("upgrade tracing requires the X5 loader instrumentation")
    if probe_q_repair and not (probe_q and upgrade_trace):
        raise ValueError("the repaired Q probe requires probe and upgrade telemetry")
    if dock_trace and not upgrade_trace:
        raise ValueError("dock chronology requires upgrade telemetry")
    if boot_rx_fast and not dock_trace:
        raise ValueError("the boot receive trace requires dock chronology")
    if runtime_x5 and not boot_rx_fast:
        raise ValueError("runtime X5 recovery requires the post-reply receive hook")
    if wake_trace and (not long_stop or runtime_x5):
        raise ValueError("passive X5 wake trace requires long STOP and no runtime recovery")
    if contact_test and not wake_trace:
        raise ValueError("contact-test telemetry requires wake trace support")
    assembly = ASSEMBLY.replace("FILM_ACTIVE", hex(FILM_ACTIVE))
    sources = ['it32_film_meter.c', 'it32_film_usb.c']
    if trace:
        assembly = trace_assembly(assembly)
        sources.insert(1, "it32_film_trace.c")
    defines = "#define IT32_FILM_TRACE 1\n" if trace else ""
    if trace_main:
        defines += "#define IT32_FILM_TRACE_MAIN 1\n"
    if probe_q:
        probe_revision = Q_PROBE_REPAIR_REVISION if probe_q_repair else Q_PROBE_REVISION
        if long_stop:
            probe_revision = TRACE_LONG_STOP_REVISION
        defines += f"#define IT32_FILM_PROBE_Q 1\n#define IT32_FILM_Q_PROBE_TARGET {probe_revision}U\n"
    if probe_q_repair:
        defines += "#define IT32_FILM_Q_PROBE_REPAIR 1\n"
    if long_stop:
        defines += f"#define IT32_FILM_LONG_STOP_REVISION {TRACE_LONG_STOP_REVISION}U\n"
    if x5_loader:
        defines += "#define IT32_FILM_X5_BOOT 1\n"
        if x5_auto:
            defines += "#define IT32_FILM_X5_BOOT_AUTO 1\n"
        sources.insert(2, "it32_film_x5_boot.c")
        assembly = assembly.replace(
            "b.w trace_commit\n",
            "b.w trace_commit\nb.w trace_boot_entry\n"
            "b.w it32_film_x5_boot_gate\nb.w it32_film_x5_boot_send\n",
        ).replace(".ltorg\n.popsection", X5_BOOT_ASSEMBLY + ".ltorg\n.popsection")
    if upgrade_trace:
        defines += "#define IT32_FILM_UPGRADE_TRACE 1\n"
        assembly = assembly.replace(
            "b.w it32_film_x5_boot_send\n",
            "b.w it32_film_x5_boot_send\nb.w trace_upgrade_ack\n",
        ).replace(".ltorg\n.popsection", UPGRADE_TRACE_ASSEMBLY + ".ltorg\n.popsection")
    if runtime_x5:
        defines += "#define IT32_FILM_X5_RUNTIME 1\n"
        if runtime_x5_oem:
            defines += "#define IT32_FILM_X5_RUNTIME_OEM 1\n"
        sources.insert(-1, "it32_film_x5_runtime.c")
        assembly = assembly.replace(
            "    bl it32_film_usb_tick\n",
            "    bl it32_film_usb_tick\n    bl it32_film_x5_runtime_tick\n",
        )
    includes = "".join(f'#include "{HERE / item}"\n' for item in sources)
    if dock_trace:
        defines += "#define IT32_FILM_DOCK_TRACE 1\n"
        includes += '_Static_assert(sizeof(struct UsbState) <= 0x30U, "USB state overlaps dock log");\n'
        assembly = assembly.replace(
            "b.w trace_upgrade_ack\n", "b.w trace_upgrade_ack\nb.w trace_warm_pulse\n",
        ).replace(".ltorg\n.popsection", DOCK_TRACE_ASSEMBLY + ".ltorg\n.popsection")
    if boot_rx_fast:
        defines += "#define IT32_FILM_BOOT_RX_FAST 1\n"
        includes += '_Static_assert(sizeof(struct UsbState) <= 0x2cU, "USB state overlaps boot RX faults");\n'
        assembly = assembly.replace("b.w trace_spi\n", "b.w trace_spi_fast\n", 1).replace(
            "b.w trace_warm_pulse\n",
            "b.w trace_warm_pulse\nb.w trace_fast_post\nb.w trace_fast_bad_sum\n",
        ).replace(".ltorg\n.popsection", BOOT_RX_FAST_ASSEMBLY + ".ltorg\n.popsection")
        if quiet_idle:
            assembly = idle_rx_assembly(assembly)
            defines += "#define IT32_FILM_IDLE_DIAG 1\n"
    if runtime_x5:
        assembly = assembly.replace(
            "b.w trace_fast_bad_sum\n", "b.w trace_fast_bad_sum\nb.w it32_film_x5_runtime_sleep_d1\n",
        )
    if wake_trace:
        defines += f"#define IT32_FILM_WAKE_TRACE {TRACE_WAKE_REVISION}U\n"
        assembly = assembly.replace(
            "b.w trace_fast_bad_sum\n", "b.w trace_fast_bad_sum\nb.w trace_wake_body_resume\n",
        ).replace(".ltorg\n.popsection", WAKE_RESUME_ASSEMBLY + ".ltorg\n.popsection")
    if contact_test:
        revision = TRACE_CONTACT_REVISION
        if split_routing:
            revision = TRACE_SPLIT_FTTL_REVISION
        if wireless_fttl:
            revision = WIRELESS_FTTL_REVISION
        if camera_detect:
            revision = FTTL_CAMERA_DETECT_REVISION
        if split_mode_guard:
            from godox_it32_body_build import FTTL_MODE_CACHE
            from godox_it32_fttl_ui import POWER_STATE

            revision = FTTL_SPLIT_MODE_REVISION
            defines += f"#define IT32_FILM_SPLIT_MODE {revision}U\n"
            defines += f"#define IT32_FILM_POWER_STATE {POWER_STATE:#x}U\n"
            defines += f"#define IT32_FILM_LABEL_CACHE {FTTL_MODE_CACHE:#x}U\n"
        defines += f"#define IT32_FILM_CONTACT_TEST {revision}U\n"
    if split_routing:
        defines += f"#define IT32_FILM_SPLIT_ROUTING {TRACE_SPLIT_FTTL_REVISION}U\n"
    if wireless_fttl:
        defines += f"#define IT32_FILM_WIRELESS_FTTL {WIRELESS_FTTL_REVISION}U\n"
        from godox_it32_split_fttl_body import split_start_telemetry

        assembly = split_start_telemetry(assembly)
    if reference_compensation:
        if not wireless_fttl:
            raise ValueError("split reference compensation requires wireless FTTL telemetry")
        from godox_it32_split_fttl_compensation import compensation_telemetry

        defines += "#define IT32_FILM_SPLIT_REFERENCE 1\n"
        assembly = compensation_telemetry(assembly)
    if camera_detect:
        defines += f"#define IT32_FILM_CAMERA_DETECT {FTTL_CAMERA_DETECT_REVISION}U\n"
    if dock_screen:
        if not (contact_test and camera_detect and reference_compensation) or runtime_x5:
            raise ValueError("dock screen requires a BB10 reference build with no runtime X5 writer")
        defines += "#define IT32_FILM_DOCK_SCREEN 1\n"
    with TemporaryDirectory() as tmp:
        source = Path(tmp) / "it32_film_meter_image.c"
        source.write_text(
            defines + includes
            + f"__asm__({json.dumps(assembly)});\n"
        )
        return compile_hal(source=source, vma=L + START)

def add_telemetry(body, *, trace=False, trace_main=False, x5_loader=False, x5_auto=False,
                  probe_q=False, upgrade_trace=False, probe_q_repair=False, dock_trace=False,
                  boot_rx_fast=False, runtime_x5=False, runtime_x5_oem=False, long_stop=False,
                  wake_trace=False, contact_test=False, split_routing=False, wireless_fttl=False,
                  camera_detect=False, reference_compensation=False, dock_screen=False, split_mode_guard=False,
                  quiet_idle=False):
    runtime = CLEAN_RUNTIME.get()
    if runtime is not None:
        trace = x5_loader = boot_rx_fast = True
        dock_trace = wake_trace = runtime.engineering
    post_entry = runtime.post_entry if runtime is not None else BOOT_RX_FAST_POST
    fault_entry = runtime.fault_entry if runtime is not None else BOOT_RX_FAST_BAD_SUM
    resume_entry = runtime.resume_entry if runtime is not None else WAKE_RESUME_ENTRY
    code = compile_meter(
        trace=trace, trace_main=trace_main, x5_loader=x5_loader, x5_auto=x5_auto,
        probe_q=probe_q, upgrade_trace=upgrade_trace,
        probe_q_repair=probe_q_repair, dock_trace=dock_trace, boot_rx_fast=boot_rx_fast,
        runtime_x5=runtime_x5, runtime_x5_oem=runtime_x5_oem, long_stop=long_stop,
        wake_trace=wake_trace, contact_test=contact_test, split_routing=split_routing,
        wireless_fttl=wireless_fttl, camera_detect=camera_detect,
        reference_compensation=reference_compensation, dock_screen=dock_screen,
        split_mode_guard=split_mode_guard, quiet_idle=quiet_idle,
    )
    if not code or len(code) > END - START:
        raise ValueError("USB meter extension does not fit in the body")
    if dock_screen and START + len(code) > 0x94000:
        raise ValueError(f"dock screen telemetry would overlap the mode picker at {START + len(code):#x}")
    image = bytearray(body)
    replace_at(image, START, bytes([0xFF]) * len(code), code)
    replace_at(image, USB_VECTOR, bytes.fromhex("9bc20008"), pack("<I", L + USB_IRQ_ENTRY + 1))

    # Zero the meter/USB state above the initial MSP. Leave the top 256 bytes
    # alone for the factory bootloader. No change to the stock stack or heap.
    zi_size = SCATTER_TABLE + 24
    replace_at(image, zi_size, pack("<I", 0x1E9D8), pack("<I", 0x2001FF00 - 0x200011A8))

    branch(image, 0x49D72, START, "dbf74ffd")
    branch(image, 0xA752, START + 4, "20f069fa")
    branch(image, 0xA7E8, START + 8, "4ff480309061")
    branch(image, 0x13444, START + 12, "c8f81890" if runtime is not None else "7df0dcf8")
    branch(image, 0x134C8, START + 16, "c8f818a0")
    branch(image, 0xD5AE, START + 24, "00f0c5fa")
    branch(image, 0x7EA, START + 28, "10b50246", link=False)
    if trace:
        branch(image, 0x1C9B8, TRACE_SPI_ENTRY, "2de9f84f", link=False)
        if runtime is None or runtime.engineering:
            branch(image, 0xA86C, TRACE_EXTI_ENTRY, "2de9f041", link=False)
        if not boot_rx_fast:
            branch(image, 0x1CA70, TRACE_COMMIT_ENTRY, "2178e029")
    if x5_loader:
        branch(image, 0x49B82, X5_BOOT_ENTRY, "11f4004f08bfe8f792fd")
        branch(image, 0x49C22, X5_GATE_ENTRY, "c7f781fd")
        branch(image, 0x49C96, X5_SEND_ENTRY, "e8f73dfd")
    if upgrade_trace and not boot_rx_fast:
        branch(image, 0x1CA84, UPGRADE_ACK_ENTRY, "36f018fd")
        branch(image, 0x1CD30, UPGRADE_ACK_ENTRY, "36f0c2fb")
    if boot_rx_fast:
        # Inline the stock SPI byte write. The second halfword saves its
        # reply for observation after RX is restored, in an already saved r10.
        reply_store = bytes.fromhex("01738a46")
        replace_at(image, 0x1CA84, bytes.fromhex("36f018fd"), reply_store)
        replace_at(image, 0x1CD30, bytes.fromhex("36f0c2fb"), reply_store)
        branch(image, 0x1CDA8, post_entry, "207800f0f001", link=False)

        # Thumb conditional B.W T3, preserving the original BNE condition.
        delta = fault_entry - (0x1CA20 + 4)
        if not 0 <= delta < 0x100000 or delta % 2:
            raise ValueError("conditional branch outside Thumb-2 range or misaligned")
        first = 0xF040 | ((delta >> 12) & 0x3F)
        second = (0x8000 | ((delta >> 5) & 0x2000) | ((delta >> 8) & 0x800)
                  | ((delta >> 1) & 0x7FF))
        replace_at(image, 0x1CA20, bytes.fromhex("41f01f82"), pack("<HH", first, second))
    if dock_trace:
        # This BL is the final instruction of the OEM IT EQ block at +24F7E.
        branch(image, 0x24F80, DOCK_WARM_PULSE_ENTRY, "0df096fb")
    if wake_trace:
        branch(image, 0x23034, resume_entry, "51480570")
    return bytes(image)
