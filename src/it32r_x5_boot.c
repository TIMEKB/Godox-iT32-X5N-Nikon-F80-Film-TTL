/* iT32R V1.02, included after it32_film_trace.c and before it32_film_usb.c.
 * The native code still owns PB3/PB4 SPI1, PB5 SYNC, PB6 CS, the startup
 * pulse, the upgrade latch and the entire transfer to the accessory.
 */
#include <stdint.h>
#include <stdbool.h>

#if !defined(IT32_CLEAN_PROFILE) || !defined(TRACE_MAGNET) || !defined(TRACE_UPGRADE)
#error "Round X5 startup requires checksum-validated BB and Nikon C4 observations"
#endif
#if IT32_FILM_SPLIT_MODE != 0x18 && IT32_FILM_SPLIT_MODE != 0x19
#error "Expected the BB18 or BB19 Nikon payload"
#endif

#define X5R_PHASE TRACE_NATIVE_BOOT_PHASE
#define X5R_BRAND TRACE_NATIVE_BRAND
#define X5R_READY TRACE_MMIO8(0x20000A4CU)
#define X5R_LATCH TRACE_MMIO8(0x20000A53U)
#define X5R_IMAGE TRACE_MMIO8(0x20000B6EU)
#define X5R_IWDG TRACE_MMIO32(0x20001650U)
#define X5R_PA TRACE_MMIO32(0x40020010U)
#define X5R_PC TRACE_MMIO32(0x40020810U)
#define X5R_PH TRACE_MMIO32(0x40021C10U)
#define X5R_PULSE ((void (*)(void))0x0803E679U)
#define X5R_GATE ((uint32_t (*)(void))0x0801D6CDU)
#define X5R_SEND ((uint32_t (*)(void))0x0803E6D1U)
#define X5R_DELAY_MS ((void (*)(uint32_t))0x08036B71U)

/* Selector 0x107 retains X5BT v1 <IHH14I. The four IDRs are raw. Flags
 * 4 and 6 describe the round head's PB5. The upper half of wait_intervals
 * counts 5 ms polls. No simulated reset, weak pull or forced sleep. */
typedef struct {
    uint32_t magic;
    uint16_t abi, length;
    uint32_t entry_pa, entry_pb, entry_pc, entry_ph, flags;
    uint32_t pulse_before, pulse_after, gate_before, gate_after, gate_result;
    uint32_t wait_intervals, send_before, send_after, send_result;
} x5_boot_snapshot;

_Static_assert(sizeof(x5_boot_snapshot) == 64, "X5BT overlaps transport buffer");
#define X5_BOOT (*(volatile x5_boot_snapshot *)0x2001FE40U)
enum {
    X5R_BATTERY = 1U,
    X5R_MENU_HELD = 1U << 1,
    X5R_POWER_HELD = 1U << 2,
    X5R_SET_RELEASED = 1U << 3,
    X5R_PB5_LOW = 1U << 4,
    X5R_SAW_LOW = 1U << 6,
    X5R_PULSED = 1U << 7,
    X5R_NIKON_READY = 1U << 8,
    X5R_GATE_CALLED = 1U << 9,
    X5R_SEND_CALLED = 1U << 10,
    X5R_SEND_RETURNED = 1U << 11,
    X5R_REJECTED = 1U << 12,
    X5R_MASKED = 1U << 13,
    X5R_RECHECKED = 1U << 14,
    X5R_EXTENDED = 1U << 24,
};

static uint32_t x5r_status(void)
{
    return X5R_PHASE | ((uint32_t)X5R_READY << 8) |
           ((uint32_t)X5R_BRAND << 16) | ((uint32_t)X5R_IMAGE << 24);
}

/* +49B10: the sample is in r0. +49B1A restores PB5's pull-up. */
void it32_film_x5_boot_entry(uint32_t sampled)
{
    uint32_t pa = X5R_PA, pc = X5R_PC;
    uint32_t flags = (pa & 0x10U ? X5R_BATTERY : 0U) |
                     (pc & 2U ? 0U : X5R_MENU_HELD) |
                     (pc & 0x2000U ? 0U : X5R_POWER_HELD) |
                     (pc & 0x4000U ? X5R_SET_RELEASED : 0U);
    X5_BOOT.magic = 0x54423558U;
    X5_BOOT.abi = 1;
    X5_BOOT.length = sizeof(X5_BOOT);
    X5_BOOT.entry_pa = pa;
    X5_BOOT.entry_pb = sampled;
    X5_BOOT.entry_pc = pc;
    X5_BOOT.entry_ph = X5R_PH;
    X5_BOOT.pulse_before = x5r_status();
    if (!(sampled & 0x20U)) {
        flags |= X5R_PB5_LOW | X5R_SAW_LOW | X5R_PULSED;
#if defined(IT32_FILM_BOOT_RX_FAST) && defined(IT32_FILM_DOCK_TRACE)
        it32_film_trace_cold_pulse();
#endif
        X5R_PULSE();
    }
    X5_BOOT.flags = flags;
    X5_BOOT.pulse_after = x5r_status();
}

/* A loader may identify itself directly with C4, without a preceding BB.
 * A received BB00 is distinct from not having seen a version at all. */
static bool x5r_update_peer(void)
{
    unsigned rev = TRACE_MAGNET.last_valid_bb_wire;
    if (rev == 0U)
        return !TRACE_UPGRADE.bb_echo_count && !TRACE_UPGRADE.bb_ff_count;
    return rev >= 2U && rev <= 0x19U && rev != IT32_FILM_SPLIT_MODE;
}

static bool x5r_loader_ready(void)
{
    return X5R_READY == 1U && X5R_BRAND == 2U && X5R_IMAGE == 0x7BU &&
           TRACE_UPGRADE.c4_stage1_count && TRACE_UPGRADE.last_c4_payload == 2U &&
           x5r_update_peer();
}

/* +49BB0: on older Nikon versions only, allow a late stage-1 C4 while
 * the native BB inhibit is still clear. No extra wait on an empty dock. */
uint32_t it32_film_x5_boot_gate(void)
{
    X5_BOOT.gate_before = x5r_status();
    X5_BOOT.flags |= X5R_GATE_CALLED;
    uint32_t result = X5R_GATE(), mask;
    __asm volatile("mrs %0, primask" : "=r"(mask));
    if (mask) X5_BOOT.flags |= X5R_MASKED;
    const uint32_t cold = X5R_BATTERY | X5R_SET_RELEASED;
    unsigned ticks = 0;
    if (!mask && (X5_BOOT.flags & cold) == cold && TRACE_MAGNET.last_valid_bb_wire) {
        while (ticks < 1000U && X5R_PHASE == 1U && !X5R_READY && X5R_BRAND == 2U &&
               X5R_IMAGE == 0x7BU && !TRACE_NATIVE_BB_GATE_A10 && !TRACE_NATIVE_BB_GATE_A11 &&
               (X5R_PA & 0x10U) && (X5R_PC & 0x4000U) && x5r_update_peer()) {
            if (X5R_IWDG == 0x40003000U)
                TRACE_MMIO32(0x40003000U) = 0xAAAAU;
            X5R_DELAY_MS(5U);
            ++ticks;
        }
    }
    if (ticks) X5_BOOT.flags |= X5R_EXTENDED;
    X5_BOOT.wait_intervals = ticks << 16;
    if (X5R_BRAND == 2U) {
        if (X5R_PHASE == 1U && x5r_loader_ready()) {
            X5_BOOT.flags |= X5R_NIKON_READY;
            /* The original poll can return zero after a late IRQ. Only its
             * own second invocation may authorize a transfer. */
            if (!result) {
                X5_BOOT.flags |= X5R_RECHECKED;
                result = X5R_GATE();
            }
        } else {
            if (result || X5R_READY) X5_BOOT.flags |= X5R_REJECTED;
            result = 0U;
        }
    }
    X5_BOOT.gate_after = x5r_status();
    X5_BOOT.gate_result = result;
    return result;
}

/* +49C24: keep the original sender for the unmodified non-Nikon slots.
 * Recheck the selected peer and the native latch after phase transition. */
void it32_film_x5_boot_send(void)
{
    X5_BOOT.send_before = x5r_status();
    if (X5R_BRAND == 2U || TRACE_COMPANION || (X5_BOOT.gate_after >> 16 & 255U) == 2U) {
        if (!(X5_BOOT.flags & X5R_NIKON_READY) || !X5_BOOT.gate_result ||
            X5R_PHASE != 2U || !X5R_LATCH || !x5r_loader_ready()) {
            X5_BOOT.flags |= X5R_REJECTED;
            return;
        }
    }
    X5_BOOT.flags |= X5R_SEND_CALLED;
    X5_BOOT.send_result = X5R_SEND();
    X5_BOOT.send_after = x5r_status();
    X5_BOOT.flags |= X5R_SEND_RETURNED;
}

static inline uint32_t it32_film_x5_boot_read(uint8_t *out)
{
    const volatile uint8_t *p = (const volatile uint8_t *)&X5_BOOT;
    for (unsigned i = 0; i < sizeof(X5_BOOT); ++i) out[i] = p[i];
    return sizeof(X5_BOOT);
}
