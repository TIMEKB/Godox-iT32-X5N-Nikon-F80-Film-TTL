"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""
from unicorn import UC_HOOK_CODE, UC_PROT_ALL, UC_PROT_READ, UC_PROT_WRITE

from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
)

from godox_x5n_replay import L, R, check, put, run

MENU_ASM = r"""
.syntax unified
.cpu cortex-m4
.thumb
.macro fw off
ldr ip, =(0x0800c001 + \off)
blx ip
.endm
@ r0 = settings panel, r1 = Film TTL byte. Return switch and label in r0/r1.
build:
push {r4-r7, lr}
sub sp, #12
mov r5, r1
movw r1, #308
movs r2, #52
movs r3, #1
stm sp, {r1,r2,r3}
movs r1, #2
movs r2, #0
movs r3, #98
fw 0x4b12c
mov r4, r0
fw 0x36b7a
str r0, [sp,#4]
ldr r0, =0x080679f0
str r0, [sp]
adr r0, title
str r0, [sp,#8]
mov r0, r4
movs r1, #7
movs r2, #13
movs r3, #0
fw 0x4b45c
mov r6, r0
movs r0, #53
str r0, [sp]
movs r0, #29
str r0, [sp,#4]
mov r0, r4
movs r1, #8
mvn r2, #13
movs r3, #0
fw 0x4b794
mov r7, r0
adr r1, changed
adds r1,#1
movs r2,#0x1c
mov r3,r5
fw 0x3f6f0
mov r0,r4
adr r1, activate_row
adds r1,#1
movs r2,#4
mov r3,r7
fw 0x3f6f0
ldrb r2,[r5]
mov r0,r7
movs r1,#1
cbz r2,clear
fw 0x3f806
b finish
clear:
fw 0x40138
finish:
mov r0,r7
mov r1,r6
add sp,#12
pop {r4-r7,pc}
.align 2
changed:
push {r4,r5,r6,lr}
mov r4,r0
fw 0x3b854
cmp r0,#0x1c
bne unchanged
ldr r5,[r4,#12]
mov r0,r4
fw 0x3b8cc
movs r1,#1
fw 0x41d18
strb r0,[r5]
unchanged:
pop {r4,r5,r6,pc}
.align 2
activate_row:
push {r4,lr}
ldr r4,[r0,#12]
mov r0,r4
movs r1,#1
fw 0x41d18
cmp r0,#0
mov r0,r4
mov.w r1,#1
beq set_on
fw 0x40138
b notify
set_on:
fw 0x3f806
notify:
mov r0,r4
movs r1,#0x1c
movs r2,#0
fw 0x3b8e0
pop {r4,pc}
.align 2
title: .asciz "Film TTL"
.ltorg

.org 0x180
@ Entry from the stock TCM branch after constructing its row. The original
@ application will add the page title and finish setting up navigation.
push {r0-r3,r12,lr}
ldr r0,[r4,#0x80]
ldr r1,=0x0810c400
bl build
pop {r0-r3,r12,lr}
ldr pc,=(0x0800c001+0x510d2)
.ltorg
"""

MENU_CODE = bytes.fromhex(
    "f0b583b00d4640f23411342201238de80e00022100226223dff8e0c0e0470446"
    "dff8dcc0e04701903648009030a00290204607210d220023dff8ccc0e0470646"
    "352000901d200190204608216ff00d020023dff8b8c0e04707460fa101311c22"
    "2b46dff8acc0e047204614a1013104223b46dff89cc0e0472a78384601211ab1"
    "dff890c0e04702e0dff88cc0e0473846314603b0f0bd00bf70b50446dff87cc0"
    "e0471c2809d1e5682046dff874c0e0470121dff870c0e047287070bd10b5c468"
    "20460121dff85cc0e047002820464ff0010103d0dff840c0e04702e0dff834c0"
    "e04720461c210022dff83cc0e04710bd46696c6d2054544c000000002d710508"
    "7b2b0408f07906085d74050895770508f1b6040807b8040839c1040855780408"
    "cd78040819dd0408e17804080000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "2de90f50d4f880000349fff739ffbde80f50dff808f0000000c41008d3d00508"
)

MENU_BASE = 0x21000000

ARENA_SIZE = 0x4000

TITLE = b"Film TTL"

TITLE_FONT = 0x080679F0

CLASSES = (0x0809B994, 0x0809BA3C, 0x0809BAC8)  # container, label, switch

DISPLAY_METHODS = (
    0x4001C,
    0x43AE0,
    0x43ED8,
    0x3F8CA,
    0x43EBA,
    0x43EC4,
    0x43ECE,
    0x43EB0,
    0x43DC8,
    0x43F36,
    0x43F2C,
    0x43E56,
    0x43E6E,
    0x43F04,
    0x43EEC,
    0x43E78,
    0x43E0C,
    0x43DEA,
    0x43E02,
    0x438C2,
    0x42398,
    0x3E5DC,
    0x43AB8,
    0x43E82,
    0x43DE0,
    0x4335C,
    0x3C60C,
)

def check_native_menu(v, changes, *, onboard_setting=None, brand=2, expect_film=None):
    """Construct the native page and deliver synthetic switch events.

    With onboard_setting, the menu and its page branches must come from the
    loaded firmware. Only the display/heap dependencies are substituted.
    """
    from godox_f80_ttl_lab import FILM_SETTINGS

    setting = FILM_SETTINGS if onboard_setting is None else onboard_setting
    if onboard_setting is not None:
        check(R <= setting < R + 0x20000, "onboard menu setting outside SRAM")

    def number(addr, n=4):
        return int.from_bytes(v.mem_read(addr, n), "little")

    def call(addr, *args):
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), args):
            v.reg_write(reg, val)
        return run(v, addr)

    ctx = v.context_save()
    original_ram = bytes(v.mem_read(R, 0x20000))
    arena_permissions = (
        UC_PROT_ALL if onboard_setting is None else UC_PROT_READ | UC_PROT_WRITE
    )
    v.mem_map(MENU_BASE, ARENA_SIZE, arena_permissions)
    hooks = []
    try:
        if onboard_setting is None:
            v.mem_write(MENU_BASE, MENU_CODE)
        pool = MENU_BASE + 0x400
        allocations = {}
        objects = []
        fonts = {}

        def alloc(size):
            nonlocal pool
            check(0 < size < 0x1000, "unexpected UI allocation")
            addr = pool
            pool += (size + 7) & ~7
            check(pool <= MENU_BASE + ARENA_SIZE, "UI fixture heap exhausted")
            allocations[addr] = size
            return addr

        def ui_boundary(cpu, pc, size, data):
            offset = pc - L
            a = cpu.reg_read(UC_ARM_REG_R0)
            b = cpu.reg_read(UC_ARM_REG_R1)
            if offset == 0x3FF34:
                # A headless base object with a parent, without display/class initialization.
                result = alloc(0x100)
                put(cpu, result + 4, b, 4)
                objects.append((a, b, result))
            elif offset == 0x43F04:
                fonts[a] = b
                result = 0
            elif offset == 0x3F33C:
                check(a in allocations, "unknown UI free")
                del allocations[a]
                result = 0
            elif offset == 0x3F18C:
                result = alloc(a)
            elif offset == 0x3F380:
                result = alloc(b)
                if a:
                    cpu.mem_write(
                        result, bytes(cpu.mem_read(a, min(allocations[a], b)))
                    )
            else:
                result = 0
            cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for offset in (*DISPLAY_METHODS, 0x3FF34, 0x3F18C, 0x3F380, 0x3F33C):
            address = L + offset
            hooks.append(
                v.hook_add(UC_HOOK_CODE, ui_boundary, begin=address, end=address)
            )
        # Initialize the camera family's stock menu indexes, then present TCM
        # as the subpage selected by the root navigation.
        put(v, R + 0xBC, brand)
        call(L + 0x497BC)
        tcm_index = number(R + 0xD3, 1)
        if brand == 2:
            check(tcm_index == 2, "unexpected Nikon TCM index")
        put(v, R + 0xB2E, tcm_index)
        tcm_slot = R + 0x152C + tcm_index
        original_tcm = number(tcm_slot, 1)
        initial = bool(number(setting, 1))

        def extend_tcm(cpu, pc, size, data):
            cpu.reg_write(UC_ARM_REG_PC, MENU_BASE + 0x181)

        if onboard_setting is None:
            for offset in (0x506BC, 0x506C4):
                hooks.append(
                    v.hook_add(
                        UC_HOOK_CODE, extend_tcm, begin=L + offset, end=L + offset
                    )
                )
        call(L + 0x50180)
        panel = number(R + 0xBDC + 0x80)
        original_group = objects[2:5]
        custom_group = objects[5:8]
        include_film = (brand == 2) if expect_film is None else expect_film
        check(
            len(objects) == (9 if include_film else 6),
            "unexpected settings page object count",
        )
        for group in (
            (original_group, custom_group) if include_film else (original_group,)
        ):
            check(
                [entry[0] for entry in group] == list(CLASSES), "native classes differ"
            )
            check(
                [entry[1] for entry in group] == [panel, group[0][2], group[0][2]],
                "native menu tree differs",
            )
        tcm_label, tcm_switch = original_group[1][2], original_group[2][2]
        check(
            bytes(v.mem_read(number(tcm_label + 0x24), 4)) == b"TCM\0",
            "original TCM label changed",
        )
        if not include_film:
            check(not changes, "no film control on this settings page")
            check(
                bool(number(setting, 1)) == initial,
                "opening stock TCM altered film mode",
            )
            return []
        row, label, switch = [entry[2] for entry in custom_group]
        check(fonts.get(label) == TITLE_FONT, "unexpected Film TTL font")
        text = number(label + 0x24)
        check(
            bytes(v.mem_read(text, len(TITLE) + 1)) == TITLE + b"\x00",
            "native label text differs",
        )
        check(bool(call(L + 0x41D18, switch, 1)) == initial, "initial switch differs")

        def edit_stock_tcm(enabled):
            call(L + (0x3F806 if enabled else 0x40138), tcm_switch, 1)
            call(L + 0x3B8E0, tcm_switch, 0x1C, 0)
            check(number(tcm_slot, 1) == int(enabled), "stock TCM callback mismatch")

        edit_stock_tcm(not original_tcm)
        check(number(setting, 1) == int(initial), "TCM affected the film setting")
        edit_stock_tcm(bool(original_tcm))
        call(L + 0x3B8E0, row, 4, 0)
        check(number(setting, 1) == int(not initial), "row activation failed")
        call(L + 0x3B8E0, row, 4, 0)
        check(number(setting, 1) == int(initial), "row did not switch back")
        states = []
        for enabled in changes:
            old = number(setting, 1)
            # Set the widget state with the stock API, then deliver genuine UI
            # events. Filter and dispatch must decide if the callback can run.
            call(L + (0x3F806 if enabled else 0x40138), switch, 1)
            call(L + 0x3B8E0, switch, 4, 0)
            check(number(setting, 1) == old, "unrelated event changed mode")
            call(L + 0x3B8E0, switch, 0x1C, 0)
            state = number(setting, 1)
            check(state == int(enabled), "native event did not update the film setting")
            check(number(tcm_slot, 1) == original_tcm, "TCM setting changed")
            states.append(bool(state))
        return states
    finally:
        for hook in hooks:
            v.hook_del(hook)
        if onboard_setting is None:
            v.mem_write(R, original_ram)
        else:
            # Discard GUI allocator state while retaining the byte actually
            # written by the firmware callback. The host never sets it.
            v.mem_write(R, original_ram[: setting - R])
            v.mem_write(setting + 1, original_ram[setting - R + 1 :])
        v.context_restore(ctx)
        v.mem_unmap(MENU_BASE, ARENA_SIZE)
