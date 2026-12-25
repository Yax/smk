#include "k656_leds.h"
#include "k656_settings.h"
#include "k656_wireless.h"
#include "kbdef.h"
#include "keyboard.h"
#include "led_effect.h"
#include "indicators.h"
#include "settings.h"
#include "tick.h"
#include "watchdog.h"
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

// Backlight: smk's effects (radial, horizontal, vertical, solid) and off, painted
// into the frame of indicators.c a few keys per main loop pass. The settings are
// in user_settings: led_effect (FX_OFF = off), led_brightness 0-4, led_speed 0-4,
// led_color 0-14 = hue, 15 = white. Defaults: solid, white, level 4, speed 2.
//
// Settings save, as the K530: an LED key starts a wait of 5 s and each later LED
// key starts it again. At its end the main loop saves (one erase and write of
// the settings sector, settings_task()), only if the settings differ from the
// record in flash. Nothing else writes flash. A power loss in the wait loses the
// change.
//
// Indicators as stock (re/k656/NOTES.md 13), one pass each 10 ms. Left out:
// the start animation, the Caps / Num acknowledge blinks, record mode, and the
// "level 0 for 2 s" sleep rule (low battery stays in the low-battery state).

#define LEVEL_MAX     4
#define LEVEL_DEFAULT 4

#define TICKS_PER_PASS K656_TICKS(10) // one pass: 10 counts = 9.6 ms

#define SPEED_MAX     4
#define SPEED_DEFAULT 2
#define HUES          15 // wheel index = hue x 17: 0, 85 and 170 are pure red, blue, green
#define HUE_STEP      17
#define HUE_WHITE     HUES
_Static_assert(HUES * HUE_STEP == 255, "the hues must split the colour wheel evenly");

// Colour byte x level to PWM counts: byte x scale / 256, scale = level x 200.
#define LEVEL_SCALE 200
#define VALUE(x, scale) \
    (uint16_t)((uint16_t)((uint8_t)(x) * (uint8_t)((scale) >> 8)) + (uint8_t)(((uint16_t)((uint8_t)(x) * (uint8_t)(scale))) >> 8))
_Static_assert(255 * (LEVEL_MAX * LEVEL_SCALE / 256) + 255 * (LEVEL_MAX * LEVEL_SCALE % 256) / 256 == LED_VALUE_MAX, "full level is not LED_VALUE_MAX");

#include LED_GEOMETRY_HEADER
_Static_assert(LED_GEOMETRY_ROWS == MATRIX_ROWS && LED_GEOMETRY_COLS == LED_SLOTS, "generated LED geometry size does not match the key matrix");

#define FRAME_TICKS K656_TICKS(16) // an animated frame starts at most each 16 ms
#define PAINT_KEYS  4              // positions per main loop pass

// Added to the 1/256 phase steps per tick: speed 0-4 = one turn of the wheel in
// about 16, 8, 4, 2, 1 s.
#define PHASE_INC(speed) (uint8_t)(4 << (speed))

#define SAVE_TICKS K656_TICKS(5000)
_Static_assert(5000 * 1000UL / TICK_US < 0x8000, "the save wait must stay well inside the 16-bit time base");
// The record: sector 0x76, below the app marker sector of the bootloader.
_Static_assert(FLASH_CFG_ADDR == 0xEC00 && FLASH_CFG_SIZE == 0x200 && FLASH_MARKER_ADDR == 0xEE00, "settings sector moved");

#define CABLE_EQUAL   20 // passes: 200 ms (stock 0x0181)
#define CHARGE_EQUAL  30 // passes: 300 ms (stock 0x01CC)
#define LOW_PASSES    16 // level < 3 for 160 ms: battery_low (stock 0x22D8)
#define LOW_TOGGLE    16 // red blink, toggle each 160 ms
#define FILL_STEP     20 // charging fill, one step each 200 ms
#define BLINK_PAIRING 10 // pairing started by key: toggle each 100 ms (stock's rate for link state 1)
#define BLINK_SEARCH  25 // not connected: toggle each 250 ms (stock's rate for link state 2)

#define R 1
#define G 2
#define B 4

// Rows with a key LED per column, bit n = row n.
static const uint8_t __code key_rows[LED_SLOTS] = LED_KEY_ROWS;

static bool dark; // backlight forced off (low battery)

static bool     repaint;              // a setting changed: paint a new frame
static uint8_t  paint_col, paint_row; // next position; paint_col = LED_SLOTS: frame done
static uint8_t  paint_fx;             // effect of this frame
static uint16_t paint_scale;          // LEVEL_SCALE x level of this frame
static uint16_t phase;                // high byte: added to the wheel index
static uint16_t frame_mark;
static uint8_t  effect_on; // the effect Fn + numpad 0 turns back on

static user_settings_t saved; // the settings as the flash record holds them (or the boot defaults)
static bool            save_wait;
static uint16_t        save_mark;

static uint8_t          rgb[3];
static __xdata uint16_t val[3];

// Fn held: fixed colours on the keys with an Fn function, never below level 2,
// also with the backlight off.
#define FN_LEVEL_MIN 2
static bool             fn_held;  // layout.c
static bool             paint_fn; // fn_held of this frame
static uint16_t         fn_scale;
static uint8_t          fn_rgb[3];
static __xdata uint16_t fn_val[3];

static const uint8_t __code fn_palette[][3] = {
    {255, 0, 0},     // FN_LED_RED
    {0, 255, 0},     // FN_LED_GREEN
    {0, 0, 255},     // FN_LED_BLUE
    {255, 255, 0},   // FN_LED_YELLOW
    {0, 255, 255},   // FN_LED_CYAN
    {255, 0, 255},   // FN_LED_MAGENTA
    {255, 255, 255}, // FN_LED_WHITE
    {255, 96, 0},    // FN_LED_ORANGE
};
_Static_assert(sizeof(fn_palette) / 3 == FN_LED_ORANGE - FN_LED_RED + 1, "one colour per FN_LED_ name");
_Static_assert(MATRIX_COLS == LED_SLOTS, "LED (column, row) = key (column, row)");

static uint16_t pass_mark;
static bool     cable, charging;
static uint8_t  cable_equal, charge_equal;
static bool     battery_low;
static uint8_t  low_count;
static uint8_t  fill_n, fill_count;
static bool     fill_hold;
static uint8_t  blink_count;
static bool     blink_on;
static uint8_t  conn_bits;

static uint16_t ticks_now(void)
{
    uint16_t t;
    __critical
    {
        t = k656_ticks;
    }
    return t;
}

// Each LED key ends here, and a new Bluetooth slot (wireless.c).
void k656_settings_changed(void)
{
    repaint   = true;
    save_mark = ticks_now();
    save_wait = true;
}

static void save_task(void)
{
    if (save_wait && (uint16_t)(ticks_now() - save_mark) >= SAVE_TICKS) {
        save_wait = false;
        if (memcmp(&user_settings, &saved, sizeof(saved)) != 0) {
            memcpy(&saved, &user_settings, sizeof(saved));
            settings_mark_dirty();
        }
    }
}

// Around the flash write (settings_save(), main loop; interrupts off in the
// erase, about 5 ms): all columns high, PWM and tick interrupt off.
void settings_save_pre(void)
{
    watchdog_kick(); // 64 ms in this image
    tick_pause();
}

void settings_save_post(void)
{
    tick_resume();
}

static void val_set(void)
{
    for (uint8_t c = 0; c < 3; c++) {
        val[c] = VALUE(rgb[c], paint_scale);
    }
}

static void hue_rgb(uint8_t hue, uint8_t *out)
{
    if (hue >= HUE_WHITE) {
        out[0] = out[1] = out[2] = 255;
    } else {
        led_color_wheel((uint8_t)(hue * HUE_STEP), out);
    }
}

static void fn_val_set(uint8_t f)
{
    const uint8_t hue = user_settings.led_color;

    if (f == FN_LED_DARK) {
        fn_rgb[0] = fn_rgb[1] = fn_rgb[2] = 0;
    } else if (f == FN_LED_HUE_UP) {
        hue_rgb(hue >= HUE_WHITE ? 0 : (uint8_t)(hue + 1), fn_rgb);
    } else if (f == FN_LED_HUE_DN) {
        hue_rgb(hue ? (uint8_t)(hue - 1) : HUE_WHITE, fn_rgb);
    } else {
        memcpy(fn_rgb, fn_palette[f - FN_LED_RED], 3);
    }
    for (uint8_t c = 0; c < 3; c++) {
        fn_val[c] = VALUE(fn_rgb[c], fn_scale);
    }
}

static void paint_start(void)
{
    const uint16_t t = ticks_now();

    phase += (uint16_t)(t - frame_mark) * PHASE_INC(user_settings.led_speed);
    frame_mark = t;

    repaint     = false;
    paint_col   = 0;
    paint_row   = 0;
    paint_fx    = dark ? FX_OFF : user_settings.led_effect;
    paint_scale = (uint16_t)user_settings.led_brightness * LEVEL_SCALE;
    paint_fn    = fn_held;
    fn_scale    = user_settings.led_brightness > FN_LEVEL_MIN ? paint_scale : FN_LEVEL_MIN * LEVEL_SCALE;

    if (paint_fx >= FX_SOLID) { // one colour for all keys
        if (paint_fx != FX_SOLID) {
            rgb[0] = rgb[1] = rgb[2] = 0;
        } else {
            hue_rgb(user_settings.led_color, rgb);
        }
        val_set();
    }
}

static void paint_one(void)
{
    if (key_rows[paint_col] & (uint8_t)(1 << paint_row)) {
        const uint8_t f = paint_fn ? k656_fn_led(paint_col, paint_row) : FN_LED_NONE;

        if (f != FN_LED_NONE) {
            fn_val_set(f);
            k656_led_write(paint_col, paint_row, fn_val);
        } else {
            if (paint_fx < FX_SOLID) {
                led_color_wheel(led_effect_index((led_effect_t)paint_fx, paint_row, paint_col, (uint8_t)(phase >> 8)), rgb);
                val_set();
            }
            k656_led_write(paint_col, paint_row, val);
        }
    }
    if (++paint_row >= MATRIX_ROWS) {
        paint_row = 0;
        paint_col++;
    }
}
_Static_assert(FX_SOLID == FX_COUNT - 1 && FX_OFF == FX_COUNT, "paint_start() needs the animated effects first");

static void backlight_task(void)
{
    if (paint_col >= LED_SLOTS) {
        if (!repaint && (paint_fx >= FX_SOLID || (uint16_t)(ticks_now() - frame_mark) < FRAME_TICKS)) {
            return;
        }
        paint_start();
    }
    for (uint8_t i = 0; i < PAINT_KEYS && paint_col < LED_SLOTS; i++) {
        paint_one();
    }
}

void k656_settings_factory_reset(void)
{
    indicators_apply_defaults();
    effect_on = FX_SOLID;
    k656_settings_changed();
}

void k656_led_fn(bool held)
{
    fn_held = held;
    repaint = true;
}

void k656_led_effect(uint8_t fx)
{
    user_settings.led_effect = fx;
    effect_on                = fx;
    k656_settings_changed();
}

void k656_led_toggle(void)
{
    user_settings.led_effect = user_settings.led_effect < FX_OFF ? FX_OFF : effect_on;
    k656_settings_changed();
}

void k656_led_level(bool up)
{
    if (up) {
        if (user_settings.led_brightness < LEVEL_MAX) {
            user_settings.led_brightness++;
        }
    } else if (user_settings.led_brightness) {
        user_settings.led_brightness--;
    }
    k656_settings_changed();
}

void k656_led_hue(bool up)
{
    if (up) {
        user_settings.led_color = user_settings.led_color >= HUE_WHITE ? 0 : user_settings.led_color + 1;
    } else {
        user_settings.led_color = user_settings.led_color ? user_settings.led_color - 1 : HUE_WHITE;
    }
    k656_settings_changed();
}

void k656_led_speed(bool up)
{
    if (up) {
        if (user_settings.led_speed < SPEED_MAX) {
            user_settings.led_speed++;
        }
    } else if (user_settings.led_speed) {
        user_settings.led_speed--;
    }
    k656_settings_changed();
}

// main.c, once at boot, when flash has no valid settings record.
void indicators_apply_defaults()
{
    memset(&user_settings, 0, sizeof(user_settings));
    user_settings.led_effect     = FX_SOLID;
    user_settings.led_brightness = LEVEL_DEFAULT;
    user_settings.led_speed      = SPEED_DEFAULT;
    user_settings.led_color      = HUE_WHITE;
}

// The first whole frame, all keys in one go: at boot the main loop, which paints
// the later ones, starts only after the wait for the USB host.
static void paint_first_frame(void)
{
    paint_start();
    while (paint_col < LED_SLOTS) {
        paint_one();
    }
}

// main.c, once at boot, always. This is the first point where the settings are
// known, so it also lights the backlight (paint_first_frame()).
void indicators_validate_settings()
{
    if (user_settings.led_effect > FX_OFF) {
        user_settings.led_effect = FX_SOLID;
    }
    if (user_settings.led_brightness > LEVEL_MAX) {
        user_settings.led_brightness = LEVEL_MAX;
    }
    if (user_settings.led_speed > SPEED_MAX) {
        user_settings.led_speed = SPEED_MAX;
    }
    if (user_settings.led_color > HUE_WHITE) {
        user_settings.led_color = HUE_WHITE;
    }
    memcpy(&saved, &user_settings, sizeof(saved));
    effect_on = user_settings.led_effect < FX_OFF ? user_settings.led_effect : FX_SOLID;

    paint_first_frame();
}

void k656_leds_init(void)
{
    dark         = false;
    fn_held      = false;
    save_wait    = false;
    repaint      = false;
    paint_col    = LED_SLOTS;
    paint_fx     = FX_OFF;
    phase        = 0;
    frame_mark   = 0;
    pass_mark    = 0;
    cable        = P4 & CABLE_DETECT_P4_4;
    charging     = !(P7 & CHARGE_STATUS_P7_7);
    cable_equal  = 0;
    charge_equal = 0;
    battery_low  = false;
    low_count    = 0;
    fill_n       = 1;
    fill_count   = 0;
    fill_hold    = false;
    blink_count  = 0;
    blink_on     = false;
    conn_bits    = 0;

    val[0] = val[1] = val[2] = 0;
    for (uint8_t col = 0; col < LED_SLOTS; col++) {
        for (uint8_t row = 0; row < MATRIX_ROWS; row++) {
            k656_led_write(col, row, val);
        }
    }
}

// An indicator position: each colour off or at the full value.
static void indicator_write(uint8_t col, uint8_t row, uint8_t bits)
{
    static __xdata uint16_t v[3];

    v[0] = bits & R ? LED_VALUE_MAX : 0;
    v[1] = bits & G ? LED_VALUE_MAX : 0;
    v[2] = bits & B ? LED_VALUE_MAX : 0;
    k656_led_write(col, row, v);
}

// A new level after `equal` equal passes (both directions).
static bool filter(bool now, bool *state, uint8_t *count, uint8_t equal)
{
    if (now == *state) {
        *count = 0;
        return false;
    }
    if (++*count < equal) {
        return false;
    }
    *count = 0;
    *state = now;
    return true;
}

// Battery level (0-15) to LEDs 1-4. Stock has two tables that differ in the limit
// of the third LED (NOTES 13), kept here as they are.

// Without the cable: the LEDs that show the level (stock 0x2315-0x238F, 0x234E).
static uint8_t level_leds(uint8_t lvl)
{
    return lvl < 3 ? 1 : lvl < 6 ? 2 : lvl < 8 ? 3 : 4;
}

// While charging: the first step of a fill cycle (stock 0x2227-0x225C, 0x2249).
static uint8_t fill_start(uint8_t lvl)
{
    return lvl < 3 ? 1 : lvl < 6 ? 2 : lvl < 9 ? 3 : 4;
}

// Battery LEDs 1-4: B, R, G of the battery position, B of the lock position.
static void battery_show(uint8_t n, uint8_t *batt_bits, uint8_t *lock_bits)
{
    *batt_bits = (n >= 1 ? B : 0) | (n >= 2 ? R : 0) | (n >= 3 ? G : 0);
    *lock_bits = n >= 4 ? B : 0;
}

static uint8_t blink(uint8_t toggle)
{
    if (++blink_count >= toggle) {
        blink_count = 0;
        blink_on    = !blink_on;
    }
    return blink_on;
}

static void pass(void)
{
    const uint8_t lvl  = k656_wireless_battery();
    const uint8_t mode = k656_wireless_mode();
    uint8_t       n    = 0;
    uint8_t       batt_bits, lock_bits;

    if (filter(P4 & CABLE_DETECT_P4_4, &cable, &cable_equal, CABLE_EQUAL) && cable) {
        fill_n     = 1; // stock: the first cycle starts at one LED
        fill_count = 0;
        fill_hold  = false;
    }
    filter(!(P7 & CHARGE_STATUS_P7_7), &charging, &charge_equal, CHARGE_EQUAL);

    // Battery LEDs.
    if (cable && charging) {
        if (++fill_count >= FILL_STEP) {
            fill_count = 0;
            if (fill_n < 4) {
                fill_n++;
            } else if (!fill_hold) {
                fill_hold = true;
            } else {
                fill_hold = false;
                fill_n    = lvl == K656_BATTERY_UNKNOWN ? 4 : fill_start(lvl);
            }
        }
        n = fill_n;
    } else if (cable) {
        n = 4;
    } else if (lvl != K656_BATTERY_UNKNOWN) {
        n = level_leds(lvl);
    }

    // Low battery: latched until the cable is in.
    if (cable) {
        battery_low = false;
        low_count   = 0;
    } else if (!battery_low && lvl != K656_BATTERY_UNKNOWN && lvl < 3) {
        if (++low_count >= LOW_PASSES) {
            battery_low = true;
        }
    } else {
        low_count = 0;
    }
    if (dark != battery_low) {
        dark    = battery_low;
        repaint = true;
    }

    // Connection LED.
    if (battery_low) {
        conn_bits = blink(LOW_TOGGLE) ? R : 0;
    } else if (mode == K656_MODE_USB) {
        conn_bits = !cable ? 0 : charging ? R : G;
    } else {
        // Link colours as stock: 2.4G yellow, BT1 blue, BT2 cyan, BT3 pink.
        const uint8_t slot        = k656_wireless_bt_slot();
        const uint8_t colour_bits = mode == K656_MODE_24G ? (R | G) : slot == 2 ? (G | B) : slot == 3 ? (R | B) : B;
        switch (k656_wireless_link_state()) {
            case K656_LINK_STATE_PAIRING_OR_SEARCH:
            case K656_LINK_STATE_SEARCHING:
                // Not as stock (fast in state 1, slow in state 2): the module reports state 1
                // both while it looks for its host and while it pairs.
                conn_bits = blink(k656_wireless_pairing() ? BLINK_PAIRING : BLINK_SEARCH) ? colour_bits : 0;
                break;
            case K656_LINK_STATE_CONNECTED:
                conn_bits = (cable && charging) ? R : colour_bits;
                break;
            default:
                break; // K656_LINK_STATE_NONE: unchanged, as stock
        }
    }

    // Caps and Num: the host's state of the link in use.
    const uint8_t host = mode == K656_MODE_USB ? keyboard_state.led_state : k656_wireless_host_leds();

    battery_show(n, &batt_bits, &lock_bits);
    lock_bits |= (host & HOST_LED_CAPS ? R : 0) | (host & HOST_LED_NUM ? G : 0);

    indicator_write(LED_LOCK_COL, LED_LOCK_ROW, lock_bits);
    indicator_write(LED_CONN_COL, LED_CONN_ROW, conn_bits);
    indicator_write(LED_BATT_COL, LED_BATT_ROW, batt_bits);
}

void k656_leds_task(void)
{
    const uint16_t t = ticks_now();

    if ((uint16_t)(t - pass_mark) >= TICKS_PER_PASS) {
        pass_mark = t;
        pass();
    }
    backlight_task();
    save_task();
}
