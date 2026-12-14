"""Square iT32 Clean accessory. Assemble from reviewed V1.18 fragments only.

The production image contains the E1 meter link, not the engineering recorder.
Both images leave the OEM two-byte radio path and SPI handshake intact.
"""

import re
from dataclasses import dataclass

from godox_x5n_half_press import HEAD, assemble, monitor, TICK
from godox_x5n_q_probe import replace_probe_site as change

SLOT = 0x7300
BASE = SLOT - HEAD
REVISION = {False: 0x18, True: 0x19}

# Independent finite guards for X5 sampling, not the lamp's exposure timer.
# Minimum non-exit paths on this 48 MHz (max) Cortex-M0 are 11 and 8
# instructions respectively, even with the PA6 latch unavailable. Thus the
# bounds leave >=4583/5000 us for the 4272 us maximum ready gate plus start.
# Real peripheral reads/branches add latency. Keep the first sample, latch,
# PA6 low, wired X-up and physical detach exits unchanged.
WIRE_POLLS = 20_000
RADIO_POLLS = 30_000


@dataclass(frozen=True)
class Layout:
    link: int
    store: int

    @property
    def split(self):
        return self.store + 56

    @property
    def heap(self):
        return self.split + 8


LAYOUT = {False: Layout(0x20000610, 0x20000618), True: Layout(0x20000690, 0x20000700)}


class CleanHooks(list):
    """Metadata consumed by build_shoe after the final fragments are selected."""

    def __init__(self, layout):
        super().__init__()
        self.heap_base = layout.heap


def section(source, begin, end):
    """Extract whole labelled fragments. The final link controls literal pools."""
    if source.count("\n" + begin + ":") != 1:
        raise ValueError("Missing or ambiguous X5 entry " + begin)
    i = source.index("\n" + begin + ":")
    j = source.index("\n" + end, i + 1)
    return re.sub(r"^\.(?:org .*|ltorg)$", "", source[i:j], flags=re.M) + "\n"


# Every private packet uses direct CS with the unchanged, fixed eight-bit
# 0x69F8 exchange. Do not call 0x6AB4: it waits forever for PF6. Only
# rf_command touches CS while sending, and every exit deasserts PB12/PC13.
# r4 = split; +2..5 frame, +6 needs SIDLE/SFTX before reuse, +7 last error.
# r5 = GPIOB, r6 = CS mask, r7 = stock byte exchange. The only branch to
# rf_timeout is from a direct BL (no extra stack frame). Return r0 0/1.
RADIO = r"""
split_send:
    push {r3-r7,lr}
    ldr r4,=SPLIT
    movs r1,#0xd5
    strb r1,[r4,#2]
    strb r0,[r4,#3]
    ldrb r1,[r4,#1]
    strb r1,[r4,#4]
    eors r0,r1
    movs r1,#0xa7
    eors r0,r1
    strb r0,[r4,#5]
    ldr r5,=GPIOB
    movs r6,#1
    lsls r6,#12
    ldr r7,=0x080089f9
    ldr r0,=0x48000800
    lsls r1,r6,#1
    str r1,[r0,#40]
    ldrb r0,[r4,#6]
    cmp r0,#0
    beq rf_new
    movs r0,#0x36
    bl rf_command
    movs r0,#0x3b
    bl rf_command
rf_new:
    movs r0,#1
    strb r0,[r4,#6]
    movs r0,#0x7f
    bl rf_command
    bl rf_yield
    movs r0,#2
rf_fifo:
    str r0,[sp]
    ldrb r0,[r4,r0]
    blx r7
    bl rf_yield
    ldr r0,[sp]
    adds r0,#1
    cmp r0,#6
    blo rf_fifo
    movs r0,#0x35
    bl rf_command
    movs r0,#112
    str r0,[sp]
rf_poll:
    bl rf_yield
    movs r0,#0x3d
    bl rf_command
    lsls r0,#25
    lsrs r0,#29
    ldr r1,[sp]
    beq rf_idle
    cmp r0,#6
    bhs rf_abort
    movs r0,#128
    orrs r1,r0
    b rf_again
rf_idle:
    cmp r1,#128
    bhs rf_ok
rf_again:
    subs r1,#1
    str r1,[sp]
    lsls r1,#25
    bne rf_poll
rf_abort:
    movs r0,#0x36
    bl rf_command
    movs r2,#1
    b rf_flush
rf_ok:
    movs r2,#0
rf_flush:
    str r2,[sp]
    movs r0,#0x3b
    bl rf_command
    movs r0,#0
    strb r0,[r4,#6]
    ldr r0,[sp]
    b rf_finish
rf_timeout:
    movs r0,#1
rf_finish:
    str r6,[r5,#24]
    ldr r1,=0x48000800
    lsls r2,r6,#1
    str r2,[r1,#24]
    strb r0,[r4,#7]
    movs r1,#0
    strb r1,[r4,#2]
    cmp r0,#0
    pop {r3-r7,pc}

rf_command:
    str r6,[r5,#24]
    ldr r1,=0x48001410
    movs r2,#32
    str r6,[r5,#40]
rf_wait:
    ldr r3,[r1]
    lsls r3,#25
    bpl rf_xfer
    subs r2,#1
    bne rf_wait
    b rf_timeout
rf_xfer:
    bx r7

// Never acknowledge X here. On E3 a short edge may already have ended.
// The pending IRQ runs as soon as the foreground restores PRIMASK.
rf_yield:
    ldrb r0,[r4,#3]
    cmp r0,#0xe3
    bne rf_keep
    ldr r0,=0x48000010
    ldr r0,[r0]
    lsls r0,#20
    bpl rf_abort
    ldr r0,=0x40010414
    ldr r0,[r0]
    lsls r0,#20
    bmi rf_abort
rf_keep:
    bx lr
"""


# D1[2].7 is the separately retained split arm. D1[3].7 enables the
# magnetic transport for this connection only. Never reuse it on failure.
POLL = r"""
diag_advertisement:
    ldrb r1,[r4,#4]
    lsrs r2,r1,#7
    ldr r3,=LINK
    strb r2,[r3,#2]
    lsls r1,#25
    lsrs r1,#25
    strb r1,[r4,#4]
    movs r5,#0
    ldr r0,=0x20000183
    bx lr
end_status_poll:
    push {r4,lr}
    ldr r1,=0x2000031f
    ldrb r2,[r1]
    ldr r4,=LINK
    cmp r5,#0
    beq poll_good
    lsls r0,r2,#24
    bpl poll_disarm
    movs r0,#64
    orrs r2,r0
    strb r2,[r1]
    b poll_disarm
poll_good:
    lsrs r2,#7
    ldr r1,=SPLIT
    strb r2,[r1]
    ldrb r0,[r4,#2]
    cmp r0,#0
    beq poll_disarm
    cmp r2,#0
    bne poll_done
    b poll_clear_filter
poll_disarm:
    movs r0,#0
    str r0,[r4]
    str r0,[r4,#4]
poll_clear_filter:
    ldr r1,=STORE
    movs r0,#0
    strb r0,[r1,#11]
    strb r0,[r1,#12]
poll_done:
    ldr r3,=0x080071ad
    blx r3
    cmp r5,#0
    bne poll_exit
main_flush:
    bl diag_flush
poll_exit:
    pop {r4,pc}

// Original foreground worker, followed by one bounded service opportunity.
// Probe for D1 only while docked and idle. A failed D1 clears LINK+2.
diag_main_tick:
    push {r4,lr}
    ldr r3,=0x080083c1
    blx r3
    ldr r4,=LINK
    ldrb r1,[r4,#4]
    adds r1,#1
    strb r1,[r4,#4]
    lsls r1,#27
    bne poll_exit
    ldrb r1,[r4,#2]
    cmp r1,#0
    bne main_flush
    ldrb r1,[r4,#4]
    lsls r1,#26
    bne poll_exit
    bl idle_context
    bne poll_exit
    ldr r3,=0x08006f09
    blx r3
    pop {r4,pc}
idle_context:
    mrs r0,ipsr
    mrs r1,primask
    orrs r0,r1
    bne not_idle
    ldr r0,=0x20000143
    ldrb r0,[r0]
    cmp r0,#1
    bne not_idle
    ldr r0,=0x48000010
    ldr r0,[r0]
    lsls r0,#20
    bpl fail_idle
    ldr r0,=0x48000410
    ldr r0,[r0]
    lsls r0,#23
    lsrs r0,#31
not_idle:
    bx lr
fail_idle:
    movs r0,#1
    bx lr

diag_flush:
    push {r3-r7,lr}
    ldr r6,=LINK
    ldrb r0,[r6,#2]
    cmp r0,#0
    beq diag_skip
    bl idle_context
    bne diag_skip
    ldr r7,=STORE
    ldr r0,[r7]
    lsrs r0,#9
    ldr r1,[r7,#24]
    cmp r0,r1
    beq check_pages
"""


def link_layer(source, engineering):
    # One E8 framing routine for both E1 and the engineering five-page log.
    # Snapshot in STORE+32. The interrupt lock covers six words only.
    fair = (
        """
    ldrb r0,[r7,#28]
    movs r1,#1
    eors r0,r1
    strb r0,[r7,#28]
    beq check_pages
"""
        if engineering
        else """
    ldr r0,=SPLIT
    ldrb r0,[r0]
    lsls r0,#31
    bpl diag_skip
"""
    )
    contact = r"""
    mov r5,r7
    adds r7,#32
    mov r4,r7
    mrs r0,primask
    cpsid i
    ldmia r5!,{r1-r3}
    stmia r4!,{r1-r3}
    ldmia r5!,{r1-r3}
    stmia r4!,{r1-r3}
    msr primask,r0
    movs r4,#0xe1
    movs r5,#1
    bl diag_frame
    bne diag_skip
    ldr r1,=STORE
    ldr r0,[r1,#32]
    lsrs r0,#9
    str r0,[r1,#24]
diag_skip:
    pop {r3-r7,pc}
check_pages:
"""
    pages = (
        r"""
    ldrb r0,[r6]
    cmp r0,#0
    bne diag_start
    ldrb r0,[r6,#5]
    lsls r0,#30
    bmi diag_start
    bl diag_freeze
    cmp r0,#0
    beq diag_skip
diag_start:
    ldrb r4,[r6]
    movs r0,#21
    muls r0,r4,r0
    ldr r7,=0x20000698
    adds r7,r7,r0
    adds r4,#0xd0
    ldrb r5,[r6,#1]
    bl diag_frame
"""
        + section(source, "diag_page_complete", "diag_payload:")
        if engineering
        else "    b diag_skip\n"
    )
    if engineering:
        pages = change(
            pages,
            "diag_page_complete:",
            """    beq diag_page_complete
    ldrb r0,[r6,#5]
    movs r1,#1
    orrs r0,r1
    strb r0,[r6,#5]
diag_page_complete:""",
        ) + section(source, "diag_freeze", "stop_long_elapsed:")
    frame = r"""
diag_frame:
    push {r5,lr}
    ldr r3,=0x0800716f
    blx r3
    movs r0,#0xe8
    bl diag_send
    movs r5,#0xe9
    mov r0,r4
    bl diag_payload
    ldr r0,[sp]
    bl diag_payload
    movs r4,#21
diag_payload_loop:
    ldrb r0,[r7]
    adds r7,#1
    bl diag_payload
    subs r4,#1
    bne diag_payload_loop
    uxtb r0,r5
    bl diag_send
    ldr r3,=0x08006aa5
    blx r3
    mov r4,r0
    ldr r3,=0x080071ad
    blx r3
    cmp r4,#0xe8
    pop {r5,pc}
"""
    if engineering:
        frame = change(
            frame,
            "    ldrb r0,[r7]\n",
            """    movs r0,#0
    ldr r1,=STORE
    cmp r7,r1
    beq diag_pad
    ldrb r0,[r7]
diag_pad:
""",
        )
    return POLL + fair + contact + pages + frame + section(source, "diag_payload", "diag_freeze:")


# Both calibration/diagnostic and production versions use the same CS and
# readiness logic. Sensor sampling runs only on the authorized physical path.
def meter():
    wrapper, code = monitor().split("\nmonitor:\n")
    code, waits = code.split("adc_await:\n")
    # Observe the TTL/M switch on every foreground visit, including the
    # seven visits where ADC sampling is divided down.
    divider = code[code.index("    ldrb r0, [r6,#13]") : code.index("    // Only on X5 N")]
    code = change(code, divider, "")
    code = change(code, "monitor_pair:\n", "monitor_pair:\n" + divider)
    code = change(
        code,
        """    bpl monitor_pair
    bl tx_profile
    bne adc_exit
monitor_pair:""",
        """    bmi meter_split
    ldr r0,=LINK
    ldrb r0,[r0,#2]
    cmp r0,#1
    bne meter_reset
    ldr r0,=0x20000143
    ldrb r0,[r0]
    cmp r0,#1
    bne meter_reset
    b monitor_pair
meter_split:
    bl tx_profile
    bne meter_reset
monitor_pair:""",
    )
    code = change(code, "    bpl adc_exit\n    ldr r2,=GPIOB", "    bpl meter_reset\n    ldr r2,=GPIOB")
    code = change(code, "    lsls r3,#30\n    bne adc_exit", "    lsls r3,#30\n    bne meter_reset")
    code = change(
        code,
        "skip_adc:\n",
        """meter_reset:
    movs r0,#0
    strb r0,[r6,#11]
    strb r0,[r6,#12]
    b adc_exit
skip_adc:
""",
    )
    code = change(
        code,
        "    ldr r1,=SPLIT\n    ldrb r2,[r1]",
        """    ldr r1,=0x2000013e
    ldrb r1,[r1]
    cmp r1,#0
    bne rf_done
    ldr r1,=SPLIT
    ldrb r2,[r1]""",
    )
    code = change(
        code,
        "    bl split_send\nrf_done:",
        """    bl split_send
    beq rf_done
    movs r0,#0
    strb r0,[r6,#11]
rf_done:""",
    )
    return (wrapper.replace(".ltorg", ""), "monitor:\n" + code, "adc_await:\n" + waits)


# The physical PA6 level remains authoritative. EXTI6 also remembers a pulse
# that starts and ends between consecutive GPIO samples. A stale pending
# flag, wrong route or software-generated edge cannot end the pulse early.
ACTIVE = r"""
sample_x_and_stop:
    ldr r0,[r7,#16]
    ands r0,r3
    cmp r0,#64
    bne release_gpioa
    ldr r0,[r6,#16]
    lsls r0,#23
    bmi release_detached
    cmp r4,#0
    beq poll_next
    ldr r0,[r5,#20]
    lsls r0,#25
    bpl poll_next
    ldr r0,[r5,#16]
    lsls r0,#25
    bmi poll_next
    movs r0,#64
    b release_gpioa
poll_next:
    subs r1,#1
    bne sample_x_and_stop
"""
REALTIME = r"""
    str r2,[r6,#24]
    movs r2,#13
    b wire_other
release_detached:
    str r2,[r6,#24]
    movs r2,#12
wire_other:
    b wire_record
release_gpioa:
    str r2,[r6,#24]
    movs r2,#0
wire_record:
    pop {r4}
    add sp,#4
    cmp r2,#0
    bne wire_other_reason
    b trace_release_gpioa
wire_other_reason:
    b trace_release_other
"""

SHOOT = r"""
release_detached:
release_gpioa:
    str r2,[r6,#24]
    cmp r4,#2
    bne wire_exit
    movs r0,#64
    ldr r1,[r5,#12]
    bics r1,r0
    str r1,[r5,#12]
    str r0,[r5,#20]
wire_exit:
    pop {r4}
    add sp,#4
    b split_done

trace_precheck:
    lsls r1,#1
    bmi wire_denied
    ldr r0,[r7]
    lsls r0,#18
    lsrs r0,#30
    bne wire_denied
    ldr r0,[r5]
    lsls r0,#25
    bmi wire_denied
    ldr r3,=0x840
    ldr r0,[r7,#16]
    ands r0,r3
    cmp r0,#64
    bne wire_denied
    ldr r0,[r6,#16]
    lsls r0,#23
    bmi wire_denied
    push {r4,lr}
    movs r4,#0
    bl latch_valid
    cmp r0,#0
    beq wire_assert
    movs r1,#64
    ldr r0,[r5,#8]
    ldr r2,[r5,#20]
    orrs r0,r2
    tst r0,r1
    bne wire_assert
    ldr r0,[r5,#12]
    movs r4,#1
    tst r0,r1
    bne wire_assert
    orrs r0,r1
    str r0,[r5,#12]
    movs r4,#2
wire_assert:
    movs r2,#128
    str r2,[r6,#40]
    ldr r1,=5000
    b sample_x_and_stop
wire_denied:
    b split_done
"""


def wireless(source):
    check = section(source, "split_check_inputs", "latch_valid:")
    # A remapped EXTI6 might otherwise count another port as a short STOP.
    check = change(
        check,
        "    b split_shot",
        """    ldr r3,=0x4001000c
    ldr r3,[r3]
    lsls r3,#20
    lsrs r3,#28
    bne split_done""",
    )
    start = section(source, "split_shot", "split_awake_tx_and_dock:")
    start = change(start, "    bne split_shot_blocked", "    bne split_done")
    start = change(
        start,
        """    b split_wait_stop
split_shot_blocked:
    b split_done""",
        "    bne split_restore",
    )
    wait = section(source, "split_wait_stop", "trace_hal_fifo:")
    wait = change(
        wait,
        "    bne split_tx_stop",
        """    beq split_level
    ldr r0,[r5,#16]
    tst r0,r3
    beq split_tx_stop
split_level:""",
    )
    stop = section(source, "split_tx_stop", "append_rx:")
    stop = change(stop, "    b split_done", "")
    stop = change(
        stop,
        """    movs r0, #3
    strb r0, [r4]
    movs r0, #0xe2
    bl split_send""",
        """    movs r0,#0xe2
    bl split_send
    bne split_restore
split_green:
    movs r0,#3
    strb r0,[r4]""",
    )
    return (
        section(source, "split_select", "trace_release_gpioa:")
        + check
        + start
        + wait
        + stop
        + section(source, "split_done", "trace_parser_rx:")
    )


def wired(source, engineering):
    dispatch = section(source, "quench_logic", "split_status_latch:")
    if not engineering:
        return ACTIVE + SHOOT + dispatch + section(source, "latch_valid", "latch_arm:")
    before = section(source, "trace_precheck", "wake_pb0_irq:")
    before = change(
        before,
        "    bl late_assert",
        """    push {r4,lr}
    bl late_assert
    ldr r4,=0x20000610
    ldr r4,[r4,#112]""",
    )
    # A pulse already back high leaves the masked level 0x40. Release PB7
    # now, retain PR6 for the original shared-IRQ recorder and W1C epilogue.
    release = section(source, "trace_release_gpioa", "stop_long_reset:")
    release = change(
        release,
        "trace_release_gpioa:\n",
        """trace_release_gpioa:
    cmp r0,#64
    beq release_q_only
""",
    )
    return (
        ACTIVE
        + REALTIME
        + before
        + release
        + section(source, "trace_quench", "wake_stock_resumed:")
        + dispatch
    )


def photo(source, hooks, *, engineering):
    """Return the complete, position-checked Thumb source and the live hooks."""
    layout = LAYOUT[engineering]
    wrapper, sampler, waits = meter()
    constants = f"""
.syntax unified
.cpu cortex-m0
.thumb
.text
.equ STORE,{layout.store:#x}
.equ SPLIT,{layout.split:#x}
.equ LINK,{layout.link:#x}
.equ GPIOA,0x48000000
.equ GPIOB,0x48000400
"""
    led = source.split('.section .fttl_recognition,"ax",%progbits', 1)[1]
    route = section(source, "select_route", "film_route:")
    route += "\nfilm_route:\n    b trace_precheck\nsplit_entry:\n    b split_select\n"
    awake = section(source, "split_awake_timeout", "split_entry:") + section(
        source, "split_awake_detached", "trace_quench:"
    )
    awake = change(
        awake,
        "    b split_awake_native_mode",
        """    push {r2,lr}
    bl tx_profile
    pop {r2,r3}
    mov lr,r3""",
    )
    profile, tick_counter = TICK.split("wake_capture:")
    header = constants + led.replace(".org 0x58", "") + waits + wrapper + route + awake + profile
    header = header.replace(".ltorg", "")
    # Pre-existing wire timing fixtures inject their first input at +0x7360.
    header += "\n.ltorg\n.org 0xfc\n"
    tick = (
        section(source, "late_tim14", "late_start:")
        .replace("    bl late_sample\n", "    bl late_sample\n" if engineering else "")
        .replace("    movs r0, #0\n", "")
    )
    first = (
        wired(source, engineering)
        + wireless(source)
        + "wake_capture:"
        + tick_counter.replace(".ltorg", "")
        + tick
    )
    groups = [first]
    if engineering:
        irq = section(source, "trace_x_irq", "split_select:")
        # late_start immediately writes the invalid-time sentinel in both
        # slots. No reader sees an intermediate zero during this IRQ.
        irq = change(irq, "    strh r1, [r2, #20]\n    strh r1, [r2, #22]\n", "")
        # Keep the PC-relative pools within Thumb-1 reach, sharing GPIO
        # literals within the IRQ group and TIM17 literals within the next.
        groups[0] += (
            irq
            + section(source, "append_rx", "split_done:")
            + section(source, "trace_parser_rx", "split_awake_native_mode:")
            + section(source, "latch_valid", "latch_pending:")
        )
        timers = (
            section(source, "latch_pending", "wake_capture:")
            + section(source, "stop_long_reset", "split_awake_detached:")
            + section(source, "stop_long_elapsed", "diag_main_tick:")
        )
        late = section(source, "late_start", "wake_opportunity:")
        late = change(
            late,
            "late_release_q_low:\n",
            """late_release_q_low:
    ldrh r1,[r4,#24]
    cmp r1,#64
    beq late_release_end
""",
        )
        late = change(
            late,
            """    cmp r0, #0
    beq late_assert_end
    bl latch_arm""",
            """    bl latch_arm
    cmp r0,#0
    beq late_assert_end""",
        )
        late = change(
            late,
            """    cmp r0, #0
    beq late_release_end
    ldr r0, =0x40014800""",
            """    cmp r0, #0
    bne timer_live
    bl latch_restore
    b late_release_end
timer_live:
    ldr r0, =0x40014800""",
        )
        groups.append(timers + late)
    groups += [link_layer(source, engineering), RADIO + sampler.replace(".ltorg", "")]
    full = header + "".join("\n" + g + "\n.ltorg\n" for g in groups) + "photo_end:\n"
    # These legacy fragments use the original address literals directly.
    full = full.replace("=0x20000738", "=SPLIT").replace("=0x20000700", "=STORE")
    full = change(full, "ldr r1, =5000" if engineering else "ldr r1,=5000",
                  f"ldr r1, ={WIRE_POLLS}")
    full = change(full, "ldr r2, =3600", f"ldr r2, ={RADIO_POLLS}")
    sym = {k: v - HEAD for k, v in assemble(full).items() if v <= 0x10000}
    photo.sym = sym
    if sym["photo_end"] > 0xD00:
        raise ValueError(f"Clean X5 needs {sym['photo_end'] - 0xD00} more bytes")
    entries = {
        0x0F2C: "select_route",
        0x4F90: "end_status_poll",
        0x0F98: "trace_quench" if engineering else "quench_logic",
        0x576A: "late_tim14",
        0x4F4C: "diag_advertisement",
        0x6C46: "diag_main_tick",
        0x48C6: "split_awake_timeout",
        0x3392: "split_led_recognition",
        0x3A96: "split_led_attach",
    }
    if engineering:
        entries.update({0x0F14: "trace_x_irq", 0x556C: "trace_parser_rx"})
    raw = {site: original for site, _, original in hooks}
    raw[0x6C28] = "f9f7b8fe"
    entries[0x6C28] = "battery_then_monitor"
    out = CleanHooks(layout)
    out.extend((site, sym[name], raw[site]) for site, name in entries.items())
    return full, out
