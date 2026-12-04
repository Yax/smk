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

The tool finds the bridge by itself: USB `258a:0049`, interface 1, product name containing `K530 Pro SMK`. If there is more than one candidate, it does not guess: give `--hidraw /dev/hidrawN`.

Exit codes: 0 OK, 1 device or request error (or a failed `expect`), 2 usage error or refused command.

Global options (before the subcommand):

| Option | What it does |
| --- | --- |
| `--hidraw PATH` | the bridge's hidraw node (default: scan) |
| `--bt [NAME]` | also open and grab the Bluetooth HID node for this command (NAME: part of its name) |
| `--dongle-id VID:PID` | the 2.4 GHz dongle's USB id |
| `--save` | save `--dongle-id` in the config file |
| `--force` | allow dangerous BK3632 commands (see "Safety rules") |
| `--no-grab` | allow key-carrying frames without a grabbed wireless node |

## Subcommands

One example each.

| Command | Example | What it does |
| --- | --- | --- |
| `ping` | `rfbridge ping` | protocol version (1), txbuf size (32), magic `rfb` |
| `pins` | `rfbridge pins` | levels of MOT, CS, SCK, MOSI, MISO, ACK, cable (P7.5), charge (P5.5), K1a (P1.0), K1b (P5.6), the MISO/ACK pull-ups, and P0CR/P0PCR/P4CR/P4PCR/P7CR/P7PCR |
| `pullup` | `rfbridge pullup miso on` | MISO or ACK pull-up on or off; prints the pins 50 µs later |
| `drive` | `rfbridge drive cs low` | set MOT, CS, SCK or MOSI by hand (`high` = release in `opendrain` mode) |
| `config` | `rfbridge config drive_mode=pushpull cs_first_us=53` | set settings, then print all of them; no argument = read only |
| `xfer` | `rfbridge xfer --mot --cs --release AA 03 0A 00 00 9E` | raw transfer, 1..32 bytes; prints the MISO bytes read at the same time and ACK before/after |
| `frame` | `rfbridge frame status-query` | send one frame `AA n cmd payload chk`, once, no retry; prints whether ACK toggled |
| `recv` | `rfbridge recv 4 --query status-query` | read N bytes (1..32), clocking out 0xFF; `--query` sends a frame first, then waits `query_read_us` |
| `watch` | `rfbridge watch 2000 miso ack mot` | count edges on MISO, ACK and MOT for MS ms (1..2000); default: all three |
| `misotest` | `rfbridge misotest` | is MISO / ACK floating, driven, or driven by the BK3632? |
| `listen` | `rfbridge listen --bt` | print the wireless side's input reports with time stamps (Ctrl-C stops). Also `--dongle` or `--hidraw PATH` |
| `run` | `rfbridge run --bt test.txt` | run a script (see "Scripts") |
| `repl` | `rfbridge repl --bt` | interactive prompt: the same commands without `rfbridge`; `help`, `quit`, Ctrl-D |

`xfer` flags: `--mot` asserts MOT first, `--cs` asserts CS first, `--release` releases the lines after the bytes, `--critical` turns interrupts off during the bytes. Without `--release`, the lines stay asserted and the next `xfer` continues the same transfer.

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

The firmware answers BAD_ARG and changes no pin for: a LOAD offset over 28, XFER length 0 or over 32, FRAME n 0 or over 29, RECV count 0 or over 32, WATCH 0 or over 2000 ms, an unknown config key or an out-of-range value, and extra flag bits (XFER flags over 0x0F, RECV flags over 0x01). An unknown op gives BAD_OP. The tool checks these before it sends, so you normally see a usage error instead.

### watch output

- `first levels` covers only the watched lines.
- Edge counts and time stamps saturate at 0xFFFF. A saturated count prints as `≥ 65535`. A time stamp of 0xFFFF (10 µs units) prints as `≥ 655.35 ms`.
- At most 6 edges are listed with their time.
- Interrupts stay on during a watch, so on hardware it takes longer than its MS. The tool waits MS × 2 + 1 s.

### misotest

It uses only PINS, PULLUP, the status query (cmd 0x0A `[0, 0]`), RECV and a CONFIG read. It never sends cmd 0x03. Both pull-ups end off (the boot state), also after an error.

Steps: 5 rounds of pull-up off / on per line, then 3 status queries, each followed by a 4-byte read.

Verdict per line, one of five values:

| Verdict | Meaning |
| --- | --- |
| `driven-high` | the level stays 1 with the pull-up off and on |
| `driven-low` | the level stays 0 with the pull-up off and on |
| `floating` | the level follows the pull-up in at least 4 of 5 rounds |
| `inconclusive` | none of the above |
| `driven` | MISO only: at least one valid status reply (`BB chk s0 s1`); the note says "BK3632 answers" |

The readings show the pull-up → level pairs, the status replies, and for ACK how many frames toggled it. ACK toggling is reported in the readings, not in the verdict.

## Scripts

`rfbridge run [--bt [NAME] | --dongle | --hidraw PATH] SCRIPT`. One step per line:

- `# comment` and blank lines are skipped.
- any subcommand except `repl`, `run` and `listen`, with the same safety checks as on the command line.
- `sleep MS`
- `expect HEX… [within MS]`: wait for the next wireless input report that starts with these bytes (default 1000 ms). It needs a wireless side (`--bt`, `--dongle` or `--hidraw`).

The tool parses every line before the first one runs: a bad line runs nothing. The first failing step stops the script.

Example (the first byte of a BT report is its report ID; check it with `listen` first):

```
# press and release F13 (HID usage 0x68)
frame key-report 00 68 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
expect 01 00 00 68 within 500
frame key-report 00 00 00 00 00 00 01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
```

## Safety rules

### Dangerous BK3632 commands (refused, exit 2; `--force` sends them)

- cmd 0x03 mode 02 (clear all BT pairings) and mode 03 (EMI test: the radio transmits all the time). Any frame `AA n 03 02 …` or `AA n 03 03 …` is refused, whatever the length byte `n` is.
- The same bytes hidden in raw `xfer` bytes, or in a `frame` payload, are refused too.
- The same bytes split over several `xfer` calls while CS stays asserted (no `--release` in between) are refused too.
- Bytes that end with the start of a frame (`AA`, `AA n` or `AA n 03`) while CS stays asserted are refused: the next `xfer` could complete a dangerous command.
- Known false positive: a harmless `frame` whose checksum byte is 0xAA is refused (about 1 frame in 256). Check the frame, then use `--force`.

### Key-carrying frames (cmd 0x02 key report, cmd 0x05 consumer)

These type on the paired host. The tool refuses them unless a grabbed wireless listener is open in the same process (`--bt`, `run --bt`, `repl --bt`, `--dongle`, `--hidraw`), or `--no-grab` is given.

- The grab: the tool holds (`EVIOCGRAB`) the `/dev/input/event*` nodes of every HID sibling of the same physical device. The desktop then sees none of its keys. The grab ends when the tool exits, also on Ctrl-C or an error.
- After a key frame, the tool reads the wireless side for 0.5 s before it lets go of the grab, and prints what came.
- Before each key frame the tool checks the grab again. If a grabbed node is gone, or a new event node appeared (for example after a re-pairing), it closes the listener and refuses. In the REPL, restart the REPL to grab again.
- If no event node can be grabbed, key frames stay refused.

### Other rules

- The image never writes flash, and sends nothing to the BK3632 at boot. Only your requests cause link traffic.
- Never add `rfbridge` to `tests/run_k530_images.sh`: that script is the flash gate for the other images. Only the user decides whether the bridge may be flashed.
- The bridge is never the first image flashed on a board. The hardware procedure is in the redragon project, `docs/rfbridge-hardware-session.md`.
