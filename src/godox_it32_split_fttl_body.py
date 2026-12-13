"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""
from pathlib import Path

from struct import pack

from tempfile import TemporaryDirectory

from godox_it32_body_build import HEAP_BASE_LITERAL, assemble, branch, replace_at

SLOT = 0x98000

ENTRY_RX = SLOT

ENTRY_WAIT = SLOT + 4

SLOT_END = 0x99C00

RX_STATE = 0x2001D2D0

HEAP_BASE = RX_STATE + 16

BODY_ACTIVE = 0x2001D181

PAIRED_X5_REVISION = 0x0F

SPLIT_START = 0xE1

SPLIT_STOP = 0xE2

FRAME_SEED = 0xA7

GATE_LIMIT_US = 950

SPI_MARGIN_CYCLES = 8192

DUPLICATE_WINDOW_MS = 500

ASSEMBLY = f"""
.syntax unified
.cpu cortex-m4
.thumb
.text
    b.w receive_event
    b.w wait_gate

receive_event:
    @ Native mode 4 RX, in the D5 parser after the full FIFO packet was read.
    ldrb.w r0, [r8, #1]
    tst r0, #0x80
    bne native_d5
    ldrb r0, [r6, #1]
    cmp r0, #{SPLIT_START}
    beq maybe_split
    cmp r0, #{SPLIT_STOP}
    bne native_d5
maybe_split:
    ldr r1, =0x2001D180
    ldrb r2, [r1]
    cmp r2, #1
    bne native_d5
    ldrb r2, [r1, #2]
    cmp r2, #1
    bne native_d5
    ldrb r2, [r1, #3]
    cmp r2, #{PAIRED_X5_REVISION}
    bne native_d5
    @ Mode 4 is the stock detached-X5 receiver.
    ldrb r2, [r4]
    cmp r2, #4
    bne native_d5
    @ Only the in-flash poll may accept STOP. Consume late or stray STOPs.
    cmp r0, #{SPLIT_START}
    bne consumed
    ldrb r2, [r6, #2]
    ldrb r3, [r6, #3]
    eor.w r0, r0, r2
    eor r0, r0, #{FRAME_SEED}
    cmp r0, r3
    bne consumed
    ldrb r0, [r1, #1]
    cbnz r0, consumed
    ldr r0, ={RX_STATE:#x}
    ldrb r3, [r0, #1]
    cbz r3, fresh_start
    ldrb r3, [r0]
    cmp r2, r3
    bne fresh_start
    ldr r1, =0x20001104
    ldr r1, [r1]
    ldr r3, [r0, #4]
    subs r1, r1, r3
    cmp.w r1, #{DUPLICATE_WINDOW_MS}
    blo consumed
fresh_start:
    @ Store before the blocking native flash call so repeated starts cannot rearm.
    strb r2, [r0]
    movs r2, #1
    strb r2, [r0, #1]
    ldr r1, =0x20001104
    ldr r1, [r1]
    str r1, [r0, #4]
    push {{r4-r8, lr}}
    bl start_gate
    pop {{r4-r8, lr}}
consumed:
    ldr pc, =0x08023073  @ native RF cleanup and re-arm
native_d5:
    ldrb.w r0, [r8, #1]
    tst.w r0, #0x80      @ preserve flags for native branch at 0x16F5C
    bx lr

start_gate:
    @ Match the existing mounted FTTL interlocks before touching the charge gate.
    ldr r0, =0x20000AF9
    ldrb r0, [r0]
    tst r0, #0x13
    bne refused
    ldr r0, =0x20000B44
    ldrb r0, [r0]
    cmp r0, #1
    bne refused
    ldr r0, =0x20000B70
    ldrb r1, [r0]
    ldrb r0, [r0, #7]
    orrs r1, r0
    ldr r0, =0x20000B1C
    ldrb r0, [r0]
    orrs r1, r0
    ldr r0, =0x20000AE3
    ldrb r0, [r0]
    orrs r1, r0
    ldr r0, =0x20000ACA
    ldrb r0, [r0]
    orrs r1, r0
    bne refused

    push {{r4-r6, lr}}
    mrs r6, primask
    cpsid i
    @ RX generally enters IDLE after a packet. Explicitly flush it and enter RX
    @ before starting the lamp, because the native IGBT pulse masks interrupts.
    movs r0, #0x36
    bl strobe
    cbz r0, restore_irqs
    movs r0, #0x3A
    bl strobe
    cbz r0, restore_irqs
    ldr r1, =0x40013C14
    mov.w r0, #0x100
    str r0, [r1]
    movs r0, #0x34
    bl strobe
    cbz r0, restore_irqs

    ldr r4, =0x20000B5C
    ldrh r5, [r4]
    movw r0, #{GATE_LIMIT_US}
    strh r0, [r4]
    ldr r2, ={BODY_ACTIVE:#x}
    movs r0, #2
    strb r0, [r2]
    ldr r3, =0x0801F20D
    blx r3
    ldr r2, ={BODY_ACTIVE:#x}
    movs r0, #0
    strb r0, [r2]
    strh r5, [r4]
restore_irqs:
    msr primask, r6
    pop {{r4-r6, pc}}
refused:
    bx lr

wait_gate:
    ldr r0, ={BODY_ACTIVE:#x}
    ldrb r0, [r0]
    cmp r0, #2
    bne native_wait
    push {{r4, lr}}
    ldr r4, =0x40013C14
poll_stop:
    ldr r0, [r5, #16]
    tst.w r0, #0x10000
    bne timed_out
    ldr r0, [r5, #24]
    cmp.w r0, #{SPI_MARGIN_CYCLES}
    blo wait_only
    ldr r0, [r4]
    tst.w r0, #0x100
    beq poll_stop
    @ IOCFG0 uses 0x06 (sync-to-end). Require its line low, so a leading
    @ edge or a stale pending flag cannot cause an early FIFO read.
    ldr r0, =0x40020810
    ldr r0, [r0]
    tst.w r0, #0x100
    bne poll_stop
    mov.w r0, #0x100
    str r0, [r4]
    bl read_stop
    cmp r0, #1
    beq quenched
    cmp r0, #2
    beq poll_stop
    @ A complete nonmatching frame cannot change or rearm an exposure. Keep
    @ the fixed cutoff; the native packet cleanup will restore RX afterward.
wait_only:
    ldr r0, [r5, #16]
    tst.w r0, #0x10000
    beq wait_only
timed_out:
    pop {{r4, pc}}
quenched:
    movs r0, #0       @ telemetry records early STOP when SysTick did not expire
    pop {{r4, pc}}
native_wait:
    ldr pc, =0x0809C641

read_stop:
    push {{r4, lr}}
    bl select_radio
    cbz r0, no_stop
    movs r0, #0xFB     @ read RXBYTES status, including its overflow flag
    ldr r4, =0x0803E485
    blx r4
    ldr r3, =0x0803E3F9
    blx r3
    mov r4, r0
    bl release_radio
    tst r4, #0x80
    bne no_stop
    cmp r4, #4
    blo incomplete
    bl select_radio
    cbz r0, no_stop
    movs r0, #0xFF
    ldr r4, =0x0803E485
    blx r4
    ldr r4, =0x0803E3F9
    blx r4
    cmp r0, #0xD5
    bne release_no_stop
    blx r4
    cmp r0, #{SPLIT_STOP}
    bne release_no_stop
    blx r4
    ldr r1, ={RX_STATE:#x}
    ldrb r1, [r1]
    cmp r0, r1
    bne release_no_stop
    eor r0, r0, #{SPLIT_STOP ^ FRAME_SEED}
    mov r4, r0
    ldr r3, =0x0803E3F9
    blx r3
    cmp r0, r4
    bne release_no_stop
    bl release_radio
    movs r0, #1
    pop {{r4, pc}}
release_no_stop:
    bl release_radio
no_stop:
    movs r0, #0
    pop {{r4, pc}}
incomplete:
    movs r0, #2
    pop {{r4, pc}}

strobe:
    push {{r4, lr}}
    mov r4, r0
    bl select_radio
    cbz r0, strobe_done
    mov r0, r4
    ldr r3, =0x0803E485
    blx r3
    bl release_radio
    movs r0, #1
strobe_done:
    pop {{r4, pc}}

select_radio:
    @ Native uses the same CS and MISO, but waits up to 2 ms; a pulse must not.
    ldr r1, =0x40020818
    mov.w r2, #0x80000000
    str r2, [r1]
    .rept 12
    nop
    .endr
    ldr r1, =0x40020810
    movs r2, #48
radio_ready:
    ldr r3, [r1]
    tst.w r3, #0x4000
    beq selected
    subs r2, #1
    bne radio_ready
    b release_radio
selected:
    movs r0, #1
    bx lr
release_radio:
    ldr r1, =0x40020818
    mov.w r2, #0x8000
    str r2, [r1]
    movs r0, #0
    bx lr
    .ltorg
"""

def split_start_telemetry(assembly):
    """Report the wireless gate and distinguish its STOP from the PB15 edge."""
    gate = "    cbz r0, ordinary\n    ldr r1, =0x40020410\n"
    wireless_gate = "    cmp r0, #2\n    beq split_gate\n" + gate
    enable = "ordinary:\n    movs r0, #2\n"
    wireless_enable = (
        "split_gate:\n    movs r0, #1\n    bl it32_film_meter_start\n"
        "    b enable_gate\n" + enable
    )
    end = "    moveq r0, #1\n    movne r0, #2\n    b report_end\n"
    wireless_end = (
        "    bne split_timed_out\n"
        "    cmp r1, #2\n    ite eq\n    moveq r0, #3\n    movne r0, #1\n"
        "    b report_end\n"
        "split_timed_out:\n    movs r0, #2\n    b report_end\n"
    )
    if any(assembly.count(original) != 1 for original in (gate, enable, end)):
        raise ValueError("unexpected native film telemetry gate")
    return assembly.replace(gate, wireless_gate).replace(enable, wireless_enable).replace(
        "    ite eq\n" + end, wireless_end
    )

def apply_split_fttl_body(body, llvm_dir=None, *,
                          peer_revision=PAIRED_X5_REVISION, reference_compensation=False, power_display=False):
    """Add the RF receive path to a verified square FTTL body with telemetry."""
    from godox_it32_body_build import replace_once

    paired = f"    cmp r2, #{PAIRED_X5_REVISION}\n"
    source = replace_once(ASSEMBLY, paired, f"    cmp r2, #{peer_revision}\n")
    heap_base = HEAP_BASE
    if reference_compensation:
        from godox_it32_split_fttl_compensation import COMP_HEAP_BASE, COMP_STATE, compensation_receiver

        if COMP_STATE != heap_base:
            raise ValueError("split FTTL reference state overlaps the original split receiver")
        source = compensation_receiver(source, max_us=GATE_LIMIT_US, spi_margin_cycles=SPI_MARGIN_CYCLES)
        heap_base = COMP_HEAP_BASE
    if power_display:
        from godox_it32_fttl_ui import POWER_STATE, POWER_HEAP

        if heap_base != POWER_STATE or POWER_HEAP > 0x2001D380 or POWER_HEAP % 8:
            raise ValueError("invalid FTTL power display RAM reservation")
        heap_base = POWER_HEAP
    from godox_it32_llvm import llvm_directory
    with TemporaryDirectory() as tmp:
        code = assemble(source, Path(llvm_dir) if llvm_dir else llvm_directory(), Path(tmp))
    if not code or len(code) > SLOT_END - SLOT:
        raise ValueError("split FTTL receiver does not fit in the body")
    image = bytearray(body)
    replace_at(image, SLOT, b"\xff" * len(code), code)
    replace_at(image, HEAP_BASE_LITERAL, pack("<I", RX_STATE), pack("<I", heap_base))
    branch(image, 0x16F54, ENTRY_RX, "98f8010010f0800f")
    branch(image, 0x134C0, ENTRY_WAIT, "7df0bef800bf00bf")
    return bytes(image)
