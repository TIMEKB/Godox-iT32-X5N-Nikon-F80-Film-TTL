/* Read-only ADC/DMA observer for the exact square iT32 V1.18 application. */
#include "it32_film_meter.h"

#include <stdbool.h>

#define REG8(addr) (*(volatile uint8_t *)(addr))
#define REG16(addr) (*(volatile uint16_t *)(addr))
#define REG32(addr) (*(volatile uint32_t *)(addr))

#define TRACE_CONTROL REG32(0xE000EDFCU)
#define DWT_CONTROL REG32(0xE0001000U)
#define DWT_CYCLES REG32(0xE0001004U)
#define DWT_TRACE_ENABLE (1U << 24)
#define DWT_NO_CYCLE_COUNTER (1U << 25)

#define STOCK_CLOCK_MODE REG8(0x200000BBU)
#define STOCK_CLOCK_HZ REG32(0x20000BD8U)
#define STOCK_CAP_FILTERED REG16(0x20000B42U)
#define STOCK_CAP_READY REG8(0x20000B44U)
#define STOCK_BOOST_OUTPUT REG32(0x40020814U)
#define FILM_PREFERENCE REG8(0x2001D180U)

/* Factory DMA2 Stream 0 receives 24 words. Rank 3 of each six-channel
 * sequence is PA4. The stream is restarted by the original application. */
#define DMA_REMAINING REG32(0x40026414U)
#define DMA_DESTINATION REG32(0x4002641CU)
#define ADC_BUFFER 0x200014CCU
#define ADC_WORDS 24U
#define CAP_CHANNEL_INDEX 2U
#define SEQUENCE_WORDS 6U
#ifdef IT32_CLEAN_PHOTO
#define SHOT_COUNT 1U
#else
#define SHOT_COUNT 8U
#endif
#define UNAVAILABLE_ADC UINT16_MAX
#define UNAVAILABLE_NDTR UINT8_MAX
#define UNAVAILABLE_CYCLES UINT32_MAX

typedef struct {
    uint32_t epoch;
    uint8_t remaining;
    uint8_t conversions;
} adc_position;

typedef struct {
    it32_meter_shot pending;
    it32_meter_shot history[SHOT_COUNT];
    adc_position post_cursor;
    uint32_t adc_epoch;
    uint32_t shots_total;
    uint32_t pulse_start;
    uint32_t pulse_end;
    uint32_t cached_cap_cycles;
    uint32_t cached_epoch;
    uint16_t cached_cap;
    uint8_t cached_remaining;
    uint8_t history_count;
    uint8_t next;
    uint8_t current;
    uint8_t cached_conversion;
    bool cached_valid;
    bool armed;
    bool observing;
} meter_state;

#if defined(IT32_CLEAN_PROFILE) && IT32_CLEAN_PROFILE
/* Exactly the gap after FSQ2 and before the resume counters. No change
 * to the stock heap, meter history, X5 boot trace or D4 pages. */
typedef struct {
    uint16_t rx_plan[SHOT_COUNT];
    uint32_t rx_sequence;
    uint32_t rx_hz;
    uint32_t rx_cause;
} clean_rx_history;
#define RX_PLANS (*(volatile clean_rx_history *)0x2001D1A4U)
_Static_assert(0x2001D1A4U + sizeof(clean_rx_history) == IT32_FILM_BODY_RESUME,
               "RX plans overlap standby counters");
#endif

#define METER (*(volatile meter_state *)0x2001FC00U)

_Static_assert(sizeof(meter_state) <= 432U, "meter state overlaps the Q probe buffers");
_Static_assert(sizeof(it32_meter_header) == 32U, "bad USB metadata layout");
_Static_assert(sizeof(it32_meter_shot) == 40U, "bad USB shot layout");

static uint32_t irq_lock(void)
{
    uint32_t mask;
    __asm volatile ("mrs %0, primask\n cpsid i" : "=r"(mask) :: "memory");
    return mask;
}

static void irq_restore(uint32_t mask)
{
    __asm volatile ("msr primask, %0" :: "r"(mask) : "memory");
}

static uint32_t clock_hz(void)
{
    const uint32_t clock = STOCK_CLOCK_HZ;
    if (clock >= 16000000U && clock <= 200000000U) {
        return clock;
    }
    /* During startup use the matching factory flash SysTick multiplier. */
    return STOCK_CLOCK_MODE == 1U ? 56000000U : 168000000U;
}

static bool cycle_counter_enabled(void)
{
    return (TRACE_CONTROL & DWT_TRACE_ENABLE) &&
           (DWT_CONTROL & (DWT_NO_CYCLE_COUNTER | 1U)) == 1U;
}

static adc_position adc_cursor(void)
{
    adc_position point = { METER.adc_epoch, UNAVAILABLE_NDTR, 0 };
    uint32_t remaining = DMA_REMAINING;

    if (DMA_DESTINATION != ADC_BUFFER || remaining > ADC_WORDS) {
        return point;
    }

    point.remaining = (uint8_t)remaining;
    uint32_t completed = ADC_WORDS - remaining;
    if (completed > CAP_CHANNEL_INDEX) {
        point.conversions = (uint8_t)(1U + (completed - 1U - CAP_CHANNEL_INDEX) /
                                      SEQUENCE_WORDS);
    }
    return point;
}

static uint16_t cap_sample(uint8_t conversion)
{
    const volatile uint32_t *raw = (const volatile uint32_t *)ADC_BUFFER;
    uint32_t value = raw[(conversion - 1U) * SEQUENCE_WORDS + CAP_CHANNEL_INDEX];
    return value <= 4095U ? (uint16_t)value : UNAVAILABLE_ADC;
}

static bool boost_active(void)
{
    return (STOCK_BOOST_OUTPUT & (1U << 3U)) != 0U;
}

/* Operate on byte representations to keep the embedded linker independent of libc. */
static void copy_bytes(volatile void *destination, const volatile void *source, uint32_t length)
{
    volatile uint8_t *write = destination;
    const volatile uint8_t *read = source;
    for (uint32_t index = 0; index < length; ++index) {
        write[index] = read[index];
    }
}


static void finish_observation(void)
{
    if (METER.observing) {
        METER.history[METER.current].flags |= IT32_METER_COMPLETE;
        METER.observing = false;
    }
}

void it32_film_meter_adc_batch_begin(void)
{
    /* The factory reloaded NDTR after a successful stream start. */
    ++METER.adc_epoch;
}

void it32_film_meter_start(uint32_t path)
{
    finish_observation();
    const adc_position point = adc_cursor();
    const bool timed = cycle_counter_enabled();
    const uint32_t tick = timed ? DWT_CYCLES : 0U;
    const uint32_t clock = clock_hz();
    uint16_t adc = UNAVAILABLE_ADC;
    uint8_t remaining = UNAVAILABLE_NDTR;

    if (point.conversions &&
        (!METER.cached_valid || point.epoch != METER.cached_epoch ||
         point.conversions != METER.cached_conversion)) {
        adc = cap_sample(point.conversions);
        remaining = point.remaining;
    } else if (timed && METER.cached_valid &&
               (uint32_t)(tick - METER.cached_cap_cycles) <= clock / 10U) {
        adc = METER.cached_cap;
        remaining = METER.cached_remaining;
    }

    METER.pending.before_adc = adc;
    METER.pending.before_ndtr = adc == UNAVAILABLE_ADC ? UNAVAILABLE_NDTR : remaining;
    METER.pending.before_filtered = STOCK_CAP_FILTERED;
    METER.pending.clock_hz = clock;
    METER.pending.path = (uint8_t)path;
    METER.pending.flags = (adc != UNAVAILABLE_ADC ? IT32_METER_PRE_VALID : 0U) |
                          (timed ? IT32_METER_TIMING_VALID : 0U);
    METER.pulse_start = timed ? DWT_CYCLES : 0U;
    METER.armed = true;
}

void it32_film_meter_cancel(void)
{
    METER.armed = false;
}

#ifdef IT32_FILM_POWER_STATE
/* Two naturally aligned words below the relocated heap, zeroed at boot.
 * Store only measured inputs here, after PA0 has gone low. The normal LVGL
 * foreground handles the table search and text, never the exposure IRQ.
 * Units are 0.1 us. The ADC is the filtered value used by native manual M.
 * A missing or invalid measurement replaces the old caption with dashes. */
#define POWER_LAST REG32(IT32_FILM_POWER_STATE)
#define POWER_DOCK REG32(IT32_FILM_POWER_STATE + 4U)
#define POWER_LAST_CAUSE IT32_METER_REFERENCE_LIMIT
static void record_power(const volatile it32_meter_shot *shot)
{
    if (shot->path != IT32_METER_FILM_TTL) return;
    const uint32_t hz = shot->clock_hz;
    const uint32_t ticks = shot->width_cycles;
    const uint32_t adc = shot->before_filtered;
    const uint32_t cause = shot->cause;
    uint32_t packed = UINT32_MAX;
    /* 5 ms of record space includes call overhead above the 4272 us
     * maximum. This only validates telemetry after PA0 is already low. */
    const uint32_t record_max = hz / 200U;
    if ((shot->flags & IT32_METER_TIMING_VALID) && ticks && ticks <= record_max &&
        (hz == 168000000U || hz == 56000000U) && adc && adc <= 1023U &&
        cause >= IT32_METER_SYNC_RELEASED && cause <= POWER_LAST_CAUSE) {
        const uint32_t scale = hz / 1000000U;
        packed = (cause << 28) | (adc << 16) | ((ticks * 10U + scale / 2U) / scale);
    }
    POWER_LAST = packed;
    if (cause == IT32_METER_SYNC_RELEASED) POWER_DOCK = packed;
    /* Only wired D/L update the anchor. Wireless STOP, local power
     * cutoff and radio safety timeout never replace the mounted value. */
    if (REG8(0x2001D181U) == 1U &&
        (cause == IT32_METER_SYNC_RELEASED || cause == IT32_METER_FILM_TIMER)) {
        REG32(IT32_CLEAN_LOCKED_POWER) = packed;
        /* Clear only trim and temporary presentation state, even when a
         * repeat measurement is numerically identical to its predecessor. */
        REG32(IT32_CLEAN_LOCKED_POWER + 4U) = 0U;
    } else if (REG8(0x2001D181U) == 2U) {
        REG8(IT32_CLEAN_LOCKED_POWER + 6U) = 1U;
    }
    REG8(IT32_FILM_LABEL_CACHE) = 0xFFU;
}
#endif

void it32_film_meter_stop(uint32_t cause)
{
    const uint32_t masked = irq_lock();
    const bool timed = cycle_counter_enabled();
    const uint32_t observed = timed ? DWT_CYCLES : 0U;
    if (!METER.armed) {
        irq_restore(masked);
        return;
    }

    const adc_position point = adc_cursor();
    volatile it32_meter_shot *shot = &METER.pending;
    /* For Clean FTTL the assembly has captured the closing edge before
     * entering either timer or STOP reporting code. The earlier stock
     * paths still take their timestamps here. */
    uint32_t tick = observed;
    if (shot->path == IT32_METER_FILM_TTL && timed)
        tick = METER.pulse_end;
    if (!timed || clock_hz() != shot->clock_hz || tick == METER.pulse_start) {
        shot->flags &= (uint8_t)~IT32_METER_TIMING_VALID;
    }
    shot->sequence = ++METER.shots_total;
    shot->width_cycles = (shot->flags & IT32_METER_TIMING_VALID) ?
                         tick - METER.pulse_start : UNAVAILABLE_CYCLES;
    shot->first_age_cycles = UNAVAILABLE_CYCLES;
    shot->min_age_cycles = UNAVAILABLE_CYCLES;
    shot->first_post_adc = UNAVAILABLE_ADC;
    shot->min_post_adc = UNAVAILABLE_ADC;
    shot->after_filtered = STOCK_CAP_FILTERED;
    shot->cause = (uint8_t)cause;
    shot->post_samples = 0;
    shot->end_ndtr = point.remaining;
    shot->end_epoch = point.epoch;
    METER.post_cursor.epoch = point.epoch;
    METER.post_cursor.remaining = point.remaining;
    METER.post_cursor.conversions = point.conversions;
    METER.pulse_end = tick;
    METER.current = METER.next;
#if defined(IT32_CLEAN_PROFILE) && IT32_CLEAN_PROFILE
    /* 0x2001d1f0..f7 is the RF dedup key. The following six words
     * are transient RX timestamps. Capture after PA0 is already low. */
    uint16_t plan = 0;
    if (shot->path == IT32_METER_FILM_TTL && REG8(0x2001D181U) == 2U) {
        const unsigned limit = REG16(IT32_CLEAN_LOCKED_POWER + 16U);
        if (limit >= 10U && limit <= 42720U) {
            plan = (uint16_t)limit;
            RX_PLANS.rx_sequence = shot->sequence;
            RX_PLANS.rx_hz = (shot->flags & IT32_METER_TIMING_VALID) ? shot->clock_hz : 0U;
            const uint32_t post = RX_PLANS.rx_hz ? observed - tick : 0U;
            /* RXG4: low byte is cause. The rest is software time AFTER
             * the GPIO close, excluded from power and from the next shot. */
            RX_PLANS.rx_cause = cause | ((post < 0xffffffU ? post : 0xffffffU) << 8);
            REG32(0x2001D20CU) = tick;
        }
    }
    RX_PLANS.rx_plan[METER.current] = plan;
#endif
    copy_bytes(&METER.history[METER.current], shot, sizeof(*shot));
    METER.next = (uint8_t)((METER.next + 1U) % SHOT_COUNT);
    if (METER.history_count < SHOT_COUNT) {
        ++METER.history_count;
    }
    METER.observing = (shot->flags & IT32_METER_TIMING_VALID) != 0U;
    if (!METER.observing) {
        METER.history[METER.current].flags |= IT32_METER_COMPLETE;
    }
#ifdef IT32_FILM_POWER_STATE
    record_power(shot);
#endif
    METER.armed = false;
    irq_restore(masked);
}

static void collect_post(adc_position point, uint32_t tick)
{
    if (!METER.observing) {
        return;
    }

    volatile it32_meter_shot *shot = &METER.history[METER.current];
    const uint32_t age = tick - METER.pulse_end;
    const uint32_t window = shot->clock_hz / 500U;
    if (clock_hz() != shot->clock_hz || age >= shot->clock_hz / 20U ||
        (age >= window && (shot->flags & IT32_METER_POST_VALID))) {
        finish_observation();
        return;
    }

    if (boost_active()) {
        shot->flags |= IT32_METER_POST_BOOST;
    }
    uint8_t seen = point.epoch == METER.post_cursor.epoch ? METER.post_cursor.conversions : 0U;
    if (point.conversions <= seen) {
        return;
    }
    while (seen < point.conversions) {
        uint16_t adc = cap_sample(++seen);
        if (adc == UNAVAILABLE_ADC) {
            continue;
        }
        if (!(shot->flags & IT32_METER_POST_VALID)) {
            shot->first_post_adc = adc;
            shot->first_age_cycles = age;
            shot->flags |= IT32_METER_POST_VALID;
        }
        if (adc < shot->min_post_adc) {
            shot->min_post_adc = adc;
            shot->min_age_cycles = age;
            shot->after_filtered = STOCK_CAP_FILTERED;
        }
        if (shot->post_samples != UINT8_MAX) {
            ++shot->post_samples;
        }
    }
    METER.post_cursor.epoch = point.epoch;
    METER.post_cursor.conversions = point.conversions;
    if (age >= window && (shot->flags & IT32_METER_POST_VALID)) {
        shot->flags |= IT32_METER_POST_LATE;
        finish_observation();
    }
}

void it32_film_meter_tick(void)
{
    uint32_t masked = irq_lock();
    if (!cycle_counter_enabled() && !(DWT_CONTROL & DWT_NO_CYCLE_COUNTER)) {
        TRACE_CONTROL |= DWT_TRACE_ENABLE;
        DWT_CONTROL |= 1U;
    }
    if (cycle_counter_enabled()) {
        const uint32_t tick = DWT_CYCLES;
        const adc_position point = adc_cursor();
        if (point.conversions &&
            (!METER.cached_valid || point.epoch != METER.cached_epoch ||
             point.conversions != METER.cached_conversion)) {
            uint16_t sample = cap_sample(point.conversions);
            if (sample != UNAVAILABLE_ADC) {
                METER.cached_cap = sample;
                METER.cached_remaining = point.remaining;
                METER.cached_cap_cycles = tick;
                METER.cached_epoch = point.epoch;
                METER.cached_conversion = point.conversions;
                METER.cached_valid = true;
            }
        }
        collect_post(point, tick);
    }
    irq_restore(masked);
}

uint32_t it32_film_meter_read(uint8_t *out, uint16_t selector)
{
    uint32_t masked = irq_lock();
    if (selector == 0U) {
        it32_meter_header header;
        const adc_position point = adc_cursor();
        const bool timed = cycle_counter_enabled();

        header.magic = 0x4D465449U;
        header.abi = 1U;
        header.shot_size = sizeof(it32_meter_shot);
        header.shots_total = METER.shots_total;
        header.cap_filtered = STOCK_CAP_FILTERED;
        header.cap_adc = point.conversions ? cap_sample(point.conversions) : UNAVAILABLE_ADC;
        header.ready = STOCK_CAP_READY != 0U;
        header.boost = boost_active();
        header.film = FILM_PREFERENCE != 0U;
        header.shot_count = METER.history_count;
        header.adc_epoch = point.epoch;
        header.clock_hz = clock_hz();
        header.live_flags = (header.cap_adc != UNAVAILABLE_ADC ? 1U : 0U) |
                            (timed ? 2U : 0U);
        copy_bytes(out, &header, sizeof(header));
        irq_restore(masked);
        return sizeof(header);
    }
    if (selector <= METER.history_count) {
        const uint32_t slot = (METER.next + SHOT_COUNT - selector) % SHOT_COUNT;
        copy_bytes(out, &METER.history[slot], sizeof(it32_meter_shot));
        irq_restore(masked);
        return sizeof(it32_meter_shot);
    }
    irq_restore(masked);
    return 0;
}
