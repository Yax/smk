"""TLOG ring readout and the BT telemetry listener of the rfbridge tool.

The firmware side is ``rfbridge_proto.h`` (TLOG). Files go to the output
directory (``out_dir()``): ``tlog-state.json`` (host time of the last
``tlog start``), ``tlog-<date>.csv`` (ring dumps), ``telemetry-<date>.csv``
and ``telemetry-<date>.raw.log`` (live BT records and every raw report).
"""

from __future__ import annotations

import csv
import datetime as _dt
import json
import os
import time
from pathlib import Path

from . import device
from .protocol import (
    K_FIELDS,
    TLOG_RFLAGS,
    SleepRecord,
    TelemetryDecoder,
    TlogHeader,
    TlogRecord,
    lpd_level_v,
)

BT_NAME_DEFAULT = "BT5.0 KB"
TICK_S_NOMINAL = 0.1
RESCAN_S = 2.0
READ_POLL_S = 0.5

CSV_FIELDS = ["host_time", "seq", "est_time", "k_now", "v_now", "k_lit", "v_lit",
              "k_blank0", "v_blank0", "k_blank50", "v_blank50", "k_blank2", "v_blank2",
              "cable", "p76", "leds", "pulse", "bt", "ack", "nonmon", "rflags"]


def out_dir() -> Path:
    """$RFBRIDGE_OUT_DIR; else <project>/tmp/rfb-hw, where <project> is the
    first parent of this file that has a CLAUDE.md and a tmp/ directory;
    else ./rfb-hw."""
    env = os.environ.get("RFBRIDGE_OUT_DIR")
    if env:
        return Path(env)
    for parent in Path(__file__).resolve().parents:
        if (parent / "CLAUDE.md").is_file() and (parent / "tmp").is_dir():
            return parent / "tmp" / "rfb-hw"
    return Path("rfb-hw")


def _own(path: Path) -> None:
    """Give a file made under sudo back to the user who ran sudo."""
    uid, gid = os.environ.get("SUDO_UID"), os.environ.get("SUDO_GID")
    if uid and gid:
        try:
            os.chown(path, int(uid), int(gid))
        except OSError:
            pass


def _mkdir(d: Path) -> None:
    if not d.is_dir():
        d.mkdir(parents=True, exist_ok=True)
        _own(d)


def k_volts(k: int) -> str:
    """'≥x' lower bound in V of an LPD k (the supply is in [level k-1, level k))."""
    if k == 0xFF:
        return ""
    if k == 0:
        return "<2.40"
    return f"{lpd_level_v(k - 1):.2f}-" + (f"{lpd_level_v(k):.2f}" if k < 16 else "")


def record_row(r: TlogRecord, host_time: str = "", est_time: str = "") -> dict:
    row = {"host_time": host_time, "seq": r.seq, "est_time": est_time,
           "rflags": f"{r.rflags:02X}"}
    for name, k in zip(K_FIELDS, r.ks):
        row[name] = "" if k == 0xFF else k
        row["v_" + name[2:]] = k_volts(k)
    for name in TLOG_RFLAGS:
        row[name] = r.flag(name)
    return row


def save_state(d: Path, wall: float, period: int) -> Path:
    _mkdir(d)
    p = d / "tlog-state.json"
    p.write_text(json.dumps({"start_wall": wall, "period_ticks": period}) + "\n")
    _own(p)
    return p


def load_state(d: Path) -> dict | None:
    try:
        data = json.loads((d / "tlog-state.json").read_text())
        return data if isinstance(data, dict) and "start_wall" in data else None
    except (OSError, ValueError):
        return None


def estimate_times(h: TlogHeader, records: list[TlogRecord], now: float,
                   state: dict | None, calibrate: bool = False) -> tuple[list[float], float, str]:
    """Wall time of each record, the s/tick used, and how it was found.

    The firmware counts ticks on its 10 ms hardware time base (PWM2 bank), so
    by default a tick is 100 ms and the times are anchored at ``now`` (the
    header read). ``calibrate``: use the host time saved by ``tlog start``
    instead (ticks since START vs wall time), the fallback if the MCU clock
    is off. Either way the other figure is reported as a check. Records are
    placed every ``period`` ticks from START (SAMPLE records shift later ones)."""
    measured = None
    if state and h.ticks and now > state["start_wall"]:
        measured = (now - state["start_wall"]) / h.ticks
    if calibrate and measured is not None:
        spt, t0 = measured, state["start_wall"]
        how = f"calibrated from tlog-state.json ({spt * 1000:.1f} ms/tick)"
    else:
        spt, t0 = TICK_S_NOMINAL, now - h.ticks * TICK_S_NOMINAL
        how = "firmware time base, 100 ms/tick, anchored at now"
        if calibrate:
            how += " (no usable tlog-state.json to calibrate)"
    if measured is not None:
        how += f"; host clock check: {measured * 1000:.1f} ms/tick"
    return [t0 + (r.seq + 1) * h.period * spt for r in records], spt, how


def iso(t: float) -> str:
    return _dt.datetime.fromtimestamp(t).isoformat(timespec="seconds")


def write_csv(path: Path, rows: list[dict], append: bool = False) -> None:
    _mkdir(path.parent)
    new = not path.exists() or not append
    with open(path, "a" if append else "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)
    _own(path)


def format_record(r: TlogRecord, when: str = "") -> str:
    fl = " ".join(n for n in TLOG_RFLAGS if r.flag(n))
    ks = "  ".join(f"{name[2:]} " + ("-" if k == 0xFF else f"{k:2d} ({k_volts(k)} V)")
                   for name, k in zip(K_FIELDS, r.ks))
    return f"{r.seq:5d} {when:19s} {ks}  [{fl}]"


def listen(session, name: str | None, base: int, csv_path: Path, seconds: float | None,
           wall=time.time) -> int:
    """Grab the BLE keyboard, decode telemetry records into ``csv_path``,
    log every raw report next to it. Survives the device going away and
    coming back. Ends after ``seconds`` (None: Ctrl-C)."""
    raw_path = csv_path.with_suffix(".raw.log")
    _mkdir(csv_path.parent)
    dec = TelemetryDecoder(base)
    end = None if seconds is None else session.clock() + seconds
    lis, n_rec = None, 0
    session.warn(f"telemetry: records -> {csv_path}, raw reports -> {raw_path}; Ctrl-C stops")
    with open(raw_path, "a") as raw:
        _own(raw_path)
        try:
            while end is None or session.clock() < end:
                if lis is None:
                    try:
                        node = device.find_bt(session.scan(), name or None)
                        lis = session.listener_factory()
                        lis.open(node, grab=True)
                        g = "grabbed" if lis.grabbed else "NOT grabbed: its keys may type here"
                        session.warn(f"{iso(wall())} {node.path} {node.name!r} up ({g})")
                        raw.write(f"{iso(wall())} up {node.path} {node.name!r} {g}\n")
                    except device.GrabFailed as e:
                        session.warn(f"warning: {e}; retrying")
                        lis = None
                        session.sleep(RESCAN_S)
                        continue
                    except (device.NotFound, device.Ambiguous, device.DeviceGone, OSError) as e:
                        lis = None
                        session.sleep(RESCAN_S)
                        continue
                try:
                    r = lis.read(READ_POLL_S)
                except (device.DeviceGone, OSError) as e:
                    session.warn(f"{iso(wall())} BT node gone ({e}); waiting for it")
                    raw.write(f"{iso(wall())} gone {e}\n")
                    raw.flush()
                    try:
                        lis.close()
                    finally:
                        lis = None
                    continue
                if r is None:
                    continue
                _, data = r
                now = iso(wall())
                raw.write(f"{now} {data.hex(' ')}\n")
                raw.flush()
                got = dec.feed(data)
                if isinstance(got, str):
                    session.warn(f"{now} telemetry: {got}")
                elif isinstance(got, SleepRecord):
                    from . import sleeplog

                    text = "sleep record " + sleeplog.format_record(got)
                    session.say(f"{now} {text}")
                    raw.write(f"{now} {text}\n")
                    sleeplog.log_line("BT " + text)
                elif got is not None:
                    n_rec += 1
                    write_csv(csv_path, [record_row(got, host_time=now)], append=True)
                    session.say(format_record(got, now))
        except KeyboardInterrupt:
            session.warn("stopped")
        finally:
            if lis is not None:
                lis.close()
    session.warn(f"telemetry: {n_rec} records")
    return 0
