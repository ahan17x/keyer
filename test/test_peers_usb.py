# SPDX-License-Identifier: Apache-2.0
"""An outside USB host enumerates the chip's USB keyboard firmware
(fw/usb_hid_keyboard.s) through the pads. Run from test/ with
test/peers_usb.mk after scripts/peers_usb_fetch.sh (see that file).

The host is two open-source projects this repository did not write, at the
commits scripts/peers_usb_fetch.sh pins:

  TinyUSB 0.21.0 (MIT)   the host stack: its usbh.c does the enumeration
                         (reset, GET_DESCRIPTOR, SET_ADDRESS, strings,
                         configuration, SET_CONFIGURATION), its hid_host.c
                         the HID class requests (SET_IDLE, SET_PROTOCOL,
                         GET_DESCRIPTOR report) and the interrupt IN; its
                         example examples/host/cdc_msc_hid/src/hid_app.c is
                         the application (it asks for reports and prints
                         the keys). Logging on (CFG_TUSB_DEBUG 2).
  usbhostslave 2.2       the packet layer, Verilog (usbHost): token, data
  (LGPL-2.1+)            and handshake packets on D+/D- at low speed, with
                         SYNC, NRZI, bit stuffing, CRC5/CRC16, EOP, the
                         18-bit-time response time-out, and its own verdict
                         per transaction (RX_STATUS_REG: CRC error, bit
                         stuff error, overflow, time-out, NAK, STALL, ACK,
                         DATA1) and its own connect detection
                         (RX_CONNECT_STATE_REG: low or full speed).

Ours: test/peers_usb/hcd_sim.c (TinyUSB's controller-driver API: transfers
into transactions, toggles, NAK retries, results; its header says what it
decides), this file (one usbHost transaction per request of hcd_sim.c, on
usbHost's registers; the host's virtual millisecond clock; the chip's
setup; the report) and test/peers_usb_tb.v (the cable with the low-speed
pull-up, and the planted faults).

PEERS_USB_CASE (test/peers_usb.mk) selects the run:
  enum    the firmware as it is, one key event [0x00, 0x04] staged in
          INBOX0 before RUN; passes if TinyUSB mounts the keyboard and
          delivers the boot report 00 00 04 00 00 00 00 00
  crc     the cable inverts the last bit cell of each chip data packet
          (peers_usb_tb.v fault_crc); passes if usbHost reports CRC (or bit
          stuff) errors and TinyUSB gives up the enumeration
  nofw    the chip runs a program that only halts; passes if usbHost times
          out and TinyUSB gives up
  swap    the cable crosses D+ and D-; passes if usbHost sees a full-speed
          connect and TinyUSB's enumeration fails
  badlen  a wrong length field: the harness changes bytes 2 and 3
          (wTotalLength) of the configuration descriptor the chip returns
          for TinyUSB's 9-byte request to 0x0400 (1024) on their way from
          usbHost's receive FIFO to TinyUSB, as a device sending that value
          with a good CRC would; passes if TinyUSB's own check fails (its
          ASSERT on wTotalLength against its 256-byte buffer) and it does
          not configure the device
Each case writes sim_build/peers_usb_*/peers_usb_<case>.json and .md (the
transaction trace, the step table and TinyUSB's log).
"""

import ctypes
import json
import os
import time

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, First, RisingEdge, Timer
from cocotb.utils import get_sim_time

import keyerasm
from keyer_tb import Pads, SpiMaster, reset, R_INBOX0, R_OUTBOX0

HERE = os.path.dirname(os.path.abspath(__file__))
FW = os.path.join(HERE, "..", "fw", "usb_hid_keyboard.s")
CASE = os.environ.get("PEERS_USB_CASE", "enum")
GL = os.environ.get("GATES") == "yes"
CLK_PS = 16667                  # the chip at 60 MHz (CLK_HZ below)
CLK_HZ = 60_000_000
HCLK_PS = 20834                 # usbHost's usbClk, 48 MHz -0.0016 % (it wants 48 MHz +-0.25 %)
KEY_EVENT = (0x00, 0x04)        # [modifiers, keycode]: 'a'
# TinyUSB's millisecond clock while the host waits: one host millisecond
# lasts this many simulated microseconds (hcd_sim.c). Its 50 ms bus reset is
# then 200 us of SE0 on the wire (USB 2.0 asks 10 ms or more, TDRST, and a
# device may take 2.5 us as a reset, TDETRST). One exception: after the end
# of a reset the host's clock stands still until usbHost reports the device
# connected again (its connect detection takes about 85 us at low speed
# here), at most 2 ms of simulated time, the length of the wait TinyUSB
# makes then (ENUM_RESET_ROOT_POST_DELAY_MS).
IDLE_US_PER_MS = float(os.environ.get("PEERS_USB_US_PER_MS", "4"))
NAK_WAIT_US = 20                # pause before repeating a NAKed control transaction
INT_NAK_WAIT_US = 100           # ... an interrupt IN
AFTER_REPORT_POLLS = 3          # interrupt INs to run after the first report
MAX_SIM_MS = float(os.environ.get("PEERS_USB_MAX_SIM_MS", "60"))

# usbHost's registers (usbhostslave RTL/include/usbHostControl_h.v,
# wishBoneBus_h.v)
TX_CONTROL, TX_TRANS_TYPE, TX_LINE_CONTROL, TX_SOF_ENABLE = 0x0, 0x1, 0x2, 0x3
TX_ADDR, TX_ENDP, INTERRUPT_STATUS, INTERRUPT_MASK = 0x4, 0x5, 0x8, 0x9
RX_STATUS, RX_PID, RX_CONNECT_STATE = 0xA, 0xB, 0xE
HOST_RX_FIFO, HOST_TX_FIFO, HOST_SLAVE_CONTROL = 0x20, 0x30, 0xE0
FIFO_DATA, FIFO_COUNT_MSB, FIFO_COUNT_LSB, FIFO_CONTROL = 0, 2, 3, 4
SETUP_TRANS, IN_TRANS, OUTDATA0_TRANS, OUTDATA1_TRANS = 0, 1, 2, 3
LINE_LS, LINE_FS, LINE_RESET_LS, LINE_RESET_FS = 0x00, 0x18, 0x04, 0x1C
ST_BITS = ("CRC_ERROR", "BIT_STUFF_ERROR", "RX_OVERFLOW", "RX_TIME_OUT", "NAK", "STALL", "ACK", "DATA1")
ERR_MASK = 0x0F
CONNECT = {0: "disconnected", 1: "low speed", 2: "full speed"}
TUSB_SPEED_FULL, TUSB_SPEED_LOW = 0, 1

REQUESTS = {0: "GET_STATUS", 1: "CLEAR_FEATURE", 3: "SET_FEATURE", 5: "SET_ADDRESS", 6: "GET_DESCRIPTOR",
            7: "SET_DESCRIPTOR", 8: "GET_CONFIGURATION", 9: "SET_CONFIGURATION", 10: "GET_INTERFACE",
            11: "SET_INTERFACE"}
HID_REQUESTS = {1: "GET_REPORT", 2: "GET_IDLE", 3: "GET_PROTOCOL", 9: "SET_REPORT", 10: "SET_IDLE",
                11: "SET_PROTOCOL"}
DESC_TYPES = {1: "device", 2: "configuration", 3: "string", 6: "device qualifier", 0x21: "HID", 0x22: "HID report"}


def request_name(setup):
    bm, req, wv = setup[0], setup[1], setup[2] | setup[3] << 8
    wl = setup[6] | setup[7] << 8
    kind = (bm >> 5) & 3
    if kind == 1:
        name = HID_REQUESTS.get(req, "class request %d" % req)
        if req == 11:
            name += " (%s)" % ("boot" if wv == 0 else "report")
        return name + ", wLength %d" % wl
    name = REQUESTS.get(req, "request %d" % req)
    if req == 6:
        t, i = wv >> 8, wv & 0xFF
        name += " %s%s" % (DESC_TYPES.get(t, "type 0x%02x" % t), " %d" % i if t in (2, 3) else "")
    elif req == 5:
        name += " %d" % wv
    elif req == 9:
        name += " %d" % wv
    return name + ", wLength %d" % wl


def status_str(st):
    return "|".join(n for b, n in enumerate(ST_BITS) if st >> b & 1) or "none"


def firmware_words(path=FW):
    """The keyboard firmware for tile 0, assembled at CLK_HZ: the words up to
    the last one the program uses."""
    with open(path) as f:
        words, _, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": CLK_HZ})
    return keyerasm.to_list(words, 0)


def halt_words():
    words, _, _ = keyerasm.assemble("halt\n")
    return keyerasm.to_list(words, 0)


class Wishbone:
    """Our master on usbHost's 8-bit bus (peers_usb_tb.v wbm_*)."""

    def __init__(self, dut):
        self.dut = dut
        self.accesses = 0

    async def _go(self, we, adr, data=0):
        d = self.dut
        d.wbm_we.value = we
        d.wbm_adr.value = adr
        d.wbm_wdat.value = data
        done = int(d.wbm_done.value)
        d.wbm_go.value = 1 - int(d.wbm_go.value)
        while int(d.wbm_done.value) == done:
            await d.wbm_done.value_change
        self.accesses += 1
        return int(d.wbm_rdat.value)

    async def write(self, adr, data):
        await self._go(1, adr, data)

    async def read(self, adr):
        return await self._go(0, adr)


def patch_wtotallength(host, rx):
    """badlen: the first data packet of GET_DESCRIPTOR configuration with
    wLength 9 gets wTotalLength 0x0400."""
    su = host.setup or []
    if len(su) == 8 and su[0] == 0x80 and su[1] == 6 and su[3] == 2 and su[6] == 9 and len(rx) >= 4 \
            and not getattr(host, "patched_once", False):
        host.patched_once = True
        return rx[:2] + [0x00, 0x04] + rx[4:]
    return rx


class Host:
    """usbHost on the cable, driven by hcd_sim.c's requests."""

    def __init__(self, dut, lib, log):
        self.dut, self.lib, self.log = dut, lib, log
        self.wb = Wishbone(dut)
        self.speed = None
        self.trace = []          # every transaction
        self.setup = None        # the last SETUP's 8 bytes
        self.patch = None        # badlen: f(host, rx) -> rx, on control IN data

    async def init(self):
        wb = self.wb
        await wb.write(HOST_SLAVE_CONTROL, 0x01)            # host mode
        version = await wb.read(HOST_SLAVE_CONTROL + 1)
        await wb.write(TX_SOF_ENABLE, 0)                    # no SOF or keep-alive (see report)
        await wb.write(TX_LINE_CONTROL, LINE_LS)
        await wb.write(INTERRUPT_MASK, 0x01)                # transaction done
        await wb.write(INTERRUPT_STATUS, 0x0F)
        return version

    async def connect_state(self):
        return (await self.wb.read(RX_CONNECT_STATE)) & 3

    def line_normal(self):
        return LINE_FS if self.speed == TUSB_SPEED_FULL else LINE_LS

    async def bus_reset(self, start):
        await self.wb.write(TX_LINE_CONTROL, (LINE_RESET_FS if self.speed == TUSB_SPEED_FULL else LINE_RESET_LS)
                            if start else self.line_normal())

    async def transaction(self, kind, addr, ep, toggle, data, mps):
        """One transaction: returns (result for hcd_sim.c, rx bytes, rx toggle, status)."""
        wb, dut = self.wb, self.dut
        await wb.write(TX_ADDR, addr)
        await wb.write(TX_ENDP, ep)
        ttype = {0: SETUP_TRANS, 1: IN_TRANS, 2: OUTDATA1_TRANS if toggle else OUTDATA0_TRANS}[kind]
        await wb.write(TX_TRANS_TYPE, ttype)
        if kind in (0, 2):
            await wb.write(HOST_TX_FIFO + FIFO_CONTROL, 1)
            for b in data:
                await wb.write(HOST_TX_FIFO + FIFO_DATA, b)
        else:
            await wb.write(HOST_RX_FIFO + FIFO_CONTROL, 1)
        await wb.write(INTERRUPT_STATUS, 0x01)
        t0 = get_sim_time("ns")
        await wb.write(TX_CONTROL, 0x01)
        if not int(dut.host_done_int.value):
            res = await First(RisingEdge(dut.host_done_int), Timer(2, unit="ms"))
            assert int(dut.host_done_int.value), "harness: usbHost never ended the transaction"
        st = await wb.read(RX_STATUS)
        await wb.write(INTERRUPT_STATUS, 0x01)
        rx = []
        if kind == 1 and not st & (ERR_MASK | 0x30):
            n = (await wb.read(HOST_RX_FIFO + FIFO_COUNT_MSB)) << 8
            n |= await wb.read(HOST_RX_FIFO + FIFO_COUNT_LSB)
            for _ in range(n):
                rx.append(await wb.read(HOST_RX_FIFO + FIFO_DATA))
        if st & ERR_MASK:
            result = 3
        elif st & 0x20:
            result = 2
        elif st & 0x10:
            result = 1
        elif kind == 1 or st & 0x40:
            result = 0
        else:
            result = 3                  # SETUP / OUT with no handshake bit at all
        rtog = (st >> 7) & 1
        patched = None
        if kind == 0:
            self.setup = list(data)
        elif kind == 1 and ep == 0 and result == 0 and rx and self.patch is not None:
            new = self.patch(self, rx)
            if new != rx:
                patched = {"from": rx, "to": new}
                rx = new
        self.trace.append({
            "log_from": len(self.log.lines),
            "t_us": round(t0 / 1000.0, 3), "dur_us": round((get_sim_time("ns") - t0) / 1000.0, 3),
            "kind": ("SETUP", "IN", "OUT")[kind], "addr": addr, "ep": ep, "toggle": toggle,
            "sent": list(data) if kind != 1 else [], "status": st, "status_str": status_str(st),
            "rx": rx, "rx_toggle": rtog if kind == 1 else None, "result": result,
            "patched": patched,
        })
        return result, rx, rtog, st


async def start_chip(dut, words, inbox):
    cocotb.start_soon(Clock(dut.clk, CLK_PS, unit="ps", period_high=CLK_PS // 2).start())   # odd: high half shorter
    dut.ena.value = 1
    dut.fault_swap.value = 1 if CASE == "swap" else 0
    dut.fault_crc.value = 1 if CASE == "crc" else 0
    pads = Pads(dut)
    await reset(dut, pads)
    spi = SpiMaster(dut, pads, half=4)
    await spi.load_program(words)
    for b in inbox:
        await spi.write(R_INBOX0, [b])
    await spi.run(0b01)
    return spi


def load_lib():
    path = os.environ["PEERS_USB_LIB"]
    lib = ctypes.CDLL(path)
    lib.glue_x_data.restype = ctypes.POINTER(ctypes.c_uint8)
    lib.glue_buf.restype = ctypes.POINTER(ctypes.c_uint8)
    lib.glue_done.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_uint8), ctypes.c_int]
    lib.glue_advance_ms.argtypes = [ctypes.c_uint32]
    lib.glue_ms.restype = ctypes.c_uint32
    return lib


class TusbLog:
    """TinyUSB's log (glue_printf), one line at a time with the sim time."""

    def __init__(self, lib, dut):
        self.lib, self.dut = lib, dut
        self.buf = ctypes.create_string_buffer(1 << 18)
        self.part = ""
        self.lines = []          # (t_us, text)

    def drain(self):
        n = self.lib.glue_log_read(self.buf, len(self.buf))
        if not n:
            return
        self.part += self.buf.raw[:n].decode("utf-8", "replace").replace("\r", "")
        *done, self.part = self.part.split("\n")
        t = round(get_sim_time("ns") / 1000.0, 3)
        for line in done:
            self.lines.append((t, line))
            self.dut._log.info("TinyUSB| %s", line)

    def has(self, text):
        return any(text in l for _, l in self.lines)


def steps_from(trace, lines):
    """The step table (ours): the bus resets, each control transfer (from
    its SETUP; a SETUP that repeats a failed one is another try of the same
    step) and each interrupt IN, with what the host sent, what came back,
    and TinyUSB's reaction: the lines of its log written between this
    step's first transaction and the next step's ('on EP .. with n bytes:
    OK / STALLED / FAILED', 'Control FAILED', 'Invalid ...', 'ASSERT
    FAILED', 'Enumeration complete ...')."""
    steps = []
    cur = None
    reset_t = None
    for x in trace:
        if x["kind"] == "RESET_START":
            reset_t = x["t_us"]
            continue
        if x["kind"] == "RESET_END":
            steps.append({"what": "bus reset (SE0 %.0f us)" % (x["t_us"] - reset_t), "addr": 0, "setup": None,
                          "data": [], "t_us": reset_t, "attempts": 1, "naks": 0, "outcome": "done",
                          "log_from": x["log_from"]})
            cur = None
            continue
        if x["ep"] == 0 and x["kind"] == "SETUP":
            if cur is not None and cur["setup"] == x["sent"] and cur["addr"] == x["addr"] and cur["outcome"] != "ok" \
                    and not cur["outcome"].startswith("STALL"):
                cur["attempts"] += 1
                cur["data"] = []
            else:
                cur = {"what": request_name(x["sent"]), "addr": x["addr"], "setup": x["sent"], "data": [],
                       "t_us": x["t_us"], "attempts": 1, "naks": 0, "outcome": "?", "log_from": x["log_from"]}
                steps.append(cur)
            cur["outcome"] = "SETUP: " + x["status_str"] if x["result"] == 3 else "SETUP ACK"
            continue
        if x["ep"] == 0:
            if cur is None:
                continue
            dev_to_host = cur["setup"][0] & 0x80
            if x["result"] == 1:
                cur["naks"] += 1
            elif x["result"] == 2:
                cur["outcome"] = "STALL in the %s stage" % ("data" if dev_to_host and x["kind"] == "IN" else "status")
            elif x["result"] == 3:
                cur["outcome"] = "%s: %s" % (x["kind"], x["status_str"])
            elif dev_to_host and x["kind"] == "IN":
                if x.get("dropped"):
                    cur["outcome"] = "IN DATA%d repeated" % x["rx_toggle"]
                else:
                    cur["data"] += x["rx"]
                    cur["outcome"] = "data"
            elif (dev_to_host and x["kind"] == "OUT") or (not dev_to_host and x["kind"] == "IN"):
                cur["outcome"] = "ok" if x["result"] == 0 else cur["outcome"]
            continue
        # interrupt endpoint
        last = steps[-1] if steps else None
        if x["result"] == 0 and x["rx"]:
            steps.append({"what": "interrupt IN EP%d" % x["ep"], "addr": x["addr"], "setup": None,
                          "data": x["rx"], "t_us": x["t_us"], "attempts": 1, "naks": 0,
                          "outcome": "DATA%d, ACK sent" % x["rx_toggle"], "log_from": x["log_from"]})
        elif x["result"] == 1 and last is not None and last["what"].startswith("interrupt IN") and \
                (last["outcome"] == "NAK" or last["data"]):
            last["naks"] += 1
        else:
            steps.append({"what": "interrupt IN EP%d" % x["ep"], "addr": x["addr"], "setup": None, "data": [],
                          "t_us": x["t_us"], "attempts": 1, "naks": 1 if x["result"] == 1 else 0,
                          "outcome": "NAK" if x["result"] == 1 else x["status_str"], "log_from": x["log_from"]})
    keys = ("bytes: OK", "bytes: STALLED", "bytes: FAILED", "Control FAILED", "Invalid", "ASSERT FAILED",
            "Enumeration complete", "is mounted", "HID report", "configured", "zero-length")
    for i, st in enumerate(steps):
        end = steps[i + 1]["log_from"] if i + 1 < len(steps) else len(lines)
        got = [l.strip() for _, l in lines[st["log_from"]:end] if any(k in l for k in keys)]
        st["tinyusb"] = got
    return steps


def write_report(name, info):
    build = os.path.join(HERE, "sim_build", "peers_usb_gl" if GL else "peers_usb_rtl")
    os.makedirs(build, exist_ok=True)
    with open(os.path.join(build, "peers_usb_%s.json" % name), "w") as f:
        json.dump(info, f, indent=1)
    md = ["# peers_usb %s (%s)" % (name, "gate level" if GL else "RTL"), ""]
    for k in ("verdict", "host_version", "connect", "sim_ms", "wall_s", "chip_cycles", "transactions",
              "contention", "crc_flips", "fault", "outbox0"):
        if k in info:
            md.append("- %s: %s" % (k, info[k]))
    md += ["", "| # | t (us) | addr | step | host sent (SETUP) | came back | tries | NAKs | on the wire | TinyUSB |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for i, st in enumerate(info["steps"], 1):
        md.append("| %d | %.1f | %d | %s | %s | %s | %d | %d | %s | %s |" % (
            i, st["t_us"], st["addr"], st["what"],
            " ".join("%02x" % b for b in st["setup"]) if st["setup"] else "-",
            " ".join("%02x" % b for b in st["data"]) or "-", st["attempts"], st["naks"], st["outcome"],
            "; ".join(st.get("tinyusb", [])).replace("|", "/") or "-"))
    md += ["", "## TinyUSB log", "", "```"] + ["%10.1f us  %s" % (t, l) for t, l in info["tinyusb_log"]] + ["```"]
    with open(os.path.join(build, "peers_usb_%s.md" % name), "w") as f:
        f.write("\n".join(md) + "\n")


async def run_case(dut, case):
    wall0 = time.time()
    lib = load_lib()
    tlog = TusbLog(lib, dut)
    fault = None
    if case == "nofw":
        words = halt_words()
        fault = "tile 0 runs a program that is one HALT"
    else:
        words = firmware_words()
    if case == "crc":
        fault = "the last bit cell of each chip data packet inverted on the cable (peers_usb_tb.v fault_crc)"
    elif case == "swap":
        fault = "D+ and D- crossed in the cable (peers_usb_tb.v fault_swap)"
    elif case == "badlen":
        fault = ("wTotalLength of the 9-byte configuration descriptor changed to 0x0400 between usbHost's "
                 "receive FIFO and TinyUSB (test_peers_usb.py patch_wtotallength)")
    dut._log.info("case %s: %d words for tile 0%s", case, len(words), "; fault: " + fault if fault else "")

    # the host's clock and reset; usbHost held in reset while the chip loads
    cocotb.start_soon(Clock(dut.hclk, HCLK_PS, unit="ps").start())
    dut.hrst.value = 1
    spi = await start_chip(dut, words, KEY_EVENT)
    await ClockCycles(dut.hclk, 8)
    dut.hrst.value = 0
    await ClockCycles(dut.hclk, 8)
    t_run_us = get_sim_time("ns") / 1000.0
    host = Host(dut, lib, tlog)
    if case == "badlen":
        host.patch = patch_wtotallength
    version = await host.init()
    dut._log.info("usbHost version register 0x%02x; the chip runs from t = %.1f us", version, t_run_us)

    lib.glue_init()
    tlog.drain()
    attached = False
    after_report = 0
    idle_ms = 0
    verdict = None
    connects = []
    reset_end_us = None
    assert_ms = None
    while True:
        cs = await host.connect_state()
        if not connects or connects[-1][1] != cs:
            connects.append((round(get_sim_time("ns") / 1000.0, 3), cs))
            dut._log.info("usbHost RX_CONNECT_STATE: %s", CONNECT.get(cs, cs))
        if cs:
            speed = TUSB_SPEED_LOW if cs == 1 else TUSB_SPEED_FULL
            if speed != host.speed:
                host.speed = speed
                await host.wb.write(TX_LINE_CONTROL, host.line_normal())
        lib.glue_set_port(1 if cs else 0, host.speed if host.speed is not None else TUSB_SPEED_LOW)
        if cs and not attached:
            lib.glue_attach()
            attached = True
        lib.glue_task()
        tlog.drain()
        op = lib.glue_next()
        if op == 1 or op == 2:
            await host.bus_reset(op == 1)
            if op == 2:
                reset_end_us = get_sim_time("ns") / 1000.0
            dut._log.info("bus reset %s (host ms %d)", "starts: SE0" if op == 1 else "ends", lib.glue_ms())
            host.trace.append({"t_us": round(get_sim_time("ns") / 1000.0, 3), "kind": "RESET_START" if op == 1
                               else "RESET_END", "ep": -1, "log_from": len(tlog.lines)})
            continue
        if op == 3:
            idle_ms = 0
            kind, addr, ep, tog, n = (lib.glue_x(i) for i in range(5))
            mps = lib.glue_x(6)
            data = bytes(lib.glue_x_data()[:n]) if kind != 1 else b""
            result, rx, rtog, st = await host.transaction(kind, addr, ep, tog, data, mps)
            arr = (ctypes.c_uint8 * 64)(*rx[:64])
            code = lib.glue_done(result, len(rx), arr, rtog)
            if code == 2:
                host.trace[-1]["dropped"] = True
                tlog.lines.append((round(get_sim_time("ns") / 1000.0, 3),
                                   "HCD: DATA%d where DATA%d was due; packet dropped, IN repeated" % (rtog, tog)))
            if result == 1:
                await Timer(INT_NAK_WAIT_US if ep else NAK_WAIT_US, unit="us")
                if ep and lib.glue_get(2) > 0:
                    after_report += 1
            if lib.glue_get(2) > 0 and after_report >= AFTER_REPORT_POLLS:
                verdict = "keyboard mounted and the report delivered"
                break
        elif reset_end_us is not None and not cs and get_sim_time("ns") / 1000.0 - reset_end_us < 2000:
            # after a reset the host's clock waits for usbHost to see the
            # device again, at most 2 ms of simulated time (TinyUSB's own wait)
            await Timer(IDLE_US_PER_MS, unit="us")
        else:
            reset_end_us = None
            lib.glue_advance_ms(1)
            idle_ms += 1
            await Timer(IDLE_US_PER_MS, unit="us")
        tlog.drain()
        if tlog.has("Enumeration complete: success = 0"):
            verdict = "TinyUSB: enumeration failed"
            # a few host milliseconds more for its last log lines
            for _ in range(5):
                lib.glue_advance_ms(1)
                lib.glue_task()
            tlog.drain()
            break
        if tlog.has("ASSERT FAILED"):
            if assert_ms is None:
                assert_ms = idle_ms
            elif idle_ms - assert_ms > 50:
                verdict = "TinyUSB: ASSERT FAILED, enumeration stopped"
                break
        if idle_ms > 3000:
            verdict = "the host went idle for 3000 host ms without finishing"
            break
        if get_sim_time("ns") / 1e6 > MAX_SIM_MS:
            verdict = "stopped at the simulation limit, %.0f ms" % MAX_SIM_MS
            break

    # what the firmware put in OUTBOX0 (SET_REPORT's LED byte, if any)
    lv = await spi.levels()
    outbox = (await spi.read(R_OUTBOX0, lv[1])) if lv[1] else []
    tlog.drain()
    try:
        steps = steps_from(host.trace, tlog.lines)
    except Exception as e:                      # keep the raw trace even if the table fails
        dut._log.error("step table: %r", e)
        steps = []
    sim_ms = get_sim_time("ns") / 1e6
    info = {
        "case": case, "gate_level": GL, "verdict": verdict, "fault": fault,
        "host_version": "0x%02x" % version, "connect": [(t, CONNECT.get(c, c)) for t, c in connects],
        "sim_ms": round(sim_ms, 3), "wall_s": round(time.time() - wall0, 1),
        "chip_cycles": int(get_sim_time("ps") // CLK_PS),
        "transactions": sum(1 for x in host.trace if x["ep"] >= 0),
        "contention": int(dut.contention.value), "crc_flips": int(dut.crc_flips.value),
        "outbox0": outbox, "mounted": lib.glue_get(0), "hid_mounted": lib.glue_get(1),
        "hid_protocol": lib.glue_get(7), "reports": lib.glue_get(2),
        "report": list(lib.glue_buf(3)[:lib.glue_get(6)]),
        "device_descriptor": list(lib.glue_buf(0)[:lib.glue_get(3)]),
        "configuration_descriptor": list(lib.glue_buf(1)[:lib.glue_get(4)]),
        "report_descriptor": list(lib.glue_buf(2)[:lib.glue_get(5)]),
        "steps": [{k: v for k, v in s.items() if k != "stages"} for s in steps],
        "trace": host.trace, "tinyusb_log": tlog.lines,
    }
    write_report(case, info)
    for i, s in enumerate(info["steps"], 1):
        dut._log.info("step %d: %s -> %s (%s)", i, s["what"], " ".join("%02x" % b for b in s["data"]) or "-",
                      s["outcome"])
    dut._log.info("verdict: %s; %.2f ms simulated in %.0f s", verdict, sim_ms, info["wall_s"])
    return info


def tusb_failed_with(info, *texts):
    return any(any(t in l for t in texts) for _, l in info["tinyusb_log"])


@cocotb.test(skip=CASE != "enum")
async def test_peers_usb_enum(dut):
    info = await run_case(dut, "enum")
    assert info["contention"] == 0, "both ends drove a line at once"
    assert info["hid_mounted"], "TinyUSB did not mount a HID interface: %s" % info["verdict"]
    assert info["report"] == [KEY_EVENT[0], 0, KEY_EVENT[1], 0, 0, 0, 0, 0], info["report"]


@cocotb.test(skip=CASE != "crc")
async def test_peers_usb_fault_crc(dut):
    info = await run_case(dut, "crc")
    assert info["crc_flips"] > 0, "the fault never fired"
    assert any(x.get("status", 0) & 0x03 for x in info["trace"] if x["ep"] >= 0), \
        "usbHost reported no CRC or bit stuff error"
    assert not info["hid_mounted"] and info["verdict"].startswith("TinyUSB"), info["verdict"]


@cocotb.test(skip=CASE != "nofw")
async def test_peers_usb_fault_nofw(dut):
    info = await run_case(dut, "nofw")
    assert any(x.get("status", 0) & 0x08 for x in info["trace"] if x["ep"] >= 0), "usbHost reported no time-out"
    assert not info["hid_mounted"] and info["verdict"].startswith("TinyUSB"), info["verdict"]


@cocotb.test(skip=CASE != "swap")
async def test_peers_usb_fault_swap(dut):
    info = await run_case(dut, "swap")
    assert any(c == "full speed" for _, c in info["connect"]), "usbHost did not see a full-speed connect"
    assert not info["hid_mounted"] and info["verdict"].startswith("TinyUSB"), info["verdict"]


@cocotb.test(skip=CASE != "badlen")
async def test_peers_usb_fault_badlen(dut):
    info = await run_case(dut, "badlen")
    assert any(x.get("patched") for x in info["trace"] if x["ep"] >= 0), "the fault never fired"
    assert tusb_failed_with(info, "ASSERT FAILED"), "TinyUSB accepted wTotalLength 1024"
    assert not info["mounted"] and not info["hid_mounted"], info["verdict"]
