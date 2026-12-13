"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""
from godox_x5n_q_probe import replace_probe_site

from godox_x5n_wake_trace import CONTACT_HEAP_BASE

SPLIT_STATE = CONTACT_HEAP_BASE

SPLIT_HEAP_BASE = SPLIT_STATE + 8

SPLIT_START = 0xE1

SPLIT_STOP = 0xE2

SPLIT_CHECK = 0xA7

SPLIT_FIFO_ENTRY = 0x44

SPLIT_WAIT_ARG_ENTRY = 0x84

SPLIT_SHOT_ENTRY = 0x6B8

SPLIT_POLL_COUNT = 3600

SPLIT_WIRELESS_HOOKS = (
    (0x5932, SPLIT_FIFO_ENTRY, "02210848"),
    (0x5940, SPLIT_WAIT_ARG_ENTRY, "ff20f530"),
)

SPLIT_KEEP_AWAKE_HOOKS = ((0x48C6, 0x22, "05800120"),)

def add_split_wireless(source, *, keep_split_awake=False, split_mode_guard=False):
    """Use unused regions of the contact diagnostic image for split FTTL."""
    source = replace_probe_site(source, "    bmi stock_route\n", "    bmi split_entry\n")
    source = replace_probe_site(
        source, "cleanup:\n    b diag_finish_poll\n", "cleanup:\n    b split_status_latch\n"
    )
    selector = SPLIT_SELECT_ASM
    timeout = SPLIT_AWAKE_NATIVE_MODE_ASM
    shot = SPLIT_SHOT_ASM
    if split_mode_guard:
        if not keep_split_awake:
            raise ValueError("split profile guard requires the camera-detection build")
        # The detached +/- switch can change the native profile after the
        # last valid D0. X5's own LED code reads 0x2000014a & 3. Limit both
        # private TX and keep-awake to TTL, without destroying authorization
        # when the user temporarily switches to manual.
        selector = replace_probe_site(selector, "    b split_check_inputs\n", """    ldrb r3, [r2, #23]
    lsls r3, #30
    bne split_stock_path
    b split_check_inputs
""")
        # The extra check fits in 0x374..0x383. Move the original final
        # test into the unused bytes before 0x700. Both exits set Z for
        # split_awake_check_result, preserving manual sleep requests.
        before, after = timeout.split("    ldrb r1, [r0]\n")
        timeout = before + """    ldrb r1, [r0, #23]
    lsls r1, #30
    bne split_awake_check_result
    b split_awake_tx_and_dock
.ltorg
"""
        shot += """.org 0x6f4
split_awake_tx_and_dock:
    ldrb r1, [r0]
""" + after
    extensions = (
        ("0x60", SPLIT_ENTRY_AND_FIFO_ASM),
        ("0xA0", SPLIT_WAIT_ARG_ASM),
        ("0x100", SPLIT_STATUS_ASM),
        ("0x1A0", SPLIT_WAIT_RF_ASM),
        ("0x250", selector),
        ("0x320", SPLIT_RESTORE_ASM),
        ("0x360", SPLIT_DONE_ASM),
        ("0x3D0", SPLIT_POLL_ASM),
        ("0x430", SPLIT_INPUT_ASM),
        ("0x700", shot),
    )
    if keep_split_awake:
        extensions += (
            ("0x40", SPLIT_AWAKE_ENTRY_ASM),
            ("0x2D0", SPLIT_AWAKE_DETACH_ASM),
            ("0x384", timeout),
        )
    for next_region, extension in extensions:
        marker = f".org {next_region}\n"
        source = replace_probe_site(source, marker, extension + "\n" + marker)
    return source + SPLIT_SEND_ASM

SPLIT_AWAKE_ENTRY_ASM = f"""
.org 0x22
split_awake_timeout:
    strh r5, [r0]
    ldrb r0, [r6]
    ldr r1, ={SPLIT_STATE:#x}
    ldrb r1, [r1]
    lsls r1, #31
    bpl split_allow_native_sleep
    cmp r0, #0
    bne split_allow_native_sleep
    b split_awake_detached
split_allow_native_sleep:
    movs r0, #1
    bx lr
.ltorg
"""

SPLIT_AWAKE_DETACH_ASM = """
.org 0x2b4
split_awake_detached:
    ldr r0, =0x48000410
    ldr r0, [r0]
    lsls r0, #23
    bmi split_awake_check_mode
    b split_allow_native_sleep
split_awake_check_mode:
    b split_awake_native_mode
split_awake_check_result:
    beq split_skip_timeout
    b split_allow_native_sleep
split_skip_timeout:
    mov r0, lr
    adds r0, #4
    bx r0
.ltorg
"""

SPLIT_AWAKE_NATIVE_MODE_ASM = """
.org 0x374
split_awake_native_mode:
    ldr r0, =0x20000133
    ldrb r1, [r0]
    subs r1, #3
    ldrb r0, [r0, #16]
    orrs r0, r1
    b split_awake_check_result
.ltorg
"""

SPLIT_ENTRY_AND_FIFO_ASM = f"""
.org 0x40
split_entry:
    b split_select
.org {SPLIT_FIFO_ENTRY:#x}
split_fifo_args:
    ldr r0, ={SPLIT_STATE:#x}
    ldrb r1, [r0, #2]
    cmp r1, #0xd5
    bne split_native_fifo
    adds r0, #2
    movs r1, #4
    bx lr
split_native_fifo:
    movs r1, #2
    ldr r0, =0x20000189
    bx lr
.ltorg
"""

SPLIT_STATUS_ASM = f"""
.org 0xe8
split_status_latch:
    cmp r5, #0
    bne split_finish_poll
    ldr r1, =0x2000031f
    ldrb r2, [r1]
    lsrs r2, #7
    ldr r1, ={SPLIT_STATE:#x}
    strb r2, [r1]
split_finish_poll:
    b diag_finish_poll
.ltorg
"""

SPLIT_WAIT_ARG_ASM = f"""
.org {SPLIT_WAIT_ARG_ENTRY:#x}
split_wait_arg:
    ldr r2, ={SPLIT_STATE:#x}
    ldrb r2, [r2, #2]
    cmp r2, #0xd5
    beq split_wait_radio
    ldr r0, =500
    bx lr
.ltorg
"""

SPLIT_WAIT_RF_ASM = """
.org 0x16c
split_wait_radio:
    push {r4-r6, lr}
    ldr r6, =0x08008a71
    movs r4, #112
    movs r5, #0
split_radio_state:
    movs r0, #0x3d
    blx r6
    lsls r0, #25
    lsrs r0, #29
    beq split_radio_idle
    movs r5, #1
    b split_radio_again
split_radio_idle:
    cmp r5, #1
    beq split_radio_done
split_radio_again:
    subs r4, #1
    bne split_radio_state
    movs r0, #0x36
    blx r6
split_radio_done:
    movs r0, #1
    pop {r4-r6, pc}
.ltorg
"""

SPLIT_SELECT_ASM = f"""
.org 0x228
split_select:
    ldr r1, ={SPLIT_STATE:#x}
    ldrb r2, [r1]
    cmp r2, #1
    bne split_stock_path
    ldr r2, =0x20000133
    ldrb r3, [r2]
    cmp r3, #3
    bne split_stock_path
    ldrb r3, [r2, #16]
    cmp r3, #0
    bne split_stock_path
    b split_check_inputs
split_stock_path:
    b stock_route
.ltorg
"""

SPLIT_RESTORE_ASM = f"""
.org 0x304
split_tx_stop:
    movs r0, #{SPLIT_STOP:#x}
    bl split_send
split_restore:
    movs r3, #64
    str r3, [r5, #20]
    pop {{r0-r2}}
    str r2, [r5, #12]
    str r1, [r5, #8]
    str r0, [r5]
    pop {{r4-r7}}
    add sp, #4
    b split_done
"""

SPLIT_DONE_ASM = """
.org 0x350
split_done:
    ldr r0, =0x08002f8f
    bx r0
.ltorg
"""

SPLIT_POLL_ASM = f"""
.org 0x3b4
split_wait_stop:
    movs r3, #64
    ldr r2, ={SPLIT_POLL_COUNT}
split_poll_q:
    ldr r0, [r5, #20]
    tst r0, r3
    bne split_tx_stop
    ldr r0, [r7, #16]
    tst r0, r3
    beq split_tx_stop
    subs r2, #1
    bne split_poll_q
    b split_restore
.ltorg
"""

SPLIT_INPUT_ASM = """
.org 0x418
split_check_inputs:
    ldr r3, [r7, #16]
    lsls r3, #20
    bmi split_done
    lsls r3, #5
    bpl split_done
    ldr r3, [r7]
    lsls r3, #18
    lsrs r3, #30
    bne split_done
    b split_shot
"""

SPLIT_SHOT_ASM = f"""
.org {SPLIT_SHOT_ENTRY:#x}
split_shot:
    ldrb r3, [r2, #11]
    cmp r3, #0
    bne split_shot_blocked
    push {{r4-r7, lr}}
    sub sp, #12
    ldr r4, ={SPLIT_STATE:#x}
    ldrb r0, [r4, #1]
    adds r0, #1
    strb r0, [r4, #1]
    movs r3, #64
    ldr r0, [r5]
    str r0, [sp]
    bics r0, r3
    str r0, [r5]
    ldr r0, [r5, #8]
    str r0, [sp, #4]
    bics r0, r3
    str r0, [r5, #8]
    ldr r0, [r5, #12]
    str r0, [sp, #8]
    orrs r0, r3
    str r0, [r5, #12]
    str r3, [r5, #20]
    movs r0, #{SPLIT_START:#x}
    bl split_send
    b split_wait_stop
split_shot_blocked:
    b split_done
.ltorg
"""

SPLIT_SEND_ASM = f"""
.org 0xcd8
split_send:
    push {{r4, lr}}
    ldr r4, ={SPLIT_STATE:#x}
    movs r1, #0xd5
    strb r1, [r4, #2]
    strb r0, [r4, #3]
    ldrb r1, [r4, #1]
    strb r1, [r4, #4]
    eors r0, r1
    movs r1, #{SPLIT_CHECK:#x}
    eors r0, r1
    strb r0, [r4, #5]
    ldr r3, =0x08007929
    blx r3
    movs r0, #0
    strb r0, [r4, #2]
    pop {{r4, pc}}
.ltorg
"""

def test_split_keep_awake(stock_image, image, *, mode_audit=None):
    """Replay the original automatic timeout and explicit sleep decisions."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

    from godox_x5n_replay import B, END, R, X, check, put, shoe

    def decision(firmware, armed, detached, docked, mode, request, count, *, flash_mode=0):
        cpu = shoe(firmware)
        for address, value in (
            (SPLIT_STATE, armed), (R + 0x133, mode),
            (R + 0x143, docked), (R + 0x184, request), (R + 0x14A, flash_mode),
        ):
            put(cpu, address, value)
        put(cpu, B + 16, int(detached) << 8, 4)
        put(cpu, R + 0x13A, count, 2)

        def before_sleep(cpu, _pc, _size, _context):
            cpu.emu_stop()

        sleep_entry = X + 0x48D4
        cpu.hook_add(UC_HOOK_CODE, before_sleep, begin=sleep_entry, end=sleep_entry)
        cpu.reg_write(UC_ARM_REG_LR, END | 1)
        cpu.emu_start(X + 0x48B1, END, count=200)
        pc = cpu.reg_read(UC_ARM_REG_PC)
        check(pc in (END, sleep_entry), "standby decision did not finish")
        sleep = cpu.mem_read(R + 0x184, 1)[0]
        elapsed = int.from_bytes(cpu.mem_read(R + 0x13A, 2), "little")
        return pc == sleep_entry, sleep, elapsed

    armed_split = (True, True, False, 3, 0, 5999)
    if mode_audit is not None:
        for mode in (0, 1, 2, 3, 0x10, 0x11):
            mode_audit[mode] = tuple(decision(f, *armed_split, flash_mode=mode)
                                     for f in (stock_image, image))
    check(decision(stock_image, *armed_split) == (True, 1, 0), "wrong stock timeout")
    check(decision(image, *armed_split) == (False, 0, 0), "split timeout entered sleep")
    check(decision(image, 3, *armed_split[1:]) == (False, 0, 0), "recognition disabled keep-awake")
    for unchanged in (
        (False, True, False, 3, 0, 5999),
        (True, False, False, 3, 0, 5999),
        (True, True, True, 3, 0, 5999),
        (True, True, False, 0, 0, 5999),
        (True, True, False, 3, 1, 1200),
        (True, True, False, 3, 2, 1200),
        (True, True, False, 3, 2, 5999),
        (True, True, False, 3, 0, 5998),
    ):
        check(decision(image, *unchanged) == decision(stock_image, *unchanged),
              f"standby decision changed outside armed split timeout: {unchanged}")
    print("PASS: split keep-awake is limited to an armed detached automatic timeout")
