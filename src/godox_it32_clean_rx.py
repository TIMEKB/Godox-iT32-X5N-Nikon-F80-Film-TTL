"""Clean photo RX. Bound STOP reads by SysTick and a gate-relative DWT limit.

All offsets in this module are relative to the square iT32 V1.18 payload.
The original shared STOP decoder checks its timer before, but not inside,
a 7-byte FIFO transaction. Here both paths share one physical cutoff.
"""

from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory

import godox_it32_split_fttl_body as base
from godox_it32_body_build import HEAP_BASE_LITERAL, assemble, branch, replace_at, replace_once
from godox_it32_llvm import llvm_directory

STATE = 0x2001D1F0
POWER = 0x2001D210
POWER_END = POWER + 8
END = 0x98600


def closure_vector(engineering):
    # Same slot for every profile's final veneer, after the boot entries.
    return 0x0809D200 + 32 + 4 * (9 if engineering else 6)


def start_offset(engineering):
    return 0x178 if engineering else 0x60


# PA13 SCK, PA14 MOSI, PC14 MISO, PC15 CS. Pin mapping and polarity are
# from the pinned body at +0x323f8, +0x32484 and the native CS routine.
# All gate-time helpers below are leaf functions. On expiration they return
# directly via a single wait frame, including when CS is already asserted.
# r5 is the stock SCS base. Read COUNTFLAG destructively only in this loop.
WAIT = r"""
    @ SysTick starts after the meter timestamp. Also bound every wait by
    @ elapsed cycles since that same timestamp. Subtraction wraps unsigned.
    @ A stalled or absent DWT cannot disable the original SysTick timeout.
    .macro deadline bail
    ldr r3,[r5,#16]
    tst.w r3,#0x10000
    bne.w \bail
    ldr r3,[r8]
    subs.w r3,r3,r9
    cmp r3,r10
    bhs.w \bail
    .endm
wait_gate:
    ldr r0, =0x2001d181
    ldrb r0, [r0]
    cmp r0, #2
    beq radio_wait
    ldr pc, =0x0809c641
radio_wait:
    push {r4,r6,r7,r8,r9,r10,r11,lr}
    @ r9 is the cycle stamp immediately before the PA0 high store.
    @ r10 is the selected gate duration. r11 is the independent ceiling.
    @ Neither elapsed time nor the timer is restarted when a packet arrives.
    ldr r8,=0xe0001004
    ldr r2,=METER_BASE
    ldr.w r9,[r2,#PULSE_START]
    ldrb r3,[r11]
    cmp r3,#1
    ite eq
    moveq r3,#56
    movne r3,#168
    @ state + 94 is the frozen native full-power budget in whole us.
    ldr r0,=0x2001d276
    ldrh r0,[r0]
    movw r1,#4272
    cmp r0,r1
    it hi
    movhi r0,r1
    mul r11,r3,r0
    ldr r1,=0x2001d228    @ frozen target in tenths, independent of the dial
    ldrh r1,[r1]
    mul r1,r3,r1
    adds r1,#5
    movs r0,#10
    udiv r10,r1,r0
    cmp r10,r11
    it hi
    movhi r10,r11
    ldrb r3,[r2,#33]
    tst r3,#8
    itt eq
    addeq.w r8,r2,#PULSE_START @ invalid counter: frozen address, SysTick alone
    moveq.w r10,#0xffffffff
    .if ENGINEERING
    ldr r0,=RX_STATE
    ldr r2,[r5,#24]       @ VAL, never read CTRL (clears COUNTFLAG) here
    ldr r3,[r8]
    str.w r9,[r0,#8]
    str r3,[r0,#12]
    ldr r3,[r5,#20]
    strd r3,r2,[r0,#16]
    .endif
    ldr r6,=0x40020810
    ldr r7,=0x40020018
    b poll_stop
rx_abort:
    mov.w r0,#0x50000     @ timed out, clock and CS must be restored
    b rx_cut
rx_expired:
    mov.w r0,#0x10000
rx_cut:
    @ Always cut here, before changing stacks, cleanup or logging. The
    @ two reads straddle PA0. Both builds use exactly one reset write.
    mov.w r2,#0x10000
    ldr r3,[r8]
    str r2,[r7]
    ldr r1,[r8]
    b.w rx_done
poll_stop:
    deadline rx_expired
    ldr r2,=0x40013c14
    ldr r0,[r2]
    tst.w r0,#0x100
    beq poll_stop
    ldr r0,[r6]
    tst.w r0,#0x100       @ require end of packet, not start-of-frame
    bne poll_stop
    mov.w r0,#0x100
    str r0,[r2]
    bl rx_select
    movs r0,#0xfb          @ read RXBYTES, check overflow and size
    bl rx_command
    bl rx_byte
    mov.w r1,#0x8000
    str r1,[r6,#8]
    tst r0,#0x80
    bne wait_only
    cmp r0,#4
    blo poll_stop
    bl rx_select
    movs r0,#0xff          @ burst FIFO
    bl rx_command
    @ Drain a complete four-byte packet before deciding. An unrelated
    @ packet must not mask a later valid STOP inside the same window.
    bl rx_byte
    mov r4,r0
    bl rx_byte
    orr r4,r4,r0,lsl #8
    bl rx_byte
    orr r4,r4,r0,lsl #16
    bl rx_byte
    orr r4,r4,r0,lsl #24
    mov.w r2,#0x8000
    str r2,[r6,#8]
    ldr r2,=RX_STATE
    ldrb r1,[r2]
    movw r0,#0xe2d5
    orr r0,r0,r1,lsl #16
    eor r1,r1,#0x45       @ E2 ^ A7 ^ current sequence
    orr r0,r0,r1,lsl #24
    cmp r0,r4
    bne poll_stop
    deadline rx_expired    @ no false R if a deadline won the race
    movs r0,#0
    b rx_cut
rejected:
    mov.w r2,#0x8000
    str r2,[r6,#8]
wait_only:
    deadline rx_expired
    b wait_only
rx_done:
    .if ENGINEERING
    ldr r2,=RX_STATE
    str r3,[r2,#24]
    .endif
    tst.w r0,#0x40000
    beq rx_classify
    mov.w r2,#0x20000000
    str r2,[r7]
    mov.w r2,#0x8000
    str r2,[r6,#8]
    bic r0,r0,#0x40000
rx_classify:
    @ Validated STOP wins if it beat the deadline. Distinguish a true
    @ ceiling from a lower local target with the frozen decision time.
    tst.w r0,#0x10000
    beq rx_cleanup
    subs.w r3,r3,r9
    cmp r3,r11
    it hs
    orrhs.w r0,r0,#0x20000
rx_cleanup:
    @ Return to the post-low reporting veneer. LR at entry was F4C5.
    @ Skip the two pad NOPs and stock BL single_end, resume at F4CC.
    pop {r4,r6,r7,r8,r9,r10,r11,lr}
    add.w lr,lr,#8
    ldr pc,=RX_CLOSED

    .macro check_time
    deadline rx_abort
    .endm

rx_select:
    check_time
    mov.w r1,#0x80000000
    str r1,[r6,#8]
    .rept 12
    nop
    .endr
    movs r2,#48
rx_ready:
    check_time
    ldr r1,[r6]
    tst.w r1,#0x4000
    beq rx_selected
    subs r2,#1
    bne rx_ready
    b rejected
rx_selected:
    bx lr

@ Retain the native bit-bang order. The second bound adds four instructions
@ per half-cycle (LDR,SUB,CMP,BHS). Retire four padding NOPs at each site.
@ Neither the SysTick nor the DWT origin is rearmed by an incoming packet.
rx_command:
    movs r1,#8
    mov.w r12,#0x20000000
send_bit:
    str r12,[r7]
    check_time
    mov.w r2,#0x4000
    tst r0,#0x80
    it eq
    lsleq r2,r2,#16
    str r2,[r7]
    lsls r0,r0,#1
    .rept 9
    nop
    .endr
    mov.w r2,#0x2000
    str r2,[r7]
    check_time
    .rept 10
    nop
    .endr
    subs r1,#1
    bne send_bit
    str r12,[r7]
    bx lr

rx_byte:
    movs r1,#8
    movs r0,#0
    mov.w r12,#0x20000000
    mov.w r2,#0x2000
read_bit:
    str r12,[r7]
    check_time
    .rept 13
    nop
    .endr
    lsls r0,r0,#1
    str r2,[r7]
    check_time
    .rept 8
    nop
    .endr
    ldr r3,[r6]
    tst.w r3,#0x4000
    it ne
    orrne r0,r0,#1
    subs r1,#1
    bne read_bit
    str r12,[r7]
    bx lr
    .ltorg
"""

CHECK = r"""
@ Do not fall through to a native RF trigger on a corrupt saved profile.
@ Leave unrelated stock D5 paths alone when FILM is not armed.
clean_check:
    ldr r0,=0x2001d180
    ldrb r1,[r0]
    cbz r1,receive_allowed
    cmp r1,#1
    bne private_drop
    ldrb r1,[r6,#1]
    subs r1,#0xe1
    cmp r1,#2
    bhi receive_allowed
    ldrh r1,[r0,#2]
    movw r0,#CLEAN_PEER
    cmp r0,r1
    bne private_drop
    @ Detached Nikon receivers can clear the brand byte. A known foreign
    @ brand invalidates a retained peer until the correct binding returns.
    ldr r0,=0x200000bc
    ldrb r0,[r0]
    cbz r0,receive_allowed
    cmp r0,#2
    bne private_drop
receive_allowed:
    b.w receive_event
    .ltorg
"""


def source(rev):
    if rev not in (0x18, 0x19):
        raise ValueError("Clean peer required")
    prefix, tail = base.ASSEMBLY.split("wait_gate:\n")
    # Keep the +0xC RX trampoline and the +0xEC time-ceiling hook stable.
    prefix = replace_once(
        prefix,
        "    b.w receive_event\n    b.w wait_gate\n",
        "    b.w clean_check\n    b.w wait_gate\nprivate_drop:\n    ldr pc,=0x08023073\n",
    )
    prefix = replace_once(prefix, f"    cmp r2, #{base.PAIRED_X5_REVISION}\n", f"    cmp r2, #{rev}\n")
    prefix = prefix.replace(f"{base.RX_STATE:#x}", f"{STATE:#x}")
    # Literal pools need to stay close to the fixed narrow instructions.
    engineering = rev == 0x19
    return (
        f".equ RX_STATE,{STATE:#x}\n.equ CLEAN_PEER,{rev * 256 + 1:#x}\n"
        f".equ ENGINEERING,{int(engineering)}\n.equ METER_BASE,0x2001fc00\n"
        f".equ PULSE_START,{start_offset(engineering)}\n"
        f".equ RX_CLOSED,{closure_vector(engineering) + 1:#x}\n"
        + prefix
        + "\n    .ltorg\n"
        + CHECK
        + WAIT
        + "\nstrobe:\n"
        + tail.split("strobe:\n", 1)[1]
    )


def apply(body, llvm_dir=None, *, peer_revision, reference_compensation=False, power_display=False):
    if not power_display:
        raise ValueError("Clean requires the power record")
    with TemporaryDirectory() as d:
        data = assemble(source(peer_revision), Path(llvm_dir) if llvm_dir else llvm_directory(), Path(d))
    if (
        len(data) > END - base.SLOT
        or data[12:16].hex() != "98f80100"
        or data[0xEC:0xF0].hex() != "40f2b630"
    ):
        raise ValueError(f"Clean RX layout {len(data)} {data[12:16].hex()} {data[0xEC:0xF0].hex()}")
    out = bytearray(body)
    replace_at(out, base.SLOT, b"\xff" * len(data), data)
    replace_at(out, HEAP_BASE_LITERAL, pack("<I", STATE), pack("<I", POWER_END))
    branch(out, 0x16F54, base.ENTRY_RX, "98f8010010f0800f")
    branch(out, 0x134C0, base.ENTRY_WAIT, "7df0bef800bf00bf")
    if out[0x134C4:0x134C8].hex() != "00bf00bf" or out[0x134CC:0x134CE].hex() != "06e0":
        raise ValueError("RX resume point changed")
    return bytes(out)
