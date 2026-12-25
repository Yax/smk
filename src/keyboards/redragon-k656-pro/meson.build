kb_dir = meson.current_source_dir()

# Redragon K656WGB-RGB-PRO (SH68F90A family, BK3632 radio). The stock Sinowealth
# bootloader stays on the chip, so there is no 'boot_src' (SMK's bootloader is
# not built) and no 'icp_part'. No 'isp_device' either: sinowisp has no entry for
# this board, and it has the same USB ID as the K530.
keyboards += {
    'redragon-k656-pro' : {
        'dir' : kb_dir,
        'platform' : 'sh68f90',
        # startup.c calls startup_early_hook() (smk/early_isp.c) before any data init.
        # NVM_RECORD_VERSION 1 (src/nvm/flash/nvm.c): as the K530.
        'cc_args' : ['-DSTARTUP_EARLY_HOOK=1', '-DNVM_RECORD_VERSION=1'],
        'src' : files(
            'user_matrix.c',
            'user_init.c',
            'k656_pwm.c',
            'kb.c',
        ),
        'layouts' : {
            # The full image: stock Windows layer, a small Fn layer, wireless
            # by the mode switch, the backlight effects (k656_backlight.c), the
            # status LEDs (k656_status_leds.c), idle sleep on battery
            # (user_sleep.c).
            # K656_FULL_IMAGE: the board code with radio, LED tick and sleep.
            # TICK_BOARD: the tick is the PWM0 interrupt in k656_tick.c. It also
            # reads the keys.
            # WATCHDOG_PERIOD 4: 64 ms (a hang leaves one column lit until then).
            # Sleep, as the K530: D+/D- low while USB is off (stock), key wake on
            # both edges (a key held into the sleep wakes it by its release).
            'default' : {
                'dir' : kb_dir / 'layouts/default',
                'src' : files(
                    'layouts/default/layout.c',
                    'layouts/default/indicators.c',
                    'layouts/default/k656_tick.c',
                    'layouts/default/user_sleep.c',
                    'layouts/default/k656_backlight.c',
                    'layouts/default/k656_status_leds.c',
                    'layouts/default/k656_settings.c',
                    'layouts/default/k656_wireless.c',
                    'layouts/default/k656_link.c',
                ),
                # Only the frame format; k656_link.c drives the pins.
                'wireless' : 'bk3632-frame',
                'cc_args' : [
                    '-DK656_FULL_IMAGE=1',
                    '-DTICK_BOARD=1',
                    '-DWATCHDOG_PERIOD=4',
                    '-DPOWER_RELEASE_USB_PINS_LOW=1',
                    '-DEXTINT4_WAKE_TRIG=EXTINT4_TRIG_BOTH',
                ],
            },
            # Types over USB, all LEDs off, never writes the settings.
            'minimal' : {
                'dir' : kb_dir / 'layouts/minimal',
                'src' : files('layouts/minimal/layout.c'),
            },
            # LED wiring check: one LED position at a time, or all LEDs in one
            # colour. Its own LED drive (k656_walk_leds.c).
            'ledwalk' : {
                'dir' : kb_dir / 'layouts/ledwalk',
                'src' : files('k656_walk_leds.c', 'layouts/ledwalk/layout.c', 'layouts/ledwalk/indicators.c'),
            },
        },
        'options' : {
            'vendor_id' : '0x258a',
            'product_id' : '0x0049',
            'manufacturer' : 'SMK',
            'product' : 'K656 Pro SMK',
            # LED geometry of the effects (layouts/default/k656_backlight.c): 6 x 19 keys
            'led_rows' : '6',
            'led_cols' : '19',
            'led_cx2' : '18',
            'led_cy2' : '5',
        },
    },
}
