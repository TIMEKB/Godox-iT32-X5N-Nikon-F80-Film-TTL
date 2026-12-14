"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""
from godox_x5n_q_probe import replace_probe_site

WAKE_RAM = 0x20000700

WAKE_HEAP_BASE = WAKE_RAM + 16 + 8 * 16

CONTACT_HEAP_BASE = WAKE_RAM + 56

WAKE_EXTI_ENTRY = 0x154

WAKE_RESUME_ENTRY = 0x2F4

WAKE_CAPTURE_ENTRY = 0x5E4

WAKE_SEND_ENTRY = 0x984

WAKE_FLUSH_ENTRY = 0xCB4

WAKE_HOOKS = (
    (0x0EDA, WAKE_EXTI_ENTRY, "084800780028"),
    (0x4A7A, WAKE_RESUME_ENTRY, "3d7085f31088"),
)

def add_wake_trace(source, *, contact_test=False):
    # Retain the BB0B STOP sampler and its AA return packet. The off-camera
    # weak-bias probe is omitted from this diagnostic shoe build.
    for old, new in (
        ("    bl q_probe_x_abort\n", ""),
        ("    bl q_probe_command\n", ""),
        ("    bl q_probe_invalidate\n", ""),
        (".org 0x888\n", ".org 0x890\n"),
        ("    bl q_probe_tick\n    bl late_sample\n",
         "    bl late_sample\n    movs r0, #0\n    bl wake_capture\n"),
        ("    ldrb r0, [r6]\n    cmp r0, #0\n    bne diag_start\n",
         "    bl wake_opportunity\n    cmp r0, #0\n    bne diag_skip\n"
         "    ldrb r0, [r6]\n    cmp r0, #0\n    bne diag_start\n"),
    ):
        source = replace_probe_site(source, old, new)
    for start, end, new in (
        (".org 0x154\n", ".org 0x1A0\n", WAKE_EXTI_ASM),
        (".org 0x2F4\n", ".org 0x320\n", WAKE_RESUME_ASM),
        (".org 0x5e4\n", ".org 0x700\n", CONTACT_CAPTURE_ASM if contact_test else WAKE_CAPTURE_ASM),
        (".org 0x984\n", ".org 0xA00\n", CONTACT_SEND_ASM if contact_test else WAKE_SEND_ASM),
    ):
        left = source.index(start)
        right = source.index(end, left)
        source = source[:left] + new + source[right:]
    return source[:source.index(".org 0xCB0\n")] + (CONTACT_FLUSH_ASM if contact_test else WAKE_FLUSH_ASM)

WAKE_EXTI_ASM = f"""
.org {WAKE_EXTI_ENTRY:#x}
wake_pb0_irq:
    push {{r4, lr}}
    movs r0, #1
    bl wake_capture
    ldr r0, =0x20000184
    ldrb r0, [r0]
    cmp r0, #0
    pop {{r4, pc}}
.ltorg
"""

WAKE_RESUME_ASM = f"""
.org {WAKE_RESUME_ENTRY:#x}
wake_stock_resumed:
    push {{r4, lr}}
    movs r0, #2
    bl wake_capture
    strb r5, [r7]
    msr primask, r5
    pop {{r4, pc}}
.ltorg
"""

WAKE_CAPTURE_ASM = f"""
.org {WAKE_CAPTURE_ENTRY:#x}
wake_capture:
    push {{r4-r7, lr}}
    mrs r7, primask
    cpsid i
    push {{r0, r7}}
    ldr r4, ={WAKE_RAM:#x}
    ldr r5, =0x48000000
    ldr r6, =0x48000400
    ldrh r1, [r5, #16]
    ldrh r2, [r6, #16]
    lsls r3, r2, #16
    orrs r3, r1
    cmp r0, #0
    bne wake_record
    ldrh r0, [r4, #4]
    adds r0, #1
    strh r0, [r4, #4]
    lsls r0, #18
    beq wake_record
    ldr r7, [r4, #8]
    eors r7, r3
    ldr r0, =0x000108e0
    tst r7, r0
    bne wake_record
    ldrb r0, [r4, #2]
    cmp r0, #0
    bne wake_capture_end
wake_record:
    str r3, [r4, #8]
    movs r0, #1
    strb r0, [r4, #2]
    ldrh r0, [r4, #6]
    adds r0, #1
    strh r0, [r4, #6]
    ldrb r7, [r4, #0]
    ldrb r0, [r4, #1]
    subs r0, r7, r0
    uxtb r0, r0
    cmp r0, #8
    beq wake_capture_full
    movs r0, #7
    ands r0, r7
    lsls r0, #4
    adds r0, #16
    adds r3, r4, r0
    strh r1, [r3, #6]
    strh r2, [r3, #8]
    ldr r0, =0x200002dc
    ldr r0, [r0]
    str r0, [r3]
    ldrh r0, [r4, #6]
    subs r0, #1
    strh r0, [r3, #4]
    ldrh r0, [r4, #4]
    strh r0, [r3, #10]

    ldr r1, [r5]
    lsrs r1, #10
    movs r2, #63
    ands r2, r1
    lsrs r1, #6
    movs r0, #192
    ands r0, r1
    orrs r2, r0
    lsrs r1, #6
    movs r0, #3
    lsls r0, #8
    ands r0, r1
    orrs r2, r0
    ldr r0, [sp]
    lsls r0, #10
    orrs r2, r0
    strh r2, [r3, #12]

    ldr r1, [r6]
    lsrs r2, r1, #12
    movs r0, #60
    ands r2, r0
    movs r0, #3
    ands r1, r0
    orrs r2, r1
    strh r2, [r3, #14]
    adds r7, #1
    strb r7, [r4]
    b wake_capture_end
wake_capture_full:
    ldrb r0, [r4, #3]
    cmp r0, #255
    beq wake_capture_end
    adds r0, #1
    strb r0, [r4, #3]
wake_capture_end:
    pop {{r0, r7}}
    msr primask, r7
    pop {{r4-r7, pc}}
.ltorg
"""

WAKE_SEND_ASM = f"""
.org {WAKE_SEND_ENTRY:#x}
wake_send:
    push {{r4, r6, r7, lr}}
    ldr r3, =0x0800716f
    blx r3
    movs r0, #0xe8
    bl diag_send
    movs r5, #0xe9
    movs r0, #0xe0
    bl diag_payload
    movs r0, #1
    bl diag_payload
    movs r4, #16
wake_payload_loop:
    ldrb r0, [r7]
    bl diag_payload
    adds r7, #1
    subs r4, #1
    bne wake_payload_loop
    ldr r6, ={WAKE_RAM:#x}
    ldrb r0, [r6, #3]
    bl diag_payload
    movs r4, #4
wake_pad_loop:
    movs r0, #0
    bl diag_payload
    subs r4, #1
    bne wake_pad_loop
    uxtb r0, r5
    bl diag_send
    ldr r3, =0x08006aa5
    blx r3
    mov r4, r0
    ldr r3, =0x080071ad
    blx r3
    cmp r4, #0xe8
    bne wake_send_end
    ldrb r0, [r6, #1]
    adds r0, #1
    strb r0, [r6, #1]
wake_send_end:
    movs r0, #1
    pop {{r4, r6, r7, pc}}
.ltorg
"""

WAKE_FLUSH_ASM = f"""
.org {WAKE_FLUSH_ENTRY:#x}
wake_opportunity:
    ldr r3, ={WAKE_RAM:#x}
    ldrb r0, [r3]
    ldrb r7, [r3, #1]
    cmp r0, r7
    beq wake_yield
    ldrb r0, [r3, #12]
    movs r1, #1
    eors r0, r1
    strb r0, [r3, #12]
    beq wake_yield
    movs r0, #7
    ands r7, r0
    lsls r7, #4
    adds r7, #16
    adds r7, r3, r7
    b wake_send
wake_yield:
    movs r0, #0
    bx lr
.ltorg
"""

CONTACT_CAPTURE_ASM = f"""
.org {WAKE_CAPTURE_ENTRY:#x}
wake_capture:
    push {{r4-r7, lr}}
    mrs r7, primask
    cpsid i
    ldr r4, ={WAKE_RAM:#x}
    cmp r0, #0
    bne contact_native_event
    ldr r0, [r4]
    adds r0, #1
    str r0, [r4]
    b contact_sample
contact_native_event:
    cmp r0, #1
    bne contact_native_wake
    ldrh r0, [r4, #18]
    adds r0, #1
    strh r0, [r4, #18]
    b contact_sample
contact_native_wake:
    ldrb r0, [r4, #20]
    adds r0, #1
    strb r0, [r4, #20]
contact_sample:
    ldr r5, =0x48000000
    ldr r6, =0x48000400
    ldrh r1, [r5, #16]
    ldrh r2, [r6, #16]
    lsrs r3, r1, #5
    movs r0, #7
    ands r3, r0
    lsrs r0, r1, #8
    movs r1, #8
    ands r0, r1
    orrs r3, r0
    lsls r0, r2, #4
    movs r1, #16
    ands r0, r1
    orrs r3, r0
    ldrh r0, [r5, #16]
    lsrs r0, #10
    movs r1, #32
    ands r0, r1
    orrs r3, r0
    lsrs r0, r2, #1
    movs r1, #192
    ands r0, r1
    orrs r3, r0
    ldrh r0, [r4, #4]
    eors r0, r3
    strh r3, [r4, #4]
    push {{r0}}

    ldr r1, [r5]
    ldr r3, [r6]
    lsrs r1, #10
    movs r2, #63
    ands r2, r1
    lsrs r1, #6
    movs r0, #192
    ands r0, r1
    orrs r2, r0
    lsrs r1, #4
    ldr r0, =0xc00
    ands r0, r1
    orrs r2, r0
    lsls r0, r3, #8
    ldr r1, =0x300
    ands r0, r1
    orrs r2, r0
    lsrs r0, r3, #2
    ldr r1, =0xf000
    ands r0, r1
    orrs r2, r0
    strh r2, [r4, #6]
    pop {{r0}}

    ldrb r1, [r4, #21]
    cmp r1, #0
    bne contact_count_edges
    movs r1, #1
    strb r1, [r4, #21]
    b contact_capture_end
contact_count_edges:
    movs r1, #31
    ands r0, r1
    beq contact_capture_end
    mov r3, r4
    adds r3, #8
contact_edge_loop:
    lsrs r0, #1
    bcc contact_edge_next
    ldrh r2, [r3]
    adds r2, #1
    strh r2, [r3]
contact_edge_next:
    adds r3, #2
    cmp r0, #0
    bne contact_edge_loop
contact_capture_end:
    msr primask, r7
    pop {{r4-r7, pc}}
.ltorg
"""

CONTACT_SEND_ASM = f"""
.org {WAKE_SEND_ENTRY:#x}
wake_send:
    push {{r4, r6, r7, lr}}
    mov r6, r7
    adds r6, #32
    mov r4, r6
    mov r5, r7
    mrs r0, primask
    cpsid i
    ldmia r5!, {{r1-r3}}
    stmia r4!, {{r1-r3}}
    ldmia r5!, {{r1-r3}}
    stmia r4!, {{r1-r3}}
    msr primask, r0
    ldr r3, =0x0800716f
    blx r3
    movs r0, #0xe8
    bl diag_send
    movs r5, #0xe9
    movs r0, #0xe1
    bl diag_payload
    movs r0, #1
    bl diag_payload
    movs r4, #21
contact_payload_loop:
    ldrb r0, [r6]
    bl diag_payload
    adds r6, #1
    subs r4, #1
    bne contact_payload_loop
    uxtb r0, r5
    bl diag_send
    ldr r3, =0x08006aa5
    blx r3
    mov r4, r0
    ldr r3, =0x080071ad
    blx r3
    cmp r4, #0xe8
    bne contact_send_end
    subs r6, #21
    ldr r0, [r6]
    lsrs r0, #9
    str r0, [r7, #24]
contact_send_end:
    movs r0, #1
    pop {{r4, r6, r7, pc}}
.ltorg
"""

CONTACT_FLUSH_ASM = f"""
.org {WAKE_FLUSH_ENTRY:#x}
wake_opportunity:
    ldr r7, ={WAKE_RAM:#x}
    ldr r0, [r7]
    lsrs r0, #9
    ldr r1, [r7, #24]
    cmp r0, r1
    beq contact_yield
    ldrb r0, [r7, #28]
    movs r1, #1
    eors r0, r1
    strb r0, [r7, #28]
    beq contact_yield
    b wake_send
contact_yield:
    movs r0, #0
    bx lr
.ltorg
"""
