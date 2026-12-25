#include "matrix.h"
#include "report.h"
#include "debug.h"
#include "layout.h"
#include "user_layout.h"
#include "kb.h"
#include "user_matrix.h"
#include "kbdef.h"
#include "host.h"
#include "delay.h"
#include "indicators.h"
#include "sleep.h"
#include <stdlib.h>
#include <stdbool.h>

typedef uint8_t matrix_col_t;

matrix_col_t matrix[MATRIX_COLS];
matrix_col_t matrix_previous[MATRIX_COLS];

volatile bool matrix_updated;

// Key debounce (kbdef.h MATRIX_DEBOUNCE_MS; undefined or 0 = none): QMK's
// sym_defer_g. The scan writes what it reads to matrix_raw[]; any change
// restarts one board-wide countdown, and once the raw matrix has not changed
// for MATRIX_DEBOUNCE_MS it is copied to matrix[] (the accepted matrix that
// matrix_task() diffs). Presses and releases are treated the same.
//
// The time is counted in scans: the board states its shortest scan period
// (MATRIX_SCAN_PERIOD_US), so DEBOUNCE_SCANS scans always span at least
// MATRIX_DEBOUNCE_MS.
#if defined(MATRIX_DEBOUNCE_MS) && MATRIX_DEBOUNCE_MS > 0
#    ifndef MATRIX_SCAN_PERIOD_US
#        error "MATRIX_DEBOUNCE_MS needs MATRIX_SCAN_PERIOD_US (the shortest time between two key scans) in kbdef.h"
#    endif
#    define DEBOUNCE_SCANS ((MATRIX_DEBOUNCE_MS * 1000UL + MATRIX_SCAN_PERIOD_US - 1) / MATRIX_SCAN_PERIOD_US)
_Static_assert(DEBOUNCE_SCANS >= 1 && DEBOUNCE_SCANS <= 255, "DEBOUNCE_SCANS must fit in a uint8_t");

static matrix_col_t matrix_raw[MATRIX_COLS];
static uint8_t      debounce_countdown; // scans left until matrix_raw[] is accepted; 0 = idle
#endif

void matrix_init()
{
    layer_init(); // before kb_init(), which may set the default layer
    matrix_updated = false;

    for (int i = 0; i < MATRIX_COLS; i++) {
        matrix[i]          = 0;
        matrix_previous[i] = 0;
#ifdef DEBOUNCE_SCANS
        matrix_raw[i] = 0;
#endif
    }
#ifdef DEBOUNCE_SCANS
    debounce_countdown = 0;
#endif
}

static void send_keycode(uint16_t qcode, bool pressed)
{
    if (qcode == KC_TRANSPARENT) {
        return; // transparent on every active layer down to layer 0: no key
    }

    if (IS_MODIFIER_KEYCODE(qcode)) {
        if (pressed) {
            add_mods(MOD_BIT((uint8_t)(qcode & 0xFF)));
        } else {
            del_mods(MOD_BIT((uint8_t)(qcode & 0xFF)));
        }
        send_keyboard_report();
        return;
    }

    if (IS_BASIC_KEYCODE(qcode)) {
        if (pressed) {
            add_key((uint8_t)(qcode & 0xFF));
        } else {
            del_key((uint8_t)(qcode & 0xFF));
        }
        send_keyboard_report();
        return;
    }

    if (IS_SYSTEM_KEYCODE(qcode)) {
        host_system_send(pressed ? keycode_to_system(qcode) : 0);
        return;
    }

    if (IS_CONSUMER_KEYCODE(qcode)) {
        host_consumer_send(pressed ? keycode_to_consumer(qcode) : 0);
        return;
    }
}

// The layer keys, after the hooks (QMK order). Returns true if qcode is a
// layer key. MO acts on press and release, TO on press, TG and DF on release
// (QMK timing). A layer number above 7 does nothing.
static bool process_layer_key(uint16_t qcode, bool pressed)
{
    uint8_t layer;

    if (IS_QK_MOMENTARY(qcode)) {
        layer = QK_MOMENTARY_GET_LAYER(qcode);
        if (layer < MAX_LAYER) {
            if (pressed) {
                layer_on(layer);
            } else {
                layer_off(layer);
            }
        }
        return true;
    }

    if (IS_QK_TOGGLE_LAYER(qcode)) {
        layer = QK_TOGGLE_LAYER_GET_LAYER(qcode);
        if (layer < MAX_LAYER && !pressed) {
            layer_invert(layer);
        }
        return true;
    }

    if (IS_QK_TO(qcode)) {
        layer = QK_TO_GET_LAYER(qcode);
        if (layer < MAX_LAYER && pressed) {
            layer_move(layer);
        }
        return true;
    }

    if (IS_QK_DEF_LAYER(qcode)) {
        layer = QK_DEF_LAYER_GET_LAYER(qcode);
        if (layer < MAX_LAYER && !pressed) {
            default_layer_set((uint8_t)1 << layer);
        }
        return true;
    }

    return false;
}

// One key event: keycode (layer lookup at press, the stored layer at
// release), board hook, layout hook, layer key, send. A held key keeps the
// keycode of its press until its release; a layer change releases nothing.
static void process_key_event(uint8_t row, uint8_t col, bool pressed)
{
    const uint16_t qcode = layer_get_keycode(row, col, pressed);

    if (!kb_process_record(qcode, pressed)) {
        return;
    }

    if (!layout_process_record(qcode, pressed)) {
        return;
    }

    if (process_layer_key(qcode, pressed)) {
        return;
    }

    send_keycode(qcode, pressed);
}

// What the two scans below do with the rows they read (1 = key down): one
// SCAN_STORE per column, then one SCAN_COMMIT after the last column. `changed` is
// the scan's own flag: a column of this scan differs from matrix_raw[].
//
// Both run in the scan's (tick interrupt) context only: matrix_raw[] and the
// countdown have no other user. With the debounce, matrix[] is written only in
// SCAN_COMMIT, whole, and matrix_updated is set after it, so matrix_task() picks
// up every accepted change (see its comment).
//
// Macros: SDCC makes other code for matrix_scan_full() from an inline function,
// and the boards state the measured length of that scan (MATRIX_SCAN_PERIOD_US).
#ifdef DEBOUNCE_SCANS
#    define SCAN_STORE(col, rows, changed)      \
        do {                                    \
            const matrix_col_t sample = (rows); \
            if (matrix_raw[col] != sample) {    \
                matrix_raw[col] = sample;       \
                changed         = true;         \
            }                                   \
        } while (0)
#    define SCAN_COMMIT(changed)                                      \
        do {                                                          \
            if (changed) {                                            \
                debounce_countdown = DEBOUNCE_SCANS;                  \
            } else if (debounce_countdown && !--debounce_countdown) { \
                for (uint8_t i = 0; i < MATRIX_COLS; i++) {           \
                    matrix[i] = matrix_raw[i];                        \
                }                                                     \
                matrix_updated = true;                                \
            }                                                         \
        } while (0)
#else
#    define SCAN_STORE(col, rows, changed) \
        do {                               \
            matrix[col] = (rows);          \
        } while (0)
#    define SCAN_COMMIT(changed)   \
        do {                       \
            (void)(changed);       \
            matrix_updated = true; \
        } while (0)
#endif

#ifdef MATRIX_SCAN_FEED // kbdef.h: the board's interrupt hands in the rows (matrix.h)

static bool frame_changed;

void matrix_scan_feed(uint8_t col, uint8_t rows)
{
    SCAN_STORE(col, ~rows, frame_changed);
}

void matrix_scan_commit(void)
{
    SCAN_COMMIT(frame_changed);
    frame_changed = false;
}

#else

void matrix_scan_full(void)
{
    indicators_pwm_disable();

    user_matrix_sinks_off();

    user_matrix_scan_pre();
    user_matrix_cols_deselect_all();

    bool raw_changed = false;

    for (uint8_t col = 0; col < MATRIX_COLS; col++) {
        user_matrix_col_select(col);

        delay_us(10); // let the row lines settle before sampling
        const uint8_t sample1 = user_matrix_read_rows();
        delay_us(10);
        const uint8_t sample2 = user_matrix_read_rows();

        if (sample1 == sample2) {
            SCAN_STORE(col, ~sample1, raw_changed);
        }

        user_matrix_col_deselect(col);
    }

    user_matrix_scan_post();

    indicators_pwm_enable();

    SCAN_COMMIT(raw_changed);
}

#endif // MATRIX_SCAN_FEED

uint8_t matrix_task()
{
    if (!matrix_updated) {
        return false;
    }

    // Snapshot the scan-written matrix[], then diff it against
    // matrix_previous[]. No lock needed: each column byte reads atomically, so a
    // concurrent scan lands cleanly on one side of the read - at worst a
    // transition is split across two main-loop iterations, never lost.
    matrix_col_t snapshot[MATRIX_COLS];
    matrix_updated = false;
    for (uint8_t i = 0; i < MATRIX_COLS; i++) {
        snapshot[i] = matrix[i];
    }

    bool matrix_changed = false;

    for (uint8_t col = 0; col < MATRIX_COLS; col++) {
        const matrix_col_t current_col = snapshot[col];
        const matrix_col_t col_changes = current_col ^ matrix_previous[col];
        if (!col_changes) {
            continue;
        }
        matrix_changed = true;
        sleep_note_activity(); // a key changed state; reset the inactivity timer

        matrix_col_t row_mask = 1;
        for (uint8_t row = 0; row < MATRIX_ROWS; row++, row_mask <<= 1) {
            if (col_changes & row_mask) {
                const bool key_pressed = current_col & row_mask;
                process_key_event(row, col, key_pressed);
            }
        }

        matrix_previous[col] = current_col;
    }

    return matrix_changed;
}
