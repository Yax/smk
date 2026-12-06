#include "dump.h"
#include "kbdef.h"
#include "k530_wireless.h"
#include "k530_sleep.h"
#include "layout.h"
#include "report.h"
#include "settings.h"
#include "keycodes.h"
#include <stdint.h>

// State dump: the keyboard types its own state as text into the focused
// window, on any transport. Format rules:
// - every line starts with "# ", so a shell that has the focus runs nothing;
// - only lowercase letters, digits, '=', space and '#': these read the same
//   on US and Polish (programmer) layouts;
// - numbers are hex, two digits.
//
//   # smk k530 default
//   # tr=2 link=02 k1=02 cable=0 boost=1
//   # bat=09 low=0
//   # layers=01 fx=03 bri=80 spd=04 hue=00 saved=1
//   # sleeps=12 wake=01
//
// tr: 1 USB, 2 wireless. link, k1: 00 2.4G, 01 BT1, 02 BT2, ff none (link: the
// one sent to the BK3632; k1: the switch). bat: the last battery reading (LPD
// level, indicators.c), ff = none since power-on. low: low-battery mode.
// layers: layer_state. sleeps, wake: k530_sleep_state count and wake source.

// One step = a press or a release. 16 scans (~15 ms) is longer than the
// longest wireless frame slot (11 scans on Bluetooth, wireless.c), so the
// two-entry key queue there never drops a step.
#define DUMP_STEP_SCANS 16

#define DUMP_MAX 160

#define ST_IDLE 0
#define ST_WAIT 1 // waiting for every key to be up
#define ST_TYPE 2

extern uint8_t wl_transport, wl_link, wl_k1_link; // wireless.c
extern uint8_t bat_last_k;                        // indicators.c
bool           indicators_low_battery(void);
bool           indicators_settings_saved(void);

static __xdata char buf[DUMP_MAX];
static uint8_t      len, pos;
static uint8_t      state;
static uint8_t      held; // keys down now
static uint8_t      mark; // k530_scan_count at the last step
static bool         down; // buf[pos] is pressed

static void put(char c)
{
    if (len < DUMP_MAX) {
        buf[len++] = c;
    }
}

static void put_str(const char *s)
{
    while (*s) {
        put(*s++);
    }
}

static void put_nibble(uint8_t v)
{
    put((char)(v < 10 ? '0' + v : 'a' + v - 10));
}

// " name=xx"
static void put_hex(const char *name, uint8_t v)
{
    put_str(name);
    put_nibble(v >> 4);
    put_nibble(v & 0x0F);
}

// " name=x"
static void put_bit(const char *name, bool v)
{
    put_str(name);
    put(v ? '1' : '0');
}

void k530_dump_start(void)
{
    state = ST_WAIT;
}

// The snapshot, taken when the typing starts: no layer key is down then.
static void snapshot(void)
{
    const uint8_t p7 = P7; // as a byte (the simulator models P7.5 for byte reads only)

    len = 0;
    put_str("# smk k530 default\n");
    put_str("#");
    put_str(" tr=");
    put_nibble(wl_transport);
    put_hex(" link=", wl_link);
    put_hex(" k1=", wl_k1_link);
    put_bit(" cable=", (p7 & CABLE_DETECT_P7_5) != 0);
    put_bit(" boost=", (p7 & LDO_CTRL_P7_6) != 0);
    put_str("\n#");
    put_hex(" bat=", bat_last_k);
    put_bit(" low=", indicators_low_battery());
    put_str("\n#");
    put_hex(" layers=", layer_state);
    put_hex(" fx=", user_settings.led_effect);
    put_hex(" bri=", user_settings.led_brightness);
    put_hex(" spd=", user_settings.led_speed);
    put_hex(" hue=", user_settings.led_color);
    put_bit(" saved=", indicators_settings_saved());
    put_str("\n#");
    put_hex(" sleeps=", k530_sleep_state.count);
    put_hex(" wake=", k530_sleep_state.wake);
    put('\n');

    pos  = 0;
    down = false;
}

// The key (and Shift for '#') of one character.
static uint8_t key_of(char c)
{
    if (c >= 'a' && c <= 'z') {
        return (uint8_t)(KC_A + (c - 'a'));
    }
    if (c >= '1' && c <= '9') {
        return (uint8_t)(KC_1 + (c - '1'));
    }
    switch (c) {
        case '0':
            return KC_0;
        case '=':
            return KC_EQL;
        case '#':
            return KC_3; // with Shift
        case '\n':
            return KC_ENT;
        default:
            return KC_SPC;
    }
}

static void key_set(bool press)
{
    const char c = buf[pos];

    if (press) {
        if (c == '#') {
            add_mods(MOD_BIT(KC_LSFT));
        }
        add_key(key_of(c));
    } else {
        del_key(key_of(c));
        del_mods(MOD_BIT(KC_LSFT));
    }
    send_keyboard_report();
    down = press;
}

bool k530_dump_key(bool pressed)
{
    if (pressed) {
        held++;
        if (state == ST_TYPE) {
            if (down) {
                key_set(false);
            }
            state = ST_IDLE;
            return true;
        }
    } else if (held) {
        held--;
    }
    return false;
}

void k530_dump_task(void)
{
    if (state == ST_WAIT) {
        if (held == 0) {
            snapshot();
            state = ST_TYPE;
            mark  = k530_scan_count;
        }
        return;
    }
    if (state != ST_TYPE || (uint8_t)(k530_scan_count - mark) < DUMP_STEP_SCANS) {
        return;
    }
    mark = k530_scan_count;

    if (down) {
        key_set(false);
        if (++pos >= len) {
            state = ST_IDLE;
        }
    } else {
        key_set(true);
    }
}
