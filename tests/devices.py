"""Test-side models of the *board* hardware wired to the SH68F90's pins.

The simulator (tools/ucsim/sh68f90.cc) models only the MCU: it exposes the GPIO
ports as plain SFR cells and knows nothing about what is soldered to them. The
board-level hardware -- here, the key matrix -- is emulated HERE, in the test,
by reacting to the firmware driving columns and reading rows.

Mechanism: uCsim is driven interactively over its command socket (`-Z <port>`),
which flushes immediately (a block-buffered stdout pipe would not) and, with
`-b`, is free of ANSI-color noise. The `-P` null prompt terminates every reply,
so each command round-trips in well under a millisecond. We set a breakpoint at
`user_matrix_read_rows`; on every hit we look at which column the firmware is
driving low and pull the matching rows low for the keys staged as pressed --
exactly what the physical matrix would do -- then continue. No matrix knowledge
lives in the simulator.
"""
import unittest
import os
import re
import select
import socket
import subprocess
import time

from sim import find_board_firmware, find_firmware, find_sim, load_symbols, static_symbol
from pathlib import Path

# --- Air60 matrix wiring (src/keyboards/nuphy-air60/kbdef.h) ----------------
# P-register SFR addresses (src/sino51lib/sh68f90/sh68f90.h).
P1, P2, P3, P5, P7 = 0x90, 0x98, 0xa0, 0x88, 0xf8
P0, P4, P6 = 0x80, 0xb0, 0xc0

# Columns are driven low one at a time; each pressed key shorts its column to
# its row, so the row reads low while that column is driven.
COL_PIN = {0: (P5, 0), 1: (P5, 1), 2: (P5, 2),
           3: (P3, 5), 4: (P3, 4), 5: (P3, 3), 6: (P3, 2), 7: (P3, 1), 8: (P3, 0),
           9: (P2, 5), 10: (P2, 4), 11: (P2, 3), 12: (P2, 2), 13: (P2, 1), 14: (P2, 0),
           15: (P1, 5)}
ROW_PIN = {0: (P7, 1), 1: (P7, 2), 2: (P7, 3), 3: (P5, 3), 4: (P5, 4)}

# Direction registers (PxCR, 1 = output) of the column ports.
PORT_CR = {P0: 0xe1, P1: 0xe2, P2: 0xe3, P3: 0xe4, P4: 0xe5, P5: 0xe6, P6: 0xe7, P7: 0xd1}

# --- K530 Pro (src/keyboards/redragon-k530-pro/kbdef.h) ---------------------
# Same pins as the Air60 for columns 0-13 and rows 0-4; no columns 14/15.
K530_COL_PIN = {c: COL_PIN[c] for c in range(14)}
K530_CABLE_BIT = 5   # P7.5: 1 = USB cable power present
K530_KBDEF = Path(__file__).resolve().parent.parent / "src/keyboards/redragon-k530-pro/kbdef.h"


def k530_kbdef_int(name):
    """The value of `#define <name> <number>` in the K530's kbdef.h."""
    return int(re.search(r"^#\s*define\s+%s\s+(\d+)" % name, K530_KBDEF.read_text(), re.M).group(1))


# The clock (smk/timer.h, timer_ticks): one tick per LED subframe.
K530_FRAME_US = k530_kbdef_int("K530_LED_FRAME_US")
K530_FRAME_TICKS = 15
K530_TICK_US = (K530_FRAME_US + 7) // K530_FRAME_TICKS   # TIMER_TICK_US


def k530_ticks(ms):
    """TIMER_TICKS(ms) of the K530."""
    return (ms * 1000 + K530_TICK_US // 2) // K530_TICK_US


K530_SAVE_TICKS = k530_ticks(k530_kbdef_int("SETTINGS_SAVE_DELAY_MS"))


# --- K656 Pro (src/keyboards/redragon-k656-pro/kbdef.h) ---------------------
K656_COL_PIN = {0: (P6, 0), 1: (P6, 1), 2: (P6, 2), 3: (P6, 3),
                4: (P6, 4), 5: (P6, 5), 6: (P6, 6), 7: (P6, 7),
                8: (P5, 0), 9: (P5, 1), 10: (P5, 2), 11: (P5, 7),
                12: (P4, 0), 13: (P4, 2), 14: (P4, 3), 15: (P4, 5), 16: (P4, 6),
                17: (P7, 4), 18: (P0, 5)}
K656_ROW_PIN = {0: (P7, 0), 1: (P7, 1), 2: (P7, 2), 3: (P7, 3), 4: (P5, 3), 5: (P5, 4)}
K656_CABLE_BIT = 4   # P4.4: 1 = USB cable power present

# The 100 switches: every (col, row) but these empty matrix positions.
K656_NO_SWITCH = {(14, 1), (14, 2), (12, 3), (14, 3), (18, 3), (11, 4), (12, 4),
                  (3, 5), (4, 5), (6, 5), (7, 5), (11, 5), (12, 5), (18, 5)}
K656_KEYS = [(c, r) for r in range(6) for c in range(19) if (c, r) not in K656_NO_SWITCH]


class UcsimSession:
    """Interactive uCsim over its command socket, framed on the `-P` null prompt.

    The SIE model logs endpoint traffic to the simulator's stderr. cmd() and
    batch() read that pipe together with the socket (select) and drain it
    once the reply is complete, into `self.serr`. uCsim is single-threaded
    and its stderr is unbuffered, so every line it logs during a command is
    in the pipe before that command's reply: when cmd()/batch() return, the
    log is complete up to that reply, and a "no report was sent" check cannot
    pass because a reader was late.
    """
    def __init__(self, firmware=None, sim=None, cpu="sh68f90"):
        self.sim = sim or find_sim()
        self.firmware = firmware or find_firmware()
        # A per-session port (not a fixed one), so independent sessions -- e.g. a
        # parallel test runner -- never collide on it. There is a tiny race
        # between picking a free port and uCsim binding it, so retry on a fresh
        # port if the launch never comes up.
        last_err = None
        for _ in range(5):
            self.port = self._free_port()
            self.proc = subprocess.Popen(
                [self.sim, "-b", "-P", "-Z", str(self.port), "-t", cpu],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE)
            self.serr = []
            self._serr_fd = self.proc.stderr.fileno()
            os.set_blocking(self._serr_fd, False)

            self.sock = None
            end = time.time() + 5
            while self.sock is None and time.time() < end and self.proc.poll() is None:
                try:
                    self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=0.3)
                except OSError as e:
                    last_err = e
                    time.sleep(0.02)
            if self.sock is not None:
                break
            self.proc.kill()                 # this port did not come up; try another
            self.proc.wait()
            self.proc.stderr.close()
        if self.sock is None:
            raise RuntimeError("uCsim command socket never opened (last: %r)" % last_err)
        # Without this every tiny command/reply pays ~40 ms of Nagle +
        # delayed-ACK latency -- crippling for the per-row-read reactive loop.
        # TCP_NODELAY disables our Nagle; uCsim sends its reply in several small
        # writes, so we also disable delayed-ACK (TCP_QUICKACK, re-armed after
        # every recv since it is one-shot) to keep its sends flowing. ~41 ms ->
        # ~0 ms per command.
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._quickack = getattr(socket, "TCP_QUICKACK", None)
        self.sock.settimeout(10)
        self._drain_startup()
        self.cmd('file "%s"' % self.firmware)

    # --- plumbing ---------------------------------------------------------
    @staticmethod
    def _free_port():
        """An OS-assigned free TCP port to hand to uCsim's -Z (closed again right
        away, so it is free for uCsim to bind)."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def _read_stderr(self):
        """Append whatever the simulator's stderr pipe holds now to self.serr
        (non-blocking)."""
        if self._serr_fd is None:
            return
        while True:
            try:
                data = os.read(self._serr_fd, 65536)
            except BlockingIOError:
                return
            if not data:                     # EOF: the simulator has exited
                self._serr_fd = None
                return
            self.serr.append(data.decode("latin1"))

    def _recv_reply(self, prompts):
        """Read the socket until `prompts` NUL prompts have come; drain stderr
        meanwhile (so a full pipe never blocks uCsim) and once more at the
        end (so the log holds every line written before the reply)."""
        buf = bytearray()
        timeout = self.sock.gettimeout()
        while buf.count(b"\x00") < prompts:
            fds = [self.sock] + ([self._serr_fd] if self._serr_fd is not None else [])
            ready, _, _ = select.select(fds, [], [], timeout)
            if not ready:
                raise socket.timeout("no reply from uCsim within %s s" % timeout)
            if self._serr_fd is not None and self._serr_fd in ready:
                self._read_stderr()
            if self.sock in ready:
                chunk = self.sock.recv(65536)
                if self._quickack is not None:
                    self.sock.setsockopt(socket.IPPROTO_TCP, self._quickack, 1)
                if not chunk:
                    break
                buf += chunk
        self._read_stderr()
        return buf

    def _drain_startup(self):
        """Consume the telnet handshake + banner (several NULs) until idle."""
        self.sock.settimeout(0.3)
        try:
            while True:
                if not self.sock.recv(4096):
                    break
        except OSError:
            pass
        self.sock.settimeout(10)

    def cmd(self, c):
        """Send one command; return its reply text up to the NUL prompt."""
        self.sock.sendall((c + "\n").encode())
        buf = self._recv_reply(1)
        # strip the echoed command line and \r; drop everything past the NUL
        text = buf.split(b"\x00", 1)[0].decode("latin1").replace("\r", "")
        return text

    def batch(self, cmds):
        """Send several commands in one write and return their replies (as
        cmd() does). The flake's patched uCsim answers every command at once,
        so a batch only saves round trips. (An unpatched uCsim sleeps 100 ms
        between console polls once it has been up for 2 s, core/utils.src/
        app.cc run_nogo -> loop_delay: there a batch is much faster than
        separate commands, and the tests still pass, only slower.) A `run`
        must be the last command: uCsim reads console input while it
        simulates, so a command sent after it would run in the middle of the
        simulation."""
        if not cmds:
            return []
        self.sock.sendall("".join(c + "\n" for c in cmds).encode())
        buf = self._recv_reply(len(cmds))
        parts = buf.split(b"\x00")[:len(cmds)]
        return [b.decode("latin1").replace("\r", "") for b in parts]

    @staticmethod
    def parse_dump(out):
        """{address: byte} from a `dump sfr|xram|iram` reply. uCsim prints an
        SFR it has a name for on its own line (`0xc8 T2CON: 0b... 0x84 ...`) and
        everything else as rows of bare hex bytes (`0xc1   00 00 40 ...`)."""
        vals = {}
        for line in out.splitlines():
            m = re.match(r"\s*0x([0-9a-fA-F]+)\s+\w+:\s+0b[01]+\s+0x([0-9a-fA-F]{2})", line)
            if m:
                vals[int(m.group(1), 16)] = int(m.group(2), 16)
                continue
            m = re.match(r"\s*0x([0-9a-fA-F]+)\s+((?:[0-9a-fA-F]{2} )*[0-9a-fA-F]{2})(?:\s|$)", line)
            if m:
                base = int(m.group(1), 16)
                for i, x in enumerate(m.group(2).split()):
                    vals[base + i] = int(x, 16)
        return vals

    def stderr_text(self):
        """The simulator's stderr so far: complete up to the last reply."""
        self._read_stderr()
        return "".join(self.serr)

    def clear_log(self):
        """Forget the SIE log read so far (a session shared by several tests
        clears it before each one, so ep1_reports() starts empty)."""
        self.serr.clear()

    def close(self):
        try:
            # `kill` shuts uCsim down at once; `quit` only closes this console
            # and the wait below then ran into its 3 s timeout on every close.
            self.cmd("kill")
        except OSError:
            pass
        try:
            self.proc.wait(timeout=3)
        except Exception:
            self.proc.kill()
            try:
                self.proc.wait(timeout=2)
            except Exception:
                pass
        try:
            self.sock.close()
        except OSError:
            pass
        if self._serr_fd is not None and self.proc.poll() is not None:
            os.set_blocking(self._serr_fd, True)
            try:
                rest = self.proc.stderr.read()   # the simulator has exited: read to EOF
            except Exception:
                rest = b""
            self.serr.append((rest or b"").decode("latin1"))
            self._serr_fd = None
        try:
            self.proc.stderr.close()
        except Exception:
            pass

    # --- typed accessors --------------------------------------------------
    def get_sfr(self, addr):
        # uCsim labels SFRs it knows with a verbose line and dumps the rest bare
        # (its 8051 names don't match the SH68F90 remapping -- e.g. 0x88 is really
        # P5, 0xf8 is P7 -- so only the value matters):
        #   0x88 TCON:            0b00000000 0x00 '.'   0     <- named
        #   0xf8                  00 .                        <- bare (P7)
        # Skip the echo, then read the named "0x<HH>" after the binary field,
        # falling back to the bare hex byte after the address.
        return UcsimSession._sfr_value(self.cmd("dump sfr 0x%02x 0x%02x" % (addr, addr)))

    @staticmethod
    def _sfr_value(out):
        """The value in a one-SFR `dump sfr` reply (see get_sfr). Only the
        dump lines count: a batch() puts every command's echo in the first
        reply."""
        data = "\n".join(l for l in out.splitlines() if l.lstrip().startswith("0x"))
        m = (re.search(r"0b[01]+\s+0x([0-9a-fA-F]{2})", data)
             or re.search(r"^\s*0x[0-9a-fA-F]+\s+([0-9a-fA-F]{2})\b", data, re.M))
        return int(m.group(1), 16) if m else None

    def set_sfr(self, addr, val):
        self.cmd("set mem sfr 0x%02x 0x%02x" % (addr, val))

    # Staging cells the SH68F90 model reads as the external pin level of P0 / P4 /
    # P5 / P7 (see sh68f90.cc). Writing here drives the pins the board would drive.
    PIN_STAGE = {P0: 0x1F10, P4: 0x1F14, P5: 0x1F15, P7: 0x1F17}

    def set_pin(self, port, level):
        """Set the external level the board presents on `port`'s pins (input bits
        read this; idle high == pull-ups). `port` is the SFR address (P0/P4/P5/P7)."""
        self.cmd("set mem xram 0x%x 0x%02x" % (self.PIN_STAGE[port], level))

    def get_xram(self, addr, n=1):
        out = self.cmd("dump xram 0x%x 0x%x" % (addr, addr + n - 1))
        vals = []
        for line in out.splitlines():
            m = re.match(r"\s*0x[0-9a-fA-F]+\s+((?:[0-9a-fA-F]{2} )+)", line)
            if m:
                vals += [int(x, 16) for x in m.group(1).split()]
        return vals[:n]

    def brk(self, addr):
        self.cmd("break 0x%x" % addr)

    def run(self):
        return self.cmd("run")

    @staticmethod
    def stopped_at(out):
        m = re.findall(r"Stop at 0x([0-9a-fA-F]+)", out)
        return int(m[-1], 16) if m else None


class Air60Sim(UcsimSession):
    """A UcsimSession wired up as the Air60 board: the CONN_MODE switch and the
    key matrix (KeyMatrix) are driven test-side, so the simulator stays a pure
    SH68F90. Resolves the firmware addresses it needs from the SDCC `.map`."""

    def __init__(self, firmware=None, sim=None):
        super().__init__(firmware, sim)
        self.sym = load_symbols(Path(self.firmware).with_suffix(".map"))
        self.matrix = KeyMatrix()
        # Stack base = linker stack-start (__start__stack) minus 1 (SP reset),
        # matching the firmware's derived STACK_BASE so the high-water numbers
        # agree and don't drift as globals move SSEG. (__start__stack has no
        # area-letter prefix, so load_symbols doesn't see it.)
        self.stack_base = self._linker_sym("__start__stack") - 1

    def _a(self, name):
        """Address of a symbol: "name", or "module$name" for a static of
        <module>.c (KeyError if it does not exist)."""
        if "$" in name:
            if name not in self.sym:
                self.sym[name] = static_symbol(self.firmware, *name.split("$"))
            return self.sym[name]
        # Firmware built before this symbol exists cannot exercise the path that
        # needs it; skip rather than fail so the harness can land ahead of it.
        if name not in self.sym:
            raise unittest.SkipTest(f"firmware has no {name} yet")
        return self.sym[name]

    def _linker_sym(self, name):
        pat = re.compile(r"^\s*([0-9A-Fa-f]+)\s+%s\b" % re.escape(name))
        with open(Path(self.firmware).with_suffix(".map")) as f:
            for line in f:
                m = pat.match(line)
                if m:
                    return int(m.group(1), 16)
        raise KeyError("%s not found in .map" % name)

    def mark_usb_configured(self):
        """Force usb_device_state = CONFIGURED (2). boot() stops at the main loop
        without driving real enumeration, so the firmware sits in DEFAULT; since
        usb_send_* gates on CONFIGURED, report-path tests must mark it first."""
        self.cmd("set mem xram 0x%x 0x02" % self._a("usb_device_state"))

    def mark_boot_protocol(self):
        """Force boot protocol on interface 0, as a host does with SET_PROTOCOL(0):
        the firmware starts in report protocol and then sends keys as the NKRO
        report on EP2. Tests of the 6-key report on EP1 mark this first."""
        self.cmd("set mem xram 0x%x 0x00" % self._a("interface0_protocol"))

    def boot(self, usb=True):
        """Boot from reset to the main loop. Only the real-time delays are
        skipped (they are calibrated busy-loops that would otherwise spin for
        millions of sim cycles). No matrix-buffer wipe is needed: the SH68F90
        model reads idle input pins high (pull-ups), so the boot-time scans see
        no keys. The CONN_MODE switch (P5.5) likewise idles high == USB; for RF
        we pull it low before kb_init samples it."""
        self.matrix.usb_mode = usb
        self.cmd("reset")
        self.cmd("set mem rom 0x%x 0x22" % self._a("delay_us"))   # RET
        self.cmd("set mem rom 0x%x 0x22" % self._a("delay_ms"))   # RET
        if not usb:
            self.set_pin(P5, 0xff & ~0x20)       # CONN_MODE = RF
        self.brk(self._a("kb_update_switches"))
        self.run()
        self.cmd("delete")

    def scan_for_report(self, max_hits=200):
        """Run the matrix scan, servicing every row read from the test-side
        KeyMatrix, until the firmware emits a new keyboard report (6-key on EP1
        or NKRO on EP2; or max_hits row reads elapse). Returns all EP1 reports
        seen so far; the NKRO ones are in nkro_reports()."""
        rr = self._a("user_matrix_read_rows")
        self.brk(rr)
        before = len(self.ep1_reports()) + len(self.nkro_reports())
        for _ in range(max_hits):
            self.run()
            self.matrix.inject(self)
            if len(self.ep1_reports()) + len(self.nkro_reports()) > before:
                break
        self.cmd("delete")
        return self.ep1_reports()

    def send_report_direct(self, keys):
        """Cold-invoke send_keyboard_report() with a staged 6KRO report and
        return the EP1 reports captured. This tests the report path itself,
        independent of the matrix; must be booted in USB mode first (so the
        report goes to EP1, not the RF link). Stages a return frame on the
        firmware's stack so the function returns onto a NOP sled at 0x9000."""
        report = [0x00, 0x00] + (list(keys) + [0] * 6)[:6]
        base = 0x85
        self.cmd("set mem rom 0x9000 " + " ".join(["0x00"] * 16))
        self.cmd("set mem xram 0x%x %s"
                 % (self._a("keyboard_report"), " ".join("0x%02x" % b for b in report)))
        self.cmd("set mem iram 0x%x 0x00" % (base + 1))
        self.cmd("set mem iram 0x%x 0x90" % (base + 2))     # return high byte -> 0x90xx
        self.set_sfr(0x81, base + 2)                        # SP
        self.cmd("pc 0x%x" % self._a("send_keyboard_report"))
        self.brk(0x9000)
        self.run()
        self.cmd("delete")
        return self.ep1_reports()

    def ep1_reports(self):
        """Every EP1 (keyboard) report the SIE has logged, as byte lists."""
        return [[int(x, 16) for x in m.split()]
                for m in re.findall(r"\[SIE\] EP1 IN \d+ bytes:((?: [0-9a-f]{2})*)",
                                    self.stderr_text())]

    def nkro_reports(self):
        """Every NKRO report (EP2, report ID 6) the SIE has logged, as byte
        lists: ID, modifiers, then one bit per usage, bit 0 first."""
        reps = [[int(x, 16) for x in m.split()]
                for m in re.findall(r"\[SIE\] EP2 IN \d+ bytes:((?: [0-9a-f]{2})*)",
                                    self.stderr_text())]
        return [r for r in reps if r and r[0] == 6]

    def console_text(self):
        """Decode the console ring buffer to text. dprint_str() (the boot banner,
        key logs, ...) writes here; on hardware it is drained over USB EP2. Read
        at the main loop -- before console_task() first runs -- it still holds the
        boot banner."""
        cb = self._a("console$console_buf")
        raw = self.get_xram(cb, 128)
        return "".join(chr(b) if 32 <= b < 127 else " " for b in raw)

    def fire_usb_vector(self):
        """Park on a NOP sled, raise USBIF1.SETUPIF, and let the CPU accept the
        USB interrupt. Returns (sp_before, sp_after, stopped_addr) so a test can
        check the 2-byte return-address push and the vector target (0x3b). Must
        be booted first (so EA / IEN1.EUSB are set by usb_init)."""
        self.cmd("set mem rom 0x9000 " + " ".join(["0x00"] * 16))   # NOP sled
        self.cmd("pc 0x9000")
        pre = self.get_sfr(0x81)                       # SP before the IRQ
        self.set_sfr(0x92, 0x10)                       # USBIF1.SETUPIF
        self.brk(0x3b)
        out = self.run()
        self.cmd("delete")
        post = self.get_sfr(0x81)                      # SP after the push
        return pre, post, self.stopped_at(out)

    def get_iram(self, addr, n):
        out = self.cmd("dump iram 0x%x 0x%x" % (addr, addr + n - 1))
        vals = []
        for line in out.splitlines():
            m = re.match(r"\s*0x[0-9a-fA-F]+\s+((?:[0-9a-fA-F]{2} )+)", line)
            if m:
                vals += [int(x, 16) for x in m.group(1).split()]
        return vals[:n]

    def nest_usb_descriptor(self):
        """Fire a GET_DESCRIPTOR(device) control transfer so the USB ISR (the
        deepest interrupt handler) runs nested over the main loop -- used to push
        the stack to its deepest reachable point. Leaves the EP0 IN packets in
        the SIE log.

        Two stops: first the USB vector (the ISR was accepted), then
        kb_update_switches (main-loop code, so the ISR has returned). A single
        stop at kb_update_switches can come first when the CPU is parked in
        another ISR that returns right onto that address: uCsim stops there
        before it takes the pending USB interrupt."""
        setup = [0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x40, 0x00]  # GET_DESCRIPTOR device
        self.cmd("set mem xram 0x1100 " + " ".join("0x%02x" % b for b in setup))
        self.set_sfr(0x92, 0x10)                       # USBIF1.SETUPIF
        self.brk(0x3b)                                 # USB vector
        self.run()
        self.cmd("delete")
        self.brk(self._a("kb_update_switches"))
        self.run()                                     # the ISR runs to completion
        self.cmd("delete")

    # Top of the SH68F90's 256-byte internal RAM (stack base is per-build, see
    # self.stack_base, derived from __start__stack to match the firmware).
    STACK_TOP = 0xFF

    def paint_stack(self, sentinel=0xAA):
        """Fill the stack above the live frame with a sentinel, so
        stack_highwater() can tell afterwards how deep the firmware went.
        Painting starts above SP so the frames the run needs survive."""
        addr = self.get_sfr(0x81) + 1
        while addr <= self.STACK_TOP:
            # a long `set mem` echoes back more than one reply, so write a row at a time
            n = min(16, self.STACK_TOP - addr + 1)
            self.cmd("set mem iram 0x%02x " % addr + " ".join(["0x%02x" % sentinel] * n))
            addr += n

    def stack_highwater(self, base=None, sentinel=0xAA):
        """Bytes of the painted stack (base+1 .. 0xFF) used at the peak: the
        highest address still overwritten from its sentinel."""
        if base is None:
            base = self.stack_base
        vals = self.get_iram(base + 1, self.STACK_TOP - base)
        used = 0
        for i, b in enumerate(vals):
            if b != sentinel:
                used = i + 1
        return used


class KeyMatrix:
    """The Air60 key matrix, emulated test-side. Holds the set of pressed
    (col, row) keys and, whenever the firmware is reading the rows, drives the
    external pin levels: each row idles high (pull-up) and is pulled low only if
    a pressed key on the currently-scanned column shorts it there. Also presents
    the CONN_MODE switch (P5.5: 1=USB, 0=RF) via `usb_mode`.

    strict=True counts a column as driven only when its pin is an output
    (PxCR bit 1) with its latch low -- a high latch or an input column drives
    nothing. `col_pin` and `row_pin` map the board's columns and rows to
    (port, bit), rows on P5 and P7 only; `p7_idle` is the level of the P7 pins
    that are not rows (the K530 cable detect)."""

    def __init__(self, strict=False, col_pin=COL_PIN, row_pin=ROW_PIN):
        self.pressed = set()
        self.usb_mode = True
        self.strict = strict
        self.col_pin = col_pin
        self.row_pin = row_pin
        self.p7_idle = 0xFF
        self.p5_idle = 0xFF   # P5 pins that are not rows (K530: K1 switch, P5.6; K656: mode switch, P5.5 / P5.6)

    def levels(self, col):
        """(P7, P5) external pin levels while column `col` is the one driven
        low: the rows of the pressed keys on that column pulled low."""
        return self._row_levels({r for (c, r) in self.pressed if c == col})

    def _row_levels(self, low_rows):
        """(P7, P5) pin levels with `low_rows` pulled low, every other pin idle."""
        level = {P7: self.p7_idle,
                 P5: self.p5_idle if self.usb_mode else self.p5_idle & ~0x20}   # CONN_MODE
        for r in low_rows:
            port, bit = self.row_pin[r]
            level[port] &= ~(1 << bit)
        return level[P7], level[P5]

    def press(self, col, row):
        self.pressed.add((col, row))

    def release(self, col, row):
        self.pressed.discard((col, row))

    def clear(self):
        self.pressed.clear()

    def _col_driven_low(self, sess, col, port_cache):
        sfr, bit = self.col_pin[col]
        v = port_cache.get(sfr)
        if v is None:
            v = port_cache[sfr] = sess.get_sfr(sfr) or 0
        if self.strict:
            cr = port_cache.get(PORT_CR[sfr])
            if cr is None:
                cr = port_cache[PORT_CR[sfr]] = sess.get_sfr(PORT_CR[sfr]) or 0
            if not cr & (1 << bit):
                return False
        return (v & (1 << bit)) == 0

    def inject(self, sess):
        """Drive the external pin levels of P5/P7 for the column being scanned:
        idle rows high, pull a pressed key's row low only while its column is
        driven (so the multiplexed scan never sees a phantom)."""
        port_cache = {}
        low_rows = set()
        for (c, r) in self.pressed:
            if self._col_driven_low(sess, c, port_cache):
                low_rows.add(r)
        p7, p5 = self._row_levels(low_rows)
        sess.set_pin(P7, p7)
        sess.set_pin(P5, p5)


class RedragonSim(Air60Sim):
    """What the Redragon K530 Pro and K656 Pro sessions share: boot, the power-on
    ISP check and the key scan helpers. There is no CONN_MODE switch; boot()
    leaves P5 alone.

    A board class sets `self.matrix` (a strict KeyMatrix with its pins: a column
    counts as driven only as an output with its latch low) and:
      DEBOUNCE_SCANS  scans until a stable change reaches matrix_task()
      SETTLE_SCANS    scans the key helpers run by default, so that a press or
                      release is through before they return
      SCAN_READS      row reads per scan"""

    def __init__(self, firmware, sim=None):
        super().__init__(firmware, sim)
        self.set_usb_sof(True)

    def boot(self):
        """Boot from reset to the main loop, skipping only the real-time delays
        (see Air60Sim.boot). One batch: the breakpoint deletes itself (and any
        left from before) when it stops."""
        out = self.batch(["delete", "reset",
                          "set mem rom 0x%x 0x22" % self._a("delay_us"),    # RET
                          "set mem rom 0x%x 0x22" % self._a("delay_ms"),    # RET
                          "break 0x%x" % self._a("kb_update_switches"), "commands delete",
                          "run"])[-1]
        if self.stopped_at(out) != self._a("kb_update_switches"):
            raise AssertionError("boot did not reach the main loop (stopped at %r)" % (self.stopped_at(out),))

    def set_usb_sof(self, present):
        """The simulator has no SOF model: replace usb_take_sof() (if the image
        has it) with `return present`. Kept across resets (ROM patch);
        __init__ sets it present, so the default image stays on USB."""
        if "usb_take_sof" in self.sym:
            self.cmd("set mem rom 0x%x 0x75 0x82 0x%02x 0x22"   # MOV DPL,#present; RET
                     % (self.sym["usb_take_sof"], 1 if present else 0))

    # ISP entry of the stock bootloader.
    # Not part of the smk image: a breakpoint there catches the jump.
    ISP_ENTRY = 0xFF00

    def power_on(self, pressed=(), release_after=None, press_after=None,
                 stage_sfr=None, stop_at_return=False, max_reads=64):
        """Reset and run the power-on ISP check with `pressed` (col, row) keys
        held. Every stop at early_isp_read_rows drives the row pins from the
        test-side matrix. `release_after=n`: the keys let go after n samples;
        `press_after=n`: they go down only after n samples. `stage_sfr`
        ({addr: value}) is written after the reset, before the first
        instruction runs (e.g. the CLKCON the stock bootloader hands over).
        `stop_at_return`: stop right after startup_early_hook() returns
        (before crt0's data init) instead of at main.

        Returns "isp" (stopped at ISP_ENTRY), "app" (stopped at main) or
        "returned" (stop_at_return) and leaves the session stopped there.
        Sets `early_reads` (the number of row samples) and `first_stop`,
        `first_sp`, `first_stack` (PC, SP and the stack bytes above the
        stack base at the first stop after reset)."""
        # Fail, never skip: an image without the escape must not pass.
        missing = [n for n in ("early_isp_read_rows", "main") if n not in self.sym]
        if missing:
            raise AssertionError("firmware has no %s: power-on ISP escape missing" % ", ".join(missing))
        rr, app = self.sym["early_isp_read_rows"], self.sym["main"]
        if stop_at_return:
            # startup.c: `lcall _startup_early_hook` is the first instruction
            # of __sdcc_external_startup, so the hook returns to +3.
            app = self.sym["__sdcc_external_startup"] + 3
        self.cmd("delete")
        self.matrix.clear()
        if press_after is None:
            for k in pressed:
                self.matrix.press(*k)
        self.cmd("reset")
        self.matrix.inject(self)              # no column is driven yet: rows idle
        for addr, val in (stage_sfr or {}).items():
            self.set_sfr(addr, val)
        for addr in (rr, self.ISP_ENTRY, app):
            self.brk(addr)
        self.early_reads = 0
        self.first_stop = self.first_sp = self.first_stack = None
        try:
            for _ in range(max_reads):
                pc = self.stopped_at(self.run())
                if self.first_stop is None:
                    self.first_stop, self.first_sp = pc, self.get_sfr(0x81)
                    depth = self.first_sp - self.stack_base
                    self.first_stack = self.get_iram(self.stack_base + 1, depth) if depth > 0 else []
                if pc == self.ISP_ENTRY:
                    return "isp"
                if pc == app:
                    return "returned" if stop_at_return else "app"
                if pc != rr:
                    raise AssertionError("power-on stopped at %r, not at a known breakpoint" % pc)
                n = self.early_reads
                if press_after is not None and n == press_after:
                    for k in pressed:
                        self.matrix.press(*k)
                if release_after is not None and n == release_after:
                    self.matrix.clear()
                self.early_reads += 1
                self.matrix.inject(self)
            raise AssertionError("no ISP jump or app start after %d row reads" % max_reads)
        finally:
            self.cmd("delete")

    DPL = 0x82   # SDCC passes a function's first uint8_t argument in DPL

    def scan_for_report(self, max_hits=None):
        """Air60Sim.scan_for_report; by default at most SETTLE_SCANS scans."""
        return super().scan_for_report(self.SETTLE_SCANS * self.SCAN_READS if max_hits is None else max_hits)

    def drive(self, scans=None, before=()):
        """Run `scans` (default SETTLE_SCANS) full key scans with the keys in self.matrix.pressed held:
        uCsim pulls a pressed key's row low whenever the firmware selects its
        column. The main loop handles a scan's changes long before the next
        scan ends. `before`: extra breakpoint commands for the run. Returns the
        run's output.

        The whole run is one batch instead of one round trip per row read
        (scan_for_report): fewer round trips, and much faster on an unpatched
        uCsim (see UcsimSession.batch). uCsim keeps
        one breakpoint per address, so a single never-true condition on
        user_matrix_col_select computes the row levels of the selected column
        (its argument, in DPL) and writes them to the pin staging cells;
        user_matrix_col_deselect writes the idle levels back."""
        if scans is None:
            scans = self.SETTLE_SCANS
        idle7, idle5 = self.matrix.levels(None)
        e7, e5 = "%d" % idle7, "%d" % idle5
        for col in sorted({c for c, _ in self.matrix.pressed}):
            p7, p5 = self.matrix.levels(col)
            e7 += "-(sfr[0x%x]==%d)*%d" % (self.DPL, col, idle7 - p7)
            e5 += "-(sfr[0x%x]==%d)*%d" % (self.DPL, col, idle5 - p5)
        stage = lambda v7, v5: '"(xram[0x%x]=%s)*0+(xram[0x%x]=%s)*0"' % (
            self.PIN_STAGE[P7], v7, self.PIN_STAGE[P5], v5)
        post = self._a("user_matrix_scan_post")
        out = self.batch(["delete"] + list(before) + [
            "set mem xram 0x%x 0x%02x" % (self.PIN_STAGE[P7], idle7),
            "set mem xram 0x%x 0x%02x" % (self.PIN_STAGE[P5], idle5),
            "break 0x%x 1 if %s" % (self._a("user_matrix_col_select"), stage(e7, e5)),
            "break 0x%x 1 if %s" % (self._a("user_matrix_col_deselect"), stage(idle7, idle5)),
            # the stop deletes every breakpoint itself: no extra round trip
            "break 0x%x %d" % (post, scans), "commands delete", "run"])[-1]
        if self.stopped_at(out) != post:
            raise AssertionError("stopped at %r, not after a key scan" % (self.stopped_at(out),))
        return out

    def run_main_loops(self, n):
        """Run until the main loop has reached kb_update_switches() n times
        (one batch: a hit count, and the stop deletes the breakpoint)."""
        a = self._a("kb_update_switches")
        out = self.batch(["delete", "break 0x%x %d" % (a, n), "commands delete", "run"])[-1]
        if self.stopped_at(out) != a:
            raise AssertionError("main loop did not come round (stopped at %r)" % (self.stopped_at(out),))


class K530Sim(RedragonSim):
    """The Redragon K530 Pro: 14 columns, 5 rows, the cable detect on P7.5 and
    the K1 mode switch on P1.0 / P5.6. `firmware` defaults to the built
    redragon-k530-pro default layout; any K530 hex works."""

    # Key debounce (kbdef.h MATRIX_DEBOUNCE_MS 5, MATRIX_SCAN_PERIOD_US 870):
    # a change reaches matrix_task() DEBOUNCE_SCANS scans after the first scan
    # that reads it, if it stays put.
    DEBOUNCE_SCANS = 6
    SETTLE_SCANS = DEBOUNCE_SCANS + 2
    SCAN_READS = 14 * 2   # row reads per scan: two samples per column

    def __init__(self, firmware=None, sim=None):
        firmware = firmware or find_board_firmware("redragon-k530-pro")
        if firmware is None:
            # Never fall back to Air60Sim's default (the nuphy hex).
            raise FileNotFoundError("no redragon-k530-pro firmware .hex (build it: "
                                    "meson compile -C build redragon-k530-pro_default_smk.hex)")
        super().__init__(firmware, sim)
        self.matrix = KeyMatrix(strict=True, col_pin=K530_COL_PIN)

    def set_k1(self, a, b):
        """K1 mode switch levels: P1.0 (a; P1 reads its latch here, the
        firmware never writes bit 0) and P5.6 (b, staged with the key matrix).
        (1, 1) 2.4G, (1, 0) BT1, (0, 1) BT2."""
        p1 = self.get_sfr(P1)
        self.set_sfr(P1, (p1 | 1) if a else (p1 & ~1))
        if b:
            self.matrix.p5_idle |= 1 << 6
        else:
            self.matrix.p5_idle &= ~(1 << 6)
        self.set_pin(P5, self.matrix.p5_idle)

    def set_cable(self, present):
        """Present (or remove) USB cable power on P7.5, now and on every later
        row read."""
        if present:
            self.matrix.p7_idle |= 1 << K530_CABLE_BIT
        else:
            self.matrix.p7_idle &= ~(1 << K530_CABLE_BIT)
        self.set_pin(P7, self.matrix.p7_idle)

    def force_lpd(self, k):
        """The battery voltage (VUSB) is below LPD level k and above level
        k - 1 (1 <= k <= 16). The simulator has no detector: battery.c calls
        delay_us() between its level switch and its read of LPDF, so delay_us(),
        a RET since boot(), sets LPDF when LPDSEL >= k. (Every other caller has
        LPDSEL = 0.)"""
        self.cmd("set mem rom 0x%x 0xe5 0x89 0x24 0x%02x 0x50 0x03 0x43 0xb3 0x40 0x22"
                 % (self._a("delay_us"), 256 - k))   # MOV A,LPDSEL; ADD A,#-k; JNC +3; ORL LPDCON,#LPDF; RET


class K656Sim(RedragonSim):
    """The Redragon K656 Pro: 19 columns, 6 rows, the cable detect on P4.4 and
    the mode switch on P5.5 / P5.6. `firmware` defaults to the built
    redragon-k656-pro minimal layout."""

    DEBOUNCE_SCANS = 5    # 5000 us / kbdef.h MATRIX_SCAN_PERIOD_US, rounded up
    SETTLE_SCANS = DEBOUNCE_SCANS + 2
    SCAN_READS = 19 * 2   # row reads per scan: two samples per column

    def __init__(self, firmware=None, sim=None):
        firmware = firmware or find_board_firmware("redragon-k656-pro", "minimal")
        if firmware is None:
            raise FileNotFoundError("no redragon-k656-pro firmware .hex (build it: "
                                    "meson compile -C build redragon-k656-pro_minimal_smk.hex)")
        super().__init__(firmware, sim)
        self.matrix = self.new_matrix()

    @staticmethod
    def new_matrix():
        """The K656 key matrix, all keys up."""
        return KeyMatrix(strict=True, col_pin=K656_COL_PIN, row_pin=K656_ROW_PIN)

    def set_switch(self, p55, p56):
        """Mode switch levels, now and on every later row read: (1, 1) USB,
        (0, 1) 2.4G, (1, 0) Bluetooth."""
        self.matrix.p5_idle = 0xFF & ~((not p55) << 5) & ~((not p56) << 6)
        self.set_pin(P5, self.matrix.p5_idle)

    def set_cable(self, present):
        """Present (or remove) USB cable power on P4.4 (P4 has no row pins)."""
        self.set_pin(P4, 0xFF if present else 0xFF & ~(1 << K656_CABLE_BIT))


def power_on(pressed=(), release_after=None, firmware=None, sess=None, **kw):
    """Power the K530 on with `pressed` keys held; see RedragonSim.power_on.
    Returns ("isp" | "app", sess). Pass `sess` to reuse one simulator across
    calls (each call resets it); otherwise a new K530Sim is opened on
    `firmware` (default: the built default layout) and the caller closes it."""
    if sess is None:
        sess = K530Sim(firmware=firmware)
    return sess.power_on(pressed, release_after=release_after, **kw), sess
