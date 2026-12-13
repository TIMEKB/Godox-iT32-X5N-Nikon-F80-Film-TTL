/* Nikon hot-shoe trace via the square iT32 V1.18 magnetic SPI receiver. */
#include <stdbool.h>
#include <stdint.h>

#define TRACE_MMIO8(addr) (*(volatile uint8_t *)(addr))
#define TRACE_MMIO32(addr) (*(volatile uint32_t *)(addr))
#define TRACE_CYCLES TRACE_MMIO32(0xE0001004U)
#define TRACE_CORE_CLOCK TRACE_MMIO32(0x20000BD8U)
#define TRACE_MILLIS TRACE_MMIO32(0x20001104U)
#define TRACE_NATIVE_BRAND TRACE_MMIO8(0x200000BCU)
#define TRACE_NATIVE_RX_INDEX TRACE_MMIO8(0x20000A05U)
#define TRACE_NATIVE_RX_LENGTH TRACE_MMIO8(0x20000A06U)
#define TRACE_NATIVE_RX_BUSY TRACE_MMIO8(0x20000A07U)
#define TRACE_NATIVE_RX_SUM TRACE_MMIO8(0x20000A2CU)
#define TRACE_COMPANION TRACE_MMIO8(0x2001D182U)
#define TRACE_NATIVE_FRAME ((volatile uint8_t *)0x20001420U)
#define TRACE_NATIVE_PENDING TRACE_MMIO32(0x40013C14U)
#define TRACE_NATIVE_GPIOB TRACE_MMIO32(0x40020410U)
#ifdef IT32_FILM_WIRELESS_FTTL
#define TRACE_WIRELESS_GATE (TRACE_MMIO8(0x2001D181U) == 2U)
#endif

#define TRACE_OPCODE 0xE8U
#define TRACE_TAG_BASE 0xD0U
#define TRACE_PAGE_COUNT 5U
#define TRACE_PAGE_DATA 21U
#define TRACE_SNAPSHOT_SIZE 96U
#if defined(IT32_FILM_PROBE_Q) || defined(IT32_FILM_D4_EXTENSION)
#define TRACE_D4_SIZE 8U
#define TRACE_D4_BUFFERS ((volatile uint8_t (*)[TRACE_D4_SIZE])0x2001FDB0U)
#endif
#define TRACE_PACKET_TIMEOUT_MS 40U
#define TRACE_FULL_MASK ((1U << TRACE_PAGE_COUNT) - 1U)
#define TRACE_PB15_MASK (1U << 15U)

enum {
    TRACE_RELEASE_WATCH = 1U << 0,
    TRACE_RELEASE_AFTER_LIMIT = 1U << 1,
    TRACE_RELEASE_DURING_GATE = 1U << 2,
    TRACE_RELEASE_HIGH_AT_LIMIT = 1U << 3,
    TRACE_RELEASE_WATCH_LOST = 1U << 4,
};

typedef struct {
    uint8_t data[TRACE_SNAPSHOT_SIZE];
    uint32_t irq_count;
    uint32_t irq_low_count;
    uint32_t irq_cycles;
    uint32_t gate_count;
    uint32_t gate_cycles;
    uint32_t release_count;
    uint32_t release_cycles;
    uint32_t gate_clock;
} trace_sync_bank;

typedef struct {
    uint8_t data[TRACE_SNAPSHOT_SIZE];
    uint32_t received;
    uint32_t discarded;
    uint32_t rx_started_ms;
    uint32_t published_cycles;
    uint32_t published_irq_count;
    uint32_t release_delay_cycles;
    uint8_t pending_mask;
    uint8_t pending_generation;
    uint8_t front;
    uint8_t published_generation;
    uint8_t has_snapshot;
    uint8_t release_flags;
    uint8_t last_gate_cause;
    uint8_t last_irq_level;
} trace_transport_bank;

typedef struct {
    uint32_t magic;
    uint16_t abi;
    uint16_t page_mask;
    uint32_t received;
    uint32_t discarded;
    uint32_t irq_count;
    uint32_t irq_low_count;
    uint32_t irq_cycles;
    uint32_t gate_count;
    uint32_t gate_cycles;
    uint32_t release_count;
    uint32_t release_cycles;
    uint32_t release_delay_cycles;
    uint8_t last_gate_cause;
    uint8_t last_irq_level;
    uint8_t current_level;
    uint8_t release_flags;
    uint32_t clock_hz;
} trace_usb_header;

typedef struct {
    uint32_t generation;
    uint32_t receipt_cycles;
    uint32_t body_irq_at_receipt;
    uint8_t wire[24];
} trace_usb_page;

#ifdef IT32_FILM_TRACE_MAIN
#ifdef IT32_FILM_DOCK_TRACE
enum {
    DOCK_EVENT_BA = 1U,
    DOCK_EVENT_BB_ECHO = 2U,
    DOCK_EVENT_BB_FF = 3U,
    DOCK_EVENT_C4 = 4U,
    DOCK_EVENT_WARM_PULSE = 5U,
    DOCK_EVENT_C7 = 6U,
#ifdef IT32_FILM_BOOT_RX_FAST
    DOCK_EVENT_COLD_PULSE = 7U,
#endif
    DOCK_EARLY_COUNT = 3U,
    DOCK_RECENT_COUNT = 4U,
    DOCK_FIRST_SHIFT = 2U,
    DOCK_RECENT_SHIFT = 4U,
    DOCK_OVERFLOW = 0x80U,
};

typedef struct {
    uint16_t millis;
    uint8_t phase_and_kind;
    uint8_t value;
} trace_dock_event;

static void trace_dock_record(uint8_t kind, uint8_t value);
#endif

typedef struct {
    uint32_t idle;
    uint32_t d0;
    uint32_t d0_marker_preconditions;
    uint32_t ba;
    uint32_t bb;
    uint32_t b6;
    uint32_t e8_attempt;
    uint32_t e8_accepted;
    uint32_t c4;
    uint32_t c7;
    uint32_t c9;
    uint32_t c2;
} trace_magnet_counts;

typedef struct {
    trace_magnet_counts counts;
    uint8_t last_idle_opcode;
    uint8_t last_valid_bb_wire;
    uint8_t last_e8_block;
#ifdef IT32_FILM_DOCK_TRACE
    uint8_t dock_control;
    trace_dock_event dock_early[DOCK_EARLY_COUNT];
#endif
} trace_magnet_state;

typedef struct {
    uint32_t magic;
    uint16_t abi;
    uint16_t length;
    trace_magnet_counts counts;
    uint8_t last_idle_opcode;
    uint8_t last_valid_bb_wire;
    uint8_t native_bb_version;
    uint8_t native_brand;
    uint8_t companion;
    uint8_t rx_index;
    uint8_t rx_busy;
    uint8_t last_e8_block;
} trace_usb_magnet;

_Static_assert(sizeof(trace_magnet_state) <= 64U, "magnetic diagnostics state size");
_Static_assert(sizeof(trace_usb_magnet) == 64U, "magnetic diagnostics USB size");
#define TRACE_MAGNET (*(volatile trace_magnet_state *)0x2001FDC0U)

static void trace_magnet_observe(uint8_t opcode)
{
    ++TRACE_MAGNET.counts.idle;
#ifdef IT32_CLEAN_PHOTO
    /* D0 normally takes the fast path. A partial or busy E8 can expire
     * on this very byte, in which case the C path must still count D0. */
    if (opcode == 0xD0U) ++TRACE_MAGNET.counts.d0;
    if (opcode == TRACE_OPCODE) ++TRACE_MAGNET.counts.e8_attempt;
#else
    TRACE_MAGNET.last_idle_opcode = opcode;
    switch (opcode) {
    case 0xD0U:
        ++TRACE_MAGNET.counts.d0;
        if (TRACE_NATIVE_BRAND == 2U && TRACE_COMPANION == 1U) {
            ++TRACE_MAGNET.counts.d0_marker_preconditions;
        }
        break;
    case 0xBAU: ++TRACE_MAGNET.counts.ba; break;
    case 0xBBU: ++TRACE_MAGNET.counts.bb; break;
    case 0xB6U: ++TRACE_MAGNET.counts.b6; break;
    case 0xC4U: ++TRACE_MAGNET.counts.c4; break;
    case 0xC7U: ++TRACE_MAGNET.counts.c7; break;
    case 0xC9U: ++TRACE_MAGNET.counts.c9; break;
    case 0xC2U: ++TRACE_MAGNET.counts.c2; break;
    case TRACE_OPCODE:
        ++TRACE_MAGNET.counts.e8_attempt;
        TRACE_MAGNET.last_e8_block = (TRACE_NATIVE_RX_BUSY != 0U ? 1U : 0U) |
                                    (TRACE_NATIVE_BRAND != 2U ? 2U : 0U) |
                                    (TRACE_COMPANION != 1U ? 4U : 0U);
        break;
    default: break;
    }
#endif
}
#endif

#ifdef IT32_FILM_UPGRADE_TRACE
#define TRACE_NATIVE_BOOT_PHASE TRACE_MMIO8(0x20000A03U)
#define TRACE_NATIVE_BB_GATE_A10 TRACE_MMIO8(0x20000A10U)
#define TRACE_NATIVE_BB_GATE_A11 TRACE_MMIO8(0x20000A11U)

typedef struct {
    uint32_t bb_echo_count;
    uint32_t bb_ff_count;
    uint32_t c4_valid_count;
    uint32_t c4_stage1_count;
    uint32_t last_c4_ms;
    uint8_t last_bb_reply;
    uint8_t last_bb_phase;
    uint8_t last_bb_wire_revision;
    uint8_t last_bb_a10;
    uint8_t last_bb_a11;
    uint8_t last_c4_phase;
    uint8_t last_c4_payload;
    uint8_t last_c4_brand_before;
} trace_upgrade_state;

typedef struct {
    uint32_t magic;
    uint16_t abi;
    uint16_t length;
    trace_upgrade_state state;
} trace_usb_upgrade;

/* This is the gap between the meter in the combined build and the Q buffers. */
_Static_assert(sizeof(meter_state) <= 0x194U, "meter state overlaps the upgrade trace");
_Static_assert(sizeof(trace_upgrade_state) == 28U, "upgrade trace overlaps the Q buffers");
_Static_assert(sizeof(trace_usb_upgrade) == 36U, "upgrade trace USB layout");
#define TRACE_UPGRADE (*(volatile trace_upgrade_state *)0x2001FD94U)

/* Both native callsites have already validated the frame and written the reply
 * to SPI. The ordinary echo callsite is shared by other packet types. */
void it32_film_trace_upgrade_ack(uint32_t reply)
{
    if (TRACE_NATIVE_FRAME[0] != 0xBBU) {
        return;
    }
    if (reply == 0xBBU) {
        ++TRACE_UPGRADE.bb_echo_count;
    } else if (reply == 0xFFU) {
        ++TRACE_UPGRADE.bb_ff_count;
    } else {
        return;
    }
    TRACE_UPGRADE.last_bb_reply = (uint8_t)reply;
    TRACE_UPGRADE.last_bb_phase = TRACE_NATIVE_BOOT_PHASE;
    TRACE_UPGRADE.last_bb_wire_revision = TRACE_NATIVE_FRAME[1];
    TRACE_UPGRADE.last_bb_a10 = TRACE_NATIVE_BB_GATE_A10;
    TRACE_UPGRADE.last_bb_a11 = TRACE_NATIVE_BB_GATE_A11;
#ifdef IT32_FILM_DOCK_TRACE
    trace_dock_record(reply == 0xBBU ? DOCK_EVENT_BB_ECHO : DOCK_EVENT_BB_FF,
                      TRACE_NATIVE_FRAME[1]);
#endif
}
#endif

_Static_assert(sizeof(trace_sync_bank) == 128, "trace sync bank size");
_Static_assert(sizeof(trace_transport_bank) == 128, "trace transport bank size");
_Static_assert(sizeof(trace_usb_header) == 56, "trace USB header size");
_Static_assert(sizeof(trace_usb_page) == 36, "trace USB page size");

#define TRACE_SYNC (*(volatile trace_sync_bank *)0x2001FB80U)
#define TRACE_LINK (*(volatile trace_transport_bank *)0x2001FE80U)

/* Only the diagnostic header (0x100) consumes the discarded-frame counter. */
#ifdef IT32_CLEAN_PHOTO
#define TRACE_DISCARD() ((void)0)
#else
#define TRACE_DISCARD() (++TRACE_LINK.discarded)
#endif

static uint32_t trace_lock(void)
{
    uint32_t mask;
    __asm volatile ("mrs %0, primask\n cpsid i" : "=r"(mask) :: "memory");
    return mask;
}

static void trace_unlock(uint32_t mask)
{
    __asm volatile ("msr primask, %0" :: "r"(mask) : "memory");
}

static void trace_copy(uint8_t *out, const void *record, uint32_t length)
{
    const uint8_t *bytes = record;
    for (uint32_t i = 0; i < length; ++i) {
        out[i] = bytes[i];
    }
}

#if defined(IT32_FILM_WAKE_TRACE) || defined(IT32_FILM_BODY_RESUME)
#define TRACE_WAKE_ABI 1U

typedef struct {
    uint32_t count;
    uint32_t millis;
    uint32_t low_samples;
    uint32_t ab6;
} trace_wake_resume;

typedef struct {
    uint32_t magic;
    uint16_t abi;
    uint16_t length;
    trace_wake_resume resume;
} trace_usb_wake_resume;

#define TRACE_WAKE_RESUME (*(volatile trace_wake_resume *)IT32_FILM_BODY_RESUME)
_Static_assert(sizeof(trace_wake_resume) == 0x10U, "wake resume overlaps contact state");
_Static_assert(sizeof(trace_usb_wake_resume) == 24U, "wake resume USB layout");

/* Called when the original deep-standby polling loop has accepted the wake. */
void it32_film_wake_body_resume(uint32_t low_samples)
{
    const uint32_t masked = trace_lock();
    TRACE_WAKE_RESUME.millis = TRACE_MILLIS;
    TRACE_WAKE_RESUME.low_samples = low_samples;
    TRACE_WAKE_RESUME.ab6 = TRACE_MMIO8(0x20000AB6U);
    ++TRACE_WAKE_RESUME.count;
    trace_unlock(masked);
}


static uint32_t trace_wake_read(uint8_t *out, uint16_t selector)
{
    if (selector == 0x10DU) {
        const trace_usb_wake_resume record = {
            0x52573558U, TRACE_WAKE_ABI, sizeof(trace_usb_wake_resume), TRACE_WAKE_RESUME,
        };
        trace_copy(out, &record, sizeof(record));
        return sizeof(record);
    }
    return 0;
}
#endif

#ifdef IT32_FILM_CONTACT_TEST
#define TRACE_CONTACT_TAG 0xE1U
#define TRACE_CONTACT_ABI 1U
#define TRACE_CONTACT_SIZE 21U

typedef struct {
    uint32_t accepted;
    uint32_t received_ms;
    uint8_t payload[TRACE_CONTACT_SIZE];
#ifdef IT32_FILM_ISOLATE_E8
    /* First padding byte. The guarded idle SPI entry checks this byte before
     * interpreting an opcode. It never shares the OEM receive buffer. */
    uint8_t skip_remaining;
#endif
} trace_contact_state;

typedef struct {
    uint32_t magic;
    uint16_t abi;
    uint16_t length;
    uint32_t accepted;
    uint32_t received_ms;
    uint32_t clock_hz;
    uint8_t revision;
    uint8_t payload[TRACE_CONTACT_SIZE];
    uint8_t reserved[2];
} trace_usb_contact;

_Static_assert(TRACE_CONTACT_SIZE == TRACE_PAGE_DATA, "contact frame payload length");
_Static_assert(sizeof(trace_contact_state) == 32U, "contact state RAM size");
_Static_assert(sizeof(trace_usb_contact) == 44U, "contact USB packet layout");
#ifndef IT32_FILM_CONTACT_BASE
#define IT32_FILM_CONTACT_BASE 0x2001D2B0U
#endif
#define TRACE_CONTACT (*(volatile trace_contact_state *)IT32_FILM_CONTACT_BASE)
#ifdef IT32_FILM_ISOLATE_E8
_Static_assert(__builtin_offsetof(trace_contact_state, skip_remaining) == 29U, "fast SPI guard offset");
#endif

static bool trace_contact_peer(void)
{
    const uint8_t phase = TRACE_NATIVE_BOOT_PHASE;
    return TRACE_MAGNET.last_valid_bb_wire == IT32_FILM_CONTACT_TEST &&
           TRACE_NATIVE_BRAND == 2U && TRACE_COMPANION == 1U &&
           phase != 1U && phase != 2U;
}

static void trace_contact_commit(void)
{
    const volatile uint8_t *data = TRACE_NATIVE_FRAME + 3U;
    /* The high byte of the levels field is reserved. */
    if (!trace_contact_peer() || TRACE_NATIVE_FRAME[2] != TRACE_CONTACT_ABI ||
        data[5] != 0U) {
        TRACE_DISCARD();
        return;
    }
    const uint32_t masked = trace_lock();
    for (uint32_t i = 0; i < TRACE_CONTACT_SIZE; ++i) {
        TRACE_CONTACT.payload[i] = data[i];
    }
    TRACE_CONTACT.received_ms = TRACE_MILLIS;
    ++TRACE_CONTACT.accepted;
    trace_unlock(masked);
}

static uint32_t trace_contact_read(uint8_t *out)
{
    trace_usb_contact record;
    record.magic = 0x54433558U;
    record.abi = TRACE_CONTACT_ABI;
    record.length = sizeof(record);
    record.accepted = TRACE_CONTACT.accepted;
    record.received_ms = TRACE_CONTACT.received_ms;
    record.clock_hz = TRACE_CORE_CLOCK;
    record.revision = TRACE_MAGNET.last_valid_bb_wire;
    for (uint32_t i = 0; i < TRACE_CONTACT_SIZE; ++i) {
        record.payload[i] = TRACE_CONTACT.payload[i];
    }
    record.reserved[0] = 0U;
    record.reserved[1] = 0U;
    trace_copy(out, &record, sizeof(record));
    return sizeof(record);
}
#endif

#ifdef IT32_FILM_DOCK_TRACE
/* The first three events fill spare space in the magnet state. Four more
 * entries use the 16 bytes between USB state and the X5 boot snapshot. */
#define TRACE_DOCK_RECENT ((volatile trace_dock_event *)0x2001FE30U)
#endif
#ifdef IT32_FILM_BOOT_RX_FAST
/* Two counters written by the native receiver veneers, directly below the
 * recent dock events and after the USB state. */
#define TRACE_FAST_BB_BUSY (*(volatile uint16_t *)0x2001FE2CU)
#define TRACE_FAST_BB_BAD_SUM (*(volatile uint16_t *)0x2001FE2EU)

typedef struct {
    uint32_t magic;
    uint16_t abi;
    uint16_t length;
    uint16_t bb_busy;
    uint16_t bb_bad_sum;
} trace_usb_boot_rx;

_Static_assert(sizeof(trace_usb_boot_rx) == 12U, "boot RX fault USB layout");
#endif

#ifdef IT32_FILM_DOCK_TRACE
typedef struct {
    uint32_t magic;
    uint16_t abi;
    uint16_t length;
    uint32_t now_ms;
    uint8_t first_count;
    uint8_t recent_count;
    uint16_t flags;
    trace_dock_event events[DOCK_EARLY_COUNT + DOCK_RECENT_COUNT];
} trace_usb_dock;

_Static_assert(sizeof(trace_magnet_state) == 64U, "dock log magnet layout");
_Static_assert(sizeof(trace_dock_event) == 4U, "dock log event layout");
_Static_assert(sizeof(trace_usb_dock) == 44U, "dock log USB layout");

static void trace_dock_record(uint8_t kind, uint8_t value)
{
    const uint32_t masked = trace_lock();
    uint8_t control = TRACE_MAGNET.dock_control;
    const uint8_t first_count = (control >> DOCK_FIRST_SHIFT) & 3U;
    volatile trace_dock_event *slot;
    if (first_count < DOCK_EARLY_COUNT) {
        slot = &TRACE_MAGNET.dock_early[first_count];
        control += 1U << DOCK_FIRST_SHIFT;
    } else {
        const uint8_t recent_count = (control >> DOCK_RECENT_SHIFT) & 7U;
        const uint8_t next = control & 3U;
        slot = &TRACE_DOCK_RECENT[next];
        control = (uint8_t)((control & ~3U) | ((next + 1U) & 3U));
        if (recent_count < DOCK_RECENT_COUNT) {
            control += 1U << DOCK_RECENT_SHIFT;
        } else {
            control |= DOCK_OVERFLOW;
        }
    }
    *slot = (trace_dock_event){(uint16_t)TRACE_MILLIS,
                              (uint8_t)((TRACE_NATIVE_BOOT_PHASE << 3U) | kind), value};
    TRACE_MAGNET.dock_control = control;
    trace_unlock(masked);
}

static void trace_dock_pulse(uint8_t kind)
{
    uint32_t mask;
    __asm volatile ("mrs %0, primask" : "=r"(mask));
    const uint8_t pins = ((TRACE_NATIVE_GPIOB >> 15U) & 1U) |
        (((TRACE_MMIO32(0x40020810U) >> 13U) & 1U) << 1U) | ((mask & 1U) << 2U);
    trace_dock_record(kind, pins);
}

/* The caller retains the original conditional branch and invokes the same
 * OEM function after recording the condition at its warm entry. */
void it32_film_trace_warm_pulse(void)
{
    trace_dock_pulse(DOCK_EVENT_WARM_PULSE);
}

#ifdef IT32_FILM_BOOT_RX_FAST
static void it32_film_trace_cold_pulse(void)
{
    trace_dock_pulse(DOCK_EVENT_COLD_PULSE);
}
#endif

static uint32_t trace_dock_read(uint8_t *out)
{
    const uint8_t control = TRACE_MAGNET.dock_control;
    trace_usb_dock record;
    record.magic = 0x4B443558U;
    record.abi = 1U;
    record.length = sizeof(record);
    record.now_ms = TRACE_MILLIS;
    record.first_count = (control >> DOCK_FIRST_SHIFT) & 3U;
    record.recent_count = (control >> DOCK_RECENT_SHIFT) & 7U;
    record.flags = (control & DOCK_OVERFLOW) != 0U;
    for (uint8_t i = 0U; i < DOCK_EARLY_COUNT; ++i) {
        record.events[i] = TRACE_MAGNET.dock_early[i];
    }
    const uint8_t oldest = record.recent_count == DOCK_RECENT_COUNT ? control & 3U : 0U;
    for (uint8_t i = 0U; i < DOCK_RECENT_COUNT; ++i) {
        record.events[DOCK_EARLY_COUNT + i] = TRACE_DOCK_RECENT[(oldest + i) & 3U];
    }
    trace_copy(out, &record, sizeof(record));
    return sizeof(record);
}
#endif

#ifndef IT32_CLEAN_PHOTO
static volatile uint8_t *trace_data_bank(uint8_t bank)
{
    return bank == 0U ? TRACE_SYNC.data : TRACE_LINK.data;
}

static uint32_t trace_page_size(uint32_t page)
{
    const uint32_t available = TRACE_SNAPSHOT_SIZE - page * TRACE_PAGE_DATA;
    return available < TRACE_PAGE_DATA ? available : TRACE_PAGE_DATA;
}

#ifdef TRACE_D4_SIZE
static uint32_t trace_extension_size(uint32_t page)
{
    return page == TRACE_PAGE_COUNT - 1U ? TRACE_D4_SIZE : 0U;
}
#endif

static bool trace_pb15_high(void)
{
    return (TRACE_NATIVE_GPIOB & TRACE_PB15_MASK) != 0U;
}
#endif

static bool trace_expire_receiver(void)
{
    if (TRACE_NATIVE_RX_INDEX == 0U || TRACE_NATIVE_FRAME[0] != TRACE_OPCODE) {
        return false;
    }
    if ((uint32_t)(TRACE_MILLIS - TRACE_LINK.rx_started_ms) < TRACE_PACKET_TIMEOUT_MS) {
        return false;
    }
    TRACE_NATIVE_RX_INDEX = 0U;
    TRACE_DISCARD();
    return true;
}

/* Seed the native list for our unused opcode. Native RX assembles the frame,
 * checks its checksum, drives the bidirectional ACK, and restores receive mode.
 * Bytes inside any native packet always go to the untouched parser. */
uint32_t it32_film_trace_rx(uint8_t byte)
{
#ifdef IT32_FILM_ISOLATE_E8
    /* A previous shoe can finish a queued packet before BA/BB has completed.
     * Consume the suffix without ACKing or borrowing a busy OEM buffer. */
    if (TRACE_CONTACT.skip_remaining != 0U) {
        if ((uint32_t)(TRACE_MILLIS - TRACE_LINK.rx_started_ms) < TRACE_PACKET_TIMEOUT_MS) {
            --TRACE_CONTACT.skip_remaining;
            return 1U;
        }
        TRACE_CONTACT.skip_remaining = 0U;
    }
#endif
    trace_expire_receiver();
#ifndef IT32_FILM_ISOLATE_E8
    /* Keep historical BINs reproducible. In the isolated build an accepted
     * E8 stays a 25-byte frame, even if the peer uses an older payload.
     * The native checksum and the 40 ms truncated-frame timeout still apply.
     * Only trace_commit may interpret its tag or publish matching data. */
    if (TRACE_NATIVE_RX_INDEX == 1U && TRACE_NATIVE_FRAME[0] == TRACE_OPCODE &&
        (byte < TRACE_TAG_BASE || byte >= TRACE_TAG_BASE + TRACE_PAGE_COUNT)
#ifdef IT32_FILM_CONTACT_TEST
        && !(byte == TRACE_CONTACT_TAG && trace_contact_peer())
#endif
        ) {
        TRACE_NATIVE_RX_INDEX = 0U;
        ++TRACE_LINK.discarded;
    }
#endif
#ifdef IT32_FILM_TRACE_MAIN
    if (TRACE_NATIVE_RX_INDEX == 0U) {
        trace_magnet_observe(byte);
    }
#endif
#ifdef IT32_FILM_ISOLATE_E8
    if (byte != TRACE_OPCODE || TRACE_NATIVE_RX_INDEX != 0U) {
        return 0U;
    }
    const uint8_t brand = TRACE_NATIVE_BRAND;
    if (brand != 2U && brand != 0U) {
        return 0U;
    }
    if (brand == 0U || TRACE_COMPANION != 1U || TRACE_NATIVE_RX_BUSY != 0U) {
        TRACE_LINK.rx_started_ms = TRACE_MILLIS;
        TRACE_CONTACT.skip_remaining = 24U;
        TRACE_DISCARD();
        return 1U;
    }
#else
    if (byte != TRACE_OPCODE || TRACE_NATIVE_RX_INDEX != 0U ||
        TRACE_NATIVE_RX_BUSY != 0U || TRACE_NATIVE_BRAND != 2U ||
        TRACE_COMPANION != 1U) {
        return 0U;
    }
#endif
    TRACE_NATIVE_FRAME[0] = TRACE_OPCODE;
    TRACE_NATIVE_RX_LENGTH = 25U;
    TRACE_NATIVE_RX_SUM = TRACE_OPCODE + 1U;
    TRACE_LINK.rx_started_ms = TRACE_MILLIS;
    TRACE_NATIVE_RX_INDEX = 1U;
#ifdef IT32_FILM_TRACE_MAIN
    ++TRACE_MAGNET.counts.e8_accepted;
#endif
    return 1U;
}

/* Trace only frames whose checksum the native receiver has validated. */
void it32_film_trace_commit(void)
{
#ifdef IT32_FILM_DOCK_TRACE
    switch (TRACE_NATIVE_FRAME[0]) {
    case 0xBAU: trace_dock_record(DOCK_EVENT_BA, TRACE_NATIVE_FRAME[1]); break;
    case 0xC4U: trace_dock_record(DOCK_EVENT_C4, TRACE_NATIVE_FRAME[1]); break;
    case 0xC7U: trace_dock_record(DOCK_EVENT_C7, TRACE_NATIVE_FRAME[1]); break;
    default: break;
    }
#endif
#ifdef IT32_FILM_UPGRADE_TRACE
    if (TRACE_NATIVE_FRAME[0] == 0xC4U) {
        const uint8_t phase = TRACE_NATIVE_BOOT_PHASE;
        ++TRACE_UPGRADE.c4_valid_count;
#ifdef IT32_CLEAN_PROFILE
        /* C4 can be the first brand identification. Require the actual
         * checksum-verified Nikon payload in phase one, before the sender. */
        TRACE_UPGRADE.c4_stage1_count += phase == 1U && TRACE_NATIVE_FRAME[1] == 2U;
#else
        TRACE_UPGRADE.c4_stage1_count += phase == 1U;
#endif
        TRACE_UPGRADE.last_c4_ms = TRACE_MILLIS;
        TRACE_UPGRADE.last_c4_phase = phase;
        TRACE_UPGRADE.last_c4_payload = TRACE_NATIVE_FRAME[1];
        TRACE_UPGRADE.last_c4_brand_before = TRACE_NATIVE_BRAND;
    }
#endif
#ifdef IT32_FILM_TRACE_MAIN
    if (TRACE_NATIVE_FRAME[0] == 0xBBU) {
        TRACE_MAGNET.last_valid_bb_wire = TRACE_NATIVE_FRAME[1];
    }
#endif
    if (TRACE_NATIVE_FRAME[0] != TRACE_OPCODE) {
        return;
    }
#if defined(IT32_FILM_ISOLATE_E8) && !defined(IT32_CLEAN_PHOTO)
    /* The tag is not a version. Old snapshot pages use the same D0..D4
     * tags as current ones. Do not publish them during an upgrade.
     * Photo only handles E1, whose commit checks the peer itself. */
    if (!trace_contact_peer()) {
        ++TRACE_LINK.discarded;
        return;
    }
#endif
#ifdef IT32_FILM_CONTACT_TEST
    if (TRACE_NATIVE_FRAME[1] == TRACE_CONTACT_TAG) {
        trace_contact_commit();
        return;
    }
#endif
#ifndef IT32_CLEAN_PHOTO
    const uint32_t page = (uint32_t)TRACE_NATIVE_FRAME[1] - TRACE_TAG_BASE;
    const uint8_t generation = TRACE_NATIVE_FRAME[2];
    if (page >= TRACE_PAGE_COUNT) {
        ++TRACE_LINK.discarded;
        return;
    }
    if (page == 0U) {
        TRACE_LINK.pending_generation = generation;
        TRACE_LINK.pending_mask = 0U;
    } else if (generation != TRACE_LINK.pending_generation ||
               TRACE_LINK.pending_mask != (1U << page) - 1U) {
        ++TRACE_LINK.discarded;
        return;
    }
    const uint32_t length = trace_page_size(page);
    uint32_t wire_length = length;
#ifdef TRACE_D4_SIZE
    const uint32_t extension = trace_extension_size(page);
#ifdef IT32_FILM_D4_EXTENSION
    /* AA/01 is the extra stop-timing record. A9 belonged to the bias test. */
    if (extension && TRACE_NATIVE_FRAME[3U + length] == 0xAAU && TRACE_NATIVE_FRAME[4U + length] == 1U) {
#else
    if (extension != 0U && TRACE_NATIVE_FRAME[3U + length] == TRACE_Q_PROBE_TAG) {
#endif
        wire_length += extension;
    }
#endif
    for (uint32_t i = wire_length; i < TRACE_PAGE_DATA; ++i) {
        if (TRACE_NATIVE_FRAME[3U + i] != 0U) {
            ++TRACE_LINK.discarded;
            return;
        }
    }
    volatile uint8_t *staged = trace_data_bank(TRACE_LINK.front ^ 1U);
    for (uint32_t i = 0; i < length; ++i) {
        staged[page * TRACE_PAGE_DATA + i] = TRACE_NATIVE_FRAME[3U + i];
    }
#ifdef TRACE_D4_SIZE
    for (uint32_t i = 0; i < extension; ++i) {
        TRACE_D4_BUFFERS[TRACE_LINK.front ^ 1U][i] =
            wire_length > length ? TRACE_NATIVE_FRAME[3U + length + i] : 0U;
    }
#endif
    ++TRACE_LINK.received;
    TRACE_LINK.pending_mask |= (uint8_t)(1U << page);
    if (TRACE_LINK.pending_mask == TRACE_FULL_MASK) {
        TRACE_LINK.published_generation = generation;
        TRACE_LINK.published_cycles = TRACE_CYCLES;
        TRACE_LINK.published_irq_count = TRACE_SYNC.irq_count;
        TRACE_LINK.front ^= 1U;
        TRACE_LINK.has_snapshot = 1U;
    }
#endif
}

#ifdef IT32_FILM_BOOT_RX_FAST

/* The short reply has gone out and the native receiver is back in RX. A zero
 * reply denotes the native phase-zero C4 path, which transmits no byte. */
void it32_film_trace_after_reply(uint32_t reply)
{
    it32_film_trace_upgrade_ack(reply);
    it32_film_trace_commit();
}
#endif

#ifdef IT32_FILM_DOCK_SCREEN
#if defined(IT32_FILM_X5_RUNTIME) || !defined(IT32_FILM_CONTACT_TEST)
#error "Dock diagnostics use the inactive X5 runtime slot D188..D19B"
#endif
/* Last native D1 payload halfword, then the actual mode and inhibit inputs at
 * the last PB15 IRQ. Neither the flash policy nor the reply payload is altered. */
#define DOCK_SYNC_INPUTS ((volatile uint8_t *)0x2001D18CU)
static __attribute__((noinline)) void dock_inputs(volatile uint8_t *out, bool pb15_high)
{
    out[0] = TRACE_MMIO8(0x2001D180U);
    out[1] = TRACE_MMIO8(0x20000AF9U);
    out[2] = TRACE_MMIO8(0x20000828U);
    out[3] = TRACE_NATIVE_BRAND;
    out[4] = TRACE_COMPANION;
    out[5] = TRACE_MMIO8(0x2001D183U);
    out[6] = TRACE_MMIO8(0x20000B44U);
    out[7] = TRACE_MMIO8(0x20000B70U);
    out[8] = TRACE_MMIO8(0x20000B77U);
    out[9] = TRACE_MMIO8(0x20000B1CU);
    out[10] = TRACE_MMIO8(0x20000AE3U);
    out[11] = TRACE_MMIO8(0x20000ACAU);
    out[12] = TRACE_MMIO8(0x2001D188U);
    out[13] = TRACE_MMIO8(0x2001D189U);
    out[14] = pb15_high;
    out[15] = TRACE_MMIO8(0x2000095DU);
}
#endif

#ifndef IT32_CLEAN_PHOTO
void it32_film_trace_sync_irq(void)
{
    if ((TRACE_NATIVE_PENDING & TRACE_PB15_MASK) == 0U) {
        return;
    }
    const bool high = trace_pb15_high();
    ++TRACE_SYNC.irq_count;
    TRACE_SYNC.irq_low_count += !high;
    TRACE_SYNC.irq_cycles = TRACE_CYCLES;
    TRACE_LINK.last_irq_level = high;
#ifdef IT32_FILM_DOCK_SCREEN
    dock_inputs(DOCK_SYNC_INPUTS, high);
#endif
    if (TRACE_LINK.release_flags & TRACE_RELEASE_WATCH) {
        TRACE_LINK.release_flags = TRACE_RELEASE_WATCH_LOST;
    }
}

/* Called after PA0 goes low. Causes 1–4 are PB15 release, timer, wireless
 * STOP, and the optional reference limit. Later task samples are coarse. */
void it32_film_trace_gate_end(uint32_t cause)
{
    if (cause < 1U || cause > 4U) {
        return;
    }
    const uint32_t now = TRACE_CYCLES;
    ++TRACE_SYNC.gate_count;
    TRACE_SYNC.gate_cycles = now;
    TRACE_SYNC.gate_clock = TRACE_CORE_CLOCK;
    TRACE_LINK.last_gate_cause = (uint8_t)cause;
    TRACE_LINK.release_delay_cycles = 0U;
#ifdef IT32_FILM_WIRELESS_FTTL
    if (TRACE_WIRELESS_GATE) {
        TRACE_LINK.release_flags = 0U;
        return;
    }
#endif
    if (cause == 1U) {
        ++TRACE_SYNC.release_count;
        TRACE_SYNC.release_cycles = now;
        TRACE_LINK.release_flags = TRACE_RELEASE_DURING_GATE;
    } else if (trace_pb15_high()) {
        TRACE_LINK.release_flags = TRACE_RELEASE_HIGH_AT_LIMIT;
    } else {
        TRACE_LINK.release_flags = TRACE_RELEASE_WATCH;
    }
}
#endif

void it32_film_trace_tick(void)
{
    const uint32_t masked = trace_lock();
    trace_expire_receiver();
#ifndef IT32_CLEAN_PHOTO
    if (TRACE_LINK.release_flags & TRACE_RELEASE_WATCH) {
        const uint32_t clock = TRACE_SYNC.gate_clock;
        const uint32_t now = TRACE_CYCLES;
        const uint32_t elapsed = now - TRACE_SYNC.gate_cycles;
        if (clock == 0U || TRACE_CORE_CLOCK != clock || elapsed > clock / 10U) {
            TRACE_LINK.release_flags = TRACE_RELEASE_WATCH_LOST;
        } else if (trace_pb15_high()) {
            ++TRACE_SYNC.release_count;
            TRACE_SYNC.release_cycles = now;
            TRACE_LINK.release_delay_cycles = elapsed;
            TRACE_LINK.release_flags = TRACE_RELEASE_AFTER_LIMIT;
        }
    }
#endif
    trace_unlock(masked);
}

uint32_t it32_film_trace_read(uint8_t *out, uint16_t selector)
{
#ifdef IT32_CLEAN_PROFILE
#if IT32_CLEAN_PROFILE
    if (selector == 0x116U) {
        /* One coherent page. The timing record is independent of re-dock
         * and remains associated with the original RX shot sequence. */
        const uint32_t lock = trace_lock();
        const uint32_t h[] = {0x34475852U, METER.shots_total, RX_PLANS.rx_sequence,
                              RX_PLANS.rx_hz, RX_PLANS.rx_cause, METER.next};
        trace_copy(out, h, sizeof(h));
        copy_bytes(out + 24U, (const volatile void *)0x2001D1F8U, 24U);
        copy_bytes(out + 48U, RX_PLANS.rx_plan, 16U);
        trace_unlock(lock);
        return 64U;
    }
#endif
    /* Small atomic status for both builds. Read existing state only.
     * A cached revision alone cannot verify that the dock is still present.
     * The host requires advances of BOTH D0 and E1 in the same session. */
    if (selector == 0x115U) {
        const uint32_t lock = trace_lock();
        const uint8_t state[16] = {
            'C','1','5','S', 1U, TRACE_MMIO8(0x20000AF9U), TRACE_MMIO8(0x20000828U),
            TRACE_MMIO8(0x2001D180U), TRACE_NATIVE_BRAND, TRACE_COMPANION,
            TRACE_MMIO8(0x2001D183U), TRACE_MAGNET.last_valid_bb_wire,
            TRACE_MMIO8(0x20000B44U),
            (TRACE_MMIO8(0x20000B70U)!=0U) | ((TRACE_MMIO8(0x20000B77U)!=0U)<<1) |
            ((TRACE_MMIO8(0x20000B1CU)!=0U)<<2) | ((TRACE_MMIO8(0x20000AE3U)!=0U)<<3) |
            ((TRACE_MMIO8(0x20000ACAU)!=0U)<<4),
            TRACE_MMIO8(0x2001D181U), TRACE_NATIVE_BOOT_PHASE
        };
        const uint32_t frames[2] = {TRACE_MAGNET.counts.d0, TRACE_MMIO32(IT32_FILM_CONTACT_BASE)};
        trace_unlock(lock);
        trace_copy(out, state, sizeof(state));
        trace_copy(out + sizeof(state), frames, sizeof(frames));
        return sizeof(state)+sizeof(frames);
    }
#endif
#ifdef IT32_FILM_ISOLATE_E8
    if (selector == 0x114U) {
#ifdef IT32_CLEAN_PROFILE
        const uint8_t tag[8] = {'F','1','1','8',4U,IT32_FILM_CONTACT_TEST,IT32_CLEAN_PROFILE,0U};
#else
        /* Identify the guarded body separately from the unchanged shoe. */
        const uint8_t tag[8] = {'G','R','D','2',1U,IT32_FILM_CONTACT_TEST,0U,0U};
#endif
        trace_copy(out, tag, sizeof(tag));
        return sizeof(tag);
    }
#endif
    const uint32_t masked = trace_lock();
    uint32_t size = 0U;
#ifndef IT32_CLEAN_PHOTO
    if (selector == 0x100U) {
        const trace_usb_header header = {
            0x58445449U, 1U, TRACE_LINK.has_snapshot ? TRACE_FULL_MASK : 0U,
            TRACE_LINK.received, TRACE_LINK.discarded, TRACE_SYNC.irq_count,
            TRACE_SYNC.irq_low_count, TRACE_SYNC.irq_cycles, TRACE_SYNC.gate_count,
            TRACE_SYNC.gate_cycles, TRACE_SYNC.release_count, TRACE_SYNC.release_cycles,
            TRACE_LINK.release_delay_cycles, TRACE_LINK.last_gate_cause,
            TRACE_LINK.last_irq_level, trace_pb15_high(),
#ifdef IT32_FILM_UPGRADE_TRACE
            TRACE_LINK.release_flags | 0xE0U,
#elif defined(IT32_FILM_TRACE_MAIN)
#ifdef IT32_FILM_X5_BOOT
            TRACE_LINK.release_flags | 0xC0U,
#else
            TRACE_LINK.release_flags | 0x80U,
#endif
#else
            TRACE_LINK.release_flags,
#endif
            TRACE_SYNC.gate_clock != 0U ? TRACE_SYNC.gate_clock : TRACE_CORE_CLOCK,
        };
        size = sizeof(header);
        trace_copy(out, &header, size);
    } else if (selector >= 0x101U && selector <= 0x105U && TRACE_LINK.has_snapshot) {
        const uint32_t page = (uint32_t)selector - 0x101U;
        trace_usb_page record;
        record.generation = TRACE_LINK.published_generation;
        record.receipt_cycles = TRACE_LINK.published_cycles;
        record.body_irq_at_receipt = TRACE_LINK.published_irq_count;
        record.wire[0] = (uint8_t)(TRACE_TAG_BASE + page);
        record.wire[1] = TRACE_LINK.published_generation;
        const volatile uint8_t *source = trace_data_bank(TRACE_LINK.front) + page * TRACE_PAGE_DATA;
        const uint32_t length = trace_page_size(page);
        for (uint32_t i = 0U; i < sizeof(record.wire) - 2U; ++i) {
            record.wire[2U + i] = i < length ? source[i] : 0U;
        }
#ifdef TRACE_D4_SIZE
        for (uint32_t i = 0U; i < trace_extension_size(page); ++i) {
            record.wire[2U + length + i] = TRACE_D4_BUFFERS[TRACE_LINK.front][i];
        }
#endif
        size = sizeof(record);
        trace_copy(out, &record, size);
#ifdef IT32_FILM_TRACE_MAIN
    } else if (selector == 0x106U) {
        const trace_usb_magnet record = {
            0x584D5449U, 1U, sizeof(trace_usb_magnet), TRACE_MAGNET.counts,
            TRACE_MAGNET.last_idle_opcode, TRACE_MAGNET.last_valid_bb_wire,
            TRACE_MMIO8(0x20000A21U), TRACE_NATIVE_BRAND, TRACE_COMPANION,
            TRACE_NATIVE_RX_INDEX, TRACE_NATIVE_RX_BUSY, TRACE_MAGNET.last_e8_block,
        };
        size = sizeof(record);
        trace_copy(out, &record, size);
#endif
#ifdef IT32_FILM_UPGRADE_TRACE
    } else
#endif
#endif
#ifdef IT32_FILM_UPGRADE_TRACE
    if (selector == 0x108U) {
        const trace_usb_upgrade record = {0x48533558U, 1U, sizeof(trace_usb_upgrade), TRACE_UPGRADE};
        size = sizeof(record);
        trace_copy(out, &record, size);
#endif
#ifdef IT32_FILM_DOCK_TRACE
    } else if (selector == 0x109U) {
        size = trace_dock_read(out);
#endif
#ifdef IT32_FILM_BOOT_RX_FAST
    } else if (selector == 0x10AU) {
        const trace_usb_boot_rx record = {
            0x46523558U, 1U, sizeof(trace_usb_boot_rx),
            TRACE_FAST_BB_BUSY, TRACE_FAST_BB_BAD_SUM,
        };
        size = sizeof(record);
        trace_copy(out, &record, size);
#endif
#if   defined(IT32_FILM_BODY_RESUME)
    } else if (selector == 0x10DU) {
        size = trace_wake_read(out, selector);
#endif
#ifdef IT32_FILM_CONTACT_TEST
    } else if (selector == 0x10EU) {
        size = trace_contact_read(out);
#endif
    }
    trace_unlock(masked);
    return size;
}
