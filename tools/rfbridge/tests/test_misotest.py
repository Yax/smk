import pytest

from fakes import FakeBridge, pins_bytes
from rfbridge import device as d
from rfbridge import misotest
from rfbridge.protocol import Op, Status, frame_checksum


def make(miso=None, ack=None, reply=b"\xff\xff\xff\xff", ack_toggled=0):
    """A fake whose MISO / ACK levels are fixed (0/1) or follow the pull-up (None)."""

    def handler(b, op, params):
        if op in (Op.PINS, Op.PULLUP):
            if op == Op.PULLUP:
                b.pullup[("miso", "ack")[params[0]]] = params[1]
            lv = {
                "miso": b.pullup["miso"] if miso is None else miso,
                "ack": b.pullup["ack"] if ack is None else ack,
            }
            return Status.OK, pins_bytes(miso_pullup=b.pullup["miso"],
                                         ack_pullup=b.pullup["ack"], **lv)
        if op == Op.FRAME:
            n = params[0]
            return Status.OK, bytes([ack_toggled, 1, n + 3, 0]) + b"\xff" * (n + 3)
        if op == Op.RECV:
            data = reply(b) if callable(reply) else reply
            return Status.OK, bytes([params[0]]) + data
        return None

    return FakeBridge(handler=handler)


def opened(b):
    b.open(None)
    return b


def test_misotest_floating():
    b = opened(make())
    v = misotest.run(b)
    assert v["miso"]["verdict"] == "floating"
    assert v["ack"]["verdict"] == "floating"
    levels = [r["level"] for r in v["miso"]["readings"] if "pullup" in r]
    assert levels == [0, 1] * 5


def test_misotest_driven_low():
    b = opened(make(miso=0, ack=1, reply=b"\0\0\0\0"))
    v = misotest.run(b)
    assert v["miso"]["verdict"] == "driven-low"
    assert v["ack"]["verdict"] == "driven-high"
    kinds = [r["kind"] for r in v["miso"]["readings"] if "kind" in r]
    assert kinds == ["all-00"] * 3


def test_misotest_inconclusive():
    seq = iter([0, 0, 1, 1, 0, 0, 1, 1, 0, 0] * 3)

    def flaky(b, op, params):
        if op == Op.PULLUP:
            b.pullup[("miso", "ack")[params[0]]] = params[1]
            return Status.OK, pins_bytes(miso=next(seq), ack=1)
        return None

    b = opened(FakeBridge(handler=flaky))
    v = misotest.run(b)
    assert v["miso"]["verdict"] == "inconclusive"


def test_misotest_bk3632_answers():
    s0, s1 = 0x85, 0x18
    good = bytes([0xBB, frame_checksum(bytes([s0, s1])), s0, s1])
    b = opened(make(miso=1, ack=1, reply=good, ack_toggled=1))
    v = misotest.run(b)
    assert v["miso"]["verdict"] == "driven"
    assert any("BK3632 answers" in n for n in v["miso"]["notes"])
    assert [r["kind"] for r in v["miso"]["readings"] if "kind" in r] == ["data"] * 3
    assert any("toggled" in n for n in v["ack"]["notes"])


def test_misotest_bad_checksum_is_not_an_answer():
    bad = bytes([0xBB, 0x00, 0x85, 0x18])
    b = opened(make(reply=bad))  # floating lines
    v = misotest.run(b)
    assert v["miso"]["verdict"] == "floating"


def test_misotest_uses_status_query_only():
    b = opened(make())
    misotest.run(b)
    loads = [c[1] for c in b.calls if c[0] == "load"]
    assert loads and all(ld == bytes([0x0A, 0, 0]) for ld in loads)
    assert set(b.ops()) <= {"load", Op.PINS, Op.PULLUP, Op.FRAME, Op.RECV, Op.CONFIG}
    assert all(c[1] == (0xFF,) for c in b.calls if c[0] == Op.CONFIG)
    assert all(c[1][1] <= 0x01 for c in b.calls if c[0] == Op.RECV)
    assert [c[1] for c in b.calls if c[0] == Op.FRAME] == [(3,)] * 3


def test_misotest_restores_pullups_off():
    b = opened(make())
    misotest.run(b)
    pulls = [c[1] for c in b.calls if c[0] == Op.PULLUP]
    assert pulls[-2:] == [(0, 0), (1, 0)]
    assert b.pullup == {"miso": 0, "ack": 0}


def test_misotest_restores_pullups_off_on_error():
    def boom(b, op, params):
        if op == Op.RECV:
            raise d.Timeout("fake timeout")
        return None

    b = opened(FakeBridge(handler=boom))
    with pytest.raises(d.Timeout):
        misotest.run(b)
    pulls = [c[1] for c in b.calls if c[0] == Op.PULLUP]
    assert pulls[-2:] == [(0, 0), (1, 0)]


def test_format_report():
    b = opened(make(miso=0, ack=1))
    text = misotest.format_report(misotest.run(b))
    assert "MISO: driven-low" in text and "ACK: driven-high" in text
