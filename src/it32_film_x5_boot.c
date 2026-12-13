/* V1.18 square head X5 boot-entry observation. Native accessory writes stay native. */

#include <stdbool.h>
#include <stdint.h>

#define X5_BOOT_U8(address) (*(volatile uint8_t *)(address))
#define X5_BOOT_U32(address) (*(volatile uint32_t *)(address))

#define X5_BOOT_GPIO_A X5_BOOT_U32(0x40020010U)
#define X5_BOOT_GPIO_B X5_BOOT_U32(0x40020410U)
#define X5_BOOT_GPIO_C X5_BOOT_U32(0x40020810U)
#define X5_BOOT_GPIO_H X5_BOOT_U32(0x40021C10U)
#define X5_BOOT_PC_MODE X5_BOOT_U32(0x40020800U)
#define X5_BOOT_PC_PULL X5_BOOT_U32(0x4002080CU)
#define X5_BOOT_PC13_SHIFT 26U
#define X5_BOOT_PC13_LEVEL (1U << 13)
#define X5_BOOT_PC13_MASK (3U << X5_BOOT_PC13_SHIFT)
#define X5_BOOT_PHASE X5_BOOT_U8(0x20000A03U)
#define X5_BOOT_BRAND X5_BOOT_U8(0x200000BCU)
#define X5_BOOT_READY X5_BOOT_U8(0x20000A4CU)
#define X5_BOOT_IMAGE_FLAG X5_BOOT_U8(0x20000B6CU)
#define X5_BOOT_NATIVE_LATCH X5_BOOT_U8(0x20000A53U)
#define X5_BOOT_WATCHDOG_HANDLE X5_BOOT_U32(0x2000160CU)

#define X5_BOOT_PULSE ((void (*)(void))0x0803E6B1U)
#define X5_BOOT_GATE ((uint32_t (*)(void))0x0801D729U)
#define X5_BOOT_SEND ((uint32_t (*)(void))0x0803E715U)
#define X5_BOOT_DELAY ((void (*)(uint32_t))0x08036BB9U)
#define X5_BOOT_DELAY_US ((void (*)(uint32_t))0x08036C29U)

enum {
    X5_BOOT_BATTERY = 1U << 0,
    X5_BOOT_MENU_HELD = 1U << 1,
    X5_BOOT_POWER_HELD = 1U << 2,
    X5_BOOT_SET_RELEASED = 1U << 3,
    X5_BOOT_PB15_LOW = 1U << 4,
    X5_BOOT_CHORD_REQUESTED = 1U << 5,
    X5_BOOT_SAW_PB15_LOW = 1U << 6,
    X5_BOOT_PULSE_CALLED = 1U << 7,
    X5_BOOT_NIKON_READY = 1U << 8,
    X5_BOOT_GATE_CALLED = 1U << 9,
    X5_BOOT_SEND_CALLED = 1U << 10,
    X5_BOOT_SEND_RETURNED = 1U << 11,
    X5_BOOT_RECOVERY_REJECTED = 1U << 12,
    X5_BOOT_IRQ_MASKED = 1U << 13,
    X5_BOOT_RECHECKED_GATE = 1U << 14,
    X5_BOOT_WEAK_TRIED = 1U << 15,
    X5_BOOT_WEAK_REACHED = 1U << 16,
    X5_BOOT_WEAK_BLOCKED = 1U << 17,
    X5_BOOT_WEAK_NOT_INPUT = 1U << 18,
    X5_BOOT_AUTO_REQUESTED = 1U << 19,
    X5_BOOT_EXTENDED_GATE = 1U << 24,
};

#ifdef IT32_FILM_UPGRADE_TRACE
#define X5_BOOT_RECOVERY_MASK (X5_BOOT_CHORD_REQUESTED | X5_BOOT_AUTO_REQUESTED | \
                               X5_BOOT_EXTENDED_GATE)
#elif defined(IT32_FILM_X5_BOOT_AUTO)
#define X5_BOOT_RECOVERY_MASK (X5_BOOT_CHORD_REQUESTED | X5_BOOT_AUTO_REQUESTED)
#else
#define X5_BOOT_RECOVERY_MASK X5_BOOT_CHORD_REQUESTED
#endif

/* USB selector 0x107: little-endian <IHH14I, magic "X5BT", version 1.
 * The packed phases are A03, A4C, Nikon brand, image flag B6C, low byte first.
 * wait_intervals has entry wait in its low half and loader wait in its high half. */
typedef struct {
    uint32_t magic;
    uint16_t abi;
    uint16_t length;
    uint32_t entry_pa;
    uint32_t entry_pb;
    uint32_t entry_pc;
    uint32_t entry_ph;
    uint32_t flags;
    uint32_t pulse_before;
    uint32_t pulse_after;
    uint32_t gate_before;
    uint32_t gate_after;
    uint32_t gate_result;
    uint32_t wait_intervals;
    uint32_t send_before;
    uint32_t send_after;
    uint32_t send_result;
} x5_boot_snapshot;

_Static_assert(sizeof(x5_boot_snapshot) == 64, "X5 boot snapshot occupies FE40..FE7F");
#define X5_BOOT (*(volatile x5_boot_snapshot *)0x2001FE40U)

static uint32_t x5_boot_native_snapshot(void)
{
    return (uint32_t)X5_BOOT_PHASE | ((uint32_t)X5_BOOT_READY << 8) |
        ((uint32_t)X5_BOOT_BRAND << 16) | ((uint32_t)X5_BOOT_IMAGE_FLAG << 24);
}

static bool x5_boot_irqs_enabled(void)
{
    uint32_t irq_mask;
    __asm volatile ("mrs %0, primask" : "=r"(irq_mask));
    if (irq_mask != 0U) X5_BOOT.flags |= X5_BOOT_IRQ_MASKED;
    return irq_mask == 0U;
}

static void x5_boot_wait_one_interval(void)
{
    if (X5_BOOT_WATCHDOG_HANDLE == 0x40003000U) {
        X5_BOOT_U32(0x40003000U) = 0xAAAAU;
    }
    X5_BOOT_DELAY(5U);
}

#ifdef IT32_FILM_X5_BOOT_AUTO
static bool x5_boot_observe_pb15(void)
{
    /* On a positively identified battery boot, take short samples to catch a
     * brief high-impedance interval as the accessory resets. */
    for (uint32_t sample = 0; sample < 1500U && X5_BOOT_READY == 0U; ++sample) {
        X5_BOOT_DELAY_US(200U);
        if (sample % 25U == 24U) {
            X5_BOOT.wait_intervals = (sample + 1U) / 25U;
            if (X5_BOOT_WATCHDOG_HANDLE == 0x40003000U) {
                X5_BOOT_U32(0x40003000U) = 0xAAAAU;
            }
        }
        if ((X5_BOOT_GPIO_B & (1U << 15)) == 0U) return true;
    }
    return false;
}
#endif

static bool x5_boot_weak_level(bool high, uint32_t duration)
{
    if ((X5_BOOT_PC_MODE & X5_BOOT_PC13_MASK) != 0U) return false;
    const uint32_t pull = (high ? 1U : 2U) << X5_BOOT_PC13_SHIFT;
    X5_BOOT_PC_PULL = (X5_BOOT_PC_PULL & ~X5_BOOT_PC13_MASK) | pull;
    /* Give the pad a short, bounded settling window. A strong external
     * drive wins; none of this path enables the output driver. */
    for (uint32_t settle = 0; settle < 128U; ++settle) {
        if (((X5_BOOT_GPIO_C & X5_BOOT_PC13_LEVEL) != 0U) == high) {
            if (duration != 0U) X5_BOOT_DELAY(duration);
            return ((X5_BOOT_PC_MODE & X5_BOOT_PC13_MASK) == 0U) &&
                (((X5_BOOT_GPIO_C & X5_BOOT_PC13_LEVEL) != 0U) == high);
        }
    }
    return false;
}

static void x5_boot_try_weak_pulse(void)
{
    if ((X5_BOOT_PC_MODE & X5_BOOT_PC13_MASK) != 0U) {
        X5_BOOT.flags |= X5_BOOT_WEAK_NOT_INPUT;
        return;
    }
    const uint32_t saved_pull = X5_BOOT_PC_PULL & X5_BOOT_PC13_MASK;
    X5_BOOT.flags |= X5_BOOT_WEAK_TRIED;
    uint32_t failed = 0;
    if (!x5_boot_weak_level(false, 6U)) failed = 1;
    else if (!x5_boot_weak_level(true, 1U)) failed = 2;
    else if (!x5_boot_weak_level(false, 6U)) failed = 3;
    else if (!x5_boot_weak_level(true, 0U)) failed = 4;
    X5_BOOT_PC_PULL = (X5_BOOT_PC_PULL & ~X5_BOOT_PC13_MASK) | saved_pull;
    X5_BOOT.flags |= failed == 0U ? X5_BOOT_WEAK_REACHED :
        X5_BOOT_WEAK_BLOCKED | (failed << 20);
}

void it32_film_x5_boot_entry(uint32_t sampled_pb_idr)
{
    const uint32_t pa = X5_BOOT_GPIO_A;
    const uint32_t pc = X5_BOOT_GPIO_C;
    const uint32_t ph = X5_BOOT_GPIO_H;
    uint32_t flags = 0;

    X5_BOOT.magic = 0x54423558U;
    X5_BOOT.abi = 1;
    X5_BOOT.length = sizeof(x5_boot_snapshot);
    X5_BOOT.entry_pa = pa;
    X5_BOOT.entry_pb = sampled_pb_idr;
    X5_BOOT.entry_pc = pc;
    X5_BOOT.entry_ph = ph;
    if ((ph & 1U) != 0U) flags |= X5_BOOT_BATTERY;
    if ((pa & (1U << 9)) == 0U) flags |= X5_BOOT_MENU_HELD;
    if ((pa & (1U << 8)) == 0U) flags |= X5_BOOT_POWER_HELD;
    if ((pc & (1U << 12)) != 0U) flags |= X5_BOOT_SET_RELEASED;
    if ((sampled_pb_idr & (1U << 15)) == 0U) flags |= X5_BOOT_PB15_LOW;

    const uint32_t chord = X5_BOOT_BATTERY | X5_BOOT_MENU_HELD |
        X5_BOOT_POWER_HELD | X5_BOOT_SET_RELEASED;
    if ((flags & chord) == chord) flags |= X5_BOOT_CHORD_REQUESTED;
#ifdef IT32_FILM_X5_BOOT_AUTO
    if ((flags & (X5_BOOT_BATTERY | X5_BOOT_SET_RELEASED)) ==
        (X5_BOOT_BATTERY | X5_BOOT_SET_RELEASED) &&
        X5_BOOT_PHASE == 1U && X5_BOOT_BRAND == 2U) {
        flags |= X5_BOOT_AUTO_REQUESTED;
    }
#endif
    X5_BOOT.flags = flags;
    bool low = (flags & X5_BOOT_PB15_LOW) != 0U;
    const bool recovery = (flags & X5_BOOT_RECOVERY_MASK) != 0U;
    if (recovery && !low && x5_boot_irqs_enabled()) {
#ifdef IT32_FILM_X5_BOOT_AUTO
        if ((flags & X5_BOOT_AUTO_REQUESTED) != 0U) {
            low = x5_boot_observe_pb15();
        } else
#endif
        {
            for (uint32_t i = 0; i < 60U && !low; ++i) {
                x5_boot_wait_one_interval();
                X5_BOOT.wait_intervals = i + 1U;
                low = (X5_BOOT_GPIO_B & (1U << 15)) == 0U;
            }
        }
    }
    X5_BOOT.pulse_before = x5_boot_native_snapshot();
    /* Preserve the unmodified branch on ordinary boots. The deliberate cold
     * recovery extends the input observation only and still requires a low. */
    if (low && (!recovery || (X5_BOOT_GPIO_B & (1U << 15)) == 0U)) {
        X5_BOOT.flags |= X5_BOOT_SAW_PB15_LOW | X5_BOOT_PULSE_CALLED;
#if defined(IT32_FILM_BOOT_RX_FAST) && defined(IT32_FILM_DOCK_TRACE)
        it32_film_trace_cold_pulse();
#endif
        X5_BOOT_PULSE();
    } else if (recovery && X5_BOOT_PHASE == 1U && X5_BOOT_READY == 0U &&
               x5_boot_irqs_enabled()) {
        x5_boot_try_weak_pulse();
    }
    X5_BOOT.pulse_after = x5_boot_native_snapshot();
}

static bool x5_boot_nikon_ready(void)
{
    return X5_BOOT_PHASE == 1U && X5_BOOT_READY == 1U && X5_BOOT_BRAND == 2U;
}

#ifdef IT32_FILM_UPGRADE_TRACE
static bool x5_boot_awaiting_old_shoe(void)
{
    const uint8_t revision = X5_BOOT_U8(0x2001D183U);
    const uint8_t brand = X5_BOOT_BRAND;
#ifdef IT32_CLEAN_PROFILE
    /* Keep the inter-version window symmetric for Clean photo and engineering.
     * Zero means identification is still pending. A real C4 stays mandatory. */
    return (brand == 0U || brand == 2U) &&
           (revision == 0U || (revision >= 2U && revision <= 0x17U &&
                                revision != IT32_FILM_SPLIT_MODE));
#elif defined(IT32_FILM_SPLIT_MODE)
    /* First-time installs may still run factory BB04. The older diagnostic
     * chain first extended the wait for BB08, closing it on BB04..BB07.
     * Only extend phase 1. The native loader still requires a valid Nikon C4. */
    return (brand == 0U || brand == 2U) &&
           (revision == 0U || (revision >= 2U && revision < IT32_FILM_SPLIT_MODE));
#else
    return (revision == 0U || revision == 8U) && (brand == 0U || brand == 2U);
#endif
}
#endif

static bool x5_boot_wait_for_nikon(void)
{
    if (!x5_boot_irqs_enabled()) return false;
    const uint32_t entry_intervals = X5_BOOT.wait_intervals & 0xFFFFU;
#ifdef IT32_FILM_UPGRADE_TRACE
    const bool extended = (X5_BOOT.flags & X5_BOOT_EXTENDED_GATE) != 0U;
    const uint32_t max_intervals = extended ? 1000U : 100U;
#else
    const uint32_t max_intervals = 100U;
#endif
    for (uint32_t intervals = 0; intervals < max_intervals && X5_BOOT_PHASE == 1U;
         ++intervals) {
        if (X5_BOOT_READY != 0U) break;
#ifdef IT32_FILM_UPGRADE_TRACE
        if (extended && !x5_boot_awaiting_old_shoe()) break;
#endif
        x5_boot_wait_one_interval();
        X5_BOOT.wait_intervals = entry_intervals | ((intervals + 1U) << 16);
    }
    return x5_boot_nikon_ready();
}

uint32_t it32_film_x5_boot_gate(void)
{
    X5_BOOT.gate_before = x5_boot_native_snapshot();
    X5_BOOT.flags |= X5_BOOT_GATE_CALLED;
    uint32_t result = X5_BOOT_GATE();
#ifdef IT32_FILM_UPGRADE_TRACE
    /* The native caller disables the BB reset reply and enters phase 2 as
     * soon as this function returns. Give the older shoe time to report its
     * version in phase 1 while still requiring a genuine C4. */
    const uint32_t cold = X5_BOOT_BATTERY | X5_BOOT_SET_RELEASED;
    if (X5_BOOT_PHASE == 1U && (X5_BOOT.flags & cold) == cold && x5_boot_awaiting_old_shoe()) {
        X5_BOOT.flags |= X5_BOOT_EXTENDED_GATE;
    }
#endif
    if ((X5_BOOT.flags & X5_BOOT_RECOVERY_MASK) != 0U) {
        bool ready = x5_boot_nikon_ready();
        if (!ready) {
            ready = x5_boot_wait_for_nikon();
        }
        if (ready) {
            X5_BOOT.flags |= X5_BOOT_NIKON_READY;
            if (result == 0U) {
                /* The native poll sometimes returns 0 after a late C4. Its
                 * entry returns 1 when the validated flag is already present. */
                X5_BOOT.flags |= X5_BOOT_RECHECKED_GATE;
                result = X5_BOOT_GATE();
            }
        } else {
            X5_BOOT.flags |= X5_BOOT_RECOVERY_REJECTED;
            result = 0U;
        }
    }
    X5_BOOT.gate_after = x5_boot_native_snapshot();
    X5_BOOT.gate_result = result;
    return result;
}

void it32_film_x5_boot_send(void)
{
    X5_BOOT.send_before = x5_boot_native_snapshot();
    if ((X5_BOOT.flags & X5_BOOT_RECOVERY_MASK) != 0U &&
        ((X5_BOOT.flags & X5_BOOT_NIKON_READY) == 0U || X5_BOOT_BRAND != 2U ||
         X5_BOOT_READY != 1U || X5_BOOT_IMAGE_FLAG != 0x7BU ||
         X5_BOOT_NATIVE_LATCH == 0U)) {
        X5_BOOT.flags |= X5_BOOT_RECOVERY_REJECTED;
        return;
    }
    X5_BOOT.flags |= X5_BOOT_SEND_CALLED;
    X5_BOOT.send_result = X5_BOOT_SEND();
    X5_BOOT.send_after = x5_boot_native_snapshot();
    X5_BOOT.flags |= X5_BOOT_SEND_RETURNED;
}

#ifdef IT32_CLEAN_PROFILE
static inline
#endif
uint32_t it32_film_x5_boot_read(uint8_t *out)
{
    const volatile uint8_t *in = (const volatile uint8_t *)&X5_BOOT;
    for (uint32_t i = 0; i < sizeof(x5_boot_snapshot); ++i) out[i] = in[i];
    return sizeof(x5_boot_snapshot);
}
