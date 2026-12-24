# SPDX-License-Identifier: Apache-2.0
"""Judge for eth_10bt_arp_ping.s: an ARP and ping responder on 10BASE-T.

This is a simulation, not a real cable. The judge drives Keyer's receive
comparator input (ui3) in the golden model (tools/keyersim.py) with frames
built by scapy and put on the line by the 10BASE-T judge's wire code
(tools/peers_eth.py: encode, sample, decode), and decodes Keyer's transmit
pair (uio0 TX+, uio1 TX-) with the same wire code. scapy judges every
reply: dissection, reply.answers(request), its own recomputation of the IP
and ICMP checksums, and the field rules of the task sheet (TASK.md; facts
PR.n in facts.md). The firmware's writer never sees this file.

The firmware comes from KEYER_FW_DIR when it is set, otherwise fw/
(proto_judge.fw_path). The library part (the exchange, the schedule, the
line model, the checks) is shared with test/test_peers_net.py, which runs
the same exchange on the RTL through the pads.

Runs (all at 60 MHz, the line sampled at 16.667 ns):
  * the exchange at +100 ppm and at -100 ppm, each with uniform jitter of
    4 ns (PE.9, PE.10; the receiver's measured tolerance is below the
    standard's 13.5 ns, so 4 ns is what TASK.md's "one cycle" promise
    allows);
  * the exchange at 0 ppm and 0 jitter, followed by 60 ms of idle line
    (link pulses);
  * an idle run from RUN (the first link pulse);
  * reported, not judged: the exchange at 8 ns of jitter.
Self-checks with no firmware: scapy's own replies through the wire code
pass; a firmware that halts at once fails; planted faults are caught.
"""

import json
import math
import os
import random
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
for _d in (os.path.join(HERE, ".."), os.environ.get("KEYER_TOOLS", "")):
    if _d and os.path.exists(os.path.join(_d, "proto_judge.py")):
        sys.path.insert(0, os.path.abspath(_d))
        break
else:
    import importlib.util
    if importlib.util.find_spec("proto_judge") is None:
        raise ImportError("proto_judge.py not found: run from tools/judges/ or set KEYER_TOOLS to the repo's tools/")

import pytest  # noqa: E402

import peers_eth as pe  # noqa: E402
import proto_judge as pj  # noqa: E402

FW = "eth_10bt_arp_ping.s"
CLK_HZ = 60_000_000
CLK_NS = 16.667                     # the testbench clock (KEYER_CLK_PS = 16667)
MAX_WORDS = 512

KEYER_MAC, KEYER_IP = "02:4b:45:59:45:52", "10.42.0.2"
P1 = ("02:00:00:00:00:01", "10.42.0.1")
P2 = ("02:00:00:00:00:07", "10.42.0.7")
BCAST = "ff:ff:ff:ff:ff:ff"

ARP_OK, PING_OK, IGNORED, TOO_LONG, BAD_FCS = 1, 2, 3, 4, 5
ANSWERED = (ARP_OK, PING_OK)

GAP_NS = 9600.0                     # PR.W5 (PE.11)
DEADLINE_NS = 50_000.0              # TASK.md: reply start at most 50 us after the request
OUTBOX_NS = 200_000.0               # TASK.md: outbox byte within 200 us of the frame end
FIRST_NS = 200_000.0                # first frame at least 200 us after RUN
WINDOW_NS = 125_000.0               # after a group: deadline + the longest reply (64 B) + gap, with room
PULSE_MIN_CYC, PULSE_MAX_CYC = 4, 9     # TASK.md: 6 cycles, 4 to 9 accepted
PULSE_GAP_MIN_NS, PULSE_GAP_MAX_NS = 8e6, 24e6     # PR.W6 (PE.19): 16 +- 8 ms
IDLE_MS = 60.0
JITTER_NS = 4.0
PPM = pe.PPM_LIMIT
OUT = os.environ.get("KEYER_NET_JUDGE_OUT") or os.path.join(tempfile.gettempdir(), "keyer_net_judge")

HAVE_SCAPY = pe.need_scapy() is not None
if HAVE_SCAPY:
    from scapy.config import conf
    from scapy.layers.inet import ICMP, IP, UDP, IPOption_EOL, IPOption_NOP
    from scapy.layers.inet6 import ICMPv6ND_NS, IPv6
    from scapy.layers.l2 import ARP, Dot1Q, Ether
    from scapy.packet import Raw
    conf.checkIPaddr = True


# ---------------------------------------------------------------- frames (scapy)

def pad60(b, fill=0):
    """Pad a frame (no FCS) to 60 bytes, as a NIC does (PR.10)."""
    b = bytes(b)
    return b + bytes([fill]) * (60 - len(b)) if len(b) < 60 else b


def arp_req(peer, tpa=KEYER_IP, dst=BCAST, tha="00:00:00:00:00:00", op=1, fill=0):
    mac, ip = peer
    return pad60(Ether(dst=dst, src=mac, type=0x0806) /
                 ARP(hwtype=1, ptype=0x0800, hwlen=6, plen=4, op=op, hwsrc=mac, psrc=ip, hwdst=tha, pdst=tpa),
                 fill)


def ping(peer, data, ident, seq, dst_mac=KEYER_MAC, dst_ip=KEYER_IP, ttl=64, ipid=1, tos=0, flags=0, frag=0,
         options=None, itype=8, code=0, bad_ip_sum=False, fill=0, src_mac=None):
    mac, ip = peer
    iph = IP(src=ip, dst=dst_ip, ttl=ttl, id=ipid, tos=tos, flags=flags, frag=frag, proto=1)
    if options:
        iph.options = options
    pkt = Ether(dst=dst_mac, src=src_mac or mac, type=0x0800) / iph / ICMP(type=itype, code=code, id=ident, seq=seq) \
        / Raw(load=bytes(data))
    b = bytearray(bytes(pkt))
    if bad_ip_sum:
        b[24] ^= 0x01               # the header checksum's high byte, one bit
    return pad60(b, fill)


def ping_corner(peer, ident, seq):
    """A ping with 8 data bytes whose ICMP checksum is 0xF7FF, so the reply's
    (type 0) is the ones' complement zero case of RFC 1624 (PR.28)."""
    def osum(words):
        s = 0
        for w in words:
            s += w
            s = (s & 0xFFFF) + (s >> 16)
        return s
    head = [0x0800, ident, seq, 0x1122, 0x3344, 0x5566]
    s0 = osum(head)
    w = osum([0x0800, (~s0) & 0xFFFF])            # 0x0800 -' s0
    data = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, w >> 8, w & 0xFF])
    b = ping(peer, data, ident, seq)
    assert Ether(b)[ICMP].chksum == 0xF7FF, hex(Ether(b)[ICMP].chksum)
    return b


def data_bytes(n, seed):
    rnd = random.Random(seed)
    return bytes(rnd.randrange(256) for _ in range(n))


def exchange(seed=0):
    """The exchange: a list of groups; each group a list of frames sent back
    to back at the minimum gap: (name, frame without FCS, FCS good, expected
    outbox code)."""
    r = random.Random(seed)
    x = r.randrange(1, 0x8000)
    g = []

    def one(name, frame, code, fcs_good=True):
        g.append([(name, frame, fcs_good, code)])

    # answered
    one("arp_bcast_p1", arp_req(P1), ARP_OK)
    one("ping0_p1", ping(P1, b"", 0x1234 ^ x, 1), PING_OK)
    one("arp_ucast_p2", arp_req(P2, dst=KEYER_MAC, tha=KEYER_MAC, fill=0x5A), ARP_OK)
    one("ping8_p2", ping(P2, data_bytes(8, seed + 1), 0xBEEF ^ x, 0x0102, ttl=128, ipid=0x5A5A, fill=0xA5), PING_OK)
    one("ping1_p1", ping(P1, b"\x42", 0x0001, 2 + x, flags=2), PING_OK)
    one("ping7_p2", ping(P2, data_bytes(7, seed + 2), 0xFFFF, 0xFFFF, tos=0x10, ttl=1, fill=0xFF), PING_OK)
    one("ping8_csum_corner", ping_corner(P1, 0x0000, 0x0000), PING_OK)
    # too long (otherwise answerable)
    one("ping9_p1", ping(P1, data_bytes(9, seed + 3), 0x2222, 3), TOO_LONG)
    one("ping56_p2", ping(P2, data_bytes(56, seed + 4), 0x3333, 4), TOO_LONG)
    # ignored
    one("arp_other_ip", arp_req(P1, tpa="10.42.0.9"), IGNORED)
    one("arp_reply_to_keyer", arp_req(P1, dst=KEYER_MAC, tha=KEYER_MAC, op=2, tpa=KEYER_IP), IGNORED)
    one("ipv6_ns", pad60(Ether(dst="33:33:ff:00:00:02", src=P1[0]) / IPv6(src="fe80::1", dst="ff02::1:ff00:2")
                         / ICMPv6ND_NS(tgt="fe80::2")), IGNORED)
    one("ping_other_mac", ping(P1, b"abc", 5, 5, dst_mac="02:00:00:00:00:99"), IGNORED)
    one("ping_bcast_mac", ping(P1, b"", 6, 6, dst_mac=BCAST, dst_ip="10.42.0.255"), IGNORED)
    one("ping_multicast_mac", ping(P1, b"", 6, 7, dst_mac="01:00:5e:00:00:01", dst_ip="224.0.0.1"), IGNORED)
    one("ping_bad_ip_sum", ping(P1, b"xy", 7, 7, bad_ip_sum=True), IGNORED)
    one("ping_other_ip", ping(P1, b"", 8, 8, dst_ip="10.42.0.3"), IGNORED)
    one("udp", pad60(Ether(dst=KEYER_MAC, src=P1[0]) / IP(src=P1[1], dst=KEYER_IP) / UDP(sport=1234, dport=7)
                     / Raw(b"hello")), IGNORED)
    one("icmp_echo_reply", ping(P1, b"", 9, 9, itype=0), IGNORED)
    one("icmp_timestamp", ping(P1, bytes(12), 10, 10, itype=13), IGNORED)
    one("icmp_code1", ping(P1, b"", 11, 11, code=1), IGNORED)
    one("ip_options", ping(P1, b"", 12, 12, options=[IPOption_NOP(), IPOption_NOP(), IPOption_NOP(),
                                                       IPOption_EOL()]), IGNORED)
    one("ip_more_fragments", ping(P1, b"", 13, 13, flags=1), IGNORED)
    one("ip_fragment_offset", ping(P1, b"", 14, 14, frag=8), IGNORED)
    one("ethertype_88b5", pe.scapy_frame(bytes(46), dst=BCAST, src=P1[0]), IGNORED)
    one("vlan_ping", pad60(Ether(dst=KEYER_MAC, src=P1[0]) / Dot1Q(vlan=5) / IP(src=P1[1], dst=KEYER_IP)
                           / ICMP(id=15, seq=15)), IGNORED)
    # bad FCS
    one("arp_bad_fcs", arp_req(P1), BAD_FCS, fcs_good=False)
    one("ping_bad_fcs", ping(P2, data_bytes(8, seed + 5), 16, 16), BAD_FCS, fcs_good=False)
    # pairs at the minimum gap
    g.append([("pair_ignored", ping(P1, b"", 17, 17, dst_mac="02:00:00:00:00:98"), True, IGNORED),
              ("pair_arp_after_gap", arp_req(P2), True, ARP_OK)])
    g.append([("pair_bad_fcs", ping(P1, b"", 18, 18), False, BAD_FCS),
              ("pair_ping_after_gap", ping(P1, data_bytes(8, seed + 6), 0x4444, 19), True, PING_OK)])
    return g


def subset(groups, names):
    """The groups whose first frame's name is in `names`, in exchange order."""
    return [gr for gr in groups if gr[0][0] in names]


def wire_bytes(frame, fcs_good):
    """The frame with its FCS; a bad one has one payload bit flipped after
    the FCS was computed."""
    b = bytearray(pe.with_fcs(frame))
    if not fcs_good:
        b[20] ^= 0x08
    return bytes(b)


# ---------------------------------------------------------------- schedule and line model

def ns_to_cycle_ceil(ns):
    return int(math.ceil(ns / CLK_NS - 1e-9))


def schedule(groups, ppm=0.0, jitter_ns=0.0, seed=1, first_ns=FIRST_NS, window_ns=WINDOW_NS, beyond=False):
    """Every frame's place on the line, in cycles counted from the base (RUN):
    a list of dicts (name, code, frame, wire, fcs_good, group, start, levels,
    phase_ns, last_end_ns: the end of the last FCS bit cell)."""
    rnd = random.Random(seed)
    out = []
    t_ready = first_ns                                  # earliest start of the next frame
    for gi, grp in enumerate(groups):
        for fi, (name, frame, good, code) in enumerate(grp):
            wb = wire_bytes(frame, good)
            wave = pe.encode(wb, ppm=ppm, jitter_ns=jitter_ns, mode="uniform", seed=rnd.randrange(1 << 30),
                             beyond_limit=beyond)
            phase = rnd.uniform(0, CLK_NS)
            start = ns_to_cycle_ceil(t_ready + phase) + 1
            lv = pe.comparator(pe.sample(wave, CLK_NS, phase))
            bits_ns = 2 * 8 * (len(pe.PREAMBLE) + len(wb)) * pe.HALF_NS / (1.0 + ppm * 1e-6)
            last_end = start * CLK_NS + bits_ns - phase
            out.append(dict(name=name, code=code, frame=bytes(frame), wire=wb, fcs_good=good, group=gi,
                            start=start, levels=lv, wave=wave, phase_ns=phase, last_end_ns=last_end,
                            first_ns=start * CLK_NS - phase))
            t_ready = last_end + GAP_NS + CLK_NS
        t_ready = out[-1]["last_end_ns"] + window_ns
    return out


def schedule_end(sched):
    """The cycle (from the base) at which the last group's window ends."""
    return ns_to_cycle_ceil(sched[-1]["last_end_ns"] + WINDOW_NS)


class Wire:
    """A line model: on_cycle(m) drives ui3 (bit 3 of m.ext_ui) with the
    scheduled frames' comparator levels, 0 (idle) elsewhere. `base` is the
    model cycle of the schedule's cycle 0 (RUN); None drives idle."""

    def __init__(self, sched, bit=3):
        self.sched, self.bit = sched, bit
        self.base = None
        self.k = 0

    def on_cycle(self, m):
        v = 0
        if self.base is not None and self.k < len(self.sched):
            c = m.cycle - self.base
            it = self.sched[self.k]
            while c >= it["start"] + len(it["levels"]):
                self.k += 1
                if self.k >= len(self.sched):
                    it = None
                    break
                it = self.sched[self.k]
            if it is not None and c >= it["start"]:
                v = it["levels"][c - it["start"]]
        m.ext_ui = (m.ext_ui & ~(1 << self.bit) & 0xFF) | (v << self.bit)


class Pins(pe.PairRecorder):
    """PairRecorder on TX+ / TX-, and the union of uio_oe over the run (TASK:
    uio2-uio7 stay inputs)."""

    def __init__(self):
        super().__init__(p=0, n=1)
        self.oe_seen = 0

    def on_cycle(self, m):
        self.oe_seen |= m.uio_oe
        super().on_cycle(m)


# ---------------------------------------------------------------- checks

def _osum_eq(a, b):
    """Equal checksums, or the two ones' complement zeros (RFC 1071)."""
    return a == b or {a, b} == {0x0000, 0xFFFF}


def check_reply(req, ev):
    """Problems with one decoded reply `ev` (a decode() frame event) to the
    request `req` (frame bytes without FCS). Empty when it is right."""
    p = []
    if ev["errors"]:
        p.append("line: %s" % ev["errors"][:3])
    if ev.get("preamble_bits") != 64:
        p.append("preamble and SFD are %s bits, not 64" % ev.get("preamble_bits"))
    if ev.get("dribble"):
        p.append("%d bits past the last whole byte" % ev["dribble"])
    if ev.get("tail_level") != 1:
        p.append("the frame does not end with a positive start of idle")
    b = ev.get("bytes", b"")
    if not pe.fcs_ok(b):
        p.append("FCS bad")
    if len(b) != 64:
        p.append("%d bytes with the FCS, expected 64 (60 + FCS)" % len(b))
    if ev.get("crossings"):
        ppm, dev, _ = pe.timing(ev)
        if abs(ppm) > pe.PPM_LIMIT or dev > 20.0:
            p.append("bit timing %.1f ppm, a crossing %.1f ns off the grid" % (ppm, dev))
    body = b[:-4]
    if len(body) < 42:
        return p + ["too short to dissect"]
    try:
        rep, q = Ether(body), Ether(req)
    except Exception as e:                  # noqa: BLE001
        return p + ["scapy cannot dissect: %r" % e]
    if not rep.answers(q):
        p.append("scapy: reply.answers(request) is false")
    if rep.src != KEYER_MAC:
        p.append("Ethernet source %s" % rep.src)
    if ARP in q:
        a, qa = rep.getlayer(ARP), q[ARP]
        if rep.type != 0x0806 or a is None:
            return p + ["not an ARP frame (type 0x%04x)" % rep.type]
        if rep.dst != qa.hwsrc:
            p.append("Ethernet destination %s, not the requester's sha %s" % (rep.dst, qa.hwsrc))
        want = dict(hwtype=1, ptype=0x0800, hwlen=6, plen=4, op=2, hwsrc=KEYER_MAC, psrc=KEYER_IP,
                    hwdst=qa.hwsrc, pdst=qa.psrc)
        for k, v in want.items():
            if getattr(a, k) != v:
                p.append("ARP %s = %s, expected %s" % (k, getattr(a, k), v))
        if any(body[42:60]):
            p.append("padding not zero: %s" % body[42:60].hex())
        return p
    qi = q[IP]
    if rep.type != 0x0800 or IP not in rep:
        return p + ["not an IPv4 frame (type 0x%04x)" % rep.type]
    if rep.dst != q.src:
        p.append("Ethernet destination %s, not the request's source %s" % (rep.dst, q.src))
    n = qi.len
    ipraw = body[14:14 + n]
    if len(ipraw) < 28 or body[14] != 0x45:
        return p + ["IP header byte 0x%02x or datagram %d bytes" % (body[14], len(ipraw))]
    ip = IP(ipraw)
    if ip.len != n:
        p.append("IP total length %d, expected %d" % (ip.len, n))
    fw = (body[20] << 8) | body[21]
    if fw not in (0x0000, 0x4000):
        p.append("flags and fragment offset 0x%04x" % fw)
    if not 1 <= ip.ttl <= 255:
        p.append("TTL %d" % ip.ttl)
    if ip.proto != 1:
        p.append("protocol %d" % ip.proto)
    if ip.src != KEYER_IP or ip.dst != qi.src:
        p.append("IP %s > %s, expected %s > %s" % (ip.src, ip.dst, KEYER_IP, qi.src))
    x = ip.copy()
    x.chksum = None
    want = IP(bytes(x)).chksum
    if not _osum_eq(ip.chksum, want):
        p.append("IP checksum 0x%04x, scapy computes 0x%04x" % (ip.chksum, want))
    ic = ICMP(ipraw[20:])
    if ic.type != 0 or ic.code != 0:
        p.append("ICMP type %d code %d" % (ic.type, ic.code))
    y = ic.copy()
    y.chksum = None
    want = ICMP(bytes(y)).chksum
    if not _osum_eq(ic.chksum, want):
        p.append("ICMP checksum 0x%04x, scapy computes 0x%04x" % (ic.chksum, want))
    qic = q[ICMP]
    if ic.id != qic.id or ic.seq != qic.seq:
        p.append("ICMP id/seq 0x%04x/0x%04x, expected 0x%04x/0x%04x" % (ic.id, ic.seq, qic.id, qic.seq))
    qraw = req[14:14 + qi.len]
    if ipraw[28:] != qraw[28:]:
        p.append("data %s, expected %s" % (ipraw[28:].hex(), qraw[28:].hex()))
    if any(body[14 + n:]):
        p.append("bytes after the datagram are not zero: %s" % body[14 + n:].hex())
    return p


def link_problems(events, run_end_ns, run_start_ns=0.0, need_tail=True):
    """TASK.md's link-pulse rules on every burst Keyer sent (PR.W6): pulses
    positive, 4 to 9 cycles wide; each pulse 8 to 24 ms after the previous
    pulse or frame (the first one, if nothing came before it, within 24 ms
    of RUN); no pulse within 9.6 us before a frame; never more than 24 ms
    without one (with need_tail, also at the end of the run)."""
    p = []
    acts = sorted(events, key=lambda e: e["start_ns"])
    prev_end, prev_kind = None, None
    for e in acts:
        gap = e["start_ns"] - (run_start_ns if prev_end is None else prev_end)
        if e["kind"] == "pulse":
            w = e["width_ns"] / CLK_NS
            if e["level"] != 1:
                p.append("pulse at %.0f ns is negative" % e["start_ns"])
            if not PULSE_MIN_CYC - 0.5 <= w <= PULSE_MAX_CYC + 0.5:
                p.append("pulse at %.0f ns is %.1f cycles wide" % (e["start_ns"], w))
            if prev_end is not None and gap < PULSE_GAP_MIN_NS:
                p.append("pulse at %.3f ms just %.3f ms after the last pulse or frame"
                         % (e["start_ns"] / 1e6, gap / 1e6))
        elif prev_kind == "pulse" and gap < GAP_NS - CLK_NS:
            p.append("frame at %.0f ns starts %.0f ns after a link pulse" % (e["start_ns"], gap))
        if gap > PULSE_GAP_MAX_NS:
            p.append("%.3f ms of silence before %.3f ms" % (gap / 1e6, e["start_ns"] / 1e6))
        prev_end, prev_kind = e["end_ns"], e["kind"]
    if need_tail:
        last = run_start_ns if prev_end is None else prev_end
        if run_end_ns - last > PULSE_GAP_MAX_NS:
            p.append("no link pulse in the last %.3f ms of the run" % ((run_end_ns - last) / 1e6))
    return p


def judge_run(rec, link=True, need_tail=False, outbox_slack_ns=0.0):
    """Every check of one run. rec: sched (schedule() with absolute ns times
    filled: last_end_ns relative to the run's time origin), events (decode()
    of TX), outbox [(byte, ns)], run_end_ns, run_start_ns, oe_seen. Returns
    (problems, per-frame report)."""
    sched, events = rec["sched"], rec["events"]
    p, report = [], []
    frames = pe.frames(events)
    ends = [s["last_end_ns"] for s in sched]
    owner = {}
    for k, ev in enumerate(frames):
        i = max((j for j, t in enumerate(ends) if t <= ev["start_ns"]), default=None)
        if i is None:
            p.append("frame %d at %.0f ns comes before any request ended" % (k, ev["start_ns"]))
            continue
        owner.setdefault(i, []).append(k)
    for i, s in enumerate(sched):
        rep = owner.get(i, [])
        want = 1 if s["code"] in ANSWERED else 0
        row = dict(name=s["name"], code=s["code"], replies=len(rep))
        if len(rep) != want:
            p.append("%s: %d replies, expected %d" % (s["name"], len(rep), want))
        for k in rep[:1]:
            ev = frames[k]
            gap = ev["start_ns"] - s["last_end_ns"]
            row["gap_ns"] = round(gap, 1)
            if want:
                probs = check_reply(s["frame"], ev)
                row["problems"] = probs
                p += ["%s: %s" % (s["name"], x) for x in probs]
                if not GAP_NS - CLK_NS <= gap <= DEADLINE_NS:
                    p.append("%s: reply starts %.1f ns after the request (9600 to 50000)" % (s["name"], gap))
        report.append(row)
    codes = [b for b, _ in rec["outbox"]]
    want_codes = [s["code"] for s in sched]
    if codes != want_codes:
        p.append("outbox %s, expected %s" % (codes, want_codes))
    for (b, t), s in zip(rec["outbox"], sched):
        d = t - s["last_end_ns"]
        if not 0 <= d <= OUTBOX_NS + outbox_slack_ns:
            p.append("%s: outbox byte %.1f us after the frame end" % (s["name"], d / 1000))
    if rec.get("oe_seen", 0) & 0xFC:
        p.append("uio_oe 0x%02x: uio2-uio7 were driven" % rec["oe_seen"])
    if link:
        p += link_problems(events, rec["run_end_ns"], rec.get("run_start_ns", 0.0), need_tail)
    return p, report


# ---------------------------------------------------------------- the golden model

def assemble(path=None, clk_hz=CLK_HZ):
    return pj.assemble(path or pj.fw_path(FW), clk_hz, None, MAX_WORDS)


def run_model(groups, ppm=0.0, jitter_ns=0.0, seed=1, idle_ms=0.0, path=None, beyond=False):
    """The exchange on keyersim.Machine with TASK.md's host setup. Returns
    the record judge_run() takes."""
    from keyersim import Machine
    img, _, words = assemble(path)
    m = Machine()
    m.load(img)
    m.ext_ui = 0
    m.ext_uio = 0
    m.host_cap_cfg(0x0000)
    m.host_cap_buf(0x000000)            # base 0, length 0: no buffer
    m.host_rep_cfg(0x00)
    m.host_rep_buf(0x000000)
    m.host_pinmode(0x00)
    m.host_run(0, True)
    sched = schedule(groups, ppm, jitter_ns, seed, beyond=beyond) if groups else []
    wire, pins = Wire(sched), Pins()
    wire.base = 0
    end = (schedule_end(sched) if sched else 0) + int(round(idle_ms * 1e6 / CLK_NS))
    outbox = []
    cr_used = False
    for _ in range(end):
        wire.on_cycle(m)
        pins.on_cycle(m)
        m.step()
        b = m.host_outbox_pop(0)
        if b is not None:
            outbox.append((b, m.cycle * CLK_NS))
        if m.cycle & 0x3FF == 0:
            cr_used |= bool(m.cr.cap_armed or m.cr.rep_active)
    events = pins.decode(CLK_NS)
    return dict(sched=sched, events=events, outbox=outbox, run_end_ns=end * CLK_NS, run_start_ns=0.0,
                oe_seen=pins.oe_seen, words=words, cycles=end, cr_used=cr_used)


def save(name, rec, problems, report):
    os.makedirs(OUT, exist_ok=True)
    fr = pe.frames(rec["events"])
    pe.write_pcap(os.path.join(OUT, name + "_tx.pcap"), [(e["bytes"], e["start_ns"]) for e in fr])
    pe.write_pcap(os.path.join(OUT, name + "_rx.pcap"), [(s["wire"], s["first_ns"]) for s in rec["sched"]])
    pulses = [(round(e["start_ns"]), round(e["width_ns"], 1)) for e in rec["events"] if e["kind"] == "pulse"]
    with open(os.path.join(OUT, name + ".json"), "w") as f:
        json.dump(dict(name=name, note="simulation, not a real cable", problems=problems, frames=report,
                       outbox=rec["outbox"], pulses=pulses, cycles=rec.get("cycles")), f, indent=1, default=str)


def _fw_or_skip():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.skip("no firmware at %s (KEYER_FW_DIR)" % path)
    return path


need_scapy = pytest.mark.skipif(not HAVE_SCAPY, reason="scapy is needed (pip install scapy==2.8.0)")


# ---------------------------------------------------------------- tests on the firmware

def test_fits():
    path = _fw_or_skip()
    img, _, words = assemble(path)
    assert words <= MAX_WORDS, "%d words" % words


def test_check_timing_clean():
    path = _fw_or_skip()
    ok, text = pj.check_timing(path, CLK_HZ)
    assert ok, text
    assert not re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", text), text
    assert re.search(r"\b0 faults?\b", text), text


def test_refuses_50mhz():
    path = _fw_or_skip()
    with pytest.raises(Exception):
        pj.assemble(path, 50_000_000, None, MAX_WORDS)


def test_no_capc():
    """TASK.md: no CAPC (XFER major 0xE, sub-opcode 14) in the image."""
    path = _fw_or_skip()
    img, _, _ = assemble(path)
    bad = [a for a, w in enumerate(img) if (w >> 12) == 0xE and ((w >> 5) & 0xF) == 14]
    assert not bad, "CAPC at word(s) %s" % bad


def _exchange_test(name, ppm, jitter, seed, idle_ms=0.0, need_tail=False):
    path = _fw_or_skip()
    rec = run_model(exchange(seed), ppm, jitter, seed, idle_ms, path)
    problems, report = judge_run(rec, link=True, need_tail=need_tail)
    if rec["cr_used"]:
        problems.append("the capture or replay engine was active")
    save(name, rec, problems, report)
    assert not problems, "%s (%d problems; record in %s):\n  %s" % (name, len(problems), OUT,
                                                                   "\n  ".join(problems[:40]))


@need_scapy
def test_exchange_ppm_plus():
    _exchange_test("exchange_ppm_plus", +PPM, JITTER_NS, 11)


@need_scapy
def test_exchange_ppm_minus():
    _exchange_test("exchange_ppm_minus", -PPM, JITTER_NS, 12)


@need_scapy
def test_exchange_clean_then_idle():
    """0 ppm, 0 jitter, then 60 ms of idle line for the link pulses."""
    _exchange_test("exchange_clean_idle", 0.0, 0.0, 13, idle_ms=IDLE_MS, need_tail=True)


@need_scapy
def test_idle_from_run():
    """No frames: the first link pulse within 24 ms of RUN, the next 8 to 24 ms later."""
    path = _fw_or_skip()
    rec = run_model([], idle_ms=40.0, path=path)
    p = link_problems(rec["events"], rec["run_end_ns"], 0.0, need_tail=True)
    frames = pe.frames(rec["events"])
    if frames:
        p.append("%d frames sent with nothing received" % len(frames))
    if rec["outbox"]:
        p.append("outbox %s with nothing received" % rec["outbox"])
    pulses = [e for e in rec["events"] if e["kind"] == "pulse"]
    if not pulses:
        p.append("no link pulse in 40 ms")
    save("idle_from_run", rec, p, [])
    assert not p, p


@need_scapy
def test_report_jitter_8ns():
    """Reported, not judged: the exchange at 8 ns of uniform jitter."""
    path = _fw_or_skip()
    rec = run_model(exchange(14), 0.0, 8.0, 14, 0.0, path)
    problems, report = judge_run(rec, link=False)
    save("report_jitter_8ns", rec, problems, report)
    print("\n8 ns jitter (reported, not judged): %d problems" % len(problems))
    for x in problems[:20]:
        print("  " + x)


# ---------------------------------------------------------------- self-checks (no firmware)

def scapy_reply(req):
    """scapy's own reply to a request Keyer answers (TASK.md's fields)."""
    q = Ether(req)
    if ARP in q:
        a = q[ARP]
        r = Ether(dst=a.hwsrc, src=KEYER_MAC, type=0x0806) / ARP(op=2, hwsrc=KEYER_MAC, psrc=KEYER_IP,
                                                                hwdst=a.hwsrc, pdst=a.psrc)
    else:
        qi = q[IP]
        data = req[14 + 28:14 + qi.len]
        r = Ether(dst=q.src, src=KEYER_MAC, type=0x0800) / IP(src=KEYER_IP, dst=qi.src, ttl=64, id=0) \
            / ICMP(type=0, code=0, id=q[ICMP].id, seq=q[ICMP].seq) / Raw(load=data)
    return pad60(bytes(r))


def synth_run(groups, replies=None, extra=None, outbox=None, gap_ns=15000.0):
    """A run record with no firmware: scapy's replies (or `replies`: name ->
    wire bytes with FCS, None for none) put on TX through the wire code,
    `gap_ns` after each request; `extra`: {name: wire bytes} sent after a
    request that expects none (a planted fault)."""
    sched = schedule(groups, 0.0, 0.0, 5)
    changes = [(0, 0, 0)]
    for s in sched:
        wb = None
        if s["code"] in ANSWERED:
            wb = pe.with_fcs(scapy_reply(s["frame"]))
        if replies and s["name"] in replies:
            wb = replies[s["name"]]
        if extra and s["name"] in extra:
            wb = extra[s["name"]]
        if wb is None:
            continue
        c0 = ns_to_cycle_ceil(s["last_end_ns"] + gap_ns)
        lv = pe.sample(pe.encode(wb), CLK_NS, 0.0)
        changes += pe.changes_from_pairs(pe.pair(lv), start=c0)
    end = schedule_end(sched)
    events = pe.decode(changes, end, CLK_NS)
    ob = outbox if outbox is not None else [(s["code"], s["last_end_ns"] + 1000.0) for s in sched]
    return dict(sched=sched, events=events, outbox=ob, run_end_ns=end * CLK_NS, run_start_ns=0.0, oe_seen=3)


def _flip(wb, byte, bit=0):
    b = bytearray(wb)
    b[byte] ^= 1 << bit
    return bytes(b)


@need_scapy
def test_selfcheck_scapy_replies_pass():
    groups = exchange(0)
    rec = synth_run(groups)
    problems, report = judge_run(rec, link=False)
    assert not problems, problems
    assert sum(r["replies"] for r in report) == sum(1 for gr in groups for f in gr if f[3] in ANSWERED)


@need_scapy
def test_selfcheck_frames_are_what_they_claim():
    """The judge's own requests: FCS, length, and scapy's view of them."""
    for gr in exchange(0):
        for name, frame, good, code in gr:
            assert len(frame) >= 60, name
            assert pe.fcs_ok(wire_bytes(frame, good)) == good, name
            q = Ether(frame)
            if code == PING_OK:
                assert q[IP].len - 28 <= 8 and q.dst == KEYER_MAC and q[ICMP].type == 8, name
            if code == TOO_LONG:
                assert q[IP].len - 28 > 8, name
            if code == ARP_OK:
                assert q[ARP].op == 1 and q[ARP].pdst == KEYER_IP, name


@need_scapy
def test_selfcheck_requests_survive_the_wire():
    """Every request, at the worst corner used (100 ppm, 4 ns), decodes back
    to its own bytes through the wire code."""
    for ppm in (+PPM, -PPM):
        sched = schedule(exchange(1), ppm, JITTER_NS, 3)
        for s in sched:
            lv = pe.sample(s["wave"], CLK_NS, s["phase_ns"])          # signed levels: TX-style pair
            fr = pe.frames(pe.decode(pe.changes_from_pairs(pe.pair(lv)), len(lv), CLK_NS))
            assert len(fr) == 1 and fr[0]["bytes"] == s["wire"] and not fr[0]["errors"], s["name"]


@need_scapy
def test_selfcheck_bit_flipped_on_wire():
    groups = exchange(0)
    s = [f for gr in groups for f in gr if f[0] == "ping8_p2"][0]
    bad = _flip(pe.with_fcs(scapy_reply(s[1])), 45, 2)
    problems, _ = judge_run(synth_run(groups, replies={"ping8_p2": bad}), link=False)
    assert any("FCS bad" in x for x in problems), problems


@need_scapy
def test_selfcheck_wrong_icmp_id():
    groups = exchange(0)
    s = [f for gr in groups for f in gr if f[0] == "ping0_p1"][0]
    r = Ether(scapy_reply(s[1]))
    r[ICMP].id ^= 0x0100
    r[ICMP].chksum = None
    r[IP].chksum = None
    bad = pe.with_fcs(pad60(bytes(r)))
    problems, _ = judge_run(synth_run(groups, replies={"ping0_p1": bad}), link=False)
    assert any("answers" in x for x in problems) and any("id/seq" in x for x in problems), problems


@need_scapy
def test_selfcheck_wrong_ip_checksum():
    groups = exchange(0)
    s = [f for gr in groups for f in gr if f[0] == "ping7_p2"][0]
    b = bytearray(scapy_reply(s[1]))
    b[25] ^= 0x01
    problems, _ = judge_run(synth_run(groups, replies={"ping7_p2": pe.with_fcs(bytes(b))}), link=False)
    assert any("IP checksum" in x for x in problems), problems


@need_scapy
def test_selfcheck_reply_to_ignored_frame():
    groups = exchange(0)
    s = [f for gr in groups for f in gr if f[0] == "ping_other_ip"][0]
    q = Ether(s[1])
    fake = Ether(dst=q.src, src=KEYER_MAC) / IP(src=KEYER_IP, dst=q[IP].src) / ICMP(type=0, id=q[ICMP].id,
                                                                                  seq=q[ICMP].seq)
    problems, _ = judge_run(synth_run(groups, extra={"ping_other_ip": pe.with_fcs(pad60(bytes(fake)))}),
                            link=False)
    assert any(x.startswith("ping_other_ip: 1 replies") for x in problems), problems


@need_scapy
def test_selfcheck_late_reply_and_wrong_outbox():
    groups = exchange(0)
    rec = synth_run(groups, gap_ns=60000.0)
    rec["outbox"] = rec["outbox"][:-1]
    problems, _ = judge_run(rec, link=False)
    assert any("50000" in x for x in problems) and any(x.startswith("outbox") for x in problems), problems


@need_scapy
def test_selfcheck_link_rules():
    def pulse(t_ns, w=6):
        c = ns_to_cycle_ceil(t_ns)
        return [(c, 1, 0), (c + w, 0, 0)]
    good = [(0, 0, 0)] + pulse(16e6) + pulse(32e6) + pulse(48e6)
    ev = pe.decode(good, ns_to_cycle_ceil(60e6), CLK_NS)
    assert not link_problems(ev, 60e6, need_tail=True)
    for bad in ([(0, 0, 0)] + pulse(16e6) + pulse(20e6) + pulse(36e6),       # 4 ms apart
                [(0, 0, 0)] + pulse(16e6, w=2) + pulse(32e6) + pulse(48e6),  # too narrow
                [(0, 0, 0)] + pulse(30e6) + pulse(46e6)):                    # first too late
        ev = pe.decode(bad, ns_to_cycle_ceil(60e6), CLK_NS)
        assert link_problems(ev, 60e6, need_tail=True), bad


@need_scapy
def test_selfcheck_halting_firmware_fails(tmp_path):
    src = tmp_path / FW
    src.write_text(".equ CLK_HZ, 60000000\n        halt\n")
    rec = run_model(exchange(0)[:3], path=str(src))
    problems, _ = judge_run(rec, link=True, need_tail=False)
    assert any("0 replies, expected 1" in x for x in problems), problems
    assert any(x.startswith("outbox") for x in problems), problems
