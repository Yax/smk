#include "k656_wireless.h"
#include "k656_link.h"
#include "k656_settings.h"
#include "kbdef.h"
#include "delay.h"
#include "user_matrix.h"
#include "report.h"
#include "usb.h"
#include "settings.h"
#include "timer.h"

// Wireless of the `default` image. Stock sequences (re/k656/NOTES.md, 5a.3 to
// 5a.9) with these simplifications:
// - USB stays on in every switch position (stock turns it off in 2.4G and
//   Bluetooth): the image is flashed over USB, and report 5 must always work.
// - No Bluetooth names (cmd 08 / 04): the module keeps its names (NOTES 12).
// - Bluetooth slots 1-3: the slot is user_settings.rf_link, saved with the LED
//   settings. No cmd 03 (its effect on the 2.4G bond is unknown), no cmd 07 (USB
//   idle sleep: not done).
// - Sleep (user_sleep.c): cmd 0B before it, one nudge after it, not stock's
//   rf_wait_ready loop.
// - Link keys (Fn + Esc / F1-F4) override the switch until it moves; pairing
//   (Fn + F1-F4 held 3 s) works in any position.
// - The factory reset of the settings (layout.c) picks slot 1 but sends no frame
//   that clears a bond: a new pairing replaces a slot's bond.
// - No modifier blanking after key frames (5a.8).
// - Key frame as stock (5a.14): 5 key slots, then a bitmap for the keys pressed
//   while the slots are full. A key stays where its press put it.
// Blocking waits as stock (its d(n) is delay_ms(n)): the key scan runs meanwhile.

// Times in ticks of the clock (smk/timer.h).
#define TICKS_SWITCH_POLL TIMER_TICKS(10)   // between two switch reads
#define SWITCH_EQUAL      10                // equal reads for a switch change (stock)
#define TICKS_BOOT        TIMER_TICKS(1200) // stock's 6 x 200 ms on the board
#define TICKS_QUERY_RF    TIMER_TICKS(100)  // status query in 2.4G / Bluetooth
#define TICKS_QUERY_USB   TIMER_TICKS(200)  // in USB
#define TICKS_DOZE        TIMER_TICKS(5000) // Bluetooth: no key frame for this long, a nudge first
#define TICKS_PAIR_HOLD   TIMER_TICKS(3000) // hold for pairing

// At the start, between rf_wait_ready and the first mode frame: stock's d(5) and
// d(30) in one (5a.5 steps 5 and 6, without the name frames between them).
#define START_WAIT_MS 35

#define K656_MODE_NONE 0xFF // sel_mode: no link key choice

#define KEY_SLOTS  5  // key codes in the cmd 02 frame
#define KEY_BITMAP 16 // bitmap bytes after them: usages 0x00-0x7F, bit 0 first

// Data bytes of the long frames; every other one has two (k656_link_short()).
#define KEY_DATA      28
#define CONSUMER_DATA 10

// Status reply (5a.3, 5a.9): BB, sum, b2, b3.
#define STATUS_HEAD           0xBB
#define STATUS_SUM(st)        (uint8_t)(0x55 - (uint8_t)((st)[2] + (st)[3]))
#define STATUS_READY(st)      ((st)[2] & 0x80)
#define STATUS_LINK_STATE(st) (((st)[3] >> 3) & 0x03)
#define STATUS_LINK_NUM(st)   (((st)[3] >> 5) & 0x03)
#define STATUS_BATTERY(st)    (uint8_t)((((st)[2] & 0x07) << 1) | ((st)[3] >> 7)) // 0-15, stock 0x102A
#define STATUS_HOST_LEDS(st)  ((st)[3] & 0x07)                                    // Num, Caps, Scroll, stock 0x105F

static uint8_t  conn_mode = K656_MODE_USB;  // where reports go; USB until the start is done
static uint8_t  sw_mode   = K656_MODE_USB;  // the debounced switch
static uint8_t  sel_mode  = K656_MODE_NONE; // link key choice, until the switch moves
static uint8_t  sw_raw, sw_equal;
static uint16_t sw_mark, query_mark, send_mark;
static bool     started;

// Status reply fields (5a.9).
static bool    rf_ready;
static uint8_t link_state;
static uint8_t battery_level = K656_BATTERY_UNKNOWN; // 0-15 after the first good reply
static uint8_t rf_host_leds;                         // b3 bits 0-2: host Num, Caps, Scroll

// Link key hold (Fn + F1-F4). While set, the status read sends no
// corrective cmd 01 (stock pair_request), up to the end of the pairing.
static bool     pair_request;
static uint8_t  pair_mode, pair_slot;
static uint16_t pair_mark;
static bool     pairing; // the last link command asked for pairing, and no connection since

static bool wake_nudge; // back from the sleep: the module sleeps until the next frame

// Bluetooth: the first frame after a pause can be lost (NOTES 16).
static bool     dozing;
static uint16_t frame_mark; // last key or consumer frame

static uint8_t bt_applied; // slot at the last link_apply()

// Pending frames: the current state, sent at the next pass until an ACK.
static bool             keys_pending, consumer_pending;
static __xdata uint8_t  keys_mods;
static __xdata uint8_t  keys_codes[KEY_SLOTS]; // filled from 0 up, no gap
static __xdata uint8_t  keys_bits[KEY_BITMAP];
static __xdata uint16_t consumer_usage;

static __xdata uint8_t status[4];

// --- frames -------------------------------------------------------------------

static bool nudge(void)
{
    return k656_link_short(BK3632_CMD_NUDGE, 0, 0);
}

// Link number of cmd 01 (and of status b3 bits 5-6). The Bluetooth slots 1-3 are
// BK3632_LINK_BT1 to BK3632_LINK_BT3.
static uint8_t mode_link(uint8_t mode)
{
    return mode == K656_MODE_BT ? user_settings.rf_link : BK3632_LINK_24G;
}

// Status read after a query (stock rf_status_read, 5a.3): a good reply sets
// the fields and may send one corrective frame; then a nudge while not ready.
static void status_read(void)
{
    k656_link_status(status);
    query_mark = timer_read();

    if (status[0] == STATUS_HEAD && status[1] == STATUS_SUM(status)) {
        rf_ready   = STATUS_READY(status);
        link_state = STATUS_LINK_STATE(status);
        if (link_state == K656_LINK_STATE_CONNECTED) {
            pairing = false;
        }
        battery_level = STATUS_BATTERY(status);
        rf_host_leds  = STATUS_HOST_LEDS(status);

        if (conn_mode == K656_MODE_USB) {
            if (link_state != K656_LINK_STATE_NONE) {
                k656_link_short(BK3632_CMD_USB_MODE, 1, 0);
            }
        } else if (!pair_request) {
            const uint8_t link_num = STATUS_LINK_NUM(status);
            const uint8_t want     = mode_link(conn_mode);
            if (link_num != want || link_state == K656_LINK_STATE_NONE) {
                k656_link_short(BK3632_CMD_LINK, 0, want);
                pairing = false;
            }
        }
    }

    if (!rf_ready) {
        delay_ms(10);
        nudge();
    }
}

static void status_exchange(void)
{
    k656_link_short(BK3632_CMD_QUERY, 0, 0); // with or without ACK, the read follows
    status_read();
}

// Stock rf_wait_ready (5a.7): up to 10 rounds.
static void wait_ready(void)
{
    for (uint8_t i = 0; i < 10; i++) {
        nudge();
        delay_ms(10);
        status_exchange();
        if (rf_ready) {
            return;
        }
        delay_ms(10);
    }
}

// Stock rf_recover (5a.7), after a key or consumer frame without ACK.
static void recover(void)
{
    for (uint8_t i = 0; i < 10; i++) {
        delay_ms(10);
        status_exchange();
        if (rf_ready) {
            return;
        }
        delay_ms(10);
        nudge();
    }
}

// Stock rf_link_set (5a.5): up to 20 rounds; cmd 01 again only without ACK
// and while not ready.
static void link_set(uint8_t pair, uint8_t link)
{
    pairing = pair;
    for (uint8_t i = 0; i < 20; i++) {
        if (k656_link_short(BK3632_CMD_LINK, pair, link)) {
            return;
        }
        nudge();
        delay_ms(10);
        k656_link_short(BK3632_CMD_QUERY, 0, 0);
        delay_ms(10);
        status_read();
        if (rf_ready) {
            return;
        }
        delay_ms(20);
    }
}

// Links the module to conn_mode, in Bluetooth on the slot of the settings.
static void link_apply(uint8_t pair)
{
    bt_applied = user_settings.rf_link;
    link_set(pair, mode_link(conn_mode));
}

// cmd 02: AA 1D 02 mods k1..k5 00 bitmap[16] 00 x5 sum.
static bool send_keys(void)
{
    k656_link_data[0] = keys_mods;
    for (uint8_t i = 0; i < KEY_SLOTS; i++) {
        k656_link_data[1 + i] = keys_codes[i];
    }
    k656_link_data[1 + KEY_SLOTS] = 0;
    for (uint8_t i = 0; i < KEY_BITMAP; i++) {
        k656_link_data[2 + KEY_SLOTS + i] = keys_bits[i];
    }
    for (uint8_t i = 2 + KEY_SLOTS + KEY_BITMAP; i < KEY_DATA; i++) {
        k656_link_data[i] = 0;
    }
    return k656_link_frame(BK3632_CMD_KEYS, KEY_DATA);
}

// cmd 05: AA 0B 05 00 x6 lo hi 00 00 sum.
static bool send_consumer(void)
{
    for (uint8_t i = 0; i < CONSUMER_DATA; i++) {
        k656_link_data[i] = 0;
    }
    k656_link_data[6] = (uint8_t)consumer_usage;
    k656_link_data[7] = (uint8_t)(consumer_usage >> 8);
    return k656_link_frame(BK3632_CMD_CONSUMER, CONSUMER_DATA);
}

// Release frames R (5a.6): an empty key frame and an empty consumer frame,
// 30 ms around each; without ACK one recover and one more try. The pending
// state is dropped.
static void keys_clear(void)
{
    for (uint8_t i = 0; i < KEY_SLOTS; i++) {
        keys_codes[i] = 0;
    }
    for (uint8_t i = 0; i < KEY_BITMAP; i++) {
        keys_bits[i] = 0;
    }
}

static void release_frames(void)
{
    keys_pending     = false;
    consumer_pending = false;
    keys_mods        = 0;
    keys_clear();
    consumer_usage = 0;

    delay_ms(30);
    if (!send_keys()) {
        recover();
        send_keys();
    }
    delay_ms(30);
    if (!send_consumer()) {
        recover();
        send_consumer();
    }
    delay_ms(30);
}

// --- sleep (user_sleep.c) ------------------------------------------------------

static bool keys_down(void)
{
    if (keys_pending || consumer_pending || keys_mods || consumer_usage) {
        return true;
    }
    for (uint8_t i = 0; i < KEY_SLOTS; i++) {
        if (keys_codes[i]) {
            return true;
        }
    }
    for (uint8_t i = 0; i < KEY_BITMAP; i++) {
        if (keys_bits[i]) {
            return true;
        }
    }
    return false;
}

// Stock 0x9571: release frames, then cmd 0B, its ACK not checked. Runs with the
// tick off: delays only, no wait on the clock.
void k656_wireless_sleep_prepare(void)
{
    if (keys_down()) {
        release_frames();
    }
    k656_link_short(BK3632_CMD_SLEEP, 0, 0);
    pairing = false;
}

// The nudge goes out at the next pass, before the debounce lets a key through.
// The clock stood still: the query count starts again.
void k656_wireless_wake(void)
{
    wake_nudge = true;
    query_mark = timer_read();
}

// --- switch and mode changes --------------------------------------------------

// (P5.5, P5.6): (0, x) 2.4G, (1, 0) Bluetooth, (1, 1) USB.
static uint8_t switch_read(void)
{
    const uint8_t p5 = P5;
    if (!(p5 & MODE_SW_A_P5_5)) {
        return K656_MODE_24G;
    }
    if (!(p5 & MODE_SW_B_P5_6)) {
        return K656_MODE_BT;
    }
    return K656_MODE_USB;
}

// Stock mode_switch_poll: 10 equal reads, 10 ms apart.
static void switch_poll(void)
{
    if (timer_elapsed(sw_mark) < TICKS_SWITCH_POLL) {
        return;
    }
    sw_mark = timer_read();

    const uint8_t raw = switch_read();
    if (raw != sw_raw) {
        sw_raw   = raw;
        sw_equal = 0;
    } else if (sw_equal < SWITCH_EQUAL) {
        if (++sw_equal == SWITCH_EQUAL && raw != sw_mode) {
            sw_mode  = raw;
            sel_mode = K656_MODE_NONE; // a switch move always decides
        }
    }
}

static uint8_t target_mode(void)
{
    return sel_mode != K656_MODE_NONE ? sel_mode : sw_mode;
}

// Empty reports for the USB host, sent before reports go to the radio: a key
// held during the change would stay down on that host (stock does the same,
// 5a.6).
static __xdata report_keyboard_t usb_rel_keys;
static __xdata report_nkro_t     usb_rel_nkro;
static __xdata report_extra_t    usb_rel_extra;

static void usb_release(void)
{
    usb_rel_nkro.report_id  = REPORT_ID_NKRO;
    usb_rel_extra.report_id = REPORT_ID_CONSUMER;
    usb_send_report(&usb_rel_keys);
    usb_send_nkro(&usb_rel_nkro);
    usb_send_extra(&usb_rel_extra);
}

// Stock mode change (5a.6), without turning USB off or on.
static void mode_change(uint8_t to)
{
    if (to == K656_MODE_USB) {
        release_frames(); // still in the wireless mode, as stock
        conn_mode = K656_MODE_USB;
        pairing   = false;
        k656_link_short(BK3632_CMD_USB_MODE, 1, 0);
        return;
    }
    if (conn_mode == K656_MODE_USB) {
        usb_release();
        k656_link_short(BK3632_CMD_USB_MODE, 0, 0);
        delay_ms(30);
    }
    conn_mode = to;
    release_frames();
    link_apply(0);
}

// Stock start (5a.5) from rf_wait_ready on, without the names.
static void start(void)
{
    started = true;
    wait_ready();
    delay_ms(START_WAIT_MS);
    if (target_mode() == K656_MODE_USB) {
        k656_link_short(BK3632_CMD_USB_MODE, 1, 0);
    } else {
        conn_mode = target_mode();
        link_apply(0);
    }
    query_mark = timer_read();
}

// --- link keys ----------------------------------------------------------------

static void select(uint8_t mode, uint8_t slot)
{
    sel_mode = mode;
    if (mode == K656_MODE_BT && slot != user_settings.rf_link) {
        user_settings.rf_link = slot;
        k656_settings_changed();
    }
}

void k656_wireless_link_press(uint8_t mode, uint8_t slot)
{
    if (mode == K656_MODE_USB || !started) {
        select(mode, slot); // no pairing on USB or before the start
        return;
    }
    pair_request = true;
    pair_mode    = mode;
    pair_slot    = slot;
    pair_mark    = timer_read();
}

// Released before 3 s: a tap, use that mode.
void k656_wireless_link_release(uint8_t mode, uint8_t slot)
{
    if (pair_request && pair_mode == mode && pair_slot == slot) {
        select(mode, slot);
    }
    pair_request = false;
}

// Held 3 s: that mode, then as stock: R, cmd 01 with the pairing flag.
static void pair_poll(void)
{
    if (!pair_request || timer_elapsed(pair_mark) < TICKS_PAIR_HOLD) {
        return;
    }
    select(pair_mode, pair_slot);
    if (conn_mode != pair_mode) {
        mode_change(pair_mode); // conn_mode = pair_mode from here on
    }
    release_frames();
    link_apply(1);
    pair_request = false;
}

// --- reports ------------------------------------------------------------------

bool k656_wireless_active(void)
{
    return conn_mode != K656_MODE_USB;
}

bool k656_wireless_keys_pending(void)
{
    return keys_pending;
}

uint8_t k656_wireless_bt_slot(void)
{
    return user_settings.rf_link;
}

uint8_t k656_wireless_mode(void)
{
    return conn_mode;
}

uint8_t k656_wireless_link_state(void)
{
    return link_state;
}

bool k656_wireless_pairing(void)
{
    return pairing;
}

uint8_t k656_wireless_battery(void)
{
    return battery_level;
}

uint8_t k656_wireless_host_leds(void)
{
    return rf_host_leds;
}

// 6-key report: only for a host in boot protocol on the cable, so not on the
// radio while kb_nkro_link() holds. Its first five keys.
void k656_wireless_send_report(__xdata report_keyboard_t *report)
{
    keys_mods = report->mods;
    keys_clear();
    for (uint8_t i = 0; i < KEY_SLOTS; i++) {
        keys_codes[i] = report->keys[i];
    }
    keys_pending = true;
}

// Brings the slots and the bitmap to the keys of the report, as stock (5a.14):
// a released key leaves its place (the slots after it move down), a new key
// takes the first free slot, or its bitmap bit when the five are used. A held
// key never moves. Usages from 0x80 on have no place in the frame.
void k656_wireless_send_nkro(__xdata report_nkro_t *report)
{
    uint8_t used = 0;

    for (uint8_t i = 0; i < KEY_SLOTS; i++) {
        const uint8_t code = keys_codes[i];
        keys_codes[i]      = 0;
        if (code && (report->bits[code >> 3] & (uint8_t)(1 << (code & 7)))) {
            keys_codes[used++] = code;
        }
    }

    for (uint8_t i = 0; i < KEY_BITMAP; i++) {
        keys_bits[i] &= report->bits[i];

        uint8_t fresh = report->bits[i] & ~keys_bits[i];
        for (uint8_t b = 0, mask = 1; fresh; b++, mask <<= 1) {
            if (!(fresh & mask)) {
                continue;
            }
            fresh &= ~mask;

            const uint8_t code = (uint8_t)(i << 3 | b);
            uint8_t       s    = 0;
            while (s < used && keys_codes[s] != code) {
                s++;
            }
            if (s < used) {
                continue; // held in a slot
            }
            if (used < KEY_SLOTS) {
                keys_codes[used++] = code;
            } else {
                keys_bits[i] |= mask;
            }
        }
    }

    keys_mods    = report->mods;
    keys_pending = true;
}

// Consumer usages only; stock sends no system usage.
void k656_wireless_send_extra(__xdata report_extra_t *report)
{
    if (report->report_id == REPORT_ID_CONSUMER) {
        consumer_usage   = report->usage;
        consumer_pending = true;
    }
}

// One frame per pass, at most one per tick (stock: one per ms). Without ACK:
// recover, and the current state goes out again at a later pass.
static void send_pending(void)
{
    if (!keys_pending && !consumer_pending) {
        return;
    }
    if (timer_read() == send_mark) {
        return;
    }
    send_mark  = timer_read();
    query_mark = send_mark; // a frame restarts the query count, as stock

    if (dozing && conn_mode == K656_MODE_BT) {
        nudge();
        delay_ms(10); // stock's gap after a nudge; an ACK does not show that the module is awake
    }
    dozing     = false;
    frame_mark = timer_read();

    if (keys_pending) {
        if (send_keys()) {
            keys_pending = false;
        } else {
            recover();
        }
    } else if (send_consumer()) {
        consumer_pending = false;
    } else {
        recover();
    }
}

// --- main loop ----------------------------------------------------------------

void k656_wireless_task(void)
{
    switch_poll();

    if (!started) {
        if (timer_read() >= TICKS_BOOT) {
            start();
        }
        return;
    }

    if (wake_nudge) {
        wake_nudge = false;
        nudge();
        dozing     = false; // that was the nudge
        frame_mark = timer_read();
    }

    // Latched: the clock wraps after 63 s.
    if (timer_elapsed(frame_mark) >= TICKS_DOZE) {
        dozing = true;
    }

    if (target_mode() != conn_mode) {
        mode_change(target_mode());
    }

    pair_poll();

    // Another slot picked while in Bluetooth.
    if (conn_mode == K656_MODE_BT && bt_applied != user_settings.rf_link) {
        release_frames();
        link_apply(0);
    }

    if (conn_mode != K656_MODE_USB) {
        send_pending();
    }

    if (timer_elapsed(query_mark) >= (conn_mode == K656_MODE_USB ? TICKS_QUERY_USB : TICKS_QUERY_RF)) {
        status_exchange();
    }
}
