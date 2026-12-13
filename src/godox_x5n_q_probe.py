"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""
from godox_x5n_trace import TRACE_RAM

Q_PROBE_WIRE = TRACE_RAM + 96

Q_PROBE_TAG = 0xA9

Q_PROBE_PHASE_MS = 6000

Q_PROBE_CLOCK = 0x200002DC  # Native HAL millisecond count advanced by SysTick.

Q_PROBE_ENTRY = 0x5E0

Q_PROBE_REPAIR_ENTRY = 0x154

Q_PROBE_REPAIR_HOOK = (0x4836, Q_PROBE_REPAIR_ENTRY, "fdf74dfa")

def replace_probe_site(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"unexpected BB08 probe insertion site {old!r}")
    return source.replace(old, new, 1)

def add_q_probe(source, *, probe_q_repair=False, long_stop=False):
    for old, new in ((104, 112), (100, 108), (96, 104)):
        source = source.replace(f"[r4, #{old}]", f"[r4, #{new}]")
    source = replace_probe_site(
        source,
        "diag_advertisement:\n    ldrb",
        "diag_advertisement:\n    push {r4, lr}\n    ldrb",
    )
    source = replace_probe_site(
        source,
        "    ldr r0, =0x20000183\n    bx lr",
        "    ldr r0, =0x20000183\n    pop {r4, pc}",
    )
    source = replace_probe_site(
        source,
        "    strb r2, [r3, #2]\n    lsls r1, #25",
        "    strb r2, [r3, #2]\n    bl q_probe_command\n    lsls r1, #25",
    )
    source = replace_probe_site(
        source,
        "    cmp r5, #0\n    bne diag_return_from_poll\n    bl diag_flush",
        "    cmp r5, #0\n    beq q_probe_poll_ok\n    bl q_probe_invalidate\n"
        "    b diag_return_from_poll\nq_probe_poll_ok:\n    bl diag_flush",
    )
    source = replace_probe_site(
        source,
        "    bpl x_irq_return\n    ldr r2, =",
        "    bpl x_irq_return\n    bl q_probe_x_abort\n    ldr r2, =",
    )
    source = replace_probe_site(
        source,
        "    blx r3\n    bl late_sample",
        "    blx r3\n    bl q_probe_tick\n    bl late_sample",
    )
    source = replace_probe_site(source, ".org 0x700", Q_PROBE_STEP_ASM + "\n.org 0x700")
    source = replace_probe_site(source, ".org 0xA00", Q_PROBE_IO_ASM + "\n.org 0xA00")
    if probe_q_repair:
        source = replace_probe_site(source, ".org 0x1A0", Q_PROBE_KEEP_PULL_ASM + "\n.org 0x1A0")
        source = replace_probe_site(source, ".org 0x700", Q_PROBE_APPLY_PULL_ASM + "\n.org 0x700")
    source += Q_PROBE_ABORT_ASM
    if long_stop:
        # An AA report has its own version byte, never a bias-probe phase.
        source = replace_probe_site(
            source, "    cpsid i\n    ldrb r6, [r4, #1]\n",
            "    cpsid i\n    ldr r0, [r4, #8]\n    cmp r0, #0\n"
            "    bne q_probe_return\n    ldrb r6, [r4, #1]\n"
            "    ldrb r0, [r4]\n    cmp r0, #0xaa\n    bne q_probe_decode_phase\n"
            "    movs r6, #0\nq_probe_decode_phase:\n",
        )
        source = replace_probe_site(
            source, "    ldrb r6, [r4, #1]\n    lsls r6, #28\n    lsrs r6, #28\n"
            "    subs r0, r6, #1\n",
            "    ldrb r0, [r4]\n    cmp r0, #0xa9\n    bne q_probe_x_done\n"
            "    ldrb r6, [r4, #1]\n    lsls r6, #28\n    lsrs r6, #28\n"
            "    subs r0, r6, #1\n",
        )
        source = replace_probe_site(source, ".org 0x5e0\n", ".org 0x5e4\n")
        source = replace_probe_site(source, ".org 0x6CC\n", ".org 0x6E0\n")
        # Leave space for the long-window sampler before the last veneer.
        source = replace_probe_site(source, ".org 0xC98\n", ".org 0xCB0\n")
        source, restore = source.split("\nq_probe_restore:\n", 1)
        source = replace_probe_site(
            source, ".org 0x320\n", ".org 0x2F4\nq_probe_restore:\n" + restore + "\n.org 0x320\n",
        ) + "\n.ltorg\n"
    return source

Q_PROBE_KEEP_PULL_ASM = f"""
.org {Q_PROBE_REPAIR_ENTRY:#x}
q_probe_keep_pull:
    push {{r4-r6, lr}}
    mrs r4, primask
    cpsid i
    ldr r2, ={Q_PROBE_WIRE:#x}
    ldrb r3, [r2, #24]
    lsls r3, #31
    bpl q_probe_stock_pull
    ldrb r2, [r2, #1]
    lsls r3, r2, #28
    lsrs r3, #28
    cmp r3, #2
    beq q_probe_check_pull
    cmp r3, #4
    bne q_probe_stock_pull
q_probe_check_pull:
    ldr r3, [r0]
    lsls r3, #18
    lsrs r3, #30
    bne q_probe_stock_pull
    ldr r3, [r0, #16]
    lsls r3, #20
    bpl q_probe_stock_pull
    ldr r3, [r0, #12]
    lsls r3, #18
    lsrs r3, #30
    lsrs r2, #6
    cmp r3, r2
    bne q_probe_stock_pull
    str r3, [r1, #8]
    b q_probe_apply_owned_pull
q_probe_stock_pull:
    b q_probe_apply_native_pull
.ltorg
"""

Q_PROBE_APPLY_PULL_ASM = """
.org 0x6CC
q_probe_apply_owned_pull:
    ldr r2, =0x08003CD5
    blx r2
    msr primask, r4
    pop {r4-r6, pc}
q_probe_apply_native_pull:
    msr primask, r4
    ldr r2, =0x08003CD5
    mov r12, r2
    pop {r4-r6}
    pop {r2}
    mov lr, r2
    bx r12
.ltorg
"""

Q_PROBE_STEP_ASM = f"""
.org {Q_PROBE_ENTRY:#x}
q_probe_tick:
    push {{r4-r7, lr}}
    ldr r4, ={Q_PROBE_WIRE:#x}
    ldr r5, =0x48000000
    mrs r7, primask
    cpsid i
    ldrb r6, [r4, #1]
    lsls r6, #28
    lsrs r6, #28
    ldrb r0, [r4, #24]
    subs r1, r6, #1
    cmp r1, #3
    bls q_probe_active
    cmp r0, #3
    bne q_probe_return
    movs r0, #1
    strb r0, [r4, #24]
    movs r0, #0xff
    strb r0, [r4, #1]
    movs r0, #0
    mvns r0, r0
    strh r0, [r4, #2]
    str r0, [r4, #4]
    movs r0, #{Q_PROBE_TAG}
    strb r0, [r4]
    bl q_probe_guard
    cmp r0, #0
    beq q_probe_rejected
    bl q_probe_read_pull
    cmp r0, #3
    beq q_probe_rejected
    lsls r0, #4
    strb r0, [r4, #1]
    ldrh r0, [r5, #16]
    strh r0, [r4, #2]
    movs r6, #1
    b q_probe_publish
q_probe_rejected:
    movs r6, #7
    b q_probe_publish
q_probe_active:
    lsls r0, #31
    bpl q_probe_cancel
    bl q_probe_guard
    cmp r0, #0
    beq q_probe_cancel
    bl q_probe_read_pull
    ldrb r1, [r4, #1]
    lsrs r1, #6
    cmp r0, r1
    bne q_probe_cancel
    ldr r0, ={Q_PROBE_CLOCK:#x}
    ldr r0, [r0]
    ldr r1, [r4, #20]
    subs r0, r0, r1
    ldr r1, ={Q_PROBE_PHASE_MS}
    cmp r0, r1
    blo q_probe_return
    ldrh r0, [r5, #16]
    lsls r1, r6, #31
    bpl q_probe_weak_end
    cmp r6, #1
    beq q_probe_baseline_end
    strh r0, [r4, #6]
    b q_probe_weak_start
q_probe_baseline_end:
    strh r0, [r4, #2]
q_probe_weak_start:
    bl q_probe_alternate
    bl q_probe_set_pull
    b q_probe_advance
q_probe_weak_end:
    strh r0, [r4, #4]
    bl q_probe_restore
q_probe_advance:
    adds r6, #1
    b q_probe_publish
q_probe_cancel:
    bl q_probe_restore
    movs r6, #6
q_probe_publish:
    ldr r0, ={Q_PROBE_CLOCK:#x}
    ldr r0, [r0]
    str r0, [r4, #20]
    bl q_probe_read_pull
    lsls r0, #6
    ldrb r1, [r4, #1]
    movs r2, #0x30
    ands r1, r2
    orrs r0, r1
    orrs r0, r6
    strb r0, [r4, #1]
q_probe_return:
    msr primask, r7
    pop {{r4-r7, pc}}

q_probe_alternate:
    ldrb r0, [r4, #1]
    lsls r0, #26
    lsrs r0, #30
    subs r0, #2
    beq q_probe_alternate_done
    movs r0, #2
q_probe_alternate_done:
    bx lr

q_probe_invalidate:
    ldr r1, ={Q_PROBE_WIRE + 24:#x}
    movs r0, #0
    strb r0, [r1]
    bx lr
.ltorg
"""

Q_PROBE_IO_ASM = f"""
.org 0x984
q_probe_command:
    push {{r0, r2, r3, lr}}
    ldr r3, ={Q_PROBE_WIRE + 24:#x}
    movs r0, #0
    cmp r2, #0
    beq q_probe_command_write
    lsls r0, r1, #25
    bpl q_probe_command_low
    movs r0, #64
    bics r1, r0
    ldrb r0, [r3]
    movs r2, #1
    orrs r0, r2
    b q_probe_command_write
q_probe_command_low:
    movs r0, #2
q_probe_command_write:
    strb r0, [r3]
    pop {{r0, r2, r3, pc}}

q_probe_guard:
    push {{r1, lr}}
    bl latch_valid
    cmp r0, #0
    beq q_probe_guard_return
    ldr r0, [r5, #16]
    lsls r0, #20
    bpl q_probe_guard_fail
    ldr r0, =0x48000410
    ldr r0, [r0]
    lsls r0, #23
    bmi q_probe_guard_fail
    ldr r0, [r2, #8]
    ldr r1, [r2, #12]
    orrs r0, r1
    ldr r1, [r2, #20]
    orrs r0, r1
    lsls r0, #25
    bmi q_probe_guard_fail
    movs r0, #1
    pop {{r1, pc}}
q_probe_guard_fail:
    movs r0, #0
q_probe_guard_return:
    pop {{r1, pc}}

q_probe_read_pull:
    ldr r0, [r5, #12]
    lsls r0, #18
    lsrs r0, #30
    bx lr
q_probe_set_pull:
    ldr r1, [r5, #12]
    movs r2, #3
    lsls r2, #12
    bics r1, r2
    lsls r0, #12
    orrs r1, r0
    str r1, [r5, #12]
    bx lr
.ltorg
"""

Q_PROBE_ABORT_ASM = f"""
.org 0xC98
q_probe_x_abort:
    push {{r0-r7, lr}}
    mrs r7, primask
    cpsid i
    ldr r4, ={Q_PROBE_WIRE:#x}
    ldr r5, =0x48000000
    ldrb r6, [r4, #1]
    lsls r6, #28
    lsrs r6, #28
    subs r0, r6, #1
    cmp r0, #3
    bhi q_probe_x_done
    bl q_probe_restore
    bl q_probe_read_pull
    lsls r0, #6
    ldrb r1, [r4, #1]
    movs r2, #0x30
    ands r1, r2
    orrs r0, r1
    movs r1, #6
    orrs r0, r1
    strb r0, [r4, #1]
q_probe_x_done:
    msr primask, r7
    pop {{r0-r7, pc}}

q_probe_restore:
    push {{r7, lr}}
    lsls r0, r6, #31
    bmi q_probe_restore_done
    bl q_probe_alternate
    mov r7, r0
    bl q_probe_read_pull
    cmp r0, r7
    bne q_probe_restore_done
    ldrb r0, [r4, #1]
    lsls r0, #26
    lsrs r0, #30
    bl q_probe_set_pull
q_probe_restore_done:
    pop {{r7, pc}}
.ltorg
"""
