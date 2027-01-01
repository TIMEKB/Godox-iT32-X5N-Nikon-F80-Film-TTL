"""iT32R V1.02 receiver. Reuse the F1.0 packet decoder and dual deadlines.

The round body routes CS, MISO, GDO, SCK, MOSI and the gate to GPIOA.
Keep all pin changes confined to this build, including the pre-gate strobes
and the timeout that tears down an unfinished SPI transfer.
"""

from collections import Counter
import re

from godox_it32_body_build import replace_once
import godox_it32_clean_rx as rx


ENTRY = 0x17018  # OEM D5 decoder, +16FE2 branches here after the FIFO read
BEFORE = "98f8010010f0800f"
CLEANUP = 0x17136
STATE = 0x2001D230

# (new value, expected occurrences). Apply once, never cascade. In particular
# the new CS deassertion mask equals the old EXTI mask and both use BSRR.
_PORT = {
    0x08023073: (0x0800C000 + CLEANUP + 1, 2),
    0x0801F20D: (0x0801F23D, 1),  # stock single pulse +1323C
    0x0803E485: (0x0803E469, 1),  # native SPI byte send +32468
    0x20001104: (0x20001100, 2),  # millisecond tick, +47398
    0x20000AF9: (0x20000AFB, 1),
    0x20000B44: (0x20000B46, 1),
    0x20000B70: (0x20000B72, 1),
    0x20000B1C: (0x20000B1E, 1),
    0x20000AE3: (0x20000AE5, 1),
    0x20000ACA: (0x20000ACC, 1),
    0x20000B5C: (0x20000B5E, 1),
    0x2001D180: (0x2001D1C0, 2),
    0x2001D181: (0x2001D1C1, 3),
    0x2001D1F0: (STATE, 2),
    0x2001D228: (0x2001D268, 1),
    0x2001D276: (0x2001D2B6, 1),
    0x40020810: (0x40020010, 2),  # MISO and packet-end input
    0x40020818: (0x40020018, 2),  # CS before gate
    0x100: (0x400, 4),            # EXTI10 and PA10, +A7E6 / +16E14
    0x80000000: (0x1000000, 2),   # PA8 low, +324EC
    0x8000: (0x100, 5),           # PA8 high, +16FD0
}


def source(rev):
    """Return ARM assembly for the usual 0x98000..0x98600 receiver slot."""
    asm = rx.source(rev)
    seen = Counter()

    def relocate(match):
        value = int(match.group(), 16)
        if value not in _PORT:
            return match.group()
        seen[value] += 1
        return f"0x{_PORT[value][0]:x}"

    # Remove stale pin names and OEM addresses in the square-source comments.
    asm = re.sub(r"@[^\n]*", "", asm)
    asm = re.sub(r"\b0x[0-9a-fA-F]+\b", relocate, asm)
    if seen != {old: n for old, (_, n) in _PORT.items()}:
        raise ValueError(f"Unexpected receiver literals in F1.0 source: {seen}")

    # Read the native clock-mode pointer before r10 becomes the DWT budget.
    # r11 in V1.02 holds 0x80, the PA7 enable mask, not a memory address.
    asm = replace_once(asm, "ldrb r3,[r11]", "ldrb r3,[r10]")
    asm = replace_once(asm, "mov.w r2,#0x10000", "mov.w r2,#0x800000")
    # Only tests use PA9 MISO (+32444). The MOSI store still uses PA14.
    asm, count = re.subn(r"(tst\.w r[13],\s*)#0x4000\b", r"\g<1>#0x200", asm)
    if count != 3 or asm.count("mov.w r2,#0x4000") != 1:
        raise ValueError("Unexpected bit-bang SPI instructions in F1.0 source")
    return asm
