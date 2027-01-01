"""Shared V1.18 helper for FTTL F1.0. Historical entry points omitted."""
from godox_it32_llvm import llvm_directory

import struct

import tempfile

from pathlib import Path

ORIGIN = 0x0800C000

UI_SLOT = 0x94000

UI_LIMIT = 0x96000

NATIVE_MODE = 0x20000AF9

WIRELESS_MODE = 0x20000828

NATIVE_DIRTY = 0x20000820

BODY_SHOE_BRAND = 0x200000BC

FILM_MODE = 0x2001D180

FILM_PEER = 0x2001D182

FILM_PEER_REVISION = FILM_PEER + 1

SYNC_SELECTOR = 0x2000153A

SYNC_TABLE = 0x400

SYNC_SITES = (
    (0x09CAC, "40f01000", "r0"),   # quick settings
    (0x112CC, "48f01008", "r8"),   # settings received on the dock link
    (0x1AA34, "41f01001", "r1"),   # native sync selection
    (0x1D9AE, "40f01000", "r0"),   # reapply current sync profile
    (0x297A2, "907b0228", None),   # reload sync from selector
)

MAIN_MODE_LABEL = 0x20000CB8

NATIVE_LABEL_SET = 0x0804AB8C

QUICK_OBJECTS = 0x20001854

QUICK_MODE_TILE = 0xB4

QUICK_MODE_LABEL = 0xBC

POWER_STATE = 0x2001D2F0

POWER_HEAP = POWER_STATE + 8

POWER_ENTRY = 0x800

MANUAL_TABLE = 0x080628C0

POWER_MARKS = "DLRC"  # wired release, timer limit, radio STOP, one-shot reference cap

MANUAL_LEVELS = tuple(step for step in range(70, -1, -1) if step % 10 in (0, 3, 7))

MODE_EVENT = 0x09CC8

MODE_RESUME = 0x09CCE

MODE_ANIMATE = 0x09D0C

LABEL_HOOKS = (
    (0x2F2D0, "0ff05cfc", 0x2F474),  # Quick settings mode tile
    (0x4A0C8, "f4f760fd", 0x4A408),  # Main screen creation
    (0x4A676, "f4f789fa", 0x4A99C),  # Main screen refresh
    (0x1A05E, "24f095fd", 0x1A2D0),  # Alternate native mode view
)

FONT_FALLBACKS = (
    (0x0807CBD4, 0x0807BEE4),  # quick tile, matching 32-pixel cap height
    (0x0806B22C, 0x0806AC48),  # mode header, matching 15-pixel cap height
)

FONT_FALLBACK_OFFSET = 0x14

LABEL_MATCHES = "\n".join(
    f"ldr r2, ={ORIGIN + caption:#x}\ncmp r1, r2\nbeq render_fttl"
    for _, _, caption in LABEL_HOOKS
)

UI_ASM = f"""
.syntax unified
.cpu cortex-m4
.thumb
.text
    b.w select_mode
    b.w render_mode
select_mode:
    ldrb.w r1, [r11]
    ldrb r0, [r3]
    cmp r1, #0
    bne legacy_mode

    ldr r2, ={NATIVE_DIRTY:#x}
    mov.w r12, #1
    strb.w r12, [r2]

    and.w r12, r0, #3
    ldr r2, ={FILM_MODE:#x}
    cmp.w r12, #0
    bne consider_film
    ldrb.w r12, [r2]
    cmp.w r12, #1
    beq select_ttl
    b legacy_mode

consider_film:
    mov.w r12, #0
    strb.w r12, [r2]
    and.w r12, r0, #3
    cmp.w r12, #2
    bne legacy_mode
    ldr r2, ={BODY_SHOE_BRAND:#x}
    ldrb.w r12, [r2]
    cmp.w r12, #2
    bne legacy_mode
    ldr r2, ={FILM_PEER:#x}
    ldrb.w r12, [r2]
    cmp.w r12, #1
    bne legacy_mode
    ldr r2, ={FILM_MODE:#x}
    strb.w r12, [r2]
    and r0, r0, #0xf8
    strb r0, [r3]
    b redraw_mode

select_ttl:
    mov.w r12, #0
    strb.w r12, [r2]

redraw_mode:
    @ FTTL and TTL share native mode 0, so changing only the new flag is
    @ invisible to the stock UI's mode cache. Refresh the live captions here.
    push {{r4, lr}}
    ldr r0, [r7, #0xbc]
    cbz r0, redraw_main
    ldr r1, ={ORIGIN + LABEL_HOOKS[0][2]:#x}
    bl render_mode
redraw_main:
    ldr r0, ={MAIN_MODE_LABEL:#x}
    ldr r0, [r0]
    cbz r0, animate_mode
    ldr r1, ={ORIGIN + LABEL_HOOKS[2][2]:#x}
    bl render_mode
animate_mode:
    pop.w {{r4, lr}}
    ldr pc, ={ORIGIN + MODE_ANIMATE + 1:#x}

legacy_mode:
    ldr pc, ={ORIGIN + MODE_RESUME + 1:#x}

render_mode:
    @ Every patched caller passes a native mode caption. Leave all other
    @ text intact, including the stock Auto and wireless mode labels.
    {LABEL_MATCHES}
    b native_label
render_fttl:
    ldr r2, ={WIRELESS_MODE:#x}
    ldrb r2, [r2]
    cbnz r2, native_label
    ldr r2, ={FILM_MODE:#x}
    ldrb r2, [r2]
    cmp r2, #1
    it eq
    adreq r1, fttl_caption
native_label:
    ldr pc, ={NATIVE_LABEL_SET + 1:#x}
    .balign 4
fttl_caption:
    .asciz "FTTL"
    .balign 4
    .ltorg
"""

def normal_sync_source(source, revision, *, exact_peer=False):
    from godox_it32_body_build import replace_once

    # Clear stale H on Multi -> FTTL. Rear curtain remains available when
    # selected. Mirror the result before the original quick panel refresh.
    source = replace_once(source, "    and r0, r0, #0xf8", f"""    and r0, r0, #0xf8
    tst r0, #0x10
    it ne
    bicne r0, r0, #0x18
    ldr r2, ={SYNC_SELECTOR:#x}
    ubfx r12, r0, #3, #1
    lsl.w r12, r12, #1
    strb.w r12, [r2]""")
    # Repaint the existing sync button using the same arguments and style as
    # the native quick panel. No redraw in the SPI handler or exposure IRQ.
    source = replace_once(source, "    strb r0, [r3]\n    b redraw_mode", """    strb r0, [r3]
    ldr.w r0, [r7, #0x94]
    cbz r0, redraw_mode
    ldr.w r2, [r7, #0x9c]
    cbz r2, redraw_mode
    push {r4, lr}
    sub sp, #24
    add.w r4, r7, #0xa4
    ldm r4, {r0-r3}
    stm.w sp, {r0-r3}
    movs r1, #0
    str r1, [sp, #16]
    add.w r4, r7, #0x94
    ldm r4, {r0-r3}
    ldr r4, =0x08015f51
    blx r4
    add sp, #24
    pop {r4, lr}
    b redraw_mode""")
    source += f"\n.org {SYNC_TABLE:#x}\n"
    for index in range(len(SYNC_SITES)):
        source += f"    b.w sync_site_{index}\n"
    source += f"""
    @ EQ on return means an active Nikon FTTL setting. Only modify the
    @ matching selector. Other brands, non-TTL and radio master stay native.
sync_active:
    ldr r0, ={FILM_MODE:#x}
    ldrb r1, [r0]
    cmp r1, #1
    bne sync_return
    ldrb r1, [r0, #2]
    cmp r1, #1
    bne sync_return
    ldr r1, ={NATIVE_MODE:#x}
    ldrb r1, [r1]
    tst r1, #3
    bne sync_return
    ldr r1, ={WIRELESS_MODE:#x}
    ldrb r1, [r1]
    cmp r1, #0
    beq sync_mounted
    cmp r1, #4
    bne sync_return
    ldrb r1, [r0, #3]
    cmp r1, #{revision}
    b sync_return
sync_mounted:
    ldr r1, ={BODY_SHOE_BRAND:#x}
    ldrb r1, [r1]
    cmp r1, #2
sync_return:
    bx lr
"""
    if exact_peer:
        # PEER and REV are consecutive bytes. Keep both displaced entry
        # addresses and the native caption literals fixed for the C hooks.
        source = replace_once(source, f"""    ldr r2, ={FILM_PEER:#x}
    ldrb.w r12, [r2]
    cmp.w r12, #1""", f"""    ldr r2, ={FILM_PEER:#x}
    ldrh.w r12, [r2]
    ldr.n r2, clean_peer
    cmp r12, r2""")
        source = replace_once(source, f".org {SYNC_TABLE:#x}",
                              f"clean_peer: .word {(revision << 8) | 1:#x}\n.org {SYNC_TABLE:#x}")
        source = replace_once(source, f"""    cmp r1, #4
    bne sync_return
    ldrb r1, [r0, #3]
    cmp r1, #{revision}
    b sync_return""", """    cmp r1, #4
    b sync_return""")
        source = replace_once(source, "    ldrb r1, [r0, #2]", f"""    ldrb r1, [r0, #3]
    cmp r1, #{revision}
    bne sync_return
    ldrb r1, [r0, #2]""")
    for index, (addr, _, reg) in enumerate(SYNC_SITES):
        # Preserve LR, registers and condition codes across each displaced
        # non-flag-setting ORR. At the selector load the native CMP sets NZCV.
        target = ORIGIN + addr + 5
        source += f"""
sync_site_{index}:
    push {{r0, r1, r2, lr}}
    mrs r2, apsr
    bl sync_active
    bne sync_native_{index}
    ldr r0, ={SYNC_SELECTOR:#x}
"""
        if reg is None:
            source += f"""
    ldrb r1, [r0]
    cmp r1, #1
    bne sync_native_{index}
"""
        source += """
    movs r1, #0
    strb r1, [r0]
"""
        if addr == 0x09CAC:
            # The native quick click uses r1 for the style at 0x08015c94.
            # A blocked H click must not give the button the selected color.
            source += "    str r1, [sp, #4]\n"
        if reg is not None:
            source += f"""
    msr APSR_nzcvq, r2
    pop {{r0, r1, r2, lr}}
    ldr pc, ={target:#x}
sync_native_{index}:
    msr APSR_nzcvq, r2
    pop {{r0, r1, r2, lr}}
    orr {reg}, {reg}, #0x10
"""
        else:
            source += f"""
sync_native_{index}:
    pop {{r0, r1, r2, lr}}
    ldrb r0, [r2, #0xe]
    cmp r0, #2
"""
        source += f"    ldr pc, ={target:#x}\n"
    return source + ".ltorg\n"

def power_caption(mark, step):
    """Native M uses tenths below full power, e.g. 37 -> 1/16 + 0.3."""
    if step is None:
        return f"FTTL {mark} LO"
    denominator = 1 << ((step + 9) // 10)
    fraction = (-step) % 10
    suffix = f"+.{fraction}" if fraction else ""
    return f"FTTL {mark}1/{denominator}{suffix}"

def add_power_display(source, image):
    """Decorate the three primary TTL captions only. Do not widen a quick tile."""
    from godox_it32_body_build import replace_once

    # 0x0802148c selects a bank at 0x080628c0, indexed by (80 - B05).
    # Only the two identical normal M banks are valid on this exact image.
    offset = MANUAL_TABLE - ORIGIN
    table = struct.unpack_from("<81H", image, offset)
    if (table != struct.unpack_from("<81H", image, offset + 162)
            or table[10::10] != (29, 37, 49, 69, 106, 180, 365, 3500)):
        raise ValueError("square iT32 V1.18 manual timer table mismatch")
    # The Quick settings label must always be precisely FTTL. Native label
    # setter copies a NUL-terminated string from immutable program storage.
    source = replace_once(source, """    it eq
    adreq r1, fttl_caption
native_label:""", f"""    bne native_label
    ldr r2, ={ORIGIN + LABEL_HOOKS[0][2]:#x}
    cmp r1, r2
    adr r1, fttl_caption
    beq native_label
    b.w show_power
native_label:""")
    records = []
    for mark in POWER_MARKS:
        for step in (*MANUAL_LEVELS, None):
            text = power_caption(mark, step)
            if len(text) > 15:
                raise ValueError(f"oversized FTTL label {text!r}")
            records.append(f'    .asciz "{text}"\n    .space {15-len(text)}, 0')
    labels = "\n".join(records)
    levels = ", ".join(str(80 - step) for step in MANUAL_LEVELS)
    # Single atomic sample, no timebase read after the shot. Use the M path's
    # integer floor before comparing durations. Leave R0 (the LVGL object)
    # and all nonvolatile registers intact. Prefer the lower step on a tie.
    return source + f"""
.org {POWER_ENTRY:#x}
show_power:
    ldr r2, ={POWER_STATE:#x}
    ldr r2, [r2]
    cmp r2, #0
    beq.w native_label
    push {{r4-r10, lr}}
    lsrs r3, r2, #28
    subs r3, #1
    cmp r3, #{len(POWER_MARKS)-1}
    bhi power_unavailable
    ubfx r4, r2, #16, #12
    cmp r4, #0
    beq power_unavailable
    cmp r4, #1024
    bhs power_unavailable
    uxth r2, r2
    cbz r2, power_unavailable
    movw r5, #20000
    cmp r2, r5
    bhi power_unavailable
    movs r5, #{len(MANUAL_LEVELS)+1}
    muls r3, r5
    movw r5, #495
    cmp r4, r5
    it hi
    movhi r4, r5
    muls r4, r4
    muls r5, r5
    ldr r6, ={MANUAL_TABLE:#x}
    adr.w r7, power_indices
    mov.w r8, #0
    mov.w r9, #0xffffffff
    mov.w r10, #{len(MANUAL_LEVELS)}
power_step:
    ldrb.w r1, [r7, r8]
    ldrh.w r1, [r6, r1, lsl #1]
    muls r1, r5
    udiv r1, r1, r4
    movw r12, #5500
    cmp r1, r12
    it hi
    movhi r1, r12
    add.w r1, r1, r1, lsl #2
    subs.w r1, r2, r1, lsl #1
    bpl power_delta
    cmp.w r8, #0
    beq power_set
    rsbs r1, r1, #0
power_delta:
    cmp r1, r9
    itt lo
    movlo r9, r1
    movlo r10, r8
    add.w r8, r8, #1
    cmp.w r8, #{len(MANUAL_LEVELS)}
    blo power_step
power_set:
    add r3, r10
    adr.w r1, power_labels
    add.w r1, r1, r3, lsl #4
    b power_done
power_unavailable:
    adr.w r1, power_invalid
power_done:
    pop.w {{r4-r10, lr}}
    b.w native_label
    .ltorg
power_invalid:
    .asciz "FTTL --"
power_indices:
    .byte {levels}
    .balign 4
power_labels:
{labels}
"""

def picker_source(image=None, *, wireless_fttl=False, peer_revision=None,
                  normal_sync=False, power_display=False, exact_peer=False):
    from godox_it32_body_build import replace_once

    source = UI_ASM
    if wireless_fttl:
        from godox_it32_shoe_build import WIRELESS_FTTL_REVISION

        revision = WIRELESS_FTTL_REVISION if peer_revision is None else peer_revision
        source = replace_once(source, "    cbnz r2, native_label\n", f"""    cbz r2, active_caption
    cmp r2, #4
    bne native_label
    ldr r2, ={FILM_PEER:#x}
    ldrb r2, [r2]
    cmp r2, #1
    bne native_label
    ldr r2, ={FILM_PEER_REVISION:#x}
    ldrb r2, [r2]
    cmp r2, #{revision}
    bne native_label
active_caption:
""")
    if normal_sync:
        if not wireless_fttl:
            raise ValueError("normal sync requires the verified wireless FTTL peer")
        source = normal_sync_source(source, revision, exact_peer=exact_peer)
    if power_display:
        if not normal_sync:
            raise ValueError("power display requires the normal-sync FTTL build")
        source = add_power_display(source, image)
    return source

def apply_fttl_ui(image, llvm_dir=None, *, wireless_fttl=False, peer_revision=None,
                  normal_sync=False, power_display=False, exact_peer=False):
    from godox_it32_body_build import assemble, branch, replace_at

    tools = Path(llvm_dir) if llvm_dir else llvm_directory()
    source = picker_source(image, wireless_fttl=wireless_fttl, peer_revision=peer_revision, normal_sync=normal_sync, power_display=power_display, exact_peer=exact_peer)
    with tempfile.TemporaryDirectory() as directory:
        code = assemble(source, tools, Path(directory))
    if len(code) > UI_LIMIT - UI_SLOT:
        raise ValueError("FTTL UI code exceeds the reserved flash slot")
    patched = bytearray(image)
    replace_at(patched, UI_SLOT, b"\xff" * len(code), code)
    branch(patched, MODE_EVENT, UI_SLOT, "9bf800101878", link=False)
    if normal_sync:
        for index, (offset, expected, _) in enumerate(SYNC_SITES):
            branch(patched, offset, UI_SLOT + SYNC_TABLE + 4 * index, expected, link=False)
    for offset, expected, _ in LABEL_HOOKS:
        branch(patched, offset, UI_SLOT + 4, expected)
    for font, fallback in FONT_FALLBACKS:
        replace_at(
            patched,
            font - ORIGIN + FONT_FALLBACK_OFFSET,
            b"\x00" * 4,
            struct.pack("<I", fallback),
        )
    return bytes(patched)

def _mode_fixture(cpu):
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

    from godox_x5n_replay import put, run

    labels = {}
    tile = 0x20014000
    quick_label = 0x20014100
    main_label = 0x20014200
    event = 0x20014300
    put(cpu, QUICK_OBJECTS + QUICK_MODE_TILE, tile, 4)
    put(cpu, QUICK_OBJECTS + QUICK_MODE_LABEL, quick_label, 4)
    put(cpu, MAIN_MODE_LABEL, main_label, 4)
    put(cpu, 0x20000BE3, 0)  # regular UI state
    put(cpu, 0x20000BDE, 0)  # quick tile input enabled
    put(cpu, event, tile, 4)
    put(cpu, event + 4, tile, 4)
    put(cpu, event + 8, 4, 4)

    def mock_lvgl(cpu, addr, size, data):
        if addr == NATIVE_LABEL_SET:
            target = cpu.reg_read(UC_ARM_REG_R0)
            text = cpu.reg_read(UC_ARM_REG_R1)
            labels[target] = bytes(cpu.mem_read(text, 16)).split(b"\0", 1)[0]
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    boundaries = (
        NATIVE_LABEL_SET,
        0x08015F50,  # quick tile animation
        0x08061B6C,  # clear input event state
    )
    hooks = [
        cpu.hook_add(UC_HOOK_CODE, mock_lvgl, begin=address, end=address)
        for address in boundaries
    ]

    def click():
        cpu.reg_write(UC_ARM_REG_R0, event)
        run(cpu, 0x08015B80)

    return click, labels, hooks, quick_label, main_label

def check_fttl_menu(cpu, changes, *, onboard_setting=None, brand=2, expect_film=None):
    """Apply the native quick-tile selection to an existing exposure fixture."""
    from godox_x5n_replay import R, check, put

    check(onboard_setting in (None, FILM_MODE), "incorrect FTTL setting address")
    original_ram = bytes(cpu.mem_read(R, 0x20000))
    context = cpu.context_save()
    compatible = brand == 2 and cpu.mem_read(FILM_PEER, 1)[0] == 1
    if expect_film is not None:
        check(compatible == expect_film, "unexpected FTTL availability")
    if not compatible:
        check(not changes, "FTTL was requested with an incompatible shoe")
        return []
    click, _, hooks, _, _ = _mode_fixture(cpu)
    film = original_ram[FILM_MODE - R]
    try:
        put(cpu, WIRELESS_MODE, 0)
        put(cpu, BODY_SHOE_BRAND, brand)
        put(cpu, NATIVE_MODE, 0)
        states = []
        for enabled in changes:
            for _ in range(3):
                if cpu.mem_read(NATIVE_MODE, 1)[0] & 3 == 0 and bool(film) == enabled:
                    break
                click()
                film = cpu.mem_read(FILM_MODE, 1)[0]
            check(cpu.mem_read(NATIVE_MODE, 1)[0] & 3 == 0, "FTTL selection changed the native TTL mode")
            check(bool(film) == enabled, "native quick tile did not select the requested FTTL state")
            states.append(bool(film))
        return states
    finally:
        for hook in hooks:
            cpu.hook_del(hook)
        cpu.mem_write(R, original_ram)
        if onboard_setting is not None:
            put(cpu, FILM_MODE, film)
        cpu.context_restore(context)

def test_fttl_ui(image, *, wireless_fttl=False, peer_revision=None):
    """Replay the registered firmware callback and native font resolution."""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3

    from godox_x5n_replay import board, check, put, run
    from godox_it32_shoe_build import WIRELESS_FTTL_REVISION

    revision = WIRELESS_FTTL_REVISION if peer_revision is None else peer_revision
    cpu = board(ORIGIN, image)
    click, labels, _, quick_label, main_label = _mode_fixture(cpu)
    glyph = 0x20014400
    put(cpu, BODY_SHOE_BRAND, 2)
    put(cpu, FILM_PEER, 1)

    def read8(address):
        return cpu.mem_read(address, 1)[0]

    def select(mode, film, caption=None, *, dirty=1):
        put(cpu, NATIVE_DIRTY, 0)
        click()
        check(read8(NATIVE_MODE) == mode, f"unexpected quick tile native mode, expected {mode}")
        check(read8(FILM_MODE) == film, f"unexpected quick tile FTTL flag, expected {film}")
        check(read8(NATIVE_DIRTY) == dirty, "unexpected native save request")
        if caption is not None:
            check(
                (labels.get(quick_label), labels.get(main_label)) == (caption, caption),
                f"quick tile and header captions did not both change to {caption!r}",
            )

    # Stock entries remain in order. FTTL switches the stock bits back to
    # TTL and uses the independent Film flag. The next click restores plain TTL.
    put(cpu, NATIVE_MODE, 0xA0)
    select(0xA1, 0)
    select(0xA2, 0)
    select(0xA0, 1, b"FTTL")
    select(0xA0, 0, b"TTL")

    # Both a different type of shoe and an unverified Nikon shoe preserve
    # the stock choices. A previously stored FTTL remains readable until a
    # user explicitly chooses plain TTL.
    for brand, peer in ((1, 1), (2, 0)):
        put(cpu, BODY_SHOE_BRAND, brand)
        put(cpu, FILM_PEER, peer)
        put(cpu, NATIVE_MODE, 2)
        select(0, 0)
        put(cpu, FILM_MODE, 1)
        select(0, 0, b"TTL")

    # Wireless master retains its separate Multi/M cycle.
    put(cpu, WIRELESS_MODE, 3)
    put(cpu, NATIVE_MODE, 1)
    select(2, 0, dirty=0)
    select(0, 0, dirty=0)

    # Check every hooked original TTL callsite, including detached boot.
    for wireless, film, peer_revision, expected in (
        (0, 1, 0, b"FTTL"),
        (0, 0, 0, b"TTL"),
        (3, 1, revision, b"TTL"),
        (4, 1, 0, b"TTL"),
        (4, 1, revision, b"FTTL" if wireless_fttl else b"TTL"),
    ):
        put(cpu, WIRELESS_MODE, wireless)
        put(cpu, FILM_MODE, film)
        put(cpu, FILM_PEER, 1)
        put(cpu, FILM_PEER_REVISION, peer_revision)
        for offset, _, label in LABEL_HOOKS:
            cpu.reg_write(UC_ARM_REG_R0, main_label)
            cpu.reg_write(UC_ARM_REG_R1, ORIGIN + label)
            run(cpu, ORIGIN + offset, ORIGIN + offset + 4)
            check(labels.get(main_label) == expected, f"caption mismatch at {offset:#x}")

    # Require native fallback resolution to produce a real F bitmap without
    # changing the resolved original T or L. Their cap heights all match.
    for primary, fallback in FONT_FALLBACKS:
        heights = set()
        for letter in "FTL":
            for reg, value in zip(
                (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3),
                (primary, glyph, ord(letter), 0),
            ):
                cpu.reg_write(reg, value)
            check(run(cpu, 0x080479D8) == 1, f"font {primary:#x} has no {letter}")
            font, advance, width, height = struct.unpack("<IHHH", cpu.mem_read(glyph, 10))
            check(font == (fallback if letter == "F" else primary), "wrong resolved mode font")
            check(advance > 0 and width > 0, f"font {font:#x} resolved an empty {letter}")
            heights.add(height)
            cpu.reg_write(UC_ARM_REG_R0, font)
            cpu.reg_write(UC_ARM_REG_R1, ord(letter))
            check(run(cpu, 0x08047998) != 0, f"font {font:#x} has no {letter} bitmap")
        check(len(heights) == 1, "FTTL fallback is a different cap height")
    return True
