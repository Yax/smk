wireless_modules += {
    'bk3632' : {
        'src' : files('bb_spi.c', 'rf_controller.c'),
        'inc' : [meson.current_source_dir(), inc_peripherals],
        'args' : ['-DRF_ENABLED=1'],
    },
    # Transmit-only frames for a BK3632 that never answers (bk3632_tx.h); the
    # core starts no link and reports stay USB-only.
    'bk3632-tx' : {
        'src' : files('bk3632_tx.c', 'bk3632_frame.c'),
        'inc' : [meson.current_source_dir(), inc_peripherals],
        'args' : [],
    },
}
