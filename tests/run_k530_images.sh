#!/bin/sh
# Run the Redragon K530 Pro simulator tests on each of the three images of one
# build directory (debug `build` or release `build-release`), with the modules
# that apply to each image. Run it inside `nix develop` (it needs python3 and
# the patched ucsim-sh68f90 on PATH), from anywhere:
#
#   SMK_STOCK_BOOTLOADER=/path/to/k530pro_bootloader.hex tests/run_k530_images.sh build-release
#
# Images and modules:
#   default : test_k530_boot, test_k530_early_isp, test_k530_stock_boot,
#             test_k530_leds.TestRgb
#   ledwalk : test_k530_leds.TestLedWalk, test_k530_early_isp,
#             test_k530_stock_boot, and the identity, ISP report, stack and
#             P7.6 classes of test_k530_boot
#   minimal : test_k530_boot, test_k530_early_isp, test_k530_stock_boot,
#             test_k530_minimal
#
# SMK_K530_FIRMWARE, SMK_K530_LEDWALK_FIRMWARE and SMK_K530_MINIMAL_FIRMWARE
# are set from the build directory; SMK_STOCK_BOOTLOADER is passed through.
# Without it the stock-bootloader tests skip, and the run says so. Prints one
# summary line per image (PASS or FAIL) and exits non-zero if any image
# fails or an image is missing. The full output of each image is in a log
# file whose path the summary line names.

set -u

if [ $# -ne 1 ]; then
    echo "usage: $0 <build-dir>" >&2
    exit 2
fi
if [ ! -d "$1" ]; then
    echo "$0: $1: no such directory" >&2
    exit 2
fi
build=$(cd "$1" && pwd)
tests=$(cd "$(dirname "$0")" && pwd)
logs=$(mktemp -d "${TMPDIR:-/tmp}/k530-images.XXXXXX")

hex() {
    echo "$build/redragon-k530-pro_$1_smk.hex"
}

missing=0
for layout in default ledwalk minimal; do
    if [ ! -f "$(hex "$layout")" ]; then
        echo "FAIL $layout: $(hex "$layout") not built" >&2
        missing=1
    fi
done
[ "$missing" -eq 0 ] || exit 1

SMK_K530_LEDWALK_FIRMWARE=$(hex ledwalk)
SMK_K530_MINIMAL_FIRMWARE=$(hex minimal)
export SMK_K530_LEDWALK_FIRMWARE SMK_K530_MINIMAL_FIRMWARE

if [ -z "${SMK_STOCK_BOOTLOADER:-}" ]; then
    echo "note: SMK_STOCK_BOOTLOADER is not set: the stock-bootloader tests skip (this run does not clear an image for a flash)"
fi

failed=0

# run_image <layout> <unittest names...>: SMK_K530_FIRMWARE = that image.
run_image() {
    layout=$1
    shift
    log="$logs/$layout.log"
    (cd "$tests" && SMK_K530_FIRMWARE=$(hex "$layout") python3 -m unittest -v "$@") >"$log" 2>&1
    status=$?
    ran=$(sed -n 's/^Ran \([0-9]*\) tests\{0,1\} in .*/\1/p' "$log" | tail -n 1)
    result=$(grep -E '^(OK|FAILED)' "$log" | tail -n 1)
    if [ "$status" -eq 0 ]; then
        echo "PASS $layout: ${ran:-?} tests, ${result:-?} (log: $log)"
    else
        echo "FAIL $layout: ${ran:-?} tests, ${result:-no result line} (log: $log)"
        grep -E '^(FAIL|ERROR):' "$log" | sed 's/^/    /'
        failed=1
    fi
}

run_image default test_k530_boot test_k530_early_isp test_k530_stock_boot test_k530_leds.TestRgb
run_image ledwalk test_k530_leds.TestLedWalk test_k530_early_isp test_k530_stock_boot \
    test_k530_boot.TestK530Identity test_k530_boot.TestK530Isp test_k530_boot.TestK530Stack test_k530_boot.TestK530Power
run_image minimal test_k530_boot test_k530_early_isp test_k530_stock_boot test_k530_minimal

exit "$failed"
