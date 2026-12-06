import io
import json

import pytest

from fakes import BRIDGE_NODE, BT_NODE, FakeBridge, FakeListener, nodes
from rfbridge import cli
from rfbridge import device as d
from rfbridge.protocol import Op, Status, build_frame


def run(argv, bridge=None, listener=None, **kw):
    out, err = io.StringIO(), io.StringIO()
    bridge = bridge if bridge is not None else FakeBridge()
    kw.setdefault("config_dir", "/nonexistent/rfbridge-test")
    rc = cli.main(
        argv,
        bridge=bridge,
        listener_factory=(lambda: listener) if listener is not None else FakeListener,
        scan=nodes,
        out=out,
        err=err,
        **kw,
    )
    return rc, out.getvalue(), err.getvalue(), bridge


def session(bridge=None, listener=None, **kw):
    out, err = io.StringIO(), io.StringIO()
    s = cli.Session(
        bridge=bridge if bridge is not None else FakeBridge(),
        listener_factory=(lambda: listener) if listener is not None else FakeListener,
        scan=nodes, out=out, err=err, config_dir="/nonexistent/rfbridge-test", **kw,
    )
    return s, out, err


# ------------------------------------------------------------------ frame


def test_frame_by_name_sends_load_then_frame():
    rc, out, err, b = run(["frame", "status-query"])
    assert rc == 0, err
    assert b.calls == [("load", bytes([0x0A, 0, 0])), (Op.FRAME, (3,))]
    assert build_frame(0x0A, b"\0\0").hex(" ").upper() in out
    assert b.opens == [BRIDGE_NODE]


def test_frame_by_number_with_payload():
    rc, out, err, b = run(["frame", "0x07", "02", "00"])
    assert rc == 0, err
    assert b.calls == [("load", bytes([0x07, 2, 0])), (Op.FRAME, (3,))]


@pytest.mark.parametrize("argv", [
    ["frame", "clear-pairings"],
    ["frame", "emi-test"],
    ["frame", "maintenance", "02", "00"],
    ["frame", "0x03", "03", "00"],
    ["frame", "0x03"],  # bare 0x03: the dangerous "maintenance" entry
    ["frame", "3"],
    ["frame", "0x01", "AA", "03", "03", "02"],  # hidden in the payload
    ["recv", "4", "--query", "clear-pairings"],
])
def test_dangerous_frame_refused_without_force(argv):
    rc, out, err, b = run(argv)
    assert rc == 2
    assert b.calls == []  # nothing loaded, nothing sent
    name = argv[3] if argv[0] == "recv" else argv[1]
    assert name in err and "--force" in err


def test_dangerous_frame_allowed_with_force():
    rc, out, err, b = run(["--force", "frame", "clear-pairings"])
    assert rc == 0, err
    assert b.calls == [("load", bytes([0x03, 0x02, 0x00])), (Op.FRAME, (3,))]


def test_dangerous_frame_allowed_with_line_force():
    rc, out, err, b = run(["frame", "--force", "emi-test"])
    assert rc == 0, err
    assert b.calls[0] == ("load", bytes([0x03, 0x03, 0x00]))


def test_harmless_cmd03_mode_allowed():
    rc, out, err, b = run(["frame", "test-2g4"])
    assert rc == 0, err
    assert b.calls[0] == ("load", bytes([0x03, 0x00, 0x00]))


def test_frame_without_needed_payload_is_an_error():
    rc, out, err, b = run(["frame", "bt-name"])
    assert rc != 0 and b.calls == []
    assert "payload" in err


def test_unknown_command_name():
    rc, out, err, b = run(["frame", "no-such-cmd"])
    assert rc != 0 and b.calls == []


KEY_PAYLOAD = ["00"] * 10


def test_key_frame_refused_without_grab():
    rc, out, err, b = run(["frame", "consumer", *KEY_PAYLOAD])
    assert rc == 2 and b.calls == []
    assert "consumer" in err and "--no-grab" in err


def test_key_frame_refused_when_grab_fails():
    lis = FakeListener(grab_ok=False)
    rc, out, err, b = run(["--bt", "frame", "consumer", *KEY_PAYLOAD], listener=lis)
    assert rc == 2 and b.calls == []


def test_key_frame_refused_when_nothing_was_grabbed():
    lis = FakeListener(has_events=False)
    rc, out, err, b = run(["--bt", "frame", "consumer", *KEY_PAYLOAD], listener=lis)
    assert rc == 2 and b.calls == []


def test_key_frame_allowed_with_no_grab():
    rc, out, err, b = run(["--no-grab", "frame", "consumer", *KEY_PAYLOAD])
    assert rc == 0, err
    assert b.calls == [("load", bytes([0x05] + [0] * 10)), (Op.FRAME, (11,))]


def test_key_frame_allowed_with_grabbed_listener():
    lis = FakeListener()
    rc, out, err, b = run(["--bt", "frame", "consumer", *KEY_PAYLOAD], listener=lis)
    assert rc == 0, err
    assert lis.opened == [(BT_NODE, True)]
    assert lis.closed >= 1  # grab released at exit
    assert b.ops()[-1] == Op.FRAME


def test_key_bytes_in_xfer_refused_without_grab():
    rc, out, err, b = run(["xfer", "--mot", "--cs", "--release", "AA", "03", "02", "00", "00", "A6"])
    assert rc == 2 and b.calls == []
    assert "--no-grab" in err


# ------------------------------------------------------------------- xfer


def test_xfer_sends_load_then_flags():
    rc, out, err, b = run(["xfer", "--mot", "--cs", "--release", "--critical", "01", "0203"])
    assert rc == 0, err
    assert b.calls == [("load", bytes([1, 2, 3])), (Op.XFER, (3, 0x0F))]
    assert "FF FF FF" in out


def test_xfer_reads_rest_of_rxbuf():
    rc, out, err, b = run(["xfer", "--release", *(["00"] * 30)])
    assert rc == 0, err
    assert b.calls[-1] == (Op.RXREAD, (26,))
    assert ("FF " * 30).strip() in out


def test_xfer_raw_dangerous_refused():
    rc, out, err, b = run(["xfer", "--mot", "--cs", "--release", "AA", "03", "03", "02", "00", "A3"])
    assert rc == 2 and b.calls == []
    assert "xfer" in err and "clear-pairings" in err


def test_xfer_trailing_prefix_refused_with_reason():
    s, out, err = session()
    assert s.execute(["xfer", "--mot", "--cs", "AA", "03", "03"]) == 2
    assert ("ends with the start of a frame (AA…); a following xfer could complete "
            "a dangerous command; use --force") in err.getvalue()


def test_xfer_split_frame_refused():
    b = FakeBridge()
    s, out, err = session(bridge=b)
    assert s.execute(["xfer", "--force", "--mot", "--cs", "AA", "03", "03"]) == 0
    assert s.execute(["xfer", "02", "00", "A3", "--release"]) == 2
    assert "clear-pairings" in err.getvalue()
    assert b.ops() == ["load", Op.XFER]  # the second xfer sent nothing


def test_xfer_accumulator_cleared_by_release_and_frame():
    b = FakeBridge()
    s, out, err = session(bridge=b)
    assert s.execute(["xfer", "--force", "--mot", "--cs", "AA", "03", "03"]) == 0
    assert s.execute(["drive", "cs", "high"]) == 0  # re-drives the lines
    assert s.execute(["xfer", "02", "00", "A3", "--release"]) == 0
    assert s.execute(["xfer", "--force", "--cs", "AA"]) == 0
    assert s.execute(["xfer", "--release", "01", "07", "00"]) == 0  # AA 01 07: harmless
    assert s.execute(["xfer", "03", "03", "02"]) == 0  # released: a fresh sequence


def test_xfer_length_checked():
    rc, out, err, b = run(["xfer", *(["00"] * 33)])
    assert rc != 0 and b.calls == []


# -------------------------------------------------------------- other ops


def test_ping():
    rc, out, err, b = run(["ping"])
    assert rc == 0 and b.calls == [(Op.PING, ())]
    assert "version 1" in out


def test_pins_prints_levels():
    rc, out, err, b = run(["pins"])
    assert rc == 0 and b.calls == [(Op.PINS, ())]
    assert "MISO=1" in out and "P0CR=A0" in out


def test_pullup_and_drive():
    rc, out, err, b = run(["pullup", "ack", "on"])
    assert rc == 0 and b.calls == [(Op.PULLUP, (1, 1))]
    rc, out, err, b = run(["drive", "mosi", "low"])
    assert rc == 0 and b.calls == [(Op.DRIVE, (3, 0))]


def test_config_set_and_read():
    rc, out, err, b = run(["config", "drive_mode=pushpull", "mot_cs_us=300"])
    assert rc == 0, err
    assert b.calls == [(Op.CONFIG, (0, 1, 0)), (Op.CONFIG, (2, 0x2C, 0x01))]
    rc, out, err, b = run(["config"])
    assert b.calls == [(Op.CONFIG, (0xFF,))]
    assert "query_read_us = 200" in out and "drive_mode = opendrain" in out


def test_config_bad_key():
    rc, out, err, b = run(["config", "nope=1"])
    assert rc != 0 and b.calls == []


def test_recv_with_query():
    rc, out, err, b = run(["recv", "4", "--query", "status-query"])
    assert rc == 0, err
    assert b.calls == [("load", bytes([0x0A, 0, 0])), (Op.RECV, (4, 1, 3))]
    assert "FF FF FF FF" in out


def test_recv_plain():
    rc, out, err, b = run(["recv", "4"])
    assert rc == 0 and b.calls == [(Op.RECV, (4, 0, 0))]


def test_watch_uses_mask_and_generous_timeout():
    rc, out, err, b = run(["watch", "500", "miso", "ack"])
    assert rc == 0, err
    assert b.calls == [(Op.WATCH, (0xF4, 0x01, 0x03))]
    assert b.timeouts == [d.watch_timeout(500)]
    assert "≥ 65535" in out  # saturated ack edge count
    assert "0.12 ms" in out and "mot" not in out  # only the watched lines


def test_watch_ms_range():
    rc, out, err, b = run(["watch", "2001"])
    assert rc != 0 and b.calls == []


def test_bad_arg_status_is_a_clear_error():
    b = FakeBridge(handler=lambda br, op, p: (Status.BAD_ARG, b"") if op == Op.PINS else None)
    rc, out, err, _ = run(["pins"], bridge=b)
    assert rc == 1
    assert "BAD_ARG" in err


def test_device_gone_one_shot():
    b = FakeBridge()
    b.fail_next = [d.DeviceGone("/dev/hidraw10: device gone")]
    rc, out, err, _ = run(["pins"], bridge=b)
    assert rc == 1 and "device gone" in err


def test_bridge_not_found():
    out, err = io.StringIO(), io.StringIO()
    rc = cli.main(["pins"], bridge=FakeBridge(), scan=lambda: [BT_NODE], out=out, err=err,
                  config_dir="/nonexistent/x")
    assert rc == 1 and "no rfbridge" in err.getvalue()


def test_explicit_bridge_path():
    rc, out, err, b = run(["--hidraw", "/dev/hidraw10", "ping"])
    assert rc == 0, err
    assert b.opens == [BRIDGE_NODE]


@pytest.mark.parametrize("path", ["/dev/hidraw99", "/dev/hidraw3"])
def test_explicit_bridge_path_must_be_the_bridge(path):
    # /dev/hidraw99: not scanned; /dev/hidraw3: the BT keyboard. Neither is
    # 258a:0049 iface 1 "K530 Pro SMK": nothing is opened or sent.
    rc, out, err, b = run(["--hidraw", path, "frame", "status-query"])
    assert rc == 1
    assert b.opens == [] and b.calls == []
    assert path in err and "K530 Pro SMK" in err and "--any-bridge" in err


def test_any_bridge_overrides_identity_check():
    rc, out, err, b = run(["--hidraw", "/dev/hidraw99", "--any-bridge", "ping"])
    assert rc == 0, err
    assert b.opens[0].path == "/dev/hidraw99"
    assert "--any-bridge" in err  # says it skipped the check


def test_any_bridge_needs_hidraw():
    rc, out, err, b = run(["--any-bridge", "ping"])
    assert rc == 2 and b.calls == []


# ------------------------------------------------------------------ config


def test_dongle_id_saved_and_used(tmp_path):
    rc, out, err, b = run(["--dongle-id", "1a2b:3c4d", "--save"], config_dir=str(tmp_path))
    assert rc == 0, err
    assert json.loads((tmp_path / "config.json").read_text()) == {"dongle_id": "1a2b:3c4d"}
    dongle = d.HidNode("/dev/hidraw7", d.BUS_USB, 0x1A2B, 0x3C4D, "dongle", 0)
    lis = FakeListener([KeyboardInterrupt()])
    out, err = io.StringIO(), io.StringIO()
    rc = cli.main(["listen", "--dongle"], bridge=FakeBridge(), listener_factory=lambda: lis,
                  scan=lambda: [BRIDGE_NODE, dongle], out=out, err=err, config_dir=str(tmp_path))
    assert rc == 0, err.getvalue()
    assert lis.opened == [(dongle, True)]


def test_dongle_without_id_is_an_error():
    rc, out, err, b = run(["listen", "--dongle"])
    assert rc != 0 and "--dongle-id" in err


def test_config_dir_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("RFBRIDGE_CONFIG_DIR", str(tmp_path / "x"))
    assert cli.default_config_dir() == str(tmp_path / "x")


# ------------------------------------------------------------------ listen


def test_listen_prints_timestamped_hex():
    lis = FakeListener([(100.25, b"\x01\x02"), (100.5, b"\xAA"), KeyboardInterrupt()])
    b = FakeBridge()
    rc, out, err, _ = run(["listen", "--bt"], bridge=b, listener=lis, clock=lambda: 100.0)
    assert rc == 0, err
    lines = [ln for ln in out.splitlines() if "01 02" in ln or ln.rstrip().endswith("AA")]
    assert len(lines) == 2
    assert "0.250" in lines[0] and "01 02" in lines[0]
    assert "0.500" in lines[1] and "AA" in lines[1]
    assert lis.opened == [(BT_NODE, True)]
    assert lis.closed == 1  # grab released on Ctrl-C
    assert b.opens == []  # listen never touches the bridge


def test_listen_grab_failure():
    lis = FakeListener(grab_ok=False)
    rc, out, err, _ = run(["listen", "--bt"], listener=lis)
    assert rc == 1 and "--no-grab" in err


def test_listen_no_grab():
    lis = FakeListener([KeyboardInterrupt()])
    rc, out, err, _ = run(["--no-grab", "listen", "--hidraw", "/dev/hidraw3"], listener=lis)
    assert rc == 0
    assert lis.opened[0][0].path == "/dev/hidraw3" and lis.opened[0][1] is False


def test_global_bt_before_subcommand_is_not_a_name():
    lis = FakeListener([KeyboardInterrupt()])
    rc, out, err, _ = run(["--bt", "listen"], listener=lis)
    assert rc == 0, err
    assert lis.opened[0][0] == BT_NODE


# -------------------------------------------------------------------- repl


def test_repl_reopens_after_device_gone():
    b = FakeBridge()
    s, out, err = session(bridge=b)
    r = cli.Repl(s, history_file=None)
    b.fail_next = [d.DeviceGone("/dev/hidraw10: device gone (No such device)")]
    r.onecmd("pins")
    msgs = [ln for ln in err.getvalue().splitlines() if ln.strip()]
    assert len(msgs) == 1 and "device gone" in msgs[0]
    assert len(b.opens) == 1 and not b.is_open
    r.onecmd("pins")
    assert len(b.opens) == 2
    assert b.ops() == [Op.PINS]
    assert "MISO=1" in out.getvalue()


def test_repl_survives_argparse_errors():
    s, out, err = session()
    r = cli.Repl(s, history_file=None)
    assert not r.onecmd("drive nowhere high")
    assert not r.onecmd("nosuchcommand")
    assert not r.onecmd("pins")
    assert "MISO=1" in out.getvalue()


def test_repl_refuses_nested_repl_and_quits():
    s, out, err = session()
    r = cli.Repl(s, history_file=None)
    assert not r.onecmd("repl")
    assert r.onecmd("quit")


def test_help_works(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    assert e.value.code == 0
    assert "misotest" in capsys.readouterr().out


# ------------------------------------------------- stale grab (fix round 1)

KEY_LINE = ["frame", "consumer", *KEY_PAYLOAD]


def _repl_with_bt(listener, scan=nodes):
    out, err = io.StringIO(), io.StringIO()
    b = FakeBridge()
    s = cli.Session(bridge=b, listener_factory=lambda: listener, scan=scan, out=out, err=err,
                    config_dir="/nonexistent/rfbridge-test")
    s.hold_listener(("bt", None))
    return s, b, out, err


def test_key_frame_refused_after_listener_device_gone():
    lis = FakeListener([d.DeviceGone("/dev/hidraw3: device gone (No such device)")])
    s, b, out, err = _repl_with_bt(lis)
    assert s.execute(KEY_LINE) == 0  # grab intact: allowed
    assert s.execute(["listen"]) == 1  # read raises DeviceGone from the listener
    assert s.listener is None and lis.closed == 1
    assert "wireless listener closed" in err.getvalue()
    assert b.is_open  # the bridge was not the one that went away
    n = len(b.calls)
    assert s.execute(KEY_LINE) == 2
    assert len(b.calls) == n  # nothing sent


def test_key_frame_refused_when_grabbed_node_vanishes():
    current = [nodes()]
    lis = FakeListener()
    s, b, out, err = _repl_with_bt(lis, scan=lambda: current[0])
    assert s.execute(KEY_LINE) == 0
    current[0] = [BRIDGE_NODE]  # the BT hidraw node is gone
    n = len(b.calls)
    assert s.execute(KEY_LINE) == 2
    assert len(b.calls) == n
    assert "/dev/hidraw3" in err.getvalue() and "gone" in err.getvalue()
    assert lis.closed == 1 and s.listener is None


def test_key_frame_refused_when_grabbed_event_node_vanishes():
    current = [nodes()]
    lis = FakeListener()
    s, b, out, err = _repl_with_bt(lis, scan=lambda: current[0])
    current[0] = [BRIDGE_NODE, d.HidNode(BT_NODE.path, BT_NODE.bus, BT_NODE.vid, BT_NODE.pid,
                                         BT_NODE.name, None, [], [])]
    assert s.execute(KEY_LINE) == 2
    assert "event7" in err.getvalue()


def test_key_frame_refused_when_new_event_node_appears():
    current = [nodes()]
    lis = FakeListener()
    s, b, out, err = _repl_with_bt(lis, scan=lambda: current[0])
    current[0] = [BRIDGE_NODE, d.HidNode(BT_NODE.path, BT_NODE.bus, BT_NODE.vid, BT_NODE.pid,
                                         BT_NODE.name, None, ["/dev/input/event7"],
                                         ["/dev/input/event7", "/dev/input/event9"])]
    assert s.execute(KEY_LINE) == 2
    assert "event9" in err.getvalue() and "not grabbed" in err.getvalue()


# ------------------------------------------------------- exit warnings


def test_exit_warns_when_xfer_left_lines_asserted():
    rc, out, err, b = run(["xfer", "--mot", "--cs", "01", "02"])
    assert rc == 0, err
    assert "asserted" in err and "xfer --release" in err and "drive cs high" in err


def test_exit_no_warning_after_release():
    rc, out, err, b = run(["xfer", "--mot", "--cs", "--release", "AA", "03"])
    assert rc == 0 and "asserted" not in err


def test_repl_quit_warns_about_open_xfer_once():
    s, out, err = session()
    r = cli.Repl(s, history_file=None)
    r.onecmd("xfer --mot --cs 01 02")
    assert r.onecmd("quit")
    s.close()
    assert err.getvalue().count("asserted") == 1


def test_repl_quit_no_warning_after_drive():
    s, out, err = session()
    r = cli.Repl(s, history_file=None)
    r.onecmd("xfer --mot --cs 01 02")
    r.onecmd("drive cs high")
    assert r.onecmd("quit")
    s.close()
    assert "asserted" not in err.getvalue()


def test_close_releases_held_key_with_grab():
    lis = FakeListener()
    s, out, err = session(listener=lis)
    s.hold_listener(("bt", ""))
    press = "00 68 " + " ".join(["00"] * 26)
    assert s.execute(["frame", "key-report", *press.split()]) == 0
    s.close()
    loads = [c[1] for c in s.bridge.calls if c[0] == "load"]
    assert loads[-1] == bytes([0x02]) + bytes(6) + b"\x01" + bytes(21)
    assert "released" in err.getvalue()


def test_close_sends_nothing_after_empty_key_report():
    lis = FakeListener()
    s, out, err = session(listener=lis)
    s.hold_listener(("bt", ""))
    empty = (bytes(6) + b"\x01" + bytes(21)).hex(" ").split()
    assert s.execute(["frame", "key-report", *empty]) == 0
    s.close()
    assert [c[0] for c in s.bridge.calls].count(Op.FRAME) == 1


# ------------------------------------------------------------------ lpd / lpdlog / info


def test_lpd_prints_mask_and_range():
    rc, out, err, b = run(["lpd"])
    assert rc == 0, err
    assert b.calls == [(Op.LPD, ())]
    assert "mask FF80" in out and "k=7" in out and "cable=1" in out
    assert "VDD ≥ 3.30 V and < 3.45 V" in out
    assert "not monotonic" not in out


def test_lpd_flags_nonmonotonic():
    b = FakeBridge(lambda br, op, params: (Status.OK, bytes([0x40, 0x10, 6, 0])))
    rc, out, err, _ = run(["lpd"], bridge=b)
    assert rc == 0, err
    assert "not monotonic" in out


@pytest.mark.parametrize("action,p0", [("start", 1), ("read", 0), ("stop", 2)])
def test_lpdlog_actions(action, p0):
    rc, out, err, b = run(["lpdlog", action])
    assert rc == 0, err
    assert b.calls == [(Op.LPDLOG, (p0,))]
    assert "3 samples" in out
    assert "cable 0: 2 samples, k=5..6" in out
    assert "cable 1: 1 samples, k=7 (VDD ≥ 3.30 V and < 3.45 V)" in out
    assert "last:    mask 1040 k=6 cable=0" in out
    assert "non-monotonic masks: 1" in out


def test_lpdlog_empty():
    b = FakeBridge(lambda br, op, params: (Status.OK, bytes([1, 0, 0, 0xFF, 0, 0, 0, 0xFF, 0xFF,
                                                             0, 0, 0, 0, 0xFF, 0, 0xFF, 0, 0, 0])))
    rc, out, err, _ = run(["lpdlog", "read"], bridge=b)
    assert rc == 0, err
    assert out.strip() == "running, 0 samples (~0.0 s at ~100 ms each)"


def test_lpdlog_bad_action_is_usage_error():
    with pytest.raises(SystemExit):
        run(["lpdlog", "reset"])


def test_info_prints_raw_and_decoded():
    rc, out, err, b = run(["info"])
    assert rc == 0, err
    assert b.calls == [(Op.INFO, ())]
    assert "code options: A4E063C00F000088" in out
    assert "0x1006: A4 E0 63 C0 | 0x1100: 0F 00 00 88" in out
    assert "part_number: 01 02 03 04 05" in out
    assert "serial_number: 11 12 13 14" in out
    assert "LVR: on, level 2.1 V" in out
    assert "IOV0 (P5.5/P5.6): VUSB" in out


def test_info_old_firmware_bad_op():
    b = FakeBridge(lambda br, op, params: (Status.BAD_OP, b""))
    rc, out, err, _ = run(["info"], bridge=b)
    assert rc == 1
    assert "BAD_OP" in err


# ------------------------------------------------------------------ p76 / tlog / leds / telemetry


def test_lpdlog_buckets():
    rc, out, err, b = run(["lpdlog", "buckets"])
    assert rc == 0, err
    assert b.calls == [(Op.LPDLOG, (3,))]
    assert "cable 0 P7.6 1: 2 samples, k=5..6" in out and "mean k 5.50" in out
    assert "cable 1 P7.6 0: 1 samples, k=7" in out
    assert "last P7.6: 1" in out


@pytest.mark.parametrize("argv,params", [
    (["p76", "high"], (1,)), (["p76", "mirror"], (2,)), (["p76", "read"], (0xFF,)),
    (["p76", "low"], (0,)),
    (["p76", "pulse", "1000"], (3, 10, 0, 1)),
    (["p76", "pulse", "1000", "--every", "5000"], (3, 10, 50, 0)),
    (["p76", "pulse", "300", "--every", "2000", "--count", "6"], (3, 3, 20, 6)),
])
def test_p76_params(argv, params):
    rc, out, err, b = run(argv)
    assert rc == 0, err
    assert b.calls == [(Op.P76, params)]
    assert "P7.6 mode" in out
    assert ("no auto-restore" in err) == (argv[1] == "low")


@pytest.mark.parametrize("argv", [
    ["p76", "pulse"], ["p76", "pulse", "0"], ["p76", "pulse", "30000"],
    ["p76", "pulse", "1000", "--every", "1000"], ["p76", "pulse", "1000", "--count", "3"],
    ["p76", "high", "1000"],
])
def test_p76_usage_errors(argv):
    rc, out, err, b = run(argv)
    assert rc == 2 and b.calls == []


def test_tlog_start_flags_and_state(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    rc, out, err, b = run(["tlog", "start", "--period", "10", "--probe", "50", "--bt", "--link-once"])
    assert rc == 0, err
    assert b.calls == [(Op.TLOG, (6, 0xD0, 0x07, 50, 0)), (Op.TLOG, (1, 100, 0, 50, 0x05))]
    assert "flags bt link_once" in out
    assert json.loads((tmp_path / "tlog-state.json").read_text())["period_ticks"] == 100


def test_tlog_start_blank_mid_args():
    rc, out, err, b = run(["tlog", "start", "--probe", "50", "--blank", "3000", "--mid", "100"])
    assert rc == 0, err
    assert b.calls[0] == (Op.TLOG, (6, 3000 & 0xFF, 3000 >> 8, 100, 0))
    assert run(["tlog", "start", "--blank", "100", "--mid", "200"])[0] == 2
    assert run(["tlog", "start", "--blank", "6000"])[0] == 2


def test_tlog_start_bad_period():
    rc, out, err, b = run(["tlog", "start", "--period", "0"])
    assert rc == 2 and b.calls == []


def test_tlog_btcfg():
    rc, out, err, b = run(["tlog", "btcfg", "--base", "0xA0", "--link", "3"])
    assert rc == 0, err
    assert b.calls == [(Op.TLOG, (4, 0xA0, 3))]
    assert run(["tlog", "btcfg", "--link", "0"])[0] == 2


def test_tlog_dump_reads_all_and_writes_csv(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    csv_path = tmp_path / "d.csv"
    rc, out, err, b = run(["tlog", "dump", "--csv", str(csv_path)])
    assert rc == 0, err
    assert b.calls == [(Op.TLOG, (0,)), (Op.TLOG, (3, 0, 0)), (Op.TLOG, (3, 4, 0)), (Op.TLOG, (3, 8, 0))]
    rows = csv_path.read_text().splitlines()
    assert len(rows) == 11 and rows[0].startswith("host_time,seq,est_time,k_now")
    assert "firmware time base, 100 ms/tick" in out
    assert "lit  9 (3.60-3.75 V)  blank0  8 (3.45-3.60 V)  blank50  7 (3.30-3.45 V)  blank2  3 (2.70-2.85 V)" in out
    assert rows[0].startswith("host_time,seq,est_time,k_now,v_now,k_lit")


def test_leds_on_off():
    rc, out, err, b = run(["leds", "on", "64"])
    assert rc == 0, err
    assert b.calls == [(Op.LEDS, (1, 64))]
    assert "LED drain on, brightness 64, tick on" in out
    rc, out, err, b = run(["leds", "off"])
    assert b.calls[0][1][0] == 0


def test_leds_on_refused_power_is_a_clear_error():
    b = FakeBridge(handler=lambda br, op, p: (Status.POWER, b"") if op == Op.LEDS else None)
    rc, out, err, _ = run(["leds", "on", "64"], bridge=b)
    assert rc == 1
    assert "POWER" in err and "p76 low" in err


def test_telemetry_listen_decodes_and_survives_gone(tmp_path):
    from rfbridge import protocol as p

    keys = p.telemetry_keys(7, (15, 9, 8, 7, 3, 0x12))
    reports = [(0.0, bytes([1, 0, 0]) + keys[0] + b"\0"), d.DeviceGone("/dev/hidraw3: gone")]
    later = [(0.0, bytes([1, 0, 0]) + k + b"\0") for k in keys] + [(0.0, bytes(9))]
    lis = [FakeListener(reports), FakeListener(later)]
    made = []

    def factory():
        made.append(lis[len(made)])
        return made[-1]

    out, err = io.StringIO(), io.StringIO()
    t = [0.0]

    def clock():
        t[0] += 0.3
        return t[0]

    s = cli.Session(bridge=FakeBridge(), listener_factory=factory, scan=nodes, out=out, err=err,
                    config_dir="/nonexistent", clock=clock, sleep=lambda x: None)
    path = tmp_path / "t.csv"
    rc = s.execute(["telemetry", "--name", "K530", "--csv", str(path), "--seconds", "6"])
    assert rc == 0, err.getvalue()
    assert len(made) == 2 and all(x.opened[0][1] for x in made)   # grabbed, reopened
    rows = path.read_text().splitlines()
    assert len(rows) == 2 and ",7," in rows[1]
    assert "gone" in err.getvalue()
    assert (tmp_path / "t.raw.log").read_text().count("\n") >= 6
    assert s.bridge.calls == []      # the USB bridge is not needed


def test_tlog_dump_calibrate(tmp_path, monkeypatch):
    import time as _t
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    now = _t.time()
    monkeypatch.setattr(_t, "time", lambda: now)  # wall clock frozen: no timing flake
    # FakeBridge header: ticks = 1000 (100 s); START was 340 s ago -> 340 ms/tick
    (tmp_path / "tlog-state.json").write_text(json.dumps({"start_wall": now - 340,
                                                          "period_ticks": 100}))
    rc, out, err, _ = run(["tlog", "dump", "--csv", str(tmp_path / "a.csv")])
    assert rc == 0, err
    assert "firmware time base" in out and "host clock check: 340.0 ms/tick" in out
    rc, out, err, _ = run(["tlog", "dump", "--calibrate", "--csv", str(tmp_path / "b.csv")])
    assert "calibrated from tlog-state.json (340.0 ms/tick)" in out


# ------------------------------------------------------------------ sleep


def test_sleep_now_rf_request_bytes(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    rc, out, err, b = run(["sleep", "now-rf", "300"])
    assert rc == 0, err
    assert b.calls == [(Op.SLEEP, (3, 0x2C, 0x01))]
    assert b.closes >= 1 and not b.is_open  # the USB disconnect follows: node closed
    st = json.loads((tmp_path / "sleep-state.json").read_text())
    assert st["trigger"] == "now-rf" and st["delay_ms"] == 300
    assert list(tmp_path.glob("sleep-*.log"))


def test_sleep_now_rf_default_and_range(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    rc, out, err, b = run(["sleep", "now-rf"])
    assert rc == 0, err
    assert b.calls == [(Op.SLEEP, (3, 0xF4, 0x01))]
    rc, out, err, b = run(["sleep", "now-rf", "5001"])
    assert rc == 2 and b.calls == []


def test_sleep_config_parses_names(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    rc, out, err, b = run(["sleep", "config", "trig_rf=both", "rf_after=0c"])
    assert rc == 0, err
    assert b.calls == [(Op.SLEEP, (5, 2, 2)), (Op.SLEEP, (5, 5, 3))]
    assert "trig_rf = both" in out and "rf_after = 0c" in out


def test_sleep_config_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    rc, out, err, b = run(["sleep", "config"])
    assert rc == 0, err
    assert b.calls == [(Op.SLEEP, (5, 0xFF, 0))]
    assert "k1a_pullup_off = 1" in out and "trig_usb = both" in out


@pytest.mark.parametrize("arg", ["trig_rf=rising", "rf_before=0c", "hfon=2", "nokey=1", "bt"])
def test_sleep_config_bad_value_is_usage_error(tmp_path, monkeypatch, arg):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    rc, out, err, b = run(["sleep", "config", "hfon=0", arg])
    assert rc == 2
    assert b.calls == []  # nothing sent, not even the good setting


def test_sleep_simple_actions(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    for action, code in (("read", 0), ("disarm", 1), ("arm-usb", 2), ("clear", 7)):
        rc, out, err, b = run(["sleep", action])
        assert rc == 0, err
        assert b.calls == [(Op.SLEEP, (code,))]
        assert "arm" in out


def test_sleep_count_seconds(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    slept = []

    def handler(bridge, op, params):
        if params[0] == 0:  # READ: 3 suspend IRQs at 10, 25 and 55 (10 ms)
            return Status.OK, bytes([3, 0, 0, 0, 3, 0, 1, 0, 0, 3, 10, 0, 25, 0, 55, 0])
        return None

    rc, out, err, b = run(["sleep", "count", "--seconds", "2"], bridge=FakeBridge(handler),
                          sleep=slept.append)
    assert rc == 0, err
    assert [c[1][0] for c in b.calls] == [4, 0]
    assert 2 in slept
    assert "count 3" in out and "225.0 ms" in out


def _rec(seq, wake=0x02, mode=2, t_after=500):
    return bytes([seq, mode, wake, 0x0D, 0x1F, 0xA5, 0x0E, *(400).to_bytes(4, "little"),
                  *t_after.to_bytes(4, "little"), 1])


def test_sleep_log_newest_with_estimate(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    import time as _t
    trig = _t.time() - 30
    (tmp_path / "sleep-state.json").write_text(json.dumps(
        {"trigger": "now-rf", "host_time": trig, "delay_ms": 0}))
    b = FakeBridge()
    b.sleep_records = [_rec(4), _rec(5, wake=0x01, mode=1, t_after=500)]
    b.sleep_total = 6
    b.sleep_now = 1500  # 10 s after t_after
    rc, out, err, b = run(["sleep", "log"], bridge=b)
    assert rc == 0, err
    assert (Op.SLEEP, (6, 1)) in b.calls
    assert "seq 5" in out and "seq 4" not in out
    assert "RF" in out and "INT4" in out
    assert "est_wake" in out and "asleep" in out
    # est_wake = now - 10 s, trigger 30 s ago: asleep about 20 s
    assert "asleep ≈ 20" in out or "asleep ≈ 19" in out or "asleep ≈ 21" in out
    rc, out, err, b2 = run(["sleep", "log", "--all"], bridge=b)
    assert "seq 4" in out and "seq 5" in out


def test_sleep_log_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    rc, out, err, b = run(["sleep", "log"])
    assert rc == 0, err
    assert "no record" in out


def test_first_request_after_open_retried_once_on_timeout(tmp_path, monkeypatch):
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path))
    b = FakeBridge()
    b.fail_next = [d.Timeout("first request after replug")]
    rc, out, err, b = run(["sleep", "read"], bridge=b)
    assert rc == 0, err
    assert b.calls == [(Op.SLEEP, (0,))]
    b = FakeBridge()
    b.fail_next = [d.Timeout("one"), d.Timeout("two")]
    rc, out, err, b = run(["sleep", "read"], bridge=b)
    assert rc == 1
