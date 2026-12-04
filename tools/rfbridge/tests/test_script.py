import io

from fakes import FakeBridge, FakeListener, nodes
from rfbridge import cli, script
from rfbridge.protocol import Op


def opened(b):
    b.open(None)
    return b


def go(lines, bridge=None, listener=None, **kw):
    out = io.StringIO()
    b = opened(bridge or FakeBridge())
    res = script.run(lines, b, listener, out=out, sleep=kw.pop("sleep", lambda s: None),
                     scan=kw.pop("scan", nodes), **kw)
    return res, b, out.getvalue()


def test_script_expect_pass():
    b = FakeBridge()
    lis = FakeListener([(1.0, b"\x05\x00"), (1.1, b"\x01\x02\x03")],
                       ready=lambda: Op.FRAME in b.ops())
    res, b, out = go(["# a comment", "", "frame status-query", "expect 01 02 within 500"],
                     bridge=b, listener=lis)
    assert [r.ok for r in res] == [True, True]
    assert b.ops() == ["load", Op.FRAME]
    assert [t for t in lis.reads if t > 0][0] <= 0.5


def test_script_expect_timeout_fails():
    lis = FakeListener([(1.0, b"\x05\x00")])
    res, b, out = go(["expect 01", "pins"], listener=lis)
    assert len(res) == 1 and not res[0].ok and res[0].code != 0
    assert "expect" in res[0].message
    assert b.calls == []  # the script stopped: pins never ran


def test_script_expect_default_within():
    t = [0.0]
    lis = FakeListener()
    res, b, out = go(["expect AA"], listener=lis, clock=lambda: t[0])
    assert not res[0].ok
    assert lis.reads == [1.0]


def test_script_expect_needs_listener():
    res, b, out = go(["expect 01"])
    assert not res[0].ok and "listener" in res[0].message


def test_script_rejects_repl_line():
    res, b, out = go(["pins", "repl"])
    assert b.calls == []  # checked before anything runs
    assert len(res) == 1 and not res[0].ok and res[0].lineno == 2
    assert "repl" in res[0].message


def test_script_rejects_run_and_listen_and_garbage():
    for bad in ("run other.txt", "listen --bt", "nosuch 1", "sleep x", "expect ZZ"):
        res, b, out = go(["pins", bad])
        assert b.calls == [] and not res[-1].ok, bad


def test_script_sleep():
    slept = []
    res, b, out = go(["sleep 250", "pins"], sleep=slept.append)
    assert slept == [0.25] and all(r.ok for r in res)


def test_script_dangerous_raw_bytes_refused():
    res, b, out = go(["pins", "xfer --mot --cs --release AA 03 03 03 00 A2", "ping"])
    assert [r.ok for r in res] == [True, False]
    assert res[-1].code == 2 and "emi-test" in res[-1].message
    assert b.ops() == [Op.PINS]


def test_script_dangerous_allowed_with_force():
    res, b, out = go(["frame clear-pairings"], force=True)
    assert res[0].ok


def test_script_key_frame_needs_grab():
    payload = " ".join(["00"] * 10)
    res, b, out = go([f"frame consumer {payload}"], listener=None)
    assert not res[0].ok and res[0].code == 2
    lis = FakeListener()
    lis.open(nodes()[1], grab=True)
    res, b, out = go([f"frame consumer {payload}"], listener=lis)
    assert res[0].ok


def test_run_subcommand(tmp_path):
    f = tmp_path / "s.txt"
    f.write_text("ping\nexpect 01 within 10\n")
    b = FakeBridge()
    lis = FakeListener([(1.0, b"\x01")], ready=lambda: Op.PING in b.ops())
    out, err = io.StringIO(), io.StringIO()
    rc = cli.main(["run", str(f), "--bt"], bridge=b, listener_factory=lambda: lis,
                  scan=nodes, out=out, err=err, config_dir=str(tmp_path))
    assert rc == 0, err.getvalue()
    lis2 = FakeListener()
    rc = cli.main(["run", str(f), "--bt"], bridge=FakeBridge(), listener_factory=lambda: lis2,
                  scan=nodes, out=out, err=err, config_dir=str(tmp_path))
    assert rc == 1
    assert lis2.closed >= 1


def test_script_key_frame_refused_after_listener_gone():
    from rfbridge import device as d
    payload = " ".join(["00"] * 10)
    lis = FakeListener([d.DeviceGone("/dev/hidraw3: device gone (No such device)")])
    lis.open(nodes()[1], grab=True)
    res, b, out = go(["expect 01", f"frame consumer {payload}"], listener=lis)
    assert not res[0].ok and lis.closed == 1
    # the script stopped at the expect; a fresh run on the dropped listener refuses
    res, b, out = go([f"frame consumer {payload}"], listener=lis)
    assert not res[0].ok and res[0].code == 2


# ------------------------------------------- stale reports, held keys


def test_expect_ignores_report_that_arrived_before_the_step():
    # A report from before the frame (say a key echo of an earlier step) must
    # not satisfy the expect: the queue is drained before each command step.
    lis = FakeListener([(0.5, b"\x01\x02\x03")])
    res, b, out = go(["frame status-query", "expect 01 02 within 100"], listener=lis)
    assert [r.ok for r in res] == [True, False]
    assert "drained" in out and "01 02 03" in out


def test_drain_is_non_blocking_and_before_each_command():
    lis = FakeListener()
    res, b, out = go(["pins", "sleep 10", "ping"], listener=lis)
    assert all(r.ok for r in res)
    assert lis.reads == [0, 0]  # one non-blocking read per command step


KEY_PRESS = "frame key-report 00 68 " + " ".join(["00"] * 26)
KEY_RELEASE_PAYLOAD = bytes(6) + b"\x01" + bytes(21)


def grabbed_listener():
    lis = FakeListener()
    lis.open(nodes()[1], grab=True)
    return lis


def test_failed_script_releases_held_key():
    lis = grabbed_listener()
    res, b, out = go([KEY_PRESS, "expect 01 00 00 68 within 10"], listener=lis)
    assert [r.ok for r in res] == [True, False]
    loads = [c[1] for c in b.calls if c[0] == "load"]
    assert loads == [bytes([0x02, 0, 0x68]) + bytes(26), bytes([0x02]) + KEY_RELEASE_PAYLOAD]
    assert b.ops()[-1] == Op.FRAME


def test_script_with_release_sends_no_extra_frame():
    lis = grabbed_listener()
    release = "frame key-report " + KEY_RELEASE_PAYLOAD.hex(" ")
    res, b, out = go([KEY_PRESS, release], listener=lis)
    assert all(r.ok for r in res)
    assert [c[0] for c in b.calls].count(Op.FRAME) == 2


def test_consumer_key_released_with_zero_payload():
    lis = grabbed_listener()
    press = "frame consumer " + " ".join(["00"] * 6 + ["E9", "00", "00", "00"])
    res, b, out = go([press, "expect 99 within 10"], listener=lis)
    loads = [c[1] for c in b.calls if c[0] == "load"]
    assert loads[-1] == bytes([0x05]) + bytes(10)


def test_no_release_when_bridge_closed():
    # The bridge went away during the script (the sleep closes it here): the
    # release is not attempted, and nothing reopens the device for it.
    b = FakeBridge()
    res, b, out = go([KEY_PRESS, "sleep 1", "expect 01 within 10"], bridge=b,
                     listener=grabbed_listener(), sleep=lambda s: b.close())
    assert not res[-1].ok
    assert [c[0] for c in b.calls].count(Op.FRAME) == 1
    assert len(b.opens) == 1
