# rfbridge

Host tool for the `rfbridge` test image of the Redragon K530 Pro (smk layout `redragon-k530-pro` / `rfbridge`).

The image takes requests over a USB HID feature report (report 8 out, report 9 in, interface 1) and drives the link lines of the BK3632 radio chip: MOT (P0.5), CS (P7.4), SCK (P4.7), MOSI (P0.7). It reads MISO (P0.6) and ACK (P4.2), but never drives them. The tool sends the requests, and it can also read what the BK3632 sends over the air (the Bluetooth or 2.4 GHz dongle hidraw node on this PC).

The tool uses only the Python standard library. Tests: `uv run pytest -q`.

## Running it

The hidraw nodes need root. Run the tool with `sudo`, and keep the config in your own home:

```
cd tools/rfbridge
sudo RFBRIDGE_CONFIG_DIR=$HOME/.config/rfbridge uv run rfbridge ping
```

Without `RFBRIDGE_CONFIG_DIR`, the config file (`config.json`) and the REPL history go to `/root/.config/rfbridge`. All examples below leave out the `sudo RFBRIDGE_CONFIG_DIR=… uv run` prefix.

If `sudo` says `uv: command not found` (uv is in `~/.local/bin`, which is not on sudo's PATH), give the full path: `sudo RFBRIDGE_CONFIG_DIR=$HOME/.config/rfbridge $HOME/.local/bin/uv run rfbridge …`. Run `uv sync` once as yourself first, so that the root run finds the environment ready and does not change it.

The tool finds the bridge by itself: USB `258a:0049`, interface 1, product name containing `K530 Pro SMK`. If there is more than one candidate, it does not guess: give `--hidraw /dev/hidrawN`. The node you give must pass the same check (258a:0049, interface 1, `K530 Pro SMK`), or the tool opens nothing and exits with 1. `--any-bridge` (only with `--hidraw`) skips that check; use it only when you know the node is the bridge.

Exit codes: 0 OK, 1 device or request error (or a failed `expect`), 2 usage error or refused command.

Global options (before the subcommand):

| Option | What it does |
| --- | --- |
| `--hidraw PATH` | the bridge's hidraw node (default: scan); it must still be 258a:0049, interface 1, `K530 Pro SMK` |
| `--any-bridge` | with `--hidraw`: open that node as the bridge without the identity check |
| `--bt [NAME]` | also open and grab the Bluetooth HID node for this command (NAME: part of its name) |
| `--dongle-id VID:PID` | the 2.4 GHz dongle's USB id |
| `--save` | save `--dongle-id` in the config file |
| `--force` | allow dangerous BK3632 commands (see "Safety rules") |
| `--no-grab` | allow key-carrying frames without a grabbed wireless node |

## Subcommands

One example each.

| Command | Example | What it does |
| --- | --- | --- |
| `ping` | `rfbridge ping` | protocol version (2), txbuf size (32), magic `rfb` |
| `pins` | `rfbridge pins` | levels of MOT, CS, SCK, MOSI, MISO, ACK, cable (P7.5), charge (P5.5), K1a (P1.0), K1b (P5.6), the MISO/ACK pull-ups, and P0CR/P0PCR/P4CR/P4PCR/P7CR/P7PCR |
| `pullup` | `rfbridge pullup miso on` | MISO or ACK pull-up on or off; prints the pins 50 µs later |
| `drive` | `rfbridge drive cs low` | set MOT, CS, SCK or MOSI by hand (`high` = release in `opendrain` mode) |
| `config` | `rfbridge config drive_mode=pushpull cs_first_us=53` | set settings, then print all of them; no argument = read only |
| `xfer` | `rfbridge xfer --mot --cs --release AA 03 0A 00 00 9E` | raw transfer, 1..32 bytes; prints the MISO bytes read at the same time and ACK before/after |
| `frame` | `rfbridge frame status-query` | send one frame `AA n cmd payload chk`, once, no retry; prints whether ACK toggled |
| `recv` | `rfbridge recv 4 --query status-query` | read N bytes (1..32), clocking out 0xFF; `--query` sends a frame first, then waits `query_read_us` |
| `watch` | `rfbridge watch 2000 miso ack mot` | count edges on MISO, ACK and MOT for MS ms (1..2000); default: all three |
| `lpd` | `rfbridge lpd` | one sweep of the MCU low-voltage detector (LPD, 16 levels 2.40–4.65 V in 0.15 V steps): mask (bit n = VDD below level n), k, cable (P7.5), and "VDD ≥ x V and < y V" |
| `lpdlog` | `rfbridge lpdlog start` | background LPD sampler: `start` (resets the stats and runs), `read`, `stop` (keeps the stats); prints the stats every time |
| `p76` | `rfbridge p76 pulse 1000 --every 5000` | P7.6 (LDO_CTRL): `low`, `high`, `mirror` (= !cable, the boot default), `read`, or `pulse LOW_MS [--every MS] [--count N]` timed by the firmware |
| `tlog` | `rfbridge tlog start --period 10 --probe 50 --bt --link-once` | time series in the keyboard's RAM (480 records), optional BT telemetry; also `read`, `stop`, `sample`, `btcfg`, `dump` |
| `leds` | `rfbridge leds on 255` | LED drain: all key LEDs static white (default layout driver, FX_SOLID), or `off` |
| `telemetry` | `rfbridge telemetry --seconds 3600` | grab the BLE keyboard ("BT5.0 KB"), decode telemetry records to CSV; needs no USB bridge |
| `sleep` | `rfbridge sleep arm-usb` | K530 sleep hooks: `read`, `disarm`, `arm-usb`, `now-rf [MS]`, `count [--seconds N]`, `config [KEY=VALUE ...]`, `log [--all]`, `clear` (see "Sleep tests") |
| `autosuspend` | `rfbridge autosuspend on` | USB runtime power management of the bridge through sysfs: `on`, `off`, `status`, `watch`, `cycle` (see "Sleep tests") |
| `usbreset` | `rfbridge usbreset` | USB reset of the bridge (`USBDEVFS_RESET` on `/dev/bus/usb/BBB/DDD`) |
| `info` | `rfbridge info` | read-only: the 8 code option bytes and the chip IDs from the flash info block, raw, plus a best-effort decode |
| `misotest` | `rfbridge misotest` | is MISO / ACK floating, driven, or driven by the BK3632? |
| `listen` | `rfbridge listen --bt` | print the wireless side's input reports with time stamps (Ctrl-C stops). Also `--dongle` or `--hidraw PATH` |
| `run` | `rfbridge run --bt test.txt` | run a script (see "Scripts") |
| `repl` | `rfbridge repl --bt` | interactive prompt: the same commands without `rfbridge`; `help`, `quit`, Ctrl-D |

`xfer` flags: `--mot` asserts MOT first, `--cs` asserts CS first, `--release` releases the lines after the bytes, `--critical` turns interrupts off during the bytes. Without `--release`, the lines stay asserted and the next `xfer` continues the same transfer. If the tool exits (or you quit the REPL) while an `xfer` left the lines asserted, it warns: release them with `xfer --release …`, or `drive cs high` then `drive mot high`.

Interrupts-off time (`xfer --critical`, and the read bytes of every `recv`): one bit takes about 5.5 µs at `sck_pad` 0, plus about 1 µs per `sck_pad` step. 32 bytes take about 1.4 ms at `sck_pad` 0, and up to about 65 ms at `sck_pad` 255. USB control transfers are NAKed meanwhile and the host retries; the keyboard's own keys are not scanned.

The image runs one short interrupt every 10 ms (its time base, the PWM2 bank as a timer): like the USB interrupt, it can stretch a bit or a `watch` step by a few µs, except while interrupts are off.

`watch` blocks the firmware's main loop for its whole MS (up to 2 s): no key scan, no USB key reports. Do not type on the bridge keyboard during a `watch`: a key that was down when it started can stay down on this host, and the host's autorepeat then repeats it.

### lpd and lpdlog

The LPD watches the MCU's supply pin (VUSB, 2.0–5.5 V). A sweep selects each of the 16 levels, waits 100 µs, and reads the flag; it takes about 1.7 ms. `k` is the number of the lowest level VDD is below (16 = above 4.65 V); the estimate is "VDD ≥ level k−1 and < level k". A mask that is not `0xFFFF << k` means the levels disagreed (noise or a supply change during the sweep); it is printed and counted as "non-monotonic". The LPD is off (LPDCON = 0) between sweeps and its interrupt is never on.

`lpdlog start` runs a sweep every 100 ms tick of the firmware's hardware time base (the PWM2 bank as a timer, one interrupt every 10 ms, no pin output). It needs no host: it keeps going while the USB 5 V is cut, as long as the battery keeps the MCU up, and across re-enumeration (no MCU reset). A main loop pass that comes late (a long `watch`) takes one sweep for the missed ticks. The stats count samples. Stats: sample count; min and max k; the same split by the cable-detect level P7.5 at the sample (0 = no USB 5 V); the last mask, k and cable level; the non-monotonic count. Counts stop at 65535 (~1.8 h). 

Battery test: `rfbridge lpdlog start`, cut the USB 5 V for ~60 s, restore it, wait for the bridge to enumerate, then `rfbridge lpdlog read` (the `cable 0` line holds the battery-only samples) and `rfbridge lpdlog stop`.

`lpdlog buckets` splits the same samples by (cable, P7.6): count, k range and mean k per bucket. `read` also shows the P7.6 level of the last sample.

### p76

P7.6 (kbdef `LDO_CTRL`, probably the battery boost enable). At boot it mirrors stock: P7.6 = !P7.5 (1 on battery, 0 with cable power), written once per main loop pass. `low` holds 0 with no auto-restore (the tool warns). `pulse LOW_MS` drives 0 for LOW_MS (100 ms ticks of the hardware time base), then mirror again; with `--every MS` it repeats (`--count N`, 0 = until changed). The firmware runs the schedule itself, so a pulse always ends without USB. Any reset (brown-out included) restarts in mirror.

### tlog

One record every `--period` seconds, counted from `start` on the 10 ms hardware time base (LED drain on or off): `k_now` (LPD k with P7.6 as driven and the LEDs as they are), then with `--probe MS` a sequence: blank the LEDs (if the drain is on), P7.6 = 0 (boost off), wait MS ms, `k_blank0`, `k_blank50` `--mid` ms after P7.6 = 0 (default 50), `k_blank2` `--blank` ms after it (default 2000, max 5000), then P7.6 back, and the LEDs back once the boost has settled (see `leds`). `k_lit` is always empty: the LEDs are never lit with the boost off. The waits after the first sweep run on the time base: the main loop and host ops keep running. Without `--probe` the four are empty. Flags (cable, P7.6, LED drain, pulse mode, BT sent, ACK, non-monotonic sweep). Ring of 400 records (66 min at 10 s). It runs on without USB (suspend, bus reset, cable cut) until `stop`, a new `start` or a reset. `tlog start` stores the host start time in the out dir (`tlog-state.json`); `tlog dump` reads the whole ring, times each record from the firmware's ticks (100 ms each, anchored at the read) and writes `tlog-<time>.csv`; it also prints the ms/tick the host clock measured since `start` as a check. `--calibrate` uses that host figure instead (the fallback if the MCU clock is off). `tlog sample` takes one record now.

BT telemetry (`--bt`; only while the cable bit is 0 unless `--always`): after each record the firmware sends five cmd 0x02 key frames and the empty one, 20 ms apart. Frame i: k1 = base + 11 + i, k2..k5 = base + one nibble each of the telemetry bytes `[seq u16, k_now, k_lit, k_blank0, k_blank50, k_blank2, rflags, 0, chk]`. Base 0x68 (F13..F24, Execute..Select) by default, `tlog btcfg --base USAGE --link N` changes it and the BT link for `--link-once` / `--link-each` (link-mode `[0, N]`, never pairing). `--wake` sends cmd 0x0B first. These keys type on a host that does not grab the device: run `telemetry` first.

`telemetry` finds the Bluetooth HID node by name, grabs its event nodes, decodes the records into `telemetry-<date>.csv` and logs every raw report in `telemetry-<date>.raw.log`. It rescans every 2 s while the device is away. Output directory: `$RFBRIDGE_OUT_DIR`, else `<project>/tmp/rfb-hw`; files made under sudo are given back to the sudo user.

### leds

`leds on [B]` turns on the LED drain: the default layout's RGB matrix driver (verified on the board) with FX_SOLID white at brightness B (firmware cap `RFB_LEDS_BRIGHTNESS_MAX` = 255, the default layout's maximum; stock's maximum white measures the same). It starts the timer 2 tick (LED subframes and an unused key sweep); the time base (PWM2) is not affected. While it is on, every link burst (xfer, frame, recv, telemetry) runs with interrupts off; `watch` timing is stretched by the tick. `leds off` stops the tick, parks the PWMs and clears every sink. Off at boot.

Power gate (firmware, always on): on battery (cable bit P7.5 = 0) the LEDs are lit only while P7.6 = 1 and has been 1 for at least `BOOST_SETTLE_MS` (50 ms, `rfb_leds.h`). `leds on` on battery starts dark and lights after that time. `leds on` on battery with `p76 low` is refused (status POWER). `p76 low` or a `pulse` low phase on battery darkens the LEDs at once, and they come back 50 ms after P7.6 = 1. Cable pulled: dark at once (also from the 10 ms timer interrupt while an op runs), back 50 ms after the boost is on. With cable power there is no wait.

### info

Reads the flash info block with FAC = 1 and MOVC reads only (smk `flash_read_into`, interrupts off, FLASHCON = 0 after); it never erases or programs. Data: code options 0x1006–0x1009 and 0x1100–0x1103, part number (0x1209, 5 bytes), ID code (0x127B, 5), customer ID (0x1000, 4), operation number (0x1004, 2), serial number (0x103C, 4). The decode of LVR, OSC2SEL, IOV0/IOV1, OSC and WDT uses bit positions inferred from the E-YOOSO Z11 example in smk `docs/keyboards/nuphy-air60.md`; the datasheet (§8.11) gives only the field values. Keep the raw bytes as the record.

`frame` takes a name or a number, then the payload in hex. Names: `link-mode`, `key-report`, `maintenance`, `test-2g4`, `test-ble`, `clear-pairings`, `emi-test`, `test-bt3`, `cmd-04`, `consumer`, `usb-mode`, `host-leds`, `bt-name`, `status-query`, `wake`, `wake-nudge`. Most have a default payload; `rfbridge frame --help` lists them. Example: `frame link-mode 01 01` = pairing on BT1. `frame link-mode 00 00` = 2.4G.

Hex input: `AA 03`, `aa03`, `0xAA`, `AA:03` all work.

### config keys

| Key | Values | Default |
| --- | --- | --- |
| `drive_mode` | `opendrain` (low = output 0; high = input with pull-up), `pushpull` (output, latch toggled, as stock) | `opendrain` |
| `idle_mode` | `pullup`, `float`, `drive_high`: the line state after an op that releases the lines, and at boot | `pullup` |
| `mot_cs_us` | 0..1000 µs from MOT low to CS low | 3 |
| `cs_first_us` | 0..1000 µs from CS low to the first bit | 100 |
| `query_read_us` | 0..1000 µs from the status query to the read (`recv --query`) | 200 |
| `sck_pad` | 0..255 NOPs per half bit | 0 |

CONFIG never moves a pin. A new `idle_mode` takes effect at the next op that releases the lines (`xfer --release`, `frame`, `recv`).

### Values the firmware refuses

The firmware answers BAD_ARG and changes no pin for: a LOAD offset over 28, XFER length 0 or over 32, FRAME n 0 or over 29, RECV count 0 or over 32, WATCH 0 or over 2000 ms, an LPDLOG action over 3, a P76 mode other than 0-3/0xFF or a bad pulse, a bad TLOG action/period/probe/flag/base/link, a LEDS state over 1, an unknown config key or an out-of-range value, and extra flag bits (XFER flags over 0x0F, RECV flags over 0x01). An unknown op gives BAD_OP. The tool checks these before it sends, so you normally see a usage error instead.

### watch output

- `first levels` covers only the watched lines.
- Edge counts and time stamps saturate at 0xFFFF. A saturated count prints as `≥ 65535`. A time stamp of 0xFFFF (10 µs units) prints as `≥ 655.35 ms`.
- At most 6 edges are listed with their time.
- Interrupts stay on during a watch, so on hardware it takes longer than its MS. The tool waits MS × 5 + 1 s (measured on the K530 Pro: a 400 ms watch takes about 1.6 s).

### misotest

It uses only PINS, PULLUP, the status query (cmd 0x0A `[0, 0]`), RECV and a CONFIG read. It never sends cmd 0x03. Both pull-ups end off (the boot state), also after an error.

Steps: one PINS reading before any pull-up is turned on; per line, 5 rounds of pull-up off / on, then pull-up on, off, and 10 PINS readings 10 ms apart (about 100 ms) to see whether the level decays; then 3 status queries, each followed by a 4-byte read.

A floating CMOS input keeps its charge far longer than the 50 µs that PULLUP waits, and often longer than 100 ms. So a line that reads 1 all the time can be driven high, or floating and still charged: the PINS readings alone cannot tell. Verdict per line, one of five values:

| Verdict | Meaning |
| --- | --- |
| `stays-high` | the level is 1 before, during and after the pull-up rounds, with no decay: driven high, **or** floating and holding charge. Not proof of a driver |
| `driven-low` | the level stays 0, also with the pull-up on |
| `floating` | the level follows the pull-up in at least 4 of 5 rounds; or it was 0 before any pull-up was on and 1 after; or it decays to 0 after the pull-up goes off |
| `inconclusive` | none of the above |
| `driven` | MISO only: at least one valid status reply (`BB chk s0 s1`); the note says "BK3632 answers" |

Only the status replies (`driven`) and `watch` edges prove that something drives a line. The readings show the level before any pull-up, the pull-up → level pairs, the levels after the pull-up went off, the status replies, and for ACK how many frames toggled it. ACK toggling is reported in the readings, not in the verdict.

## Sleep tests

These commands test the K530 sleep code (`user_sleep.c`) in the bridge image. At boot the image never sleeps (`disarm` state, empty log). Every `sleep` and `autosuspend` command writes its output with the host time to `sleep-<date>.log` in the output directory (`$RFBRIDGE_OUT_DIR`, else `<project>/tmp/rfb-hw`).

| Command | What it does |
| --- | --- |
| `rfbridge sleep read` | the state: arm (`off`, `usbon`, `rf`, `cnt`), allow bits, sleeps since boot, log total, USB suspend interrupts, awake time |
| `rfbridge sleep disarm` | never sleep (the boot state); cancels a pending `now-rf` and `count` |
| `rfbridge sleep arm-usb` | a USB sleep on each bus suspend while the cable is in, until `disarm` |
| `rfbridge sleep now-rf 500` | one RF sleep after 500 ms (0..5000, default 500). The keyboard leaves USB (it comes back after the wake). The tool closes the node at once; the next command finds the keyboard again. Refused (BUSY) while `tlog` runs |
| `rfbridge sleep count --seconds 10` | count USB suspend interrupts without sleeping: starts the count, waits 10 s, prints the count, the first 8 time stamps and their mean spacing in ms. Without `--seconds`: only starts the count |
| `rfbridge sleep config trig_rf=both rf_after=0c` | set options, then print all of them; no argument = read only |
| `rfbridge sleep log` | the newest wake record, decoded, with `est_wake` and `asleep` (below); `--all`: every record held (at most 8) |
| `rfbridge sleep clear` | empty the wake log; seq numbers run on |
| `rfbridge autosuspend on --delay-ms 2000 --wakeup enabled` | writes `power/autosuspend_delay_ms`, `power/wakeup`, then `power/control = auto` (the defaults are shown) |
| `rfbridge autosuspend off` | `power/control = on`: the kernel resumes the device |
| `rfbridge autosuspend status` | `control`, `runtime_status`, `wakeup`, `autosuspend_delay_ms`, `runtime_suspended_time` |
| `rfbridge autosuspend watch --seconds 60` | polls `runtime_status` every 100 ms and prints each change, plus new kernel lines with `usb` from `/dev/kmsg` |
| `rfbridge autosuspend cycle --count 10 --suspended-ms 2000` | per cycle: `on`, wait for `suspended`, wait 2 s, `off`, wait for `active`; then the newest wake record must be new and have the wake bit `USB_RESUME`. Prints `pass X / fail Y`; exit 1 if a cycle failed. Run `sleep arm-usb` first |
| `rfbridge usbreset` | USB reset of the bridge |

`sleep config` keys: `hfon` (0/1: 24 MHz RC on in USB sleep), `trig_usb` and `trig_rf` (`low`, `falling`, `both`: wake interrupt trigger), `p70` (0/1: P7.0 also wakes), `rf_before` (`none`, `0b`: cmd 0x0B before an RF sleep), `rf_after` (`none`, `mot`, `0b`, `0c`: after an RF sleep, MOT low or a frame), `usb_pins` (0/1: D+/D− low in RF sleep), `k1a_pullup_off` (0/1: P1.0 pull-up off in sleep), `bt` (0/1: send the wake record over BT on battery). 0/1 keys also take `off`/`on`. A bad key or value is a usage error (exit 2), and nothing is sent.

Wake record: seq, mode (RF or USB), wake source (`INT4` = key or P7.0, `USB_RESUME`, `USB_RESET`, `USB_PLUG`), pins after the wake (P7.5, P7.6, K1a, K1b), row levels (0 = a key on that row), the options (packed), the awake time before the sleep and after the wake, and the suspend interrupt count. The firmware time base stops in sleep, so `t_before` and `t_after` are awake time. `sleep log` reads the time base, then estimates the wake time: `est_wake = host time - (now - t_after) × 10 ms`. `sleep now-rf` and `autosuspend on` store the host time and their delay in `sleep-state.json`; `asleep ≈ est_wake - (that time + delay)`.

BT copy: on battery with `bt=1`, after a wake the firmware sends the record as three telemetry messages (seq `0xE000 + rec.seq × 4 + i`, 6 record bytes each). `rfbridge telemetry` assembles them and prints and logs `sleep record seq …`. Sending them blocks the firmware main loop for about 330 ms after the wake.

Root and sysfs: `autosuspend` writes under `/sys/bus/usb/devices/<dev>/power/` and `usbreset` opens `/dev/bus/usb/BBB/DDD`: both need `sudo`. `autosuspend watch` needs root to read `/dev/kmsg`; without it, it warns and shows only the status changes. The tool finds the USB device from the bridge's hidraw node (`/sys/class/hidraw/hidrawN/device`, up to the directory with `idVendor` = `258a`). `RFBRIDGE_SYSFS_ROOT` (default `/sys`) moves the sysfs root, for the tests. `autosuspend on` and `cycle` close the hidraw node first, so the tool itself does not hold the device awake.

After a replug, the first request sometimes times out. The tool sends the first request after it opens the node once more on a timeout (not `xfer`, `frame` or `recv`: they may have reached the BK3632 already).

## Scripts

`rfbridge run [--bt [NAME] | --dongle | --hidraw PATH] SCRIPT`. One step per line:

- `# comment` and blank lines are skipped.
- any subcommand except `repl`, `run` and `listen`, with the same safety checks as on the command line.
- `sleep MS`
- `expect HEX… [within MS]`: wait for the next wireless input report that starts with these bytes (default 1000 ms). It needs a wireless side (`--bt`, `--dongle` or `--hidraw`).

The tool parses every line before the first one runs: a bad line runs nothing. The first failing step stops the script.

Before each command step, the tool reads the wireless reports that are already queued, without waiting, and prints them as `drained stale wireless report: …`. So an `expect` only matches a report that came after the command before it. Put the `expect` right after the command whose answer it checks.

When the script ends (passed or failed) and its last key frame (`frame key-report` / `frame consumer`, or `recv --query` with one) still held a key, the tool sends the empty report of the same cmd (key-report: `[0 × 6, flag 01, 21 × 00]`; consumer: 10 × 00). The REPL and single commands do the same when the tool exits. This happens only while the bridge is still open.

The key report payload is 28 bytes: `[mods, k1, k2, k3, k4, k5, flag, 21 × 00]` (smk `rf_send_kro_report`; flag = 1 on an empty report).

Example (the first byte of a BT report is its report ID; check it with `listen` first). The `expect` checks for the release, after the release frame, so a failed `expect` never leaves F13 held:

```
# press and release F13 (HID usage 0x68)
frame key-report 00 68 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
sleep 100
frame key-report 00 00 00 00 00 00 01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
expect 01 00 00 00 within 500
```

## Safety rules

### Dangerous BK3632 commands (refused, exit 2; `--force` sends them)

- cmd 0x03 mode 02 (clear all BT pairings) and mode 03 (EMI test: the radio transmits all the time). Any frame `AA n 03 02 …` or `AA n 03 03 …` is refused, whatever the length byte `n` is.
- The same bytes hidden in raw `xfer` bytes, or in a `frame` payload, are refused too.
- The same bytes split over several `xfer` calls while CS stays asserted (no `--release` in between) are refused too.
- Bytes that end with the start of a frame (`AA`, `AA n` or `AA n 03`) while CS stays asserted are refused: the next `xfer` could complete a dangerous command.
- Known false positive: a harmless `frame` whose checksum byte is 0xAA is refused (about 1 frame in 256). Check the frame, then use `--force`.

### Key-carrying frames (cmd 0x02 key report, cmd 0x05 consumer)

These type on the paired host. The tool refuses them unless a grabbed wireless listener is open in the same process, or `--no-grab` is given. Open one with the global `--bt [NAME]`, or with the wireless options of `run`, `repl` and `listen`: `--bt [NAME]`, `--dongle` or `--hidraw PATH` after the subcommand (for example `run --dongle test.txt`). The global `--hidraw` (before the subcommand) is the bridge node, not a wireless side.

- The grab: the tool holds (`EVIOCGRAB`) the `/dev/input/event*` nodes of every HID sibling of the same physical device. The desktop then sees none of its keys. The grab ends when the tool exits, also on Ctrl-C or an error.
- After a key frame, the tool reads the wireless side for 0.5 s before it lets go of the grab, and prints what came.
- Before each key frame the tool checks the grab again. If a grabbed node is gone, or a new event node appeared (for example after a re-pairing), it closes the listener and refuses. In the REPL, restart the REPL to grab again.
- If no event node can be grabbed, key frames stay refused.

### Not covered by the checks

- Manual bit-banging with `drive sck` / `drive mosi` while CS is asserted is not checked: the tool cannot see which bytes those edges form. A dangerous command typed bit by bit goes out. Use it only on purpose.

### Other rules

- The image never writes flash, and sends nothing to the BK3632 at boot. Only your requests cause link traffic.
- Never add `rfbridge` to `tests/run_k530_images.sh`: that script is the flash gate for the other images. Only the user decides whether the bridge may be flashed.
- The bridge is never the first image flashed on a board. The hardware procedure is in the redragon project, `docs/rfbridge-hardware-session.md`.
