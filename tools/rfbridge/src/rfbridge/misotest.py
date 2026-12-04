"""MISO/ACK wiring test: is each line floating, driven, or driven by the BK3632?

Uses only PINS, PULLUP, LOAD + FRAME (the status query), RECV and a CONFIG
read. It never sends cmd 0x03. Both pull-ups end off (the boot state), also
when a request fails.

Level verdicts (from PINS readings only):

- ``floating``: the level follows the pull-up; or it was low before any
  pull-up was on and high after; or it decays to 0 after the pull-up goes off.
- ``driven-low``: low even with the pull-up on.
- ``stays-high``: high all the time. A floating CMOS input keeps its charge far
  longer than the 50 us PULLUP settle (and often longer than the ~100 ms decay
  watch), so this is "driven high, or floating and holding charge". Only the
  status replies (MISO ``driven``) or ``watch`` edges prove a line is driven.
- ``inconclusive``: anything else.

Status query: cmd 0x0A payload [0, 0], then 4 bytes read ~100 us later
(smk ``rf_controller.c`` ``rf_query_status`` + ``rf_get_status``). A reply is
``[0xBB, chk, status0, status1]`` with ``chk = 0x55 - status0 - status1``.
"""

from __future__ import annotations

import time

from .commands import lookup
from .device import RequestFailed, timeout_for
from .protocol import (
    CFG_READ,
    PULLS,
    RECV_SEND_FRAME,
    Op,
    Status,
    decode_config,
    decode_pins,
    frame_checksum,
)

ROUNDS = 5
QUERIES = 3
REPLY_LEN = 4
REPLY_MAGIC = 0xBB
FOLLOW_MIN = 4  # the level follows the pull-up in >= 4 of 5 rounds -> floating
DECAY_SAMPLES = 10  # PINS reads after the pull-up goes off...
DECAY_STEP = 0.01  # ...this many seconds apart (~100 ms in all)

LINES = ("miso", "ack")
VERDICTS = ("stays-high", "driven-low", "floating", "inconclusive", "driven")
STAYS_HIGH_NOTE = ("driven high, or floating and holding charge "
                   "(only status replies or `watch` edges prove 'driven')")

_QUERY = lookup("status-query")
assert _QUERY is not None and _QUERY.cmd == 0x0A and _QUERY.default_payload is not None
QUERY_STAGED = bytes([_QUERY.cmd]) + _QUERY.default_payload
assert QUERY_STAGED[0] != 0x03


def _req(bridge, op, *params) -> bytes:
    resp = bridge.transact(op, *params, timeout=timeout_for(op, *params))
    if resp.status != Status.OK:
        st = getattr(resp.status, "name", resp.status)
        raise RequestFailed(f"misotest: {Op(op).name} {list(params)} answered {st}", resp)
    return resp.data


def classify(rx: bytes) -> str:
    if all(b == 0xFF for b in rx):
        return "all-ff"
    if all(b == 0x00 for b in rx):
        return "all-00"
    return "data"


def valid_reply(rx: bytes) -> bool:
    return (
        len(rx) >= REPLY_LEN
        and rx[0] == REPLY_MAGIC
        and rx[1] == frame_checksum(rx[2:REPLY_LEN])
    )


def _level_verdict(readings: list[dict], before: int | None,
                   decay: list[int]) -> tuple[str, list[str]]:
    """(verdict, notes) from the PINS reading before any pull-up (``before``),
    the pull-up rounds and the ``decay`` levels after the last pull-up off."""
    levels = [r["level"] for r in readings]
    rounds = list(zip(levels[0::2], levels[1::2]))  # (pull-up off, pull-up on)
    follows = sum(1 for off, on in rounds if off == 0 and on == 1)
    if follows >= FOLLOW_MIN:
        return "floating", ["level follows the pull-up"]
    on_levels = levels[1::2]
    if on_levels and all(on_levels) and 1 in decay and 0 in decay[decay.index(1):]:
        ms = DECAY_SAMPLES * DECAY_STEP * 1000
        return "floating", [f"high with the pull-up on, decays to 0 within ~{ms:.0f} ms after pull-up off"]
    if on_levels and all(on_levels) and before == 0:
        return "floating", ["low before any pull-up was on, high after: "
                            "moved by the weak pull-up, then holding charge"]
    if levels and all(lv == levels[0] for lv in levels):
        if levels[0]:
            if not decay or all(decay):
                return "stays-high", [STAYS_HIGH_NOTE]
        elif before != 1 and not any(decay):
            return "driven-low", ["low even with the pull-up on"]
    return "inconclusive", []


def run(bridge, rounds: int = ROUNDS, queries: int = QUERIES, sleep=time.sleep) -> dict:
    """Run the test on an open bridge. Returns
    ``{"miso": {"verdict", "readings", "notes", "before", "decay"}, "ack": {...},
    "config": {...}, "pins": {...}}``. ``before`` is the level read before any
    pull-up was turned on (``pins`` holds that whole reading); ``decay`` the
    levels after the last pull-up off (the PULLUP reply, then DECAY_SAMPLES
    PINS reads DECAY_STEP apart). A MISO that gives valid status replies is
    "driven" with the note "BK3632 answers"."""
    result = {line: {"verdict": "inconclusive", "readings": [], "notes": [],
                     "before": None, "decay": []} for line in LINES}
    pull = {line: [] for line in LINES}
    replies: list[bytes] = []
    toggles: list[int] = []
    failed = True
    try:
        result["config"] = decode_config(_req(bridge, Op.CONFIG, CFG_READ))
        # 0. Both levels in the boot state, before any pull-up is turned on.
        result["pins"] = decode_pins(_req(bridge, Op.PINS))
        for line in LINES:
            result[line]["before"] = result["pins"][line]

        # 1. Pull-up off -> read, on -> read, per line. 1b. Then pull-up off
        # and watch for the charge to leak away.
        for line in LINES:
            for _ in range(rounds):
                for on in (0, 1):
                    pins = decode_pins(_req(bridge, Op.PULLUP, PULLS[line], on))
                    r = {"pullup": on, "level": pins[line]}
                    pull[line].append(r)
                    result[line]["readings"].append(r)
            decay = result[line]["decay"]
            _req(bridge, Op.PULLUP, PULLS[line], 1)
            decay.append(decode_pins(_req(bridge, Op.PULLUP, PULLS[line], 0))[line])
            for _ in range(DECAY_SAMPLES):
                sleep(DECAY_STEP)
                decay.append(decode_pins(_req(bridge, Op.PINS))[line])

        # 2-3. Status queries in the boot pull-up state (off), as stock.
        for line in LINES:
            _req(bridge, Op.PULLUP, PULLS[line], 0)
        n = len(QUERY_STAGED)
        for i in range(queries):
            bridge.load(QUERY_STAGED)
            f = _req(bridge, Op.FRAME, n)
            toggles.append(f[0])
            result["ack"]["readings"].append(
                {"frame": i, "ack_toggled": f[0], "ack_before": f[1]})
            # RECV with the staged frame first: the NuPhy timing (query,
            # wait query_read_us, read 4 bytes clocking out 0xFF).
            data = _req(bridge, Op.RECV, REPLY_LEN, RECV_SEND_FRAME, n)
            rx = bytes(data[1 : 1 + REPLY_LEN])
            replies.append(rx)
            result["miso"]["readings"].append(
                {"query": i, "rx": rx, "kind": classify(rx), "valid": valid_reply(rx)})
        failed = False
    finally:
        _restore(bridge, quiet=failed)

    for line in LINES:
        verdict, notes = _level_verdict(pull[line], result[line]["before"], result[line]["decay"])
        result[line]["verdict"] = verdict
        result[line]["notes"].extend(notes)

    valid = sum(valid_reply(rx) for rx in replies)
    kinds = sorted({classify(rx) for rx in replies})
    if valid:
        result["miso"]["verdict"] = "driven"
        result["miso"]["notes"] = [n for n in result["miso"]["notes"] if n != STAYS_HIGH_NOTE]
        result["miso"]["notes"].append(f"BK3632 answers ({valid}/{len(replies)} valid status replies)")
    if replies:
        result["miso"]["notes"].append("status replies: " + ", ".join(
            f"{rx.hex(' ').upper()} ({classify(rx)})" for rx in replies))
        if "data" in kinds and len({bytes(r) for r in replies}) > 1:
            result["miso"]["notes"].append("replies change between queries")
    if toggles:
        result["ack"]["notes"].append(f"ACK toggled after {sum(1 for t in toggles if t)}"
                                      f"/{len(toggles)} frames")
    return result


def _restore(bridge, quiet: bool) -> None:
    """Both pull-ups off. With ``quiet`` (an error is already on its way),
    a failure here must not hide the first one."""
    for line in LINES:
        try:
            _req(bridge, Op.PULLUP, PULLS[line], 0)
        except Exception:
            if not quiet:
                raise


def format_report(result: dict) -> str:
    out = []
    for line in LINES:
        r = result[line]
        out.append(f"{line.upper()}: {r['verdict']}")
        if r.get("before") is not None:
            out.append(f"  level before any pull-up: {r['before']}")
        levels = [f"{x['pullup']}->{x['level']}" for x in r["readings"] if "pullup" in x]
        if levels:
            out.append("  pull-up->level: " + " ".join(levels))
        if r.get("decay"):
            out.append(f"  after pull-up off (~{DECAY_SAMPLES * DECAY_STEP * 1000:.0f} ms): "
                       + " ".join(str(lv) for lv in r["decay"]))
        for note in r["notes"]:
            out.append(f"  {note}")
    cfg = result.get("config")
    if cfg:
        out.append("config: " + ", ".join(f"{k}={v}" for k, v in cfg.items()))
    return "\n".join(out)
