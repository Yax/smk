"""BK3632 commands we know (MCU -> BK3632 frames ``AA, n, cmd, payload, chk``).

Sources: the stock firmware RE notes (``re/NOTES.md`` in the redragon project)
and smk ``src/peripherals/bk3632/rf_controller.c`` (from the NuPhy Air60).
"""

from __future__ import annotations

from dataclasses import dataclass

from .protocol import FRAME_MAGIC, frame_checksum

NOTES_SEEN = 're/NOTES.md "BK3632 commands seen"'
NOTES_LINK = 're/NOTES.md "BK3632 link"'


def _smk(function: str) -> str:
    return f"smk rf_controller.c {function}"


@dataclass(frozen=True)
class Command:
    name: str
    cmd: int
    payload_hint: str
    meaning: str
    source: str
    dangerous: bool = False
    carries_keys: bool = False
    # Payload sent when the user gives only the name; None = the user must give it.
    default_payload: bytes | None = None


# cmd 0x03 parameter -> (name, meaning, dangerous). K916 reference via re/NOTES.md.
CMD03_PARAMS = {
    0x00: ("test-2g4", "2.4G RF test mode", False),
    0x01: ("test-ble", "BLE RF test mode", False),
    0x02: ("clear-pairings", "clear all stored BT pairings (stock: factory reset only)", True),
    0x03: ("emi-test", "EMI test mode (radio transmits continuously)", True),
    0x04: ("test-bt3", "BT3.0 RF test mode", False),
}
DANGEROUS_CMD = 0x03
DANGEROUS_PARAMS = {p for p, (_, _, d) in CMD03_PARAMS.items() if d}

# Commands whose payload is HID key data: a test send types on the paired host.
KEY_CMDS = frozenset({0x02, 0x05})


COMMANDS: list[Command] = [
    Command(
        "link-mode", 0x01, "[pairing 0/1, link 0=2.4G 1..3=BT1..3]",
        "select the link (2.4G, BT1-3); pairing=1 opens pairing on it",
        NOTES_SEEN, default_payload=bytes([0, 0]),
    ),
    Command(
        "key-report", 0x02,
        "28 bytes: [mods, k1..k5, flag, 21 × 00] (as rf_send_kro_report; flag 1 on an empty report)",
        "keyboard report (6KRO / NKRO) to the host",
        _smk("rf_send_kro_report"), carries_keys=True,
    ),
    # Bare "3" / "0x03" resolves to this entry: refuse unless forced.
    Command(
        "maintenance", 0x03, "[mode, 0]: 0 2.4G test, 1 BLE test, 2 clear pairings, 3 EMI, 4 BT3.0 test",
        "test/maintenance command; modes 2 and 3 are dangerous",
        NOTES_SEEN, dangerous=True,
    ),
    *(
        Command(
            name, 0x03, f"[{param:#04x}, 0]", f"cmd 0x03 mode {param}: {meaning}",
            NOTES_SEEN, dangerous=dangerous, default_payload=bytes([param, 0]),
        )
        for param, (name, meaning, dangerous) in CMD03_PARAMS.items()
    ),
    Command(
        "cmd-04", 0x04, "(none)",
        "unknown; smk sends it 20 ms after the BT name (cmd 0x08), probably 'apply'",
        _smk("rf_cmd_04"), default_payload=b"",
    ),
    Command(
        "consumer", 0x05, "10 bytes: [0 x6, consumer u16 LE, system u16 LE]",
        "consumer / system control report to the host",
        _smk("rf_send_consumer_system"), carries_keys=True,
    ),
    Command(
        "usb-mode", 0x06, "[1, 0]",
        "BK3632 USB (wired) mode; stock sends [1, 0] when the cable and USB host are seen",
        NOTES_SEEN, default_payload=bytes([1, 0]),
    ),
    Command(
        "host-leds", 0x07, "[led bits: b0 Num, b1 Caps, b2 Scroll, 0]",
        "host lock LEDs, stock; smk names it rf_sleep",
        NOTES_SEEN, default_payload=bytes([0, 0]),
    ),
    Command(
        "bt-name", 0x08, "28 bytes: [type 0=BT5/1=BT3, len, name..., 0 pad]",
        "set the BT device name (smk follows it with cmd 0x04); may persist in the BK3632",
        _smk("rf_set_bt_name"),
    ),
    Command(
        "status-query", 0x0A, "[0, 0]",
        "ask for status; read 4 bytes after ~100 us: [0xBB, chk, status0 (b0-2 battery), status1]",
        _smk("rf_query_status"), default_payload=bytes([0, 0]),
    ),
    Command(
        "wake", 0x0B, "[0, 0]", "wake the BK3632",
        _smk("rf_wake"), default_payload=bytes([0, 0]),
    ),
    Command(
        "wake-nudge", 0x0C, "[0, 0]", "nudge the BK3632 after a bad status reply",
        _smk("rf_wake_nudge"), default_payload=bytes([0, 0]),
    ),
]

_BY_NAME = {c.name: c for c in COMMANDS}


def lookup(name_or_number: str) -> Command | None:
    """Find a command by name (any case) or by number (``10``, ``0x0A``).

    A number returns the first entry with that cmd; for 0x03 that is the
    generic, dangerous "maintenance" entry."""
    key = name_or_number.strip().lower()
    if key in _BY_NAME:
        return _BY_NAME[key]
    try:
        number = int(key, 0)
    except ValueError:
        return None
    return next((c for c in COMMANDS if c.cmd == number), None)


def carries_keys(cmd: int) -> bool:
    return cmd in KEY_CMDS


def dangerous_reason(frame_or_raw: bytes) -> str | None:
    """Return why these bytes are dangerous, or None.

    Callers must pass ``AA``-framed bytes: a whole frame or raw XFER bytes.
    For the FRAME op's staged form (``[cmd, payload...]`` without ``AA``),
    use ``dangerous_staged``.

    Flags ``AA n 03 02|03`` at any offset, whatever ``n`` is (nobody knows how
    the BK3632 parses it). The checksum is not checked. A trailing partial
    prefix (``AA``, ``AA n`` or ``AA n 03`` at the very end) is also flagged:
    the rest of the frame may follow in the next transfer. When in doubt,
    refuse."""
    b = bytes(frame_or_raw)
    for i, byte in enumerate(b):
        if byte != FRAME_MAGIC:
            continue
        rest = b[i + 1 : i + 4]
        if len(rest) == 3:
            _, cmd, param = rest
            if cmd == DANGEROUS_CMD and param in DANGEROUS_PARAMS:
                name, meaning, _ = CMD03_PARAMS[param]
                return (
                    f"bytes at offset {i} form BK3632 cmd 0x03 mode {param:#04x} "
                    f"({name}: {meaning}); use --force to send it"
                )
        elif len(rest) < 2 or rest[1] == DANGEROUS_CMD:
            return (
                f"bytes end at offset {i} with a partial BK3632 frame "
                f"({b[i:].hex(' ').upper()}) that may continue as cmd 0x03 "
                f"clear-pairings or EMI test; use --force to send it"
            )
    return None


def dangerous_staged(cmd: int, payload: bytes) -> str | None:
    """``dangerous_reason`` for the FRAME op's staged ``txbuf = [cmd, payload...]``.

    Checks the frame the firmware will build from it (``AA, n, cmd, payload,
    chk``), so a dangerous frame hidden in the payload is caught too."""
    prefix = bytes([FRAME_MAGIC, (1 + len(payload)) & 0xFF, cmd & 0xFF]) + bytes(payload)
    return dangerous_reason(prefix + bytes([frame_checksum(prefix)]))
