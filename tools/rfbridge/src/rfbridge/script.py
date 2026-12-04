"""Scripts: a text file of CLI subcommands plus ``sleep`` and ``expect`` lines.

Syntax, one step per line:

- ``# comment`` and blank lines are skipped;
- any CLI subcommand except ``repl``, ``run`` and ``listen`` (``frame
  status-query``, ``xfer --mot --cs AA 03``...), with the same dangerous-frame
  and key-frame checks as on the command line;
- ``sleep MS``;
- ``expect HEX… [within MS]``: wait for the next wireless input report whose
  bytes start with HEX (default within 1000 ms).

Every line is parsed before the first one runs: a bad line runs nothing. The
first failing step stops the script.

Before each command step, the wireless reports already queued are read
without waiting and printed as "drained": an ``expect`` only sees reports
that arrive after the command before it. When the script ends (passed or
failed) with a key still held by its last key frame, the session sends the
empty report of that cmd (``Session.release_keys``).
"""

from __future__ import annotations

import io
import shlex
import time
from dataclasses import dataclass

from .device import DeviceError

FORBIDDEN = ("repl", "run", "listen")
EXPECT_DEFAULT_MS = 1000
DRAIN_MAX = 256  # at most this many queued reports dropped before one step


@dataclass
class StepResult:
    lineno: int  # 1-based line number in the script
    line: str
    ok: bool
    code: int = 0  # the CLI exit code of the step (0 = OK)
    message: str = ""


@dataclass
class _Step:
    lineno: int
    line: str
    kind: str  # "cmd", "sleep", "expect"
    argv: list
    value: object = None  # sleep: seconds; expect: (prefix bytes, seconds)


class ScriptError(Exception):
    def __init__(self, lineno: int, line: str, message: str):
        super().__init__(f"line {lineno}: {message}")
        self.lineno, self.line, self.message = lineno, line, message


def _ms(token: str, what: str) -> float:
    try:
        ms = int(token, 0)
    except ValueError:
        raise ValueError(f"{what}: MS must be a number, got {token!r}") from None
    if ms < 0:
        raise ValueError(f"{what}: MS must be >= 0, got {ms}")
    return ms / 1000


def parse(lines, session) -> list[_Step]:
    """Check every line; raise ScriptError on the first bad one."""
    from .cli import UsageError, parse_hex

    steps = []
    for lineno, line in enumerate(lines, 1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        try:
            argv = shlex.split(text, comments=True)
            if not argv:
                continue
            head = argv[0]
            if head in FORBIDDEN:
                raise ValueError(f"'{head}' is not allowed in a script")
            if head == "sleep":
                if len(argv) != 2:
                    raise ValueError("usage: sleep MS")
                steps.append(_Step(lineno, line, "sleep", argv, _ms(argv[1], "sleep")))
            elif head == "expect":
                rest, within = argv[1:], EXPECT_DEFAULT_MS / 1000
                if len(rest) >= 2 and rest[-2] == "within":
                    within = _ms(rest[-1], "expect")
                    rest = rest[:-2]
                prefix = parse_hex(rest)
                if not prefix:
                    raise ValueError("usage: expect HEX… [within MS]")
                steps.append(_Step(lineno, line, "expect", argv, (prefix, within)))
            else:
                session.parse_line(argv)
                steps.append(_Step(lineno, line, "cmd", argv))
        except (ValueError, UsageError) as e:
            raise ScriptError(lineno, line, str(e) or "bad command line") from None
    return steps


def _expect(listener, prefix: bytes, within: float, clock) -> tuple[bool, str]:
    want = prefix.hex(" ").upper()
    if listener is None:
        return False, (f"expect {want}: no wireless listener open "
                       "(run SCRIPT --bt [NAME] | --dongle | --hidraw PATH)")
    deadline = clock() + within
    skipped = []
    while (left := deadline - clock()) > 0:
        r = listener.read(left)
        if r is None:
            break
        data = r[1]
        if data.startswith(prefix):
            return True, f"got {data.hex(' ').upper()}"
        skipped.append(data.hex(" ").upper())
    seen = f"; other reports: {', '.join(skipped)}" if skipped else "; no report"
    return False, f"expect {want}: nothing matched within {within * 1000:.0f} ms{seen}"


def _drain_stale(session) -> None:
    """Read and print the wireless reports already queued, without waiting."""
    lis = session.listener
    if lis is None:
        return
    for _ in range(DRAIN_MAX):
        try:
            r = lis.read(0)
        except DeviceError as e:
            session.listener_gone(e)
            return
        if r is None:
            return
        session.say(f"drained stale wireless report: {r[1].hex(' ').upper()}")


def run(lines, bridge, listener, *, force=False, no_grab=False, out=None, err=None,
        clock=time.monotonic, sleep=time.sleep, scan=None, session=None) -> list[StepResult]:
    """Run a script. ``bridge`` and ``listener`` follow the device.Bridge /
    device.Listener interfaces (``listener`` may be None). With ``session``
    (a cli.Session), its bridge, listener and flags are used instead."""
    from .cli import Session

    if session is None:
        session = Session(bridge=bridge, out=out, err=err or io.StringIO(), force=force,
                          no_grab=no_grab, clock=clock, sleep=sleep, scan=scan)
        session.adopt_listener(listener)
    else:
        clock, sleep = session.clock, session.sleep
    try:
        steps = parse(lines, session)
    except ScriptError as e:
        session.warn(f"script: {e}")
        return [StepResult(e.lineno, e.line, False, 2, e.message)]

    results = []
    try:
        for st in steps:
            if st.kind == "sleep":
                sleep(st.value)
                results.append(StepResult(st.lineno, st.line, True))
                continue
            if st.kind == "expect":
                try:
                    ok, msg = _expect(session.listener, *st.value, clock)
                except DeviceError as e:
                    session.listener_gone(e)
                    ok, msg = False, f"expect: {e}"
                (session.say if ok else session.warn)(msg)
                results.append(StepResult(st.lineno, st.line, ok, 0 if ok else 1, msg))
            else:
                _drain_stale(session)
                code, msg = session.execute_msg(st.argv)
                results.append(StepResult(st.lineno, st.line, code == 0, code, msg))
            if not results[-1].ok:
                break
    finally:
        session.release_keys()
    return results
