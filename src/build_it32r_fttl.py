# /// script
# requires-python = ">=3.11"
# dependencies = ["unicorn==2.1.4", "capstone==5.0.7"]
# ///
"""Offline iT32R F1.0 port. Input is the unmodified Godox round V1.02 ZIP.
Recompile the shared F1.0 sources. No square lamp image, USB or IAP needed.
"""

import re
from contextlib import redirect_stdout
from functools import partial
from hashlib import md5, sha256
from io import StringIO
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
from unittest.mock import patch

import godox_it32_clean as clean
import godox_it32_clean_runtime as runtime
import godox_it32_clean_ui as ui
import godox_it32_fttl_storage as journal
import godox_it32r_radio as radio
import godox_it32r_ui as panel
from godox_f80_ttl_lab import L_ASM
from godox_it32_body_build import assemble, branch, replace_at, replace_once
from godox_it32_llvm import llvm_directory
from godox_x5n_inspect import g3_label

HERE = Path(__file__).resolve().parent
LABEL = "iT32R_V1.02.bin"
STOCK = clean.targets.ROUND_FACTORY
L = 0x0800C000
START, END, CUT = clean.targets.START, clean.targets.END, clean.targets.CUT
MODE, STATE, SYNC, HEAP = 0x2001D1C0, 0x2001D258, 0x2001D2B8, 0x2001D338
NAMES = clean.targets.ROUND_NAMES
TAGS = (b"R100\x01\x18\x00\x00", b"R100\x01\x19\x01\x00")
PRODUCT, SERIAL = "iT32R Film Meter", "IT32RF01"


def check(ok, why):
    if not ok:
        raise ValueError(why)


def factory(path):
    return clean.targets.read_stock(path, model="it32r")


def verify_stock(data):
    check(sha256(data).hexdigest() == STOCK and g3_label(data) == LABEL, "Use original iT32R V1.02")
    check(sha256(data[START:END]).hexdigest() == clean.targets.FACTORY_X5, "Unexpected Nikon slot")
    check(unpack_from("<4I", data, 0x2B0) == (MODE, 0x2001FBC0, 0x2001D3C0, 0x2001D3C0), "Stack")
    check(unpack_from("<4I", data, 0x8F9A4) == (L + 0x8FEE4, 0x200011A4, 0x1EA1C, L + 0x228), "Scatter")
    check(data[0x8FEE4:START] == b"\xff" * (START - 0x8FEE4), "Application gap")
    panel.check_stock_ui(data)


# ROM addresses with Thumb bit. The X5, LVGL and RX sources have separate maps.
PORT = {
    0x08014673: 0x080145DF,
    0x0804080D: 0x08040795,
    0x08015149: 0x080150AD,
    0x08040973: 0x080408FB,
    0x080147D9: 0x08014745,  # journal continuations
    0x0801F20D: 0x0801F23D,
    0x0802F335: 0x0802F30D,
    0x0802F397: 0x0802F36F,
    0x08031815: 0x0803180D,
    0x08036C29: 0x08036BE1,
    0x08019B3D: 0x08019A85,
    0x080289BD: 0x08028975,
    0x08029E63: 0x08029E1B,
    0x08028DAF: 0x08028D67,
    0x0803E6B1: 0x0803E679,
    0x08036C89: 0x08036C41,
    0x20000BD8: 0x20000BDC,
    0x20001104: 0x20001100,
    0x20001420: 0x20001464,
    0x200014CC: 0x20001510,
    # 0x2001fb80..fbff would overlap the top of the native MSP by 64 bytes.
    0x2001FB80: SYNC,
    0x2001CD94: 0x2001CDD8,
    **{
        x: x + 2
        for x in (
            0x20000AB6,
            0x20000ACA,
            0x20000AE3,
            0x20000AF9,
            0x20000B1C,
            0x20000B42,
            0x20000B44,
            0x20000B5C,
            0x20000B70,
            0x20000B77,
            0x20000B83,
            0x20000B8E,
        )
    },
}
FIXED = {
    0x08016A9D,
    0x0800C7EF,
    0x0800D391,
    0x200000BB,
    0x200000BC,
    0x20000828,
    0x2000095D,
    0x200009EC,
    0x20000A03,
    0x20000A05,
    0x20000A06,
    0x20000A07,
    0x20000A10,
    0x20000A11,
    0x20000A21,
    0x20000A2C,
}


def relocate(text):
    def one(m):
        x = int(m[0], 16)
        if x in PORT:
            return hex(PORT[x])
        if 0x2001D180 <= x < 0x2001D380:
            return hex(x + 0x40)
        if 0x20001F28 <= x <= 0x20001F94:
            return hex(x + 0x44)
        if L <= x < L + 0x90000 or 0x20000000 <= x < 0x2001FC00:
            check(x in FIXED, f"Unreviewed address {x:#x}")
        return m[0]

    return re.sub(r"0x[0-9a-fA-F]{7,8}(?![0-9a-fA-F])", one, text)


class RoundRuntime(runtime.Runtime):
    def assembly(self):
        asm = super().assembly()
        # Preserve the original register allocation at +A74C and +13476/+134FA.
        asm = replace_once(
            asm, "mov.w r0, #0x10000\n    str r0, [r2, #24]", "mov.w r0, #0x800000\n    str r0, [r4, #24]"
        )
        check(asm.count("tst r1, #0x8000") == asm.count("str.w r9, [r8, #24]") == 2, "Gate sites")
        asm = asm.replace("tst r1, #0x8000", "tst r1, #0x20").replace(
            "str.w r9, [r8, #24]", "str.w r11, [r8, #24]"
        )
        asm = replace_once(asm, "str.w r10, [r8, #24]", "str.w r9, [r8, #24]")
        asm = replace_once(asm, "trace_boot_entry:\n    mov r0, r1", "trace_boot_entry:")
        if self.engineering:
            asm = replace_once(
                asm,
                "push.w {r4-r8, lr}\n    ldr r12, =0x08016871",
                "push {r4-r6, lr}\n    ldr r4, =0x40013c14\n    ldr r12, =0x08016a9d",
            )
        return asm

    def source(self):
        # Translate once, prior to C compilation, so LLVM can freely combine loads.
        src = super().source()
        for file in ("it32_film_meter.c", "it32_film_trace.c", "it32_film_usb.c"):
            src = replace_once(src, f'#include "{HERE / file}"', (HERE / file).read_text())
        src = src.replace('#include "it32_film_meter.h"', f'#include "{HERE}/it32_film_meter.h"')
        src = replace_once(
            src, f'#include "{HERE}/it32_film_x5_boot.c"', f'#include "{HERE}/it32r_x5_boot.c"'
        )
        src = replace_once(src, "#define CAP_CHANNEL_INDEX 2U", "#define CAP_CHANNEL_INDEX 5U")
        src = replace_once(
            src, "STOCK_BOOST_OUTPUT REG32(0x40020814U)", "STOCK_BOOST_OUTPUT REG32(0x40020014U)"
        )
        src = replace_once(src, "TRACE_PB15_MASK (1U << 15U)", "TRACE_PB15_MASK (1U << 5U)")
        src = src.replace("TRACE_NATIVE_GPIOB >> 15U", "TRACE_NATIVE_GPIOB >> 5U")
        src = replace_once(src, "TRACE_MMIO32(0x40020810U) >> 13U", "TRACE_NATIVE_GPIOB >> 6U")
        src = replace_once(src, "'F','1','0','0',5U", "'R','1','0','0',1U")
        src = replace_once(src, "GPIOH_IDR REG32(0x40021C10U)", "VBUS_PORT REG32(0x40020010U)")
        src = replace_once(src, "if (GPIOH_IDR & 1U)", "if (VBUS_PORT & 0x10U)")
        for name, label in (("product", PRODUCT), ("serial", SERIAL)):
            desc = bytes((2 + 2 * len(label), 3)) + label.encode("utf-16le")
            start = src.index("static const uint8_t " + name + "[] = {")
            end = src.index("};", start) + 2
            src = (
                src[:start]
                + "static const uint8_t "
                + name
                + "[] = {"
                + ",".join(map(str, desc))
                + "};"
                + src[end:]
            )
        return (
            relocate(src)
            + """
_Static_assert(sizeof(meter_state) <= 0x194, "history overlaps X5 upgrade trace");
_Static_assert(__builtin_offsetof(meter_state, pending.sequence) == 0, "LED shot sequence moved");
_Static_assert(sizeof(trace_upgrade_state) <= 0x1c, "upgrade trace overlaps D4");
_Static_assert(sizeof(trace_magnet_state) <= 0x40, "magnet overlaps USB");
_Static_assert(sizeof(trace_transport_bank) <= 0x80, "trace overlaps IAP");
"""
        )


FLAGS = {
    "trace": True,
    "trace_main": True,
    "trace_late": True,
    "trace_retry": True,
    "trace_final": True,
    "trace_latch": True,
    "probe_q": True,
    "probe_q_repair": True,
    "long_stop": True,
    "wake_trace": True,
    "contact_test": True,
    "wireless_fttl": True,
    "camera_detect": True,
    "split_mode_guard": True,
}


def sections(stock, eng):
    rev = clean.REV[eng]
    with (
        patch.object(clean.dock, "FTTL_SPLIT_MODE_REVISION", rev),
        patch.object(clean.body, "FTTL_SPLIT_MODE_REVISION", rev),
    ):
        shoe = clean.dock.build_shoe(
            stock[START:END],
            **FLAGS,
            split_fttl=True,
            photo_extension=partial(clean.xs.photo, engineering=eng),
        )
        router, _, status = clean.clean_sources(
            clean.body.body_sources,
            rev,
            **FLAGS,
            boot_rx_fast=True,
            film_limit_us=1000,
            fttl=True,
            split_routing=True,
            refresh_fttl_ui=True,
            dock_screen=True,
            quiet_idle=True,
        )
        idle = clean.idle_policy(clean.body.idle_policy_source, eng)
    # The X5 boot stub resets on BB echo (+3AE6). Record its real revision,
    # preserve the native 04 field, then take the OEM no-upgrade reply for a
    # matched cold Nikon only. BB04 and older/mixed peers keep the normal path.
    status = replace_once(
        status,
        "strb.w r2, [r6, #0x35]\npop {r1, pc}",
        f"""
strb.w r2, [r6, #0x35]
ldr r3, =0x2001d182
ldrh r0, [r3]
movw r3, #{rev * 256 + 1}
cmp r0, r3
bne reply_done
ldrb r0, [r6, #0x17]
cmp r0, #1
it eq
moveq r2, #6
reply_done:
pop {{r1, pc}}""",
    )
    check(sha256(shoe).hexdigest() == clean.SHOES[eng], "X5 N differs from the shared profile")
    picker = ui.ui.picker_source(wireless_fttl=True, normal_sync=True, peer_revision=rev, exact_peer=True)
    gate = ".syntax unified\n.cpu cortex-m4\n.thumb\n" + L_ASM.split(".org 0x40")[1].replace(
        "#0x8000", "#0x20"
    )
    yield START, END, shoe
    with TemporaryDirectory() as tmp:
        for start, end, src in (
            (0x90440, 0x90500, gate),
            (0x90500, 0x90700, relocate(router)),
            (0x90900, 0x90B00, relocate(status)),
            (0x90B00, 0x90C00, relocate(idle)),
            (0x94000, 0x94600, panel.transform(picker)),
            (0x96000, 0x96200, relocate(journal.storage_source(normal_sync=True))),
            (0x98000, 0x98600, radio.source(rev)),
        ):
            yield start, end, assemble(src, llvm_directory(), Path(tmp))
    yield 0x91200, 0x94000, RoundRuntime(eng).compile_meter()


def install_ui(out, engineering):
    from godox_it32r_film import install_fonts

    code, symbols = ui._entry(engineering, panel.film_transform)
    replace_at(out, ui.APP, b"\xff" * len(code), code)
    install_fonts(out)
    for font, fallback in ui.ui.FONT_FALLBACKS:
        replace_at(out, panel.FONT_MAP[font] - L + 20, b"\0" * 4, pack("<I", panel.FONT_MAP[fallback]))

    used = set()

    def hook(square, target, link=True, extra=None):
        offset, expected = panel.SITES[square] if square < 0x90000 else (square, extra)
        if square < 0x90000:
            used.add(square)
        branch(out, offset, target, expected, link=link)

    hook(ui.ui.MODE_EVENT, 0x94000, False)
    for i, (site, _, _) in enumerate(ui.ui.SYNC_SITES):
        hook(site, 0x94400 + 4 * i, False)
    for site, _, _ in ui.ui.LABEL_HOOKS:
        hook(site, 0x94004)
    for site, raw, label, link in ui.HOOKS:
        hook(site, symbols[label], link, raw)
    hook(0x484BA, symbols["rx_value"])
    hook(0x4D4FA, symbols["rx_slider"])
    hook(ui.FEC_SITE, symbols["draw_fec"])
    for name, store, sites in ui.FEC_INPUTS:
        for old, _ in sites:
            check(out.startswith(bytes.fromhex(store), panel.SITES[old][0] + 4), "FEC store")
            hook(old, symbols[name])
    check(used == set(panel.SITES), "Incomplete UI hooks")
    for (_at, fmt), pos in zip(clean.DEVICE_INFO, (0x4F374, 0x4F3C0), strict=True):
        replace_at(out, pos, fmt, clean.version_format(fmt))
    replace_at(
        out, 0x4F234, bytes.fromhex("02214ff00003305c4ff00102"), bytes.fromhex("00214ff00003305c4ff00102")
    )


def build(stock, *, engineering, film_led=True):
    check(type(engineering) is bool, "Choose the profile explicitly")
    verify_stock(stock)
    out = bytearray(stock)
    with redirect_stdout(StringIO()):
        for at, end, data in sections(stock, engineering):
            check(0 < len(data) <= end - at, f"Section overflow at +{at:x}")
            replace_at(out, at, stock[at:end] if at == START else b"\xff" * len(data), data)
        install_ui(out, engineering)
        if film_led:
            from godox_it32r_film import install_led_shortcut
            install_led_shortcut(out, clean.REV[engineering])
    for addr, old, new in [
        (0x14C, 0x0800C29B, L + 0x91215),
        (0x2B0, MODE, HEAP),
        (0x8F9AC, 0x1EA1C, 0x2001FF00 - 0x200011A4),
    ]:
        replace_at(out, addr, pack("<I", old), pack("<I", new))
    # Stock Nikon modelling burst only. Normal Multi stays on its original path.
    before = bytes.fromhex("012900f03b81022918bfbde8f09f08214846")
    replace_at(out, 0x21B08, before, before[:8] + b"\x00\xbf" + before[10:])
    for at, old, target, link in (
        (0x0138C, "09480178", 0x90B00, False),
        (0x23368, "3048a8f80010", 0x90B04, False),
        (0x085D8, "854909784170", 0x96000, False),
        (0x3478E, "8e4960780870", 0x96004, False),
        (0x348F6, "94f83a10", 0x96100, False),
        (0x0873E, "8a7b80f83a20", 0x96140, False),
        (0x0BDA4, "9a4edff86cb2", 0x90500, True),
        (0x13476, "c8f818b0", 0x9120C, True),
        (0x134F2, "286910f4803ffbd0", 0x98004, True),
        (0x134FA, "c8f81890", 0x91210, True),
        (0x1351E, "62b6bde8f09f", 0x90680, True),
        (radio.ENTRY, radio.BEFORE, 0x98000, True),
        (0x1C7AC, "d1208df81700", 0x90900, True),
        (0x1CC6E, "627886f83520", 0x909E0, True),
        (0x49D00, "dbf784fd", 0x91200, True),
        (0x0A6B6, "20f093fa", 0x91204, True),
        (0x0A74C, "4ff40000a061", 0x91208, True),
        (0x0D54E, "00f099fa", 0x91218, True),
        (0x007EA, "10b50246", 0x9121C, False),
        (0x1C970, "2de9f84f", 0x91220, False),
        (0x49B10, "10f0200f08bfe8f7affd", 0x9122C, True),
        (0x49BB0, "c7f78cfd", 0x91230, True),
        (0x49C24, "e8f754fd", 0x91234, True),
        (0x1CD60, "207800f0f001", 0x91228, False),
    ):
        branch(out, at, target, old, link=link)
    if engineering:
        branch(out, 0xAA98, 0x91224, "70b5234c", link=False)
        branch(out, 0x24F56, 0x9123C, "0df08ffb")
        branch(out, 0x23004, 0x91240, "53480570")
    # SPI1 writes the response before tracing, after the native checksum.
    for at, old in ((0x1CA3C, "36f062fc"), (0x1CCE8, "36f00cfb")):
        replace_at(out, at, bytes.fromhex(old), bytes.fromhex("01738a46"))
    d = RoundRuntime(engineering).fault_entry - (0x1C9D8 + 4)
    check(0 < d < 0x100000 and not d % 2, "BNE distance")
    replace_at(
        out,
        0x1C9D8,
        bytes.fromhex("41f01f82"),
        pack(
            "<HH",
            0xF040 | ((d >> 12) & 63),
            0x8000 | ((d >> 5) & 0x2000) | ((d >> 8) & 0x800) | ((d >> 1) & 2047),
        ),
    )
    out[CUT : CUT + 16] = md5(out[:CUT]).digest()
    check(
        out[:0x14C] == stock[:0x14C]
        and out[0x150:0x2B0] == stock[0x150:0x2B0]
        and out[0x2B4:0x2C0] == stock[0x2B4:0x2C0]
        and out[END:CUT] == stock[END:CUT]
        and out[CUT + 16 :] == stock[CUT + 16 :]
        and g3_label(out) == LABEL,
        "G3 or partition boundary",
    )
    return bytes(out)


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--stock", type=Path, required=True, help="Godox iT32R V1.02 ZIP or BIN")
    parser.add_argument("--output", type=Path, required=True, help="existing output directory")
    args = parser.parse_args()
    stock = factory(args.stock)
    for eng in (True, False):
        image = build(stock, engineering=eng)
        path = args.output / NAMES[eng]
        clean.targets.export(path, image, engineering=eng, model="it32r")
        print(sha256(image).hexdigest(), path)
