#!/bin/sh
# Run the Redragon K530 Pro simulator tests on each of the four images of one
# build directory (debug `build` or release `build-release`), with the modules
# that apply to each image. Run it inside `nix develop` (it needs python3 and
# the patched ucsim-sh68f90), from anywhere:
#
#   SMK_STOCK_BOOTLOADER=/path/to/k530pro_bootloader.hex tests/run_k530_images.sh build-release
#   tests/run_k530_images.sh --no-stock-bootloader build      # never PASS, see below
#
# Images and modules:
#   default : test_k530_boot, test_k530_early_isp, test_k530_stock_boot,
#             test_k530_debounce, test_k530_leds.TestRgb,
#             test_k530_host_leds, test_k530_wireless
#   ledwalk : test_k530_leds.TestLedWalk, test_k530_early_isp,
#             test_k530_stock_boot, test_k530_debounce, and the identity, ISP
#             report, stack and P7.6 classes of test_k530_boot
#   minimal : test_k530_boot, test_k530_early_isp, test_k530_stock_boot,
#             test_k530_debounce, test_k530_minimal
#   layertest : test_k530_layers
#
# SMK_K530_FIRMWARE, SMK_K530_LEDWALK_FIRMWARE, SMK_K530_MINIMAL_FIRMWARE and
# SMK_K530_LAYERTEST_FIRMWARE are set from the build directory; SMK_STOCK_BOOTLOADER is passed through.
#
# Verdict per image, one summary line each:
#   PASS        unittest passed, at least one test ran, and every skip is an
#               allowed one (table below).
#   FAIL        a failure or error, no test ran, or a skip that is not allowed
#               (for example every test skipping because the simulator is
#               missing).
#   INCOMPLETE  --no-stock-bootloader was given: the stock-bootloader tests
#               skip, so the run cannot clear an image. Never PASS.
# Exit status: 0 only if all four lines are PASS; 1 on any FAIL; 3 if the
# run is INCOMPLETE; 2 on a usage or setup error (nothing run).
#
# Allowed skips. A build without .cdb files is a release build (meson's debug
# build passes --debug, which writes a .cdb next to each .hex). Only these
# skips are allowed, by reason text, at most this many per image:
#
#   image     debug build   release build
#   default   0             7: the debug banner test ("release image: the
#                              banner ..."), test_led_map and the 5 layer
#                              colour tests that read led_fb ("release image:
#                              the .map has no static symbols ...")
#   ledwalk   0             1: the debug banner test
#   minimal   0             1: the debug banner test
#   layertest 0             0
#
# With --no-stock-bootloader, skips whose reason starts with
# "SMK_STOCK_BOOTLOADER not set" are allowed too (and the line is INCOMPLETE).

set -u

usage() {
    echo "usage: $0 [--no-stock-bootloader] <build-dir>" >&2
    exit 2
}

no_stock=0
if [ "${1:-}" = "--no-stock-bootloader" ]; then
    no_stock=1
    shift
fi
[ $# -eq 1 ] || usage
if [ ! -d "$1" ]; then
    echo "$0: $1: no such directory" >&2
    exit 2
fi
build=$(cd "$1" && pwd)
tests=$(cd "$(dirname "$0")" && pwd)

# The simulator: the same lookup as tests/sim.py find_sim().
sim=${SMK_UCSIM:-}
if [ -z "$sim" ]; then
    sim=$(command -v ucsim-sh68f90 || true)
fi
if [ -z "$sim" ] && [ -x "$tests/../result/bin/ucsim-sh68f90" ]; then
    sim="$tests/../result/bin/ucsim-sh68f90"
fi
if [ -z "$sim" ] || ! "$sim" -v >/dev/null 2>&1; then
    echo "$0: the patched simulator ucsim-sh68f90 is not found or does not run (${sim:-not on PATH})." >&2
    echo "Run this inside \`nix develop\`, or set SMK_UCSIM to its path. Nothing was run." >&2
    exit 2
fi
SMK_UCSIM=$sim
export SMK_UCSIM

if [ "$no_stock" -eq 1 ]; then
    unset SMK_STOCK_BOOTLOADER
    echo "note: --no-stock-bootloader: the stock-bootloader tests skip; every line is INCOMPLETE, never PASS"
elif [ -z "${SMK_STOCK_BOOTLOADER:-}" ] || [ ! -f "$SMK_STOCK_BOOTLOADER" ]; then
    echo "$0: SMK_STOCK_BOOTLOADER is ${SMK_STOCK_BOOTLOADER:+not a file: }${SMK_STOCK_BOOTLOADER:-not set}." >&2
    echo "Set it to the stock bootloader dump, for example" >&2
    echo "  SMK_STOCK_BOOTLOADER=/home/yacine/redragon/dumps/k530pro_bootloader.hex $0 $1" >&2
    echo "or pass --no-stock-bootloader (the run is then INCOMPLETE, never PASS). Nothing was run." >&2
    exit 2
fi

hex() {
    echo "$build/redragon-k530-pro_$1_smk.hex"
}

missing=0
for layout in default ledwalk minimal layertest; do
    if [ ! -f "$(hex "$layout")" ]; then
        echo "FAIL $layout: $(hex "$layout") not built" >&2
        missing=1
    fi
done
[ "$missing" -eq 0 ] || exit 1

if [ -f "$build/redragon-k530-pro_default_smk.cdb" ]; then
    buildtype=debug
else
    buildtype=release
fi
echo "build: $build ($buildtype: $( [ "$buildtype" = debug ] && echo ".cdb present" || echo "no .cdb"))"

SMK_K530_LEDWALK_FIRMWARE=$(hex ledwalk)
SMK_K530_MINIMAL_FIRMWARE=$(hex minimal)
SMK_K530_LAYERTEST_FIRMWARE=$(hex layertest)
export SMK_K530_LEDWALK_FIRMWARE SMK_K530_MINIMAL_FIRMWARE SMK_K530_LAYERTEST_FIRMWARE

logs=$(mktemp -d "${TMPDIR:-/tmp}/k530-images.XXXXXX")
failed=0
incomplete=0

# allowed_release <layout>: how many "release image:" skips that image may have.
allowed_release() {
    case $1 in
        default) echo 7 ;;
        layertest) echo 0 ;;
        *) echo 1 ;;
    esac
}

# run_image <layout> <unittest names...>: SMK_K530_FIRMWARE = that image.
run_image() {
    layout=$1
    shift
    log="$logs/$layout.log"
    (cd "$tests" && SMK_K530_FIRMWARE=$(hex "$layout") python3 -m unittest -v "$@") >"$log" 2>&1
    status=$?
    ran=$(sed -n 's/^Ran \([0-9]*\) tests\{0,1\} in .*/\1/p' "$log" | tail -n 1)
    result=$(grep -E '^(OK|FAILED)' "$log" | tail -n 1)
    skipped=$(echo "$result" | sed -n 's/.*skipped=\([0-9]*\).*/\1/p')
    skipped=${skipped:-0}
    skip_lines=$(grep -c " skipped '" "$log")
    release_skips=$(grep -c " skipped 'release image: " "$log")
    stock_skips=$(grep -c " skipped 'SMK_STOCK_BOOTLOADER not set" "$log")
    reasons=""
    if [ "$status" -ne 0 ]; then
        reasons="unittest failed"
    elif [ "${ran:-0}" -eq 0 ]; then
        reasons="no test ran"
    else
        allowed=0
        if [ "$buildtype" = release ]; then
            allowed=$(allowed_release "$layout")
            if [ "$release_skips" -gt "$allowed" ]; then
                reasons="$release_skips release-image skips, at most $allowed allowed"
            fi
        elif [ "$release_skips" -gt 0 ]; then
            reasons="$release_skips release-image skips on a debug build"
        fi
        other=$((skip_lines - release_skips - (no_stock == 1 ? stock_skips : 0)))
        if [ "$other" -gt 0 ]; then
            reasons="${reasons:+$reasons; }$other skip(s) not allowed"
        fi
        if [ "$skip_lines" -ne "$skipped" ]; then
            reasons="${reasons:+$reasons; }skip count $skipped but $skip_lines skip lines"
        fi
    fi
    if [ -n "$reasons" ]; then
        echo "FAIL $layout: ${ran:-?} tests, ${result:-no result line}: $reasons (log: $log)"
        grep -E '^(FAIL|ERROR):' "$log" | sed 's/^/    /'
        grep " skipped '" "$log" | grep -v " skipped 'release image: " | sed 's/^/    /'
        failed=1
    elif [ "$no_stock" -eq 1 ]; then
        echo "INCOMPLETE $layout: ${ran:-?} tests, ${result:-?}; stock-bootloader tests skipped (log: $log)"
        incomplete=1
    else
        echo "PASS $layout: ${ran:-?} tests, ${result:-?} (log: $log)"
    fi
}

run_image default test_k530_boot test_k530_early_isp test_k530_stock_boot test_k530_debounce test_k530_leds.TestRgb test_k530_host_leds test_k530_wireless
run_image ledwalk test_k530_leds.TestLedWalk test_k530_early_isp test_k530_stock_boot test_k530_debounce \
    test_k530_boot.TestK530Identity test_k530_boot.TestK530Isp test_k530_boot.TestK530Stack test_k530_boot.TestK530Power
run_image minimal test_k530_boot test_k530_early_isp test_k530_stock_boot test_k530_debounce test_k530_minimal
run_image layertest test_k530_layers

if [ "$failed" -ne 0 ]; then
    exit 1
fi
if [ "$incomplete" -ne 0 ]; then
    exit 3
fi
exit 0
