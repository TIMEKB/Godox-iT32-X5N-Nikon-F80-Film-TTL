"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""
from struct import pack, unpack_from

TRACE_RAM = 0x20000610

TRACE_SIZE = 96

TRACE_HEAP_BASE = 0x20000690

TRACE_HOOKS = (
    (0x0F14, 0x1A0, "68693f4e3f4c"),
    (0x556C, 0x360, "c0680f4c"),
    (0x4056, 0x384, "c1688068"),
    (0x4074, 0x3A8, "c968026c"),
    (0x40B6, 0x3D0, "d2681a80"),
    (0x40DA, 0x3F8, "127b1a70"),
)

TRACE_LATE_HOOKS = ((0x576A, 0xA00, "00f06df8"),)

def reserve_trace(image):
    """Keep the factory stack and exclude the trace from the stock C heap."""
    if unpack_from("<4I", image, 0x164) != (
        TRACE_RAM, 0x20000C10, 0x20000810, 0x20000810
    ) or unpack_from("<4I", image, 0x7174) != (
        0x08009264, 0x200002E4, 0x92C, 0x080020F8
    ):
        raise ValueError("unexpected X5 N startup memory layout")
    image[0x164:0x168] = pack("<I", TRACE_HEAP_BASE)

def trace_assembly(source, *, late=False, latch=False):
    """Replace just the armed pulse extension and add passive tracing veneers."""
    start = source.index(".org 0x20\nfilm_route:")
    end = source.index(".org 0xA0\nend_status_poll:", start)
    source = source[:start] + PULSE + source[end:]
    entry = "check_quench_interrupt:\n"
    if source.count(entry) != 1:
        raise ValueError("unexpected X5 N quench interrupt extension")
    source = source.replace(entry, entry + "    b trace_quench\nquench_logic:\n")
    trace = TRACE_ASM
    if late:
        trace = trace.replace("    str r2, [r6, #40]", "    bl late_assert\n    str r2, [r6, #40]")
        trace = trace.replace("    push {r0-r3}\n    lsls r1, r0, #20", "    push {r0-r4, lr}\n    lsls r1, r0, #20")
        trace = trace.replace(
            "x_irq_return:\n    pop {r0-r3}\n    bx lr", "    bl late_start\nx_irq_return:\n    pop {r0-r4, pc}",
        )
        trace = trace.replace("    strh r1, [r3, #22]", "    bl late_release")
        trace = trace.replace("trace_block:\n    ldr r3, =TRACE_RAM", "trace_block:\n    ldr r3, =TRACE_RAM\n    bl late_cancel")
        trace = trace.replace("    strh r0, [r3, #20]", "    bl late_pending_at_release")
        trace = trace.replace(
            "    strh r0, [r2, #28]\n    ldr r3, =0x48000000\n"
            "    ldr r1, [r3, #16]\n    strh r1, [r2, #26]", "",
        )
    if latch:
        trace = trace.replace(
            "trace_quench:\n    push {r1-r3}", "trace_quench:\n    push {r0-r4, lr}",
        ).replace(
            "    strh r1, [r2, #4]\n", "    strh r1, [r2, #4]\n    bl latch_shared\n",
        ).replace(
            "quench_continue:\n    pop {r1-r3}",
            "quench_continue:\n    ldr r0, [sp, #20]\n    mov lr, r0\n"
            "    pop {r0-r4}\n    add sp, #4",
        )
        trace += TRACE_LATCH_ASM
    return source + trace.replace("TRACE_RAM", hex(TRACE_RAM))

PULSE = """
.org 0x20
film_route:
    b trace_precheck
.org 0x60
sample_x_and_stop:
    ldr r0, [r7, #16]
    ands r0, r3
    cmp r0, #64
    bne release_gpioa
    ldr r0, [r6, #16]
    lsls r0, #23
    bmi release_detached
    subs r1, #1
    bne sample_x_and_stop
    str r2, [r6, #24]
    movs r2, #13
    b trace_release_other
release_gpioa:
    str r2, [r6, #24]
    b trace_release_gpioa
release_detached:
    str r2, [r6, #24]
    movs r2, #12
    b trace_release_other
"""

TRACE_ASM = """
.org 0x100
trace_precheck:
    lsls r1, #1
    bmi blocked_status
    ldr r0, [r7]
    lsls r0, #18
    lsrs r0, #30
    bne blocked_mux
    ldr r0, [r5]
    lsls r0, #25
    bmi blocked_irq
    ldr r3, =0x840
    ldr r0, [r7, #16]
    ands r0, r3
    cmp r0, #64
    bne blocked_idle
    ldr r0, [r6, #16]
    lsls r0, #23
    bmi blocked_mount
    movs r2, #128
    str r2, [r6, #40]
    ldr r1, =5000
    b sample_x_and_stop
blocked_status:
    movs r2, #3
    b trace_block
blocked_mux:
    movs r2, #4
    b trace_block
blocked_irq:
    movs r2, #5
    b trace_block
blocked_idle:
    movs r2, #6
    cmp r0, #0
    beq blocked_q
    b trace_block
blocked_q:
    movs r2, #7
    b trace_block
blocked_mount:
    movs r2, #8
    b trace_block
.ltorg

.org 0x1A0
trace_x_irq:
    ldr r0, [r5, #20]
    ldr r6, =0x48000400
    ldr r4, =0x20000184
    push {r0-r3}
    lsls r1, r0, #20
    bpl x_irq_return
    ldr r2, =TRACE_RAM
    ldrh r1, [r2]
    adds r1, #1
    strh r1, [r2]
    strh r0, [r2, #10]
    ldr r3, =0x48000000
    ldr r1, [r3, #16]
    strh r1, [r2, #6]
    strh r1, [r2, #12]
    ldr r1, [r6, #16]
    strh r1, [r2, #8]
    strh r1, [r2, #14]
    ldr r1, [r3]
    lsls r1, #18
    lsrs r1, #30
    strb r1, [r2, #18]
    ldr r3, =0x2000031F
    ldrb r1, [r3]
    strb r1, [r2, #17]
    ldrb r1, [r4]
    cmp r1, #0
    beq x_irq_native
    movs r1, #2
    b x_irq_cause
x_irq_native:
    movs r1, #1
x_irq_cause:
    strb r1, [r2, #16]
    ldr r1, [r5]
    lsls r1, #25
    lsrs r1, #31
    ldr r3, [r5, #12]
    lsls r3, #25
    lsrs r3, #30
    movs r0, #2
    ands r3, r0
    orrs r1, r3
    ldr r3, [r5, #8]
    lsls r3, #25
    lsrs r3, #29
    movs r0, #4
    ands r3, r0
    orrs r1, r3
    strb r1, [r2, #19]
    movs r1, #0
    strh r1, [r2, #20]
    strh r1, [r2, #22]
    strh r1, [r2, #24]
x_irq_return:
    pop {r0-r3}
    bx lr
.ltorg

.org 0x250
trace_release_gpioa:
    cmp r0, #0
    beq release_q_only
    lsls r3, r0, #25
    bmi release_x_only
    movs r2, #11
    b trace_release
release_q_only:
    movs r2, #9
    b trace_release
release_x_only:
    movs r2, #10
    b trace_release
trace_release_other:
    movs r0, #0
trace_release:
    ldr r3, =TRACE_RAM
    strh r0, [r3, #24]
    strh r1, [r3, #22]
    ldrb r1, [r3, #19]
    movs r0, #24
    orrs r1, r0
    strb r1, [r3, #19]
    b trace_end
trace_block:
    ldr r3, =TRACE_RAM
trace_end:
    strb r2, [r3, #16]
    ldr r0, [r7, #16]
    strh r0, [r3, #12]
    ldr r0, [r6, #16]
    strh r0, [r3, #14]
    ldr r0, [r5, #20]
    strh r0, [r3, #20]
    ldr r0, =0x08002F8F
    bx r0
.ltorg

.org 0x2D0
trace_quench:
    push {r1-r3}
    ldr r0, [r5, #20]
    lsls r1, r0, #25
    bpl quench_continue
    ldr r2, =TRACE_RAM
    ldrh r1, [r2, #4]
    adds r1, #1
    strh r1, [r2, #4]
    strh r0, [r2, #28]
    ldr r3, =0x48000000
    ldr r1, [r3, #16]
    strh r1, [r2, #26]
quench_continue:
    pop {r1-r3}
    b quench_logic
.ltorg

.org 0x320
append_rx:
    uxtb r0, r0
    lsls r1, #8
    orrs r0, r1
    ldr r2, =TRACE_RAM
    ldrh r3, [r2, #2]
    push {r3}
    lsls r3, #27
    lsrs r3, #26
    adds r3, #32
    strh r0, [r2, r3]
    pop {r3}
    adds r3, #1
    strh r3, [r2, #2]
    ldrb r3, [r2, #30]
    cmp r3, #32
    blo increment_retained
    movs r3, #1
    strb r3, [r2, #31]
    bx lr
increment_retained:
    adds r3, #1
    strb r3, [r2, #30]
    bx lr
.ltorg

.org 0x360
trace_parser_rx:
    ldr r0, [r0, #12]
    ldr r4, =0x200001AC
    push {r0-r3, r4, lr}
    ldrb r1, [r4, #3]
    bl append_rx
    pop {r0-r3, r4, pc}
.ltorg

.org 0x384
trace_irq_flush:
    ldr r1, [r0, #8]
    lsls r1, #31
    bpl flush_without_rx
    ldr r1, [r0, #12]
    ldr r0, [r0, #8]
    push {r0-r3, r4, lr}
    mov r0, r1
    movs r1, #0xFA
    bl append_rx
    pop {r0-r3, r4, pc}
flush_without_rx:
    ldr r1, [r0, #12]
    ldr r0, [r0, #8]
    bx lr

.org 0x3A8
trace_hal_word:
    ldr r1, [r1, #12]
    ldr r2, [r0, #64]
    push {r0-r3, r4, lr}
    mov r4, r1
    b append_hal_word

.org 0x3D0
trace_hal_fifo:
    ldr r2, [r2, #12]
    strh r2, [r3]
    push {r0-r3, r4, lr}
    mov r4, r2
append_hal_word:
    ldr r1, [r0]
    ldr r2, =0x40013000
    cmp r1, r2
    bne hal_word_return
    mov r0, r4
    movs r1, #0xFC
    bl append_rx
    lsrs r0, r4, #8
    movs r1, #0xFD
    bl append_rx
hal_word_return:
    pop {r0-r3, r4, pc}
.ltorg

.org 0x3F8
trace_hal_byte:
    ldrb r2, [r2, #12]
    strb r2, [r3]
    push {r0-r3, r4, lr}
    ldr r0, [r0]
    ldr r1, =0x40013000
    cmp r0, r1
    bne hal_byte_return
    mov r0, r2
    movs r1, #0xFB
    bl append_rx
hal_byte_return:
    pop {r0-r3, r4, pc}
.ltorg
"""

TRACE_LATE_ASM = """
.org 0xA00
late_tim14:
    push {r4, lr}
    ldr r3, =0x08007849
    blx r3
    bl late_sample
    pop {r4, pc}

late_start:
    push {r3-r7, lr}
    ldr r4, =TRACE_RAM
    bl late_timer_off
    ldrb r0, [r4, #19]
    movs r1, #128
    orrs r0, r1
    ldrh r1, [r4, #10]
    lsrs r1, #1
    movs r2, #32
    ands r1, r2
    orrs r0, r1
    strb r0, [r4, #19]
    movs r0, #0
    mvns r0, r0
    strh r0, [r4, #20]
    strh r0, [r4, #22]
    strh r0, [r4, #26]
    strh r0, [r4, #28]
    ldrb r0, [r4, #17]
    lsrs r0, #6
    cmp r0, #2
    bne late_start_end

    ldr r5, =0x40021000
    ldr r0, [r5, #24]
    movs r6, #1
    lsls r6, #18
    tst r0, r6
    bne late_unavailable
    ldr r0, =0x200002e0
    ldr r7, [r0]
    mov r0, r7
    ldr r2, =32000000
    movs r3, #32
    movs r1, #0
late_divide_hz:
    cmp r0, r2
    blo late_divide_next
    subs r0, r2
    orrs r1, r3
late_divide_next:
    lsrs r2, #1
    lsrs r3, #1
    bne late_divide_hz
    cmp r0, #0
    bne late_unavailable
    cmp r1, #8
    blo late_unavailable
    cmp r1, #48
    bhi late_unavailable
    ldr r0, [r5, #4]
    lsls r0, #21
    lsrs r0, #29
    str r0, [r4, #100]
    cmp r0, #4
    bls late_clock_ready
    subs r0, #4
    mov r2, r1
    lsrs r1, r0
    mov r3, r1
    lsls r3, r0
    cmp r3, r2
    bne late_unavailable
late_clock_ready:
    str r7, [r4, #96]
    ldr r0, [r5, #24]
    orrs r0, r6
    str r0, [r5, #24]
    ldr r0, [r5, #24]
    ldr r2, =0x40014800
    movs r0, #0
    str r0, [r2]
    str r0, [r2, #12]
    subs r1, #1
    str r1, [r2, #40]
    mvns r1, r0
    uxth r1, r1
    str r1, [r2, #44]
    movs r1, #1
    str r1, [r2, #20]
    str r0, [r2, #16]
    str r0, [r2, #36]
    str r1, [r2]
    movs r0, #11
    b late_start_state
late_unavailable:
    movs r0, #8
late_start_state:
    bl late_state_store
late_start_end:
    pop {r3-r7, pc}
.ltorg

late_timer_off:
    ldr r0, [r4, #96]
    cmp r0, #0
    beq late_timer_off_end
    movs r0, #0
    str r0, [r4, #96]
    ldr r1, =0x40014800
    str r0, [r1]
    ldr r1, =0x40021000
    ldr r0, [r1, #24]
    movs r2, #1
    lsls r2, #18
    bics r0, r2
    str r0, [r1, #24]
late_timer_off_end:
    bx lr

late_state_store:
    lsls r0, #4
    ldrb r1, [r4, #18]
    movs r2, #3
    ands r1, r2
    orrs r0, r1
    strb r0, [r4, #18]
    bx lr

late_assert:
    push {r0-r4, lr}
    ldr r4, =TRACE_RAM
    ldr r0, [r4, #96]
    cmp r0, #0
    beq late_assert_end
    ldr r0, =0x40014800
    ldrh r0, [r0, #36]
    strh r0, [r4, #22]
    movs r0, #1
    bl late_state_store
late_assert_end:
    pop {r0-r4, pc}

late_cancel:
    push {r0-r4, lr}
    mov r4, r3
    movs r0, #0
    bl late_state_store
    bl late_timer_off
    pop {r0-r4, pc}

late_release:
    push {r0-r4, lr}
    mov r4, r3
    ldr r0, [r4, #96]
    cmp r0, #0
    beq late_release_end
    ldr r0, =0x40014800
    ldrh r0, [r0, #36]
    strh r0, [r4, #26]
    strh r0, [r4, #28]
    cmp r2, #9
    beq late_release_q_low
    cmp r2, #11
    beq late_release_q_high
    cmp r2, #12
    bne late_release_end
    movs r0, #7
    b late_release_stop
late_release_q_low:
    strh r0, [r4, #20]
    movs r0, #2
    b late_release_stop
late_release_q_high:
    strh r0, [r4, #20]
    movs r0, #3
late_release_stop:
    bl late_state_store
    bl late_timer_off
late_release_end:
    pop {r0-r4, pc}

late_pending_at_release:
    push {r1-r2}
    movs r1, #64
    tst r0, r1
    beq late_pending_at_release_end
    ldrb r2, [r3, #19]
    orrs r2, r1
    strb r2, [r3, #19]
late_pending_at_release_end:
    pop {r1-r2}
    bx lr
.ltorg

late_sample:
    push {r4, lr}
    ldr r4, =TRACE_RAM
    ldrb r0, [r4, #19]
    movs r1, #128
    tst r0, r1
    bne late_sample_abi
    orrs r0, r1
    strb r0, [r4, #19]
late_sample_abi:
    ldr r1, [r4, #96]
    cmp r1, #0
    beq late_sample_end
    ldrb r0, [r4, #18]
    lsrs r0, #4
    cmp r0, #1
    beq late_sample_validate
    movs r0, #0
    b late_sample_stop
late_sample_validate:
    ldr r0, =0x200002e0
    ldr r0, [r0]
    cmp r0, r1
    bne late_sample_invalid
    ldr r0, =0x40021000
    ldr r0, [r0, #4]
    lsls r0, #21
    lsrs r0, #29
    ldr r1, [r4, #100]
    cmp r0, r1
    bne late_sample_invalid
    ldr r0, =0x40014800
    ldr r1, [r0, #16]
    lsls r1, #31
    bmi late_sample_invalid
    ldrh r0, [r0, #36]
    ldr r1, =20000
    cmp r0, r1
    bhs late_sample_expired
    ldr r1, =0x48000410
    ldr r1, [r1]
    lsls r1, #23
    bmi late_sample_invalid
    ldr r1, =0x48000000
    ldr r2, [r1]
    lsls r2, #18
    lsrs r2, #30
    bne late_sample_invalid
    ldr r2, =0x40010400
    ldr r3, [r2]
    lsls r3, #25
    bmi late_sample_invalid
    strh r0, [r4, #28]
    ldr r1, [r1, #16]
    lsls r3, r1, #25
    bpl late_sample_level

    /* A pending bit after PB7 release is useful only if it was clean at both
       earlier observations and the line is still set to falling only. */
    movs r3, #64
    ldrh r1, [r4, #10]
    tst r1, r3
    bne late_sample_end
    ldrb r1, [r4, #19]
    tst r1, r3
    bne late_sample_end
    ldr r1, [r2, #8]
    tst r1, r3
    bne late_sample_end
    ldr r1, [r2, #12]
    tst r1, r3
    beq late_sample_end
    ldr r1, [r2, #20]
    tst r1, r3
    beq late_sample_end
    ldr r1, =0x48000010
    ldr r1, [r1]
    movs r2, #9
    b late_sample_found
late_sample_level:
    movs r2, #4
late_sample_found:
    strh r0, [r4, #20]
    lsls r1, #20
    bpl late_sample_found_state
    adds r2, #1
late_sample_found_state:
    mov r0, r2
    b late_sample_stop
late_sample_expired:
    strh r0, [r4, #28]
    movs r0, #6
    b late_sample_stop
late_sample_invalid:
    movs r0, #7
late_sample_stop:
    bl late_state_store
    bl late_timer_off
late_sample_end:
    pop {r4, pc}
.ltorg
"""

def trace_late_assembly(*, stable=False, latch=False, split_fttl=False):
    source = TRACE_LATE_ASM
    if split_fttl:
        # GPIOB.IDR was captured at the X edge before the route selector runs.
        source = source.replace(
            "    bne late_start_end\n\n",
            "    bne late_start_end\n    ldrh r0, [r4, #8]\n"
            "    lsls r0, #23\n    bmi late_start_end\n\n",
        )
    if not stable:
        return source

    # Load PSC with a software update, but let only a counter overflow set
    # UIF. A software update can assert UIF after the adjacent status clear.
    source = source.replace(
        "    movs r0, #0\n    str r0, [r2]\n    str r0, [r2, #12]",
        "    movs r0, #0\n    movs r3, #4\n    str r3, [r2]\n    str r0, [r2, #12]",
    ).replace(
        "    str r0, [r2, #36]\n    str r1, [r2]",
        "    str r0, [r2, #36]\n    adds r1, #4\n    str r1, [r2]",
    ).replace(
        "    cmp r2, #12\n    bne late_release_end\n    movs r0, #7",
        "    cmp r2, #12\n    bne late_release_end\n    movs r0, #7\n    bl late_record_invalidation",
    )
    for instruction, cause in (
        ("bne", "core"), ("bne", "apb"), ("bmi", "overflow"),
        ("bmi", "mount"), ("bne", "pin_mode"), ("bmi", "exti"),
    ):
        source = source.replace(
            f"    {instruction} late_sample_invalid\n", f"    {instruction} late_invalid_{cause}\n", 1,
        )
    source = source.replace(
        "late_sample_invalid:\n    movs r0, #7\n",
        """late_invalid_core:
    movs r0, #1
    b late_sample_invalid
late_invalid_apb:
    movs r0, #2
    b late_sample_invalid
late_invalid_overflow:
    movs r0, #3
    b late_sample_invalid
late_invalid_mount:
    movs r0, #4
    b late_sample_invalid
late_invalid_pin_mode:
    movs r0, #5
    b late_sample_invalid
late_invalid_exti:
    movs r0, #6
late_sample_invalid:
    bl late_record_invalidation
""",
    ).replace(
        "late_sample_end:\n    pop {r4, pc}\n",
        """late_sample_end:
    pop {r4, pc}

late_record_invalidation:
    lsls r0, #12
    ldrh r1, [r4, #24]
    orrs r0, r1
    strh r0, [r4, #24]
    movs r0, #7
    bx lr
""",
    )
    if not latch:
        return source
    source = source.replace(
        "late_timer_off:\n", "late_timer_off:\n    push {r4, lr}\n    bl latch_restore\n",
    ).replace(
        "late_timer_off_end:\n    bx lr", "late_timer_off_end:\n    pop {r4, pc}",
    ).replace(
        "    ldrb r1, [r4, #18]\n    movs r2, #3", "    ldrb r1, [r4, #18]\n    movs r2, #15",
    ).replace(
        "    beq late_assert_end\n", "    beq late_assert_end\n    bl latch_arm\n",
    ).replace(
        "late_release_stop:\n    bl late_state_store",
        "late_release_stop:\n    cmp r0, #3\n    bhi late_release_finalize\n"
        "    ldr r1, [r7, #16]\n    bl late_record_gpio\nlate_release_finalize:\n    bl late_state_store",
    ).replace(
        "late_sample_found:\n    strh r0, [r4, #20]",
        "late_sample_found:\n    bl late_record_gpio\n    strh r0, [r4, #20]",
    ).replace(
        "late_sample_expired:\n    strh r0, [r4, #28]",
        "late_sample_expired:\n    strh r0, [r4, #28]\n"
        "    ldr r1, =0x48000010\n    ldr r1, [r1]\n    bl late_record_gpio",
    ).replace(
        "    bmi late_invalid_exti\n    strh r0, [r4, #28]",
        "    bmi late_invalid_exti\n    bl latch_coverage\n    cmp r3, #0\n"
        "    beq late_invalid_latch\n    strh r0, [r4, #28]",
    ).replace(
        "late_sample_invalid:\n    bl late_record_invalidation",
        "    b late_sample_invalid\nlate_invalid_latch:\n    movs r0, #8\n"
        "late_sample_invalid:\n    bl late_record_invalidation",
    )
    start = source.index("    /* A pending bit after PB7 release")
    end = source.index("late_sample_found:\n", start)
    return source[:start] + """    bl latch_take_periodic
    cmp r3, #0
    beq late_sample_end
    ldr r1, =0x48000010
    ldr r1, [r1]
    movs r2, #9
    b late_sample_found
late_sample_level:
    bl latch_take_periodic
    movs r2, #4
""" + source[end:]

def extend_stop_observation(source):
    """Keep the fine active timing, then observe passively with a slower TIM17."""
    from godox_x5n_q_probe import replace_probe_site

    for old, new in (
        ("    bl late_timer_off\n    ldrb r0, [r4, #19]",
         "    bl late_timer_off\n    bl stop_long_reset\n    ldrb r0, [r4, #19]"),
        ("    ldrh r0, [r0, #36]\n    ldr r1, =20000\n",
         "    bl stop_long_elapsed\n    ldr r1, =2000000\n"),
        ("    beq late_invalid_latch\n    strh r0, [r4, #28]\n",
         "    beq late_invalid_latch\n"),
        ("    bl latch_take_periodic\n    cmp r3, #0\n    beq late_sample_end\n",
         "    bl latch_take_periodic\n    cmp r3, #0\n    bne late_sample_pending\n"
         "    bl stop_long_slow_clock\n    b late_sample_end\nlate_sample_pending:\n"),
        ("late_sample_found:\n    bl late_record_gpio\n    strh r0, [r4, #20]",
         "late_sample_found:\n    bl late_record_gpio\n    bl stop_long_store_q\n"
         "    strh r0, [r4, #20]\n    strh r0, [r4, #28]"),
        ("late_sample_expired:\n    strh r0, [r4, #28]",
         "late_sample_expired:\n    bl latch_take_periodic\n    bl stop_long_store_timeout\n"
         "    strh r0, [r4, #28]"),
        ("    bhs latch_shared_end\n    strh r0, [r4, #20]",
         "    bhs latch_shared_end\n    bl stop_long_store_q\n    strh r0, [r4, #20]"),
        (".org 0x2D0\n", STOP_LONG_RESET_ASM + "\n.org 0x2D0\n"),
        (".org 0x900\n", STOP_LONG_CLOCK_ASM + "\n.org 0x900\n"),
    ):
        if "=20000\n" in old:
            if source.count(old) != 2:
                raise ValueError("unexpected X5 N long STOP clock read sites")
            source = source.replace(old, new)
        else:
            source = replace_probe_site(source, old, new)
    return source

STOP_LONG_RESET_ASM = """
.org 0x2A0
stop_long_reset:
    movs r0, #0
    str r0, [r4, #124]
    mov r1, r4
    adds r1, #96
    ldrb r2, [r1]
    cmp r2, #0xaa
    bne stop_long_reset_end
    stmia r1!, {r0}
    str r0, [r1]
stop_long_reset_end:
    bx lr
"""

STOP_LONG_CLOCK_ASM = """
.org 0x888
stop_long_elapsed:
    ldrh r0, [r0, #36]
    ldr r1, [r4, #124]
    cmp r1, #0
    beq stop_long_elapsed_end
    lsls r0, #5
    adds r0, r1
stop_long_elapsed_end:
    bx lr

stop_long_slow_clock:
    ldr r1, [r4, #124]
    cmp r1, #0
    bne stop_long_slow_end
    ldr r1, =20000
    cmp r0, r1
    blo stop_long_slow_end
    ldr r2, =0x40014800
    movs r1, #4
    str r1, [r2]
    ldrh r0, [r2, #36]
    str r0, [r4, #124]
    ldrh r0, [r2, #40]
    adds r0, #1
    lsls r0, #5
    subs r0, #1
    str r0, [r2, #40]
    movs r0, #1
    str r0, [r2, #20]
    subs r0, #1
    str r0, [r2, #16]
    str r0, [r2, #36]
    adds r1, #1
    str r1, [r2]
stop_long_slow_end:
    bx lr

stop_long_store_q:
    mov r3, r0
    b stop_long_store
stop_long_store_timeout:
    movs r3, #0
    mvns r3, r3
stop_long_store:
    push {r0-r2}
    mov r2, r4
    adds r2, #96
    ldr r1, =0x01aa
    strh r1, [r2]
    strh r3, [r2, #2]
    lsrs r3, #16
    strb r3, [r2, #4]
    strb r0, [r2, #5]
    lsrs r0, #8
    strh r0, [r2, #6]
    pop {r0-r2}
    bx lr
.ltorg
"""

TRACE_LATCH_ASM = """
.org 0x430
latch_valid:
    ldr r2, =0x40010400
    ldr r0, [r2]
    lsls r0, #25
    bmi latch_invalid
    ldr r0, [r2, #4]
    lsls r0, #25
    bmi latch_invalid
    ldr r0, =0x40021018
    ldr r0, [r0]
    lsls r0, #31
    bpl latch_invalid
    ldr r0, =0x4001000c
    ldr r0, [r0]
    lsls r0, #20
    lsrs r0, #28
    bne latch_invalid
    ldr r0, =0x48000000
    ldr r0, [r0]
    lsls r0, #18
    lsrs r0, #30
    bne latch_invalid
    movs r0, #1
    bx lr
latch_invalid:
    movs r0, #0
    bx lr

latch_arm:
    push {r0-r4, lr}
    bl latch_valid
    cmp r0, #0
    beq latch_arm_end
    movs r3, #64
    ldr r0, [r2, #8]
    tst r0, r3
    bne latch_arm_end
    ldr r0, [r2, #20]
    tst r0, r3
    bne latch_arm_end
    ldr r0, =0x48000010
    ldr r0, [r0]
    tst r0, r3
    beq latch_arm_end
    ldr r0, [r2, #12]
    movs r1, #1
    tst r0, r3
    bne latch_arm_record
    orrs r0, r3
    str r0, [r2, #12]
    ldr r0, [r2, #12]
    tst r0, r3
    beq latch_arm_end
    movs r1, #2
latch_arm_record:
    str r1, [r4, #104]
    ldrb r0, [r4, #18]
    movs r1, #4
    orrs r0, r1
    strb r0, [r4, #18]
latch_arm_end:
    pop {r0-r4, pc}

latch_restore:
    push {r4, lr}
    ldr r0, [r4, #104]
    movs r1, #0
    str r1, [r4, #104]
    cmp r0, #2
    bne latch_restore_end
    bl latch_valid
    cmp r0, #0
    beq latch_restore_end
    ldr r0, [r2, #12]
    movs r1, #64
    bics r0, r1
    str r0, [r2, #12]
latch_restore_end:
    pop {r4, pc}

latch_configured:
    push {r4, lr}
    ldr r0, =0x2000031f
    ldrb r0, [r0]
    lsls r0, #24
    bpl latch_not_configured
    ldr r0, =0x48000410
    ldr r0, [r0]
    lsls r0, #23
    bmi latch_not_configured
    bl latch_valid
    cmp r0, #0
    beq latch_configured_end
    movs r3, #64
    ldr r1, [r2, #8]
    tst r1, r3
    bne latch_not_configured
    ldr r1, [r2, #12]
    tst r1, r3
    beq latch_not_configured
    pop {r4, pc}
latch_not_configured:
    movs r0, #0
latch_configured_end:
    pop {r4, pc}

latch_coverage:
    push {r0-r2, lr}
    ldr r0, [r4, #104]
    cmp r0, #0
    beq latch_level_only
    bl latch_configured
    mov r3, r0
    pop {r0-r2, pc}
latch_level_only:
    movs r3, #1
    pop {r0-r2, pc}

latch_pending:
    push {r4, lr}
    ldr r0, [r4, #104]
    cmp r0, #0
    beq latch_pending_end
    bl latch_configured
    cmp r0, #0
    beq latch_pending_end
    movs r3, #64
    ldr r1, [r2, #16]
    tst r1, r3
    bne latch_no_pending
    ldr r1, [r2, #20]
    tst r1, r3
    beq latch_no_pending
    ldr r0, [r4, #104]
    pop {r4, pc}
latch_no_pending:
    movs r0, #0
latch_pending_end:
    pop {r4, pc}

latch_take_periodic:
    push {r0-r2, lr}
    bl latch_pending
    cmp r0, #2
    bne latch_periodic_result
    movs r1, #64
    str r1, [r2, #20]
latch_periodic_result:
    mov r3, r0
    pop {r0-r2, pc}

latch_shared:
    push {r0-r4, lr}
    ldr r4, =TRACE_RAM
    ldrb r0, [r4, #18]
    lsrs r0, #4
    cmp r0, #1
    bne latch_shared_end
    bl latch_pending
    cmp r0, #0
    beq latch_shared_end
    ldr r0, =0x200002e0
    ldr r0, [r0]
    ldr r1, [r4, #96]
    cmp r0, r1
    bne latch_shared_end
    ldr r0, =0x40021000
    ldr r0, [r0, #4]
    lsls r0, #21
    lsrs r0, #29
    ldr r1, [r4, #100]
    cmp r0, r1
    bne latch_shared_end
    ldr r0, =0x40014800
    ldr r1, [r0, #16]
    lsls r1, #31
    bmi latch_shared_end
    ldrh r0, [r0, #36]
    ldr r1, =20000
    cmp r0, r1
    bhs latch_shared_end
    strh r0, [r4, #20]
    strh r0, [r4, #28]
    ldrb r0, [r4, #18]
    movs r1, #8
    orrs r0, r1
    strb r0, [r4, #18]
    ldr r1, =0x48000010
    ldr r1, [r1]
    bl late_record_gpio
    movs r0, #9
    lsls r1, #20
    bpl latch_shared_state
    adds r0, #1
latch_shared_state:
    bl late_state_store
    bl late_timer_off
latch_shared_end:
    pop {r0-r4, pc}

/* Offset 10 otherwise holds the EXTI pending word at X. Flags byte 19 bit5
   preserves its Q bit. Marker bit10 in the release sample identifies a
   terminal GPIOA sample instead, even while BB is a stale peer version. */
late_record_gpio:
    push {r2, r3}
    strh r1, [r4, #10]
    ldrh r2, [r4, #24]
    movs r3, #1
    lsls r3, #10
    orrs r2, r3
    strh r2, [r4, #24]
    pop {r2, r3}
    bx lr
.ltorg
"""
