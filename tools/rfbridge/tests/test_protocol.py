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
        "RFB_LPD_LEVELS": p.LPD_LEVELS,
        "RFB_LPD_LEN": p.LPD_LEN,
        "RFB_LPDLOG_LEN": p.LPDLOG_LEN,
        "RFB_LPDLOG_PERIOD_MS": p.LPDLOG_PERIOD_MS,
        "RFB_INFO_LEN": p.INFO_LEN,
        "RFB_LPDLOG_BKT_LEN": p.LPDLOG_BKT_LEN,
        "RFB_LPDLOG_BUCKETS_N": p.LPDLOG_BUCKETS_N,
        "RFB_P76_LEN": p.P76_LEN,
        "RFB_TLOG_F_ALL": p.TLOG_F_ALL,
        "RFB_TLOG_CAP": p.TLOG_CAP,
        "RFB_TLOG_REC_LEN": p.TLOG_REC_LEN,
        "RFB_TLOG_READ_MAX": p.TLOG_READ_MAX,
        "RFB_TLOG_HDR_LEN": p.TLOG_HDR_LEN,
        "RFB_TLOG_PROBE_MAX": p.TLOG_PROBE_MAX,
        "RFB_TLOG_PERIOD_DEF": p.TLOG_PERIOD_DEF,
        "RFB_TLOG_BASE_DEF": p.TLOG_BASE_DEF,
        "RFB_TLOG_BASE_MIN": p.TLOG_BASE_MIN,
        "RFB_TLOG_BASE_MAX": p.TLOG_BASE_MAX,
        "RFB_TLOG_LINK_DEF": p.TLOG_LINK_DEF,
        "RFB_TLOG_GAP_MS": p.TLOG_GAP_MS,
        "RFB_TLOG_MARK": p.TLOG_MARK,
        "RFB_TLOG_FRAMES": p.TLOG_FRAMES,
        "RFB_TLOG_BLANK_DEF": p.TLOG_BLANK_DEF,
        "RFB_TLOG_BLANK_MAX": p.TLOG_BLANK_MAX,
        "RFB_TLOG_MID_DEF": p.TLOG_MID_DEF,
        "RFB_LEDS_OFF": p.LEDS_OFF,
        "RFB_LEDS_ON": p.LEDS_ON,
        "RFB_LEDS_LEN": p.LEDS_LEN,
        "RFB_LEDS_BRIGHTNESS_MAX": p.LEDS_BRIGHTNESS_MAX,
    }
    for name, v in p.P76_MODES.items():
        values[f"RFB_P76_{name.upper()}"] = v
    for name, v in p.TLOG_ACTIONS.items():
        values[f"RFB_TLOG_{name.upper()}"] = v
    for name, v in p.TLOG_FLAGS.items():
        values[f"RFB_TLOG_F_{name.upper()}"] = v
    for name, v in p.TLOG_RFLAGS.items():
        values[f"RFB_TLOG_R_{name.upper()}"] = v
    for name, v in p.LPDLOG_ACTIONS.items():
        values[f"RFB_LPDLOG_{name.upper()}"] = v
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
    values.update(_sleep_values())
    return values


def _sleep_values() -> dict[str, int]:
    values = {
        "RFB_SLEEP_DELAY_MAX": p.SLEEP_DELAY_MAX,
        "RFB_SLEEP_STAMPS": p.SLEEP_STAMPS,
        "RFB_SLEEP_STATE_LEN": p.SLEEP_STATE_LEN,
        "RFB_SLEEP_CFG_N": p.SLEEP_CFG_N,
        "RFB_SLEEP_CFG_READ": p.SLEEP_CFG_READ,
        "RFB_SLEEP_REC_LEN": p.SLEEP_REC_LEN,
        "RFB_SLEEP_LOG_CAP": p.SLEEP_LOG_CAP,
        "RFB_SLEEP_LOG_LEN": p.SLEEP_LOG_LEN,
        "RFB_SLEEP_BT_SEQ": p.SLEEP_BT_SEQ,
    }
    for name, v in p.SLEEP_ACTIONS.items():
        values[f"RFB_SLEEP_{name.upper()}"] = v
    for name, v in p.SLEEP_ARM.items():
        values[f"RFB_SLEEP_ARM_{name.upper()}"] = v
    for name, v in p.SLEEP_CFG_HEADER_NAMES.items():
        values[f"RFB_SLEEP_CFG_{name}"] = p.SLEEP_CFG_KEYS[v]
    for name, v in p.SLEEP_TRIG.items():
        values[f"RFB_TRIG_{name.upper()}"] = v
    return values


def test_sleep_constants_match_header():
    defines = _header_defines()
    sleep = _sleep_values()
    assert sorted(n for n in defines if n.startswith(("RFB_SLEEP_", "RFB_TRIG_"))) == sorted(sleep)
    for name, value in sleep.items():
        assert defines[name] == value, name
    assert defines["RFB_OP_SLEEP"] == Op.SLEEP == 0x11
    assert defines["RFB_PROTO_VERSION"] == p.PROTO_VERSION == 2


SLEEP_RECORD = bytes([7, 1, 0x01, 0x0D, 0x1E, 0xA5, 0x0E,
                      0x10, 0x27, 0, 0, 0x34, 0x12, 0x01, 0, 9])

CFG_DEFAULTS = {"hfon": 1, "trig_usb": 2, "trig_rf": 0, "p70": 1, "rf_before": 0,
                "rf_after": 1, "usb_pins": 1, "k1a_pullup_off": 1, "bt": 1}


def test_decode_sleep_state():
    data = bytes([1, 0x01, 3, 5, 4, 0x78, 0x56, 0x34, 0x12, 3, 10, 0, 20, 0, 0x2C, 0x01])
    st = p.decode_sleep_state(data)
    assert st == p.SleepState(arm=1, allow=1, sleeps=3, log_total=5, susp_irqs=4,
                              now=0x12345678, stamps=[10, 20, 300])
    full = bytes([0, 0, 0, 0, 0, 1, 0, 0, 0, 8]) + bytes(16)
    assert len(full) == p.SLEEP_STATE_LEN
    assert p.decode_sleep_state(full).stamps == [0] * 8
    with pytest.raises(ValueError):
        p.decode_sleep_state(data[:9])
    with pytest.raises(ValueError):
        p.decode_sleep_state(data[:-1])  # k = 3 needs 6 stamp bytes


def test_decode_sleep_record():
    r = p.decode_sleep_record(SLEEP_RECORD)
    assert r == p.SleepRecord(seq=7, mode=1, wake=0x01, pins=0x0D, rows=0x1E, cfg=0x0EA5,
                              t_before=10000, t_after=0x11234, susp_irqs=9)
    assert p.unpack_sleep_cfg(r.cfg) == CFG_DEFAULTS
    with pytest.raises(ValueError):
        p.decode_sleep_record(SLEEP_RECORD[:15])


def test_pack_unpack_cfg_roundtrip():
    assert p.pack_sleep_cfg(CFG_DEFAULTS) == 0x0EA5
    for v in (0, 0x0001, 0x0EA5, 0x0FD5, 0x0812):
        d = p.unpack_sleep_cfg(v)
        assert p.pack_sleep_cfg(d) == v
    d = dict(CFG_DEFAULTS, trig_rf=2, rf_after=3)
    assert p.unpack_sleep_cfg(p.pack_sleep_cfg(d)) == d
    with pytest.raises(ValueError):
        p.pack_sleep_cfg(dict(CFG_DEFAULTS, trig_usb=3))
    with pytest.raises(ValueError):
        p.pack_sleep_cfg({"hfon": 1})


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


# ------------------------------------------------------------------ LPD / INFO


def test_lpd_levels_and_k():
    assert p.lpd_level_v(0) == 2.40 and p.lpd_level_v(15) == 4.65
    assert p.lpd_k(0xFF80) == 7 and p.lpd_k(0) == 16 and p.lpd_k(0xFFFF) == 0
    assert p.lpd_k(0x1040) == 6
    assert p.lpd_monotonic(0xFF80) and p.lpd_monotonic(0) and not p.lpd_monotonic(0x1040)


def test_lpd_range_str():
    assert p.lpd_range_str(7) == "VDD ≥ 3.30 V and < 3.45 V"
    assert p.lpd_range_str(0) == "VDD < 2.40 V"
    assert p.lpd_range_str(16) == "VDD ≥ 4.65 V"


def test_decode_lpd():
    r = p.decode_lpd(bytes([0x80, 0xFF, 7, 1]))
    assert (r.mask, r.k, r.cable) == (0xFF80, 7, 1)
    with pytest.raises(ValueError):
        p.decode_lpd(b"\0\0\0")


def test_decode_lpdlog():
    d = bytes([1, 3, 0, 5, 7, 0x40, 0x10, 6, 0, 2, 0, 1, 0, 5, 6, 7, 7, 1, 0])
    s = p.decode_lpdlog(d)
    assert (s.running, s.count, s.k_min, s.k_max, s.last_mask, s.last_k, s.last_cable) == (
        1, 3, 5, 7, 0x1040, 6, 0)
    assert (s.count_c0, s.count_c1, s.k_min_c0, s.k_max_c0, s.k_min_c1, s.k_max_c1, s.nonmono) == (
        2, 1, 5, 6, 7, 7, 1)
    with pytest.raises(ValueError):
        p.decode_lpdlog(d[:18])


def test_decode_info_layout():
    data = bytes(range(28))
    info = p.decode_info(data)
    assert info["code_options"] == bytes(range(8))
    assert info["part_number"] == bytes(range(8, 13))
    assert info["id_code"] == bytes(range(13, 18))
    assert info["serial_number"] == bytes(range(24, 28))
    assert sum(ln for _, _, ln in p.INFO_FIELDS) == p.INFO_LEN


def test_decode_code_options_z11_example():
    # smk docs/keyboards/nuphy-air60.md: LVR on at 2.1 V, IOV0 = IOV1 = VUSB,
    # OSC 0011, WDT on.
    o = p.decode_code_options(bytes.fromhex("A4E063C00F000088"))
    assert o["LVR"] == "on, level 2.1 V"
    assert o["IOV0 (P5.5/P5.6)"] == "VUSB" and o["IOV1 (P7.1-P7.4)"] == "VUSB"
    assert o["OSC"].startswith("0011") and o["WDT"] == "0000 (on)"
    assert o["OSC2SEL"] == "12 MHz RC"


def test_decode_lpdlog_old_and_new_length():
    d = bytes([1, 3, 0, 5, 7, 0x40, 0x10, 6, 0, 2, 0, 1, 0, 5, 6, 7, 7, 1, 0])
    assert p.decode_lpdlog(d).last_p76 == 0xFF
    assert p.decode_lpdlog(d + b"\x01").last_p76 == 1


def test_decode_lpdlog_buckets():
    d = bytes([1, 1]) + bytes([0, 0, 0xFF, 0, 0, 0]) + bytes([2, 0, 5, 6, 11, 0]) \
        + bytes([1, 0, 7, 7, 7, 0]) + bytes([0, 0, 0xFF, 0, 0, 0])
    run, last, b = p.decode_lpdlog_buckets(d)
    assert (run, last) == (1, 1)
    assert [(x.cable, x.p76, x.count) for x in b] == [(0, 0, 0), (0, 1, 2), (1, 0, 1), (1, 1, 0)]
    assert b[1].k_mean == 5.5 and b[0].k_mean is None


def test_decode_p76():
    s = p.decode_p76(bytes([3, 0, 0, 10, 50, 0, 2, 1, 4]))
    assert (s.mode_name, s.level, s.low, s.period, s.done, s.tick) == ("pulse", 0, 10, 50, 258, 4)


def test_decode_tlog_header_and_records():
    hdr = bytes([1, 0x05, 50, 100, 0, 0x93, 0x01, 0x90, 0x01, 1, 2, 3, 4, 7, 0,
                 0x68, 2, 9, 0, 8, 0, 6, 0xD0, 0x07, 50, 0])
    h = p.decode_tlog_header(hdr)
    assert (h.running, h.flags, h.probe_ms, h.period, h.total, h.cap) == (1, 5, 50, 100, 403, 400)
    assert (h.ticks, h.next_in, h.base, h.link, h.bursts, h.acks, h.rec_len) == (
        0x04030201, 7, 0x68, 2, 9, 8, 6)
    assert (h.blank_ms, h.mid_ms, h.oldest) == (2000, 50, 3)
    recs = p.decode_tlog_records(bytes([5, 0, 2, 15, 9, 8, 7, 3, 0x02, 16, 0xFF, 0xFF, 0xFF, 0xFF, 0x01]))
    assert recs == [p.TlogRecord(5, 15, 9, 8, 7, 3, 2), p.TlogRecord(6, 16, 0xFF, 0xFF, 0xFF, 0xFF, 1)]
    assert recs[0].flag("p76") == 1 and recs[1].flag("cable") == 1
    assert p.decode_tlog_records(bytes([9, 0, 0])) == []


def test_telemetry_roundtrip_any_offset_and_order():
    dec = p.TelemetryDecoder(0x68)
    rec = (15, 9, 8, 7, 3, 0x12)
    keys = p.telemetry_keys(0x1234, rec)
    assert len(keys) == 5 and keys[0][0] == 0x68 + 11
    assert all(0x68 <= x <= 0x77 for k in keys for x in k[1:])
    out = None
    for k in keys:
        # BLE report: ID 01, mods, reserved, k1..k6
        assert out is None
        out = dec.feed(bytes([1, 0, 0]) + k + b"\x00")
    assert out == p.TlogRecord(0x1234, *rec)
    assert dec.feed(bytes(9)) is None                     # the release
    assert dec.feed(bytes([1, 0, 0, 0x68, 0, 0, 0, 0, 0])) is None   # F13 alone: not ours
    assert dec.feed(bytes([0, 0]) + keys[1]) == "frame 1 out of order"
    bad = bytearray(keys[4])
    bad[4] ^= 1
    for k in keys[:4]:
        dec.feed(k)
    assert "checksum" in dec.feed(bytes(bad))


def test_telemetry_matches_firmware_frames():
    """Same bytes as tests/test_k530_rfbridge.telemetry_frames (sim)."""
    b = p.telemetry_bytes(0, (16, 0xFF, 0xFF, 0xFF, 0xFF, 2))
    c = 0x5A ^ 16 ^ 2
    assert b == bytes([0, 0, 16, 0xFF, 0xFF, 0xFF, 0xFF, 2, 0, c])
    assert p.telemetry_keys(0, (16, 0xFF, 0xFF, 0xFF, 0xFF, 2))[1] == bytes(
        [0x68 + 12, 0x68 + 1, 0x68, 0x68 + 15, 0x68 + 15])


def test_tlog_probe_record_k_lit_not_measured():
    """Firmware probe records carry k_lit = 0xFF (LEDs never lit with the
    boost off): it survives the BT telemetry round trip and prints empty."""
    from rfbridge.telemetry import format_record, record_row
    rec = (15, 0xFF, 8, 7, 3, 0x06)
    dec = p.TelemetryDecoder(0x68)
    out = None
    for k in p.telemetry_keys(5, rec):
        out = dec.feed(bytes([1, 0, 0]) + k + b"\x00")
    r = p.TlogRecord(5, *rec)
    assert out == r and r.k_lit == 0xFF
    assert record_row(r)["k_lit"] == "" and record_row(r)["v_lit"] == ""
    assert "lit -" in format_record(r)
    assert p.decode_response(bytes([1, 4, 0x10, 0]) + bytes(28)).status == p.Status.POWER
