# SPDX-License-Identifier: Apache-2.0
"""eth_10bt_arp_ping.s (an ARP and ping responder) judged on the chip
through the pads. This is a simulation, not a real cable: the RTL's
ui3 is driven with frames scapy built and the 10BASE-T judge's wire code
(tools/peers_eth.py) put on the line, and its TX pair (uio0, uio1) is
decoded by the same wire code. The judge's checks are the golden-model
judge's own (test_judge_eth_10bt_arp_ping.py: scapy's dissection,
reply.answers(request), scapy's recomputed checksums, the task sheet's
field, timing and outbox rules). PadLockstep runs the golden model of the
whole chip in lockstep and compares every pad every cycle.

Cases (each under about 400k cycles):
  test_net_answered     ARP from two peers (broadcast, unicast), pings with
                        0, 1, 7 and 8 data bytes, the checksum-zero corner
  test_net_ignored      every frame the task says to ignore
  test_net_limits       pings with 9 and 56 data bytes, bad FCS, pairs at
                        the minimum gap
  test_net_ppm_plus/minus  a short exchange at +-100 ppm with 4 ns jitter
  test_net_tap          (on GitHub, KEYER_PEERS_TAP=tap0) the Linux kernel
                        through a TAP device: iputils arping and ping

Run from test/ (one test per process):
  make NCORES=3 MEM512=1 KEYER_CLK_PS=16667 SIM_BUILD=sim_build/peers_net \\
       COCOTB_TEST_MODULES=test_peers_net COCOTB_TEST_FILTER=test_net_answered
Environment:
  KEYER_FW_DIR          the firmware's folder (default fw/)
  KEYER_NET_JUDGE_DIR   the judge's folder (default tools/judges)
  KEYER_PEERS_PCAP_DIR  where records, pcaps and command outputs go
  KEYER_PEERS_TAP       the TAP device for test_net_tap (it skips without)
  KEYER_PEERS_TAP_FAULT 1: flip one bit of every reply on its way to the TAP
  KEYER_PEERS_TAP_SUDO  the prefix for arping, ping and ip (default "sudo -n")
  KEYER_PEERS_TAP_MINUTES  wall-clock limit of the TAP run (default 45)
"""

import collections
import json
import os
import re
import shlex
import subprocess
import sys
import time

os.environ.setdefault("KEYER_CLK_PS", "16667")      # 60 MHz: read by test_catalogue_pads at import

import cocotb  # noqa: E402
from cocotb.triggers import ClockCycles  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.environ.get("KEYER_NET_JUDGE_DIR") or os.path.join(ROOT, "tools", "judges"))

import peers_eth as pe  # noqa: E402
import test_judge_eth_10bt_arp_ping as nj  # noqa: E402
from keyer_tb import R_PINMODE  # noqa: E402
from test import lineage_off  # noqa: E402
from test_catalogue_pads import PadLockstep, _start  # noqa: E402
from keyer_tb import SpiMaster  # noqa: E402

# (tools/test_peers_eth.py shadows test/test_peers_eth.py on this PYTHONPATH, so
# its PeerSpi is not imported: SpiMaster is enough here, nothing reads unwritten memory.)
PeerSpi = SpiMaster

CLK_NS = nj.CLK_NS
OUT = os.environ.get("KEYER_PEERS_PCAP_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                               "sim_build", "peers_net_out")
POLL = 2500                 # cycles between outbox polls
OUTBOX_SLACK_NS = (POLL + 1500) * CLK_NS      # a byte is seen at the next poll, after the SPI reads
TAP = os.environ.get("KEYER_PEERS_TAP", "")
TAP_DRAIN = 16              # the TAP run reads the outbox every 16 x 500 cycles


def _words():
    img, _, _ = nj.assemble()
    used = max(i for i, w in enumerate(img) if w) + 1
    return img[:used]


def _check_config():
    assert os.environ["KEYER_CLK_PS"] == "16667", "the firmware is assembled for 60 MHz: KEYER_CLK_PS must be 16667"
    assert os.environ.get("KEYER_NCORES") == "3" and os.environ.get("KEYER_MEM512") == "1", \
        "the chip's configuration is NCORES=3 MEM512=1 (got %s, %s)" % (
            os.environ.get("KEYER_NCORES"), os.environ.get("KEYER_MEM512"))
    assert nj.HAVE_SCAPY, "scapy is needed (pip install scapy==2.8.0)"


async def _setup(dut, wire):
    _check_config()
    words = _words()
    pads = await _start(dut)
    lineage_off(dut)                    # mode 2 with rxen, and a program past word 255
    pins = nj.Pins()
    ls = PadLockstep(dut, pads, [wire, pins])
    spi = PeerSpi(dut, pads, half=4)
    return words, ls, spi, pins


async def _host_setup(spi, words):
    """TASK.md's host setup, then RUN0."""
    await spi.load_program(words)
    await spi.cap_config(0, 0, 0, 0, 0, 0)          # CAP_CFG 0, CAP_BUF base 0 length 0 (none)
    await spi.rep_config(0, 0, 0, 0)                # REP_CFG 0, REP_BUF base 0 length 0
    await spi.write(R_PINMODE, [0])
    await spi.run(0b01)


def _save(name, record, pcaps):
    os.makedirs(OUT, exist_ok=True)
    for tag, frames in pcaps:
        pe.write_pcap(os.path.join(OUT, "%s_%s.pcap" % (name, tag)), frames)
    with open(os.path.join(OUT, name + ".json"), "w") as f:
        json.dump(record, f, indent=1, default=str)


async def _case(dut, name, names, ppm=0.0, jitter=0.0, seed=21):
    groups = nj.subset(nj.exchange(seed), names)
    assert len(groups) == len(names), "unknown group names: %s" % (set(names) - {g[0][0] for g in groups})
    sched = nj.schedule(groups, ppm, jitter, seed)
    wire = nj.Wire(sched)
    words, ls, spi, pins = await _setup(dut, wire)
    outbox = []

    async def host():
        await _host_setup(spi, words)
        base = ls.chip.cycle
        wire.base = base
        end = base + nj.schedule_end(sched)
        while ls.chip.cycle < end:
            await ClockCycles(dut.clk, POLL)
            for b in await spi.drain_outbox(0):
                outbox.append((b, ls.chip.cycle * CLK_NS))
        return base

    base = await ls.host(host(), step=500)
    await ls.finish()
    events = pins.decode(CLK_NS)
    abs_sched = [dict(s, last_end_ns=s["last_end_ns"] + base * CLK_NS, first_ns=s["first_ns"] + base * CLK_NS)
                 for s in sched]
    rec = dict(sched=abs_sched, events=events, outbox=outbox, run_end_ns=ls.chip.cycle * CLK_NS,
               run_start_ns=base * CLK_NS, oe_seen=pins.oe_seen)
    problems, report = nj.judge_run(rec, link=True, need_tail=False, outbox_slack_ns=OUTBOX_SLACK_NS)
    fr = pe.frames(events)
    _save(name, dict(test=name, note="simulation, not a real cable", ppm=ppm, jitter_ns=jitter,
                     cycles=ls.compared, run_cycle=base, problems=problems, frames=report, outbox=outbox,
                     pulses=[(round(e["start_ns"]), round(e["width_ns"], 1)) for e in events
                             if e["kind"] == "pulse"]),
          [("tx", [(e["bytes"], e["start_ns"]) for e in fr]), ("rx", [(s["wire"], s["first_ns"]) for s in abs_sched])])
    dut._log.info("%s: %d cycles compared at the pads; %d frames sent, %d replies; outbox %s; %d problems",
                  name, ls.compared, len(sched), len(fr), [b for b, _ in outbox], len(problems))
    for r in report:
        dut._log.info("  %-22s code %d replies %d gap %s %s", r["name"], r["code"], r["replies"],
                      r.get("gap_ns"), r.get("problems") or "")
    assert not problems, "%s:\n  %s" % (name, "\n  ".join(problems[:40]))


def _test(name, names, **kw):
    async def run(dut):
        await _case(dut, name, names, **kw)
    run.__name__ = run.__qualname__ = name
    return cocotb.test(skip=bool(TAP))(run)


ANSWERED = ["arp_bcast_p1", "ping0_p1", "arp_ucast_p2", "ping8_p2", "ping1_p1", "ping7_p2", "ping8_csum_corner"]
IGNORED = ["arp_other_ip", "arp_reply_to_keyer", "ipv6_ns", "ping_other_mac", "ping_bcast_mac", "ping_multicast_mac",
           "ping_bad_ip_sum", "ping_other_ip", "udp", "icmp_echo_reply", "icmp_timestamp", "icmp_code1",
           "ip_options", "ip_more_fragments", "ip_fragment_offset", "ethertype_88b5", "vlan_ping"]
LIMITS = ["ping9_p1", "ping56_p2", "arp_bad_fcs", "ping_bad_fcs", "pair_ignored", "pair_bad_fcs"]
SHORT = ["arp_bcast_p1", "ping0_p1", "ping8_p2", "ping_other_mac", "pair_bad_fcs"]

test_net_answered = _test("test_net_answered", ANSWERED)
test_net_ignored = _test("test_net_ignored", IGNORED)
test_net_limits = _test("test_net_limits", LIMITS)
test_net_ppm_plus = _test("test_net_ppm_plus", SHORT, ppm=+nj.PPM, jitter=nj.JITTER_NS, seed=22)
test_net_ppm_minus = _test("test_net_ppm_minus", SHORT, ppm=-nj.PPM, jitter=nj.JITTER_NS, seed=23)


# ---------------------------------------------------------------- the Linux kernel through a TAP device

# linux/if_tun.h values, from memory and unverified (the judge's facts.md PR.T1): a wrong one fails at attach.
TUNSETIFF, IFF_TAP, IFF_NO_PI = 0x400454CA, 0x0002, 0x1000


class TapDevice:
    """An existing TAP device, opened non-blocking without packet info."""

    def __init__(self, name):
        import fcntl
        import struct
        if not os.path.exists("/dev/net/tun"):
            raise AssertionError("KEYER_PEERS_TAP=%s but /dev/net/tun does not exist (it needs Linux)" % name)
        if not os.path.exists("/sys/class/net/%s" % name):
            raise AssertionError("KEYER_PEERS_TAP=%s but there is no such interface: create it first "
                                 "(ip tuntap add dev %s mode tap user $USER)" % (name, name))
        self.fd = os.open("/dev/net/tun", os.O_RDWR | os.O_NONBLOCK)
        try:
            fcntl.ioctl(self.fd, TUNSETIFF, struct.pack("16sH", name.encode(), IFF_TAP | IFF_NO_PI))
        except OSError as e:
            raise AssertionError("cannot attach to TAP %s: %s (was it created with user $USER?)" % (name, e))

    def read_all(self):
        out = []
        while True:
            try:
                b = os.read(self.fd, 4096)
            except BlockingIOError:
                return out
            if not b:
                return out
            out.append(b)

    def write(self, frame):
        os.write(self.fd, frame)


def _tap_commands(tap, fault):
    sudo = shlex.split(os.environ.get("KEYER_PEERS_TAP_SUDO", "sudo -n"))
    ip = nj.KEYER_IP
    w = "120" if fault else "400"            # a run that expects no reply waits its whole deadline
    cmds = [("arping", sudo + ["arping", "-c", "3", "-w", w, "-i", "15", "-I", tap, ip])]
    if fault:
        # the ARP replies are broken too: give the kernel Keyer's address so the pings go out
        cmds.append(("neigh", sudo + ["ip", "neigh", "replace", ip, "lladdr", nj.KEYER_MAC, "dev", tap,
                                      "nud", "permanent"]))
    cmds += [("ping_s0", sudo + ["ping", "-n", "-c", "3", "-s", "0", "-i", "15", "-w", w, ip]),
             ("ping_s8", sudo + ["ping", "-n", "-c", "3", "-s", "8", "-i", "15", "-w", w, ip]),
             ("ping_s56", sudo + ["ping", "-n", "-c", "2", "-s", "56", "-i", "15", "-w", "120", ip])]
    return cmds


def _verdict(name, rc, text, fault):
    """Problems with one command's result."""
    p = []
    if name == "neigh":
        return [] if rc == 0 else ["ip neigh failed (%d): %s" % (rc, text[-300:])]
    if name == "arping":
        m = re.search(r"Received (\d+) response", text)
        got = int(m.group(1)) if m else None
        want_rc, want_n = (1, 0) if fault else (0, 3)
        if rc != want_rc or got != want_n:
            p.append("arping: exit %d, %s responses; expected exit %d with %d" % (rc, got, want_rc, want_n))
        return p
    m = re.search(r"(\d+) packets transmitted, (\d+) received", text)
    got = int(m.group(2)) if m else None
    want_rc, want_n = (1, 0) if (fault or name == "ping_s56") else (0, 3)
    if rc != want_rc or got != want_n:
        p.append("%s: exit %d, %s received; expected exit %d with %d" % (name, rc, got, want_rc, want_n))
    if "duplicates" in text or "DUP!" in text:
        p.append("%s: duplicate replies" % name)
    return p


def _request_kind(frame):
    """The outbox code TASK.md gives a kernel frame (the kernel's frames are
    well formed: ARP_OK, PING_OK, TOO_LONG or IGNORED)."""
    try:
        q = nj.Ether(frame)
    except Exception:                       # noqa: BLE001
        return nj.IGNORED
    if nj.ARP in q and q[nj.ARP].op == 1 and q[nj.ARP].pdst == nj.KEYER_IP and q.dst in (nj.BCAST, nj.KEYER_MAC):
        return nj.ARP_OK
    if q.type == 0x0800 and nj.IP in q and nj.ICMP in q and q.dst == nj.KEYER_MAC and q[nj.IP].dst == nj.KEYER_IP \
            and q[nj.IP].ihl == 5 and q[nj.IP].flags.value & 1 == 0 and q[nj.IP].frag == 0 \
            and q[nj.ICMP].type == 8 and q[nj.ICMP].code == 0:
        return nj.PING_OK if q[nj.IP].len - 28 <= 8 else nj.TOO_LONG
    return nj.IGNORED


@cocotb.test(skip=not TAP)
async def test_net_tap(dut):
    """The Linux kernel through a TAP device (module docstring). Simulation,
    not a real cable: the kernel's frames are put on ui3 by the wire code;
    Keyer's decoded frames are written back to the TAP."""
    fault = os.environ.get("KEYER_PEERS_TAP_FAULT", "") not in ("", "0")
    limit_s = 60 * float(os.environ.get("KEYER_PEERS_TAP_MINUTES", "45"))
    dev = TapDevice(TAP)
    live = nj.Wire([])
    words, ls, spi, pins = await _setup(dut, live)
    name = "test_net_tap" + ("_fault" if fault else "")
    os.makedirs(OUT, exist_ok=True)
    cmds = _tap_commands(TAP, fault)
    results, bridged, sent = [], [], []
    to_tap, outbox = [], []
    pending = collections.deque()

    async def host():
        await _host_setup(spi, words)
        live.base = 0
        cursor = 0
        free_at = ls.chip.cycle + int(nj.FIRST_NS / CLK_NS)
        t0 = time.time()
        k, proc, fout = 0, None, None
        seed = 1
        loops = 0
        while True:
            await ClockCycles(dut.clk, 500)
            loops += 1
            if loops % TAP_DRAIN == 0:          # the outbox holds 16 bytes: keep it drained
                for b in await spi.drain_outbox(0):
                    outbox.append((b, ls.chip.cycle * CLK_NS))
            now = ls.chip.cycle
            # the kernel's frames: padded to 60 as a NIC does, an FCS, onto the line
            for b in dev.read_all():
                pending.append(nj.pad60(b))
            idle = pins.cycle - pins.last_change() >= 600 and (not pins.changes or pins.changes[-1][1:] in
                                                               ((0, 0), (None, None)))
            line_free = not live.sched or now >= live.sched[-1]["start"] + len(live.sched[-1]["levels"])
            if pending and now >= free_at and idle and line_free:
                frame = pending.popleft()
                wb = pe.with_fcs(frame)
                seed += 1
                wave = pe.encode(wb, ppm=nj.PPM, jitter_ns=nj.JITTER_NS, seed=seed)
                lv = pe.comparator(pe.sample(wave, CLK_NS, 0.0))
                start = now + 2
                bits_ns = 2 * 8 * (len(pe.PREAMBLE) + len(wb)) * pe.HALF_NS / (1.0 + nj.PPM * 1e-6)
                last_end = start * CLK_NS + bits_ns
                live.sched.append(dict(start=start, levels=lv))
                sent.append(dict(frame=frame, wire=wb, first_ns=start * CLK_NS, last_end_ns=last_end,
                                 code=_request_kind(frame), name="kernel_%d" % len(sent)))
                free_at = int((last_end + nj.GAP_NS) / CLK_NS) + 2
            # Keyer's frames, decoded once the line is idle, to the TAP
            if idle and len(pins.changes) - 1 > cursor:
                evs = pe.decode(pins.changes[cursor:], pins.cycle + 1, CLK_NS)
                cursor = len(pins.changes) - 1
                for e in pe.frames(evs):
                    bridged.append(e)
                    b = e["bytes"]
                    if not pe.fcs_ok(b) or e["errors"]:
                        dut._log.info("Keyer frame at %.0f ns not bridged: FCS %s, errors %s",
                                      e["start_ns"], pe.fcs_ok(b), e["errors"][:2])
                        continue
                    body = bytearray(b[:-4])
                    if fault and len(body) > 41:
                        # ARP: the last byte of tpa. IPv4: the TTL, so the IP header
                        # checksum fails, which Linux's ip_rcv always checks. Not an
                        # ICMP field: iputils 20240117 ping passes 0 as the checksum
                        # failure of an echo reply, and over this TAP the kernel did
                        # not drop a reply with a bad ICMP checksum (FACTORY_LOG FB-040);
                        # scapy and TShark judge the ICMP checksum in the other jobs.
                        body[22 if body[12:14] == b"\x08\x00" else 41] ^= 0x01
                    to_tap.append((bytes(body), e["start_ns"]))
                    dev.write(bytes(body))
                # Keyer may also be ready for the next frame no sooner than 9.6 us after its own
                free_at = max(free_at, pins.cycle + int(nj.GAP_NS / CLK_NS) + 2)
            # the commands, one after another
            if proc is None and k < len(cmds):
                tag, argv = cmds[k]
                fout = open(os.path.join(OUT, "%s_%d_%s.txt" % (name, k, tag)), "w+")
                fout.write("$ %s\n" % " ".join(argv))
                fout.flush()
                dut._log.info("TAP: %s", " ".join(argv))
                proc = subprocess.Popen(argv, stdout=fout, stderr=subprocess.STDOUT)
            if proc is not None and proc.poll() is not None:
                fout.seek(0)
                text = fout.read()
                fout.close()
                results.append((cmds[k][0], proc.returncode, text, ls.chip.cycle))
                dut._log.info("TAP: %s exit %d\n%s", cmds[k][0], proc.returncode, text)
                proc, k = None, k + 1
                if k == len(cmds):
                    await ClockCycles(dut.clk, int(nj.WINDOW_NS / CLK_NS))
                    for b in await spi.drain_outbox(0):
                        outbox.append((b, ls.chip.cycle * CLK_NS))
                    return
            if time.time() - t0 > limit_s:
                if proc is not None:
                    proc.kill()
                raise AssertionError("TAP run past %d s of wall time; commands done: %s" % (
                    limit_s, [r[0] for r in results]))

    await ls.host(host(), step=500)
    await ls.finish()
    # Keyer's replies to the kernel's requests, judged like the scapy exchange
    events = pins.decode(CLK_NS)
    rec = dict(sched=sent, events=events, outbox=outbox, run_end_ns=ls.chip.cycle * CLK_NS, oe_seen=pins.oe_seen)
    problems, report = nj.judge_run(rec, link=False, outbox_slack_ns=(TAP_DRAIN * 500 + 3000) * CLK_NS)
    for tag, rc, text, _ in results:
        problems += _verdict(tag, rc, text, fault)
    pe.write_pcap(os.path.join(OUT, name + "_bridge.pcap"),
                  sorted([(s["wire"], s["first_ns"]) for s in sent] +
                         [(e["bytes"], e["start_ns"]) for e in bridged], key=lambda r: r[1]))
    _save(name, dict(test=name, note="simulation, not a real cable: the kernel's frames cross a simulated wire",
                     fault=fault, cycles=ls.compared, problems=problems, frames=report, outbox=outbox,
                     commands=[dict(cmd=t, exit=rc, cycle=c) for t, rc, _, c in results],
                     kernel_frames=len(sent), keyer_frames=len(bridged)), [])
    dut._log.info("%s: %d cycles; %d kernel frames, %d Keyer frames; %d problems", name, ls.compared, len(sent),
                  len(bridged), len(problems))
    assert not problems, "%s:\n  %s" % (name, "\n  ".join(problems[:40]))
