kb_dir = meson.current_source_dir()

# Redragon K530 RGB PRO (BYK916 = SH68F90A, BK3632 radio): the same reference
# design as the NuPhy Air60 v1. The stock Sinowealth bootloader stays on the
# chip, so there is no 'boot_src' (SMK's bootloader is not built) and no
# 'icp_part'; the application is written over USB ISP with sinowisp.
keyboards += {
    'redragon-k530-pro' : {
        'dir' : kb_dir,
        'platform' : 'sh68f90',
        'isp_device' : 'redragon-k530-draconic-pro',  # sinowisp's spec for 258a:0049
        # startup.c calls startup_early_hook() (smk/early_isp.c) before any data init.
        # NVM_RECORD_VERSION 1 (src/nvm/flash/nvm.c): a settings record of
        # version 0 is dropped once.
        # Sleep (sh68f90 power.c, extint.c): D+/D- driven low while USB is released,
        # and the key wake on both edges, so a key held into the sleep does not wake
        # it again; a press or a release does.
        'cc_args' : [
            '-DSTARTUP_EARLY_HOOK=1',
            '-DNVM_RECORD_VERSION=1',
            '-DPOWER_RELEASE_USB_PINS_LOW=1',
            '-DEXTINT4_WAKE_TRIG=EXTINT4_TRIG_BOTH',
        ],
        'src' : files(
            'user_matrix.c',
            'user_init.c',
            'kb.c',
        ),
        'layouts' : {
            'default' : {
                'dir' : kb_dir / 'layouts/default',
                'src' : files(
                    'layouts/default/layout.c',
                    'layouts/default/indicators.c',
                    'layouts/default/dump.c',
                    'layouts/default/k530_wireless.c',
                    'layouts/default/k530_link.c',
                    'layouts/default/battery.c',
                    'layouts/default/user_sleep.c',
                ),
                # Only the frame format; k530_link.c drives the pins. This BK3632
                # never answers: transmit-only frames (k530_wireless.c). USB with a live
                # host, else wireless on the K1 link; in USB the host LEDs
                # go to the BK3632 (CAP).
                'wireless' : 'bk3632-frame',
                # Wireless transport and its idle sleep (user_sleep.c).
                'cc_args' : ['-DK530_FULL_IMAGE=1'],
            },
            # LED wiring check: one LED position at a time (no RGB matrix, never
            # writes the settings).
            'ledwalk' : {
                'dir' : kb_dir / 'layouts/ledwalk',
                'src' : files('layouts/ledwalk/layout.c', 'layouts/ledwalk/indicators.c'),
            },
            # Layer stack test keymap for the simulator tests (test_k530_layers.py),
            # never flashed: no LEDs, never writes the settings.
            'layertest' : {
                'dir' : kb_dir / 'layouts/layertest',
                'src' : files('layouts/layertest/layout.c'),
            },
        },
        'options' : {
            'vendor_id' : '0x258a',
            'product_id' : '0x0049',
            'manufacturer' : 'SMK',
            'product' : 'K530 Pro SMK',
            # RGB matrix geometry (layouts/default/indicators.c): identity map, 5 x 14
            'led_rows' : '5',
            'led_cols' : '14',
            'led_cx2' : '13',
            'led_cy2' : '4',
        },
    },
}
