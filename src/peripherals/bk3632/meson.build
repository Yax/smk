wireless_modules += {
    'bk3632' : {
        'src' : files('bb_spi.c', 'rf_controller.c'),
        'inc' : [meson.current_source_dir(), inc_peripherals],
        'args' : ['-DRF_ENABLED=1'],
    },
    # The driver without RF_ENABLED: the core starts no link (no rf_init, no
    # link, sleep or status traffic) and reports stay USB-only. The board's own
    # code sends transmit-only frames (redragon-k530-pro: host LEDs).
    'bk3632-usb-leds' : {
        'src' : files('bb_spi.c', 'rf_controller.c'),
        'inc' : [meson.current_source_dir(), inc_peripherals],
        'args' : [],
    },
}
