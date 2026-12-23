"""The PC half of the Keyer host driver (tools/keyerhost.py): what never
runs on the demo board.

- `SimTransport`, the cocotb testbench's transport (test/test_host.py).
- `BridgeTransport` and `SerialTransport`, the Tang Primer 25K build's
  UART-to-SPI bridge (fpga/tangprimer25k).
- Reading a capture: `capture_listing`, `decode_capture` and the protocol
  decoders (docs/CAPTURE.md section 5), `parse_capture`, `capture_report`.
- The PC command line, `_pc_main` (assembles, forwards each command to the
  board with mpremote or runs it over the bridge, decodes captures here).

Import tools/keyerhost.py, not this file: keyerhost re-exports every name
here (a module __getattr__), so `keyerhost.SimTransport`,
`keyerhost.decode_capture`, `from keyerhost import capture_listing` and
`python3 tools/keyerhost.py ...` work as they always did. The split keeps
what the board compiles small: `mpremote mount` makes the board import
tools/keyerhost.py from source, and MicroPython compiles a whole file at
import (docs/FACTS.md T50; the heap it needs is measured in the docstring
of tools/keyerhost.py). Written as one file with keyerhost.py up to
2026-12-21; the code moved unchanged.

SPDX-License-Identifier: Apache-2.0
"""

from keyerhost import (BitBangSPI, CLOCK_HZ, KeyerError, KeyerHost, KeyerTimeout,  # noqa: F401
                       RESET_GUARD, USAGE, _options, command, run_sync)


def uart_unmark(stream):
    """Read fw/uart.s's receive stream, which is marked as termios PARMRK
    marks it: 0xFF 0xFF is a data byte 0xFF, 0xFF 0x00 b a byte b whose stop
    bit was low. Returns (bytes, errors), errors the indexes into bytes of
    the bytes received with a framing error. A trailing incomplete mark is
    left out (read the outbox again for the rest)."""
    out, errors, i, s = [], [], 0, list(stream)
    while i < len(s):
        if s[i] != 0xFF:
            out.append(s[i])
            i += 1
        elif i + 1 < len(s) and s[i + 1] == 0xFF:
            out.append(0xFF)
            i += 2
        elif i + 2 < len(s) and s[i + 1] == 0x00:
            errors.append(len(out))
            out.append(s[i + 2])
            i += 3
        elif i + 1 < len(s) and s[i + 1] not in (0x00, 0xFF):
            raise ValueError("uart_unmark: 0xFF then 0x%02X at %d" % (s[i + 1], i))
        else:
            break
    return out, errors


class SimTransport:
    """The cocotb testbench (test/tb.v): SCK, MOSI, CS_n are ui_in[0..2],
    MISO is uo_out[0]. `pads` is test/keyer_tb.py's Pads, which owns ui_in so
    that the firmware inputs ui[3..7] are preserved. half = half an SCK
    period in core clocks (4 is the chip's limit)."""

    def __init__(self, dut, pads, half=4):
        from cocotb.triggers import ClockCycles
        self.dut, self.pads, self._cc = dut, pads, ClockCycles
        self._sck, self._mosi, self._csn = 0, 0, 1
        self.half_cycles = half
        self.spi = BitBangSPI(self._set_sck, self._set_mosi, self._set_csn, self._get_miso, self._half)

    def _flush(self):
        self.pads.set_spi(self._sck, self._mosi, self._csn)

    def _set_sck(self, v):
        self._sck = v
        self._flush()

    def _set_mosi(self, v):
        self._mosi = v
        self._flush()

    def _set_csn(self, v):
        self._csn = v
        self._flush()

    def _get_miso(self):
        return int(self.dut.uo_out.value[0])      # only MISO; an X here at a sampling edge is an error

    async def _half(self):
        await self._cc(self.dut.clk, self.half_cycles)

    async def xfer(self, cmd, data):
        if int(self.dut.rst_n.value) == 0:        # a reset this transport did not make
            await self._cc(self.dut.clk, 1)       # (a release written in this very time step shows a cycle later)
            if int(self.dut.rst_n.value) == 0:
                raise KeyerError("host transaction while reset is asserted")
        return await self.spi.xfer(cmd, data)

    async def idle(self, cycles):
        await self._cc(self.dut.clk, max(1, cycles))

    async def reset(self, cycles=5):
        """Hard reset with the SPI pins parked: CS_n is high from at least
        four core clocks before rst_n falls until four after it rises."""
        self.spi.park()
        self.spi.in_reset = True
        await self._cc(self.dut.clk, RESET_GUARD)
        self.dut.rst_n.value = 0
        await self._cc(self.dut.clk, max(RESET_GUARD, cycles))
        self.dut.rst_n.value = 1
        await self._cc(self.dut.clk, RESET_GUARD)
        self.spi.in_reset = False


# ---- the UART-to-SPI bridge of the FPGA build (fpga/tangprimer25k) -------------

BRIDGE_XFER, BRIDGE_RESET, BRIDGE_ID = 0x58, 0x52, 0x49      # 'X', 'R', 'I'
BRIDGE_XFER_ACK, BRIDGE_RESET_ACK = 0x78, 0x72               # 'x', 'r'
BRIDGE_MAX = 0xFFFF                                          # data bytes in one transaction
# The host lets at most BRIDGE_WINDOW request bytes go unanswered, sent
# BRIDGE_CHUNK at a time: the Dock's USB-serial debugger drops bytes from a
# long burst (one 84-byte write lost 15 on the bench; BUGS 82), and the
# bridge answers every byte after the length, so its answers pace the host.
# Bench, 2026-12-14: single writes of up to 64 bytes all arrived, 80 did
# not; 2000 batches of 48 request bytes (window 48) came back with every
# byte right, each in one round trip (6.0 ms median). tools/song.py
# needs 48: two full inbox writes and a levels read in one round trip.
BRIDGE_WINDOW = 48
BRIDGE_CHUNK = 16


def bridge_xfer_request(cmd, data):
    """The bytes that ask the bridge for one SPI transaction: 'X', the data
    length (little-endian, 16 bits), the command byte, the data bytes
    (fpga/tangprimer25k/keyer_uart_spi_bridge.v)."""
    n = len(data)
    if n > BRIDGE_MAX:
        raise KeyerError("bridge transaction of %d data bytes (at most %d)" % (n, BRIDGE_MAX))
    return bytes([BRIDGE_XFER, n & 0xFF, n >> 8, cmd & 0xFF] + [b & 0xFF for b in data])


def bridge_xfer_reply(reply, n):
    """The MISO bytes of a transaction from the bridge's answer: 'x', then
    one byte per data byte."""
    reply = bytes(reply)
    if len(reply) != n + 1 or reply[0] != BRIDGE_XFER_ACK:
        raise KeyerError("bridge answered %r to a %d-byte transaction" % (reply[:8], n))
    return list(reply[1:])


class BridgeTransport:
    """The chip behind the FPGA build's UART-to-SPI bridge. `send(data)` and
    `recv(n)` are coroutines that move bytes over the serial link; `recv`
    returns exactly n bytes or raises KeyerTimeout. `wait_us(us)` waits in
    real (or simulated) time. SerialTransport and the cocotb test in
    fpga/tangprimer25k/test_bridge.py provide them. The bridge itself keeps
    CS_n high around the chip reset it makes on 'R' (SEMANTICS 10.1), and
    only starts a transaction between resets, so the rules the other
    transports enforce in software hold by construction here."""

    def __init__(self, send, recv, wait_us, clock_hz=CLOCK_HZ):
        self._send, self._recv, self._wait_us, self.clock_hz = send, recv, wait_us, clock_hz

    async def xfer(self, cmd, data):
        return (await self.xfer_batch([(cmd, data)]))[0]

    async def xfer_batch(self, ops):
        """Several transactions [(cmd, data)] in one stream, so they cost one
        round trip of the serial link, not one each. Returns their MISO bytes.
        At most BRIDGE_WINDOW request bytes are ever in flight (BUGS 82): a
        byte counts as arrived once the bridge has answered it or a later
        byte ('X' and the length are answered by the 'x' that follows)."""
        req, answers = bytearray(), []           # answers: index of each answered byte
        for cmd, data in ops:
            r = bridge_xfer_request(cmd, data)
            answers += range(len(req) + 3, len(req) + len(r))
            req += r
        reply = bytearray()
        sent = 0
        while sent < len(req):
            k = min(BRIDGE_CHUNK, len(req) - sent)
            # bytes up to the last answered one have reached the bridge
            done = answers[len(reply) - 1] + 1 if reply else 0
            while sent + k - done > BRIDGE_WINDOW:
                reply += bytes(await self._recv(1))
                done = answers[len(reply) - 1] + 1
            await self._send(bytes(req[sent:sent + k]))
            sent += k
        reply += bytes(await self._recv(len(answers) - len(reply)))
        out, i = [], 0
        for cmd, data in ops:
            out.append(bridge_xfer_reply(reply[i:i + len(data) + 1], len(data)))
            i += len(data) + 1
        return out

    async def reset(self):
        await self._send(bytes([BRIDGE_RESET]))
        r = await self._recv(1)
        if bytes(r) != bytes([BRIDGE_RESET_ACK]):
            raise KeyerError("bridge answered %r to a reset" % (bytes(r),))

    async def identify(self):
        """(version, flags) of the bridge; flags bit 0: an answer byte was
        dropped, bit 1: a byte that is not a command arrived. Clears them."""
        await self._send(bytes([BRIDGE_ID]))
        r = bytes(await self._recv(4))
        if r[:2] != b"KB":
            raise KeyerError("no Keyer bridge: identify answered %r" % (r,))
        return r[2], r[3]

    async def idle(self, cycles):
        await self._wait_us(max(1, (cycles * 1000000) // self.clock_hz))


class SerialTransport(BridgeTransport):
    """The Tang Primer 25K Dock from a PC: the bridge on the Dock's USB
    serial port (pyserial; `pip install pyserial`). port: e.g.
    /dev/cu.usbserial-XXXX on macOS (the second of the debugger's two
    ports). The bitstream fixes the rate at 115200 baud, 8N1."""

    def __init__(self, port, baud=115200, timeout=2.0, clock_hz=CLOCK_HZ):
        import serial
        import time
        self.ser = serial.Serial(port, baud, timeout=timeout)
        self.ser.reset_input_buffer()
        self._time = time

        async def send(data):
            self.ser.write(data)

        async def recv(n):
            got = self.ser.read(n)
            if len(got) != n:
                raise KeyerTimeout("bridge: %d of %d bytes before the timeout" % (len(got), n))
            return got

        async def wait_us(us):
            self._time.sleep(us / 1e6)

        BridgeTransport.__init__(self, send, recv, wait_us, clock_hz)

    def close(self):
        self.ser.close()


# ---- reading a capture: listing and protocol decoders (docs/CAPTURE.md section 5) ----
# Pure functions of the entries as KeyerHost.capture_read() returns them; no
# chip needed. The decoders import tools/protomodels*.py inside the functions,
# so the board can import this file without them (it forwards the entries to
# the PC, which decodes; see _pc_main).

IDLE_DELTA = 4095


_MODEL_PORTS = {}       # name -> factory(clock_hz): transports a rehearsal registers


def register_model_port(name, factory):
    """Make `open_serial("model:NAME", clock_hz)` return factory(clock_hz),
    a transport on a golden model (tools/test_bench_rehearsal.py rehearses
    the bench commands this way); factory None removes it."""
    if factory is None:
        _MODEL_PORTS.pop(name, None)
    else:
        _MODEL_PORTS[name] = factory


def open_serial(port, clock_hz=CLOCK_HZ):
    """The transport behind `--serial PORT`: SerialTransport(port) for a
    real port; for a port named model:NAME, the transport registered under
    NAME (register_model_port). The bench tools open the chip with this."""
    if port.startswith("model:"):
        if port[6:] not in _MODEL_PORTS:
            raise KeyerError("no model registered as %r" % port)
        return _MODEL_PORTS[port[6:]](clock_hz)
    return SerialTransport(port, clock_hz=clock_hz)


def entries_from_wave(levels):
    """The entries the capture engine records for a waveform (SEMANTICS 14.3,
    14.4) with a buffer that never fills: `levels` are the masked group
    nibbles of consecutive cycles, levels[0] being the trigger cycle. The
    inverse of expand_capture()."""
    entries = []
    if not levels:
        return entries
    last = levels[0] & 0xF
    entries.append((0, last))
    d = 1                                   # cap_dt: cycles since the last entry
    for v in levels[1:]:
        v &= 0xF
        if v != last:
            entries.append((d, v))
            last, d = v, 1
        elif d == IDLE_DELTA:
            entries.append((IDLE_DELTA, last))
            d = 1
        else:
            d += 1
    return entries


def capture_cycles(entries):
    """The cycle of every entry, counted from the trigger (entry 0)."""
    out, c = [], 0
    for k, (d, _) in enumerate(entries):
        if k:
            c += max(d, 1)
        out.append(c)
    return out


def expand_capture(entries, group, tail=0):
    """Per-cycle 24-bit pad vectors from the trigger cycle (index 0) to the
    last entry, then `tail` more cycles of the last level: entry k holds
    from delta_k cycles after entry k-1 (a delta of 0 after the first entry,
    which the engine never records, counts as 1, as in replay). The nibble
    sits at pins 4*group .. 4*group+3, so decoders take real pin numbers."""
    shift = 4 * group
    out = []
    for k, (d, p) in enumerate(entries):
        if k:
            out.extend([out[-1]] * (max(d, 1) - 1))
        out.append((p & 0xF) << shift)
    if out and tail > 0:
        out.extend([out[-1]] * tail)
    return out


def _pin_label(group, bit, names):
    lab = "p%d" % (4 * group + bit)
    if names and bit in names:
        lab += "=" + names[bit]
    return lab


def capture_listing(entries, group, clock_hz=None, names=None, mask=0xF):
    """A timing listing: a header (group, entries, duration), then one line
    per entry: index, cycle since the trigger, time in us (with clock_hz),
    delta, the four bits under their pin numbers (and `names`, a dict
    bit -> label; bits outside the watch `mask` print as -), and what
    changed from the previous entry. Idle entries say "idle"."""
    cyc = capture_cycles(entries)
    total = cyc[-1] if cyc else 0
    head = "capture: group %d (pins %d-%d), %d entries, %d cycles" % (
        group, 4 * group, 4 * group + 3, len(entries), total)
    if clock_hz:
        head += " = %.3f us at %.6g MHz" % (total * 1e6 / clock_hz, clock_hz / 1e6)
    labels = [_pin_label(group, b, names) for b in (3, 2, 1, 0)]
    cols = "  idx    cycle " + ("        us " if clock_hz else "") + "delta  " + " ".join(labels) + "  change"
    lines = [head, cols]
    prev = None
    for k, (d, p) in enumerate(entries):
        s = "%5d %8d " % (k, cyc[k])
        if clock_hz:
            s += "%10.3f " % (cyc[k] * 1e6 / clock_hz)
        s += "%5d  " % d
        bits = []
        for lab, b in zip(labels, (3, 2, 1, 0)):
            v = str((p >> b) & 1) if (mask >> b) & 1 else "-"
            bits.append(" " * (len(lab) - len(v)) + v)       # (MicroPython has no rjust)
        s += " ".join(bits) + "  "
        if prev is None:
            s += "trigger"
        elif d == IDLE_DELTA and p == prev:
            s += "idle"
        else:
            ch = []
            for b in (3, 2, 1, 0):
                if ((p ^ prev) >> b) & 1:
                    nm = names[b] if names and b in names else "p%d" % (4 * group + b)
                    ch.append("%s %s" % (nm, "rise" if (p >> b) & 1 else "fall"))
            s += ", ".join(ch)
        lines.append(s.rstrip())
        prev = p
    return "\n".join(lines)


class _Probe:
    """What an on_cycle() decoder needs from a machine: pad(), cycle, and
    ext_ui / ext_uio (writes are ignored: nothing is driven back)."""

    def __init__(self):
        self.cycle, self.v, self.ext_ui, self.ext_uio = 0, 0, 0, 0xFF

    def pad(self):
        return self.v


def _feed(models, wave, initial):
    m = _Probe()
    if initial is not None:
        m.cycle, m.v = -1, initial
        for mod in models:
            mod.on_cycle(m)
    for c, v in enumerate(wave):
        m.cycle, m.v = c, v
        for mod in models:
            mod.on_cycle(m)


# per protocol: the bit parameters (bit inside the nibble) with their defaults,
# the other parameters, and the level of the group before the trigger that the
# decoder assumes unless `initial` is given (a function of the bit parameters)
DECODERS = {
    "uart": ({"bit": 2}, ("period", "baud"), lambda b: 1 << b["bit"]),
    "spi": ({"sck": 0, "mosi": 1, "csn": 2, "miso": None}, (), lambda b: 1 << b["csn"]),
    "i2c": ({"scl": 2, "sda": 3}, (), lambda b: (1 << b["scl"]) | (1 << b["sda"])),
    "usb": ({"dp": 0, "dm": 1}, ("bit_cycles",), lambda b: 1 << b["dm"]),
    "manchester": ({"p": 0, "n": 1}, ("clk_ns",), lambda b: 0),
}


def _pad(text, width):
    return text + " " * (width - len(text))


def _at(c, clock_hz):
    if clock_hz:
        return "@%d (%.3f us)" % (c, c * 1e6 / clock_hz)
    return "@%d" % c


def decode_capture(entries, group, proto, clock_hz=None, initial=None, tail=None, **params):
    """Decode a capture of one pin group. Returns (result, text): result is a
    dict ("proto", "errors" and per-protocol records), text a rendering.

    Bit parameters are positions inside the group's nibble (0..3); periods
    are in core cycles. `initial` is the nibble in the cycle before the
    trigger (the capture starts at the trigger, so a decoder that needs an
    edge to start, such as a START condition or a CS_n fall, would miss the
    first one); by default the protocol's idle level. `tail` is how many
    cycles the last level is held after the last entry: the entries do not
    say how long it lasted (the capture ended some time later), so the
    default is per protocol, enough to finish a final UART character (11
    bit periods) or USB packet (2 bit times), 1 cycle otherwise.

      uart        bit (2), period or baud (needs clock_hz): 8N1 bytes
      spi         sck (0), mosi (1), csn (2), miso (none): mode 0 frames
      i2c         scl (2), sda (3): transfers with ACK bits
      usb         dp (0), dm (1), bit_cycles (32): low-speed packets
      manchester  p (0), n (1), clk_ns (25.0): 10BASE-T link pulses, frames
    """
    if proto not in DECODERS:
        raise KeyerError("unknown protocol %r (one of %s)" % (proto, ", ".join(sorted(DECODERS))))
    bitdefs, others, idle = DECODERS[proto]
    bits = {}
    for k, v in bitdefs.items():
        bits[k] = params.pop(k, v)
    for k in params:
        if k not in others:
            raise KeyerError("%s: unknown parameter %r (bits %s; other %s)" % (
                proto, k, ", ".join(sorted(bitdefs)), ", ".join(others) or "none"))
    for k, v in bits.items():
        if v is not None and not (isinstance(v, int) and 0 <= v <= 3):
            raise KeyerError("%s: %s = %r is not a bit of the nibble (0..3)" % (proto, k, v))
    pin = dict((k, None if v is None else 4 * group + v) for k, v in bits.items())
    if initial is None:
        initial = idle(bits)
    init_pad = (initial & 0xF) << (4 * group)
    where = ", ".join("%s bit %d = pin %d" % ("line" if k == "bit" else k, bits[k], pin[k])
                      for k in bitdefs if bits[k] is not None)
    if proto == "uart":
        return _decode_uart(entries, group, pin, where, init_pad, tail, clock_hz, params)
    if proto == "spi":
        return _decode_spi(entries, group, pin, where, init_pad, tail, clock_hz)
    if proto == "i2c":
        return _decode_i2c(entries, group, pin, where, init_pad, tail, clock_hz)
    if proto == "usb":
        return _decode_usb(entries, group, bits, where, tail, clock_hz, params)
    return _decode_manchester(entries, group, pin, where, init_pad, tail, clock_hz, params)


def _errors_text(errors, clock_hz):
    out = []
    for e in errors:
        kind, cyc, detail = (tuple(e) + (None, None))[:3]
        s = "  error: %s" % kind
        if isinstance(cyc, (int, float)):
            s += " " + _at(int(cyc), clock_hz)
        if detail is not None:
            s += " (%s)" % (detail,)
        out.append(s)
    return out


def _decode_uart(entries, group, pin, where, init_pad, tail, clock_hz, params):
    import protomodels as pm
    if "period" in params:
        period = params["period"]
    elif "baud" in params and clock_hz:
        period = float(clock_hz) / params["baud"]
    else:
        raise KeyerError("uart: give period (cycles per bit), or baud and the clock")
    dec = pm.UartDecoder(pin["bit"], period)
    # the last level held for a whole character: a byte whose last edge is
    # inside it (0xF0: bit 4 rises, then nothing) still reaches its stop bit
    wave = expand_capture(entries, group, int(11 * period) + 2 if tail is None else tail)
    _feed([dec], wave, init_pad)
    res = {"proto": "uart", "bytes": list(dec.bytes), "starts": list(dec.starts),
           "errors": list(dec.errors), "period": period}
    lines = ["uart (%s; %s cycles per bit, 8N1): %d bytes, %d errors" % (
        where, ("%.2f" % period).rstrip("0").rstrip("."), len(dec.bytes), len(dec.errors))]
    for c, b in zip(dec.starts, dec.bytes):
        lines.append("  %s %02X %s" % (_at(c, clock_hz), b, repr(chr(b)) if 32 <= b < 127 else ""))
    lines += _errors_text(dec.errors, clock_hz)
    return res, "\n".join(s.rstrip() for s in lines)


def _decode_spi(entries, group, pin, where, init_pad, tail, clock_hz):
    import protomodels as pm
    wave = expand_capture(entries, group, 1 if tail is None else tail)
    mosi = pm.SpiSlaveModel(pin["sck"], pin["mosi"], pin["csn"], 0, [])
    models = [mosi]
    miso = None
    if pin["miso"] is not None:
        miso = pm.SpiSlaveModel(pin["sck"], pin["miso"], pin["csn"], 0, [])   # mode 0: sampled alike
        models.append(miso)
    _feed(models, wave, init_pad)
    starts, prev = [], (init_pad >> pin["csn"]) & 1
    for c, v in enumerate(wave):
        cs = (v >> pin["csn"]) & 1
        if prev == 1 and cs == 0:
            starts.append(c)
        prev = cs
    res = {"proto": "spi", "mosi": [list(f) for f in mosi.frames],
           "miso": [list(f) for f in miso.frames] if miso else None,
           "starts": starts, "errors": list(mosi.errors)}
    lines = ["spi (%s; mode 0): %d frames, %d errors" % (where, len(mosi.frames), len(mosi.errors))]
    for i, f in enumerate(mosi.frames):
        s = "  %s MOSI %s" % (_at(starts[i], clock_hz) if i < len(starts) else "", " ".join("%02X" % b for b in f))
        if miso:
            s += " | MISO " + " ".join("%02X" % b for b in miso.frames[i])
        lines.append(s)
    lines += _errors_text(mosi.errors, clock_hz)
    return res, "\n".join(s.rstrip() for s in lines)


def _decode_i2c(entries, group, pin, where, init_pad, tail, clock_hz):
    import protomodels as pm
    dec = pm.I2cDecoder(pin["scl"], pin["sda"])
    _feed([dec], expand_capture(entries, group, 1 if tail is None else tail), init_pad)
    dec.finish()
    res = {"proto": "i2c", "transfers": list(dec.transfers), "events": list(dec.events),
           "errors": list(dec.errors)}
    lines = ["i2c (%s): %d transfers, %d errors" % (where, len(dec.transfers), len(dec.errors))]
    w = 22 if clock_hz else 8
    k = 0
    for kind, c, _ in dec.events:                # in bus order: a line per START and per STOP
        if kind == "stop":
            lines.append("  %s STOP" % _pad(_at(c, clock_hz), w))
        elif kind in ("start", "restart"):
            _, addr, rw, ack, data, _ = dec.transfers[k]
            k += 1
            s = "  %s %s" % (_pad(_at(c, clock_hz), w), _pad(kind.upper(), 7))
            if addr is not None:
                s += " 0x%02X %s %s" % (addr, "R" if rw else "W", "NACK" if ack else "ACK")
                if data:
                    s += " : " + ", ".join("%02X %s" % (b, "NACK" if a else "ACK") for b, a in data)
            lines.append(s)
    lines += _errors_text(dec.errors, clock_hz)
    return res, "\n".join(s.rstrip() for s in lines)


def _decode_usb(entries, group, bits, where, tail, clock_hz, params):
    import protomodels_usb_host as uh
    T = params.get("bit_cycles", 32)
    names = {(0, 1): uh.J, (1, 0): uh.K, (0, 0): uh.SE0, (1, 1): uh.SE1}

    def state(nib):
        return names[((nib >> bits["dp"]) & 1, (nib >> bits["dm"]) & 1)]

    # runs [state, first cycle, length] of the line state; the last level is
    # held for `tail` cycles (default two bit times, so a final EOP ends in J)
    cyc = capture_cycles(entries)
    end = (cyc[-1] if cyc else 0) + (2 * T if tail is None else tail)
    runs = []
    for (d, p), c in zip(entries, cyc):
        s = state(p)
        if runs and runs[-1][0] == s:
            continue
        if runs:
            runs[-1][2] = c - runs[-1][1]
        runs.append([s, c, 0])
    if runs:
        runs[-1][2] = end - runs[-1][1] + 1
    host = uh.UsbLsHost(bit_cycles=T, dp=0, dm=1, seed=None, keepalive_bits=None)
    host_pids = ("OUT", "IN", "SOF", "SETUP", "PRE")
    packets, events, errors = [], [], []
    i = 0
    while i < len(runs):
        s, c, n = runs[i]
        if s == uh.SE0:                         # not the end of a packet (those are taken below)
            events.append(("keep-alive" if n <= 3 * T else "reset", c, n))
        if s != uh.K:
            i += 1
            continue
        j = i
        while j < len(runs) and runs[j][0] != uh.SE0:
            j += 1
        prun = [list(r) for r in runs[i:j + 1]]
        after = runs[j + 1][0] if j + 1 < len(runs) else None     # None: the capture ends inside it
        pkt = uh.Packet(c)
        host.cycle = c                          # errors are reported at the packet's start
        n0 = len(host.errors)
        # Offline there is no request to answer: the reference is placed four
        # bit times before the packet, inside the 2..6.5 window, so the
        # "response early/late" check cannot fire; any such error and the
        # delay are dropped from the result. Host packets (tokens, PRE) are
        # legal on a bus capture: _analyse's "a device does not send" error
        # is dropped for them and their CRC-5 checked here instead.
        host._analyse(pkt, prun, after, c - 4 * T)
        name = pkt.name
        perr = []
        for kind, ec, detail in host.errors[n0:]:
            if kind in ("response early", "response late"):
                continue
            if kind == "pid" and name in host_pids and str(detail).startswith("a device does not send"):
                continue
            perr.append((kind, ec, detail))
        rec = {"cycle": c, "pid": name, "bytes": list(pkt.bytes), "crc": None, "errors": perr}
        if name in ("OUT", "IN", "SETUP", "SOF"):
            if len(pkt.bytes) != 3:
                perr.append(("length", c, "token of %d bytes" % len(pkt.bytes)))
            else:
                v = pkt.bytes[1] | pkt.bytes[2] << 8
                ok = uh.crc5([(v >> k) & 1 for k in range(11)]) == v >> 11
                rec["crc"] = "ok" if ok else "bad"
                if not ok:
                    perr.append(("crc5", c, "CRC-5 0x%02X" % (v >> 11)))
                if name == "SOF":
                    rec["frame"] = v & 0x7FF
                else:
                    rec["addr"], rec["ep"] = v & 0x7F, (v >> 7) & 0xF
        elif name in ("DATA0", "DATA1") and len(pkt.bytes) >= 3:
            rec["payload"] = list(pkt.payload)
            rec["crc"] = "bad" if any(e[0] == "crc16" for e in perr) else "ok"
        packets.append(rec)
        errors += perr
        i = j + 1
    res = {"proto": "usb", "packets": packets, "events": events, "errors": errors}
    lines = ["usb low speed (%s; %d cycles per bit; J = D+ 0, D- 1): %d packets, %d errors" % (
        where, T, len(packets), len(errors))]
    w = 22 if clock_hz else 8
    for kind, c, n in events:
        lines.append("  %s %s (SE0 for %d cycles)" % (_pad(_at(c, clock_hz), w), kind, n))
    for p in packets:
        s = "  %s %s" % (_pad(_at(p["cycle"], clock_hz), w), _pad(p["pid"], 6))
        if "addr" in p:
            s += " addr %d ep %d" % (p["addr"], p["ep"])
        if "frame" in p:
            s += " frame %d" % p["frame"]
        if "payload" in p:
            s += " " + (" ".join("%02X" % b for b in p["payload"]) or "(empty)")
        if p["crc"]:
            s += "  crc %s" % p["crc"]
        lines.append(s)
        lines += _errors_text(p["errors"], clock_hz)
    return res, "\n".join(s.rstrip() for s in lines)


def _decode_manchester(entries, group, pin, where, init_pad, tail, clock_hz, params):
    import protomodels_eth_10bt as eth
    clk_ns = float(params.get("clk_ns", 25.0))
    rx = eth.Eth10BTReceiver(tx_p=pin["p"], tx_n=pin["n"], clk_ns=clk_ns)
    wave = expand_capture(entries, group, 1 if tail is None else tail)
    pp, pn = pin["p"], pin["n"]
    rx.sample(-1, (init_pad >> pp) & 1, (init_pad >> pn) & 1)
    for c, v in enumerate(wave):
        rx.sample(c, (v >> pp) & 1, (v >> pn) & 1)
    rx.finish()
    frames = []
    for f in rx.frames:
        frames.append({"start_ns": f.start, "bits": len(f.bits), "bytes": len(f.bytes),
                       "dst": f.dst, "src": f.src, "type": f.type,
                       "payload_len": len(f.payload) if f.dst is not None else None,
                       "fcs_ok": f.fcs_ok, "errors": list(f.errors)})
    res = {"proto": "manchester", "pulses": list(rx.pulses), "frames": frames, "errors": list(rx.errors)}
    lines = ["10base-t (%s; %.6g ns per cycle): %d link pulses, %d frames, %d errors" % (
        where, clk_ns, len(rx.pulses), len(frames), len(rx.errors))]
    for start, width, level in rx.pulses:
        lines.append("  @%.3f us  link pulse %s, %.0f ns" % (start / 1000.0, "+" if level > 0 else "-", width))
    for f in frames:
        s = "  @%.3f us  frame, %d bits" % (f["start_ns"] / 1000.0, f["bits"])
        if f["dst"] is not None:
            s += ": dst %s src %s type 0x%04X, %d payload bytes, FCS %s" % (
                ":".join("%02X" % b for b in f["dst"]), ":".join("%02X" % b for b in f["src"]),
                f["type"], f["payload_len"], "ok" if f["fcs_ok"] else "bad")
        lines.append(s)
    for kind, t, detail in rx.errors:
        lines.append("  error: %s @%.3f us%s" % (kind, t / 1000.0, " (%s)" % detail if detail else ""))
    return res, "\n".join(s.rstrip() for s in lines)


def parse_capture(text):
    """(entries, group, mask) from the text of `capture read` (or of
    `drain`, which has no header: group and mask are then None)."""
    entries, group, mask = [], None, None
    for line in text.splitlines():
        f = line.split()
        if not f:
            continue
        if f[0] == "#":
            if "group" in f:
                group = int(f[f.index("group") + 1])
            if "mask" in f:
                mask = int(f[f.index("mask") + 1], 16)
            continue
        if len(f) != 2:
            raise KeyerError("not a capture entry: %r" % line)
        entries.append((int(f[0]), int(f[1], 16)))
    return entries, group, mask


def capture_report(sub, args, entries, group, mask=0xF):
    """`capture listing ...` or `capture decode PROTO ...` on entries already
    read (the chip is not touched): returns the text. `args` are the words
    after the subcommand; positional words (BASE) are ignored here."""
    pos, opts = _options(args)
    if "group" in opts:
        group = opts.pop("group")
    clock = opts.pop("clock", None)
    if sub == "listing":
        names = None
        if "names" in opts:
            names = {}
            for item in str(opts.pop("names")).split(","):
                b, _, n = item.partition("=")
                names[int(b)] = n
        if opts:
            raise KeyerError("capture listing: unknown option(s) %s" % ", ".join("--" + k for k in opts))
        return capture_listing(entries, group, clock_hz=clock, names=names, mask=mask)
    if not pos:
        raise KeyerError("capture decode PROTO: one of %s" % ", ".join(sorted(DECODERS)))
    proto = pos[0]
    warn = []
    if proto in DECODERS:
        for k, v in DECODERS[proto][0].items():
            b = opts.get(k, v)
            if isinstance(b, int) and 0 <= b <= 3 and not (mask >> b) & 1:
                warn.append("warning: %s (bit %d) is outside the watch mask %X: it reads 0" % (k, b, mask))
    _, text = decode_capture(entries, group, proto, clock_hz=clock, **opts)
    return "\n".join(warn + [text])


def _pc_assemble(path, symbols):
    import keyerasm
    with open(path) as f:
        words, _, _ = keyerasm.assemble(f.read(), symbols=symbols)
    return keyerasm.to_list(words, size=max(words) + 1)


def _pc_main(argv, call=None):
    """On a PC: assemble if needed and forward the command to the board with
    mpremote (pip install mpremote), which mounts tools/ so that the board
    imports this very file. `capture listing` and `capture decode` run here:
    the entries come from the board's `capture read` (or from --file F) and
    are decoded on the PC. `call(argv, capture)` runs one board command
    (tests replace it); it returns (exit status, output if capture)."""
    import os
    import subprocess
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    port = serial_port = None
    if argv and argv[0] == "--port":
        port, argv = argv[1], argv[2:]
    elif argv and argv[0] == "--serial":
        serial_port, argv = argv[1], argv[2:]
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0

    def board(av, capture=False):
        # "resume": no soft reset of the board's interpreter, so the transport
        # made by the first command (which reset the chip) is reused
        cmd = ["mpremote"] + (["connect", port] if port else []) + \
              ["resume", "mount", here, "exec", "import keyerhost; keyerhost.main(%r)" % (av,)]
        try:
            if capture:
                p = subprocess.run(cmd, stdout=subprocess.PIPE, universal_newlines=True)
                return p.returncode, p.stdout
            return subprocess.call(cmd), None
        except FileNotFoundError:
            print("mpremote not found: pip install mpremote, or copy tools/keyerhost.py to the board and "
                  "call keyerhost.main(%r) at its prompt" % (av,))
            return 1, None

    link = []

    def serial(av, capture=False):
        # the FPGA build: the commands run here, over the bridge on the serial port
        try:
            if not link:
                link.append(open_serial(serial_port))
            out, st = run_sync(command(KeyerHost(link[0]), av)), 0
        except ImportError:
            out, st = "pyserial not found: pip install pyserial", 1
        except KeyerError as e:
            out, st = str(e), 1
        if capture:
            return st, out
        print(out)
        return st, None

    call = call or (serial if serial_port else board)
    if argv[0] == "--core":
        if len(argv) < 3:
            print("--core K COMMAND ...")
            return 2
        core, argv, inner = argv[:2], argv[2:], call

        def call(av, capture=False):
            return inner(core + av, capture)
    if argv[0] == "load" and len(argv) >= 2 and not all(c in "0123456789abcdefABCDEF" for c in argv[1]):
        path, symbols, rest = argv[1], {}, argv[2:]
        while rest:
            d = rest.pop(0)
            if d == "-D" and rest:
                d = "-D" + rest.pop(0)
            if not d.startswith("-D") or "=" not in d:
                print("load FILE.s [-D NAME=VALUE ...]: unexpected %r" % d)
                return 2
            k, _, v = d[2:].partition("=")
            symbols[k.strip()] = int(v, 0)
        if path.endswith(".s"):
            words = _pc_assemble(path, symbols)
        else:
            with open(path) as f:
                words = [int(x, 16) for x in f.read().split()]
        argv = ["load"] + ["%04X" % w for w in words]
    if argv[0] == "capture" and len(argv) > 1 and argv[1] in ("read", "listing", "decode"):
        sub, args = argv[1], list(argv[2:])
        save = path = None
        if "--save" in args:
            k = args.index("--save")
            save = args[k + 1]
            del args[k:k + 2]
        if "--file" in args:
            k = args.index("--file")
            path = args[k + 1]
            del args[k:k + 2]
        if sub == "read" and save is None:
            return call(["capture", "read"] + args, False)[0]
        if path is not None:
            with open(path) as f:
                text = f.read()
        else:
            pos, opts = _options(args)
            base = pos[1:2] if sub == "decode" else pos[:1]
            st, text = call(["capture", "read"] + base + (["--group", str(opts["group"])] if "group" in opts else []), True)
            if st:
                if text:
                    print(text)
                return st
        if save is not None:
            with open(save, "w") as f:
                f.write(text if text.endswith("\n") else text + "\n")
        if sub == "read":
            print(text.rstrip("\n"))
            return 0
        entries, group, mask = parse_capture(text)
        if group is None and "--group" not in args:
            print("the capture has no group: give --group G")
            return 2
        try:
            print(capture_report(sub, args, entries, 0 if group is None else group, 0xF if mask is None else mask))
        except KeyerError as e:
            print(e)
            return 2
        return 0
    return call(argv, False)[0]

