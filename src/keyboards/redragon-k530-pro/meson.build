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
        # startup.c calls startup_early_hook() (early_isp.c) before any data init.
        # NVM_RECORD_VERSION 1 (src/nvm/flash/nvm.c): drops the settings saved by
        # earlier images once (magic 5A A4), so the new LED defaults show.
        'cc_args' : ['-DSTARTUP_EARLY_HOOK=1', '-DNVM_RECORD_VERSION=1'],
        'src' : files(
            'early_isp.c',
            'user_matrix.c',
            'user_init.c',
            'user_sleep.c',
            'kb.c',
        ),
        'layouts' : {
            'default' : {
                'dir' : kb_dir / 'layouts/default',
                'src' : files('layouts/default/layout.c', 'layouts/default/indicators.c', 'layouts/default/wireless.c'),
                # BK3632 driver without the core's RF link (rf_init, status reads, ACK waits):
                # transmit-only frames from wireless.c. USB with a live host, else
                # wireless on the K1 link; the host LEDs go to the BK3632 in USB (CAP).
                'wireless' : 'bk3632-usb-leds',
                'cc_args' : ['-DK530_WIRELESS=1'],
            },
            # Wired-only first image: the default keymap and layers, no LEDs, no LED keys, never writes flash.
            'minimal' : {
                'dir' : kb_dir / 'layouts/minimal',
                'src' : files('layouts/minimal/layout.c'),
            },
            # LED walk test image (no RGB matrix, no LED keys, never writes the settings): one LED position at a time (Stage B wiring check).
            'ledwalk' : {
                'dir' : kb_dir / 'layouts/ledwalk',
                'src' : files('layouts/ledwalk/layout.c', 'layouts/ledwalk/indicators.c'),
            },
            # RF bridge test image (BK3632 bench): no LEDs (no indicators.c), no key scan, never writes the settings;
            # a USB feature-report channel drives the BK3632 link lines on host request only.
            'rfbridge' : {
                'dir' : kb_dir / 'layouts/rfbridge',
                'src' : files('layouts/rfbridge/layout.c', 'layouts/rfbridge/rfbridge.c', 'layouts/rfbridge/rfb_link.c'),
                'cc_args' : ['-DRFBRIDGE_ENABLE=1'],
            },
            # Layer stack test keymap, for the simulator only (tests/test_k530_layers.py), never flashed:
            # no LEDs (no indicators.c), never writes the settings.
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
