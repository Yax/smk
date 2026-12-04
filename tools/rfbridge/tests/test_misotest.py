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


def run(b, **kw):
    """misotest.run without real sleeps; records the sleep calls on the fake."""
    b.slept = []
    return misotest.run(b, sleep=b.slept.append, **kw)


def charged(before=1, decay_after=None, other=1):
    """A floating CMOS input that keeps its charge: it reads `before` until the
    first pull-up on, then 1 while the pull-up is on and after it goes off. With
    `decay_after=k` the level drops to 0 after k PINS reads with the pull-up off
    (the charge leaks away); None = never within the test. Both lines alike."""
    state = {"miso": before, "ack": before}
    reads_off = {"miso": 0, "ack": 0}

    def handler(b, op, params):
        if op == Op.PULLUP:
            line = ("miso", "ack")[params[0]]
            b.pullup[line] = params[1]
            if params[1]:
                state[line], reads_off[line] = 1, 0
        if op == Op.PINS:
            for line in state:
                if not b.pullup[line] and state[line]:
                    reads_off[line] += 1
                    if decay_after is not None and reads_off[line] > decay_after:
                        state[line] = 0
        if op in (Op.PINS, Op.PULLUP):
            return Status.OK, pins_bytes(miso_pullup=b.pullup["miso"],
                                         ack_pullup=b.pullup["ack"], **state)
        return None

    return FakeBridge(handler=handler)


def test_misotest_floating():
    b = opened(make())
    v = run(b)
    assert v["miso"]["verdict"] == "floating"
    assert v["ack"]["verdict"] == "floating"
    levels = [r["level"] for r in v["miso"]["readings"] if "pullup" in r]
    assert levels == [0, 1] * 5


def test_misotest_driven_low():
    b = opened(make(miso=0, ack=1, reply=b"\0\0\0\0"))
    v = run(b)
    assert v["miso"]["verdict"] == "driven-low"
    assert v["ack"]["verdict"] == "stays-high"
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
    v = run(b)
    assert v["miso"]["verdict"] == "inconclusive"


def test_misotest_bk3632_answers():
    s0, s1 = 0x85, 0x18
    good = bytes([0xBB, frame_checksum(bytes([s0, s1])), s0, s1])
    b = opened(make(miso=1, ack=1, reply=good, ack_toggled=1))
    v = run(b)
    assert v["miso"]["verdict"] == "driven"
    assert any("BK3632 answers" in n for n in v["miso"]["notes"])
    assert [r["kind"] for r in v["miso"]["readings"] if "kind" in r] == ["data"] * 3
    assert any("toggled" in n for n in v["ack"]["notes"])


def test_misotest_bad_checksum_is_not_an_answer():
    bad = bytes([0xBB, 0x00, 0x85, 0x18])
    b = opened(make(reply=bad))  # floating lines
    v = run(b)
    assert v["miso"]["verdict"] == "floating"


def test_misotest_uses_status_query_only():
    b = opened(make())
    run(b)
    loads = [c[1] for c in b.calls if c[0] == "load"]
    assert loads and all(ld == bytes([0x0A, 0, 0]) for ld in loads)
    assert set(b.ops()) <= {"load", Op.PINS, Op.PULLUP, Op.FRAME, Op.RECV, Op.CONFIG}
    # No pull-up is turned on before the first PINS reading.
    first_on = next(i for i, c in enumerate(b.calls) if c[0] == Op.PULLUP and c[1][1] == 1)
    assert Op.PINS in [c[0] for c in b.calls[:first_on]]
    assert all(c[1] == (0xFF,) for c in b.calls if c[0] == Op.CONFIG)
    assert all(c[1][1] <= 0x01 for c in b.calls if c[0] == Op.RECV)
    assert [c[1] for c in b.calls if c[0] == Op.FRAME] == [(3,)] * 3


def test_misotest_restores_pullups_off():
    b = opened(make())
    run(b)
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
        run(b)
    pulls = [c[1] for c in b.calls if c[0] == Op.PULLUP]
    assert pulls[-2:] == [(0, 0), (1, 0)]


def test_format_report():
    b = opened(make(miso=0, ack=1))
    text = misotest.format_report(run(b))
    assert "MISO: driven-low" in text and "ACK: stays-high" in text
    assert "driven high, or floating and holding charge" in text
    assert "before any pull-up" in text and "after pull-up off" in text


def test_never_says_driven_high():
    assert "driven-high" not in misotest.VERDICTS
    assert "stays-high" in misotest.VERDICTS


def test_high_line_that_holds_charge_is_stays_high_not_driven():
    # High before any pull-up, high throughout, no decay within ~100 ms: a
    # driven-high line and a charged floating line look the same.
    b = opened(charged(before=1, decay_after=None))
    v = run(b)
    for line in ("miso", "ack"):
        assert v[line]["verdict"] == "stays-high", line
        assert any("driven high, or floating and holding charge" in n for n in v[line]["notes"])
        assert v[line]["decay"] and all(lv == 1 for lv in v[line]["decay"])


def test_low_before_pullup_then_held_high_is_floating():
    # Low in the boot state (pull-ups off), high once pulled up, stays high
    # after: a weak pull-up moved it, so nothing drives it.
    b = opened(charged(before=0, decay_after=None))
    v = run(b)
    assert v["miso"]["verdict"] == "floating"
    assert v["miso"]["before"] == 0
    assert any("before any pull-up" in n for n in v["miso"]["notes"])


def test_charge_decay_after_pullup_off_is_floating():
    b = opened(charged(before=1, decay_after=3))
    v = run(b)
    assert v["miso"]["verdict"] == "floating"
    assert v["miso"]["decay"][0] == 1 and v["miso"]["decay"][-1] == 0
    assert any("decays" in n for n in v["miso"]["notes"])


def test_decay_sampling_spans_about_100_ms():
    b = opened(charged(before=1, decay_after=None))
    run(b)
    assert 0.09 <= sum(b.slept) <= 0.2
    # Per line: PULLUP on, PULLUP off, then repeated PINS.
    assert len([c for c in b.calls if c[0] == Op.PINS]) >= 1 + 2 * misotest.DECAY_SAMPLES


def test_valid_replies_still_say_driven_over_stays_high():
    s0, s1 = 0x85, 0x18
    good = bytes([0xBB, frame_checksum(bytes([s0, s1])), s0, s1])
    b = opened(make(miso=1, ack=1, reply=good))
    v = run(b)
    assert v["miso"]["verdict"] == "driven"
    assert v["ack"]["verdict"] == "stays-high"
