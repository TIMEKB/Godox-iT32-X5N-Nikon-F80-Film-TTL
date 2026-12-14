"""Shared V1.18 helper for FTTL F1.20. Historical entry points omitted."""
from hashlib import sha256

from pathlib import Path

from godox_it32_llvm import llvm_directory

import struct

import subprocess

import tempfile

from godox_f80_native_menu import MENU_ASM

from godox_f80_status_link import LAMP_ASM

from godox_f80_ttl_lab import FILM_ASM, L_CODE, FILM_SETTINGS as LAB_SETTINGS

from godox_it32_shoe_build import (
    FILM_SHOE_REVISION, TRACE_CONTACT_REVISION, TRACE_LATCH_REVISION, TRACE_LATE_FINAL_REVISION, TRACE_LATE_RETRY_REVISION,
    TRACE_LATE_REVISION, TRACE_LONG_STOP_REVISION, TRACE_MAIN_REVISION,
    FTTL_CAMERA_DETECT_REVISION, FTTL_SPLIT_MODE_REVISION, TRACE_SPLIT_FTTL_REVISION,
    TRACE_WAKE_REVISION, WIRELESS_FTTL_REVISION,
)

from godox_x5n_inspect import MAIN

from godox_x5n_replay import L

GATE = 0x90400

ROUTER = 0x90500

MENU = 0x90700

STATUS = 0x90900

GAP_END = 0x90A00

DOCK_RX_GAP_END = 0x90B00

IDLE_POLICY = DOCK_RX_GAP_END

IDLE_POLICY_END = 0x90C00

FILM_SETTINGS = 0x2001D180

FILM_ACTIVE = FILM_SETTINGS + 1

FILM_PEER = FILM_SETTINGS + 2

Q_PROBE_REVISION = 9

Q_PROBE_REPAIR_REVISION = 10

Q_PROBE_PEER = FILM_SETTINGS + 3

Q_PROBE_DEADLINE = FILM_SETTINGS + 4

FTTL_MODE_CACHE = 0x2000095D

WAKE_TRACE_HEAP_BASE = 0x2001D2C0

CONTACT_TEST_HEAP_BASE = 0x2001D2D0

FILM_LIMIT_US = 365

FILM_LIMIT_1MS_US = 1000

HEAP_BASE_LITERAL = 0x2B0

SCATTER_TABLE = 0x8FD20

def idle_policy_source():
    # The LCD goes off at 0800D376. Only the later automatic divider change
    # is conditional. The second site is the 90/120/180 s idle threshold,
    # not the common sleep/power/low-battery handler. Keep pending requests,
    # physical shutdown, the separate auto-off timer and all flash guards.
    return f"""
.syntax unified
.cpu cortex-m4
.thumb
.text
    b.w after_lcd_off
    b.w auto_standby

after_lcd_off:
    push {{r0-r3, r12, lr}}
    bl selected
    cbz r0, lcd_stock
    ldr r1, =0x2001d1a1
    strb r2, [r1]
    ldrb r0, [r1, #1]
    adds r0, #1
    strb r0, [r1, #1]
    pop {{r0-r3, r12, lr}}
    pop {{r4, pc}}
lcd_stock:
    pop {{r0-r3, r12, lr}}
    ldr r0, =0x200000bb
    ldrb r1, [r0]
    ldr pc, =0x0800d391

auto_standby:
    push {{r0-r3, r12, lr}}
    bl selected
    cbz r0, timer_stock
    ldr r1, =0x2001d1a1
    strb r2, [r1]
    ldrb r0, [r1, #2]
    adds r0, #1
    strb r0, [r1, #2]
    pop {{r0-r3, r12, lr}}
    strh.w r1, [r8]
    ldr pc, =0x0802f335
timer_stock:
    pop {{r0-r3, r12, lr}}
    ldr r0, =0x20000b83
    strh.w r1, [r8]
    ldr pc, =0x0802f397

selected:
    movs r0, #0
    ldr r1, ={FILM_SETTINGS:#x}
    ldrb r2, [r1]
    cmp r2, #1
    bne done
    ldrb r2, [r1, #2]
    cmp r2, #1
    bne done
    ldrb r2, [r1, #3]
    cmp r2, #{FTTL_SPLIT_MODE_REVISION}
    bne done
    ldr r1, =0x200000bc
    ldrb r2, [r1]
    cmp r2, #2
    bne done
    ldr r1, =0x20000af9
    ldrb r2, [r1]
    tst r2, #0x13
    bne done
    ldr r1, =0x20000828
    ldrb r2, [r1]
    cmp r2, #0
    it ne
    cmpne r2, #4
    it eq
    moveq r0, #1
done:
    bx lr
.ltorg
"""

FILM_DISPATCH = f"""
.syntax unified
.cpu cortex-m4
.thumb
ldr r0, ={FILM_SETTINGS:#x}
ldrb r1, [r0]
cmp r1, #1
bne stock
ldr r1, =0x200000bc
ldrb r1, [r1]
cmp r1, #2
bne stock
ldr r1, =0x20000af9
ldrb r1, [r1]
tst r1, #3
bne stock
tst r1, #0x10
bne inhibited
ldr r1, ={FILM_PEER:#x}
ldrb r1, [r1]
cmp r1, #1
bne inhibited
ldr r1, =0x20000b44
ldrb r1, [r1]
cmp r1, #1
bne inhibited
ldr r1, =0x20000b70
ldrb r2, [r1]
ldrb r1, [r1, #7]
orrs r2, r1
ldr r1, =0x20000b1c
ldrb r1, [r1]
orrs r2, r1
ldr r1, =0x20000ae3
ldrb r1, [r1]
orrs r2, r1
ldr r1, =0x20000aca
ldrb r1, [r1]
orrs r2, r1
bne inhibited
mrs r7, primask
cpsid i
mov r6, r0
ldr r4, =0x20000b5c
ldrh r5, [r4]
movw r1, #{{film_limit_us}}
strh r1, [r4]
movs r1, #1
strb r1, [r6, #1]
ldr r3, =0x0801f20d
blx r3
movs r0, #0
strb r0, [r6, #1]
strh r5, [r4]
msr primask, r7
inhibited:
pop.w {{r4-r12, pc}}
stock:
ldr r6, =0x200009ec
ldr r11, =0x20000828
bx lr
.ltorg
"""

PEER_REVISION = f"""
.org 0x80
ldrb r2, [r4, #1]
ldr r3, ={FILM_PEER:#x}
movs r0, #0
strb r0, [r3]
ldrb.w r0, [r6, #0x4a]
cmp r0, #2
bne store
cmp r2, #{FILM_SHOE_REVISION}
bne store
movs r0, #1
strb r0, [r3]
movs r2, #4
store:
strb.w r2, [r6, #0x35]
bx lr
.ltorg
"""

def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"unexpected assembly template at {old!r}")
    return text.replace(old, new, 1)

def body_sources(
    *, trace=False, trace_main=False, trace_late=False, trace_retry=False, trace_final=False,
    trace_latch=False, probe_q=False, probe_q_repair=False, boot_rx_fast=False, runtime_x5=False,
    film_limit_us=FILM_LIMIT_US, long_stop=False, wake_trace=False, contact_test=False, fttl=False,
    split_routing=False, wireless_fttl=False, camera_detect=False, refresh_fttl_ui=False, dock_screen=False,
    split_mode_guard=False, quiet_idle=False,
):
    if quiet_idle and not (split_mode_guard and dock_screen and boot_rx_fast):
        raise ValueError("idle diagnostic gating needs the BB11 dock build")
    # The single-flash pin and timer hooks are common with the virtual lab.
    pulse_hooks = FILM_ASM[FILM_ASM.index(".org 0x100") :]
    router = replace_once(FILM_DISPATCH, "{film_limit_us}", str(film_limit_us)) + pulse_hooks
    router = router.replace("0x0810c401", f"{FILM_ACTIVE:#x}")
    router = replace_once(router, "0x0810c001", f"{L + GATE + 1:#x}")
    router = replace_once(router, "0x0810c041", f"{L + GATE + 0x41:#x}")
    if fttl:
        router = replace_once(
            router, "bne stock\nldr r1, =0x20000af9\n",
            "bne stock\nldr r1, =0x20000828\nldrb r1, [r1]\ncmp r1, #0\nbne stock\n"
            "ldr r1, =0x20000af9\n",
        )
    menu = replace_once(MENU_ASM, "0x0810c400", f"{FILM_SETTINGS:#x}")
    # LVGL gives a bubbled click the original switch as target and the row as
    # current_target. The row should only toggle a click on the row itself.
    menu = replace_once(
        menu,
        "activate_row:\npush {r4,lr}",
        "activate_row:\nldr r1,[r0]\nldr r2,[r0,#4]\ncmp r1,r2\nit ne\nbxne lr\npush {r4,lr}",
    )
    menu = replace_once(
        menu,
        "push {r0-r3,r12,lr}\nldr r0,[r4,#0x80]",
        "push {r0-r3,r12,lr}\nldr r0,=0x200000bc\nldrb r0,[r0]\n"
        "cmp r0,#2\nbne footer\n"
        f"ldr r0,={FILM_PEER:#x}\nldrb r0,[r0]\ncmp r0,#1\nbne footer\n"
        "ldr r0,[r4,#0x80]",
    )
    menu = replace_once(
        menu, "bl build\npop {r0-r3,r12,lr}", "bl build\nfooter:\npop {r0-r3,r12,lr}"
    )
    status = replace_once(LAMP_ASM, f"{LAB_SETTINGS:#x}", f"{FILM_SETTINGS:#x}")
    if runtime_x5:
        # R8 points to the native D1 payload. Change the mode nibble only on
        # the selected reply, leaving the original shutdown latch clear.
        status = replace_once(status, "push {r1, r2}\n", """push {r1, r2}
push {r3, r4, r12, lr}
ldr r0, =0x0809D249
blx r0
pop {r3, r4, r12, lr}
cbz r0, ordinary_status
ldrb r0, [r8]
bic r0, r0, #15
orr r0, r0, #2
strb r0, [r8]
ldrb.w r0, [sp, #11]
bic r0, r0, #192
strb.w r0, [sp, #11]
b finish
ordinary_status:
""")
    if trace:
        # Nikon's factory status consumer skips reply byte 3. Advertise the
        # private diagnostic channel in its high bit before computing the sum.
        marker = (
            f"ldr r1, ={FILM_PEER:#x}\nldrb r1, [r1]\ncmp r1, #1\n"
            "bne film_preference\nldrb.w r1, [sp, #11]\n"
            "orr r1, r1, #128\nstrb.w r1, [sp, #11]\nfilm_preference:\n"
        )
        if boot_rx_fast:
            marker = replace_once(marker, "bne film_preference\n", """bne film_preference
ldr r1, =0x20000a03
ldrb r1, [r1]
subs r1, #1
cmp r1, #1
bhi normal_diagnostic_status
ldrb.w r1, [sp, #11]
bic r1, r1, #192
strb.w r1, [sp, #11]
b film_preference
normal_diagnostic_status:
""")
            if quiet_idle:
                # D1 payload byte 3 advertises unsolicited E8 transfers. Stop them
                # at low clock just like the startup window. Byte 2 still carries
                # FTTL. Neither the native digital latch nor any gate is cleared.
                marker = replace_once(marker, "bhi normal_diagnostic_status\n", """bls suppress_diag
ldr r1, =0x200000bb
ldrb r1, [r1]
cmp r1, #1
bne normal_diagnostic_status
suppress_diag:
""")
        if probe_q:
            probe_revision = Q_PROBE_REPAIR_REVISION if probe_q_repair else Q_PROBE_REVISION
            if long_stop:
                probe_revision = TRACE_LONG_STOP_REVISION
            clear_legacy_probe = (
                f"cmp r1, #{Q_PROBE_REVISION}\nit eq\nbiceq r2, r2, #64\n"
                if probe_q_repair else ""
            )
            if long_stop:
                clear_legacy_probe = (
                    f"subs r0, r1, #{Q_PROBE_REVISION}\ncmp r0, #1\n"
                    "it ls\nbicls r2, r2, #64\n"
                )
            marker = replace_once(marker, "orr r1, r1, #128\nstrb.w r1, [sp, #11]\n", f"""orr r1, r1, #128
mov r2, r1
ldr r1, ={Q_PROBE_PEER:#x}
ldrb r1, [r1]
{clear_legacy_probe}cmp r1, #{probe_revision}
bne probe_marker_done
bic r2, r2, #64
ldr r0, ={Q_PROBE_DEADLINE:#x}
ldr r0, [r0]
cbz r0, probe_marker_done
ldr r1, =0x20001104
ldr r1, [r1]
subs r0, r0, r1
ble probe_marker_done
orr r2, r2, #64
probe_marker_done:
strb.w r2, [sp, #11]
""")
        original = f"ldr r1, ={FILM_SETTINGS:#x}"
        status = replace_once(status, original, marker + original)
    status = replace_once(
        status,
        "ldrb.w r1, [sp, #10]",
        f"ldr r1, ={FILM_PEER:#x}\nldrb r1, [r1]\ncmp r1, #1\nbne finish\n"
        "ldr r1, =0x20000af9\nldrb r1, [r1]\ntst r1, #0x13\nbne finish\n"
        "ldrb.w r1, [sp, #10]",
    )
    if fttl:
        status = replace_once(
            status, "ldrb.w r1, [sp, #10]",
            "ldr r1, =0x20000828\nldrb r1, [r1]\ncmp r1, #0\nbne finish\nldrb.w r1, [sp, #10]",
        )
    if dock_screen:
        if not (boot_rx_fast and probe_q and contact_test and camera_detect) or runtime_x5:
            raise ValueError("dock diagnostics require BB10 with the D188 runtime slot free")
        # Snapshot actual D1 bytes 2 and 3 before the native checksum calculation.
        # Both registers are restored by the original epilogue and D1 is unchanged.
        status = replace_once(status, "finish:\npop {r1, r2}", """finish:
ldrh r1, [sp, #10]
ldr r2, =0x2001d188
strh r1, [r2]
pop {r1, r2}""")
    peer = PEER_REVISION
    if trace_main:
        # Keep older laboratory shoes working while the body updates.
        revisions = [FILM_SHOE_REVISION, TRACE_MAIN_REVISION]
        if trace_late:
            revisions.append(TRACE_LATE_REVISION)
        if trace_retry:
            revisions.append(TRACE_LATE_RETRY_REVISION)
        if trace_final:
            revisions.append(TRACE_LATE_FINAL_REVISION)
        if trace_latch:
            revisions.append(TRACE_LATCH_REVISION)
        if probe_q:
            revisions.append(Q_PROBE_REVISION)
        if probe_q_repair:
            revisions.append(Q_PROBE_REPAIR_REVISION)
        if long_stop:
            revisions.append(TRACE_LONG_STOP_REVISION)
        if wake_trace:
            revisions.append(TRACE_WAKE_REVISION)
        if contact_test:
            revisions.append(TRACE_CONTACT_REVISION)
        if split_routing:
            revisions.append(TRACE_SPLIT_FTTL_REVISION)
        if wireless_fttl:
            revisions.append(WIRELESS_FTTL_REVISION)
        if camera_detect:
            revisions.append(FTTL_CAMERA_DETECT_REVISION)
        if split_mode_guard:
            revisions.append(FTTL_SPLIT_MODE_REVISION)
        matches = "".join(f"cmp r2, #{revision}\nbeq matched\n" for revision in revisions[:-1])
        peer = replace_once(
            peer,
            f"cmp r2, #{FILM_SHOE_REVISION}\nbne store",
            matches + f"cmp r2, #{revisions[-1]}\nbne store\nmatched:",
        )
        if probe_q:
            peer = replace_once(peer, ".org 0x80", f".org {peer_offset(probe_q, boot_rx_fast, runtime_x5, dock_screen, quiet_idle):#x}")
            peer = replace_once(peer, "cmp r0, #2\nbne store", f"""cmp r0, #2
bne probe_clear_peer
ldr r0, ={Q_PROBE_PEER:#x}
strb r2, [r0]
b probe_peer_saved
probe_clear_peer:
ldr r0, ={Q_PROBE_PEER:#x}
movs r3, #0
strb r3, [r0]
b store
probe_peer_saved:""")
    if refresh_fttl_ui:
        if not (fttl and camera_detect and trace_main and probe_q):
            raise ValueError("FTTL mode refresh requires Nikon peer revision tracking")
        peer = replace_once(
            peer,
            f"ldr r3, ={FILM_PEER:#x}\nmovs r0, #0",
            f"push {{r1, lr}}\nldr r3, ={FILM_PEER:#x}\nldrh r1, [r3]\nmovs r0, #0",
        )
        # BB parsing runs in the dock SPI interrupt. Invalidate only the native
        # mode cache here. The foreground owns rendering and the FEC controls.
        peer = replace_once(peer, "store:\nstrb.w r2, [r6, #0x35]\nbx lr", f"""store:
ldr r3, ={FILM_PEER:#x}
ldrh r0, [r3]
cmp r0, r1
beq peer_label_current
orrs r0, r1
tst r0, #1
beq peer_label_current
ldr r3, ={FTTL_MODE_CACHE:#x}
movs r0, #0xff
strb r0, [r3]
peer_label_current:
strb.w r2, [r6, #0x35]
pop {{r1, pc}}""")
    return router, menu, status + peer

def assemble(source, tools_dir, temp_dir):
    obj, binary = temp_dir / "body.o", temp_dir / "body.text"
    subprocess.run(
        [
            tools_dir / "llvm-mc",
            "-triple",
            "thumb-none-eabi",
            "-filetype=obj",
            "-o",
            obj,
        ],
        input=source,
        text=True,
        check=True,
    )
    # objcopy alone would leave any unresolved branch at its placeholder.
    relocs = subprocess.check_output([tools_dir / "llvm-readobj", "-r", obj], text=True)
    if "R_ARM_" in relocs:
        raise ValueError(f"unresolved ARM relocation in application block:\n{relocs}")
    subprocess.run(
        [tools_dir / "llvm-objcopy", "-O", "binary", "-j", ".text", obj, binary],
        check=True,
    )
    return binary.read_bytes()

def replace_at(image, offset, old, new):
    if len(new) != len(old) or image[offset : offset + len(old)] != old:
        raise ValueError(f"unexpected V1.18 application bytes at {offset:#x}")
    image[offset : offset + len(new)] = new

def branch(image, offset, target, original, *, link=True):
    # All branches here are aligned, forward Thumb-2 B.W/BL in the low 4 MiB.
    delta = target - (offset + 4)
    if delta < 0 or delta >= 0x400000 or delta & 1:
        raise ValueError(f"unsupported branch distance {delta:#x}")
    first = 0xF000 | (delta >> 12)
    second = (0xF800 if link else 0xB800) | ((delta >> 1) & 0x7FF)
    before = bytes.fromhex(original)
    after = struct.pack("<HH", first, second) + bytes.fromhex("00bf") * (
        (len(before) - 4) // 2
    )
    replace_at(image, offset, before, after)

def peer_offset(probe_q, boot_rx_fast, runtime_x5, dock_screen=False, quiet_idle=False):
    if quiet_idle:
        return 0xE0
    if dock_screen:
        return 0xD0
    if runtime_x5:
        return 0x100
    if boot_rx_fast:
        return 0xC0
    return 0xA0 if probe_q else 0x80

def build_body(
    stock: bytes, llvm_dir=None, *, trace=False, trace_main=False, trace_late=False,
    trace_retry=False, trace_final=False, trace_latch=False, probe_q=False,
    probe_q_repair=False, boot_rx_fast=False, runtime_x5=False,
    film_limit_us=FILM_LIMIT_US, long_stop=False, wake_trace=False, contact_test=False, fttl=False,
    split_routing=False, wireless_fttl=False, camera_detect=False, refresh_fttl_ui=False, dock_screen=False,
    split_mode_guard=False, quiet_idle=False, omit_legacy_gate=False,
) -> bytes:
    if omit_legacy_gate and not (fttl and quiet_idle and trace and boot_rx_fast):
        raise ValueError("Clean dispatch requires the replacement metered single-start entry")
    if film_limit_us not in (FILM_LIMIT_US, FILM_LIMIT_1MS_US):
        raise ValueError("unsupported Film TTL timeout")
    if runtime_x5 and not boot_rx_fast:
        raise ValueError("runtime X5 maintenance requires the dock receive repair")
    if boot_rx_fast and not probe_q_repair:
        raise ValueError("the dock receive change requires the repaired Q probe")
    if probe_q_repair and not (probe_q and trace_main):
        raise ValueError("the repaired Q probe requires the original probe diagnostics")
    if sha256(stock).hexdigest() != MAIN:
        raise ValueError("expected the exact rectangular iT32 V1.18 factory image")
    heap = struct.unpack_from("<4I", stock, HEAP_BASE_LITERAL)
    if heap != (FILM_SETTINGS, 0x2001FB80, 0x2001D380, 0x2001D380):
        raise ValueError("unexpected iT32 heap/stack layout")
    zero = struct.unpack_from("<4I", stock, SCATTER_TABLE + 16)
    if zero != (L + 0x90274, 0x200011A8, 0x1E9D8, L + 0x228):
        raise ValueError("unexpected startup zero-initialization descriptor")
    if stock[0x90274:0xA0000] != b"\xff" * (0xA0000 - 0x90274):
        raise ValueError("body alignment space changed")

    tools_dir = Path(llvm_dir) if llvm_dir else llvm_directory()
    with tempfile.TemporaryDirectory() as tmp:
        router, menu, status = [
            assemble(source, tools_dir, Path(tmp))
            for source in body_sources(
                trace=trace, trace_main=trace_main, trace_late=trace_late, trace_retry=trace_retry,
                trace_final=trace_final, trace_latch=trace_latch,
                probe_q=probe_q, probe_q_repair=probe_q_repair, boot_rx_fast=boot_rx_fast,
                runtime_x5=runtime_x5, film_limit_us=film_limit_us, long_stop=long_stop,
                wake_trace=wake_trace, contact_test=contact_test, fttl=fttl,
                split_routing=split_routing, wireless_fttl=wireless_fttl, camera_detect=camera_detect,
                refresh_fttl_ui=refresh_fttl_ui, dock_screen=dock_screen,
                split_mode_guard=split_mode_guard, quiet_idle=quiet_idle,
            )
        ]

    image = bytearray(stock)
    if quiet_idle:
        with tempfile.TemporaryDirectory() as tmp:
            idle = assemble(idle_policy_source(), tools_dir, Path(tmp))
        if not idle or len(idle) > IDLE_POLICY_END - IDLE_POLICY:
            raise ValueError("FTTL idle policy overlaps the next body block")
        replace_at(image, IDLE_POLICY, b"\xff" * len(idle), idle)
        branch(image, 0x138C, IDLE_POLICY, "09480178", link=False)
        branch(image, 0x23390, IDLE_POLICY + 4, "3048a8f80010", link=False)
    # The current start is installed by add_telemetry, only the wait tail
    # remains live. Keep its original address for the ordinary M/TTL path.
    first_gate = 0x40 if omit_legacy_gate else 0
    for begin, end, data in (
        (GATE + first_gate, ROUTER, L_CODE[first_gate:]),
        (ROUTER, MENU, router),
        (MENU, STATUS, b"" if fttl else menu),
        (STATUS, DOCK_RX_GAP_END if boot_rx_fast else GAP_END, status),
    ):
        if len(data) > end - begin:
            raise ValueError(f"application block at {begin:#x} too long")
        replace_at(image, begin, b"\xff" * len(data), data)

    heap_base = FILM_SETTINGS + (40 if runtime_x5 else 8)
    if wake_trace:
        heap_base = WAKE_TRACE_HEAP_BASE
    if contact_test:
        heap_base = CONTACT_TEST_HEAP_BASE
    replace_at(
        image,
        HEAP_BASE_LITERAL,
        struct.pack("<I", FILM_SETTINGS),
        struct.pack("<I", heap_base),
    )
    branch(image, 0xBF40, ROUTER, "9a4edff86cb2")
    if not omit_legacy_gate:
        branch(image, 0x13444, ROUTER + 0x100, "c8f81890")
    branch(image, 0x134C0, ROUTER + 0x140, "286910f4803ffbd0")
    branch(image, 0x134EC, ROUTER + 0x180, "62b6bde8f09f")
    if not fttl:
        branch(image, 0x506BC, MENU + 0x180, "00f009bd", link=False)
        branch(image, 0x506C4, MENU + 0x180, "00f005bd", link=False)
    branch(image, 0x1C7F4, STATUS, "d1208df81700")
    branch(image, 0x1CCB6, STATUS + peer_offset(probe_q, boot_rx_fast, runtime_x5, dock_screen, quiet_idle), "627886f83520")
    return bytes(image)
