"""FTTL modelling-light controls for the square iT32 V1.18 application."""

from pathlib import Path
from tempfile import TemporaryDirectory

from godox_it32_body_build import branch, replace_at
from godox_it32_llvm import compile_hal

L = 0x0800C000
SET_SITE = 0x33340
SET_CODE, SET_END = 0x90BE0, 0x91200
LED_HOOKS = (
    (SET_SITE, "08f0cefa", 0),    # SET release on a normal control
    (0x332AC, "08f018fb", 0),    # SET release while editing brightness
    (0x33396, "09f0adf9", 20),   # enter-edit path after a touch drag
    (0x231AA, "75f048fa", 16),   # foreground calls +9863E for both profiles
    (0x51A84, "cef7ecfa", 4),    # page layout after constructing all controls
    (0x4957E, "d6f76ffd", 8),    # native LED state refresh
    (0x1FD9E, "1bf06ffd", 12),   # model key input
    (0x1FCB6, "1bf0e3fd", 12),   # blanking key input
)
LED_LAYOUT = (
    (0x51774, "3427", "5827"),                  # both upper keys, h = 88
    (0x518D0, "30224ff49371", "3c224ff49771"),  # slider 302 x 60
    (0x5196E, "1c23", "2f23"),                  # center y = 133
    (0x51A06, "3022fb21", "3c22ff21"),          # inner track 255 x 60
)


def install_led_shortcut(out, revision):
    """Install on the assembled square image before updating the G3 checksum."""
    if revision not in (0x18, 0x19):
        raise ValueError("Unexpected X5 N profile")
    source = Path(__file__).resolve().with_name("it32_film_led.c")
    with TemporaryDirectory() as folder:
        unit = Path(folder, "led.c")
        unit.write_text(f'#define PEER_N {revision}U\n#include "{source}"\n')
        code = compile_hal(source=unit, vma=L + SET_CODE)
    if not code or SET_CODE + len(code) > SET_END:
        raise ValueError(f"LED controls need {len(code)} bytes in {SET_END - SET_CODE} slot")
    replace_at(out, SET_CODE, b"\xff" * len(code), code)
    for site, expected, entry in LED_HOOKS:
        branch(out, site, SET_CODE + entry, expected)
    for site, expected, replacement in LED_LAYOUT:
        replace_at(out, site, bytes.fromhex(expected), bytes.fromhex(replacement))
