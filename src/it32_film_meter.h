#ifndef IT32_FILM_METER_H
#define IT32_FILM_METER_H

#include <stdint.h>

enum {
    IT32_METER_STOCK_TTL = 0,
    IT32_METER_FILM_TTL = 1,
    IT32_METER_STOCK_SINGLE = 2,
};

enum {
    IT32_METER_STOCK_TIMER = 0,
    IT32_METER_SYNC_RELEASED = 1,
    IT32_METER_FILM_TIMER = 2,
    IT32_METER_WIRELESS_STOP = 3,
    IT32_METER_REFERENCE_LIMIT = 4,
};

enum {
    IT32_METER_PRE_VALID = 1U << 0,
    IT32_METER_POST_VALID = 1U << 1,
    IT32_METER_COMPLETE = 1U << 2,
    IT32_METER_TIMING_VALID = 1U << 3,
    IT32_METER_POST_LATE = 1U << 4,
    IT32_METER_POST_BOOST = 1U << 5,
};

typedef struct {
    uint32_t magic;
    uint16_t abi;
    uint16_t shot_size;
    uint32_t shots_total;
    uint16_t cap_filtered;
    uint16_t cap_adc;
    uint8_t ready;
    uint8_t boost;
    uint8_t film;
    uint8_t shot_count;
    uint32_t adc_epoch;
    uint32_t clock_hz;
    uint32_t live_flags;
} it32_meter_header;

typedef struct {
    uint32_t sequence;
    uint32_t width_cycles;
    uint32_t first_age_cycles;
    uint32_t min_age_cycles;
    uint32_t clock_hz;
    uint16_t before_adc;
    uint16_t first_post_adc;
    uint16_t min_post_adc;
    uint16_t before_filtered;
    uint16_t after_filtered;
    uint8_t path;
    uint8_t cause;
    uint8_t post_samples;
    uint8_t flags;
    uint8_t before_ndtr;
    uint8_t end_ndtr;
    uint32_t end_epoch;
} it32_meter_shot;

void it32_film_meter_adc_batch_begin(void);
void it32_film_meter_tick(void);
void it32_film_meter_start(uint32_t path);
void it32_film_meter_cancel(void);
void it32_film_meter_stop(uint32_t cause);

/* Selector zero is the live header. Selectors 1..shot_count count backward
 * from the newest shot. out must have room for an it32_meter_shot. */
uint32_t it32_film_meter_read(uint8_t *out, uint16_t selector);


#endif
