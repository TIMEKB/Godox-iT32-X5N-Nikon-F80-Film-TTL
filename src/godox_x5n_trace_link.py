"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""
LINK_HEAP_BASE = 0x200006F8

TRACE_SOURCE = 0x20000610

TRACE_BYTES = 96

LINK_STATE = 0x20000690

LINK_COPY = LINK_STATE + 8

TRACE_LINK_HOOKS = ((0x4F4C, 0x700, "00251348"),)

TRACE_FLUSH_ENTRY = 0x750

if LINK_COPY + TRACE_BYTES != LINK_HEAP_BASE:
    raise ValueError("X5 N snapshot and heap boundary disagree")

def trace_link_source(trace_bytes):
    return f"""
.org 0x700
diag_advertisement:
    ldrb r1, [r4, #4]
    lsrs r2, r1, #7
    ldr r3, ={LINK_STATE:#x}
    strb r2, [r3, #2]
    lsls r1, #25
    lsrs r1, #25
    strb r1, [r4, #4]
    movs r5, #0
    cmp r2, #0
    bne diag_advertised
    strb r5, [r3]
    strb r5, [r3, #3]
diag_advertised:
    movs r5, #0
    ldr r0, =0x20000183
    bx lr
.ltorg

.org 0x730
diag_finish_poll:
    push {{r4, lr}}
    ldr r3, =0x080071ad
    blx r3
    cmp r5, #0
    bne diag_return_from_poll
    bl diag_flush
diag_return_from_poll:
    pop {{r4, pc}}
.ltorg

.org {TRACE_FLUSH_ENTRY:#x}
diag_flush:
    push {{r3-r7, lr}}
    mrs r0, ipsr
    cmp r0, #0
    bne diag_skip
    mrs r0, primask
    cmp r0, #0
    bne diag_skip
    ldr r6, ={LINK_STATE:#x}
    ldrb r0, [r6, #2]
    cmp r0, #0
    beq diag_skip
    ldr r0, =0x48000010
    ldr r0, [r0]
    lsls r0, #20
    bpl diag_skip
    ldr r0, =0x48000410
    ldr r0, [r0]
    lsls r0, #23
    bmi diag_skip
    ldrb r0, [r6]
    cmp r0, #0
    bne diag_start
    bl diag_freeze
    cmp r0, #0
    bne diag_start
diag_skip:
    pop {{r3-r7, pc}}

diag_start:
    ldr r3, =0x0800716f
    blx r3
    movs r0, #0xe8
    bl diag_send
    movs r5, #0xe9
    ldrb r0, [r6]
    adds r0, #0xd0
    bl diag_payload
    ldrb r0, [r6, #1]
    bl diag_payload
    ldrb r4, [r6]
    movs r0, #21
    muls r4, r0, r4
    ldr r7, ={LINK_COPY:#x}
    adds r7, r7, r4
    movs r4, #21
diag_payload_loop:
    movs r0, #0
    ldr r1, ={LINK_COPY + trace_bytes:#x}
    cmp r7, r1
    bhs diag_pad
    ldrb r0, [r7]
    adds r7, #1
diag_pad:
    bl diag_payload
    subs r4, #1
    bne diag_payload_loop
    uxtb r0, r5
    bl diag_send
    ldr r3, =0x08006aa5
    blx r3
    mov r4, r0
    ldr r3, =0x080071ad
    blx r3

    cmp r4, #0xe8
    bne diag_restart
    ldrb r0, [r6]
    adds r0, #1
    cmp r0, #5
    blo diag_save_page
    movs r0, #1
    strb r0, [r6, #3]
    movs r0, #0
    b diag_save_page
diag_restart:
    movs r0, #0
    strb r0, [r6, #3]
diag_save_page:
    strb r0, [r6]
    pop {{r3-r7, pc}}

diag_payload:
    adds r5, r5, r0
diag_send:
    push {{r3, lr}}
    ldr r3, =0x08006b25
    blx r3
    movs r0, #20
    ldr r3, =0x08006bbb
    blx r3
    pop {{r3, pc}}

diag_freeze:
    ldrb r0, [r6, #3]
    cmp r0, #0
    beq diag_copy
    ldr r0, ={TRACE_SOURCE:#x}
    ldr r1, ={LINK_COPY:#x}
    movs r2, #{trace_bytes // 4}
diag_compare_loop:
    ldmia r0!, {{r3}}
    ldmia r1!, {{r7}}
    cmp r3, r7
    bne diag_copy
    subs r2, #1
    bne diag_compare_loop
    movs r0, #0
    bx lr
diag_copy:
    ldr r0, ={TRACE_SOURCE:#x}
    ldr r1, ={LINK_COPY:#x}
    movs r2, #{trace_bytes // 4}
    mrs r4, primask
    cpsid i
diag_copy_loop:
    ldmia r0!, {{r3}}
    stmia r1!, {{r3}}
    subs r2, #1
    bne diag_copy_loop
    msr primask, r4
    ldrb r0, [r6, #1]
    adds r0, #1
    strb r0, [r6, #1]
    movs r0, #1
    bx lr
.ltorg
"""

def trace_link_assembly(*, late=False, trace_bytes=TRACE_BYTES):
    source = trace_link_source(trace_bytes)
    if not late:
        return source

    # The body sometimes commits a page even when the return ACK is lost.
    # Finish the current pass so it can publish that generation. If any ACK
    # was lost, retry once at a fresh generation with the same frozen bytes.
    # Byte 5 is per-pass state: bit 0 = lost ACK, bit 1 = retry.
    source = source.replace(
        "    strb r5, [r3, #3]\n", "    strb r5, [r3, #3]\n    strb r5, [r3, #5]\n",
    ).replace(
        "    bne diag_start\n    bl diag_freeze",
        "    bne diag_start\n"
        "    ldrb r0, [r6, #5]\n"
        "    lsls r0, #30\n"
        "    bmi diag_start\n"
        "    bl diag_freeze",
    )
    start = source.index("    cmp r4, #0xe8\n")
    end = source.index("diag_save_page:\n", start)
    return source[:start] + """    cmp r4, #0xe8
    beq diag_page_complete
    ldrb r0, [r6, #5]
    movs r1, #1
    orrs r0, r1
    strb r0, [r6, #5]
diag_page_complete:
    ldrb r0, [r6]
    adds r0, #1
    cmp r0, #5
    blo diag_save_page
    ldrb r1, [r6, #5]
    cmp r1, #1
    bne diag_mark_sent
    movs r1, #2
    strb r1, [r6, #5]
    ldrb r1, [r6, #1]
    adds r1, #1
    strb r1, [r6, #1]
    b diag_finish_pass
diag_mark_sent:
    movs r1, #1
    strb r1, [r6, #3]
    movs r1, #0
    strb r1, [r6, #5]
diag_finish_pass:
    movs r0, #0
""" + source[end:]

TRACE_MAIN_HOOKS = ((0x6C46, 0x900, "fff7bbfb"),)

X5_TRACE_MAIN_ASM = f"""
.org 0x900
diag_main_tick:
    push {{r4, lr}}
    ldr r3, =0x080083c1
    blx r3
    push {{r0-r3}}
    bl diag_main_schedule
    pop {{r0-r3}}
    pop {{r4, pc}}

diag_main_schedule:
    push {{r4, lr}}
    ldr r4, ={LINK_STATE:#x}
    ldrh r0, [r4]
    ldrh r1, [r4, #6]
    cmp r0, r1
    bne diag_main_reset
    ldrb r1, [r4, #4]
    adds r1, #1
    strb r1, [r4, #4]
    ldrb r0, [r4, #2]
    cmp r0, #0
    beq diag_main_probe
    cmp r1, #32
    blo diag_main_exit
    bl diag_flush
    b diag_main_refresh

diag_main_probe:
    cmp r1, #64
    blo diag_main_exit
    mrs r0, ipsr
    cmp r0, #0
    bne diag_main_refresh
    mrs r0, primask
    cmp r0, #0
    bne diag_main_refresh
    ldr r0, =0x20000143
    ldrb r0, [r0]
    cmp r0, #1
    bne diag_main_refresh
    ldr r0, =0x48000010
    ldr r0, [r0]
    lsls r0, #20
    bpl diag_main_refresh
    ldr r0, =0x48000410
    ldr r0, [r0]
    lsls r0, #23
    bmi diag_main_refresh
    ldr r3, =0x08006f09
    blx r3
diag_main_refresh:
    ldrh r0, [r4]
diag_main_reset:
    strh r0, [r4, #6]
    movs r0, #0
    strb r0, [r4, #4]
diag_main_exit:
    pop {{r4, pc}}
.ltorg
"""
