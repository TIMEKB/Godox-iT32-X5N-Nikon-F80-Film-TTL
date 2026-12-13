"""Shared V1.18 helper for FTTL F1.18. Historical entry points omitted."""
from hashlib import sha256

from pathlib import Path

from struct import pack, unpack_from

from subprocess import check_output, run

from tempfile import TemporaryDirectory

from godox_x5n_inspect import X5N

BASE = 0x08002000

SLOT = 0x7300

SAMPLE_PC = BASE + SLOT + 0x60

SHOE_STATUS = 0x2000031F

POLL_FAILED_MASK = 0x40

FILM_SHOE_REVISION = 5

TRACE_MAIN_REVISION = 3

TRACE_LATE_REVISION = 2

TRACE_LATE_RETRY_REVISION = 6

TRACE_LATE_FINAL_REVISION = 7

TRACE_LATCH_REVISION = 8

TRACE_Q_PROBE_REVISION = 9

TRACE_Q_PROBE_REPAIR_REVISION = 10

TRACE_LONG_STOP_REVISION = 11

TRACE_WAKE_REVISION = 12

TRACE_CONTACT_REVISION = 13

TRACE_SPLIT_FTTL_REVISION = 14

WIRELESS_FTTL_REVISION = 15

FTTL_CAMERA_DETECT_REVISION = 16

FTTL_SPLIT_MODE_REVISION = 17

SHOE_ASM = f"""
.syntax unified
.cpu cortex-m0
.thumb
.text
select_route:
    ldr r1, ={SHOE_STATUS:#010x}
    ldrb r1, [r1]
    lsls r1, #24
    bmi film_route
    cmp r0, #1
    bne direct
    mov r1, lr
    adds r1, #0x14
    bx r1
direct:
    bx lr
.ltorg
.org 0x20
film_route:
    lsls r1, #1
    bmi done
    ldr r0, [r7]
    lsls r0, #18
    lsrs r0, #30
    bne done
    ldr r0, [r5]
    lsls r0, #25
    bmi done
    ldr r3, =0x840
    ldr r0, [r7, #16]
    ands r0, r3
    cmp r0, #64
    bne done
    ldr r0, [r6, #16]
    lsls r0, #23
    bmi done
    movs r2, #128
    str r2, [r6, #40]
    ldr r1, =5000
    b sample_x_and_stop
.ltorg
.org 0x60
sample_x_and_stop:
    ldr r0, [r7, #16]
    ands r0, r3
    cmp r0, #64
    bne release_sync
    ldr r0, [r6, #16]
    lsls r0, #23
    bmi release_sync
    subs r1, #1
    bne sample_x_and_stop
release_sync:
    str r2, [r6, #24]
done:
    ldr r0, =0x08002F8F
    bx r0
.ltorg
.org 0xA0
end_status_poll:
    cmp r5, #0
    beq cleanup
    ldr r1, ={SHOE_STATUS:#010x}
    ldrb r2, [r1]
    lsls r0, r2, #24
    bpl cleanup
    movs r0, #{POLL_FAILED_MASK}
    orrs r2, r0
    strb r2, [r1]
cleanup:
    ldr r0, =0x080071AD
    bx r0
.ltorg
.org 0xC0
check_quench_interrupt:
    ldr r0, ={SHOE_STATUS:#010x}
    ldrb r0, [r0]
    lsls r0, #24
    bpl stock_quench
    movs r0, #64
    str r0, [r5, #20]
    ldr r0, =0x08002FB7
    bx r0
stock_quench:
    ldr r0, [r5, #20]
    lsls r0, #25
    bx lr
.ltorg
"""

def build_shoe(
    stock_shoe: bytes, llvm_bin=None, *,
    trace=False, trace_main=False, trace_late=False, trace_retry=False, trace_final=False,
    trace_latch=False, probe_q=False, probe_q_repair=False, long_stop=False, wake_trace=False,
    contact_test=False, split_fttl=False, wireless_fttl=False, camera_detect=False,
    split_mode_guard=False, photo_extension=None,
) -> bytes:
    """Build the same-length Nikon subimage for the selected body firmware."""
    if split_mode_guard and not camera_detect:
        raise ValueError("BB11 requires the firmware with BB10 camera detection")
    if camera_detect and not wireless_fttl:
        raise ValueError("FTTL camera detection requires the wireless FTTL base")
    if wireless_fttl and not split_fttl:
        raise ValueError("wireless FTTL requires the split routing fix")
    if split_fttl and not contact_test:
        raise ValueError("split routing requires the contact diagnostic base")
    if probe_q_repair and not probe_q:
        raise ValueError("the PA6 probe repair requires the PA6 probe")
    if long_stop and not probe_q_repair:
        raise ValueError("long STOP observation requires the repaired PA6 diagnostics")
    if wake_trace and not long_stop:
        raise ValueError("wake observation requires the long STOP firmware base")
    if contact_test and not wake_trace:
        raise ValueError("the contact test requires the wake trace hook sites")
    if probe_q and not (trace and trace_late and trace_latch):
        raise ValueError("the PA6 probe requires latched Film TTL diagnostics")
    if len(stock_shoe) != 0x8000 or sha256(stock_shoe).hexdigest() != X5N:
        raise ValueError("expected the original iT32 V1.18 32 KiB X5 N image")
    # The read/write initializer ends at the compressed data boundary 0x7264.
    # The zero-fill record independently covers the entire approved status cache.
    zi_source, zi_dest, zi_size, _ = unpack_from("<4I", stock_shoe, 0x7174)
    if zi_source != BASE + 0x7264 or not (zi_dest <= SHOE_STATUS < zi_dest + zi_size):
        raise ValueError("unexpected stock X5 N scatter layout")
    if stock_shoe[0x7264:] != bytes([255]) * (0x8000 - 0x7264):
        raise ValueError("unavailable X5 N flash tail")
    out = bytearray(stock_shoe)
    source = SHOE_ASM
    if split_fttl:
        # PB8 goes high at detachment before the native debounce state updates.
        # Restore the original route and interrupt handling even with stale D0 data.
        source = source.replace(
            "select_route:\n",
            "select_route:\n    ldr r1, [r6, #16]\n    lsls r1, #23\n    bmi stock_route\n",
        ).replace(
            "    bmi film_route\n    cmp r0, #1",
            "    bmi film_route\nstock_route:\n    cmp r0, #1",
        ).replace(
            "check_quench_interrupt:\n",
            "check_quench_interrupt:\n    ldr r0, [r6, #16]\n    lsls r0, #23\n    bmi stock_quench\n",
        )
    hooks = [
        (0x0F2C, 0x00, "012809d0"),
        (0x4F90, 0xA0, "00f00cf9"),
        (0x0F98, 0xC0, "68694006"),
    ]
    if trace:
        from godox_x5n_trace import TRACE_HOOKS, TRACE_HEAP_BASE, reserve_trace, trace_assembly
        from godox_x5n_trace_link import LINK_COPY, TRACE_BYTES, TRACE_LINK_HOOKS, trace_link_assembly

        reserve_trace(out)
        if unpack_from("<I", out, 0x164)[0] != TRACE_HEAP_BASE:
            raise ValueError("trace RAM was not reserved")
        trace_bytes = TRACE_BYTES + (8 if probe_q else 0)
        out[0x164:0x168] = pack("<I", LINK_COPY + trace_bytes)
        if trace_late:
            from godox_x5n_trace import TRACE_LATE_HOOKS, TRACE_RAM, trace_late_assembly

            source = (
                trace_assembly(source, late=True, latch=True)
                if trace_latch else trace_assembly(source, late=True)
            )
            hooks.extend(TRACE_LATE_HOOKS)
        else:
            source = trace_assembly(source)
        cleanup = "cleanup:\n    ldr r0, =0x080071AD\n    bx r0"
        if source.count(cleanup) != 1:
            raise ValueError("unexpected X5 status polling cleanup")
        source = source.replace(cleanup, "cleanup:\n    b diag_finish_poll")
        source += trace_link_assembly(late=trace_retry, trace_bytes=trace_bytes)
        hooks.extend(TRACE_HOOKS)
        hooks.extend(TRACE_LINK_HOOKS)
        if trace_main:
            from godox_x5n_trace_link import TRACE_MAIN_HOOKS, X5_TRACE_MAIN_ASM

            source += X5_TRACE_MAIN_ASM
            hooks.extend(TRACE_MAIN_HOOKS)
        if trace_late:
            late_source = (
                trace_late_assembly(stable=True, latch=True, split_fttl=split_fttl)
                if trace_latch else trace_late_assembly(stable=trace_final, split_fttl=split_fttl)
            )
            source += late_source.replace("TRACE_RAM", hex(TRACE_RAM))
        if probe_q:
            from godox_x5n_q_probe import Q_PROBE_REPAIR_HOOK, add_q_probe

            source = add_q_probe(source, probe_q_repair=probe_q_repair, long_stop=long_stop)
            if probe_q_repair and not wake_trace:
                hooks.append(Q_PROBE_REPAIR_HOOK)
        if long_stop:
            from godox_x5n_trace import extend_stop_observation

            source = extend_stop_observation(source)
        if wake_trace:
            from godox_x5n_wake_trace import (
                CONTACT_HEAP_BASE, WAKE_HEAP_BASE, WAKE_HOOKS, WAKE_RAM, add_wake_trace,
            )

            heap_base = CONTACT_HEAP_BASE if contact_test else WAKE_HEAP_BASE
            if wireless_fttl:
                from godox_x5n_split_fttl import (
                    SPLIT_HEAP_BASE, SPLIT_KEEP_AWAKE_HOOKS, SPLIT_WIRELESS_HOOKS, add_split_wireless,
                )

                heap_base = SPLIT_HEAP_BASE
            if LINK_COPY + trace_bytes != WAKE_RAM or heap_base > 0x20000810:
                raise ValueError("unexpected X5 wake trace layout")
            out[0x164:0x168] = pack("<I", heap_base)
            source = add_wake_trace(source, contact_test=contact_test)
            if split_fttl:
                # The added timer guard extends the preceding code by one word.
                from godox_x5n_q_probe import replace_probe_site
                from godox_x5n_wake_trace import WAKE_FLUSH_ENTRY

                source = replace_probe_site(
                    source, f".org {WAKE_FLUSH_ENTRY:#x}\n", f".org {WAKE_FLUSH_ENTRY + 4:#x}\n",
                )
            hooks.extend(WAKE_HOOKS)
            if wireless_fttl:
                source = add_split_wireless(source, keep_split_awake=camera_detect,
                                            split_mode_guard=split_mode_guard)
                hooks.extend(SPLIT_WIRELESS_HOOKS)
            if camera_detect:
                from godox_x5n_fttl_recognition import (
                    RECOGNITION_PATCHES, RECOGNITION_PREFIX_ASM, RECOGNITION_PREFIX_OFFSET,
                    add_fttl_recognition,
                )

                hooks.extend(SPLIT_KEEP_AWAKE_HOOKS)
                source = add_fttl_recognition(source) + RECOGNITION_PREFIX_ASM
                hooks.extend((site, entry - SLOT, original) for site, entry, original in RECOGNITION_PATCHES)
    if photo_extension is not None:
        if not (camera_detect and split_mode_guard and wireless_fttl and long_stop):
            raise ValueError("unexpected base for photo extension")
        source, hooks = photo_extension(source, hooks)
        # A compact extension may omit both recorder buffers entirely.
        # Validate its high-water mark against the donor's original C heap.
        if hasattr(hooks, "heap_base"):
            floor = unpack_from("<I", stock_shoe, 0x164)[0]
            if not floor <= hooks.heap_base <= heap_base or hooks.heap_base % 8:
                raise ValueError("X5 extension heap boundary")
            out[0x164:0x168] = pack("<I", hooks.heap_base)
    if llvm_bin is None:
        from godox_it32_llvm import llvm_directory
        llvm_bin = llvm_directory()
    with TemporaryDirectory() as tmp:
        obj = Path(tmp, "shoe.o")
        raw = Path(tmp, "shoe.text")
        run(
            [
                Path(llvm_bin, "llvm-mc"),
                "-triple=thumb-none-eabi",
                "-filetype=obj",
                "-o",
                obj,
            ],
            input=source,
            text=True,
            check=True,
        )
        if "R_ARM_" in check_output([Path(llvm_bin, "llvm-readobj"), "-r", obj], text=True):
            raise ValueError("unresolved ARM relocation in X5 N extension")
        run(
            [Path(llvm_bin, "llvm-objcopy"), "-O", "binary", "-j", ".text", obj, raw],
            check=True,
        )
        code = raw.read_bytes()
        if photo_extension is not None:
            # Keep the same two vector entry points, but allow Thumb-1 BL
            # across the previous section boundary in the photo image.
            head = SLOT - RECOGNITION_PREFIX_OFFSET
            if len(code) <= head:
                raise ValueError("truncated X5 photo section")
            out[RECOGNITION_PREFIX_OFFSET:SLOT], code = code[:head], code[head:]
        elif camera_detect:
            prefix = Path(tmp, "shoe.fttl_recognition")
            run(
                [Path(llvm_bin, "llvm-objcopy"), "-O", "binary", "-j", ".fttl_recognition", obj, prefix],
                check=True,
            )
            leds = prefix.read_bytes()
            if not leds or len(leds) > SLOT - RECOGNITION_PREFIX_OFFSET:
                raise ValueError("FTTL recognition does not fit before the flash extension")
            out[RECOGNITION_PREFIX_OFFSET:RECOGNITION_PREFIX_OFFSET + len(leds)] = leds
    if not code or len(code) > len(stock_shoe) - SLOT:
        raise ValueError("X5 N extension does not fit the flash tail")
    out[SLOT : SLOT + len(code)] = code
    for site, entry, original in hooks:
        original = bytes.fromhex(original)
        delta = SLOT + entry - site - 4
        if delta & 1 or not 0 < delta < 0x400000 or len(original) not in (4, 6):
            raise ValueError("unexpected Thumb branch displacement")
        replacement = pack("<HH", 0xF000 | (delta >> 12), 0xF800 | ((delta >> 1) & 0x7FF))
        replacement += b"\x00\xbf" * ((len(original) - 4) // 2)
        if out[site : site + len(original)] != original:
            raise ValueError(f"unexpected X5 N instructions at {site:#x}")
        out[site : site + len(original)] = replacement
    # Stock V1.18 announces 04 and already accepts 05. Keep the existing
    # handshake and cold-update behavior on both the custom and stock bodies.
    for site in (0x3AB2, 0x4C1E):
        if out[site : site + 2] != b"\x04\x21":
            raise ValueError(f"unexpected X5 N version source at {site:#x}")
        if split_mode_guard:
            out[site] = FTTL_SPLIT_MODE_REVISION
        elif camera_detect:
            out[site] = FTTL_CAMERA_DETECT_REVISION
        elif wireless_fttl:
            out[site] = WIRELESS_FTTL_REVISION
        elif split_fttl:
            out[site] = TRACE_SPLIT_FTTL_REVISION
        elif contact_test:
            out[site] = TRACE_CONTACT_REVISION
        elif wake_trace:
            out[site] = TRACE_WAKE_REVISION
        elif long_stop:
            out[site] = TRACE_LONG_STOP_REVISION
        elif probe_q_repair:
            out[site] = TRACE_Q_PROBE_REPAIR_REVISION
        elif probe_q:
            out[site] = TRACE_Q_PROBE_REVISION
        elif trace_latch:
            out[site] = TRACE_LATCH_REVISION
        elif trace_final:
            out[site] = TRACE_LATE_FINAL_REVISION
        elif trace_retry:
            out[site] = TRACE_LATE_RETRY_REVISION
        elif trace_late:
            out[site] = TRACE_LATE_REVISION
        else:
            out[site] = TRACE_MAIN_REVISION if trace_main else FILM_SHOE_REVISION
    return bytes(out)
