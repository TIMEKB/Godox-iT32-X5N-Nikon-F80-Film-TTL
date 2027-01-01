"""Shared V1.18 helper for FTTL F1.0. Historical entry points omitted."""
from godox_it32_llvm import llvm_directory

import tempfile

from pathlib import Path

ORIGIN = 0x0800C000

STORAGE_SLOT = 0x96000

STORAGE_LIMIT = 0x98000

FILM_SETTING = 0x2001D180

SAVE_REQUEST = 0x20000820

NATIVE_MODE = 0x20000AF9

SERIALIZE_MODE = 0x0801466C

RESTORE_MODE = 0x08040806

INIT_DEFAULTS = 0x08015144

FTTL_TAG = 0xA0

STORAGE_ASM = f"""
.syntax unified
.cpu cortex-m4
.thumb
.text
    b.w fttl_serialize
    b.w fttl_restore
    b.w fttl_defaults

.thumb_func
fttl_serialize:
    ldr r1, ={NATIVE_MODE:#x}
    ldrb r1, [r1]
    and r1, r1, #0x1f
    tst r1, #3
    bne 1f
    push {{r2, r3}}
    ldr r2, ={FILM_SETTING:#x}
    ldrb r2, [r2]
    cmp r2, #1
    it eq
    orreq r1, r1, #{FTTL_TAG:#x}
    pop {{r2, r3}}
1:
    strb r1, [r0, #1]
    ldr pc, ={SERIALIZE_MODE + 7:#x}

.thumb_func
fttl_restore:
    push {{r2, r3}}
    ldrb r0, [r4, #1]
    movs r2, #0
    and r3, r0, #0xe0
    cmp r3, #{FTTL_TAG:#x}
    bne 1f
    and r0, r0, #0x1f
    tst r0, #3
    bne 1f
    ldrb r3, [r4]
    cmp r3, #0x5a
    bne 1f
    @ V1.18 programs the record in order. The final word contains settings
    @ that are never all 0xff in a normal stored profile. Avoid enabling FTTL
    @ from a record that lost power before its final word was written.
    ldr r3, [r4, #0x4c]
    cmn r3, #1
    it ne
    movne r2, #1
1:
    ldr r1, ={FILM_SETTING:#x}
    strb r2, [r1]
    ldr r1, ={NATIVE_MODE:#x}
    strb r0, [r1]
    pop {{r2, r3}}
    ldr pc, ={RESTORE_MODE + 7:#x}

.thumb_func
fttl_defaults:
    push {{r0, r1}}
    ldr r0, ={FILM_SETTING:#x}
    mov.w r1, #0
    strb r1, [r0]
    pop {{r0, r1}}
    push.w {{r4-r11, lr}}
    ldr pc, ={INIT_DEFAULTS + 5:#x}
.ltorg
"""

def storage_source(*, normal_sync=False):
    from godox_it32_body_build import replace_once

    source = STORAGE_ASM
    if normal_sync:
        # Normalize only a validated FTTL record. The final native serializer
        # writes the independent quick-settings sync byte at offset 0x3a.
        source = replace_once(source, "    it ne\n    movne r2, #1", """    beq 1f
    movs r2, #1
    tst r0, #0x10
    it ne
    bicne r0, r0, #0x18""")
        source = replace_once(source, f"    it eq\n    orreq r1, r1, #{FTTL_TAG:#x}", f"""    bne 2f
    tst r1, #0x10
    it ne
    bicne r1, r1, #0x18
    orr r1, r1, #{FTTL_TAG:#x}
2:""")
        source += f"""
.org 0x100
    @ Derive sync only from the validated mode on restore. r2 is loaded
    @ by the next original instruction. Preserve untagged stock bytes.
    ldrb.w r1, [r4, #0x3a]
    ldr r2, ={FILM_SETTING:#x}
    ldrb r2, [r2]
    cmp r2, #1
    bne 3f
    ldr r2, ={NATIVE_MODE:#x}
    ldrb r2, [r2]
    ubfx r1, r2, #3, #1
    lsl.w r1, r1, #1
3:
    ldr pc, =0x08040973
.org 0x140
    @ Serialize the selector from the already encoded byte in this
    @ record. This never changes the live HSS guard during exposure.
    ldrb r2, [r1, #0xe]
    push {{r1, r3}}
    ldrb r1, [r0, #1]
    and r3, r1, #0xe0
    cmp r3, #{FTTL_TAG:#x}
    bne 4f
    ubfx r2, r1, #3, #1
    lsl.w r2, r2, #1
4:
    pop {{r1, r3}}
    strb.w r2, [r0, #0x3a]
    ldr pc, =0x080147d9
.ltorg
"""
    return source

def apply_fttl_storage(image, llvm_dir=None, *, normal_sync=False):
    from godox_it32_body_build import assemble, branch, replace_at

    tools = Path(llvm_dir) if llvm_dir else llvm_directory()
    source = storage_source(normal_sync=normal_sync)
    with tempfile.TemporaryDirectory() as directory:
        code = assemble(source, tools, Path(directory))
    if len(code) > STORAGE_LIMIT - STORAGE_SLOT:
        raise ValueError("FTTL persistence code exceeds the settings patch slot")
    patched = bytearray(image)
    replace_at(patched, STORAGE_SLOT, b"\xff" * len(code), code)
    branch(patched, SERIALIZE_MODE - ORIGIN, STORAGE_SLOT, "854909784170", link=False)
    branch(patched, RESTORE_MODE - ORIGIN, STORAGE_SLOT + 4, "8e4960780870", link=False)
    branch(patched, INIT_DEFAULTS - ORIGIN, STORAGE_SLOT + 8, "2de9f04f", link=False)
    if normal_sync:
        branch(patched, 0x3496E, STORAGE_SLOT + 0x100, "94f83a10", link=False)
        branch(patched, 0x087D2, STORAGE_SLOT + 0x140, "8a7b80f83a20", link=False)
    return bytes(patched)

def test_fttl_storage(image, *, normal_sync=False, lock_corrupt=False):
    """Use the native task, serializer and cold journal loader in Unicorn."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

    from godox_x5n_replay import board, check, put, run

    record_size = 80
    record_ram = 0x200011A8
    journal = 0x0800B800
    serialize = 0x08014664
    settings_task = 0x0801FEBC
    load_journal = 0x080239B0

    def new_cpu(records=()):
        cpu = board(ORIGIN, image)
        cpu.mem_map(0x0800B000, 0x1000)
        cpu.mem_write(journal, b"\xff" * 0x800)
        for slot, record in enumerate(records):
            cpu.mem_write(journal + slot * record_size, record)
        return cpu

    def read_byte(cpu, address):
        return cpu.mem_read(address, 1)[0]

    def stock_record(cpu):
        pointer = record_ram + record_size
        cpu.reg_write(UC_ARM_REG_R0, pointer)
        run(cpu, serialize)
        return bytes(cpu.mem_read(pointer, record_size))

    def restart(records):
        reboot = new_cpu(records)
        put(reboot, FILM_SETTING, 0xFF)
        run(reboot, load_journal)
        return reboot

    cpu = new_cpu()
    run(cpu, INIT_DEFAULTS)
    put(cpu, NATIVE_MODE, 0)
    ordinary = stock_record(cpu)
    check(ordinary[:2] == b"\x5a\0", "invalid factory settings test record")
    cpu.mem_write(record_ram, ordinary)
    cpu.mem_write(journal, ordinary)

    calls = []

    def flash_hal(c, address, _size, _context):
        if address == 0x08019DBC:
            mode = c.reg_read(UC_ARM_REG_R0)
            destination = c.reg_read(UC_ARM_REG_R1)
            value = c.reg_read(UC_ARM_REG_R2).to_bytes(4, "little")
            check(mode == 2 and journal <= destination < journal + 25 * record_size,
                  "FTTL native journal write escaped the stock record range")
            before = bytes(c.mem_read(destination, 4))
            check(all(old & new == new for old, new in zip(before, value)),
                  "FTTL native writer tried to modify a non-erased slot")
            c.mem_write(destination, value)
            calls.append(destination)
        c.reg_write(UC_ARM_REG_R0, 0)
        c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

    for addr in (0x08019E80, 0x08019DBC, 0x08019DA8):
        cpu.hook_add(UC_HOOK_CODE, flash_hal, begin=addr, end=addr)
    put(cpu, FILM_SETTING, 1)
    put(cpu, SAVE_REQUEST, 1)
    run(cpu, settings_task)
    check(calls == list(range(journal + record_size, journal + 2 * record_size, 4)),
          "FTTL was not appended through the original settings worker")
    stored = bytes(cpu.mem_read(journal + record_size, record_size))
    check(stored[:2] == b"\x5a\xa0" and stored[2:] == ordinary[2:],
          "FTTL changed unrelated settings or failed to serialize")
    check(read_byte(cpu, NATIVE_MODE) == 0, "serialized marker leaked to the live flash mode")

    put(cpu, FILM_SETTING, 0)
    put(cpu, SAVE_REQUEST, 1)
    run(cpu, settings_task)
    check(calls[-20:] == list(range(journal + 2 * record_size, journal + 3 * record_size, 4)),
          "choosing native TTL did not append a cleared FTTL preference")
    cleared = bytes(cpu.mem_read(journal + 2 * record_size, record_size))
    check(cleared == ordinary, "clearing FTTL altered other saved settings")

    for codec, selected, expected_stock in (
        (ordinary, 0, 0),
        (stored, 1, 0),
        (stored[:1] + b"\xa8" + stored[2:], 1, 8),
        (stored[:1] + b"\xa1" + stored[2:], 0, 1),
        (stored[:1] + b"\xa2" + stored[2:], 0, 2),
        (stored[:1] + b"\xa3" + stored[2:], 0, 0),
        (stored[:1] + b"\x80" + stored[2:], 0, 0),
        (stored[:-4] + b"\xff" * 4, 2 if lock_corrupt else 0, 0),
    ):
        reboot = restart((ordinary, codec))
        check(read_byte(reboot, FILM_SETTING) == selected and read_byte(reboot, NATIVE_MODE) == expected_stock,
              f"wrong cold FTTL/stock mode after loading record {codec[1]:#x}")
    reboot = restart((ordinary, stored, cleared))
    check(read_byte(reboot, FILM_SETTING) == 0, "cleared preference resurrected an older FTTL record")
    if normal_sync:
        from godox_it32_fttl_ui import SYNC_SELECTOR
        for old, menu, mode, selector, chosen in (
            (0xB0, 1, 0, 0, 1), (0xB0, 0, 0, 0, 1), (0xB8, 1, 0, 0, 1),
            (0xA0, 1, 0, 0, 1), (0xA8, 1, 8, 2, 1), (0xA8, 2, 8, 2, 1),
            (0x10, 1, 0x10, 1, 0), (0x11, 1, 0x11, 1, 0), (0x08, 2, 8, 2, 0),
        ):
            legacy = bytearray(stored)
            legacy[1], legacy[0x3a] = old, menu
            migrated = restart((ordinary, bytes(legacy)))
            actual = tuple(read_byte(migrated, a) for a in (NATIVE_MODE, SYNC_SELECTOR, FILM_SETTING))
            check(actual == (mode, selector, chosen), f"cold sync {old:#x}/{menu} -> {actual}")
            packed = stock_record(migrated)
            check((packed[1], packed[0x3a]) == (mode | (FTTL_TAG if chosen else 0), selector),
                  "normalized selectors did not survive native serialization")
            again = restart((ordinary, packed))
            check(tuple(read_byte(again, a) for a in (NATIVE_MODE, SYNC_SELECTOR, FILM_SETTING)) == actual,
                  "second cold start lost sync selection")
        put(migrated, NATIVE_MODE, 0x10)
        put(migrated, FILM_SETTING, 1)
        put(migrated, SYNC_SELECTOR, 1)
        packed = stock_record(migrated)
        check((packed[1], packed[0x3a], read_byte(migrated, NATIVE_MODE)) == (0xA0, 0, 0x10),
              "serialization should normalize HSS only in the saved copy")
        print("PASS: legacy FTTL + H migration, two cold boots, rear, stock TTL and manual HSS")
    for mode in (1, 2):
        put(reboot, FILM_SETTING, 1)
        put(reboot, NATIVE_MODE, mode)
        check(stock_record(reboot)[1] == mode, "native M or Multi was stored as FTTL")
    run(reboot, INIT_DEFAULTS)
    check(read_byte(reboot, FILM_SETTING) == 0, "factory defaults did not clear FTTL")

    blank = new_cpu()
    put(blank, FILM_SETTING, 0xFF)
    blank.hook_add(UC_HOOK_CODE, flash_hal, begin=0x08017D68, end=0x08017D68)
    run(blank, load_journal, 0x08023AA8)
    check(read_byte(blank, FILM_SETTING) == 0, "uninitialized journal enabled FTTL")
    print("PASS: native settings journal append, cold FTTL restore, reset and legacy/corrupt records")
