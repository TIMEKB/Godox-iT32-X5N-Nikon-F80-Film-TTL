/* Square iT32 V1.18, FTTL F1.0. Last mounted FTTL exposure, read-only
 * on the radio side. No extra flash writes and no new firing paths. */
#include <stdint.h>
#include <stddef.h>
#define B(a) (*(volatile uint8_t *)(uintptr_t)(a))
#define H(a) (*(volatile uint16_t *)(uintptr_t)(a))
#define W(a) (*(volatile uint32_t *)(uintptr_t)(a))
#define COUNT(x) (sizeof(x) / sizeof((x)[0]))
#define STOCK(addr, ret, ...) ((ret (*)(__VA_ARGS__))(uintptr_t)(addr))
#define FILM B(0x2001d180)
#define BUSY B(0x2001d181)
#define PEER B(0x2001d182)
#define REV B(0x2001d183)
#define WIFI B(0x20000828)
#define BRAND B(0x200000bc)
#define MODE B(0x20000af9)
#define DIRTY B(0x20000820)
#define INVALIDATE B(0x2000095d)
#define CLK W(0x20001104)
#define LCD B(0x2000009d)
#define CONTACT 0x2001d1d0U
#define POWER_LAST W(0x2001d210)
#define PREVIOUS_DOCK_RELEASE W(0x2001d214)
#define S ((volatile struct state *)0x2001d218U)
#define CHECK_PROFILE 2U
#define MV_RAW H(0x20000b42)
#define QUICK_MODE W(0x20001910)
#define FONT 0x0806ac48U
#define D5_HINT 0xe3U
#define FULL_STEP 21U
#define FIRST_READY 448U
#define MAX_FULL_US 4272U
#define MAX_RECORDED_TENTHS 50000U
#define MERIT_IDLE_MS 5000U
#define MERIT_GUARD 10U
#define MANUAL_TABLE 0x080628c0U
typedef uint32_t obj;
struct state {
    uint32_t dock; /* set after PA0 low by record_power, never by RX */
    int8_t trim;   /* private RX thirds, reset only on a new dock shot */
    uint8_t merit_live, rx_seen, merit_steps;
    uint32_t arm_count;
    uint32_t arm_dock;
    uint16_t arm_tenths, arm_adc;
    uint32_t last_count, rf_tick, wake_tick;
    uint16_t wake_local, wake_rf, wake_lit, rf_rejected;
    uint8_t last_event, local_live, rf_event, rf_valid;
    uint8_t pending, request, last_view, last_role;
    uint32_t warning_tile;
    uint32_t hit_at, merit;
    obj owner, label[6];
    uint8_t ui_code, showing, distance_hidden;
    int8_t arm_trim;
    uint8_t dismiss; /* latched by the stock key, touch and PB15 handlers */
    uint8_t led_session; /* former alignment byte, iT32R Film LED2 foreground only */
    uint16_t full_us; /* frozen RX ceiling for the two timer paths */
};
_Static_assert(offsetof(struct state, dock) == 0 && offsetof(struct state, trim) == 4 &&
                   offsetof(struct state, rx_seen) == 6 && offsetof(struct state, merit_steps) == 7 &&
                   offsetof(struct state, arm_tenths) == 16 && offsetof(struct state, dismiss) == 92 &&
                   offsetof(struct state, led_session) == 93 && offsetof(struct state, wake_tick) == 28 &&
                   offsetof(struct state, full_us) == 94 && sizeof(struct state) == 96,
               "locked power RAM");
static unsigned lock(void)
{
    uint32_t o;
    __asm__ volatile("mrs %0,primask\ncpsid i" : "=r"(o)::"memory");
    return o;
}
static void release(unsigned o)
{
    __asm__ volatile("msr primask,%0" ::"r"(o) : "memory");
}
static int paired(void)
{
    unsigned role = WIFI, brand = BRAND;
    return PEER == 1 && REV == PEER_N &&
           ((role == 4 && (brand == 0 || brand == 2)) || (role == 0 && brand == 2));
}
static int enabled(void)
{
    return FILM == 1 && !(MODE & 0x13U) && paired();
}
static int measured(uint32_t w)
{
    unsigned t = w & 65535U, v = (w >> 16) & 4095U;
    return t && t <= MAX_RECORDED_TENTHS && v && v <= 1023U && (w >> 28) >= 1 && (w >> 28) <= 4;
}
static int mounted(uint32_t w)
{
    return measured(w) && (w >> 28) <= 2;
}
static unsigned limited(unsigned v)
{
    return v < 495U ? v : 495U;
}
/* Native normal M steps (1/128 through 1/1, index 80). Both verified
 * banks have the same values. v is nonzero and has already been limited. */
static unsigned manual_us(unsigned i, unsigned v)
{
    unsigned j = 10U + (10U * i + 1U) / 3U;
    unsigned us = H(MANUAL_TABLE + 2U * j) * 245025U / (v * v);
    return us < 5500U ? us : 5500U;
}
/* Match the stock 1/1 budget across the ready range. Keep a finite
 * upper bound even when previewing a stale or invalid ADC value. No
 * setting changes the stock ready, inhibit or thermal decisions. */
static unsigned full_us(unsigned adc)
{
    unsigned v = adc >= FIRST_READY && adc <= 1023U ? limited(adc) : 495U;
    unsigned us = manual_us(FULL_STEP, v);
    return us <= MAX_FULL_US ? us : MAX_FULL_US;
}
unsigned dock_width(void)
{
    return full_us(MV_RAW);
}
static int closest(uint32_t w)
{
    unsigned v = limited((w >> 16) & 4095U), t = w & 65535U;
    if (t < 10U * manual_us(0, v))
        return -1;
    unsigned lo = 0, hi = FULL_STEP;
    while (lo < hi) {
        unsigned mid = (lo + hi) >> 1;
        if (t > 5U * (manual_us(mid, v) + manual_us(mid + 1U, v)))
            lo = mid + 1U;
        else
            hi = mid;
    }
    return (int)lo;
}
/* A zero detent retains the recorded tenths of a microsecond. Keep the
 * stock V^2 scaling and the native whole-us M levels for nonzero trims.
 * Split the product so t = 50000 with v = 495 cannot overflow 32 bits. */
static unsigned cap_tenths(uint32_t w, unsigned now, int trim)
{
    unsigned ceiling = full_us(now);
    if (!mounted(w))
        return ceiling * 10U;
    unsigned t = w & 65535U, v = limited((w >> 16) & 4095U);
    unsigned n = (now && now <= 1023U) ? limited(now) : v;
    if (trim && trim >= -9 && trim <= 9) {
        int target = closest(w) + trim;
        if (target >= 0 && target <= (int)FULL_STEP) {
            unsigned d = manual_us((unsigned)target, n);
            return (d < ceiling ? d : ceiling) * 10U;
        }
    }
    unsigned vv = v * v, nn = n * n, whole = (t / 10U) * vv;
    if (whole >= ceiling * nn)
        return 10U * ceiling;
    unsigned d = 10U * (whole / nn) +
                 (10U * (whole % nn) + (t % 10U) * vv + nn / 2U) / nn;
    return d >= ceiling * 10U ? ceiling * 10U : (d < 10U ? 10U : d);
}
/* DWT is referenced to the PA0 write. SysTick backs it up and is never
 * rounded down. Both are bounded, even if no radio STOP is received. */
unsigned radio_width(void)
{
    uint32_t w = S->dock;
    unsigned adc = MV_RAW;
    if (WIFI != 4 || !enabled())
        return 0;
    int trim = S->trim;
    unsigned d = cap_tenths(w, adc, trim);
    S->arm_trim = (int8_t)trim;
    S->arm_dock = w;
    S->arm_adc = adc;
    S->arm_tenths = d;
    S->full_us = (uint16_t)full_us(adc);
    S->arm_count++;
    return (d + 9U) / 10U;
}
void film_defaults(void)
{
    /* A reset invalidates the loaded RX plan as well as the mounted
     * reference. Keep the separate gate history and the boot counters.
     * Never expose half of an old plan to a concurrent USB read. */
    unsigned saved = lock();
    S->dock = 0;
    S->trim = 0;
    S->arm_count = 0;
    S->arm_dock = 0;
    S->arm_adc = 0;
    S->arm_tenths = 0;
    S->full_us = 0;
    S->arm_trim = 0;
    S->merit_live = 0;
    S->rx_seen = 0;
    S->merit = 0;
    S->merit_steps = 0;
    S->dismiss = 0;
    POWER_LAST = 0;
    PREVIOUS_DOCK_RELEASE = 0;
    S->pending = 0;
    S->local_live = 0;
    S->rf_valid = 0;
    S->request = 0;
    S->wake_tick = 0;
    INVALIDATE = 255;
    release(saved);
}
/* Existing journal. Native cold start masks each of these exact bytes
 * to bit 0 at 0x08023B70..76 and 0x08023EE0..F2. The N-type byte 49h
 * and every stock bit, including sync, keep their native meaning.
 * Payload 32 bits, fault 1, CRC8 8, signature 8. No extra records. */
static const uint8_t storage[] = {0x29, 0x2a, 0x2b, 0x2c, 0x2d, 0x3c, 0x3d};
static uint8_t crc(uint32_t word, unsigned active, unsigned mode)
{
    unsigned c = 0x57;
    for (unsigned i = 0; i < 6; i++) {
        c ^= (i < 4 ? ((word >> (i * 8)) & 255) : (i == 4 ? active : mode));
        for (unsigned j = 0; j < 8; j++)
            c = ((c << 1) ^ ((c & 128) ? 7U : 0U)) & 255U;
    }
    return (uint8_t)c;
}
/* Use the native save (including orderly power-off). A shot never marks
 * the journal dirty. The shared native mode byte is part of the CRC. */
void film_encode(uint8_t *p)
{
    uint32_t w = S->dock;
    unsigned a = FILM == CHECK_PROFILE;
    if (a)
        w = UINT32_MAX;
    else if (!mounted(w))
        return;
    unsigned tail = (w >> 28) | (a << 4) | ((unsigned)crc(w, a, p[1]) << 5) | (0xd4U << 13);
    for (unsigned i = 0; i < 7; i++) {
        unsigned o = storage[i], v = i < 4 ? (w >> (7 * i)) : (tail >> (7 * (i - 4)));
        p[o] = (uint8_t)((p[o] & 1U) | ((v & 127U) << 1));
    }
}
void film_decode(void)
{
    const uint8_t *p = (const uint8_t *)0x200011a8;
    film_defaults();
    uint32_t w = 0, t = 0;
    for (unsigned i = 0; i < 7; i++) {
        unsigned v = p[storage[i]] >> 1;
        if (i < 4)
            w |= v << (7 * i);
        else
            t |= v << (7 * (i - 4));
    }
    /* Clear before native use even on an unrecognised/partial profile. */
    for (unsigned j = 0; j < 5; j++)
        B(0x20000b3c + j) &= 1U;
    B(0x20000af1) &= 1U;
    B(0x20000ae8) &= 1U;
    unsigned a = (t >> 4) & 1U;
    w |= (t & 15U) << 28;
    if (p[0] != 0x5a)
        return;
    int complete = W(0x200011f4) != UINT32_MAX;
    unsigned tag = t >> 13;
    if (complete && !w && !t)
        return;
    if (complete && ((t >> 5) & 255U) == crc(w, a, p[1])) {
        if (tag == 0xd4U && !a && mounted(w)) {
            S->dock = w;
            return;
        }
        /* A valid D3 record keeps its original native/film mode. Never
         * interpret any of the old camera parameters as a measured shot. */
        if (tag == 0xd3U && (w & 63U) < 62U && ((w >> 11) & 31U) < 31U && (w >> 27) < 26U &&
            (!a || (p[1] & 0xe3) == 0xa0))
            return;
    }
    if ((p[1] & 0xe0U) == 0xa0U || tag == 0xd4U || (tag == 0xd3U && (a || w == UINT32_MAX))) {
        FILM = CHECK_PROFILE;
        MODE &= ~3U;
        INVALIDATE = 255;
    }
}
static void set_text(obj o, const char *s)
{
    if (o)
        STOCK(0x0804ab8d, void, obj, const char *)(o, s);
}
static void style(obj o, unsigned font, unsigned color)
{
    if (!o)
        return;
    STOCK(0x0804ff05, void, obj, unsigned, unsigned)(o, font, 0);
    STOCK(0x0804feed, void, obj, unsigned, unsigned)(o, color, 0);
}
static char *str(char *out, const char *s)
{
    while (*s)
        *out++ = *s++;
    *out = 0;
    return out;
}
static char *num(char *out, unsigned n)
{
    char buf[10];
    unsigned l = 0;
    do {
        buf[l++] = (char)('0' + n % 10);
        n /= 10;
    } while (n);
    while (l)
        *out++ = buf[--l];
    *out = 0;
    return out;
}
static char *decimal(char *p, unsigned x)
{
    p = num(p, x / 10);
    if (x % 10) {
        *p++ = '.';
        p = num(p, x % 10);
    }
    return p;
}
static void visible(obj o, int show)
{
    if (!o)
        return;
    if (show)
        STOCK(0x0804c0bf, void, obj, unsigned)(o, 1);
    else
        STOCK(0x0804b793, void, obj, unsigned)(o, 1);
}
/* Match both V1.18 Language handlers and the settings title renderer
 * at 0x0806019c. Read the native setting on redraw, no shadow setting. */
static int chinese_ui(void)
{
    unsigned index = B(0x200000d8);
    return (index == 8 || index == 9) && B(0x2000152cU + index) == 0;
}
#define UI_TEXT(en, zh) (chinese_ui() ? (zh) : (en))
/* All four mode captions and the FEC display use the same eligibility
 * rules. A detached, paired RX keeps its binding even without a shoe. */
enum { NATIVE, FILM_FEC, CHECK, PAIR, VERSION, SYNC };
static unsigned presentation(void)
{
    if (FILM == CHECK_PROFILE)
        return CHECK;
    if (FILM != 1 || (MODE & 3U) || (WIFI != 0 && WIFI != 4))
        return NATIVE;
    if (!paired())
        return PEER == 1 && REV != PEER_N ? VERSION : PAIR;
    if (MODE & 0x10U)
        return SYNC;
    return FILM_FEC;
}
static const char *warning(unsigned view, int quick)
{
    if (quick)
        return UI_TEXT("USE TTL", "普通 TTL");
    if (view == CHECK)
        return UI_TEXT("PROFILE ERROR", "设置异常");
    if (view == VERSION)
        return UI_TEXT("CHECK X5 FW", "请检查 X5 固件");
    if (view == SYNC)
        return UI_TEXT("TURN H OFF", "请关闭高速同步");
    return UI_TEXT("PAIR X5 N", "请吸合 X5 N");
}
/* Only local events run this hook. No commands to the flash circuit,
 * no edits to the stock FEC byte, no UI allocations in an input handler. */
static int adjustable(void)
{
    return WIFI == 4 && enabled() && mounted(S->dock);
}
uint32_t rx_display_byte(void)
{
    if (!adjustable())
        return 0x20000b2cU;
    int k = S->trim;
    S->ui_code = B(0x200000deU + 9 + (k >= -9 && k <= 9 ? k : 0));
    return (uint32_t)&S->ui_code;
}
int rx_slide_index(void)
{
    return adjustable() ? 9 + S->trim : -1;
}
/* Cosmetic only. The 11th detent within five seconds is the first
 * counted strike. After entry the timeout runs from the last strike.
 * Interrupts only latch a byte. The foreground owns all rendering. */
static void leave_merit(void)
{
    if (S->merit_live)
        INVALIDATE = 255;
    S->merit_steps = 0;
    S->merit_live = 0;
}
static void detent(void)
{
    uint32_t now = CLK;
    if (S->dismiss || H(0x20000086)) {
        leave_merit();
        return;
    }
    if ((uint32_t)(now - S->hit_at) >= MERIT_IDLE_MS)
        leave_merit();
    if (!S->merit_live && S->merit_steps < MERIT_GUARD) {
        if (!S->merit_steps)
            S->hit_at = now;
        S->merit_steps++;
        return;
    }
    if (S->merit < 999999U)
        S->merit++;
    S->hit_at = now;
    S->merit_live = 1;
    INVALIDATE = 255;
}
int clean_input(unsigned value, unsigned kind)
{
    unsigned view = presentation();
    if (view == NATIVE)
        return 1;
    if (view != FILM_FEC || BUSY || (LCD & 16U))
        return 0;
    if (WIFI == 0) {
        if (kind == 0)
            detent();
        else
            leave_merit();
    } else if (adjustable()) {
        uint32_t w = S->dock;
        int step = closest(w), k = S->trim;
        int next = kind == 2 ? (int)value - 9 : k + (value ? -1 : 1);
        int bottom = step > 0 ? -step : 0, top = (int)FULL_STEP - step;
        if (bottom < -9)
            bottom = -9;
        if (top > 9)
            top = 9;
        if (next < bottom)
            next = bottom;
        if (next > top)
            next = top;
        if (next != k) {
            S->trim = (int8_t)next;
            INVALIDATE = 255;
        }
    }
    return 0;
}
static char *manual_label(char *p, int step)
{
    if (step > (int)FULL_STEP)
        return str(p, "--");
    if (step < 0)
        return str(p, "<1/128");
    unsigned level = (unsigned)step;
    p = num(str(p, "1/"), 128U >> (level / 3U));
    if (level % 3U)
        p = str(p, level % 3U == 1 ? "+.3" : "+.7");
    return p;
}
static char *power(char *p, uint32_t w)
{
    if (!measured(w))
        return str(p, "--");
    return manual_label(p, closest(w));
}
static char *duration(char *p, uint32_t w)
{
    if (!measured(w))
        return str(p, "--");
    return str(decimal(p, w & 65535U), " µs");
}
/* The native Wi-Off/RX builders recreate the title for a new page. Clear
 * every handle there, even if the LVGL allocator recycles the old address.
 * Labels are children of the same main page. No per-shot object creation. */
void reset_labels(void)
{
    S->owner = 0;
    S->warning_tile = 0;
    S->showing = 0;
    S->distance_hidden = 0;
    for (unsigned i = 0; i < COUNT(S->label); i++)
        S->label[i] = 0;
}
static void hide_labels(void)
{
    if (S->showing) {
        for (unsigned i = 0; i < COUNT(S->label); i++)
            visible(S->label[i], 0);
        S->showing = 0;
    }
}
static void line(unsigned i, int x, int y, unsigned face, unsigned ink, const char *s)
{
    obj o = S->label[i];
    if (!o) {
        o = STOCK(0x0805745d, obj, obj, unsigned, int, int, unsigned, unsigned,
                  const char *)(S->owner, 9, x - 160, y - 86, face, ink, s);
        if (!o)
            return;
        S->label[i] = o;
    }
    style(o, face, ink);
    set_text(o, s);
    STOCK(0x0804b8cb, void, obj, unsigned, int, int)(o, 9, x - 160, y - 86);
    visible(o, 1);
    S->showing = 1;
}
#define WHITE 0xffffU
#define MUTED 0x9d36U
#ifdef IT32R_FILM_UI
#define AMBER 0xec86U
#define IVORY 0xff98U
#define GREEN 0xff78U
#define GOLD 0xfac5U
#define FILM_NUMBER 0x0809cc00U
#define FILM_TITLE 0x0809c000U
#define FILM_TILE 0x0809c100U
#define FILM_STRIP 0x080a7000U
#define FILM_TICKET 0x0809c700U
#define FILM_SCALE 0x0809bf00U
#else
#define GREEN 0x4f92U
#define GOLD 0xfd86U
#endif
#define NUMERIC 0x080aaa00U
#define CAPTION 0x080a9800U
#define SMALL_NUM 0x08090af0U
#define DOT_RULE 0x080a1e00U

#ifdef IT32R_FILM_UI
#define CARD_TEXT CAPTION
#define CARD_BODY CAPTION
/* The native function overwrites number styles after the FEC callback.
 * Finish its normal refresh first. Reuse its slider, sign and hit targets. */
void round_rx(obj value, obj units, obj sign, obj icon, obj touch, obj track, obj extra, unsigned code)
{
    code = rx_display_byte();
    STOCK(RX_RENDER, void, obj, obj, obj, obj, obj, obj, obj, unsigned)
    (value, units, sign, icon, touch, track, extra, code);
    int active = code == (unsigned)&S->ui_code;
    if (active) {
        style(value, FILM_NUMBER, IVORY);
        STOCK(0x0804feed, void, obj, unsigned, unsigned)(sign, IVORY, 0);
    }
    if (track)
        STOCK(SET_TRACK, void, obj, unsigned, unsigned)(track, active ? AMBER : 0xfce1U, 0x20000);
}
#else
#define CARD_TEXT (chinese_ui() ? CAPTION : FONT)
#define CARD_BODY FONT
#endif
/* Render from the recorded pre-flash ADC. A later recharge, wheel change
 * or role switch cannot change this shot's ceiling. Keep the event bits. */
static int at_max_duration(uint32_t w)
{
    if (!measured(w))
        return 0;
    unsigned adc = (w >> 16) & 4095U;
    return (w & 65535U) >= 10U * full_us(adc) && closest(w) == (int)FULL_STEP;
}
static void ending(uint32_t w, int x, int y, int at_max)
{
    if (!measured(w))
        return;
    unsigned face = CARD_TEXT;
    if (at_max)
        line(4, x, y, face, GOLD, UI_TEXT("Max duration", "已达最大闪光时长"));
    else if ((w >> 28) == 2)
        line(4, x, y, face, GOLD, UI_TEXT("Flash timer cutoff", "灯内超时停止"));
    else if ((w >> 28) == 4)
        line(4, x, y, face, GREEN, UI_TEXT("Power reached", "达到设定功率"));
    else
        line(4, x, y, face, GREEN, UI_TEXT("Camera stop", "相机触发停止"));
}
static void dock_card(uint32_t w)
{
    char a[24], b[20];
    if (S->merit_live) {
        int up = (uint32_t)(CLK - S->hit_at) >= 150U;
        int stack = S->merit >= (chinese_ui() ? 10000U : 1000U);
        line(0, stack ? 160 : 55, stack ? 71 : 96, up ? 0x080a0600U : 0x080a2200U, 0xfe2aU, "*");
        num(str(a, UI_TEXT("Merit+", "功德+")), S->merit);
        line(1, stack ? 160 : 208, stack ? 146 : 96, NUMERIC, GOLD, a);
        return;
    }
    int valid = mounted(w);
    unsigned title = CARD_TEXT;
#ifdef IT32R_FILM_UI
    power(a, w);
    if (valid)
        decimal(b, w & 65535U);
    else
        str(b, "--");
    /* The background must always be allocated before the foreground. */
    line(0, 160, 81, FILM_STRIP, AMBER, "lmmmmmmrlmmmmmmr");
    line(1, 80, 56, title, 0xff55U, UI_TEXT("Last power", "上次功率"));
    line(5, 240, 56, title, 0xff55U, UI_TEXT("Time  µs", "时长 µs"));
    line(2, 80, 94, FILM_NUMBER, valid ? IVORY : MUTED, a);
    line(3, 240, 94, FILM_NUMBER, valid ? IVORY : MUTED, b);
    if (valid)
        ending(w, 160, 153, at_max_duration(w));
    else
        line(4, 160, 153, CARD_TEXT, MUTED, UI_TEXT("No on-camera shot", "暂无合体记录"));
#else
    line(0, 81, 48, title, MUTED, UI_TEXT("Last power", "上次闪光功率"));
    line(1, 239, 48, title, MUTED, UI_TEXT("Duration  µs", "闪光时长 µs"));
    unsigned length = (unsigned)(power(a, w) - a);
    if (valid)
        decimal(b, w & 65535U);
    else
        str(b, "--");
    unsigned face = !valid || length > 6U ? SMALL_NUM : NUMERIC;
    line(2, 81, 92, face, valid ? WHITE : MUTED, a);
    line(3, 239, 92, valid ? NUMERIC : SMALL_NUM, valid ? WHITE : MUTED, b);
    line(5, 160, 73, DOT_RULE, 0x31e8U, "|");
    if (valid)
        ending(w, 160, 142, at_max_duration(w));
    else
        line(4, 160, 141, CARD_BODY, MUTED, UI_TEXT("No on-camera shot", "暂无合体记录"));
#endif
}
static void radio_card(uint32_t w)
{
    char a[32], b[32];
    uint32_t latest = S->rx_seen ? POWER_LAST : 0;
    if (!mounted(w)) {
        line(0, 179, 48, CARD_BODY, MUTED, UI_TEXT("No on-camera shot", "暂无合体记录"));
        line(1, 160, 92, CARD_BODY, WHITE, UI_TEXT("Wireless FTTL", "使用无线 FTTL"));
        if (!measured(latest))
            return;
    } else {
#ifndef IT32R_FILM_UI
        line(0, 182, 48, CARD_BODY, MUTED, UI_TEXT("Uses last on-camera power", "分体时将使用上次闪光功率"));
#endif
        int k = S->trim;
        if (k) {
            int step = closest(w);
            manual_label(str(manual_label(a, step), " → "), step + k);
        } else
            power(str(a, UI_TEXT("Base ", "基准 ")), w);
#ifdef IT32R_FILM_UI
        /* Reuse slot 0 from the no-record page so it stays behind slot 1. */
        line(0, 183, 48, FILM_TICKET, AMBER, "lmmmmmmmmmmmmml");
        line(1, 183, 48, CARD_TEXT, 0x0800U, a);
        for (int i = 0; i < 19; ++i)
            a[i] = i == k + 9 ? 'c' : i % 3 ? 'a' : 'b';
        a[19] = 0;
        line(3, 160, 127, FILM_SCALE, AMBER, a);
        line(5, 224, 103, CARD_TEXT, AMBER, "EV");
#else
        line(1, 157, 14, CARD_BODY, WHITE, a);
#endif
    }
    if (measured(latest)) {
        int at_max = at_max_duration(latest);
        int wide = at_max && chinese_ui();
        duration(str(b, wide ? "" : UI_TEXT("", "时长 ")), latest);
        line(2, wide ? 68 : 83, 157, CARD_TEXT, WHITE, b);
        ending(latest, wide ? 222 : 233, 157, at_max);
    } else {
        unsigned us = cap_tenths(w, MV_RAW, S->trim);
        str(decimal(str(a, UI_TEXT("Limit ", "上限 ")), us), " µs");
        line(2, 160, 157, CARD_BODY, us == 10U * full_us(MV_RAW) ? GOLD : WHITE, a);
    }
}
/* Replace only the full-size native TTL readout. Never alter FEC bytes. */
void clean_fec(obj main, obj sign)
{
    unsigned base = WIFI == 4 ? 0x20001ba8U : 0x20001968U;
    if (!main || main != W(base + 4) || sign != W(base + 12))
        return;
    unsigned view = presentation();
    obj owner = W(main + 4);
    if (!owner)
        return;
    if (owner != S->owner) {
        reset_labels();
        S->owner = owner;
    }
    hide_labels();
    if (WIFI == 0) {
        if (view != NATIVE) {
            visible(W(0x200019b4U), 0);
            S->distance_hidden = 1;
        } else if (S->distance_hidden) {
            visible(W(0x200019b4U), 1);
            S->distance_hidden = 0;
        }
    }
    if (view == NATIVE)
        return;
    uint32_t w = S->dock;
    if (view != FILM_FEC || WIFI != 4 || !mounted(w)) {
        visible(W(base + 0x14), 0);
        visible(W(base + 0x18), 0);
        visible(W(base + 0x3c), 0);
        visible(W(base + 0x44), 0);
        set_text(sign, "");
        set_text(main, "");
    }
    if (view == FILM_FEC) {
#ifdef IT32R_FILM_UI
        style(W(0x20000cb8), FILM_TITLE, AMBER);
#endif
        if (WIFI == 4)
            radio_card(w);
        else
            dock_card(w);
    } else {
        STOCK(0x0804ff05, void, obj, unsigned, unsigned)(main, FONT, 0);
        set_text(main, view == CHECK ? UI_TEXT("TAP USE TTL IN MENU", "下拉选择普通 TTL")
                                     : UI_TEXT("FTTL OFF", "FTTL 已停用"));
        STOCK(0x0804b8cb, void, obj, unsigned, int, int)(main, 9, 0, WIFI == 4 ? 18 : 0);
    }
}
int film_caption(obj o, const char *source)
{
    uintptr_t id = (uintptr_t)source;
    int quick = id == 0x0803b474;
    int ttl = quick || id == 0x08056408 || id == 0x0805699c || id == 0x080262d0;
    unsigned view = presentation();
    if (view != FILM_FEC && S->showing) {
#ifdef IT32R_FILM_UI
        obj header = W(0x20000cb8);
        if (header)
            STOCK(0x0804ff05, void, obj, unsigned, unsigned)(header, 0x0806b22cU, 0);
#endif
        hide_labels();
    }
    if (o && o == QUICK_MODE) {
#ifdef IT32R_FILM_UI
        if (ttl && view == FILM_FEC) {
            style(o, FILM_TILE, AMBER);
            S->warning_tile = o;
        } else
#endif
        if (ttl && view >= CHECK) {
            style(o, FONT, 0xffc0);
            S->warning_tile = o;
        } else if (o == S->warning_tile) {
            style(o, 0x0807cbd4, 0xffff);
            S->warning_tile = 0;
        }
    }
    if (!ttl || view == NATIVE)
        return 0;
    if (view >= CHECK)
        set_text(o, warning(view, quick));
    else
        set_text(o, "FTTL");
    return 1;
}
int film_choose(void)
{
    leave_merit();
    if (FILM == CHECK_PROFILE || (FILM == 1 && (WIFI == 0 || WIFI == 4) && !enabled())) {
        if (FILM == CHECK_PROFILE)
            S->dock = 0;
        FILM = 0;
        DIRTY = 1;
        INVALIDATE = 255;
        return 1;
    }
    /* In RX a healthy paired choice stays bound to the mounted selection.
     * Docked, let the existing FTTL -> TTL path redraw both labels. */
    return enabled() && WIFI == 4;
}
/* D5 E3 is a display request only. The fast E1/E2 receive path bypasses
 * this function, and this routine cannot issue or synthesise flash/STOP. */
int film_hint_rx(const uint8_t *packet)
{
    if (packet[1] != D5_HINT || WIFI != 4 || PEER != 1 || REV != PEER_N || FILM != 1)
        return 0;
    uint8_t seq = packet[2];
    uint32_t now = CLK;
    if ((packet[3] != (uint8_t)(D5_HINT ^ 0xa7U ^ seq)) ||
        (S->rf_valid && seq == S->rf_event && (uint32_t)(now - S->rf_tick) < 2000) || !enabled() ||
        BUSY) {
        S->rf_rejected++;
        return 1;
    }
    S->rf_event = seq;
    S->rf_valid = 1;
    S->rf_tick = now;
    S->wake_rf++;
    S->pending = 1;
    return 1;
}
void film_tick(void)
{
    unsigned mask0 = lock();
    uint32_t count = W(CONTACT), ts = W(CONTACT + 4), now = CLK;
    uint8_t tag = B(CONTACT + 12), seq = B(CONTACT + 18), live = B(CONTACT + 19),
            status = B(CONTACT + 22);
    int changed = (count != S->last_count && count != 0);
    int rising = (seq != S->last_event || !S->local_live);
    int rf = S->pending, dismiss = S->dismiss;
    S->pending = 0;
    S->dismiss = 0;
    if (changed) {
        S->last_count = count;
        S->last_event = seq;
        S->local_live = live;
    }
    release(mask0);
    unsigned view = presentation();
    int half_press =
        changed && tag == 0xa5 && status == 1 && live && rising && (uint32_t)(now - ts) <= 500;
    if (S->merit_steps || S->merit_live) {
        unsigned age = now - S->hit_at;
        if (dismiss || half_press || BUSY || WIFI || view != FILM_FEC || (LCD & 16U) ||
            age >= MERIT_IDLE_MS) {
            leave_merit();
        } else if (age >= 150U && S->merit_live == 1) {
            S->merit_live = 2;
            INVALIDATE = 255;
        }
    }
    unsigned caption = view | ((view && chinese_ui()) ? 0x80U : 0U);
    if (caption != S->last_view || (view && WIFI != S->last_role)) {
        S->last_view = caption;
        S->last_role = WIFI;
        INVALIDATE = 255;
    }
    if (view != FILM_FEC || BUSY || B(0x20000b70) || B(0x20000b77) || B(0x20000b1c))
        return;
    if (WIFI == 4) {
        if (!rf || (uint32_t)(now - S->rf_tick) > 350)
            return;
        S->request = 2;
    } else {
        if (!half_press)
            return;
        S->wake_local++;
        S->request = 1;
    }
    S->wake_tick = now;
    if (LCD & 16U) {
        unsigned m = lock();
        LCD |= 32U;
        release(m);
        S->wake_lit++;
    } else
        W(0x20000120) = 0;
}
static void word(uint8_t *p, uint32_t x)
{
    for (unsigned i = 0; i < 4; i++) {
        p[i] = (uint8_t)x;
        x >>= 8;
    }
}
/* FTR4 stores the effective PA0 target directly in tenths of a microsecond.
 * The previous RX arm stays readable after changing the dial or docking. */
unsigned film_usb(uint8_t *p, unsigned selector)
{
    unsigned m = lock();
#if PEER_N == 0x18U
    (void)selector;
#else
    if (selector == 0x112U) {
        word(p, 0x32515346U);
        word(p + 4, W(0x2001d19c));
        word(p + 8, W(0x2001d1a0));
        release(m);
        return 12;
    }
#endif
    uint32_t w = S->dock, last = POWER_LAST;
    unsigned adc = MV_RAW;
    word(p, 0x34525446U); /* FTR4 */
    p[4] = PEER_N;
    p[5] = REV;
    p[6] = WIFI;
    p[7] = (mounted(w) ? 1 : 0) | (measured(last) ? 2 : 0) |
           (WIFI == 4 && mounted(w) && enabled() ? 4 : 0) | (LCD & 16U) | (FILM == 1 ? 32 : 0) |
           (paired() ? 64 : 0) | (FILM == CHECK_PROFILE ? 128 : 0);
    word(p + 8, w);
    word(p + 12, last);
    word(p + 16, S->arm_count);
    word(p + 20, S->arm_dock);
    word(p + 24,
         S->arm_tenths |
         (((unsigned)S->arm_adc & 2047U) << 16) | ((unsigned)(S->arm_trim + 9) << 27));
    word(p + 28, S->wake_local | ((unsigned)S->wake_rf << 16));
    word(p + 32, S->wake_lit | ((unsigned)S->rf_rejected << 16));
    word(p + 36, S->wake_tick);
    word(p + 40, CLK);
    word(p + 44, W(CONTACT));
    word(p + 48, W(CONTACT + 4));
    word(p + 52, H(CONTACT + 14) | ((unsigned)H(CONTACT + 16) << 16));
    p[56] = B(CONTACT + 18);
    p[57] = B(CONTACT + 19);
    p[58] = B(CONTACT + 22);
    p[59] = S->request;
    int trim = S->trim;
    release(m);
    unsigned next = cap_tenths(w, adc, trim);
    word(p + 60, next | ((adc & 2047U) << 16) | ((unsigned)(trim + 9) << 27));
    return 64;
}
