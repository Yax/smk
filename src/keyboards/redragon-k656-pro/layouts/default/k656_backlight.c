#include "k656_backlight.h"
#include "k656_settings.h"
#include "k656_led_frame.h"
#include "kbdef.h"
#include "led_effect.h"
#include "settings.h"
#include "timer.h"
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

// The chosen solid colours (K656_COLOR_PALETTE), in the order of the hue wheel,
// so a position shows about the same colour in both sets. The wheel mixes two
// channels that add up to 255; these also use the third channel (pastels) and
// uneven mixes. Chosen by eye on the board: change them freely.
static const uint8_t __code solid_palette[][3] = {
    {255, 0, 24},    // ruby
    {255, 0, 110},   // hot pink
    {255, 80, 150},  // sakura
    {220, 0, 255},   // orchid
    {150, 90, 255},  // lavender
    {100, 0, 255},   // electric violet
    {20, 40, 255},   // royal blue
    {110, 190, 255}, // ice blue
    {0, 235, 200},   // turquoise
    {70, 255, 150},  // mint
    {0, 255, 60},    // emerald
    {150, 255, 0},   // lime
    {255, 190, 0},   // gold
    {255, 100, 0},   // sunset
    {255, 70, 50},   // coral
    {255, 170, 80},  // warm white
};
_Static_assert(sizeof(solid_palette) / 3 == K656_HUE_WHITE + 1, "one colour per position");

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

// led_color to R, G, B.
static void solid_rgb(uint8_t colour, uint8_t *out)
{
    const uint8_t n = colour & K656_HUE_WHITE;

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
    return (colour & K656_COLOR_PALETTE) | ((uint8_t)(colour + (up ? 1 : K656_HUE_WHITE)) & K656_HUE_WHITE);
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
    user_settings.led_color  = (user_settings.led_color & K656_HUE_WHITE) | (palette ? K656_COLOR_PALETTE : 0);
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
