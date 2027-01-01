/* iT32 V1.18 and iT32R V1.02 modelling light. MAP(square, round).
 * Called by LVGL on release, never by the key scan or a flash interrupt.
 * The LED page uses the original control events and light driver. */
#include <stdint.h>

#ifdef IT32R
#define MAP(square, round) (round)
#else
#define MAP(square, round) (square)
#endif

#define BYTE(off) (*(volatile uint8_t *)(0x20000000u + (off)))
#define OBJ(off) (*(volatile uint32_t *)(0x20000000u + (off)))
#define OEM(pc, ret, ...) ((ret (*)(__VA_ARGS__))(0x0800c001u + (pc)))

enum {
    HOME = 0, RX_HOME = 2, LED_PAGE = 11, RX = 4, NIKON = 2, SHORT_CLICK = 4,
    PAGE = MAP(0xbe3, 0xbe7), REQUEST = 0x973, WIFI = 0x828, MODE = MAP(0xaf9, 0xafb),
    FILM = MAP(0x1d180, 0x1d1c0), ENCODER = MAP(0x1050, 0x104c), GROUP = MAP(0x1058, 0x1054), LOW_BATTERY = MAP(0xb67, 0xb69),
    LED_ON = MAP(0xae8, 0xaea), LED_SETTING = MAP(0x153d, 0x1581), LED_SLIDER = MAP(0x1ec8, 0x1f0c),
    LED_ICON = MAP(0x1ed0, 0x1f14), LED_DIGIT = MAP(0x1ee0, 0x1f24), TOUCH = MAP(0x104c, 0x1048), BLANKING = MAP(0xaf1, 0xaf3),
    MODEL_KEY = MAP(0x1eb0, 0x1ef4), BLANK_KEY = MAP(0x1ebc, 0x1f00),
    UI_STATE = MAP(0x1d218, 0x1d258), SESSION = UI_STATE + 93, WAKE_TICK = UI_STATE + 28,
    SHOT_SEQUENCE = 0x1fc00, ACTIVE = 128, LEAVE = 64, SEQ_MASK = 63
};

/* Fixed entry points, compiled together with the shortcut. */
__asm__(".pushsection .text.entry,\"ax\",%progbits\n"
        ".thumb\n"
        "b.w film_set\n"
        "b.w led_page\n"
        "b.w led_refresh\n"
        "b.w led_source\n"
        "b.w led_poll\n"
        "b.w led_edit\n"
        ".popsection\n");

static int film_target(uint32_t target, uint32_t input)
{
    if (!input || input != OBJ(ENCODER) || !target ||
        BYTE(FILM) != 1 || BYTE(FILM + 1) || BYTE(FILM + 2) != 1 ||
        BYTE(FILM + 3) != PEER_N || (BYTE(MODE) & 0x13))
        return 0;
    if ((BYTE(0x9d) & 0x10) || (BYTE(0xa5) & 0x10) || (BYTE(0xa6) & 2) ||
        BYTE(MAP(0xb86, 0xb88)) || BYTE(0x83) || BYTE(MAP(0xbdd, 0xbe1)) || BYTE(MAP(0xbde, 0xbe2)) ||
        BYTE(MAP(0xdb4, 0xdb0)) || BYTE(PAGE) != BYTE(REQUEST))
        return 0;
    if (BYTE(PAGE) == LED_PAGE)
        return BYTE(SESSION) & ACTIVE;
    /* The native dial leaves selection 6 on the TTL home screen. */
    unsigned selection = BYTE(MAP(0xb1a, 0xb1c));
    if (selection && selection != 6)
        return 0;
    unsigned brand = BYTE(0xbc);
    if (BYTE(WIFI) == RX)
        return BYTE(PAGE) == RX_HOME && (!brand || brand == NIKON) && target == OBJ(MAP(0x1ba8, 0x1bec));
    return BYTE(WIFI) == 0 && BYTE(PAGE) == HOME && brand == NIKON &&
           !BYTE(MAP(0xb56, 0xb58)) && target == OBJ(MAP(0x1968, 0x19ac));
}

/* Stay out of the flash and radio interrupts. The original foreground
 * consumes edge-qualified X5 N activity (wired or RF). Only a new wake
 * or a completed shot can dismiss a shortcut page, never held metering.
 * The spare byte between dismiss and full_us is reset at startup. */
void led_poll(void)
{
    uint32_t wake = OBJ(WAKE_TICK);
    OEM(0x9863e, void, void)();
    unsigned session = BYTE(SESSION);
    if (!(session & ACTIVE))
        return;
    if (BYTE(PAGE) != LED_PAGE || BYTE(REQUEST) != LED_PAGE) {
        BYTE(SESSION) = 0;
        return;
    }
    if (OBJ(WAKE_TICK) != wake || ((session ^ BYTE(SHOT_SEQUENCE)) & SEQ_MASK)) {
        session |= LEAVE;
        BYTE(SESSION) = session;
    }
    if ((session & LEAVE) && !BYTE(FILM + 1) && !BYTE(MAP(0xbde, 0xbe2)) && !BYTE(MAP(0xbdd, 0xbe1))) {
        BYTE(SESSION) = 0;
        OEM(MAP(0x4ddb0, 0x4dd34), void, void)();  /* Request home, preserve the light. */
    }
}

static void edit_brightness(void)
{
    if (BYTE(PAGE) == LED_PAGE && BYTE(LED_ON) && OBJ(LED_SLIDER) && OBJ(GROUP)) {
        OEM(MAP(0x3c42c, 0x3c3b4), void, uint32_t)(OBJ(LED_SLIDER));
        /* Restore LV_STATE_FOCUS_KEY too, or the native encoder spends
         * the first detent after a tap only drawing the focus outline. */
        OEM(MAP(0x3f806, 0x3f78e), void, uint32_t, unsigned)(OBJ(LED_SLIDER), 4);
        OEM(MAP(0x3c6f4, 0x3c67c), void, uint32_t, unsigned)(OBJ(GROUP), 1);
        /* The page constructor populated the number. Show it just as
         * the first native detent does, without synthesizing a detent. */
        if (OBJ(LED_ICON) && OBJ(LED_DIGIT)) {
            OEM(MAP(0x3f792, 0x3f71a), void, uint32_t, unsigned)(OBJ(LED_ICON), 1);
            OEM(MAP(0x400be, 0x40046), void, uint32_t, unsigned)(OBJ(LED_DIGIT), 1);
        }
    }
}

static void close_light(void)
{
    BYTE(LED_SETTING) = 0;
    BYTE(LED_ON) = 0;
    BYTE(SESSION) = 0;
    /* The encoder still dispatches CLICKED and ENTER. Let the native
     * screen task replace the page after these events have drained. */
    OEM(MAP(0x4ddb0, 0x4dd34), void, void)();
}

/* After a finger drag LVGL normally spends the next short press entering
 * edit mode, without sending SHORT_CLICK. Cover that path on this page. */
void led_edit(uint32_t group, unsigned edit)
{
    if (BYTE(PAGE) == LED_PAGE && group == OBJ(GROUP) &&
        film_target(OBJ(LED_SLIDER), OBJ(ENCODER))) {
        close_light();
        return;
    }
    OEM(MAP(0x3c6f4, 0x3c67c), void, uint32_t, unsigned)(group, edit);
}

unsigned film_set(uint32_t target, unsigned event, uint32_t input)
{
    if (event != SHORT_CLICK || !film_target(target, input))
        return OEM(MAP(0x3b8e0, 0x3b868), unsigned, uint32_t, unsigned, uint32_t)(target, event, input);

    if (BYTE(PAGE) == LED_PAGE) {
        close_light();
        return 1;
    }

    /* Same two request bytes as the native switch. Keep the
     * previous level, accumulated on-time and flash-blanking option. */
    if (!BYTE(LOW_BATTERY) && !BYTE(LED_ON)) {
        BYTE(LED_SETTING) = 1;
        BYTE(LED_ON) = 1;
    }
    BYTE(SESSION) = ACTIVE | (BYTE(SHOT_SEQUENCE) & SEQ_MASK);
    OEM(MAP(0x2159c, 0x21588), void, unsigned, unsigned)(LED_PAGE, 0);
    edit_brightness();
    return 1;
}

/* These two stock callbacks have already checked SHORT_CLICK, the active
 * target and the page transition lock. Accept a finger on the whole key
 * in the same branch as a rotary click, leaving all other pages alone. */
uint32_t led_source(uint32_t event)
{
    uint32_t source = OEM(MAP(0x3b880, 0x3b808), uint32_t, uint32_t)(event);
    return source && source == OBJ(TOUCH) ? OBJ(ENCODER) : source;
}

#define STYLE(pc, obj, value, part) OEM(pc, void, uint32_t, unsigned, unsigned)(obj, value, part)
static void paint(unsigned offset, unsigned enabled)
{
    uint32_t key = OBJ(offset), label = OBJ(offset + 4);
    if (key && label) {
        STYLE(MAP(0x43dc8, 0x43d50), key, enabled ? 0xfd00 : 0x2124, 0);
        STYLE(MAP(0x43eec, 0x43e74), label, enabled ? MAP(0x0, 0x0000) : 0xffff, 0);
    }
}

static void led_colors(uint32_t event)
{
    paint(MODEL_KEY, BYTE(LED_ON));
    paint(BLANK_KEY, BYTE(BLANKING));
    /* Touch-down cancels editing in the OEM input handler. After a tap,
     * leave the wheel on brightness. Preserve rotary menu navigation. */
    if (event && !BYTE(MAP(0xbde, 0xbe2)) && OBJ(TOUCH) == OEM(MAP(0x3b880, 0x3b808), uint32_t, uint32_t)(event))
        edit_brightness();
}

void led_refresh(void)
{
    OEM(MAP(0x20060, 0x2004c), void, void)();
    led_colors(0);
}

void led_page(void)
{
    for (unsigned off = MODEL_KEY; off <= BLANK_KEY; off += 12) {
        uint32_t key = OBJ(off), label = OBJ(off + 4), toggle = OBJ(off + 8);
        if (!key || !label || !toggle)
            continue;
        /* Preserve the native checked state, but remove the small switch
         * from both drawing and hit testing. The enclosing key owns taps. */
        OEM(MAP(0x3f792, 0x3f71a), void, uint32_t, unsigned)(toggle, 1);
        OEM(MAP(0x3f8ca, 0x3f852), void, uint32_t, unsigned, int, int)(label, 9, 0, 0);
        STYLE(MAP(0x43ed8, 0x43e60), key, 14, 0);
        OEM(MAP(0x3f6f0, 0x3f678), void, uint32_t, void (*)(uint32_t), unsigned, unsigned)
            (key, led_colors, SHORT_CLICK, 0);
    }
    led_refresh();
}
