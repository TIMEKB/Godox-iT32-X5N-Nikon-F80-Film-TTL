"""Offline builder for FTTL F1.0. No live device operations."""

from contextlib import ExitStack, redirect_stdout
from functools import partial
from hashlib import md5, sha256
from io import StringIO
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from threading import RLock
from unittest.mock import patch
import json

import build_it32_film_ttl as kit
import godox_it32_body_build as body
import godox_it32_bb14_guard as guard
import godox_it32_bb14_cold as cold
import godox_it32_clean_runtime as runtime
import godox_it32_clean_ui as ui
import godox_it32_clean_rx as rx
import godox_it32_clean_patch as targets
import godox_it32_split_fttl_body as split
import godox_it32_telemetry_build as telemetry
import godox_x5n_clean as xs
import godox_it32_shoe_build as dock
from godox_it32_llvm import compile_hal
from godox_it32_body_build import replace_once, replace_at, branch

HERE = Path(__file__).resolve().parent
_build_lock = RLock()
REV = targets.REV
PROFILES, NAMES = targets.PROFILES, targets.NAMES
DIGESTS, SHOES = targets.DIGESTS, targets.SHOES
if not (
    REV == (runtime.PHOTO, runtime.ENGINEERING) == ui.REVISIONS
    and REV == tuple(xs.REVISION[i] for i in (False, True))
    and targets.FACTORY == kit.MAIN
):
    raise ValueError("Clean target table disagrees with firmware sources")


def pinned(image, *, engineering):
    if type(engineering) is not bool:
        raise ValueError("select Photo or Engineering")
    targets.check_image(image, engineering=engineering)
    return b"F100" + bytes((5, REV[engineering], engineering, 0))


def factory(archive=kit.FACTORY_PACKAGE):
    return targets.read_stock(archive)


def idle_policy(original, engineering):
    asm = original()
    # Native RX may clear the dock's brand on detachment. Its existing
    # authenticated peer/version must still match, and Wi-Off requires Nikon.
    asm = replace_once(
        asm,
        """    ldr r1, =0x200000bc
    ldrb r2, [r1]
    cmp r2, #2
    bne done""",
        """    ldr r1, =0x200000bc
    ldrb r2, [r1]
    cmp r2, #2
    beq idle_peer_valid
    cmp r2, #0
    bne done
    ldr r1, =0x20000828
    ldrb r2, [r1]
    cmp r2, #4
    bne done
idle_peer_valid:""",
    )
    if not engineering:
        for offset in (1, 2):
            asm = replace_once(
                asm,
                f"""    ldr r1, =0x2001d1a1
    strb r2, [r1]
    ldrb r0, [r1, #{offset}]
    adds r0, #1
    strb r0, [r1, #{offset}]
""",
                "",
            )
    return asm


def clean_sources(original, rev, **options):
    router, menu, status = guard.guarded_sources(original, required_revision=rev, **options)
    # A bad legacy journal must remain locked until the user explicitly confirms.
    # In the existing FTTL PB15 handler r0 points to the mode and r1 is 1.
    # Dismiss the game even if the native ready/thermal checks inhibit a flash.
    if ui.STATE + 92 != body.FILM_SETTINGS + 0xF4:
        raise ValueError("UI dismissal byte moved")
    router = replace_once(
        router,
        "cmp r1, #1\nbne stock\nldr r1, =0x200000bc",
        "cmp r1, #1\nbne check_mode\nstrb.w r1, [r0, #0xf4]\nldr r1, =0x200000bc",
    )
    router = replace_once(
        router,
        "stock:\nldr r6, =0x200009ec",
        "check_mode:\ncmp r1, #2\nbeq inhibited\nstock:\nldr r6, =0x200009ec",
    )
    # Call the same V1.18 M table + voltage law as the wireless limit.
    # All pre-existing mode/temperature/charge/peer guards have already run.
    # The IRQ prologue saved r4-r12 and LR. r6 holds the mode pointer.
    router = replace_once(
        router,
        "movw r1, #1000\nstrh r1, [r4]",
        f"ldr r3, ={ui.L + ui.APP + 5:#x}\n"
        "blx r3\nstrh r0, [r4]",
    )
    # The active gate start is in the metering wrapper. Erase the retired
    # trampoline completely without moving the live wait or restore slots.
    a, b = router.index(".org 0x100"), router.index(".org 0x140")
    router = router[:a] + replace_once(router[b:], ".org 0x140", ".org 0x140, 0xff")
    # Recognise the other profile solely for discovery and firmware update.
    status = replace_once(
        status,
        f"cmp r2, #16\nbeq matched\ncmp r2, #{rev}\nbne store\nmatched:",
        f"cmp r2, #16\nblo store\ncmp r2, #{REV[-1]}\nbhi store\nmatched:",
    )
    if rev == runtime.PHOTO:
        status = replace_once(status, "ldrh r1, [sp, #10]\nldr r2, =0x2001d188\nstrh r1, [r2]\n", "")
    return router, menu, status


# These are the two body-only format strings used by the native About panel.
# Preserve G3 product identification, X5 version fields and the vendor trailer.
DEVICE_INFO = (
    (0x4F4A0, b"Version: V%d.%d%d\0"),
    (0x4F4F8, "固件版本: V%d.%d%d\0".encode()),
)


def version_format(fmt):
    return fmt.replace(b"V%d.%d%d", b"F%d.%d\0\0")


def cold_start(image, rev):
    # The new boot veneer consumes the native sample from r1. A fast BB reply
    # still requires a verified BB frame, Nikon, phase 1 and both guards clear.
    asm = replace_once(
        cold.ASM, "mov r0,r1\n    ldr r3,=0x0809edd9", f"ldr r3,={cold.L + telemetry.X5_BOOT_ENTRY + 1:#x}"
    )
    asm = replace_once(
        asm,
        "cmp r2,#0x12\n    bne native_bb",
        f"""cmp r2,#{rev}
    beq native_bb
    cmp r2,#0x12
    beq eligible_bb
    cmp r2,#0x14
    blo native_bb
    cmp r2,#0x19
    bhi native_bb
eligible_bb:""",
    )
    asm = replace_once(
        asm,
        "cmp r1,#0x12\n    bne d1_return",
        """ldr r2,=0x2001d184
    ldrb r2,[r2]
    cmp r1,r2
    bne d1_return""",
    )
    src = (
        f"#define IT32_CLEAN_TARGET {rev}U\n"
        + (HERE / "it32_bb14_cold.c").read_text()
        + "\n__asm__("
        + json.dumps(asm)
        + ");\n"
    )
    with TemporaryDirectory() as d:
        p = Path(d) / "clean.c"
        p.write_text(src)
        code = compile_hal(source=p, vma=cold.L + cold.START)
    if cold.START + len(code) > ui.font.SLOT:
        raise ValueError("cold start overlaps the CJK font slot")
    out = bytearray(image)
    # Preserve RC3's early exit from Nikon modelling flash. Normal Multi is separate.
    before = bytes.fromhex("012800f03e81022818bfbde8f09f288820f00800")
    replace_at(out, 0x21B1E, before, before[:8] + b"\x00\xbf" + before[10:])
    # Pass 1 and 0 to the two-field About format. The factory trailer is unchanged.
    replace_at(out, 0x4F2B6, bytes.fromhex("08214ff00103305c1a46"),
               bytes.fromhex("00214ff00003305c0122"))
    for offset, fmt in DEVICE_INFO:
        replace_at(out, offset, fmt, version_format(fmt))
    replace_at(out, cold.START, b"\xff" * len(code), code)
    branch(out, 0x49B82, cold.START, "47f053fb00bf00bf00bf")
    branch(out, 0x1CCB6, cold.START + 4, "73f093fe00bf", link=False)
    branch(out, 0x9091A, cold.START + 8, "bdf80a10", link=False)
    branch(out, 0x49C96, cold.START + 12, "47f0cdfa")
    size = kit.PAYLOAD_SIZE
    out[size : size + 16] = md5(out[:size]).digest()
    return bytes(out)


def build(stock, *, engineering):
    """Build one complete immutable body + paired X5 N image, never patch an RC."""
    if type(engineering) is not bool or sha256(stock).hexdigest() != kit.MAIN:
        raise ValueError("explicit boolean profile and square V1.18 are required")
    rev = REV[engineering]
    with (
        _build_lock,
        runtime.context(engineering=engineering),
        ui.context(engineering=engineering),
        ExitStack() as stack,
        redirect_stdout(StringIO()),
    ):
        for mod in (kit, dock, telemetry, body):
            stack.enter_context(patch.object(mod, "FTTL_SPLIT_MODE_REVISION", rev))
        stack.enter_context(
            patch.object(body, "body_sources", partial(clean_sources, body.body_sources, rev))
        )
        stack.enter_context(
            patch.object(
                body, "idle_policy_source", partial(idle_policy, body.idle_policy_source, engineering)
            )
        )
        stack.enter_context(patch.object(body, "CONTACT_TEST_HEAP_BASE", rx.STATE))
        stack.enter_context(patch.object(kit, "build_body", partial(kit.build_body, omit_legacy_gate=True)))
        stack.enter_context(
            patch.object(
                kit,
                "build_shoe",
                partial(kit.build_shoe, photo_extension=partial(xs.photo, engineering=engineering)),
            )
        )
        stack.enter_context(patch.object(split, "apply_split_fttl_body", rx.apply))
        image = kit.build(stock=stock, quiet_idle=True)
        image = ui.apply(image, engineering=engineering)
        from godox_it32_film_led import install_led_shortcut
        led = bytearray(cold_start(image, rev))
        install_led_shortcut(led, rev)
        led[targets.CUT:targets.CUT + 16] = md5(led[:targets.CUT]).digest()
        image = bytes(led)
    validate(image, stock, engineering=engineering)
    return image


def validate(image, stock, *, engineering):
    cut = kit.PAYLOAD_SIZE
    start, end = kit.SHOE_OFFSET, kit.SHOE_END
    if (
        len(image) != len(stock)
        or kit.g3_label(image) != kit.FACTORY_LABEL
        or image[cut : cut + 16] != md5(image[:cut]).digest()
        or image[cut + 16 :] != stock[cut + 16 :]
        or image[:256] != stock[:256]
        or image[start : start + 176] != stock[start : start + 176]
        or image[end:cut] != stock[end:cut]
        or image[start:end] == stock[start:end]
    ):
        raise ValueError("package, factory vectors or other shoes changed")
    if any(image[start + i] != REV[engineering] for i in (0x3AB2, 0x4C1E)):
        raise ValueError("wrong X5 N revision")
    if image[body.HEAP_BASE_LITERAL : body.HEAP_BASE_LITERAL + 4] != pack("<I", ui.HEAP):
        raise ValueError("incorrect lamp heap boundary")
    for offset, fmt in DEVICE_INFO:
        if stock[offset : offset + len(fmt)] != fmt or image[offset : offset + len(fmt)] != version_format(fmt):
            raise ValueError("body About panel version changed")
    if image[0x4F2B6:0x4F2C0] != bytes.fromhex("00214ff00003305c0122"):
        raise ValueError("unexpected F1.0 About digits")
    ui.symbols(image, engineering=engineering)
