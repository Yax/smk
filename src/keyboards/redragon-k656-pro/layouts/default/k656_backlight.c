#include "k656_backlight.h"
#include "k656_settings.h"
#include "k656_led_frame.h"
#include "kbdef.h"
#include "led_effect.h"
#include "settings.h"
#include "timer.h"
#include "usb.h"
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

// Backlight: smk's effects (radial, horizontal, vertical, solid) and off, painted
// into the frame of k656_tick.c a few keys per main loop pass. The settings are
// in user_settings: led_effect (FX_OFF = off), led_brightness 0-4, led_speed 0-4,
// led_color = the solid colour (k656_backlight.h). Defaults: solid, white, level
// 4, speed 2 (indicators.c).

#define HUE_STEP 17 // wheel index = hue x 17: 0, 85 and 170 are pure red, blue, green
_Static_assert(K656_HUE_WHITE * HUE_STEP == 255, "the hues must split the colour wheel evenly");

// Colour byte x level to PWM counts (scale_rgb()): scale = level x 200.
#define LEVEL_SCALE 200
_Static_assert(255 * (K656_LEVEL_MAX * LEVEL_SCALE / 256) + 255 * (K656_LEVEL_MAX * LEVEL_SCALE % 256) / 256 == LED_VALUE_MAX, "full level is not LED_VALUE_MAX");

#include LED_GEOMETRY_HEADER
_Static_assert(LED_GEOMETRY_ROWS == MATRIX_ROWS && LED_GEOMETRY_COLS == LED_SLOTS, "generated LED geometry size does not match the key matrix");

#define FRAME_TICKS TIMER_TICKS(16) // an animated frame starts at most each 16 ms
#define PAINT_KEYS  4               // positions per main loop pass

// Added to the 1/256 phase steps per tick: speed 0-4 = one turn of the wheel in
// about 16, 8, 4, 2, 1 s.
#define PHASE_INC(speed) (uint8_t)(4 << (speed))

// Rows with a key LED per column, bit n = row n.
static const uint8_t __code key_rows[LED_SLOTS] = LED_KEY_ROWS;

static bool dark; // k656_backlight_force_off()

static bool     repaint;               // a setting changed: paint a new frame
static uint8_t  paint_col = LED_SLOTS; // next position; LED_SLOTS: frame done
static uint8_t  paint_row;
static uint8_t  paint_fx = FX_OFF; // effect of this frame
static bool     paint_animated;    // it is not solid and not off
static uint16_t paint_scale;       // LEVEL_SCALE x level of this frame
static uint16_t phase;             // high byte: added to the wheel index
static uint16_t frame_mark;
static uint8_t  effect_on = FX_SOLID; // the effect Fn + numpad 0 turns back on

static uint8_t          rgb[3];
static __xdata uint16_t val[3];

// Fn held: fixed colours on the keys with an Fn function, never below level 2,
// also with the backlight off.
#define FN_LEVEL_MIN 2
static bool             fn_held;  // layout.c
static bool             paint_fn; // fn_held of this frame
static uint16_t         fn_scale;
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

// The chosen solid colours (K656_COLOR_PALETTE), in the direction of the hue
// wheel, the two whites last. Tuned on the board through a camera (2026-12-26):
// on these LEDs green is weak and blue is strong, so an even mix is not the
// colour of its name (255, 255, 255 is lavender, 0, 255, 255 is azure).
static const uint8_t __code solid_palette[][3] = {
    {255, 0, 0},     // red
    {255, 0, 130},   // pink
    {255, 110, 95},  // sakura
    {130, 0, 255},   // violet
    {0, 50, 255},    // blue
    {0, 255, 200},   // sky
    {0, 255, 80},    // aqua
    {0, 255, 0},     // green
    {255, 255, 0},   // yellow
    {255, 135, 0},   // orange
    {255, 235, 45},  // warm white
    {240, 255, 90},  // white: the tint of white paper in daylight
};
_Static_assert(sizeof(solid_palette) / 3 == K656_PALETTE_COUNT, "one colour per position of the list");
_Static_assert(K656_PALETTE_COUNT - 1 <= K656_COLOR_POS_MASK && K656_HUE_WHITE <= K656_COLOR_POS_MASK, "a position does not fit in led_color");

#ifdef PALETTE_LAB_ENABLE
// Palette lab (image `lab` only): the host sets LED colours, to tune the colour
// list with a camera. A feature report with the ID of the ISP report: LAB_CMD, r,
// g, b, column. Column 0-18 = that LED column in r, g, b; the LAB_ values below
// are commands. While the lab is on, its colours replace the effect. Host side:
// scripts/palette/ in the project root.
#define LAB_CMD 0x4C
enum {
    LAB_LED_COLOR = 0xFC, // led_color = r as a key sets it: solid, saved, lab off
    LAB_LEVEL,            // brightness level r, not saved
    LAB_OFF,              // back to the settings
    LAB_ALL,              // every column in r, g, b
};
static __xdata uint8_t lab_cmd[4]; // r, g, b, column: from the USB interrupt
static volatile bool   lab_pending;
static bool            lab_on;
static __xdata uint8_t lab_rgb[LED_SLOTS][3];

// USB interrupt: keeps the command for lab_task().
void usb_palette_lab_report(const __xdata uint8_t *data, uint8_t len)
{
    if (len == 1 + sizeof(lab_cmd) && data[0] == LAB_CMD) {
        lab_cmd[0]  = data[1];
        lab_cmd[1]  = data[2];
        lab_cmd[2]  = data[3];
        lab_cmd[3]  = data[4];
        lab_pending = true;
    }
}

static void lab_task(void)
{
    uint8_t r, g, b, column;

    if (!lab_pending) {
        return;
    }
    lab_pending = false;
    r           = lab_cmd[0];
    g           = lab_cmd[1];
    b           = lab_cmd[2];
    column      = lab_cmd[3];

    if (column == LAB_LED_COLOR) {
        if (k656_backlight_color_valid(r)) {
            user_settings.led_color  = r;
            user_settings.led_effect = FX_SOLID;
            lab_on                   = false;
            k656_settings_changed();
        }
        return;
    }
    if (column == LAB_OFF) {
        lab_on = false;
    } else if (column == LAB_LEVEL) {
        if (r <= K656_LEVEL_MAX) {
            user_settings.led_brightness = r;
        }
    } else {
        for (uint8_t c = 0; c < LED_SLOTS; c++) {
            if (column == LAB_ALL || column == c) {
                lab_rgb[c][0] = r;
                lab_rgb[c][1] = g;
                lab_rgb[c][2] = b;
            }
        }
        lab_on = true;
    }
    repaint = true;
}
#endif

// Each colour byte x scale / 256. Two 8 x 8 bit multiplies: a 16 x 16 one is slow.
static void scale_rgb(const uint8_t *colour, uint16_t scale, __xdata uint16_t *out)
{
    const uint8_t scale_high = (uint8_t)(scale >> 8);
    const uint8_t scale_low  = (uint8_t)scale;

    for (uint8_t c = 0; c < 3; c++) {
        const uint8_t  x    = colour[c];
        const uint16_t high = x * scale_high;
        const uint16_t low  = x * scale_low;

        out[c] = high + (uint8_t)(low >> 8);
    }
}

// Last position of the set of this led_color.
static uint8_t set_last(uint8_t colour)
{
    return colour & K656_COLOR_PALETTE ? K656_PALETTE_COUNT - 1 : K656_HUE_WHITE;
}

bool k656_backlight_color_valid(uint8_t colour)
{
    return colour <= (K656_COLOR_PALETTE | K656_COLOR_POS_MASK) && (colour & K656_COLOR_POS_MASK) <= set_last(colour);
}

// led_color to R, G, B.
static void solid_rgb(uint8_t colour, uint8_t *out)
{
    const uint8_t n = colour & K656_COLOR_POS_MASK;

    if (colour & K656_COLOR_PALETTE) {
        memcpy(out, solid_palette[n], 3);
    } else if (n == K656_HUE_WHITE) {
        out[0] = out[1] = out[2] = 255;
    } else {
        led_color_wheel((uint8_t)(n * HUE_STEP), out);
    }
}

// led_color one position up or down in its set, wrapping.
static uint8_t solid_step(uint8_t colour, bool up)
{
    const uint8_t set  = colour & K656_COLOR_PALETTE;
    const uint8_t last = set_last(colour);
    uint8_t       n    = colour & K656_COLOR_POS_MASK;

    if (up) {
        n = n < last ? (uint8_t)(n + 1) : 0;
    } else {
        n = n ? (uint8_t)(n - 1) : last;
    }
    return set | n;
}

static void fn_val_set(uint8_t f)
{
    uint8_t fn_rgb[3];

    if (f == FN_LED_DARK) {
        fn_rgb[0] = fn_rgb[1] = fn_rgb[2] = 0;
    } else if (f == FN_LED_HUE_UP || f == FN_LED_HUE_DN) {
        solid_rgb(solid_step(user_settings.led_color, f == FN_LED_HUE_UP), fn_rgb);
    } else {
        memcpy(fn_rgb, fn_palette[f - FN_LED_RED], 3);
    }
    scale_rgb(fn_rgb, fn_scale, fn_val);
}

static void paint_start(void)
{
    const uint16_t t = timer_read();

    phase += (uint16_t)(t - frame_mark) * PHASE_INC(user_settings.led_speed);
    frame_mark = t;

    repaint     = false;
    paint_col   = 0;
    paint_row   = 0;
    paint_fx    = dark ? FX_OFF : user_settings.led_effect;
    paint_scale = (uint16_t)user_settings.led_brightness * LEVEL_SCALE;
    paint_fn    = fn_held;
    fn_scale    = user_settings.led_brightness > FN_LEVEL_MIN ? paint_scale : FN_LEVEL_MIN * LEVEL_SCALE;

    paint_animated = paint_fx != FX_SOLID && paint_fx != FX_OFF;
    if (!paint_animated) { // one colour for all keys
        if (paint_fx == FX_OFF) {
            rgb[0] = rgb[1] = rgb[2] = 0;
        } else {
            solid_rgb(user_settings.led_color, rgb);
        }
        scale_rgb(rgb, paint_scale, val);
    }
}

static void paint_one(void)
{
    if (key_rows[paint_col] & (uint8_t)(1 << paint_row)) {
        const uint8_t f = paint_fn ? k656_fn_key_color(paint_col, paint_row) : FN_LED_NONE;

        if (f != FN_LED_NONE) {
            fn_val_set(f);
            k656_led_write(paint_col, paint_row, fn_val);
        } else {
#ifdef PALETTE_LAB_ENABLE
            if (lab_on) {
                rgb[0] = lab_rgb[paint_col][0];
                rgb[1] = lab_rgb[paint_col][1];
                rgb[2] = lab_rgb[paint_col][2];
                scale_rgb(rgb, paint_scale, val);
            } else
#endif
            if (paint_animated) {
                led_color_wheel(led_effect_index((led_effect_t)paint_fx, paint_row, paint_col, (uint8_t)(phase >> 8)), rgb);
                scale_rgb(rgb, paint_scale, val);
            }
            k656_led_write(paint_col, paint_row, val);
        }
    }
    if (++paint_row >= MATRIX_ROWS) {
        paint_row = 0;
        paint_col++;
    }
}

void k656_backlight_task(void)
{
#ifdef PALETTE_LAB_ENABLE
    lab_task();
#endif
    if (paint_col >= LED_SLOTS) {
        if (!repaint && (!paint_animated || timer_elapsed(frame_mark) < FRAME_TICKS)) {
            return;
        }
        paint_start();
    }
    for (uint8_t i = 0; i < PAINT_KEYS && paint_col < LED_SLOTS; i++) {
        paint_one();
    }
}

void k656_backlight_fn(bool held)
{
    fn_held = held;
    repaint = true;
}

void k656_backlight_effect(uint8_t fx)
{
    user_settings.led_effect = fx;
    k656_settings_changed();
}

void k656_backlight_solid(bool palette)
{
    const uint8_t set  = palette ? K656_COLOR_PALETTE : 0;
    const uint8_t last = set_last(set);
    const uint8_t n    = user_settings.led_color & K656_COLOR_POS_MASK;

    user_settings.led_color  = set | (n < last ? n : last);
    user_settings.led_effect = FX_SOLID;
    k656_settings_changed();
}

void k656_backlight_toggle(void)
{
    if (user_settings.led_effect < FX_OFF) {
        effect_on                = user_settings.led_effect;
        user_settings.led_effect = FX_OFF;
    } else {
        user_settings.led_effect = effect_on;
    }
    k656_settings_changed();
}

void k656_backlight_level(bool up)
{
    if (up) {
        if (user_settings.led_brightness < K656_LEVEL_MAX) {
            user_settings.led_brightness++;
        }
    } else if (user_settings.led_brightness) {
        user_settings.led_brightness--;
    }
    k656_settings_changed();
}

void k656_backlight_hue(bool up)
{
    user_settings.led_color = solid_step(user_settings.led_color, up);
    k656_settings_changed();
}

void k656_backlight_speed(bool up)
{
    if (up) {
        if (user_settings.led_speed < K656_SPEED_MAX) {
            user_settings.led_speed++;
        }
    } else if (user_settings.led_speed) {
        user_settings.led_speed--;
    }
    k656_settings_changed();
}

void k656_backlight_paint_now(void)
{
    paint_start();
    while (paint_col < LED_SLOTS) {
        paint_one();
    }
}

void k656_backlight_repaint(void)
{
    repaint = true;
}

void k656_backlight_force_off(bool off)
{
    if (off != dark) {
        dark    = off;
        repaint = true;
    }
}
