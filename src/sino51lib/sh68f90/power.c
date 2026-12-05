#include "power.h"
#include "interrupts.h"
#include "watchdog.h"
#include "delay.h"
#include "usb.h"
#include "clock.h"
#include "extint.h"

#define SUSLO_POWERDOWN_KEY     0x55
#define USBIF1_BUS_EVENTS_CLEAR (uint8_t)(_SUSPIF | _SOFIF | _SETUPIF | _OW | _OVERIF)
#define USBIE1_RESUME_ARM       (uint8_t)(_PBRSTIE | _SUSPIE | _RESMIE | _SOFIA | _SETUPIE)
#define REGULATOR_SETTLE_US     500
#define USB_DP_DM_PINS          (uint8_t)(_P0_0 | _P0_1)

static volatile uint8_t int4_woke;
static uint8_t          last_wake;
static uint8_t          ien1_saved;
// uint8_t, not bool: SDCC puts a bool in bit space, which the simulator tests cannot address.
static uint8_t usb_sleep_hfon;
static uint8_t release_usb_pins_low;

uint8_t power_last_wake(void)
{
    return last_wake;
}

void power_set_usb_sleep_hfon(bool keep)
{
    usb_sleep_hfon = keep;
}

void power_set_release_usb_pins_low(bool low)
{
    release_usb_pins_low = low;
}

static void usb_park(powerdown_mode_t mode)
{
    if (mode == POWERDOWN_KEEP_USB_ALIVE) {
        USBCON |= _GOSUSP;
        return;
    }
    usb_deinit();
    if (release_usb_pins_low) {
        // stock parks D+/D- as driven-low outputs while the transceiver is off
        P0 &= ~USB_DP_DM_PINS;
        P0CR |= USB_DP_DM_PINS;
        P0PCR &= ~USB_DP_DM_PINS;
    }
}

static void clock_tree_stop(powerdown_mode_t mode)
{
    CLKCON &= ~_FS;
    PLLCON &= ~_PLLFS;
    PLLCON &= ~_PLLON;
    // a released bus needs no clock; a live one may keep the RC up like stock
    if (mode == POWERDOWN_RELEASE_USB || !usb_sleep_hfon) {
        CLKCON &= ~_HFON;
    }
}

static void wake_sources_arm(powerdown_mode_t mode)
{
    USBIE1 |= (_BOOTS | _RESMIE | _PBRSTIE);
    USBIF1 &= USBIF1_BUS_EVENTS_CLEAR;

    if (mode == POWERDOWN_KEEP_USB_ALIVE) {
        IEN1 = _EUSB;
    } else {
        IEN1 = 0;
        REGCON &= ~_REGEN;
    }
}

static void halt_until_wake(void)
{
    // The key write and PCON.PD must be consecutive instructions; nothing may
    // come between them.
    // clang-format off
    __asm
        nop
    __endasm;
    // clang-format on
    SUSLO = SUSLO_POWERDOWN_KEY;
    PCON |= _PD;
    // clang-format off
    __asm
        nop
        nop
        nop
        nop
        nop
        nop
    __endasm;
    // clang-format on
}

static void usb_resume(powerdown_mode_t mode)
{
    USBIF1 &= ~_SUSPIF;
    USBCON &= ~_GOSUSP;
    // Resume signalling is only ours to drive for a key wake on a live bus whose host allowed it
    // (SET_FEATURE(DEVICE_REMOTE_WAKEUP)); a host-resumed bus needs none.
    if (mode == POWERDOWN_KEEP_USB_ALIVE && int4_woke && usb_remote_wakeup_enabled()) {
        USBCON |= _WKUP;
    }
    int4_woke = 0;

    if (mode == POWERDOWN_KEEP_USB_ALIVE) {
        USBIE1        = USBIE1_RESUME_ARM;
        usb_suspended = 0;
        return;
    }

    if (release_usb_pins_low) {
        P0CR &= ~USB_DP_DM_PINS;
        P0PCR &= ~USB_DP_DM_PINS;
    }
    REGCON |= _REGEN;
    delay_us(REGULATOR_SETTLE_US);
    usb_init();
}

void power_enter_powerdown(powerdown_mode_t mode)
{
    // wake_sources_arm() overwrites IEN1; the board's other interrupts (e.g. a PWM time base) must come back.
    ien1_saved = IEN1;

    usb_park(mode);
    clock_tree_stop(mode);
    wake_sources_arm(mode);

    watchdog_kick();
    // int4_woke is not cleared here: the board armed INT4 before this call, and a key seen since
    // then is the wake. usb_resume() clears it after every sleep, so it is 0 at the arm.
    usb_wake_events = 0;

    // A key seen during entry is the wake: halting would wait for the next edge. INT4 stays enabled
    // until after the halt, so a key that comes between this check and PD runs the ISR and PD is
    // still entered with INT4 armed. With a level trigger a held key wakes the core at once; with
    // an edge trigger that edge is used up, and the next edge (next press, or the release for
    // both edges) wakes it.
    if (!int4_woke) {
        halt_until_wake();
    }
    // one-shot from here: with a level trigger a held key would re-enter the ISR without end
    EX4 = 0;
    clock_wake_restart();
    last_wake = (int4_woke ? POWER_WAKE_INT4 : 0) | usb_wake_events;
    usb_resume(mode);

    IEN1 = ien1_saved | _EUSB;
}

void int4_interrupt_handler(void) __interrupt(_INT_INT4)
{
    // EX4 stays set: clearing it here could leave the core in PD with no key wake (see power_enter_powerdown).
    extint_wake_clear();
    int4_woke = 1;
}
