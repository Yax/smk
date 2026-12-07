#include "indicators.h"
#include "kbdef.h"
#include "pwm.h"
#include "settings.h"
#include "tick.h"
#include "keyboard.h"
#include "led_effect.h"
#include "user_matrix.h"
#include "layout.h"
#include "keycodes.h"
#include <string.h>
#ifndef RFBRIDGE_ENABLE
#    include "delay.h"
#    include "k530_sleep.h"
#endif

#ifdef RFBRIDGE_ENABLE
// The RF bridge image links this driver for its LED drain op only. It never
// writes the settings sector: the LED keys below change RAM only there.
#    define settings_mark_dirty() ((void)0)
#endif

// RGB matrix, derived from nuphy-air60's: no underglow, no battery or RF
// status. LED (row n, column c) is the LED under key (column c, row n): the
// identity map (redragon/re/NOTES.md). LED row X (the extra stock LED row 0)
// stays low and is never enabled.

// Colour plane -> sink pin of LED row n (kbdef.h RGB_R<n>R/G/B). Planes 0/1/2
// are the framebuffer's R/G/B. Stage B: if the board shows a colour wrong, fix
// the order here and nowhere else.
#define PLANE0_SINK(n) RGB_R##n##R
#define PLANE1_SINK(n) RGB_R##n##G
#define PLANE2_SINK(n) RGB_R##n##B

#define LED_ROWS MATRIX_ROWS
#define LED_COLS MATRIX_COLS

#define LED_SPEED_DEFAULT 4
#define LED_SPEED_MIN     1
#define LED_SPEED_MAX     16

#define LED_EFFECT_DEFAULT FX_SOLID

#define LED_BRIGHTNESS_DEFAULT 128
#define LED_BRIGHTNESS_STEP    32

// The layer colours are scaled by max(led_brightness, this), so a layer still
// shows at brightness 0.
#define LAYER_LED_MIN_BRIGHTNESS 64

// 8-bit framebuffer value -> column PWM DUTY2. The column PWMs run with MOD = 0
// (idle level low) and DUTY1 = 0 (user_init.c). Per the SH68F90 datasheet
// (8.2, notes 4 and 6) the pin then goes high at the start of each period and
// low again after DUTY2 counts; DUTY2 = 0 = DUTY1 gives no edge, so the pin
// stays low. The LED is lit while its column is high (stock does the same,
// redragon re/NOTES.md "Duty encoding"), so fb = 0 is off and fb = 255 is
// ~99.6 % on (period 0x0100, user_init.c).
#define LED_DUTY(v) (uint16_t)(v)

#include LED_GEOMETRY_HEADER
_Static_assert(LED_GEOMETRY_ROWS == LED_ROWS && LED_GEOMETRY_COLS == LED_COLS, "generated LED geometry size does not match the key matrix");

static uint8_t led_fb[LED_ROWS][3][LED_COLS];

static uint8_t led_row;   // LED row of this subframe (0-4)
static uint8_t led_color; // colour plane of this subframe (0-2)

static uint8_t led_phase;
static uint8_t regen_row;
static uint8_t regen_col;

static uint8_t anim_ctr;

static volatile bool render_dirty;

static uint8_t led_effect_on; // the effect LED_TOG turns back on

// Layer indication. layout.c: one R, G, B per layer of keymaps[]; {0, 0, 0} =
// the layer shows nothing.
extern const uint8_t layer_led_color[][3];
extern const uint8_t layer_led_layers;

static uint8_t       layers_seen;             // layer_state at the last check (main loop)
static uint8_t       layers_shown;            // its layers with a colour; the paint reads it
static volatile bool layers_drive;            // layers_shown != 0, set after each paint; the LED tick reads it
static uint8_t       layer_rgb[MAX_LAYER][3]; // the layer colours at the brightness of this paint
static uint8_t       regen_rgb[3];            // R, G, B of the key led_regen_one() paints
static uint8_t       layer_scale;             // brightness of the layer colours in this paint

#ifndef RFBRIDGE_ENABLE
// Keys with their own colour on a shown layer (layout.c).
extern const uint16_t key_led_keycode[];
extern const uint8_t  key_led_color[][3];
extern const uint8_t  key_led_count;
#endif

static void led_regen_one();
static bool led_set_columns();
void        led_enable_sink(void);

#ifndef RFBRIDGE_ENABLE
// Battery level (BAT_LVL key, Fn2 + B). The LPD measures VUSB, and with the
// boost off (P7.6 = 0) VUSB is the battery through a bypass (redragon
// re/NOTES.md "Battery and supply"). So: LEDs dark, boost off for a few ms,
// find the LPD level k (VUSB is in 2.40 V + 0.15 V x k .. + 0.15 V), boost
// back on, LEDs dark until the boost has settled, then a bar on keys 1 to 0.
// With cable power VUSB is the cable: all ten keys blue, no level.
#    define BAT_KEYS      10
#    define BAT_FIRST_COL 1   // key 1 (LED row 0)
#    define BAT_COLOUR    128 // fixed, so the bar shows at any LED brightness and with the LEDs off

// In LED subframes (about 1100 per second).
#    define BAT_SETTLE_TICKS 64   // about 58 ms dark: the measurement, then the boost settles (50 ms)
#    define BAT_SHOW_TICKS   3300 // about 3 s

#    define BAT_BLANK_MS      2   // boost off before the first LPD read
#    define BAT_LPD_LEVELS    16
#    define BAT_LPD_SETTLE_US 100 // datasheet 8.6: 20 us after enable, 2 us after a level switch, 30-60 us debounce

// Keys lit for LPD level k, from the discharge run of 2026-12-05 (share of
// the run time left when the blanked reading first showed k).
static const uint8_t bat_keys_of_k[] = {1, 1, 1, 1, 1, 1, 2, 4, 6, 8};

uint8_t bat_last_k = 0xFF; // the last reading (LPD level); 0xFF = none since power-on. dump.c reads it

static volatile bool bat_active; // the bar or a dark reading owns the LEDs
static volatile bool bat_bar;    // the bar shows after the lead-in; false: dark to the end (a reading only)
// Subframes left; the LED tick counts it while bat_active. Not static: the
// simulator tests shorten the wait.
uint16_t bat_ticks;

// Low-battery mode. A reading at or below BAT_LOW_K with no cable power turns
// it on: the LED effect is off and Esc pulses red (the layer colours and the
// battery bar still show). Only cable power turns it off: the voltage comes
// back up when the LEDs go dark, so a later reading must not. The readings
// come from Fn2 + B, from the start on battery, from the moment the cable
// power goes away, and from each wake out of sleep; there is no timed reading.
// 3.45-3.60 V. In the 2026-12-05 discharge run (all LEDs at full) this level
// first showed when the BK3632 reported about 75 %, with about 65 % of the run
// time left. (Level 6, 3.15-3.30 V, was about the last quarter of the time.)
#    define BAT_LOW_K 8

static uint8_t bat_sleeps_seen;       // k530_sleep_state.count at the last check
static bool    bat_read_due;          // a reading waits for the LEDs to be free
static bool    bat_cable_seen = true; // cable power at the last check; true, so a start on battery reads at once
#endif

// Outside the #ifndef: the paint and the LED tick read them; the RF bridge
// image never sets them.
#define LOW_PULSE_STEPS 48 // repaints per pulse (about 16 a second): about 3 s
#define LOW_PULSE_MIN   8
#define LOW_PULSE_STEP  8  // peak 8 + 23 x 8 = 192

static volatile bool bat_low;
static uint8_t       low_phase; // 0 .. LOW_PULSE_STEPS - 1
static uint8_t       low_red;   // Esc red of this paint

// Settings save. An LED key does not write the settings sector at once: it
// starts a wait, and each later LED key starts it again. At its end the main
// loop marks the settings dirty (one erase and write, settings_task()), and
// only if they differ from the record in flash. So a run of hue or brightness
// steps costs one flash write, and a change taken back costs none. A change
// is lost if the power goes off during the wait.
#define LED_SAVE_TICKS 5500 // LED subframes, about 5 s

static user_settings_t led_saved; // the settings as the flash record holds them (or the boot defaults)
static volatile bool   led_save_wait, led_save_due;
// Subframes left; the LED tick counts it while led_save_wait. Not static: the
// simulator tests shorten the wait.
uint16_t led_save_ticks;

static void led_settings_changed(void)
{
    __critical
    {
        led_save_ticks = LED_SAVE_TICKS;
        led_save_wait  = true;
    }
}

// Main loop, at the end of the wait.
static void led_settings_save(void)
{
    if (memcmp(&user_settings, &led_saved, sizeof(led_saved)) != 0) {
        memcpy(&led_saved, &user_settings, sizeof(led_saved));
        settings_mark_dirty();
    }
}

void indicators_apply_defaults()
{
    memset(&user_settings, 0, sizeof(user_settings));
    user_settings.led_effect     = LED_EFFECT_DEFAULT;
    user_settings.led_brightness = LED_BRIGHTNESS_DEFAULT;
    user_settings.led_speed      = LED_SPEED_DEFAULT;
    user_settings.led_color      = 0; // Solid hue: red
}

void indicators_validate_settings()
{
    if (user_settings.led_effect > FX_OFF) {
        user_settings.led_effect = FX_OFF;
    }
    if (user_settings.led_speed < LED_SPEED_MIN) {
        user_settings.led_speed = LED_SPEED_MIN;
    }
    if (user_settings.led_speed > LED_SPEED_MAX) {
        user_settings.led_speed = LED_SPEED_MAX;
    }
    if (user_settings.led_color > LED_SOLID_WHITE) {
        user_settings.led_color = LED_SOLID_WHITE;
    }
}

void indicators_init()
{
    memset(led_fb, 0, sizeof(led_fb));
}

void indicators_start()
{
    led_row      = 0;
    led_color    = 0;
    anim_ctr     = 0;
    render_dirty = true; // paint an initial frame

    led_phase = 0;
    regen_row = 0;
    regen_col = 0;

    led_effect_on = (user_settings.led_effect < FX_OFF) ? user_settings.led_effect : LED_EFFECT_DEFAULT;

    memcpy(&led_saved, &user_settings, sizeof(led_saved));
    led_save_wait = false;
    led_save_due  = false;

    indicators_pwm_enable();
}

// dump.c: the settings in RAM are the ones in flash (or the boot defaults).
bool indicators_settings_saved(void)
{
    return memcmp(&user_settings, &led_saved, sizeof(led_saved)) == 0;
}

// dump.c
bool indicators_low_battery(void)
{
    return bat_low;
}

// The LED keys below are the only callers of led_settings_changed(): the
// settings sector is written only after an LED key press.

// FX_NEXT / FX_PREV step through the effects (FX_OFF is LED_TOG's), wrapping.
// With the LEDs off they step from the effect LED_TOG would restore.
void indicators_next_effect()
{
    uint8_t fx = (user_settings.led_effect < FX_OFF) ? user_settings.led_effect : led_effect_on;

    user_settings.led_effect = (uint8_t)((fx + 1 >= FX_COUNT) ? 0 : fx + 1);
    led_effect_on            = user_settings.led_effect;
    led_settings_changed();
}

void indicators_prev_effect()
{
    uint8_t fx = (user_settings.led_effect < FX_OFF) ? user_settings.led_effect : led_effect_on;

    user_settings.led_effect = (uint8_t)(fx ? fx - 1 : FX_COUNT - 1);
    led_effect_on            = user_settings.led_effect;
    led_settings_changed();
}

void indicators_toggle()
{
    if (user_settings.led_effect < FX_OFF) {
        led_effect_on            = user_settings.led_effect;
        user_settings.led_effect = FX_OFF;
    } else {
        user_settings.led_effect = led_effect_on;
    }
    led_settings_changed();
}

void indicators_brightness_up()
{
    if (user_settings.led_brightness > (uint8_t)(255 - LED_BRIGHTNESS_STEP)) {
        user_settings.led_brightness = 255;
    } else {
        user_settings.led_brightness = (uint8_t)(user_settings.led_brightness + LED_BRIGHTNESS_STEP);
    }
    led_settings_changed();
}

void indicators_brightness_down()
{
    if (user_settings.led_brightness < LED_BRIGHTNESS_STEP) {
        user_settings.led_brightness = 0;
    } else {
        user_settings.led_brightness = (uint8_t)(user_settings.led_brightness - LED_BRIGHTNESS_STEP);
    }
    led_settings_changed();
}

void indicators_speed_up()
{
    if (user_settings.led_speed < LED_SPEED_MAX) {
        user_settings.led_speed++;
    }
    led_settings_changed();
}

void indicators_speed_down()
{
    if (user_settings.led_speed > LED_SPEED_MIN) {
        user_settings.led_speed--;
    }
    led_settings_changed();
}

// HUE_UP / HUE_DN step the Solid colour (user_settings.led_color): 0..15 = hues,
// LED_SOLID_WHITE (16) = white, wrapping. Only FX_SOLID shows it.
void indicators_hue_up()
{
    user_settings.led_color = (uint8_t)(user_settings.led_color >= LED_SOLID_WHITE ? 0 : user_settings.led_color + 1);
    render_dirty            = true;
    led_settings_changed();
}

void indicators_hue_down()
{
    user_settings.led_color = (uint8_t)(user_settings.led_color ? user_settings.led_color - 1 : LED_SOLID_WHITE);
    render_dirty            = true;
    led_settings_changed();
}

#ifndef RFBRIDGE_ENABLE
// Separate function: the simulator tests break here to force LPDF.
bool battery_lpd_below(void)
{
    return (LPDCON & _LPDF) != 0;
}

// The lowest LPD level VUSB is below; BAT_LPD_LEVELS if above them all.
static uint8_t battery_lpd_k(void)
{
    uint8_t k;

    ELPD   = 0;      // polled, never an interrupt
    LPDCON = _LPDEN; // enable; LPDIF cleared
    for (k = 0; k < BAT_LPD_LEVELS; k++) {
        LPDSEL = k;
        delay_us(BAT_LPD_SETTLE_US);
        if (battery_lpd_below()) {
            break;
        }
        LPDCON = _LPDEN;
    }
    LPDCON = 0; // off again, as stock
    LPDSEL = 0;
    return k;
}

// LEDs dark at once, for `ticks` subframes or (bar) until the lead-in is over.
static void battery_leds_dark(uint16_t ticks, bool bar)
{
    __critical
    {
        bat_ticks  = ticks;
        bat_bar    = bar;
        bat_active = true;
        indicators_pwm_disable();
        user_matrix_sinks_off();
    }
}

// One reading, on battery only, with the LEDs dark: blocks for about 4 ms.
static uint8_t battery_read(void)
{
    LDO_CTRL = 0; // boost off: VUSB = battery through the bypass
    delay_ms(BAT_BLANK_MS);
    const uint8_t k = battery_lpd_k();
    LDO_CTRL        = !(P7 & CABLE_DETECT_P7_5); // as kb_update_switches()

    bat_last_k = k;
    if (k <= BAT_LOW_K && !bat_low) {
        bat_low      = true;
        render_dirty = true;
    }
    return k;
}

// Main loop, each pass: low-battery mode off on cable power; a reading at the
// start on battery, when the cable power goes away, and after each wake from
// sleep.
static void battery_task(void)
{
    // P7 read as a byte, as kb.c (the simulator models P7.5 for byte reads only)
    const bool cable = (P7 & CABLE_DETECT_P7_5) != 0;

    if (bat_low && cable) {
        bat_low      = false;
        render_dirty = true;
    }
    if (cable != bat_cable_seen) {
        bat_cable_seen = cable;
        bat_read_due   = true;
    }
#    ifdef K530_SLEEP_RF
    if (k530_sleep_state.count != bat_sleeps_seen) {
        bat_sleeps_seen = k530_sleep_state.count;
        bat_read_due    = true;
    }
#    endif
    // A reading that is due waits for the bar or an earlier reading to end.
    if (bat_read_due && !bat_active) {
        bat_read_due = false;
        if (!cable) {
            // Dark until the boost has settled, as after any reading.
            battery_leds_dark(BAT_SETTLE_TICKS, false);
            battery_read();
        }
    }
}

// Main loop (key press). Blocks for about 4 ms on battery. Not a settings
// change: nothing here marks the settings dirty.
void indicators_battery_show()
{
    uint8_t n = BAT_KEYS;
    uint8_t r = 0, g = 0, b = BAT_COLOUR; // on cable: blue

    // Dark first: the LED tick drives nothing while bat_ticks > BAT_SHOW_TICKS.
    battery_leds_dark(BAT_SETTLE_TICKS + BAT_SHOW_TICKS, true);

    // P7 read as a byte, as kb.c (the simulator models P7.5 for byte reads only)
    if (!(P7 & CABLE_DETECT_P7_5)) {
        const uint8_t k = battery_read();

        n = (k < sizeof(bat_keys_of_k)) ? bat_keys_of_k[k] : BAT_KEYS;
        b = 0;
        g = (n > 2) ? BAT_COLOUR : 0; // 1-2 keys red, 4-6 yellow, 8-10 green
        r = (n < 8) ? BAT_COLOUR : 0;
    }

    memset(led_fb, 0, sizeof(led_fb));
    for (uint8_t i = 0; i < n; i++) {
        led_fb[0][0][BAT_FIRST_COL + i] = r;
        led_fb[0][1][BAT_FIRST_COL + i] = g;
        led_fb[0][2][BAT_FIRST_COL + i] = b;
    }
}
#endif

// Main loop. A change of layer_state repaints at once. Not a settings change:
// nothing here marks the settings dirty.
void indicators_render()
{
    if (led_save_due) {
        led_save_due = false;
        led_settings_save();
    }
#ifndef RFBRIDGE_ENABLE
    battery_task();
    if (bat_active) {
        return; // the battery bar stays; the LED tick asks for a repaint when it ends
    }
#endif
    if (layer_state != layers_seen) {
        layers_seen  = layer_state;
        layers_shown = 0;
        for (uint8_t i = 0; i < layer_led_layers; i++) {
            const uint8_t *c = layer_led_color[i];
            if ((layers_seen & (uint8_t)(1 << i)) && (c[0] | c[1] | c[2])) {
                layers_shown |= (uint8_t)(1 << i);
            }
        }
        render_dirty = true;
    }

    if (!render_dirty) {
        return;
    }
    render_dirty = false; // cleared first: a phase bump mid-render re-arms it

    if (bat_low) {
        // Triangle: up for half of the steps, down for the other half.
        if (++low_phase >= LOW_PULSE_STEPS) {
            low_phase = 0;
        }
        const uint8_t up = (low_phase < LOW_PULSE_STEPS / 2) ? low_phase : (uint8_t)(LOW_PULSE_STEPS - 1 - low_phase);
        low_red          = (uint8_t)(LOW_PULSE_MIN + up * LOW_PULSE_STEP);
    }

    if (layers_shown) {
        layer_scale = user_settings.led_brightness > LAYER_LED_MIN_BRIGHTNESS ? user_settings.led_brightness : LAYER_LED_MIN_BRIGHTNESS;
        for (uint8_t i = 0; i < layer_led_layers; i++) {
            for (uint8_t p = 0; p < 3; p++) {
                layer_rgb[i][p] = (uint8_t)(((uint16_t)layer_led_color[i][p] * layer_scale) >> 8);
            }
        }
    }

    for (uint8_t i = 0; i < (uint8_t)(LED_ROWS * LED_COLS); i++) {
        led_regen_one();
    }

    // Published after the paint: a layer that goes on is drawn before the
    // tick drives it with the LEDs off (FX_OFF); one that goes off has
    // already been painted over.
    layers_drive = layers_shown != 0;
}

// One LED subframe of the Timer2 tick (smk/tick.c), taking turns with the key
// scan; matrix_scan_full() blanks the LEDs for the scan (indicators_pwm_disable(),
// then user_matrix_sinks_off()). Each subframe: stop the PWM, clear all 18 sinks
// (row X included), load the column duties, raise exactly one sink, start the
// PWM again. So at most one sink is ever high. 15 subframes per frame: LED rows
// 0-4, colour planes 0-2.
bool indicators_update_step(keyboard_state_t *keyboard, uint8_t current_step)
{
    keyboard;
    current_step;

    if (++anim_ctr >= (uint8_t)(LED_ROWS * LED_COLS)) {
        anim_ctr     = 0;
        led_phase    = (uint8_t)(led_phase + user_settings.led_speed);
        render_dirty = true; // the effect advanced - repaint the frame
    }

    indicators_pwm_disable();
    user_matrix_sinks_off(); // the last subframe's sink goes off before the next one

    if (led_save_wait && --led_save_ticks == 0) {
        led_save_wait = false;
        led_save_due  = true;
    }

    bool drive = user_settings.led_effect < FX_OFF || layers_drive || bat_low;
#ifndef RFBRIDGE_ENABLE
    if (bat_active) {
        if (--bat_ticks == 0) {
            bat_active   = false;
            render_dirty = true; // back to the effect and the layers
        }
        drive = bat_bar && bat_ticks <= BAT_SHOW_TICKS;
    }
#endif

    if (drive && led_set_columns()) {
        led_enable_sink();       // raise this subframe's sink while parked
        indicators_pwm_enable(); // re-enable last - the selected row lights now
    }

    bool frame_wrapped = false;
    if (++led_color >= 3) {
        led_color = 0;
        if (++led_row >= LED_ROWS) {
            led_row       = 0;
            frame_wrapped = true;
        }
    }

    return frame_wrapped;
}

// The colour of key (regen_row, regen_col) with layers shown: the highest
// shown layer whose keycode there is not transparent decides. KC_NO = off
// (the key does nothing now), a keycode in key_led_keycode = its own colour,
// any other keycode = the layer colour. No layer decides: the effect colour in
// regen_rgb, dimmed (>> 2).
static void led_layer_rgb()
{
    uint8_t                i   = layer_led_layers;
    uint8_t                bit = (uint8_t)(1 << (i - 1));
    const uint16_t __code *kc  = &keymaps[i - 1][regen_row][regen_col];

    while (i--) {
        if ((layers_shown & bit) && *kc != KC_TRANSPARENT) {
#ifndef RFBRIDGE_ENABLE
            for (uint8_t k = 0; k < key_led_count; k++) {
                if (*kc == key_led_keycode[k]) {
                    for (uint8_t p = 0; p < 3; p++) {
                        regen_rgb[p] = (uint8_t)(((uint16_t)key_led_color[k][p] * layer_scale) >> 8);
                    }
                    return;
                }
            }
#endif
            const bool off = *kc == KC_NO;
            regen_rgb[0]   = off ? 0 : layer_rgb[i][0];
            regen_rgb[1]   = off ? 0 : layer_rgb[i][1];
            regen_rgb[2]   = off ? 0 : layer_rgb[i][2];
            return;
        }
        bit >>= 1;
        kc -= MATRIX_ROWS * MATRIX_COLS;
    }
    regen_rgb[0] >>= 2;
    regen_rgb[1] >>= 2;
    regen_rgb[2] >>= 2;
}

static void led_regen_one()
{
    if (bat_low || !led_effect_rgb((led_effect_t)user_settings.led_effect, regen_row, regen_col, led_phase, user_settings.led_brightness, user_settings.led_color, regen_rgb)) {
        regen_rgb[0] = regen_rgb[1] = regen_rgb[2] = 0; // LEDs off (FX_OFF, low battery): no stale colour stays in the frame
    }
    if (layers_shown) {
        led_layer_rgb();
    } else if (bat_low && regen_row == 0 && regen_col == 0) {
        regen_rgb[0] = low_red; // Esc pulses red
    }
    led_fb[regen_row][0][regen_col] = regen_rgb[0];
    led_fb[regen_row][1][regen_col] = regen_rgb[1];
    led_fb[regen_row][2][regen_col] = regen_rgb[2];

    if (++regen_col >= LED_COLS) {
        regen_col = 0;
        if (++regen_row >= LED_ROWS) {
            regen_row = 0;
        }
    }
}

#define SINK_ON(n)               \
    do {                         \
        if (led_color == 0)      \
            PLANE0_SINK(n) = 1;  \
        else if (led_color == 1) \
            PLANE1_SINK(n) = 1;  \
        else                     \
            PLANE2_SINK(n) = 1;  \
    } while (0)

// Raises the one sink of (led_row, led_color). Every sink must already be low.
// Not static: the simulator tests stop at its return.
void led_enable_sink(void)
{
    switch (led_row) {
        case 0:
            SINK_ON(0);
            break;
        case 1:
            SINK_ON(1);
            break;
        case 2:
            SINK_ON(2);
            break;
        case 3:
            SINK_ON(3);
            break;
        case 4:
            SINK_ON(4);
            break;
    }
}

static bool led_set_columns()
{
    __xdata uint8_t *fb = led_fb[led_row][led_color];

    uint8_t any = 0;
    SET_PWM_DUTY_2(LED_PWM_C0, LED_DUTY(fb[0]));
    any = (uint8_t)(any | fb[0]);
    SET_PWM_DUTY_2(LED_PWM_C1, LED_DUTY(fb[1]));
    any = (uint8_t)(any | fb[1]);
    SET_PWM_DUTY_2(LED_PWM_C2, LED_DUTY(fb[2]));
    any = (uint8_t)(any | fb[2]);
    SET_PWM_DUTY_2(LED_PWM_C3, LED_DUTY(fb[3]));
    any = (uint8_t)(any | fb[3]);
    SET_PWM_DUTY_2(LED_PWM_C4, LED_DUTY(fb[4]));
    any = (uint8_t)(any | fb[4]);
    SET_PWM_DUTY_2(LED_PWM_C5, LED_DUTY(fb[5]));
    any = (uint8_t)(any | fb[5]);
    SET_PWM_DUTY_2(LED_PWM_C6, LED_DUTY(fb[6]));
    any = (uint8_t)(any | fb[6]);
    SET_PWM_DUTY_2(LED_PWM_C7, LED_DUTY(fb[7]));
    any = (uint8_t)(any | fb[7]);
    SET_PWM_DUTY_2(LED_PWM_C8, LED_DUTY(fb[8]));
    any = (uint8_t)(any | fb[8]);
    SET_PWM_DUTY_2(LED_PWM_C9, LED_DUTY(fb[9]));
    any = (uint8_t)(any | fb[9]);
    SET_PWM_DUTY_2(LED_PWM_C10, LED_DUTY(fb[10]));
    any = (uint8_t)(any | fb[10]);
    SET_PWM_DUTY_2(LED_PWM_C11, LED_DUTY(fb[11]));
    any = (uint8_t)(any | fb[11]);
    SET_PWM_DUTY_2(LED_PWM_C12, LED_DUTY(fb[12]));
    any = (uint8_t)(any | fb[12]);
    SET_PWM_DUTY_2(LED_PWM_C13, LED_DUTY(fb[13]));
    any = (uint8_t)(any | fb[13]);
    return any != 0;
}

// PWM output only on the LED columns: PWM00-05, PWM11-15, PWM40-42. PWM10
// (P2.0) runs bank 1 without driving its pin; bank 2 stays off.
void indicators_pwm_enable()
{
    PWM00CON = (uint8_t)(PWM_MODE_ENABLE | PWM_SS | PWM_CLK_DIV_4);
    PWM01CON = PWM_SS;
    PWM02CON = PWM_SS;
    PWM03CON = PWM_SS;
    PWM04CON = PWM_SS;
    PWM05CON = PWM_SS;

    PWM10CON = (uint8_t)(PWM_MODE_ENABLE | PWM_CLK_DIV_4);
    PWM11CON = PWM_SS;
    PWM12CON = PWM_SS;
    PWM13CON = PWM_SS;
    PWM14CON = PWM_SS;
    PWM15CON = PWM_SS;

    PWM40CON = (uint8_t)(PWM_MODE_ENABLE | PWM_SS | PWM_CLK_DIV_4);
    PWM41CON = PWM_SS;
    PWM42CON = PWM_SS;
}

void indicators_pwm_disable()
{
    PWM00CON = PWM_CON_PARKED;
    PWM01CON = PWM_CON_PARKED;
    PWM02CON = PWM_CON_PARKED;
    PWM03CON = PWM_CON_PARKED;
    PWM04CON = PWM_CON_PARKED;
    PWM05CON = PWM_CON_PARKED;
    PWM10CON = PWM_CON_PARKED;
    PWM11CON = PWM_CON_PARKED;
    PWM12CON = PWM_CON_PARKED;
    PWM13CON = PWM_CON_PARKED;
    PWM14CON = PWM_CON_PARKED;
    PWM15CON = PWM_CON_PARKED;
    PWM40CON = PWM_CON_PARKED;
    PWM41CON = PWM_CON_PARKED;
    PWM42CON = PWM_CON_PARKED;
}

// The ~5 ms erase runs with interrupts off: park the tick and the LEDs across it.
void settings_save_pre(void)
{
    tick_pause();
    indicators_pwm_disable();
    user_matrix_sinks_off();
}

void settings_save_post(void)
{
    indicators_pwm_enable();
    tick_resume();
}
