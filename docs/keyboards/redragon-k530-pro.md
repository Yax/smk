# Redragon K530 RGB PRO

Status: **wired mode works on the real board.** The `default` image runs on the board: keys, layers and RGB matrix since 2026-12-04, the Caps Lock LED since 2026-12-05. Wireless is not supported yet.

## Specs

- MCU: BYK916 ([SH68F90A](../platforms/sh68f90.md)), 8051 core, 64 KiB flash.
- USB ID of the stock firmware: `258a:0049` ("SINO WEALTH Gaming KB").
- Layout: 61-key ANSI, 14 columns × 5 rows.
- Backlight: per-key RGB LEDs, driven by the MCU (same scheme as the NuPhy Air60 v1).
- Wireless: Beken BK3632 (BT + 2.4 GHz). SMK uses it only for the Caps Lock LED so far.
- Switches: K1 = 3-position slide switch (2.4G / BT1 / BT2), K2 = power. There is no "wired" position: the stock firmware goes wired when the cable is in and a host talks USB.
- Board LEDs LD1 (mode), LD2 (battery) and CAP: the stock MCU firmware does not drive them. They are probably driven by the BK3632.

The PCB follows the same reference design as the NuPhy Air60 v1: same key rows and columns, same LED PWM columns, same LED row pins (LED row 4 has red and blue swapped), same BK3632 pins.

## SMK Supported Features

- [x] Key scan with 5 ms debounce, base layer, Fn1 layer, Fn2 layer, F-row swap layer (Fn2 + F)
- [x] RGB matrix (layout `default`; colour planes R/G/B checked on hardware), LEDs show the active layers
- [x] Two ways back to the stock ISP bootloader (Esc or Enter held at power-on, HID report 5)
- [ ] Wireless (BK3632), K1 mode switch, battery, sleep
- [x] Caps Lock LED (layout `default`: the MCU sends the host LEDs to the BK3632, which drives CAP)

## Layouts

| Layout | Purpose | LEDs | Writes flash |
| --- | --- | --- | --- |
| `minimal` | First image for a new board: keymap and layers only | off | never |
| `ledwalk` | Wiring test: lights one LED position at a time | one LED | never |
| `default` | Daily use: keymap, layers, RGB matrix and LED keys | RGB effects | only the settings sector, only after an LED key |
| `layertest` | Simulator only, never flashed: test keymap for the core layer stack (`test_k530_layers.py`) | off | never |

`minimal` is `layouts/default/layout.c` compiled with `K530_LED_KEYS 0`: the same keymap and layer logic, the Fn2 LED keys become `KC_NO`, and there is no `indicators.c`, so the core's no-op LED hooks are linked.

All images use USB ID `258a:0049`, manufacturer `SMK`, product `K530 Pro SMK`. The product string is how `lsusb -v` tells SMK from the stock firmware.

## Keymap

Base layer (`c` = column, `r` = SMK row; `--` = no switch):

```
        c0    c1   c2   c3  c4  c5   c6  c7  c8    c9   c10  c11  c12  c13
r0      Esc   1    2    3   4   5    6   7   8     9    0    -    =    Bsp
r1      Tab   Q    W    E   R   T    Y   U   I     O    P    [    ]    \
r2      Caps  A    S    D   F   G    H   J   K     L    ;    '    --   Ent
r3      LSft  Z    X    C   V   B    N   M   ,     .    /    --   --   RSft
r4      LCtl  LGui LAlt --  --  Spc  --  --  RAlt  Fn1  --   --   Fn2  RCtl
```

Layers of `layouts/default/layout.c` (`minimal` has the same), bottom to top. The highest active layer that is not transparent at a key gives its keycode.

| # | Name | On when | Content |
| --- | --- | --- | --- |
| 0 | `_BL` | always | base layer above |
| 1 | `_FROW` | toggled with **Fn2 + F** | number row (c1–c12) → F1…F12; every other key transparent |
| 2 | `_FN1` | Fn1 held | see below |
| 3 | `_FNUM` | `_FROW` and `_FN1` both on (tri-layer, `layout_layer_state_set()`) | number row → 1…0, -, =; every other key transparent |
| 4 | `_FN2` | Fn2 held | see below; on top, so its LED keys work while `_FROW` is on |

- **Fn1** (hold): Esc → `` ` ``; 1…0, -, = → F1…F12; W/A/S/D → arrows; P → PrtSc; `[` → Home; `]` → End; `;` → PgUp; `'` → PgDn; `.` → Ins; `/` → Del. Shift, Ctrl, Alt and Win pass through.
- **Fn2** (`MO(_FN2)`): hold for the Fn2 layer. In `default`, a tap sends Menu on release: no other key pressed during the hold, and the hold shorter than 200 ms (`FN2_TAP_MS` in `layouts/default/layout.c`). Stock has no time limit and also sends Menu after Fn2 + a key without an Fn2 function. `minimal` has no tap. Fn2 layer in `default`: 8/9 previous/next effect, 0 LEDs off/on, `-`/`=` brightness, `[`/`]` speed, `;`/`'` previous/next colour of the Solid effect (16 hues and white, wrapping), B battery level. These are `KC_NO` in `minimal`. Media keys (all images with this keymap, USB and wireless): M mute, `,`/`.` volume down/up, P play/pause; while Fn2 is held they light red (mute), green (volume) and blue (play/pause) instead of the layer magenta.
- **Battery level** (Fn2 + B, `BAT_LVL`): the LEDs go dark, the firmware turns the boost off (P7.6 = 0) for about 4 ms and reads the supply with the low-voltage detector (LPD), then keys 1 to 0 show a bar for about 3 s: 1–2 keys red, 4–6 yellow, 8–10 green. The LPD has 0.15 V steps, so the bar has six steps (1, 2, 4, 6, 8, 10 keys). With cable power all ten keys are blue (no level: the supply is the cable). The bar shows at any LED brightness and with the LEDs off.
- **Low-battery mode:** a battery reading of 3.45–3.60 V or lower (LPD level 8; about 75 % by the BK3632's own percentage in the discharge run) with no cable power turns the LED effect off and makes Esc pulse red, about 3 s per pulse. The layer colours and the battery bar still show; the stored LED settings do not change. Only cable power ends the mode. Readings are taken on Fn2 + B, at the start on battery, when the cable is pulled, and after each wake from sleep (each with one dark moment of about 60 ms); there is no timed reading, so the mode starts late if the keyboard never sleeps.
- **State dump** (Fn2 + D, `ST_DUMP`, `default` only): when every key is up, the keyboard types its state as text into the focused window, on USB or wireless, at about 30 characters a second. Any key press stops it. Every line starts with `# `; numbers are hex. Example and field list: the comment at the top of `layouts/default/dump.c`. There is no build id in the dump (the build has no git data on the dev container) and no uptime (the firmware has no clock).
- **Settings save:** an LED key does not write the flash at once. The settings are saved about 5 s after the last LED key, in one write, and only if they differ from the saved record. A change is lost if the power goes off before that.
- **Fn1 and Fn2 together:** Fn2 then Fn1 turns both layers on (`_FN2` on top; the Fn1 key is transparent on `_FN2`). Fn1 then Fn2 does nothing: the Fn2 position is `KC_NO` on `_FN1`.
- **F-row swap** (Fn2 + F, `TG(_FROW)`): the number row sends F1…F12, and Fn1 + number row sends the digits. Fn2 + F again turns it off. The toggle is in RAM only: after power-on it is off. A key held across the toggle releases the keycode of its press.
- On the Fn1 and Fn2 layers a key without a mapping sends nothing. Only the modifiers pass through.

### Layer LEDs (`default`)

The LEDs show which layers are on. `layer_led_color` in `layouts/default/layout.c` holds one R, G, B entry per layer: `_FROW` orange {255, 80, 0}, `_FN1` cyan {0, 200, 255}, `_FNUM` green {0, 255, 0}, `_FN2` magenta {255, 0, 200}. `{0, 0, 0}` means the layer shows nothing (`_BL`). To change a colour, edit its entry; the table must keep one entry per layer (a `_Static_assert` checks it).

When at least one layer with a colour is on in `layer_state` (the default layer state is not shown), each key is painted from the highest such layer whose keycode at the key is not transparent:

- `KC_NO` → the LED is off (the key does nothing now);
- any other keycode → the layer colour, scaled by the LED brightness but never below 64/256, so the indication shows at brightness 0;
- no such layer (transparent everywhere) → the effect colour of the key, dimmed to a quarter (dark with the LEDs toggled off).

The indication also shows with the LEDs toggled off (Fn2 + 0). With no coloured layer on, the LEDs behave as without layers. A layer change repaints at once and never marks the settings dirty (no flash write). Example: with `_FROW` on, the number row is orange and every other key shows the effect at a quarter; while Fn2 is held, its LED keys and F are magenta, its `KC_NO` keys are dark and the modifiers show the dimmed effect.

## Pins

Rows (input, pull-up, active low):

| Row | R0 | R1 | R2 | R3 | R4 |
| --- | --- | --- | --- | --- | --- |
| Pin | P7.1 | P7.2 | P7.3 | P5.3 | P5.4 |

Columns (driven low one at a time, input when not selected; also the LED PWM columns):

| Col | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Pin | P5.0 | P5.1 | P5.2 | P3.5 | P3.4 | P3.3 | P3.2 | P3.1 | P3.0 | P2.5 | P2.4 | P2.3 | P2.2 | P2.1 |
| PWM | 40 | 41 | 42 | 05 | 04 | 03 | 02 | 01 | 00 | 15 | 14 | 13 | 12 | 11 |

LED row sinks (high = on). The LED under key (c, r) is LED row r, column c. The R/G/B planes below are confirmed on the board. The plane-to-sink table is `PLANE0_SINK` … `PLANE2_SINK` at the top of `layouts/default/indicators.c`.

| LED row | R | G | B |
| --- | --- | --- | --- |
| X (extra stock row) | P4.1 | P6.0 | P4.0 |
| 0 | P0.4 | P6.1 | P0.3 |
| 1 | P6.7 | P6.2 | P6.6 |
| 2 | P0.2 | P6.3 | P5.7 |
| 3 | P4.5 | P6.4 | P4.6 |
| 4 | P4.3 | P6.5 | P4.4 |

Row X has no keys. Only `ledwalk` drives it; `default` keeps it low.

Other pins:

| Pin | Use in SMK |
| --- | --- |
| P7.5 | Input, no pull-up: cable power present |
| P7.6 | Output = !P7.5, as stock (probably a battery-only supply enable): high when no cable is present |
| P7.7 | Output, held high: stock Win-lock output (no LED on the board); unused |
| P7.4, P4.7, P0.7, P0.5 | BK3632 CS, SCK, MOSI, MOT: latch high, pull-up, never outputs |
| P0.6, P4.2 | BK3632 MISO / ACK on the reference design (never read by stock): untouched |
| P1.0 + P5.6 | K1 switch: untouched |
| P5.5 | Charge status on the reference design: untouched |
| P1.1–P1.5, P2.0 | Unused reference-design columns: outputs low |
| P0.0, P0.1 | USB D−, D+: never used as GPIO |

## Bootloader and flashing

The board keeps its **stock Sinowealth bootloader** (0xF000–0xFFFF). SMK's own bootloader is not built for this board (no `boot_src`), and there is no ICP target. SMK images are written over USB with [sinowisp](https://github.com/karstx/sinowisp), device spec `redragon-k530-draconic-pro` (the same `258a:0049` ID). The commands and the behaviour below were checked against the sinowisp v2.1.0 source (not yet on hardware):

```
sudo sinowisp write -d redragon-k530-draconic-pro --force build-release/redragon-k530-pro_minimal_smk.hex
```

- `--force` only skips sinowisp's question about the size: the `.hex` ends far below 61440 bytes, so sinowisp pads it with 0x00 to 61440 and asks first.
- sinowisp enters ISP by itself: it sends HID feature report 5 (`05 75`) to the running SMK firmware, which jumps to the stock ISP entry. If the board is already in ISP (`0603:1020`), sinowisp uses it directly.
- The stock bootloader relocates the reset vector. In flash, 0x0000 holds `LJMP 0xF000` (the bootloader) and 0xEFFB holds `LJMP <app reset target>`. A `sinowisp read` shows the app's own vector at 0x0000 and zeros at 0xEFFB–0xEFFD. `sinowisp convert --direction to_jtag` shows the real flash layout.
- Settings (`default` only) live in the sector 0xEC00–0xEDFF. A `sinowisp write` erases the whole application area, so the settings go back to the defaults after each write. Defaults: Solid effect, red (`led_color` 0), brightness 128, speed 4. The record carries the magic 5A A4 (`NVM_RECORD_VERSION 1` in `meson.build`); a record of an earlier image (5A A5) is ignored, so the board boots the defaults. Flash is never written at boot: the sector is written only when an LED key changes a setting.
- Keep a dump of the stock firmware (`sinowisp read`) before the first write. Writing it back restores the stock keyboard.
- Never run `sinowisp read` on a board whose last write did not finish: `read` first sends "enable firmware" (cmd 0x55), which marks the half-written application as bootable. Run the same write again instead. (From the sinowisp v2.1.0 source; not tested.)

### Power-on ISP escape

The escape runs only after a real power-on reset. With K2 on and the battery connected, the MCU stays powered when the cable is pulled (SMK even drives P7.6 high without cable, as stock does), so the escape does not run. Procedure:

1. Set K2 to off (and disconnect the battery if it is connected).
2. Unplug the USB cable and wait until the board is dark (at least 5 s).
3. Hold **Esc** or **Enter** and plug the keyboard in.

The board then starts the stock ISP bootloader and enumerates as `0603:1020`. Then write with sinowisp as above. This depends on K2 really cutting the MCU supply when the battery is connected; that is not yet confirmed on hardware.

How it works (`early_isp.c`): the stock bootloader hands over at the reset vector. The very first code of the application (`startup_early_hook`, called before crt0 initialises RAM and before USB, matrix or LED setup) checks the escape keys one at a time: it drives only that key's column low, waits, takes 8 row samples of that key's row, and puts the column back to input. Then it puts the pins it touched back to their reset state (0: inputs, no pull-up, latch low). That equals "as before" because the stock bootloader's cold path does not touch these ports. If Esc or Enter is seen in all 8 of its samples (other keys held at the same time do not matter) it turns on the regulator and the PLL (the stock ISP entry does neither) and jumps to the stock ISP entry `0xFF00` with `A = 0x5A`, `B = 0xA5`. With any other key, or none, the normal firmware starts.

- The settle delays before the samples are chosen, not measured on hardware. The first hardware session checks that a held key is detected.
- In ISP the stock bootloader sets every port register to 0, so all pins float, P7.6 and the LED pins included (the stock firmware does the same).
- The escape keys are `EARLY_ISP_KEY_COLS` / `EARLY_ISP_KEY_ROWS` in `kbdef.h` (Esc = c0 r0, Enter = c13 r2). Up to firmware `ec57f73` any held key entered ISP; Esc, Enter and Space were confirmed on hardware with that image.

### Key debounce

The hardware showed 1 ms bounces (Z and Right Ctrl: press, release, press, then the real release). `MATRIX_DEBOUNCE_MS 5` in `kbdef.h` turns on the debounce in `smk/matrix.c`, the same algorithm as QMK's default `sym_defer_g`: a change reaches the keymap only after the whole matrix has been stable for 5 ms, and any change restarts the one board-wide timer. It runs in the key scan (Timer2 interrupt).

The time is counted in scans. A scan comes once per Timer2 cycle: the key scan (469 us in `minimal`, 478 us in `ledwalk` and `default`, at 24 MHz) and one 400 us LED subframe, so at least 870 us (`MATRIX_SCAN_PERIOD_US`). 6 scans = at least 5.2 ms, about 5.3 ms in practice. If the scan or the subframe timing changes, measure the scan again and update `MATRIX_SCAN_PERIOD_US`.

## Simulator tests

The K530 tests run the images in the patched uCsim (`nix develop`). The standard suite (each test module is its own meson test, selected with `--suite`):

```
meson compile -C build redragon-k530-pro_default_smk.hex redragon-k530-pro_ledwalk_smk.hex redragon-k530-pro_minimal_smk.hex redragon-k530-pro_layertest_smk.hex
SMK_STOCK_BOOTLOADER=/path/to/k530pro_bootloader.hex meson test -C build --suite sim-tests -j 2
```

The per-image matrix, for the images you are about to flash (here the release build; it works on `build` too):

```
meson setup build-release -Dbuildtype=release
ninja -C build-release redragon-k530-pro_default_smk.hex redragon-k530-pro_ledwalk_smk.hex redragon-k530-pro_minimal_smk.hex redragon-k530-pro_layertest_smk.hex
SMK_STOCK_BOOTLOADER=/path/to/k530pro_bootloader.hex tests/run_k530_images.sh build-release
```

It runs each image with the modules that apply to it (`default`: boot, early ISP, stock boot, debounce, `TestRgb`, host LEDs; `ledwalk`: `TestLedWalk`, early ISP, stock boot, debounce and the identity, ISP, stack and P7.6 tests; `minimal`: boot, early ISP, stock boot, debounce, minimal; `layertest`: layers), prints one `PASS`/`FAIL` line per image and exits non-zero on any failure. All four images must be built, or the run stops with `FAIL <image>: … not built`. Only flash an image whose line is `PASS` with `SMK_STOCK_BOOTLOADER` set.

| Module | Covers |
| --- | --- |
| `test_k530_boot.py` | USB identity, keymap, Fn1/Fn2, F-row swap (Fn2 + F), Win passes through Fn1, report-5 ISP jump (and no jump on a wrong payload), stack headroom, P7.6 |
| `test_k530_debounce.py` | key debounce: bouncing press and release give one report, a pulse under 5 ms gives none, press timing, two keys in one scan or 2 ms apart |
| `test_k530_early_isp.py` | power-on escape: Esc and Enter enter ISP (alone or with other keys), every other key starts the app, release and late press, pins restored, clock state at the jump |
| `test_k530_stock_boot.py` | the real stock bootloader image (not part of this repository) on the cold boot and both ISP paths; skips without `SMK_STOCK_BOOTLOADER`, fails if it is set and the image is missing |
| `test_k530_leds.py` | `ledwalk` and the RGB matrix of `default` (one sink at a time, blank during the key scan, LED map, LED keys, layer colours, settings sector; `ledwalk` never writes flash) |
| `test_k530_host_leds.py` | `default`: the host LEDs go to the BK3632 (cmd 0x06 once in USB mode, cmd 0x07 on each change), checked byte by byte and bit by bit on MOSI |
| `test_k530_minimal.py` | `minimal`, the first image to flash: no RGB code linked, no flash erase or program on any Fn1/Fn2 key, Fn2 + F, the power-on escape and report 5, and the stock-bootloader tests on this image |
| `test_k530_layers.py` | `layertest`: the core layer stack (fall-through, `KC_NO`, the layer of a held key, `MO` / `TG` / `TO` / `DF`, tri-layer and default layer hooks, a hook that blocks a layer key, layer numbers above 7) |

Each image can be selected with an environment variable: `SMK_K530_FIRMWARE` (default; point it at another layout to run the non-LED modules on that image), `SMK_K530_LEDWALK_FIRMWARE`, `SMK_K530_MINIMAL_FIRMWARE`, `SMK_K530_LAYERTEST_FIRMWARE`. A release image has no `.cdb`, no debug console and no static symbols in its `.map`: the banner test, the LED map test and the five layer colour tests (they read `led_fb`) then skip with that reason, everything else runs.

## Not supported yet

- BK3632 wireless (2.4G and Bluetooth), K1 mode switch, pairing (stock Fn2 + Esc).
- Battery, charge status, sleep (`USER_SLEEP_NONE`). **Keep K2 off: this firmware does not support battery use.** With K2 on and no cable it keeps running on the battery (no sleep), and the `default` image keeps the LEDs on.
- Stock extras: factory reset, EMI test, fixed-colour and per-key record modes.
