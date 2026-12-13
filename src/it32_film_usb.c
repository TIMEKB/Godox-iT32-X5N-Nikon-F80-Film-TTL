#include <stdint.h>

/*
 * Telemetry for the square iT32. The USBFS control endpoint follows the DWC2
 * setup and PHY timings used by the existing iT32R USB driver. The Q probe
 * build also accepts an explicit, expiring request to change the shoe's bias.
 */

#define REG32(addr) (*(volatile uint32_t *)(addr))
#define REG8(addr) (*(volatile uint8_t *)(addr))

#define USB_REG(offset) REG32(0x50000000U + (offset))
#define USB_GAHBCFG USB_REG(0x008U)
#define USB_GUSBCFG USB_REG(0x00CU)
#define USB_GRSTCTL USB_REG(0x010U)
#define USB_GINTSTS USB_REG(0x014U)
#define USB_GINTMSK USB_REG(0x018U)
#define USB_GRXSTSP USB_REG(0x020U)
#define USB_GRXFSIZ USB_REG(0x024U)
#define USB_DIEPTXF0 USB_REG(0x028U)
#define USB_GCCFG USB_REG(0x038U)
#define USB_DCFG USB_REG(0x800U)
#define USB_DCTL USB_REG(0x804U)
#define USB_DIEPMSK USB_REG(0x810U)
#define USB_DOEPMSK USB_REG(0x814U)
#define USB_DAINT USB_REG(0x818U)
#define USB_DAINTMSK USB_REG(0x81CU)
#define USB_DIEPCTL USB_REG(0x900U)
#define USB_DIEPINT USB_REG(0x908U)
#define USB_DIEPTSIZ USB_REG(0x910U)
#define USB_DOEPCTL USB_REG(0xB00U)
#define USB_DOEPINT USB_REG(0xB08U)
#define USB_DOEPTSIZ USB_REG(0xB10U)
#define USB_PCGCCTL USB_REG(0xE00U)
#define USB_FIFO0 USB_REG(0x1000U)

#define GPIOA_MODER REG32(0x40020000U)
#define GPIOA_OTYPER REG32(0x40020004U)
#define GPIOA_OSPEEDR REG32(0x40020008U)
#define GPIOA_PUPDR REG32(0x4002000CU)
#define GPIOA_AFH REG32(0x40020024U)
#define GPIOH_IDR REG32(0x40021C10U)
#define RCC_AHB2ENR REG32(0x40023834U)
#define RCU_ADDCTL REG32(0x400238C0U)
#define STOCK_MILLISECONDS REG32(0x20001104U)
#define NVIC_ISER2 REG32(0xE000E108U)
#define NVIC_ICER2 REG32(0xE000E188U)
#define NVIC_ICPR2 REG32(0xE000E288U)
#define NVIC_USB_PRIORITY REG8(0xE000E443U)

#define USB_IRQ (1U << 3U)
#define PHY_PINS ((1U << 11U) | (1U << 12U))
#define PHY_PIN_CONFIG ((3U << 22U) | (3U << 24U))
#define PHY_AF_CONFIG ((15U << 12U) | (15U << 16U))
#define USB_CLOCK (1U << 7U)
#define IRC48M_ENABLE (1U << 16U)
#define IRC48M_READY (1U << 17U)
#define USB_CLOCK_SOURCE_MASK (IRC48M_ENABLE | 3U)
#define SOFT_DISCONNECT (1U << 1U)
#define EP_ENABLE_NAK_CLEAR ((1U << 31U) | (1U << 26U))
#define EP_PACKET (1U << 19U)
#define EP_STALL (1U << 21U)
#define USB_RESET (1U << 12U)
#define USB_ENUM_DONE (1U << 13U)
#define USB_RX_PENDING (1U << 4U)
#define USB_IN_PENDING (1U << 18U)
#define USB_OUT_PENDING (1U << 19U)

#ifndef IT32_FILM_USB_RAM
#define IT32_FILM_USB_RAM 0x2001FE00U
#endif

enum LinkPhase {
    DISCONNECTED,
    WAIT_OSCILLATOR,
    WAIT_CORE_RESET,
    WAIT_PHY_POWER,
    WAIT_FORCE_MODE,
    ATTACHED,
};

enum ControlPhase {
    WAIT_SETUP,
    SEND_DATA,
    SEND_TERMINATOR,
    WAIT_STATUS_OUT,
    SEND_STATUS,
};

struct UsbState {
    uint32_t deadline;
    uint32_t saved_clock_source;
    uint32_t saved_usb_clock;
    uint32_t saved_mode;
    uint32_t saved_type;
    uint32_t saved_speed;
    uint32_t saved_pull;
    uint32_t saved_alternate;
    uint8_t link_phase;
    uint8_t control_phase;
    uint8_t configured;
    uint8_t pins_claimed;
    uint8_t setup[8];
};

_Static_assert(sizeof(struct UsbState) <= 64U, "USB state exceeds reserved RAM");
#define STATE ((volatile struct UsbState *)IT32_FILM_USB_RAM)

extern uint32_t it32_film_meter_read(uint8_t *out, uint16_t selector);

static const uint8_t device_descriptor[] = {
    18, 1, 0, 2, 0, 0, 0, 64, 0x09, 0x12, 0x01, 0x00, 0, 1, 0, 2, 3, 1,
};
static const uint8_t config_descriptor[] = {
    9, 2, 18, 0, 1, 1, 0, 0x80, 50,
    9, 4, 0, 0, 0, 0xFF, 0, 0, 0,
};
static const uint8_t languages[] = {4, 3, 0x09, 0x04};
static const uint8_t product[] = {
    32, 3, 'i', 0, 'T', 0, '3', 0, '2', 0, ' ', 0, 'F', 0, 'i', 0, 'l', 0,
    'm', 0, ' ', 0, 'M', 0, 'e', 0, 't', 0, 'e', 0, 'r', 0,
};
static const uint8_t serial[] = {
    18, 3, 'I', 0, 'T', 0, '3', 0, '2', 0, 'F', 0, 'M', 0, '0', 0, '1', 0,
};

static void arm_setup(void)
{
    USB_DOEPTSIZ = 0x60080018U;
    USB_DOEPCTL |= EP_ENABLE_NAK_CLEAR;
}

static void arm_status_out(void)
{
    STATE->control_phase = WAIT_STATUS_OUT;
    USB_DOEPTSIZ = (3U << 29U) | EP_PACKET | 64U;
    USB_DOEPCTL |= EP_ENABLE_NAK_CLEAR;
}

static void transmit(const uint8_t *data, uint32_t length)
{
    USB_DIEPTSIZ = EP_PACKET | length;
    USB_DIEPCTL |= EP_ENABLE_NAK_CLEAR;
    for (uint32_t index = 0; index < length;) {
        uint32_t word = 0;
        for (uint32_t shift = 0; shift < 32U && index < length; shift += 8U) {
            word |= (uint32_t)data[index++] << shift;
        }
        USB_FIFO0 = word;
    }
}

static void send_data(const uint8_t *data, uint16_t length, uint16_t requested)
{
    if (length > requested) length = requested;
    STATE->control_phase = length == 64U && length < requested
        ? SEND_TERMINATOR : SEND_DATA;
    transmit(data, length);
}

static void send_status(void)
{
    STATE->control_phase = SEND_STATUS;
    transmit(0, 0);
}

static void stall(void)
{
    STATE->control_phase = WAIT_SETUP;
    USB_DIEPCTL |= EP_STALL;
    USB_DOEPCTL |= EP_STALL;
    arm_setup();
}

static void send_descriptor(uint16_t value, uint16_t length)
{
    switch (value) {
    case 0x0100U: send_data(device_descriptor, sizeof(device_descriptor), length); break;
    case 0x0200U: send_data(config_descriptor, sizeof(config_descriptor), length); break;
    case 0x0300U: send_data(languages, sizeof(languages), length); break;
    case 0x0302U: send_data(product, sizeof(product), length); break;
    case 0x0303U: send_data(serial, sizeof(serial), length); break;
    default: stall(); break;
    }
}

static uint16_t setup_word(unsigned int offset)
{
    return (uint16_t)(STATE->setup[offset] | ((uint16_t)STATE->setup[offset + 1U] << 8U));
}

#ifdef IT32_FILM_DOCK_SCREEN
/* Square V1.18 registers a direct, full-size LVGL buffer at 08050320.
 * The host can select only fixed 64-byte tiles inside this display. */
#define DOCK_LCD_BASE 0x20001F94U
#define DOCK_LCD_PIXELS (320U * 172U)
#define DOCK_LCD_PACKETS (DOCK_LCD_PIXELS / 32U)
_Static_assert(DOCK_LCD_BASE + 64U * DOCK_LCD_PACKETS == 0x2001CD94U, "LCD bounds");
static bool dock_lcd_valid(void)
{
    return REG32(0x20001F28U) == DOCK_LCD_BASE &&
           REG32(0x20001F2CU) == 0U &&
           REG32(0x20001F30U) == DOCK_LCD_BASE &&
           REG32(0x20001F34U) == DOCK_LCD_PIXELS &&
           REG32(0x20001F44U) == ((172U << 16) | 320U) &&
           REG32(0x20001F50U) == 0x20001F28U &&
           (REG32(0x20001F54U) & 2U) != 0U &&
           REG32(0x20001F58U) == 0x08036C89U;
}

static uint32_t dock_info(uint8_t *out)
{
    struct {
        uint32_t magic;
        uint16_t abi, length, width, height;
        uint32_t valid, irq_count, gate_count;
        uint8_t now[16], last_irq[16];
    } reply;
    _Static_assert(sizeof(reply) == 56U, "dock USB status layout");
    reply.magic = 0x314B4344U;  /* DCK1 */
    reply.abi = 1U;
    reply.length = sizeof(reply);
    reply.width = 320U;
    reply.height = 172U;
    reply.valid = dock_lcd_valid();
    dock_inputs(reply.now, trace_pb15_high());
    const uint32_t mask = trace_lock();
    reply.irq_count = TRACE_SYNC.irq_count;
    reply.gate_count = TRACE_SYNC.gate_count;
    for (uint32_t i = 0; i < sizeof(reply.last_irq); ++i)
        reply.last_irq[i] = DOCK_SYNC_INPUTS[i];
    trace_unlock(mask);
    trace_copy(out, &reply, sizeof(reply));
    return sizeof(reply);
}
#endif

static void handle_setup(void)
{
    uint8_t type = STATE->setup[0];
    uint8_t request = STATE->setup[1];
    uint16_t value = setup_word(2);
    uint16_t index = setup_word(4);
    uint16_t length = setup_word(6);
    uint8_t status[2] = {0, 0};
    STATE->control_phase = WAIT_SETUP;
    USB_DIEPINT = 0xFFU;
    if (type == 0x80U && request == 6U) {
        send_descriptor(value, length);
    } else if (type == 0U && request == 5U && value < 128U && !index && !length) {
        USB_DCFG = (USB_DCFG & ~0x07F0U) | ((uint32_t)value << 4U);
        send_status();
    } else if (type == 0U && request == 9U && value <= 1U && !index && !length) {
        STATE->configured = (uint8_t)value;
        send_status();
    } else if (type == 0x80U && request == 8U && !value && !index && length == 1U) {
        status[0] = STATE->configured;
        send_data(status, 1U, length);
    } else if (type >= 0x80U && type <= 0x82U && request == 0U && !value
               && (index == 0U || (type == 0x82U && index == 0x80U)) && length == 2U) {
        send_data(status, 2U, length);
    } else if (type == 0x81U && request == 10U && STATE->configured
               && !value && !index && length == 1U) {
        send_data(status, 1U, length);
    } else if (type == 0x01U && request == 11U && STATE->configured
               && !value && !index && !length) {
        send_status();
    } else if (type == 0xC0U && request == 0x51U && !index && length && STATE->configured) {
        uint8_t response[64];
        uint32_t size;
#ifdef IT32_FILM_DOCK_SCREEN
        if (value >= 0x8000U) {
            const uint32_t tile = value - 0x8000U;
            if (tile >= DOCK_LCD_PACKETS || length != 64U || !dock_lcd_valid())
                stall();
            else
                send_data((const uint8_t *)(DOCK_LCD_BASE + tile * 64U), 64U, length);
            return;
        }
#endif
#if defined(IT32_FILM_DOCK_SCREEN) || defined(IT32_CLEAN_PHOTO)
#ifdef IT32_FILM_POWER_STATE
#ifdef IT32_CLEAN_PHOTO
        if (value == 0x113U) {
            size = ((uint32_t (*)(uint8_t *,uint16_t))IT32_CLEAN_STATUS)(response,value);
        } else
#endif
#ifdef IT32_FILM_IDLE_DIAG
        if (value == 0x112U || value == 0x113U) {
            size = ((uint32_t (*)(uint8_t *,uint16_t))IT32_CLEAN_STATUS)(response,value);
        } else
#endif
        if (value == 0x111U) {
            const uint32_t mask = irq_lock();
            const uint32_t info[4] = { 0x31315446U, 0x00100001U, POWER_LAST, POWER_DOCK };
            irq_restore(mask);
            copy_bytes(response, (const volatile uint8_t *)info, sizeof(info));
            size = sizeof(info);
        } else
#endif
#endif
#ifdef IT32_FILM_DOCK_SCREEN
        if (value == 0x110U) {
            size = dock_info(response);
        } else
#endif
#ifdef IT32_FILM_X5_BOOT
        if (value == 0x107U) {
            size = it32_film_x5_boot_read(response);
        } else
#endif
#ifdef IT32_FILM_TRACE
        if (value >= 0x100U) {
            size = it32_film_trace_read(response, value);
        } else
#endif
        {
            size = it32_film_meter_read(response, value);
        }
        if (size && size <= sizeof(response)) send_data(response, (uint16_t)size, length);
        else stall();
    } else {
        stall();
    }
}

static void reset_control(void)
{
    STATE->control_phase = WAIT_SETUP;
    STATE->configured = 0U;
    USB_DCTL &= ~1U;
    USB_GRSTCTL = (1U << 5U);
    for (uint32_t count = 0; count < 4000U && (USB_GRSTCTL & (1U << 5U)); ++count) {}
    USB_DIEPINT = 0xFFU;
    USB_DOEPINT = 0xFFU;
    USB_DAINT = 0xFFFFFFFFU;
    USB_DAINTMSK = 0x00010001U;
    USB_DOEPMSK = 0x09U;
    USB_DIEPMSK = 0x01U;
    USB_DCFG &= ~0x07F0U;
    USB_DIEPCTL = 0U;
    arm_setup();
}

static __attribute__((noinline)) void drain_rx(void)
{
    for (uint32_t count = 0; count < 32U && (USB_GINTSTS & USB_RX_PENDING); ++count) {
        uint32_t status = USB_GRXSTSP;
        uint32_t length = (status >> 4U) & 0x7FFU;
        uint32_t kind = (status >> 17U) & 0x0FU;
        if (!(status & 0x0FU) && kind == 6U && length == 8U) {
            for (unsigned int offset = 0; offset < 8U; offset += 4U) {
                uint32_t word = USB_FIFO0;
                for (unsigned int byte = 0; byte < 4U; ++byte) {
                    STATE->setup[offset + byte] = (uint8_t)(word >> (8U * byte));
                }
            }
        } else {
            for (uint32_t words = (length + 3U) >> 2U; words; --words) (void)USB_FIFO0;
        }
    }
}

void it32_film_usb_irq(void)
{
    uint32_t pending = USB_GINTSTS & USB_GINTMSK;
    if (pending & USB_RESET) {
        reset_control();
        USB_GINTSTS = USB_RESET;
        return;
    }
    if (pending & USB_ENUM_DONE) {
        USB_DCTL |= 1U << 8U;
        USB_GUSBCFG = (USB_GUSBCFG & ~0x3C00U) | (5U << 10U);
        arm_setup();
        USB_GINTSTS = USB_ENUM_DONE;
    }
    if (pending & USB_RX_PENDING) drain_rx();
    uint32_t endpoints = USB_DAINT & USB_DAINTMSK;
    uint32_t endpoint_out = USB_DOEPINT;
    if ((endpoints & 1U) && (pending & USB_IN_PENDING)) {
        uint32_t in = USB_DIEPINT;
        USB_DIEPINT = in;
        if ((in & 1U) && !(endpoint_out & 8U)) {
            if (STATE->control_phase == SEND_DATA) {
                arm_status_out();
            } else if (STATE->control_phase == SEND_TERMINATOR) {
                STATE->control_phase = SEND_DATA;
                transmit(0, 0);
            } else if (STATE->control_phase == SEND_STATUS) {
                STATE->control_phase = WAIT_SETUP;
                arm_setup();
            }
        }
    }
    if ((pending & USB_OUT_PENDING) && (endpoints & (1U << 16U)) && endpoint_out) {
        USB_DOEPINT = endpoint_out;
        if (endpoint_out & 8U) {
            handle_setup();
        } else if ((endpoint_out & 1U) && STATE->control_phase == WAIT_STATUS_OUT) {
            STATE->control_phase = WAIT_SETUP;
            arm_setup();
        }
    }
}

static void claim_pins(void)
{
    STATE->saved_mode = GPIOA_MODER & PHY_PIN_CONFIG;
    STATE->saved_type = GPIOA_OTYPER & PHY_PINS;
    STATE->saved_speed = GPIOA_OSPEEDR & PHY_PIN_CONFIG;
    STATE->saved_pull = GPIOA_PUPDR & PHY_PIN_CONFIG;
    STATE->saved_alternate = GPIOA_AFH & PHY_AF_CONFIG;
    GPIOA_AFH = (GPIOA_AFH & ~PHY_AF_CONFIG) | (10U << 12U) | (10U << 16U);
    GPIOA_OTYPER &= ~PHY_PINS;
    GPIOA_OSPEEDR |= PHY_PIN_CONFIG;
    GPIOA_PUPDR &= ~PHY_PIN_CONFIG;
    GPIOA_MODER = (GPIOA_MODER & ~PHY_PIN_CONFIG) | (2U << 22U) | (2U << 24U);
    STATE->pins_claimed = 1;
}

static void detach(uint32_t retry)
{
    NVIC_ICER2 = USB_IRQ;
    if (STATE->pins_claimed) {
        USB_DCTL |= SOFT_DISCONNECT;
        USB_GINTMSK = 0U;
        USB_GAHBCFG = 0U;
        GPIOA_MODER = (GPIOA_MODER & ~PHY_PIN_CONFIG) | STATE->saved_mode;
        GPIOA_OTYPER = (GPIOA_OTYPER & ~PHY_PINS) | STATE->saved_type;
        GPIOA_OSPEEDR = (GPIOA_OSPEEDR & ~PHY_PIN_CONFIG) | STATE->saved_speed;
        GPIOA_PUPDR = (GPIOA_PUPDR & ~PHY_PIN_CONFIG) | STATE->saved_pull;
        GPIOA_AFH = (GPIOA_AFH & ~PHY_AF_CONFIG) | STATE->saved_alternate;
        RCC_AHB2ENR = (RCC_AHB2ENR & ~USB_CLOCK) | STATE->saved_usb_clock;
        STATE->pins_claimed = 0;
    }
    RCU_ADDCTL = (RCU_ADDCTL & ~USB_CLOCK_SOURCE_MASK) | STATE->saved_clock_source;
    NVIC_ICPR2 = USB_IRQ;
    STATE->configured = 0;
    STATE->deadline = retry;
    STATE->link_phase = DISCONNECTED;
}

static int initialize_core(void)
{
    USB_GAHBCFG = 0U;
    USB_PCGCCTL = 0U;
    USB_GUSBCFG |= 1U << 6U;
    for (uint32_t count = 0; count < 10000U && !(USB_GRSTCTL & (1U << 31U)); ++count) {}
    if (!(USB_GRSTCTL & (1U << 31U))) return 0;
    USB_GRSTCTL = 1U;
    for (uint32_t count = 0; count < 10000U && (USB_GRSTCTL & 1U); ++count) {}
    return !(USB_GRSTCTL & 1U);
}

static int flush_fifo(uint32_t command)
{
    USB_GRSTCTL = command;
    for (uint32_t count = 0; count < 10000U && (USB_GRSTCTL & command); ++count) {}
    return !(USB_GRSTCTL & command);
}

static int make_visible(void)
{
    USB_DCFG = (USB_DCFG & ~0x00001803U) | 3U;
    USB_GRXFSIZ = 0x80U;
    USB_DIEPTXF0 = (0x40U << 16U) | 0x80U;
    if (!flush_fifo(1U << 5U) || !flush_fifo(1U << 4U)) return 0;
    reset_control();
    USB_GINTSTS = 0xFFFFFFFFU;
    USB_GINTMSK = USB_RESET | USB_ENUM_DONE | USB_RX_PENDING | USB_IN_PENDING | USB_OUT_PENDING;
    NVIC_ICPR2 = USB_IRQ;
    NVIC_USB_PRIORITY = 0xF0U;
    NVIC_ISER2 = USB_IRQ;
    USB_GAHBCFG = 1U;
    USB_DCTL &= ~SOFT_DISCONNECT;
    return 1;
}

void it32_film_usb_tick(void)
{
    uint32_t now = STOCK_MILLISECONDS;
    uint8_t phase = STATE->link_phase;
    if (GPIOH_IDR & 1U) {
        if (phase != DISCONNECTED) detach(now);
        return;
    }
    if (phase == ATTACHED) return;
    if (phase != WAIT_OSCILLATOR && (int32_t)(now - STATE->deadline) < 0) return;

    switch (phase) {
    case DISCONNECTED:
        STATE->saved_clock_source = RCU_ADDCTL & USB_CLOCK_SOURCE_MASK;
        RCU_ADDCTL |= IRC48M_ENABLE;
        STATE->deadline = now + 100U;
        STATE->link_phase = WAIT_OSCILLATOR;
        break;
    case WAIT_OSCILLATOR:
        if (RCU_ADDCTL & IRC48M_READY) {
            RCU_ADDCTL = (RCU_ADDCTL & ~3U) | 1U;
            STATE->saved_usb_clock = RCC_AHB2ENR & USB_CLOCK;
            RCC_AHB2ENR |= USB_CLOCK;
            (void)RCC_AHB2ENR;
            claim_pins();
            if (!initialize_core()) {
                detach(now + 250U);
                return;
            }
            STATE->deadline = now + 3U;
            STATE->link_phase = WAIT_CORE_RESET;
        } else if ((int32_t)(now - STATE->deadline) >= 0) {
            detach(now + 250U);
        }
        break;
    case WAIT_CORE_RESET:
        USB_DCTL |= SOFT_DISCONNECT;
        USB_GCCFG = 0x002D0000U;
        STATE->deadline = now + 20U;
        STATE->link_phase = WAIT_PHY_POWER;
        break;
    case WAIT_PHY_POWER:
        USB_GUSBCFG = (USB_GUSBCFG & ~0x60000000U) | 0x40000000U;
        STATE->deadline = now + 25U;
        STATE->link_phase = WAIT_FORCE_MODE;
        break;
    case WAIT_FORCE_MODE:
        if (make_visible()) STATE->link_phase = ATTACHED;
        else detach(now + 250U);
        break;
    default:
        detach(now + 250U);
        break;
    }
}
