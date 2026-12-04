import re
from pathlib import Path

import pytest

from rfbridge import protocol as p
from rfbridge.protocol import Op, Status


def _repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "src" / "keyboards" / "redragon-k530-pro").is_dir():
            return parent
    raise RuntimeError("smk repo root not found above " + __file__)


HEADER = (
    _repo_root()
    / "src/keyboards/redragon-k530-pro/layouts/rfbridge/rfbridge_proto.h"
)


def _header_defines() -> dict[str, int]:
    defines = {}
    for line in HEADER.read_text().splitlines():
        m = re.match(r"\s*#define\s+(RFB_\w+)\s+(\S+)", line)
        if m:
            defines[m.group(1)] = int(m.group(2), 0)
    return defines


def _python_values() -> dict[str, int]:
    values = {
        "RFB_PROTO_VERSION": p.PROTO_VERSION,
        "RFB_REQ_LEN": p.REQ_LEN,
        "RFB_RESP_LEN": p.RESP_LEN,
        "RFB_BUF_SIZE": p.BUF_SIZE,
        "RFB_PINS_LEN": p.PINS_LEN,
        "RFB_CONFIG_LEN": p.CONFIG_LEN,
        "RFB_CFG_READ": p.CFG_READ,
        "RFB_CFG_US_MAX": p.CFG_US_MAX,
        "RFB_WATCH_MISO": p.WATCH_MASK["miso"],
        "RFB_WATCH_ACK": p.WATCH_MASK["ack"],
        "RFB_WATCH_MOT": p.WATCH_MASK["mot"],
        "RFB_WATCH_ALL": p.WATCH_ALL,
        "RFB_WATCH_MS_MAX": p.WATCH_MS_MAX,
        "RFB_WATCH_K_MAX": p.WATCH_K_MAX,
    }
    for op in Op:
        values[f"RFB_OP_{op.name}"] = op.value
    for st in Status:
        values[f"RFB_ST_{st.name}"] = st.value
    for name, v in p.LINES.items():
        values[f"RFB_LINE_{name.upper()}"] = v
    for name, v in p.PULLS.items():
        values[f"RFB_PULL_{name.upper()}"] = v
    for name, v in p.CONFIG_KEYS.items():
        values[f"RFB_CFG_{name.upper()}"] = v
    for name, v in p.DRIVE_MODES.items():
        values[f"RFB_DRIVE_{name.upper()}"] = v
    for name, v in p.IDLE_MODES.items():
        values[f"RFB_IDLE_{name.upper()}"] = v
    return values


def test_constants_match_firmware_header():
    defines = _header_defines()
    py = _python_values()
    assert defines, "no #define parsed"
    # Every firmware define has a Python value, and they agree; no extra names.
    assert sorted(defines) == sorted(py)
    for name, value in defines.items():
        assert py[name] == value, name
    assert (p.REQ_ID, p.RESP_ID, p.REQ_LEN, p.RESP_LEN) == (8, 9, 7, 32)


def test_build_frame_known():
    assert p.build_frame(0x03, b"\x02\x00") == bytes.fromhex("AA03030200A3")
    assert p.build_frame(0x0A, b"\0\0")[-1] == 0x9E
    assert p.build_frame(0x04, b"") == bytes([0xAA, 0x01, 0x04, (0x55 - 0xAF) & 0xFF])
    assert p.frame_checksum(bytes.fromhex("AA03030200")) == 0xA3


def test_build_frame_rejects_bad_input():
    with pytest.raises(ValueError):
        p.build_frame(0x100, b"")
    with pytest.raises(ValueError):
        p.build_frame(0x02, bytes(29))  # n = 30 > 29 (FRAME limit)
    assert len(p.build_frame(0x02, bytes(28))) == 32


def test_encode_request_layout():
    assert p.encode_request(7, Op.FRAME, 3) == bytes([8, 7, 5, 3, 0, 0, 0, 0])
    assert p.encode_request(1, Op.LOAD, 0, 1, 2, 3, 4) == bytes([8, 1, 3, 0, 1, 2, 3, 4])
    with pytest.raises(ValueError):
        p.encode_request(1, Op.LOAD, 0, 1, 2, 3, 4, 5)
    with pytest.raises(ValueError):
        p.encode_request(1, Op.LOAD, 256)
    with pytest.raises(ValueError):
        p.encode_request(1, Op.LOAD, -1)
    with pytest.raises(ValueError):
        p.encode_request(256, Op.PING)


def test_decode_response_roundtrip():
    data = bytes([1, 32]) + b"rfb"
    buf = bytes([9, 42, 0, 0, len(data)]) + data + bytes(28 - len(data))
    assert len(buf) == 33
    r = p.decode_response(buf)
    assert r.seq == 42
    assert r.status == Status.OK
    assert r.op == Op.PING
    assert r.data == data
    # Without the report ID (32 bytes) too.
    assert p.decode_response(buf[1:]) == r
    # After reset: op 0xFF is not an Op but still decodes.
    r0 = p.decode_response(bytes([9, 0, 0, 0xFF, 0]) + bytes(28))
    assert (r0.seq, r0.status, r0.op, r0.data) == (0, Status.OK, 0xFF, b"")
    busy = p.decode_response(bytes([9, 5, 1, 8, 0]) + bytes(28))
    assert busy.status == Status.BUSY


def test_decode_response_rejects_bad_buffers():
    with pytest.raises(ValueError):
        p.decode_response(bytes(10))
    with pytest.raises(ValueError):
        p.decode_response(bytes([8]) + bytes(32))  # wrong report ID
    with pytest.raises(ValueError):
        p.decode_response(bytes([9, 0, 0, 0, 29]) + bytes(28))  # n > 28


def test_decode_pins_bits():
    pins = p.decode_pins(bytes([0b1010_0101, 0b0000_1001, 0x80, 0x40, 0x84, 0x04, 0x10, 0x20]))
    assert pins["mot"] == 1 and pins["cs"] == 0 and pins["sck"] == 1 and pins["mosi"] == 0
    assert pins["miso"] == 0 and pins["ack"] == 1 and pins["cable"] == 0 and pins["charge"] == 1
    assert pins["k1a"] == 1 and pins["k1b"] == 0
    assert pins["miso_pullup"] == 0 and pins["ack_pullup"] == 1
    assert (pins["P0CR"], pins["P0PCR"], pins["P4CR"], pins["P4PCR"]) == (0x80, 0x40, 0x84, 0x04)
    assert (pins["P7CR"], pins["P7PCR"]) == (0x10, 0x20)
    with pytest.raises(ValueError):
        p.decode_pins(bytes(7))


def test_decode_config_defaults():
    cfg = p.decode_config(bytes([0, 0, 3, 0, 100, 0, 200, 0, 0]))
    assert cfg == {
        "drive_mode": 0,
        "idle_mode": 0,
        "mot_cs_us": 3,
        "cs_first_us": 100,
        "query_read_us": 200,
        "sck_pad": 0,
    }
    assert p.decode_config(bytes([1, 2, 0xE8, 0x03, 0, 0, 0, 0, 255]))["mot_cs_us"] == 1000
    with pytest.raises(ValueError):
        p.decode_config(bytes(8))


def test_decode_watch():
    data = bytes([
        0b011,              # first levels: MISO 1, ACK 1 (MOT not watched)
        3, 0,               # edges_miso
        0xFF, 0xFF,         # edges_ack saturated
        0, 0,               # edges_mot
        2,                  # k
        0, 0x10, 0x00,      # MISO at 16 x 10 us
        1, 0xFF, 0xFF,      # ACK at >= 655.35 ms
    ])
    w = p.decode_watch(data, mask=p.WATCH_MASK["miso"] | p.WATCH_MASK["ack"])
    assert w.first_levels == {"miso": 1, "ack": 1}  # only watched lines
    assert w.edges == {"miso": 3, "ack": 0xFFFF, "mot": 0}
    assert w.edges_saturated == {"miso": False, "ack": True, "mot": False}
    assert [(e.line, e.t_10us, e.saturated) for e in w.events] == [
        ("miso", 16, False),
        ("ack", 0xFFFF, True),
    ]
    assert w.events[0].time_str() == "0.16 ms"
    assert w.events[1].time_str() == "≥ 655.35 ms"
    # Default mask: all lines.
    assert p.decode_watch(bytes([0b100, 0, 0, 0, 0, 0, 0, 0])).first_levels == {
        "miso": 0, "ack": 0, "mot": 1,
    }
    with pytest.raises(ValueError):
        p.decode_watch(bytes([0, 0, 0, 0, 0, 0, 0, 7]) + bytes(21))  # k > 6
    with pytest.raises(ValueError):
        p.decode_watch(bytes([0, 0, 0, 0, 0, 0, 0, 2, 0, 0, 0]))  # truncated
    with pytest.raises(ValueError):
        p.decode_watch(bytes([0, 0, 0, 0, 0, 0, 0, 1, 3, 0, 0]))  # bad pin
