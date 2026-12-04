import re

from rfbridge.commands import (
    COMMANDS,
    carries_keys,
    dangerous_reason,
    dangerous_staged,
    lookup,
)
from rfbridge.protocol import build_frame

SOURCE_RE = re.compile(
    r'^(re/NOTES\.md "(BK3632 commands seen|BK3632 link)"|smk rf_controller\.c \w+)$'
)


def test_commands_table():
    assert lookup("clear-pairings").dangerous
    assert lookup("emi-test").dangerous
    host_leds = lookup("host-leds")
    assert host_leds.cmd == 0x07
    assert "host lock LEDs" in host_leds.meaning and "rf_sleep" in host_leds.meaning
    assert lookup("link-mode").cmd == 0x01
    assert lookup("usb-mode").cmd == 0x06
    assert lookup("status-query").cmd == 0x0A
    assert carries_keys(0x02)
    assert carries_keys(0x05)
    assert not carries_keys(0x01)
    for c in COMMANDS:
        assert SOURCE_RE.match(c.source), (c.name, c.source)
        assert c.carries_keys == carries_keys(c.cmd), c.name
        assert 0 <= c.cmd <= 0xFF
        # A dangerous entry's default payload must be caught by the scanner.
        if c.dangerous and c.default_payload is not None:
            assert dangerous_reason(build_frame(c.cmd, c.default_payload)), c.name
    names = [c.name for c in COMMANDS]
    assert len(names) == len(set(names))


def test_lookup_by_number_and_case():
    assert lookup("0x0a").name == "status-query"
    assert lookup("10").name == "status-query"
    assert lookup("0x06").name == "usb-mode"
    assert lookup("USB-MODE").name == "usb-mode"
    assert lookup("nope") is None
    assert lookup("0x99") is None
    # A bare cmd number 0x03 never resolves to a harmless-looking entry.
    assert lookup("3").dangerous


def test_raw_bytes_with_dangerous_frame_are_flagged():
    assert dangerous_reason(bytes.fromhex("00AA030303000000")) is not None
    assert dangerous_reason(build_frame(0x03, b"\x02\x00")) is not None
    assert dangerous_reason(build_frame(0x03, b"\x03\x00")) is not None
    # Truncated frame (no checksum yet) is still refused.
    assert dangerous_reason(bytes.fromhex("AA030302")) is not None
    # Hidden deep inside other bytes.
    assert dangerous_reason(bytes(20) + bytes.fromhex("AA1D0302") + bytes(8)) is not None
    # A plain key frame (key 'a' pressed, 32 bytes as rf_send_kro_report) is fine.
    key = build_frame(0x02, bytes([0, 0, 0x04, 0, 0, 0, 0]) + bytes(21))
    assert len(key) == 32
    assert dangerous_reason(key) is None
    # Harmless cmd 0x03 parameters and other commands pass.
    assert dangerous_reason(build_frame(0x03, b"\x00\x00")) is None
    assert dangerous_reason(build_frame(0x0A, b"\x00\x00")) is None
    assert dangerous_reason(build_frame(0x01, b"\x00\x02")) is None
    assert dangerous_reason(b"") is None
    # Any length byte counts: nobody knows how the BK3632 parses n.
    assert dangerous_reason(bytes.fromhex("AA000302")) is not None
    assert dangerous_reason(bytes.fromhex("AA010302")) is not None
    assert dangerous_reason(bytes.fromhex("AAF00303")) is not None


def test_trailing_partial_prefix_is_flagged():
    # A frame split across two xfer calls: the first part ends in a prefix.
    assert dangerous_reason(bytes.fromhex("0000AA")) is not None
    assert dangerous_reason(bytes.fromhex("0000AA03")) is not None
    assert dangerous_reason(bytes.fromhex("0000AA0303")) is not None
    # A prefix that cannot lead to cmd 0x03 is fine.
    assert dangerous_reason(bytes.fromhex("0000AA0302")) is None
    # Not at the end: a complete, harmless 4-byte window.
    assert dangerous_reason(bytes.fromhex("AA030300")) is None


def test_staged_form_is_flagged():
    # The FRAME op stages txbuf = [cmd, payload...] without AA.
    assert dangerous_staged(0x03, b"\x02\x00") is not None
    assert dangerous_staged(0x03, b"\x03\x00") is not None
    assert dangerous_staged(0x03, b"\x02" + bytes(27)) is not None
    assert dangerous_staged(0x03, b"\x00\x00") is None
    assert dangerous_staged(0x03, b"") is None
    assert dangerous_staged(0x0A, b"\x00\x00") is None
    # A dangerous frame hidden inside another command's payload.
    assert dangerous_staged(0x02, bytes(4) + bytes.fromhex("AA030302") + bytes(4)) is not None


def test_key_report_hint_matches_rf_send_kro_report():
    # rf_send_kro_report: payload [mods, k1..k5, flag, 21 x 00] (28 bytes);
    # no reserved byte after mods, no NKRO bitmap.
    hint = lookup("key-report").payload_hint
    assert "[mods, k1..k5, flag, 21 × 00]" in hint
    assert "28 bytes" in hint
    assert "nkro" not in hint.lower()
