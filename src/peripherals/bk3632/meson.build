wireless_modules += {
    'bk3632' : {
        'src' : files('bb_spi.c', 'rf_controller.c'),
        'inc' : [meson.current_source_dir(), inc_peripherals],
        'args' : ['-DRF_ENABLED=1'],
    },
    # Frame format only (bk3632_frame.h): the board has its own pin code,
    # and the core starts no link.
    'bk3632-frame' : {
        'src' : files('bk3632_frame.c'),
        'inc' : [meson.current_source_dir()],
        'args' : [],
    },
}
