"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""
from godox_x5n_q_probe import replace_probe_site

from godox_x5n_split_fttl import SPLIT_STATE, SPLIT_STOP

RECOGNITION_PREFIX_OFFSET = 0x7264

RECOGNITION_ATTACH_ENTRY = 0x58

RECOGNITION_PATCHES = (
    (0x3392, RECOGNITION_PREFIX_OFFSET, "30780128"),
    (0x3A96, RECOGNITION_PREFIX_OFFSET + RECOGNITION_ATTACH_ENTRY, "84713d70"),
)

SPLIT_RECOGNIZED = 3  # Bit 0 is D0 authorization; bit 1 records a PA6 STOP.

def add_fttl_recognition(source):
    """Mark a real STOP and keep bit 0 as the split mode authorization."""
    source = replace_probe_site(
        source,
        "    ldrb r2, [r1]\n    cmp r2, #1\n    bne split_stock_path\n",
        "    ldrb r2, [r1]\n    lsls r2, #31\n    bpl split_stock_path\n",
    )
    return replace_probe_site(
        source,
        f"split_tx_stop:\n    movs r0, #{SPLIT_STOP:#x}\n",
        f"split_tx_stop:\n    movs r0, #{SPLIT_RECOGNIZED}\n    strb r0, [r4]\n"
        f"    movs r0, #{SPLIT_STOP:#x}\n",
    )

RECOGNITION_PREFIX_ASM = f"""
.section .fttl_recognition,"ax",%progbits
.syntax unified
.cpu cortex-m0
.thumb
split_led_recognition:
    push {{r1, r2}}
    ldrb r0, [r6]
    ldr r1, ={SPLIT_STATE:#x}
    ldrb r2, [r1]
    lsls r2, #31
    bpl split_led_done
    ldr r1, =0x20000133
    ldrb r2, [r1]
    cmp r2, #3
    bne split_led_done
    ldrb r2, [r1, #5]
    cmp r2, #0
    bne split_led_done
    ldr r1, =0x20000184
    ldrb r2, [r1]
    cmp r2, #0
    bne split_led_done
    ldr r1, =0x48000410
    ldr r2, [r1]
    lsls r2, #23
    bpl split_led_done
    ldr r1, ={SPLIT_STATE:#x}
    ldrb r0, [r1]
    lsls r0, #30
    lsrs r0, #31
split_led_done:
    pop {{r1, r2}}
    cmp r0, #1
    bx lr
.ltorg

.org {RECOGNITION_ATTACH_ENTRY:#x}
split_led_attach:
    strb r4, [r0, #6]
    strb r5, [r7]
    push {{r1, r2}}
    ldr r1, ={SPLIT_STATE:#x}
    ldrb r2, [r1]
    lsls r2, #31
    lsrs r2, #31
    strb r2, [r1]
    pop {{r1, r2}}
    bx lr
.ltorg
.text
"""

def test_fttl_recognition(image, *, marker=0x304):
    """Replay the image's actual STOP marker and factory indicator routine."""
    from unicorn import UC_HOOK_MEM_WRITE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R7

    from godox_f80_ttl_lab import word
    from godox_it32_shoe_build import SLOT
    from godox_x5n_replay import B, R, X, check, put, run, shoe

    cpu = shoe(image)
    put(cpu, SPLIT_STATE, 1)
    cpu.reg_write(UC_ARM_REG_R4, SPLIT_STATE)
    stop_entry = X + SLOT + marker
    run(cpu, stop_entry, stop_entry + 4)
    check(word(cpu, SPLIT_STATE, 1) == SPLIT_RECOGNIZED, "PA6 STOP did not record recognition")

    def display(state, *, detached=True, ttl=True, radio_mode=3, low=False,
                sleep=0, original_recognition=0):
        fixture = shoe(image)
        put(fixture, SPLIT_STATE, state)
        put(fixture, B + 16, int(detached) << 8, 4)
        put(fixture, R + 0x133, radio_mode)
        put(fixture, R + 0x138, int(low))
        put(fixture, R + 0x140, original_recognition)
        put(fixture, R + 0x14A, int(not ttl))
        put(fixture, R + 0x184, sleep)
        put(fixture, R + 0x125, 100)  # Past the stock blink's short on interval.
        if low:
            put(fixture, R + 0x124, 190)  # Native low-battery red blink on interval.

        lit = 0

        def led(_c, _access, address, _size, value, _ctx):
            nonlocal lit
            if address == B + 24:
                lit = (lit | (value & 0xFFFF)) & ~(value >> 16)
            elif address == B + 40:
                lit &= ~value

        fixture.hook_add(UC_HOOK_MEM_WRITE, led, begin=B + 24, end=B + 40)
        run(fixture, X + 0x32A4)
        check(
            word(fixture, R + 0x140, 1) == original_recognition
            and word(fixture, R + 0x137, 1) == 0,
            "recognition changed stock camera routing flags",
        )
        return lit & ((1 << 10) | (1 << 11))

    green, red = (1 << 11), (1 << 10)
    check(display(SPLIT_RECOGNIZED) == green, "verified split film STOP should be steady green")
    for context in ({"detached": False}, {"ttl": False}, {"radio_mode": 0}, {"sleep": 1}):
        check(display(SPLIT_RECOGNIZED, **context) == display(0, **context),
              f"FTTL changed the native indicator in {context}")
    check(display(SPLIT_RECOGNIZED, low=True) == red, "FTTL hid the stock low-battery pulse")
    check(display(1) == display(0) == 0, "camera was indicated before PA6 STOP")
    check(display(1, original_recognition=1) == 0, "stock recognition leaked into armed FTTL display")
    check(display(0, original_recognition=1) == green, "native recognized-camera indicator changed")

    put(cpu, R + 0x122, 17)
    cpu.reg_write(UC_ARM_REG_R0, R + 0x11C)
    cpu.reg_write(UC_ARM_REG_R4, 0)
    cpu.reg_write(UC_ARM_REG_R5, 1)
    cpu.reg_write(UC_ARM_REG_R7, R + 0x143)
    run(cpu, X + 0x3A96, X + 0x3A9A)
    check(
        word(cpu, SPLIT_STATE, 1) == 1
        and word(cpu, R + 0x122, 1) == 0
        and word(cpu, R + 0x143, 1) == 1,
        "reattach must clear only STOP evidence and preserve the original stores",
    )
    print("PASS: split FTTL green after PA6 STOP only, native M/low-battery LED and reattach reset")
