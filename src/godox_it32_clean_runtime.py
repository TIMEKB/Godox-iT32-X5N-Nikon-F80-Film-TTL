"""F1.20 square-body telemetry profiles. This module builds bytes in memory only."""

from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import godox_it32_telemetry_build as telemetry
from godox_it32_body_build import FTTL_MODE_CACHE, replace_once
from godox_it32_llvm import compile_hal
from godox_it32_split_fttl_body import split_start_telemetry
from godox_it32_clean_rx import END as APP, closure_vector, start_offset

PHOTO = 0x18
ENGINEERING = 0x19
CONTACT_BASE = 0x2001D1D0
SKIP_ADDRESS = CONTACT_BASE + 29
RESUME_BASE = CONTACT_BASE - 16
POWER = 0x2001D210
REFERENCE_STATUS = telemetry.L + APP + 1
LIMIT = 0x94000

# The native parser is still used for every byte outside E8. Keep the bus
# activity and D0 counters for the cold-start guard, and BB fault counters.
PHOTO_COUNTS = """    ldr r1, =0x2001fdc0
    ldr r2, [r1]
    adds r2, #1
    str r2, [r1]
    cmp r0, #0xd0
    bne trace_other_idle
    ldr r2, [r1, #4]
    adds r2, #1
    str r2, [r1, #4]
    b trace_fast_native
trace_other_idle:
"""


def _receiver(engineering):
    asm = telemetry.idle_rx_assembly(telemetry.BOOT_RX_FAST_ASSEMBLY)
    # An unknown or busy peer might leave 24 payload bytes behind. The skip
    # counter must take precedence over interpretation of the next opcode.
    asm = replace_once(
        asm,
        "trace_fast_idle:\n",
        f"""trace_fast_idle:
    ldr r12, ={SKIP_ADDRESS:#x}
    ldrb.w r1, [r12]
    cmp r1, #0
    bne.w trace_spi
""",
    )
    if not engineering:
        first = asm.index("    cmp r0, #0xd0\n")
        last = asm.index("    cmp r0, #0xbb\n    bne trace_fast_native", first)
        asm = asm[:first] + PHOTO_COUNTS + asm[last:]
        first = asm.index(".balign 4\ntrace_fast_count_offsets:")
        last = asm.index(".thumb_func\ntrace_fast_bad_sum:", first)
        asm = asm[:first] + asm[last:]
        for opcode in ("ba", "c7"):
            asm = replace_once(asm, f"    cmp r0, #0x{opcode}\n    beq 1f\n", "")
        # The FSQ2 reader and its valid-digital trace are engineering-only.
        first = asm.index("    subs r1, r0, #0xb1\n", asm.index("trace_fast_post:"))
        last = asm.index("trace_other_valid:\n", first) + len("trace_other_valid:\n")
        asm = asm[:first] + asm[last:]
    return asm


@dataclass(frozen=True)
class Runtime:
    engineering: bool

    @property
    def revision(self):
        return ENGINEERING if self.engineering else PHOTO

    @property
    def entries(self):
        # No obsolete commit or ACK trampolines. Cold entry takes the native
        # sample in r1. Its entry, gate and sender stay at +2C/+30/+34.
        base = (
            "trace_spi_fast",
            "trace_sync_irq" if self.engineering else "trace_fast_bad_sum",
            "trace_fast_post",
            "trace_boot_entry",
            "it32_film_x5_boot_gate",
            "it32_film_x5_boot_send",
        )
        return (
            base
            + (
                ("trace_fast_bad_sum", "trace_warm_pulse", "trace_wake_body_resume")
                if self.engineering
                else ()
            )
            + ("rx_already_closed",)
        )

    def _offset(self, name):
        return telemetry.START + 32 + 4 * self.entries.index(name)

    @property
    def post_entry(self):
        return self._offset("trace_fast_post")

    @property
    def fault_entry(self):
        return self._offset("trace_fast_bad_sum")

    @property
    def resume_entry(self):
        return self._offset("trace_wake_body_resume") if self.engineering else None

    def assembly(self):
        fixed = {
            "trace_spi_fast": telemetry.TRACE_SPI_ENTRY,
            "trace_boot_entry": telemetry.X5_BOOT_ENTRY,
            "it32_film_x5_boot_gate": telemetry.X5_GATE_ENTRY,
            "it32_film_x5_boot_send": telemetry.X5_SEND_ENTRY,
        }
        if self.engineering:
            fixed.update(
                trace_sync_irq=telemetry.TRACE_EXTI_ENTRY, trace_warm_pulse=telemetry.DOCK_WARM_PULSE_ENTRY
            )
        fixed["rx_already_closed"] = closure_vector(self.engineering) - telemetry.L
        if any(self._offset(key) != expected for key, expected in fixed.items()):
            raise ValueError("Clean runtime vector layout changed")

        asm = telemetry.ASSEMBLY.replace("FILM_ACTIVE", hex(telemetry.FILM_ACTIVE))
        vectors = "".join(f"b.w {name}\n" for name in self.entries)
        asm = replace_once(asm, "b.w adc_done\n", "b.w adc_done\n" + vectors)
        asm = replace_once(
            asm, "    bl it32_film_usb_tick\n", "    bl it32_film_trace_tick\n    bl it32_film_usb_tick\n"
        )
        # In the photo build PB15 remains on its native path. Metering still
        # records the actual end reason after the pin has gone low.
        stop = "trace_commit" if self.engineering else "trace_sync_irq"
        traces = telemetry.TRACE_ASSEMBLY
        extra = traces[: traces.index(f".thumb_func\n{stop}:")] + telemetry.X5_BOOT_ASSEMBLY
        if self.engineering:
            asm = replace_once(
                asm,
                "report_end:\n    bl it32_film_meter_stop\n",
                "report_end:\n    push {r0, r1}\n    bl it32_film_meter_stop\n"
                "    pop {r0, r1}\n    bl it32_film_trace_gate_end\n",
            )
            extra += telemetry.DOCK_TRACE_ASSEMBLY + telemetry.WAKE_RESUME_ASSEMBLY
        end = ".ltorg\n.popsection"
        asm = replace_once(asm, end, extra + _receiver(self.engineering) + end)
        # Bracket the FTTL edges, with PA0 low before any classification.
        # RX did its own low write. The ordinary single path retains its
        # stock high/low stores, and does not consume those timestamps.
        pulse = 0x2001FC00 + start_offset(self.engineering)
        asm = replace_once(
            asm,
            "enable_gate:\n    str.w r9, [r8, #24]\n",
            f"""    str.w r9, [r8, #24]
    pop {{r0-r3, r12, pc}}
enable_gate:
    ldr r1, =0xe0001004
    ldr r2, ={pulse:#x}
    ldr r3, [r1]
    str.w r9, [r8, #24]
    str r3, [r2]
""",
        )
        asm = replace_once(
            asm,
            """single_end:
    str.w r10, [r8, #24]
    push {r0-r3, r12, lr}
    ldr r1, =0x2001d181
    ldrb r1, [r1]
    cbz r1, ordinary_end
""",
            f"""single_end:
    str.w r10, [r8, #24]
    push {{r0-r3, r12, lr}}
    ldr r2, =0xe0001004
    ldr r2, [r2]
    b classify_low
.thumb_func
rx_already_closed:
    push {{r0-r3, r12, lr}}
    mov r2, r1
classify_low:
    ldr r1, =0x2001d181
    ldrb r1, [r1]
    cbz r1, ordinary_end
    ldr r3, ={pulse + 4:#x}
    str r2, [r3]
""",
        )
        # Classify the winning event once, with PA0 already off and owner
        # still latched. The USB history, screen and trace get the same code.
        return replace_once(
            split_start_telemetry(asm),
            "split_timed_out:\n    movs r0, #2\n",
            """split_timed_out:
    cmp r1, #2
    bne hard_cap
    tst r0, #0x20000
    bne hard_cap
    ldr r2, =0x2001d228
    ldrh r2, [r2]
    ldr r3, =0x2001d276
    ldrh r3, [r3]
    movs r1, #10
    muls r3, r1
    cmp r2, r3
    bhs hard_cap
    movs r0, #4
    b report_end
hard_cap:
    movs r0, #2
""",
        )

    def source(self):
        options = {
            "IT32_CLEAN_PROFILE": int(self.engineering),
            "IT32_CLEAN_STATUS": hex(REFERENCE_STATUS),
            "IT32_CLEAN_LOCKED_POWER": hex(POWER + 8),
            "IT32_FILM_TRACE": 1,
            "IT32_FILM_TRACE_MAIN": 1,
            "IT32_FILM_ISOLATE_E8": 1,
            "IT32_FILM_X5_BOOT": 1,
            "IT32_FILM_X5_BOOT_AUTO": 1,
            "IT32_FILM_UPGRADE_TRACE": 1,
            "IT32_FILM_BOOT_RX_FAST": 1,
            "IT32_FILM_SPLIT_MODE": self.revision,
            "IT32_FILM_POWER_STATE": hex(POWER),
            "IT32_FILM_LABEL_CACHE": hex(FTTL_MODE_CACHE),
            "IT32_FILM_CONTACT_TEST": self.revision,
            "IT32_FILM_CONTACT_BASE": hex(CONTACT_BASE),
            "IT32_FILM_WIRELESS_FTTL": 1,
        }
        if self.engineering:
            options.update(
                IT32_FILM_DOCK_TRACE=1,
                IT32_FILM_DOCK_SCREEN=1,
                IT32_FILM_IDLE_DIAG=1,
                IT32_FILM_BODY_RESUME=hex(RESUME_BASE),
                IT32_FILM_D4_EXTENSION=1,
            )
        else:
            options.update(IT32_CLEAN_PHOTO=1)
        defines = "".join(f"#define {k} {v}U\n" for k, v in options.items())
        files = ("it32_film_meter.c", "it32_film_trace.c", "it32_film_x5_boot.c", "it32_film_usb.c")
        includes = "".join(f'#include "{telemetry.HERE / item}"\n' for item in files)
        checks = f"""
_Static_assert(sizeof(struct UsbState) <= 0x2cU, "USB state overlaps boot RX faults");
_Static_assert(__builtin_offsetof(meter_state, pulse_start) == {start_offset(self.engineering)}U &&
               __builtin_offsetof(meter_state, pulse_end) == {start_offset(self.engineering) + 4}U &&
               __builtin_offsetof(meter_state, pending.flags) == 33U,
               "RX absolute cycle deadline moved");
_Static_assert(IT32_FILM_CONTACT_BASE + __builtin_offsetof(trace_contact_state, skip_remaining)
               == {SKIP_ADDRESS:#x}U, "SPI suffix flag moved");
_Static_assert(IT32_FILM_CONTACT_BASE + sizeof(trace_contact_state) == 0x2001D1F0U,
               "contact record overlaps split state");
_Static_assert(__builtin_offsetof(trace_magnet_state, last_valid_bb_wire) == 0x31U,
               "cold boot peer revision moved");
_Static_assert(__builtin_offsetof(trace_upgrade_state, c4_stage1_count) == 12U,
               "cold boot C4 counter moved");
"""
        return defines + includes + checks + "__asm__(" + json.dumps(self.assembly()) + ");\n"

    def compile_meter(self):
        with TemporaryDirectory() as temp:
            source = Path(temp) / "clean_meter.c"
            source.write_text(self.source(), encoding="utf-8")
            code = compile_hal(source=source, vma=telemetry.L + telemetry.START)
        if not code or telemetry.START + len(code) > LIMIT:
            raise ValueError("Clean runtime overlaps the FTTL mode picker")
        return code


@contextmanager
def context(*, engineering: bool):
    """Choose one closed feature set independently of historical build flags."""
    runtime = Runtime(engineering)
    token = telemetry.CLEAN_RUNTIME.set(runtime)
    try:
        yield runtime
    finally:
        telemetry.CLEAN_RUNTIME.reset(token)
