"""FTTL F1.0 square iT32 UI, journal and mounted FTTL reference."""

from contextlib import contextmanager
from functools import lru_cache
from hashlib import md5
from struct import pack, unpack_from
from unittest.mock import patch

import godox_it32_fttl_ui as ui
import godox_it32_clean_font as font
from godox_it32_clean_rx import END as APP
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from godox_it32_llvm import compile_hal
from godox_it32_body_build import branch, replace_at, HEAP_BASE_LITERAL

POWER_STATE = 0x2001D210
STATE = POWER_STATE + 8
HEAP = STATE + 96
CONTACT = 0x2001D1D0
REVISIONS = (0x18, 0x19)
L = 0x0800C000
JOURNAL_FIELDS = (0x29, 0x2A, 0x2B, 0x2C, 0x2D, 0x3C, 0x3D)
HOOKS = [
    (0x12120, "b64fb74d", "key_sample", True),
    (0x248D8, "87f87400", "touch_sample", True),
    (0x4A07E, "c4f8dc00", "header_init", True),
    (0x1A23C, "09f05cff", "rx_value", True),
    (0x1A398, "f1f77af8", "rx_slider", True),
    (0x980EC, "40f2b630", "radio_width", True),
    (0x94008, "9bf80010", "choose", False),
    (0x940E4, "184a9142", "caption", False),
    (0x231AA, "def7d3f8", "foreground", True),
    (0x9800C, "98f80100", "radio", False),
    (0x0887A, "80f84f10", "save", False),
    (0x17A18, "1cf0d0fe", "load", True),
    (0x09144, "8cf060bf", "defaults", False),
]

EXPORTS = (
    "film_usb",
    "dock_width",
    "film_tick",
    "film_hint_rx",
    "film_choose",
    "film_caption",
    "film_encode",
    "film_decode",
    "film_defaults",
)
ASM = r"""
.syntax unified
.cpu cortex-m4
.thumb
.pushsection .text.entry,"ax",%progbits
.balign 4
@VECTORS@
choose:
    push {r0-r3,r12,lr}
    bl film_choose
    cmp r0,#0
    pop {r0-r3,r12,lr}
    bne chosen
    ldrb.w r1,[r11]
    ldr pc,=0x080a000d
chosen:
    ldr pc,=0x080a00bf
caption:
    push {r0-r3,r12,lr}
    bl film_caption
    cmp r0,#0
    pop {r0-r3,r12,lr}
    bne rendered
    ldr r2,=0x0803b474
    cmp r1,r2
    ldr pc,=0x080a00e9
rendered:
    bx lr
foreground:
    push {r4,lr}
    ldr r4,=0x0800d355
    blx r4
    bl film_tick
    pop {r4,pc}
radio:
    ldrb.w r0,[r8,#1]
    tst.w r0,#0x80
    bne radio_pass
    ldrb r0,[r6,#1]
    cmp r0,#0xe3
    bne radio_pass
    push {r0-r3,r12,lr}
    mov r0,r6
    bl film_hint_rx
    cmp r0,#0
    pop {r0-r3,r12,lr}
    beq radio_pass
    ldr pc,=0x08023073
radio_pass:
    ldrb.w r0,[r8,#1]
    ldr pc,=0x080a4011
save:
    strb.w r1,[r0,#0x4f]
    push {r0-r3,r12,lr}
    bl film_encode
    pop {r0-r3,r12,pc}
load:
    push {r4,lr}
    ldr r4,=0x080407bd
    blx r4
    bl film_decode
    pop {r4,pc}
defaults:
    push {r0-r3,r12,lr}
    bl film_defaults
    pop {r0-r3,r12,lr}
    ldr pc,=0x080a2009
.ltorg
.popsection
"""

FEC_SITE = 0x242EC
# Only local UI inputs. Preserve the wired setting import, native RF command
# handler at +0x1ae3c, journal, group control and other FEC converter callers.
# Each BL is followed by the checked STRB. Keep the native stores only for stock modes.
FEC_INPUTS = (
    (
        "fec_dial",
        "2070",
        ((0x08BF2, "19f071fb"), (0x08C1C, "19f05cfb"), (0x11B2A, "10f0d5fb"), (0x11B50, "10f0c2fb")),
    ),
    (
        "fec_touch",
        "88f80000",
        ((0x1E82A, "03f055fd"), (0x1E8A8, "03f016fd"), (0x20DA2, "01f099fa"), (0x20E20, "01f05afa")),
    ),
    ("fec_slide", "3070", ((0x1EA72, "34f095fc"), (0x1A3C6, "38f0ebff"))),
)
FEC_THUNK = r"""
@ Keep both stock input paths running normally. At each site LR has
@ been saved by the enclosing routine. CBZ and LDR/STR preserve APSR.
@ Same one-byte request as PB15, no GUI work in any interrupt.
.thumb_func
key_sample:
    cbz r4, key_done
    ldr r7,=0x2001d274
    strb r4,[r7]
key_done:
    ldr r7,=0x20000078
    ldr r5,=0x200000a4
    bx lr
.thumb_func
touch_sample:
    strb.w r0,[r7,#0x74]
    cbz r0, touch_done
    @ R2 is scratch here. Replaced before its next use at +0x248ee.
    ldr r2,=0x2001d274
    strb r0,[r2]
touch_done:
    bx lr
.thumb_func
draw_fec:
    push {r5,lr}
    ldr r5,=0x08059291
    blx r5
    mov r0,r4
    mov r1,r7
    pop {r5,lr}
    b.w clean_fec

.thumb_func
header_init:
    str.w r0,[r4,#0xdc]
    push {r0-r3,r12,lr}
    bl reset_labels
    pop {r0-r3,r12,pc}

.thumb_func
rx_value:
    @ Use a private input only for the existing RX screen's 8th argument.
    push {r0-r3,r12,lr}
    bl rx_display_byte
    str r0,[sp,#36]
    pop {r0-r3,r12,lr}
    ldr pc,=0x080300f9

.thumb_func
rx_slider:
    push {r0-r3,r12,lr}
    bl rx_slide_index
    cmp r0,#0
    it ge
    strge r0,[sp]
    pop {r0-r3,r12,lr}
    it ge
    bxge lr
    ldr pc,=0x08017491

.macro guard_fec name, width, native, kind
.thumb_func
\name:
    push {r0-r3,r12,lr}
    movs r1,#\kind
    bl clean_input
    cmp r0,#0
    pop {r0-r3,r12,lr}
    itt eq
    addeq.w lr,lr,#\width
    bxeq lr
    ldr pc,=\native
.endm
guard_fec fec_dial, 2, 0x0802e2d9, 0
guard_fec fec_touch, 4, 0x0802e2d9, 1
guard_fec fec_slide, 2, 0x0805f3a1, 2
.ltorg
"""


@contextmanager
def context(*, engineering):
    """Only the Clean build changes the RAM layout, labels and pairing policy."""
    native = ui.apply_fttl_ui
    revision = REVISIONS[engineering]

    def apply_ui(image, *args, **kwargs):
        if kwargs.get("peer_revision") != revision or not kwargs.get("power_display"):
            raise ValueError("wrong X5 revision or no power display for FTTL F1.0")
        # The new body owns every caption. Do not generate a second table
        # of 66 power strings or a stale low-resolution reader.
        kwargs["power_display"] = False
        return native(image, *args, exact_peer=True, **kwargs)

    with patch.multiple(
        ui,
        apply_fttl_ui=apply_ui,
    ):
        yield


@lru_cache(maxsize=2)
def _entry(engineering, transform=None):
    # Link a temporary prefix of symbol pointers below the executable slot.
    # The USB read trampoline is the first word at APP.
    names = (*EXPORTS, *(name for _, _, name, _ in HOOKS), "draw_fec", *(name for name, _, _ in FEC_INPUTS))
    prefix_size = 4 * len(names)
    prefix = ".word " + ", ".join(names) + "\n    b.w film_usb\n    b.w dock_width\n"
    asm = ASM.replace("@VECTORS@", prefix).replace(".popsection", FEC_THUNK + ".popsection")
    src = f"#define PEER_N {REVISIONS[engineering]}U\n"
    file = Path(__file__).resolve().with_name("it32_clean_ui.c")
    if transform is None:
        src += f'#include "{file}"\n'
    else:
        src += transform(file.read_text()) + "\n"
        asm = transform(asm)
    src += "__asm__(" + json.dumps(asm) + ");\n"
    with TemporaryDirectory() as directory:
        f = Path(directory) / "entry.c"
        f.write_text(src)
        linked = compile_hal(source=f, vma=L + APP - prefix_size)
    code = linked[prefix_size:]
    addresses = unpack_from(f"<{len(names)}I", linked)
    lookup = {name: (addr & ~1) - L for name, addr in zip(names, addresses, strict=True)}
    if not all(APP + 4 <= p < APP + len(code) for p in lookup.values()):
        raise ValueError("Clean UI symbols escaped the code slot")
    if APP + len(code) > font.CAPTION_EXTRA:
        raise ValueError("Clean UI or USB entry overlaps another component")
    return code, lookup


def symbols(image, *, engineering):
    """Offline replay entry points as file offsets. Bind them to these exact bytes."""
    code, lookup = _entry(engineering)
    if image[APP : APP + len(code)] != code:
        raise ValueError("the linked FTTL F1.0 UI does not match this image")
    return dict(lookup)


def apply(image, *, engineering):
    """Install the C hooks after the stock-derived lamp and RX have been linked."""
    code, lookup = _entry(engineering)
    out = bytearray(image)
    replace_at(out, APP, b"\xff" * len(code), code)
    font.apply(out)
    replace_at(out, HEAP_BASE_LITERAL, pack("<I", STATE), pack("<I", HEAP))
    for addr, raw, label, link in HOOKS:
        branch(out, addr, lookup[label], raw, link=link)
    # V1.18 draws the same full-size RX panel twice, once for a mode
    # transition and again for a cached change. Feed them the same value.
    branch(out, 0x484BA, lookup["rx_value"], "dbf71dfe")
    branch(out, 0x4D4FA, lookup["rx_slider"], "bdf7c9ff")
    branch(out, FEC_SITE, lookup["draw_fec"], "28f0d0ff")
    for name, store, sites in FEC_INPUTS:
        for pos, expected in sites:
            if out[pos + 4 : pos + 4 + len(store) // 2] != bytes.fromhex(store):
                raise ValueError(f"unexpected local FEC store after {pos:#x}")
            branch(out, pos, lookup[name], expected)
    out[0xE1000:0xE1010] = md5(out[:0xE1000]).digest()
    return bytes(out)
