// First image for the hardware: the `default` keymap and layer logic (Fn1,
// Menu/Fn2, Win-lock) without the RGB matrix. No indicators.c, so the core's
// no-op indicators_* hooks from user.lib are linked and no LED is ever driven;
// the Fn2 LED keys are KC_NO and their handlers are left out, so nothing can
// mark the settings dirty: this image never writes flash.
#define K530_LED_KEYS 0
#include "../default/layout.c"
