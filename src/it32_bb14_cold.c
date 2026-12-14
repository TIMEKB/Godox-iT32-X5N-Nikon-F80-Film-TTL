/* RC3 addition to the pinned iT32 V1.18 square RC2. No writable globals.
 * The accessory's own loader remains the only way to accept an image.
 * We neither program the X5 directly nor modify the native readiness latch.
 */
#include <stdint.h>
#include <stdbool.h>

#define U8(a) (*(volatile uint8_t *)(a))
#define U16(a) (*(volatile uint16_t *)(a))
#define U32(a) (*(volatile uint32_t *)(a))
#define FLAGS U32(0x2001fe58)
#define BRAND U8(0x200000bc)
#define PHASE U8(0x20000a03)
#define READY U8(0x20000a4c)
#define BODY_IMAGE U8(0x20000b6c)
/* The obsolete Q probe no longer has a write path. Its first byte now
 * binds an assisted start to the single peer actually seen at the dock. */
#define ASSIST_REV U8(0x2001d184)
#define IDLE() (U8(0x20000a05)==0 && U8(0x20000a07)==0 && U8(0x2001d1ed)==0)
#define C4_COUNT U32(0x2001fd9c)
#define C4_STAGE1 U32(0x2001fda0)
#define C4_PAYLOAD U8(0x2001fdae)
#define ECHO_COUNT U32(0x2001fd94)
#define ECHO_REPLY U8(0x2001fda8)
#define ECHO_PHASE U8(0x2001fda9)
#define ECHO_REV U8(0x2001fdaa)
#define D0_COUNT U32(0x2001fdc4)
#define TRAFFIC U32(0x2001fdc0)
#define PEER U16(0x2001d182)
#define REV U8(0x2001fdf1)
#define PC_MODE U32(0x40020800)
#define PC_IN U32(0x40020810)
#define PB_IN U32(0x40020410)
#define CS (1U<<13)
#define IRQ_MASK U32(0x40013c00)
#define IRQ_RISE U32(0x40013c08)
#define IRQ_FALL U32(0x40013c0c)
#define IRQ_PENDING U32(0x40013c14)
#define FEED U32(0x2000160c)
#define CALL_VOID(a) ((void (*)(void))((a)|1U))()
#define OEM_DELAY(n) ((void (*)(uint32_t))0x08036bb9U)(n)
#define OEM_US(n) ((void (*)(uint32_t))0x08036c29U)(n)
/* The RC2 boot snapshot owns the lower 25 bits, including its wait counters.
 * Bits 25..31 are volatile per power cycle and exported on USB IN 0x107. */
#define ELIGIBLE (1U<<25)
#define OFFER (1U<<26)
#define SENT (1U<<27)
#define QUIET (1U<<28)
#define WAKE (1U<<29)
#define LATE (1U<<30)
#define BLOCKED (1U<<31)

static inline uint32_t lock(void) {
    uint32_t p;
    __asm volatile("mrs %0, primask\n cpsid i":"=r"(p)::"memory");
    return p;
}
static inline void unlock(uint32_t p) {
    __asm volatile("msr primask,%0"::"r"(p):"memory");
}
static void wait_tick(void) {
    if (FEED == 0x40003000U) U32(0x40003000) = 0xaaaaU;
    OEM_DELAY(5);
}
static bool cold(void) {
    /* Battery start, SET released, PA0 gate inactive, no loader negotiation. */
    return (FLAGS & 9U)==9U && (U32(0x40021c10)&1U) && (PC_IN&(1U<<12)) &&
           !(U32(0x40020014)&1U) && PHASE==1 && BRAND==2 && BODY_IMAGE==0x7b &&
           READY==0 && C4_COUNT==0 && U16(0x20000a10)==0;
}
static bool previous(unsigned rev) {
    return rev!=IT32_CLEAN_TARGET && (rev==0x12 || (rev>=0x14 && rev<=0x19));
}
static bool assist_peer(void) {
    const unsigned rev=REV;
    return cold() && previous(rev) && (!ASSIST_REV || ASSIST_REV==rev) &&
           PEER==((rev<<8)|1U) && ECHO_COUNT && ECHO_REPLY==0xbb &&
           ECHO_PHASE==1 && ECHO_REV==rev;
}
static bool eligible_line(void) {
    return IDLE() && (PC_MODE & (3U<<26))==0 && (PC_IN & CS) &&
           !(IRQ_PENDING & CS) && U8(0x20000b70)==0;
}

/* PC13 is also the magnetic chip select. Only pulse with the peer silent,
 * its last request completed, and the pin high in input mode. Use the OEM
 * 6/1/6 ms routine. Preserve other EXTI lines and keep the timer running. */
static bool pulse(uint32_t bit, uint32_t idle_at) {
    uint32_t p=lock();
    if (p || !assist_peer() || !eligible_line() || TRAFFIC!=idle_at || (FLAGS&bit) ||
        (bit==LATE && (PB_IN&0x8000U))) {
        unlock(p);
        return false;
    }
    uint32_t mask=IRQ_MASK&CS, rise=IRQ_RISE&CS, fall=IRQ_FALL&CS;
    IRQ_MASK &= ~CS;
    IRQ_RISE &= ~CS;
    IRQ_FALL &= ~CS;
    FLAGS |= bit;
    unlock(p);
    CALL_VOID(0x0803e6b0);
    p=lock();
    IRQ_RISE=(IRQ_RISE&~CS)|rise;
    IRQ_FALL=(IRQ_FALL&~CS)|fall;
    bool selected=mask && !(PC_IN&CS) && !(IRQ_PENDING&CS);
    IRQ_MASK=(IRQ_MASK&~CS)|mask;
    unlock(p);
    if (selected) CALL_VOID(0x080284c0);
    return true;
}

void rc3_recover(void) {
    uint32_t masked;
    __asm volatile("mrs %0,primask":"=r"(masked));
    if (masked || (FLAGS & (ELIGIBLE|OFFER|SENT|QUIET|WAKE|LATE|BLOCKED)) || !cold())
        return;
    /* A normal loader entry or a current peer always wins. A version frame
     * alone is insufficient. Wait for a real app poll, up to 400 ms. */
    for (unsigned i=0; i<80; ++i) {
        if (!cold() || (REV && !previous(REV))) return;
        if (assist_peer() && D0_COUNT && eligible_line()) break;
        wait_tick();
    }
    if (!assist_peer() || !D0_COUNT || !eligible_line() || U8(0x200009ec)!=0) return;
    uint32_t p=lock();
    if (!p && assist_peer() && eligible_line()) {
        ASSIST_REV=REV;
        FLAGS |= ELIGIBLE|OFFER;
    }
    unlock(p);
    if (!(FLAGS&ELIGIBLE)) return;
    /* USB is not required. In the next D0 response only, the status
     * assembler changes the sleep nibble before the native checksum. */
    for (unsigned i=0;i<120 && !(FLAGS&SENT) && assist_peer();++i) wait_tick();
    p=lock();
    FLAGS &= ~OFFER;
    unlock(p);
    if (!assist_peer()) return;
    if (!(FLAGS&SENT)) {FLAGS|=BLOCKED;return;}
    const uint32_t polls=D0_COUNT, traffic=TRAFFIC;
    /* Give the X5 time to finish reading the D1 frame and enter standby.
     * Do not drive the bus if polling continues or another command starts. */
    for (unsigned i=0;i<90;++i) {
        wait_tick();
        if (!assist_peer()) return;
        if (D0_COUNT!=polls || TRAFFIC!=traffic || (i>=4 && !eligible_line())) {
            FLAGS|=BLOCKED;
            return;
        }
    }
    FLAGS|=QUIET;
    const uint32_t before=ECHO_COUNT;
    if (!pulse(WAKE,traffic)) {
        if (!C4_COUNT) FLAGS|=BLOCKED;
        return;
    }
    /* A CS wake is not an attach edge. Only a new, acknowledged old peer and
     * release of PB15 to its cold pulldown qualify a late loader pulse.
     * With mere D0 resumption, hand back to the unchanged RC2 wait gate. */
    for (unsigned i=0;i<2250 && !READY && !C4_COUNT;++i) {
        if (!(i%25U) && FEED==0x40003000U) U32(0x40003000)=0xaaaaU;
        if (PHASE!=1 || BRAND!=2 || REV!=ASSIST_REV || D0_COUNT!=polls) break;
        if (ECHO_COUNT!=before && !(PB_IN&0x8000U) && eligible_line()) {
            if (pulse(LATE,TRAFFIC)) break;
        }
        OEM_US(200);
    }
}

/* An assisted boot also requires the validated, phase-1 Nikon C4 record.
 * No generated ACK, no edits to phase, brand or the sender's own gates. */
void rc3_send(void) {
    /* A repeated, valid C4 can arrive in phase 2, after the original gate
     * has already latched a valid phase-1 request. Check the cumulative
     * stage-1 record as well as the latest Nikon byte and original gates. */
    /* A fresh loader that starts with C4 may have no previous BB. An
     * already-running matching companion needs no forced reinstallation. */
    /* If a previous Nikon identity is still latched, a brand change
     * between the poll and send is not a fresh non-Nikon boot. */
    if ((BRAND==2 || (PEER & 1U) || (FLAGS & ELIGIBLE) || ASSIST_REV) &&
        (!C4_COUNT || !C4_STAGE1 || C4_PAYLOAD!=2 || BRAND!=2 ||
         READY!=1 || BODY_IMAGE!=0x7b || !U8(0x20000a53) ||
         REV==IT32_CLEAN_TARGET || (REV && (REV<2 || REV>0x19)) ||
         (ASSIST_REV && REV && REV!=ASSIST_REV))) {
        FLAGS|=BLOCKED;
        return;
    }
    CALL_VOID(0x0809d234);
}
