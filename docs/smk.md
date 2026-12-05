# SMK Supported Features

- [x] Debug printf (via UART or the HID console)
- [x] Key Scan
    - [x] Debouncing
- [x] Layers (8, QMK-style stack: `MO`, `TG`, `TO`, `DF`, tri-layer; see below)
- [x] Indicators (Backlight)
- [x] Settings persistence
    - [x] Reserved flash sector
    - [x] EEPROM
- [x] Sleep
- [x] ISP bootloader (own, key-chord entry -- see [bootloader.md](bootloader.md))
- [x] USB HID
    - [x] ISP Command
    - [x] USB Keyboard
    - [x] Status LEDs
    - [x] Extra Keys (System / Consumer)
    - [x] NKRO
- [~] Wireless
    - [~] BK3632
        - [~] 2.4G
        - [ ] BT

## Layers

Up to 8 layers (0 to 7), as in QMK (`quantum/action_layer.c`). Code:
`src/smk/layer.c`, `layer.h` (included by `layout.h`).

- `layer_state`: bit n = layer n on. 0 after start.
- `default_layer_state`: the default layers. 1 (layer 0) after start.
- Active layers: `layer_state | default_layer_state`. The highest active
  layer has priority.

Key lookup. At a press, the core reads the key position from layer 7 down to
layer 0 and skips the layers that are not active. `_______`
(`KC_TRANSPARENT`) goes on to the next lower active layer. `XXXXXXX`
(`KC_NO`) stops the search: the key does nothing. If every active layer is
transparent, the key uses layer 0. The core stores the layer of the key. At
the release it uses that layer again, so a key always releases the keycode of
its press. A layer change releases no held key.

A layer key that names a layer the keymap does not have (for example `MO(5)`
in a keymap with 3 layers) is a layout error. The core does not check it.

| Key | Press | Release |
| --- | --- | --- |
| `MO(n)` | `layer_on(n)` | `layer_off(n)` |
| `TG(n)` | nothing | `layer_invert(n)` |
| `TO(n)` | `layer_move(n)` (default layers unchanged) | nothing |
| `DF(n)` | nothing | `default_layer_set(1 << n)` |

The layer keys work on every layer. With n above 7 they do nothing.

Order for one key event (`process_key_event()` in `matrix.c`): keycode,
`kb_process_record()`, `layout_process_record()`, layer key action, send.
The hooks see the layer keys and can block them (return false).

State functions (main loop only, never from an interrupt): `layer_on`,
`layer_off`, `layer_invert`, `layer_move`, `layer_clear`, `layer_state_set`,
`layer_state_is`, `get_highest_layer`, `default_layer_set`,
`update_tri_layer_state`.

Hooks. Each change of `layer_state` calls `kb_layer_state_set(state)` (board),
then `layout_layer_state_set(state)` (layout) with its result, and stores
what the layout hook returns. `default_layer_set()` does the same with
`kb_default_layer_state_set` and `layout_default_layer_state_set`. The
defaults (`src/kb/`, `src/user/`) return `state`. A hook must not call the
state functions. Tri-layer in a layout:

```c
uint8_t layout_layer_state_set(uint8_t state)
{
    return update_tri_layer_state(state, _FN1, _FN2, _BOTH);
}
```

Breaking changes from the single overlay slot:

- A layer release no longer releases the other held keys (no `clear_keys()`).
- The hooks see the layer keys and can block them.
- `TG`, `TO` and `DF` in a keymap now have an effect.
- `set_default_layer(n)` is removed: use `default_layer_set(1 << n)`.
- `set_action_layer()` is removed: use `layer_on()` / `layer_off()`.
- The variables `default_layer` and `action_layer` are removed.
