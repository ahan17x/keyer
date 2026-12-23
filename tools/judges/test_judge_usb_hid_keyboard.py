"""Judge for usb_hid_keyboard (catalogue brief item 4): a USB low-speed HID
boot keyboard on tile 0 of keyer-s1 (512 words).

Keyer is the device. The judge plays the USB host with a line model on the
pins (tools/protomodels_usb_host.py, extended here with control writes, HID
class requests and interrupt polling): bus reset, enumeration, the HID
requests a boot keyboard gets, then interrupt IN polls on endpoint 1 while
it puts key events into thread 0's inbox. The recording of D+ and D- is
decoded by sigrok's usb_signalling (low speed), usb_packet and usb_request
at the pinned commit; usb_request's transfers must equal what the host
asked and what TASK.md says the device answers, with no error annotation
from any layer. The host model itself checks what the decoder does not:
response time, end of packet width, bit rate and jitter, contention.

Facts: facts.md next to this file (KH.n), summarised in TASK.md.
"""

import collections
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402
import protomodels_usb_host as uh  # noqa: E402  (tools/, put on the path by proto_judge)

FW = "usb_hid_keyboard.s"
MAX_WORDS = 512                  # tile 0 of keyer-s1
DP, DM = 4, 5                    # serializer pair 2: uio4 = P = D+, uio5 = N = D-
PINS = {"dp": DP, "dm": DM}
PULLUPS = 0xFF & ~(1 << DP)      # idle J (D+ low, D- high) from cycle 0
BIT_RATE = uh.BIT_RATE           # 1.5 Mbit/s (KH.1)
ADDR = 0x2A                      # the address SET_ADDRESS gives
RESET_BITS = 150                 # judge's bus reset: SE0 for 100 us (KH.6; USB hosts use >= 10 ms)
RECOVERY_BITS = 300              # idle after a reset before the first packet: 200 us
SETADDR_BITS = 20                # idle after SET_ADDRESS's status stage before the next token
MAX_POLLS = 8                    # a queued event's report must come within this many IN polls
JITTER_NS = 95.0                 # TUDJ1, a low-speed function's source jitter (KH.14)
TIMING_KINDS = ("response early", "response late", "bit timing", "eop", "glitch", "contention",
                "unexpected activity")
STACK = ["usb_signalling:dp=dp:dm=dm:signalling=low-speed", "usb_packet:signalling=low-speed",
         "usb_request"]
FAULT_LINE = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)

# ------------------------------------------------------------------ descriptors (TASK.md)

DEVICE = bytes([0x12, 0x01, 0x00, 0x02, 0x00, 0x00, 0x00, 0x08, 0x09, 0x12, 0x01, 0x00,
                0x00, 0x01, 0x00, 0x00, 0x00, 0x01])
CONFIG = bytes([0x09, 0x02, 0x22, 0x00, 0x01, 0x01, 0x00, 0x80, 0x32,       # configuration
                0x09, 0x04, 0x00, 0x00, 0x01, 0x03, 0x01, 0x01, 0x00,       # interface: HID, boot, keyboard
                0x09, 0x21, 0x11, 0x01, 0x00, 0x01, 0x22, 0x3F, 0x00,       # HID 1.11, one report descriptor of 63
                0x07, 0x05, 0x81, 0x03, 0x08, 0x00, 0x0A])                  # EP1 IN, interrupt, 8 bytes, 10 ms
REPORT_DESC = bytes([0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7,
                     0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02, 0x95, 0x01,
                     0x75, 0x08, 0x81, 0x01, 0x95, 0x05, 0x75, 0x01, 0x05, 0x08, 0x19, 0x01,
                     0x29, 0x05, 0x91, 0x02, 0x95, 0x01, 0x75, 0x03, 0x91, 0x01, 0x95, 0x06,
                     0x75, 0x08, 0x15, 0x00, 0x25, 0x65, 0x05, 0x07, 0x19, 0x00, 0x29, 0x65,
                     0x81, 0x00, 0xC0])                                     # HID 1.11 E.6 (KH.21)
assert len(CONFIG) == 34 and len(REPORT_DESC) == 63


def setup(bm, req, value, index, length):
    return uh.setup_packet(bm, req, value, index, length)


GET_DEVICE = lambda n: setup(0x80, 6, 0x0100, 0, n)              # noqa: E731
GET_CONFIG = lambda n: setup(0x80, 6, 0x0200, 0, n)              # noqa: E731
GET_QUALIFIER = setup(0x80, 6, 0x0600, 0, 10)
SET_ADDRESS = setup(0x00, 5, ADDR, 0, 0)
SET_CONFIGURATION = setup(0x00, 9, 1, 0, 0)
SET_IDLE = setup(0x21, 0x0A, 0x0000, 0, 0)
GET_REPORT_DESC = setup(0x81, 6, 0x2200, 0, len(REPORT_DESC))
GET_PROTOCOL = setup(0xA1, 0x03, 0, 0, 1)
SET_PROTOCOL_BOOT = setup(0x21, 0x0B, 0, 0, 0)
SET_REPORT_OUT = setup(0x21, 0x09, 0x0200, 0, 1)
GET_REPORT_IN = setup(0xA1, 0x01, 0x0100, 0, 8)


def report_of(event):
    """The 8-byte boot report of an inbox event (modifiers, keycode)."""
    return [event[0], 0, event[1], 0, 0, 0, 0, 0]


# ------------------------------------------------------------------ scenarios

def ctl(addr, req, expect, out=None, **kw):
    """A control transfer. expect: ("ok", data the device returns) or ("stall",)."""
    d = dict(kind="control", addr=addr, setup=list(req), out=out, expect=expect)
    d.update(kw)
    return d


def events_of(rng, n):
    """Presses (a keycode, sometimes with modifiers) alternating with releases
    or modifier-only states; no event equals the one before."""
    out = []
    for i in range(n):
        if i % 2 == 0:
            out.append((rng.randrange(256) if rng.random() < 0.5 else 0, rng.randrange(0x04, 0x66)))
        else:
            out.append((rng.randrange(1, 256), 0) if rng.random() < 0.4 else (0, 0))
    return out


def enumeration(get_len=64):
    return [dict(kind="idle", bits=20), dict(kind="reset"),
            ctl(0, GET_DEVICE(get_len), ("ok", DEVICE[:get_len])),
            dict(kind="reset"),
            ctl(0, SET_ADDRESS, ("ok", b"")),
            ctl(ADDR, GET_DEVICE(18), ("ok", DEVICE)),
            ctl(ADDR, GET_CONFIG(9), ("ok", CONFIG[:9])),
            ctl(ADDR, GET_CONFIG(len(CONFIG)), ("ok", CONFIG)),
            ctl(ADDR, GET_QUALIFIER, ("stall",)),
            ctl(ADDR, SET_CONFIGURATION, ("ok", b""))]


def full_scenario(seed=7, n_events=6):
    """Enumeration, the HID requests, n_events key events with NAKed polls
    before each, an output report and GET_REPORT in between, then a reset
    and GET_DESCRIPTOR(device, 8) at address 0. Returns (steps, leds)."""
    rng = random.Random(seed)
    events = events_of(rng, n_events)
    leds = [rng.randrange(1, 32), rng.randrange(1, 32)]
    steps = enumeration(64) + [
        ctl(ADDR, SET_IDLE, ("ok", b"")),
        ctl(ADDR, GET_REPORT_DESC, ("ok", REPORT_DESC)),
        ctl(ADDR, GET_PROTOCOL, ("ok", b"\x01")),
        ctl(ADDR, SET_PROTOCOL_BOOT, ("ok", b"")),
        ctl(ADDR, GET_PROTOCOL, ("ok", b"\x00")),
        ctl(ADDR, SET_REPORT_OUT, ("ok", b""), out=[leds[0]]),
        ctl(ADDR, GET_REPORT_IN, ("ok", bytes(8)))]
    for i, ev in enumerate(events):
        steps.append(dict(kind="report", addr=ADDR, event=ev, push=True, toggle=i % 2,
                          naks_before=rng.randrange(1, 4)))
        if i == 1:
            steps.append(ctl(ADDR, SET_REPORT_OUT, ("ok", b""), out=[leds[1]]))
        if i == 2:
            steps.append(ctl(ADDR, GET_REPORT_IN, ("ok", bytes(report_of(ev)))))
    steps += [dict(kind="reset"), ctl(0, GET_DEVICE(8), ("ok", DEVICE[:8]))]
    return steps, leds


def errors_scenario():
    """Faults the host injects (no sigrok): an IN to the old address 0 after
    SET_ADDRESS, a SETUP whose DATA0 has a bad CRC-16, an IN token with a bad
    CRC-5, and a lost ACK after a report."""
    ev = [(0x02, 0x04), (0x00, 0x00), (0x00, 0x1D)]
    steps = [dict(kind="idle", bits=20), dict(kind="reset"),
             ctl(0, SET_ADDRESS, ("ok", b"")),
             dict(kind="silent", addr=0, ep=0),
             ctl(ADDR, GET_DEVICE(18), ("ok", DEVICE), corrupt_setup=1),
             ctl(ADDR, SET_CONFIGURATION, ("ok", b"")),
             ctl(ADDR, SET_IDLE, ("ok", b"")),
             dict(kind="report", addr=ADDR, event=ev[0], push=True, toggle=0, naks_before=1,
                  bad_crc5_first=True),
             dict(kind="report", addr=ADDR, event=ev[1], push=True, toggle=1, naks_before=1,
                  drop_ack=True),
             dict(kind="report", addr=ADDR, event=ev[2], push=True, toggle=0, naks_before=1)]
    return steps


RTL_EVENT = (0x02, 0x0B)         # left shift + h


def rtl_scenario():
    """Short enough for the RTL lockstep: reset, GET_DESCRIPTOR(device, 64)
    at address 0, SET_ADDRESS, SET_CONFIGURATION, SET_IDLE, one report of
    the event that was in the inbox before the run."""
    steps = [dict(kind="idle", bits=20), dict(kind="reset"),
             ctl(0, GET_DEVICE(64), ("ok", DEVICE)),
             ctl(0, SET_ADDRESS, ("ok", b"")),
             ctl(ADDR, SET_CONFIGURATION, ("ok", b"")),
             ctl(ADDR, SET_IDLE, ("ok", b"")),
             dict(kind="report", addr=ADDR, event=RTL_EVENT, push=False, toggle=0, naks_before=0)]
    return steps, list(RTL_EVENT)


# ------------------------------------------------------------------ the host

class HidHost(uh.UsbLsHost):
    """The repository's low-speed host model plus control writes, a step
    player and interrupt polling. Every step's outcome goes to `log`."""

    def __init__(self, clk_hz, seed=1):
        super().__init__(bit_cycles=clk_hz / BIT_RATE, dp=DP, dm=DM, jitter_ns=JITTER_NS, seed=seed)
        self.log = []
        self.finished = False
        self.aborted = None
        self.push = None

    def play(self, steps, push=None):
        self.push = push

        def script():
            for i, st in enumerate(steps):
                ok = yield from self._step(st)
                if not ok:
                    self.aborted = i
                    break
            self.finished = True
        self._queue(script())

    def _step(self, st):
        k = st["kind"]
        if k == "idle":
            yield from self._wait(st["bits"] * self.T)
            return True
        if k == "reset":
            yield from self._reset_script(RESET_BITS, RECOVERY_BITS)
            return True
        if k == "silent":
            t = yield from self._txn_in(st["addr"], st["ep"])
            self.log.append((st, t))
            return True
        if k == "control":
            c = uh.Control(st["addr"], st["setup"])
            c.corrupt_setups = st.get("corrupt_setup", 0)
            if st["setup"][0] & 0x80:
                yield from self._control(c, True)
            elif st.get("out"):
                yield from self._control_out(c, list(st["out"]))
            else:
                yield from self._control(c, False)
            self.log.append((st, c))
            if st["setup"][:2] == [0x00, 5] and c.ok:
                yield from self._wait(SETADDR_BITS * self.T)
            return c.status == st["expect"][0]
        if k == "report":
            rec = {"pre": [], "post": []}
            self.log.append((st, rec))
            for _ in range(st["naks_before"]):
                t = yield from self._txn_in(st["addr"], 1)
                rec["pre"].append(t)
            if st["push"] and self.push:
                self.push(list(st["event"]))
            dropped = False
            for i in range(MAX_POLLS + 3):
                bad5 = bool(st.get("bad_crc5_first")) and i == 0
                drop = bool(st.get("drop_ack")) and not dropped
                t = yield from self._txn_in(st["addr"], 1, bad_crc5=bad5, ack_fault="drop" if drop else None)
                rec["post"].append(t)
                if t.result in ("DATA0", "DATA1"):
                    if drop:
                        dropped = True
                        continue
                    return True
                if t.result in ("STALL", "bad") or (t.result == "timeout" and not bad5):
                    return False
            return False
        raise ValueError(k)

    def _control_out(self, ctl_, data, max_errors=3, max_naks=200):
        """Setup stage, OUT data stage (DATA1 first), status stage (IN, DATA1, empty)."""
        addr, setup_ = ctl_.addr, ctl_.setup
        for attempt in range(max_errors):
            t = yield from self._txn_setup(addr, setup_, corrupt_crc=attempt < ctl_.corrupt_setups)
            ctl_.txns.append(t)
            if t.result == "ACK":
                break
            if t.result in ("NAK", "STALL"):
                self._err("handshake", "SETUP answered with %s" % t.result)
        else:
            ctl_.status, ctl_.done = "fail", True
            return
        toggle, pos, errors, naks = 1, 0, 0, 0
        while pos < len(data):
            chunk = data[pos:pos + uh.LS_MAXPKT]
            t = yield from self._txn_out(addr, 0, toggle, chunk)
            ctl_.txns.append(t)
            if t.result == "ACK":
                pos += len(chunk)
                toggle ^= 1
                errors = 0
                continue
            if t.result == "NAK":
                naks += 1
                if naks > max_naks:
                    ctl_.status, ctl_.done = "fail", True
                    return
                continue
            if t.result == "STALL":
                ctl_.status, ctl_.done = "stall", True
                return
            errors += 1
            if errors >= max_errors:
                ctl_.status, ctl_.done = "fail", True
                return
        errors = naks = 0
        while True:
            t = yield from self._txn_in(addr, 0, expect=1)
            ctl_.txns.append(t)
            if t.result in ("DATA0", "DATA1", "dup") and t.data:
                self._err("control", "status stage with %d data bytes" % len(t.data))
            if t.result == "DATA1":
                ctl_.status = "ok"
                break
            if t.result in ("DATA0", "dup"):
                self._err("toggle", "status stage answered with DATA0")
                ctl_.status = "fail"
                break
            if t.result == "STALL":
                ctl_.status = "stall"
                break
            if t.result == "NAK":
                naks += 1
                if naks > max_naks:
                    ctl_.status = "fail"
                    break
                continue
            errors += 1
            if errors >= max_errors:
                ctl_.status = "fail"
                break
        ctl_.done = True


def host_model(host):
    """The host as a Rig line model (rig.m, rig.cycle, rig.set_ext only).
    Before the firmware runs (rig.cycle 0; on the RTL the whole SPI load)
    the bus is held at J and the host's clock does not start."""
    def model(rig):
        if rig.cycle == 0:
            rig.set_ext(DP, 0)
            rig.set_ext(DM, 1)
            return
        host.on_cycle(rig.m)
    return model


# ------------------------------------------------------------------ verdicts

def hexs(bs):
    return "".join(" %02X" % b for b in bs)


def sigrok_expected(steps, upto=None):
    """usb_request's annotation texts for the steps, in order."""
    out = []
    for st in steps[:upto]:
        if st["kind"] == "control":
            s = st["setup"]
            d = "in" if s[0] & 0x80 else "out"
            if st["expect"][0] == "stall":
                out.append("SETUP %s: [%s ][ ] : STALL" % (d, hexs(s)))
            elif d == "in":
                out.append("SETUP in: [%s ][%s ] : ACK" % (hexs(s), hexs(st["expect"][1])))
            else:
                out.append("SETUP out: [%s ][%s ] : ACK" % (hexs(s), hexs(st.get("out") or [])))
        elif st["kind"] == "report":
            out.append("BULK in: [%s ] : ACK" % hexs(report_of(st["event"])))
    return out


def host_problems(host, steps):
    """What the host received, against TASK.md: one line per difference."""
    p = []
    if not host.finished:
        p.append("the host's script did not finish (stopped at step %d of %d)" % (len(host.log), len(steps)))
    if host.aborted is not None:
        p.append("the host gave up at step %d: %s" % (host.aborted, _step_name(steps[host.aborted])))
    for st, r in host.log:
        name = _step_name(st)
        if st["kind"] == "silent":
            if r.result != "timeout":
                p.append("%s: answered %s, expected no answer" % (name, r.result))
        elif st["kind"] == "control":
            if r.status != st["expect"][0]:
                p.append("%s: %s, expected %s" % (name, r.status, st["expect"][0]))
            elif st["expect"][0] == "ok" and st["setup"][0] & 0x80 and bytes(r.data) != st["expect"][1]:
                p.append("%s: returned%s, expected%s" % (name, hexs(r.data), hexs(st["expect"][1])))
            if st.get("corrupt_setup") and r.txns and r.txns[0].result != "timeout":
                p.append("%s: a SETUP with a bad CRC-16 was answered (%s)" % (name, r.txns[0].result))
        else:
            want = "DATA%d" % st["toggle"]
            rep = report_of(st["event"])
            for t in r["pre"]:
                if t.result != "NAK":
                    p.append("%s: poll before the event answered %s, expected NAK" % (name, t.result))
            post = list(r["post"])
            if st.get("bad_crc5_first") and post:
                if post[0].result != "timeout":
                    p.append("%s: an IN with a bad CRC-5 was answered (%s)" % (name, post[0].result))
                post = post[1:]
            datas = [i for i, t in enumerate(post) if t.result in ("DATA0", "DATA1")]
            if not datas:
                p.append("%s: no report (%s)" % (name, " ".join(t.result for t in post)))
                continue
            i = datas[0]
            if i >= MAX_POLLS:
                p.append("%s: report at poll %d, allowed %d" % (name, i + 1, MAX_POLLS))
            if any(t.result != "NAK" for t in post[:i]):
                p.append("%s: before the report: %s" % (name, " ".join(t.result for t in post[:i])))
            for j in datas[:2 if st.get("drop_ack") else 1]:
                t = post[j]
                if t.result != want or list(t.data) != rep:
                    p.append("%s: %s%s, expected %s%s" % (name, t.result, hexs(t.data), want, hexs(rep)))
            if st.get("drop_ack") and (len(datas) < 2 or datas[1] != i + 1):
                p.append("%s: after the lost ACK the next poll answered %s, expected the same report again"
                         % (name, post[i + 1].result if i + 1 < len(post) else "nothing"))
    p += ["host: %s at %d: %s" % e for e in host.errors if e[0] not in TIMING_KINDS]
    return p


def timing_problems(host):
    return ["%s at cycle %d: %s" % e for e in host.errors if e[0] in TIMING_KINDS]


def _step_name(st):
    if st["kind"] == "control":
        return "control [%s ] at address %d" % (hexs(st["setup"]), st["addr"])
    if st["kind"] == "report":
        return "report of event %02X %02X" % tuple(st["event"])
    if st["kind"] == "silent":
        return "IN to address %d endpoint %d" % (st["addr"], st["ep"])
    return st["kind"]


def decoded(vcd):
    """(usb_request transfer texts, problem annotations of any layer)."""
    anns = pj.decode(vcd, STACK)
    reqs = [a.text for a in anns if a.pd.startswith("usb_request") and a.text.split(":")[0] in
            ("SETUP in", "SETUP out", "BULK in", "BULK out")]
    problems = [a for a in anns if re.search(r"ERR|rror|Invalid|UNKNOWN", a.text)]
    return reqs, problems


def check_decode(rig, path, steps):
    got, problems = decoded(rig.vcd(path, PINS))
    want = sigrok_expected(steps)
    assert not problems, "sigrok error annotations: %s" % [(round(a.start), a.text) for a in problems[:8]]
    assert got == want, _diff(want, got)


def _diff(want, got):
    for i, (w, g) in enumerate(zip(want, got)):
        if w != g:
            return "sigrok's transfer %d:\n  read     %s\n  expected %s" % (i, g, w)
    return "sigrok read %d transfers, expected %d; the first missing or extra: %s" % (
        len(got), len(want), (want[len(got)] if len(want) > len(got) else got[len(want)]))


# ------------------------------------------------------------------ runs

def fw_file():
    p = pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist (set KEYER_FW_DIR to the hand-in directory)" % p, pytrace=False)
    return p


def scenario_cycles(steps, clk_hz):
    """A generous bound on the cycles the steps take (bit times, converted)."""
    bits = 0
    for st in steps:
        if st["kind"] == "idle":
            bits += st["bits"]
        elif st["kind"] == "reset":
            bits += RESET_BITS + RECOVERY_BITS + 10
        elif st["kind"] == "silent":
            bits += 80
        elif st["kind"] == "control":
            n = st["setup"][6] | st["setup"][7] << 8
            bits += 400 + 200 * ((n + 7) // 8) + SETADDR_BITS
        else:
            bits += 120 * (st["naks_before"] + MAX_POLLS + 3)
    bits += 1500 * (bits // 1500 + 1) // 100       # keep-alives
    return int(bits * clk_hz / BIT_RATE)


_RUNS = {}


def run_fw(clk_hz, scenario="full", path=None):
    """Run the firmware against the host; cached per (clock, scenario, file)."""
    path = path or fw_file()
    key = (clk_hz, scenario, path)
    if key in _RUNS:
        return _RUNS[key]
    if scenario == "full":
        steps, leds = full_scenario()
    else:
        steps, leds = errors_scenario(), []
    rig = pj.Rig(path, clk_hz, pullups=PULLUPS, max_words=MAX_WORDS)
    host = HidHost(clk_hz)
    rig.add(host_model(host))
    host.play(steps, push=rig.send)
    rig.run(until=lambda r: host.finished, limit=scenario_cycles(steps, clk_hz))
    rig.run(cycles=int(20 * clk_hz / BIT_RATE))
    _RUNS[key] = (rig, host, steps, leds)
    return _RUNS[key]


# ------------------------------------------------------------------ the judge's own device

SE0, J, K = uh.SE0, uh.J, uh.K


def decode_runs(runs, T):
    """Bytes after SYNC of a packet given as [(state, cycles)] up to its EOP
    (excluded), or None if it is not a clean packet."""
    cells = []
    for s, n in runs:
        if s not in (J, K):
            return None
        cells += [s] * max(1, int(round(n / T)))
    bits, prev = [], J
    for s in cells:
        bits.append(1 if s == prev else 0)
        prev = s
    if bits[:8] != [0] * 7 + [1]:
        return None
    out, ones = [], 0
    for b in bits:
        if ones == 6:
            if b:
                return None
            ones = 0
            continue
        out.append(b)
        ones = ones + 1 if b else 0
    data = out[8:]
    if not data or len(data) % 8:
        return None
    by = [sum(data[i + k] << k for k in range(8)) for i in range(0, len(data), 8)]
    if (by[0] & 0xF) ^ (by[0] >> 4) != 0xF:
        return None
    return by


class DevModel:
    """What usb_hid_keyboard.s is asked to do, as a Python line model: the
    self-checks run it in place of the firmware (no keyersim)."""

    def __init__(self, clk_hz, resp_bits=4.0, period=None):
        self.T = clk_hz / BIT_RATE
        self.P = period or int(round(self.T))
        self.wait = max(0, int(round(resp_bits * self.T)) - 1)
        self.inbox = collections.deque()
        self.outbox = []
        self._reset()
        self._gen = self._main()
        next(self._gen)

    def _reset(self):
        self.addr, self.new_addr, self.configured, self.protocol = 0, None, False, 1
        self.t1, self.report, self.pending = 0, [0] * 8, None
        self.ep0 = self.token = self.awaiting = None

    def step(self, state):
        return self._gen.send(state)

    def _main(self):
        prev, se0 = J, 0
        s = yield None
        while True:
            se0 = se0 + 1 if s == SE0 else 0
            if se0 == int(3.75 * self.T) + 1:            # SE0 over 2.5 us: a reset (KH.6)
                self._reset()
            if prev == J and s == K:
                runs, cur, n = [], K, 1
                while True:
                    s = yield None
                    if s == cur:
                        n += 1
                        continue
                    runs.append((cur, n))
                    if cur == SE0 and s == J:
                        break
                    cur, n = s, 1
                    if len(runs) > 400:
                        break
                by = decode_runs(runs[:-1], self.T) if runs and runs[-1][0] == SE0 else None
                resp = self._handle(by) if by else None
                if resp:
                    for _ in range(self.wait):
                        yield None
                    for sym in uh.encode(resp):
                        for _ in range(self.P):
                            yield sym
                prev = J
                s = yield None
                continue
            prev = s
            s = yield None

    def _handle(self, by):
        name = uh.PID_NAME.get(by[0])
        if name in ("SETUP", "IN", "OUT"):
            self.awaiting = None
            if len(by) != 3:
                return None
            f = by[1] | by[2] << 8
            if uh.crc5([(f >> i) & 1 for i in range(11)]) != f >> 11:
                self.token = None
                return None
            addr, ep = f & 0x7F, (f >> 7) & 0xF
            self.token = (name, ep) if addr == self.addr else None
            if self.token and name == "IN":
                return self._in(ep)
            return None
        if name in ("DATA0", "DATA1"):
            tok, self.token = self.token, None
            if tok is None or len(by) < 3 or uh.crc16(by[1:-2]) != (by[-2] | by[-1] << 8):
                return None
            pay = by[1:-2]
            if tok == ("SETUP", 0) and name == "DATA0" and len(pay) == 8:
                self._setup(pay)
                return [uh.PID["ACK"]]
            if tok == ("OUT", 0):
                return self._out0(pay)
            return None
        if name == "ACK" and self.awaiting:
            self.awaiting()
            self.awaiting = None
        return None

    def _setup(self, p):
        bm, req, wv, wl = p[0], p[1], p[2] | p[3] << 8, p[6] | p[7] << 8
        c = dict(phase="status_in", data=None, pos=0, toggle=1, wlen=wl, stall=False)
        if (bm, req) == (0x80, 6) and wv >> 8 in (1, 2):
            c["data"] = (DEVICE if wv >> 8 == 1 else CONFIG)[:wl]
        elif (bm, req) == (0x81, 6) and wv >> 8 == 0x22:
            c["data"] = REPORT_DESC[:wl]
        elif (bm, req) == (0x00, 5):
            self.new_addr = wv & 0x7F
        elif (bm, req) == (0x00, 9):
            self.configured, self.t1 = (wv & 0xFF) == 1, 0
        elif (bm, req) == (0x21, 0x0A):
            pass
        elif (bm, req) == (0xA1, 0x03):
            c["data"] = bytes([self.protocol])[:wl]
        elif (bm, req) == (0x21, 0x0B):
            self.protocol = wv & 1
        elif (bm, req) == (0x21, 0x09) and wv >> 8 == 2:
            c["phase"], c["buf"] = "out", []
        elif (bm, req) == (0xA1, 0x01) and wv >> 8 == 1:
            c["data"] = bytes(self.report)[:wl]
        else:
            c["stall"] = True
        if c["data"] is not None:
            c["phase"] = "in"
        self.ep0 = c

    def _in(self, ep):
        if ep == 1:
            if not self.configured:
                return [uh.PID["STALL"]]
            if self.pending is None and len(self.inbox) >= 2:
                m, k = self.inbox.popleft(), self.inbox.popleft()
                self.pending = report_of((m, k))
            if self.pending is None:
                return [uh.PID["NAK"]]
            rep = self.pending

            def ack():
                self.report, self.pending, self.t1 = rep, None, self.t1 ^ 1
            self.awaiting = ack
            return uh.data_bytes(self.t1, rep)
        c = self.ep0
        if ep != 0 or c is None:
            return [uh.PID["STALL"]]
        if c["stall"]:
            return [uh.PID["STALL"]]
        if c["phase"] == "in":
            chunk = list(c["data"][c["pos"]:c["pos"] + 8])

            def ack():
                c["pos"] += len(chunk)
                c["toggle"] ^= 1
                if len(chunk) < 8 or c["pos"] >= c["wlen"]:
                    c["phase"] = "status_out"
            self.awaiting = ack
            return uh.data_bytes(c["toggle"], chunk)
        if c["phase"] == "status_in":
            def ack():
                if self.new_addr is not None:
                    self.addr, self.new_addr = self.new_addr, None
                self.ep0 = None
            self.awaiting = ack
            return uh.data_bytes(1, [])
        return [uh.PID["NAK"]]

    def _out0(self, pay):
        c = self.ep0
        if c is None:
            return [uh.PID["STALL"]]
        if c["phase"] == "status_out":
            self.ep0 = None
            return [uh.PID["ACK"]]
        if c["phase"] == "out":
            c["buf"] += pay
            if len(c["buf"]) >= c["wlen"]:
                self.outbox.append(c["buf"][0])
                c["phase"] = "status_in"
            return [uh.PID["ACK"]]
        return [uh.PID["STALL"]]


class _Bus:
    """The pads of a model run: the host's levels (ext_uio) under the device's drive."""

    def __init__(self):
        self.cycle = 0
        self.ext_uio = PULLUPS
        self.drive = None

    def pad(self):
        v = self.ext_uio & 0xFF
        if self.drive is not None:
            dp, dm = uh._LEVELS[self.drive]
            v = (v & ~((1 << DP) | (1 << DM))) | dp << DP | dm << DM
        return v


class ModelRig:
    """A Rig-shaped recording of the judge's host against DevModel."""

    edges = pj.Rig.edges
    vcd = pj.Rig.vcd
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles
    level = pj.Rig.level

    def __init__(self, clk_hz, dev):
        self.clk_hz = clk_hz
        self.m = _Bus()
        self.dev = dev
        self.models = []
        self.trace = [(0, self.m.pad())]

    @property
    def cycle(self):
        return self.m.cycle

    def send(self, data, tid=0):
        self.dev.inbox.extend(int(b) & 0xFF for b in data)

    def set_ext(self, pin, v):
        self.m.ext_uio = (self.m.ext_uio & ~(1 << pin)) | ((1 if v else 0) << pin)

    def add(self, model):
        self.models.append(model)

    def run(self, cycles=None, until=None, limit=None):
        end = self.m.cycle + int(limit if until else cycles)
        while self.m.cycle < end and not (until and until(self)):
            p = self.m.pad()
            s = {0b00: SE0, 0b01: J, 0b10: K, 0b11: uh.SE1}[((p >> DP) & 1) << 1 | ((p >> DM) & 1)]
            self.m.drive = self.dev.step(s)
            for mod in self.models:
                mod(self)
            self.m.cycle += 1
            p = self.m.pad()
            if p != self.trace[-1][1]:
                self.trace.append((self.m.cycle, p))


def run_model(clk_hz, steps, inbox=(), **dev_kw):
    dev = DevModel(clk_hz, **dev_kw)
    dev.inbox.extend(inbox)
    rig = ModelRig(clk_hz, dev)
    host = HidHost(clk_hz)
    rig.add(host_model(host))
    host.play(steps, push=rig.send)
    rig.run(until=lambda r: host.finished, limit=scenario_cycles(steps, clk_hz))
    rig.run(cycles=int(20 * clk_hz / BIT_RATE))
    return rig, host


def first_data_packet(host):
    p = next((p for p in host.packets if p.name in ("DATA0", "DATA1") and p.payload), None)
    assert p is not None, "the device sent no DATA packet with a payload: nothing to break"
    return p


def broken_edges(rig, host):
    """D+ and D- swapped (J <-> K) for one bit time in the first data byte of
    the first device DATA packet with a payload."""
    p = first_data_packet(host)
    c0 = int(p.start + 20 * host.T)
    c1 = int(c0 + host.T)
    return {n: pj.invert(rig.edges(pin), c0, c1) for n, pin in PINS.items()}


# ------------------------------------------------------------------ tests

@pytest.mark.parametrize("clk_hz", [None] + list(pj.CLOCKS))
def test_usb_hid_keyboard_fits(clk_hz):
    """512 words; keyerasm --check-timing passes with no -D and at 60 and
    50 MHz, and prints no LATE, UNBOUNDED or LIMIT line, waived or not."""
    p = fw_file()
    _, _, words = pj.assemble(p, clk_hz or pj.CLOCKS[0], max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), p, "--check-timing"]
    if clk_hz:
        cmd += ["-D", "CLK_HZ=%d" % clk_hz]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    out = (r.stdout + r.stderr).strip()
    jmpr = [ln.split(":")[0].replace("JMPR", "", 1).strip()
            for ln in out.splitlines() if ln.startswith("  JMPR  ")]
    if r.returncode == 1 and jmpr == ["line 372 (jmpr r5)"]:
        # BUGS 162 and 167: the stricter checker (D-103) cannot bound the
        # descriptor pointer; the firmware session adds a `; timing:` reason.
        # Kept in step with PENDING in tools/test_keytiming.py.
        assert "LATE  " not in out and "UNBOUNDED" not in out and "LIMIT" not in out, out
        pytest.xfail("BUGS 167: JMPR line 372 not bounded (the firmware session)")
    assert r.returncode == 0, out
    assert not FAULT_LINE.search(out), out


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_hid_keyboard_decodes(clk_hz, tmp_path):
    """sigrok reads every control transfer and every report of the full
    scenario, with nothing else and no error annotation; the host received
    the same; the outbox holds the two LED bytes."""
    rig, host, steps, leds = run_fw(clk_hz)
    problems = host_problems(host, steps)
    assert not problems, "\n".join(problems[:12])
    assert rig.out[0] == leds, "outbox %s, expected the SET_REPORT bytes %s" % (rig.out[0], leds)
    check_decode(rig, tmp_path / "usb.vcd", steps)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_hid_keyboard_timing(clk_hz):
    """On every packet the device sends (measured by the host on the pads,
    in cycles): response 2 to 6.5 bit times after the host's EOP, bit rate
    within 1.5 %, every transition within 95 ns of the packet's grid, EOP
    SE0 of 1.25 to 1.50 us then J, no glitch; the device drives nothing
    while the host drives or the bus is idle."""
    rig, host, steps, _ = run_fw(clk_hz)
    assert host.delays, "the device never answered"
    p = timing_problems(host)
    assert not p, "\n".join(p[:12])
    assert min(host.delays) >= uh.RESP_MIN and max(host.delays) <= uh.RESP_MAX


def test_usb_hid_keyboard_errors():
    """An IN to address 0 after SET_ADDRESS gets no answer; a SETUP whose
    DATA0 has a bad CRC-16 gets no handshake (the host
    repeats it); an IN with a bad CRC-5 gets no answer; after a lost ACK the
    next IN gets the same report with the same DATA PID."""
    rig, host, steps, _ = run_fw(pj.CLOCKS[0], "errors")
    p = host_problems(host, steps) + timing_problems(host)
    assert not p, "\n".join(p[:12])


@pj.need_sigrok()
def test_usb_hid_keyboard_broken(tmp_path):
    rig, host, steps, _ = run_fw(pj.CLOCKS[0])
    vcd = rig.vcd(tmp_path / "b.vcd", PINS, edges=broken_edges(rig, host))
    got, problems = decoded(vcd)
    assert got != sigrok_expected(steps) or problems


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_hid_keyboard_selfcheck_model(clk_hz, tmp_path):
    """The judge's own device passes every check of the full, error and RTL
    scenarios; a broken copy of its recording and a device that answers 8
    bit times late fail."""
    steps, leds = full_scenario()
    rig, host = run_model(clk_hz, steps)
    assert not host_problems(host, steps), host_problems(host, steps)[:8]
    assert not timing_problems(host), timing_problems(host)[:8]
    assert rig.dev.outbox == leds
    check_decode(rig, tmp_path / "m.vcd", steps)
    got, problems = decoded(rig.vcd(tmp_path / "mb.vcd", PINS, edges=broken_edges(rig, host)))
    assert got != sigrok_expected(steps) or problems
    es = errors_scenario()
    _, h2 = run_model(clk_hz, es)
    assert not host_problems(h2, es) and not timing_problems(h2), host_problems(h2, es)[:8]
    _, h3 = run_model(clk_hz, enumeration(64)[:5], resp_bits=8.0)
    assert any(e[0] == "response late" for e in h3.errors)
    case = rtl_case(clk_hz)
    rig4 = ModelRig(case["clk_hz"], DevModel(case["clk_hz"]))
    rig4.m.ext_uio = 0xFF                    # as a Rig with its default pull-ups: SE1 at cycle 0
    rig4.trace = [(0, rig4.m.pad())]
    rig4.dev.inbox.extend(case["inbox"])
    for f in case["models"]:
        rig4.add(f)
    rig4.run(cycles=case["cycles"])
    case["check"](rig4)


@pj.need_sigrok()
def test_usb_hid_keyboard_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, host, steps, _ = run_fw(pj.CLOCKS[0], path=str(null))
    assert host_problems(host, steps)
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != sigrok_expected(steps)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py). Part of the enumeration
    only (the whole one is about 450,000 cycles at 60 MHz): GET_DESCRIPTOR
    (device, 64) at address 0, SET_ADDRESS, SET_CONFIGURATION, SET_IDLE and
    one report of the event in the inbox. The AD3 bench cannot record it
    (1 MS/s for a 1.5 Mbit/s line) and refuses a case with a model."""
    steps, inbox = rtl_scenario()
    host = HidHost(clk_hz)
    host.play(steps)
    want = sigrok_expected(steps)

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, [(round(a.start), a.text) for a in problems[:8]]
        assert got == want, _diff(want, got)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, max_words=MAX_WORDS, inbox=inbox,
                cycles=int(3000 * clk_hz / BIT_RATE), models=[host_model(host)], pins=dict(PINS),
                check=check)


@pj.need_sigrok()
def test_usb_hid_keyboard_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
