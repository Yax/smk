#include "kbdef.h"
#include "kb.h"
#include "k530_wireless.h"
#include "keyboard.h"
#include "report.h"
#include "usb.h"
#include "bk3632_tx.h"
#include "rf_controller.h" // rf_mode_t: the link numbers of cmd 0x01
#include <stdbool.h>
#include <stdint.h>

// Wired / wireless transport of the `default` image. The BK3632 on this board
// never answers (no status, no ACK), so everything here is one-way, as in the
// stock firmware:
//
// - Every WL_POLL_SLOTS frame slots the transport is decided: USB while the
//   cable is in (P7.5) and the host sent a SOF since the last poll; else
//   wireless on the selected link, a new K1 value counting after two equal reads.
//   Selected link: the Fn2 + 1/2/3 choice (RAM only) if there is one, else K1;
//   a new K1 value drops the choice.
//   A frame goes out only on a change: USB entry -> cmd 0x06 [1, 0] and the
//   host LEDs (cmd 0x07, then on each LED change); wireless entry or a new
//   link -> cmd 0x01 [0, link]. The first poll (first kb_update()) always
//   sends, because the module keeps its link across MCU resets.
// - Wireless: key reports as cmd 0x02, consumer/system as cmd 0x05, at most one
//   frame per slot. Nothing over USB then, and no key frame in USB.
// - Fn2 + Esc (RF_PAIR): WL_PAIR_FRAMES x cmd 0x01 [1, link], WL_POLL_SLOTS apart.
// - Fn2 + 1/2/3 (RF_LINK_*): select 2.4G, BT1, BT2 (k530_wireless_select()).
//
// All of it runs in the main loop (kb_update() and the kb_send_* calls of the
// key path). Frames go out through bk3632_tx_send(), which keeps interrupts off
// for the bytes only (a 32-byte key frame: ~1.4 ms).

// --- timing -----------------------------------------------------------------

// Frame slot, in key scans (K530_SCANS_SINCE, ~0.94 ms each): 8 scans = ~7.5 ms
// between two frame starts on 2.4G and in USB (stock: ~7.3 ms).
#define WL_SLOT_SCANS 8

// Bluetooth: the BK3632 drops a frame that starts less than ~7 ms after the
// end of the previous one (8-18 % lost at a 2-6 ms pause, none at 7-14 ms).
// 11 scans = ~10.3 ms between two frame starts, a pause of ~8.5 ms.
#define WL_SLOT_SCANS_BT 11

// Switch poll and pairing repeat, in slots: ~270 ms on 2.4G and in USB,
// ~370 ms on Bluetooth.
#define WL_POLL_SLOTS 36

// One frame does not put BT on air: 12 frames, ~3.0 s on 2.4G, ~4.1 s on
// Bluetooth.
#define WL_PAIR_FRAMES 12

// Release resend (stock): a key frame sets the count to 5; each free slot with
// no key down counts down; at 2 the "phantom" frame (ErrorRollOver in k5), at 1
// the empty frame. So 3 and 4 slots after the last key frame (~22 and ~30 ms
// on 2.4G, ~31 and ~41 ms on Bluetooth).
#define WL_RELEASE_COUNT   5
#define WL_RELEASE_PHANTOM 2
#define WL_RELEASE_EMPTY   1

// --- BK3632 frames ------------------------------------------------------------

#define CMD_LINK     0x01 // [pairing, link]
#define CMD_KEYS     0x02 // 28 bytes
#define CMD_CONSUMER 0x05 // 10 bytes

#define KEY_PAYLOAD      28
#define KEY_SLOTS        5    // payload bytes 1-5 (byte 6 is dropped by the module)
#define KEY_MAP_OFFSET   7    // payload bytes 7-20: usages 0x00-0x6F
#define KEY_MAP_BYTES    14
#define KEY_MAP_USAGES   (KEY_MAP_BYTES * 8)
#define KC_ERROR_ROLLOVER 0x01

#define CONSUMER_PAYLOAD 10

// --- state --------------------------------------------------------------------

#define TRANSPORT_NONE     0 // before the first poll
#define TRANSPORT_USB      1
#define TRANSPORT_WIRELESS 2

#define LINK_NONE 0xFF // no valid K1 reading yet

#define HOST_LEDS_MASK 0x07 // bit 0 Num, bit 1 Caps, bit 2 Scroll
#define HOST_LEDS_NONE 0xA5 // never a masked LED byte: forces the next send

// Not static: the state dump reads the first three, the tests all of them.
uint8_t wl_transport = TRANSPORT_NONE;
uint8_t wl_link      = LINK_NONE; // link sent with cmd 0x01 (LINK_NONE: none since USB/boot)
uint8_t wl_k1_link   = LINK_NONE; // accepted K1 link
uint8_t wl_sel_link  = LINK_NONE; // Fn2 + 1/2/3 choice (LINK_NONE: K1 decides)
uint8_t wl_poll_left;             // slots to the next poll
uint8_t wl_pair_left;             // pairing frames still to send
uint8_t wl_pair_wait;             // slots to the next pairing frame
uint8_t wl_release_count;

static uint8_t k1_raw_prev; // last raw K1 reading (two equal reads accept it)
static uint8_t slot_mark;   // k530_scan_count at the last slot
static bool    polled;

static __xdata uint8_t sent_leds = HOST_LEDS_NONE;

// Keyboard state to send: modifiers + a bitmap of every key usage. Two
// entries: the oldest unsent state and the latest; a third change overwrites
// the latest. So a press and release in one slot (a fast tap) both go out.
typedef struct {
    uint8_t mods;
    uint8_t bits[32];
} wl_keys_t;

static __xdata wl_keys_t kb_queue[2];
static uint8_t           kb_queued;
static bool              kb_last_empty = true; // last key frame had no key and no modifier

// Placement of the keys in the last key frame: a key keeps its place (slot or
// bitmap) until it is released, so a key never moves between the module's boot
// report and its bitmap report (the module does not de-duplicate).
static __xdata uint8_t key_slots[KEY_SLOTS];
static __xdata uint8_t key_map[KEY_MAP_BYTES];

// Consumer/system: the current usages, and up to 4 unsent snapshots (a full
// queue overwrites its last entry, so a press and its release both go out).
#define EXTRA_QUEUE 4
typedef struct {
    uint16_t consumer;
    uint16_t system;
} wl_extra_t;

static __xdata wl_extra_t extra_now;
static __xdata wl_extra_t extra_queue[EXTRA_QUEUE];
static uint8_t            extra_queued;

static __xdata uint8_t payload[KEY_PAYLOAD];

// --- frames -------------------------------------------------------------------

static void send_link(uint8_t pairing, uint8_t link)
{
    payload[0] = pairing;
    payload[1] = link;
    bk3632_tx_frame(CMD_LINK, payload, 2);
}

static void payload_clear(uint8_t n)
{
    for (uint8_t i = 0; i < n; i++) {
        payload[i] = 0;
    }
}

#define BIT_SET(map, u)   ((map)[(u) >> 3] & (uint8_t)(1 << ((u) & 7)))
#define BIT_ON(map, u)    ((map)[(u) >> 3] |= (uint8_t)(1 << ((u) & 7)))

// One key frame for state k: the first five keys in the slots (bytes 1-5), any
// further key in the bitmap (bytes 7-20); each key in one place only. A key
// above 0x6F has no bitmap bit: it goes out only if a slot is free.
static void send_keys(__xdata wl_keys_t *k)
{
    uint8_t n = 0;

    // Keep the slots of the keys still down, in order.
    for (uint8_t s = 0; s < KEY_SLOTS; s++) {
        const uint8_t u = key_slots[s];
        key_slots[s]    = 0;
        if (u && BIT_SET(k->bits, u)) {
            key_slots[n++] = u;
        }
    }

    payload_clear(KEY_PAYLOAD);

    for (uint8_t i = 0; i < sizeof(k->bits); i++) {
        const uint8_t b = k->bits[i];
        if (!b) {
            continue;
        }
        for (uint8_t j = 0; j < 8; j++) {
            if (!(b & (uint8_t)(1 << j))) {
                continue;
            }
            const uint8_t u = (uint8_t)(i << 3 | j);
            if (u == 0) {
                continue;
            }

            bool in_slot = false;
            for (uint8_t s = 0; s < n; s++) {
                if (key_slots[s] == u) {
                    in_slot = true;
                }
            }
            if (in_slot) {
                continue;
            }

            uint8_t *map = &payload[KEY_MAP_OFFSET];
            if (u < KEY_MAP_USAGES && BIT_SET(key_map, u)) {
                BIT_ON(map, u); // was in the bitmap: stays there
            } else if (n < KEY_SLOTS) {
                key_slots[n++] = u;
            } else if (u < KEY_MAP_USAGES) {
                BIT_ON(map, u);
            }
        }
    }

    payload[0]    = k->mods;
    kb_last_empty = (k->mods == 0);
    for (uint8_t s = 0; s < KEY_SLOTS; s++) {
        payload[1 + s] = key_slots[s];
        if (key_slots[s]) {
            kb_last_empty = false;
        }
    }
    for (uint8_t i = 0; i < KEY_MAP_BYTES; i++) {
        key_map[i] = payload[KEY_MAP_OFFSET + i];
        if (key_map[i]) {
            kb_last_empty = false;
        }
    }

    bk3632_tx_frame(CMD_KEYS, payload, KEY_PAYLOAD);
}

// Phantom (ErrorRollOver in k5) or empty key frame; the placement state is
// already empty (only sent after a frame with no key).
static void send_release(bool phantom)
{
    payload_clear(KEY_PAYLOAD);
    if (phantom) {
        payload[KEY_SLOTS] = KC_ERROR_ROLLOVER;
    }
    bk3632_tx_frame(CMD_KEYS, payload, KEY_PAYLOAD);
}

// cmd 0x05 [0, 0, 0, 0, 0, 1, consumer lo, hi, system lo, hi]; all zero =
// release. The consumer usage works on the dongle; the system usage in bytes
// 8-9 follows smk's rf_send_consumer_system and is untested on this module.
static void send_extra(__xdata wl_extra_t *e)
{
    payload_clear(CONSUMER_PAYLOAD);
    if (e->consumer || e->system) {
        payload[5] = 1;
        payload[6] = (uint8_t)e->consumer;
        payload[7] = (uint8_t)(e->consumer >> 8);
        payload[8] = (uint8_t)e->system;
        payload[9] = (uint8_t)(e->system >> 8);
    }
    bk3632_tx_frame(CMD_CONSUMER, payload, CONSUMER_PAYLOAD);
}

// --- report entry points (kb.c, wireless transport only) ------------------------

bool k530_wireless_active(void)
{
    return wl_transport == TRANSPORT_WIRELESS;
}

static __xdata wl_keys_t *kb_queue_slot(void)
{
    if (kb_queued < 2) {
        kb_queued++;
    }
    return &kb_queue[kb_queued - 1];
}

void k530_wireless_send_report(__xdata report_keyboard_t *report)
{
    __xdata wl_keys_t *k = kb_queue_slot();

    k->mods = report->mods;
    for (uint8_t i = 0; i < sizeof(k->bits); i++) {
        k->bits[i] = 0;
    }
    for (uint8_t i = 0; i < KEYBOARD_REPORT_KEYS; i++) {
        const uint8_t u = report->keys[i];
        if (u) {
            BIT_ON(k->bits, u);
        }
    }
}

void k530_wireless_send_nkro(__xdata report_nkro_t *report)
{
    __xdata wl_keys_t *k = kb_queue_slot();

    k->mods = report->mods;
    for (uint8_t i = 0; i < sizeof(k->bits); i++) {
        k->bits[i] = (i < NKRO_REPORT_BITS) ? report->bits[i] : 0;
    }
}

void k530_wireless_send_extra(__xdata report_extra_t *report)
{
    if (report->report_id == REPORT_ID_SYSTEM) {
        extra_now.system = report->usage;
    } else if (report->report_id == REPORT_ID_CONSUMER) {
        extra_now.consumer = report->usage;
    } else {
        return;
    }

    if (extra_queued < EXTRA_QUEUE) {
        extra_queued++;
    }
    extra_queue[extra_queued - 1] = extra_now;
}

void k530_wireless_pair(void)
{
    if (wl_transport != TRANSPORT_WIRELESS || wl_link == LINK_NONE) {
        return; // stock: nothing in USB mode
    }
    wl_pair_left = WL_PAIR_FRAMES;
    wl_pair_wait = 0; // first frame in the next slot
}

// The link wireless uses: the Fn2 + 1/2/3 choice, else K1 (LINK_NONE: none yet).
uint8_t k530_wireless_link(void)
{
    return wl_sel_link != LINK_NONE ? wl_sel_link : wl_k1_link;
}

void k530_wireless_select(uint8_t link)
{
    if (link == k530_wireless_link()) {
        return;
    }
    wl_sel_link  = link;
    wl_pair_left = 0; // stop pairing the old link
    wl_poll_left = 1; // send it at the next slot (in USB: kept for the next wireless entry)
}

// --- transport ------------------------------------------------------------------

// K1 (stock decode, pull-ups on): (P1.0, P5.6) = (1, 1) 2.4G, (1, 0) BT1,
// (0, 1) BT2, (0, 0) between positions = LINK_NONE (keep the current link).
static uint8_t k1_read(void)
{
    const bool a = P1 & MODE_SW_A_P1_0;
    const bool b = P5 & MODE_SW_B_P5_6;

    if (a && b) {
        return RF_MODE_2_4G;
    }
    if (a) {
        return RF_MODE_BT1;
    }
    if (b) {
        return RF_MODE_BT2;
    }
    return LINK_NONE;
}

static void drop_rf_queues(void)
{
    kb_queued        = 0;
    extra_queued     = 0;
    wl_pair_left     = 0;
    wl_release_count = 0;
    // The next key frame starts a fresh placement.
    for (uint8_t i = 0; i < KEY_SLOTS; i++) {
        key_slots[i] = 0;
    }
    for (uint8_t i = 0; i < KEY_MAP_BYTES; i++) {
        key_map[i] = 0;
    }
}

// --- RF sleep (user_sleep.c) ------------------------------------------------------

void k530_wireless_sleep_prepare(void)
{
    if (wl_transport != TRANSPORT_WIRELESS) {
        return;
    }
    if (!kb_last_empty) {
        send_release(false);
        kb_last_empty = true;
    }
    // extra_now stays: it is the state of the keys, sent with the next change.
    if (extra_now.consumer || extra_now.system) {
        payload_clear(CONSUMER_PAYLOAD);
        bk3632_tx_frame(CMD_CONSUMER, payload, CONSUMER_PAYLOAD);
    }
    drop_rf_queues();
}

void k530_wireless_wake(void)
{
    (void)usb_take_sof(); // a SOF from before the sleep says nothing about the host now
    wl_poll_left = 1;     // K1 may have moved in the sleep: poll at the next slot
}

// Returns true if it sent a frame.
static bool poll(void)
{
    const uint8_t raw = k1_read();
    if (raw == k1_raw_prev && raw != LINK_NONE) {
        if (raw != wl_k1_link) {
            wl_pair_left = 0;         // the link changed: stop pairing the old one
            wl_sel_link  = LINK_NONE; // K1 moved: the switch decides again
        }
        wl_k1_link = raw;
    }
    k1_raw_prev = raw;

    const bool sof = usb_take_sof(); // always: never leave a stale SOF behind
    if (K530_CABLE_POWER() && sof) {
        if (wl_transport != TRANSPORT_USB) {
            wl_transport = TRANSPORT_USB;
            wl_link      = LINK_NONE; // leaving USB always resends cmd 0x01
            sent_leds    = HOST_LEDS_NONE;
            drop_rf_queues();
            bk3632_tx_usb_mode();
            return true;
        }
        return false;
    }

    if (wl_transport != TRANSPORT_WIRELESS) {
        wl_transport = TRANSPORT_WIRELESS;
        drop_rf_queues();
    }
    const uint8_t want = k530_wireless_link();
    if (want != LINK_NONE && want != wl_link) {
        wl_link = want;
        send_link(0, wl_link);
        return true;
    }
    return false;
}

// One frame slot of the wireless transport.
static void wireless_slot(void)
{
    if (wl_pair_left) {
        if (wl_pair_wait == 0) {
            wl_pair_left--;
            wl_pair_wait = WL_POLL_SLOTS - 1;
            send_link(1, wl_link);
            return;
        }
        wl_pair_wait--;
    }

    if (kb_queued) {
        send_keys(&kb_queue[0]);
        if (--kb_queued) {
            kb_queue[0] = kb_queue[1];
        }
        wl_release_count = WL_RELEASE_COUNT;
        return;
    }

    if (extra_queued) {
        send_extra(&extra_queue[0]);
        extra_queued--;
        for (uint8_t i = 0; i < extra_queued; i++) {
            extra_queue[i] = extra_queue[i + 1];
        }
        return;
    }

    if (wl_release_count && kb_last_empty) {
        wl_release_count--;
        if (wl_release_count == WL_RELEASE_PHANTOM) {
            send_release(true);
        } else if (wl_release_count == WL_RELEASE_EMPTY) {
            send_release(false);
        }
    }
}

void k530_wireless_task(void)
{
    bool sent = false;

    if (!polled) {
        // First pass (after usb_wait_for_enumeration()): decide at once, K1
        // read twice so a valid position counts right away.
        polled       = true;
        k1_raw_prev  = k1_read();
        slot_mark    = k530_scan_count;
        wl_poll_left = WL_POLL_SLOTS;
        sent         = poll();
    } else if (K530_SCANS_SINCE(slot_mark) >= ((wl_link == RF_MODE_BT1 || wl_link == RF_MODE_BT2) ? WL_SLOT_SCANS_BT : WL_SLOT_SCANS)) {
        slot_mark = k530_scan_count;
        if (--wl_poll_left == 0) {
            wl_poll_left = WL_POLL_SLOTS;
            sent         = poll();
        }
        if (!sent && wl_transport == TRANSPORT_WIRELESS) {
            wireless_slot();
        }
    }

    // Host lock LEDs (CAP is lit by the BK3632), USB only: in wireless the
    // host's LED state reaches the BK3632 over the radio.
    if (wl_transport == TRANSPORT_USB) {
        const uint8_t leds = keyboard_state.led_state & HOST_LEDS_MASK;
        if (leds != sent_leds) {
            sent_leds = leds;
            bk3632_tx_host_leds(leds);
        }
    }
}
