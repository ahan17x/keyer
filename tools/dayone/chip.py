"""The emulated demo board for tools/dayone/run.py: the Keyer chip model
(tools/keyersim_n.py: three tiles, tile 0 with 512 words and tiles 1 and 2
with 256, as hardened) on the Tiny Tapeout demo board's pins,
driven by what the board side (tools/dayone/board/, MicroPython) does to the
RP2350's GPIOs.

The board side sends its pin operations up a named pipe, in order
(tools/dayone/board/_link.py has the opcodes); this side applies each one to
the model's pads and runs the model:

- A pin write or read takes `op_cycles` project clock cycles (default 4):
  the GPIO changes (or is read) at the start, then the chip runs. A bit of
  BoardTransport's SPI is four operations (SCK low, MOSI, SCK high, read
  MISO), so each SCK half is 2 * op_cycles: 8 core clocks by default, twice
  the chip's limit of 4 (SEMANTICS 10.1). MicroPython on the board is far
  slower than that (keyerhost's BoardTransport docstring: tens of kHz), so
  the emulation is the harder case for the chip's SPI timing.
- A sleep runs the chip for that long at the project clock.
- Nothing runs before the project is selected and clocked; the model is
  created (power-up) when the project is selected (DemoBoard.enable()).

Pins (demo board v3, docs/FACTS.md T8): ui_in[i] is GP17 + i, uio[i] is
GP25 + i, uo_out[i] is GP33 + i. The RP2350 drives ui_in (the SDK's
ASIC_RP_CONTROL mode, T43), reads uo_out, and leaves uio as inputs unless a
pin is set to output. A uio pad that neither the chip nor the RP2350 drives
reads its RP2350 pull: PULL_UP 1, otherwise 0. That a pad with no pull set
reads 0 is this emulation's choice (docs/FACTS.md T48, unverified): the
I2C demo has to set its pull-ups, as on the board.

UART: machine.UART(1, tx=Pin(20), rx=Pin(37)) is the RP2350's UART on
ui[3] and uo[4] (T9): 8N1, its bit period from the baud rate and the project
clock (fractional), so 115200 baud at 60 MHz is 520.83 cycles.

Checks this side makes (`errors`): a transaction (CS_n falling) before a
clocked reset; a reset released with CS_n low (D-038); the RP2350 driving
a uio pin the chip also drives; an unknown GPIO; a stop bit missing on the
RP2350's receiver.

SPDX-License-Identifier: Apache-2.0
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import keyersim_n  # noqa: E402

UI0, UIO0, UO0 = 17, 25, 33          # docs/FACTS.md T8 (GPIOMapTTDBv3)
PROJECT = "tt_um_ahan17x_keyer"
NCORES = 3        # the hardened chip: src/config.json SYNTH_PARAMETERS NCORES=3 (D-080)
MEM512 = 1        # and MEM512=1: tile 0 has 512 words, tiles 1 and 2 keyer-s0's 256 (D-085, D-088)

OP_SLEEP_US, OP_TICKS_US, OP_PIN_MODE, OP_ENABLE = 0xC0, 0xC1, 0xC2, 0xC3
OP_RESET, OP_CLOCK, OP_UART_INIT, OP_UART_WRITE, OP_UART_READ = 0xC4, 0xC5, 0xC6, 0xC7, 0xC8
OP_DONE = 0xCF
MODE_IN, MODE_OUT, MODE_OD = 0, 1, 2
PULL_UP = 1
# payload lengths after the opcode (None: variable)
PAYLOAD = {OP_SLEEP_US: 4, OP_TICKS_US: 0, OP_PIN_MODE: 3, OP_ENABLE: None, OP_RESET: 1,
           OP_CLOCK: 4, OP_UART_INIT: 7, OP_UART_WRITE: None, OP_UART_READ: 1, OP_DONE: 1}


class LinkError(Exception):
    pass


class UartPeer:
    """The RP2350's UART: transmits queued bytes on a ui pin, receives on a
    uo pin, 8N1, bit period in (fractional) project clock cycles."""

    def __init__(self, baud, clock_hz, tx_bit, rx_bit):
        self.period = clock_hz / float(baud)
        self.tx_bit, self.rx_bit = tx_bit, rx_bit
        self.queue = []                  # bytes waiting to go out
        self.tx_bits = []                # (end cycle, level) of the frame on the wire
        self.rx = bytearray()
        self.errors = []
        self._rx_state = None            # None idle; cycle of the start bit's fall
        self._rx_prev = None
        self._rx_val = 0
        self._rx_n = 0

    def tx_level(self, cyc):
        while self.tx_bits and cyc >= self.tx_bits[0][0]:
            self.tx_bits.pop(0)
        if not self.tx_bits and self.queue:
            b = self.queue.pop(0)
            levels = [0] + [(b >> i) & 1 for i in range(8)] + [1]
            self.tx_bits = [(cyc + (i + 1) * self.period, v) for i, v in enumerate(levels)]
        return self.tx_bits[0][1] if self.tx_bits else 1

    def rx_sample(self, cyc, lvl):
        if self._rx_prev is None:
            self._rx_prev = lvl
            return
        if self._rx_state is None:
            if self._rx_prev == 1 and lvl == 0:
                self._rx_state = cyc
                self._rx_n = 0
                self._rx_val = 0
        else:
            # sample bit k (0 start, 1-8 data, 9 stop) at its middle
            k = self._rx_n
            if cyc >= self._rx_state + (k + 0.5) * self.period:
                if k == 0:
                    if lvl != 0:                     # a glitch, not a start bit
                        self._rx_state = None
                elif k <= 8:
                    self._rx_val |= lvl << (k - 1)
                else:
                    if lvl == 1:
                        self.rx.append(self._rx_val)
                    else:
                        self.errors.append("RP2350 UART: no stop bit at cycle %d" % cyc)
                    self._rx_state = None
                self._rx_n = k + 1
        self._rx_prev = lvl


class DemoBoardChip:
    """The chip on the demo board, as the RP2350 sees it through its GPIOs."""

    def __init__(self, op_cycles=4, observers=None):
        self.op_cycles = op_cycles
        self.m = None                     # the model, from the project's selection on
        self.clock_hz = 0
        self.in_reset = False
        self.reset_cycles = 0
        self.reset_seen = False
        self.ns = 0                       # emulated time since the start, ns
        self.rp_out = {}                  # GPIO -> level the RP2350 drives
        self.mode = {}                    # GPIO -> MODE_*
        self.pull = {}                    # GPIO -> pull
        self.uart = {}                    # UART id -> UartPeer
        self.uart_tx_gpio = {}            # GPIO -> UartPeer whose TX it is
        self.observers = list(observers or [])   # f(model) before every cycle
        self.errors = []
        self.ops = 0
        self.cycles = 0                   # chip cycles run (resets do not zero it)
        self._csn_prev = 1

    # ---- pads
    def _ext_ui(self):
        v = 0
        for i in range(8):
            g = UI0 + i
            peer = self.uart_tx_gpio.get(g)
            lvl = peer.tx_level(self.m.cycle) if peer is not None else self.rp_out.get(g, 0)
            v |= (lvl & 1) << i
        return v

    def _ext_uio(self):
        v = 0
        for i in range(8):
            g = UIO0 + i
            if self.mode.get(g) == MODE_OUT:
                lvl = self.rp_out.get(g, 0)
            else:
                lvl = 1 if self.pull.get(g) == PULL_UP else 0
            v |= lvl << i
        return v

    def _apply_pads(self):
        if self.m is None:
            return
        self.m.ext_ui = self._ext_ui()
        self.m.ext_uio = self._ext_uio()
        csn = (self.m.ext_ui >> 2) & 1
        if self._csn_prev == 1 and csn == 0 and not self.reset_seen:
            self.errors.append("CS_n fell before the chip saw a clocked reset")
        self._csn_prev = csn

    def read_gpio(self, g):
        if self.m is None:
            return 0
        if UO0 <= g < UO0 + 8:
            return (self.m.pad_uo >> (g - UO0)) & 1
        if UIO0 <= g < UIO0 + 8:
            return (self.m.uio_level() >> (g - UIO0)) & 1
        if UI0 <= g < UI0 + 8:
            return (self.m.ext_ui >> (g - UI0)) & 1
        self.errors.append("read of GPIO%d, which is not a project pin" % g)
        return 0

    # ---- time
    def run(self, cycles):
        """Run the chip `cycles` project clock cycles (nothing without a
        clock or a selected project)."""
        if self.m is None or not self.clock_hz:
            return
        m = self.m
        if self.in_reset:
            self.reset_cycles += cycles
            return
        self.cycles += cycles
        uarts = list(self.uart.values())
        obs = self.observers
        rp_uio = sum(1 << i for i in range(8) if self.mode.get(UIO0 + i) == MODE_OUT)
        for _ in range(cycles):
            if uarts:
                if any(u.queue or u.tx_bits for u in uarts):
                    self._apply_pads()               # a UART frame on the way: its TX level moves on its own
                uo = m.pad_uo
                for u in uarts:
                    u.rx_sample(m.cycle, (uo >> u.rx_bit) & 1)
            for f in obs:
                f(m)
            if rp_uio and m.pad_uio_oe & rp_uio:
                self.errors.append("the RP2350 and the chip both drive uio mask %02X at cycle %d"
                                   % (m.pad_uio_oe & rp_uio, m.cycle))
            m.step()

    def _tick(self, cycles):
        hz = self.clock_hz or 60000000
        self.ns += cycles * 1000000000 // hz
        self.run(cycles)

    # ---- operations from the board side
    def pin_write(self, g, v):
        self.ops += 1
        if not (UI0 <= g < UI0 + 8 or UIO0 <= g < UIO0 + 8):
            self.errors.append("write to GPIO%d, which is not a driven project pin" % g)
        self.rp_out[g] = v
        if self.mode.get(g) is None and UI0 <= g < UI0 + 8:
            self.mode[g] = MODE_OUT
        self._apply_pads()
        self._tick(self.op_cycles)

    def pin_read(self, g):
        self.ops += 1
        v = self.read_gpio(g)
        self._tick(self.op_cycles)
        return v

    def pin_mode(self, g, mode, pull):
        self.mode[g] = mode
        self.pull[g] = pull
        self._apply_pads()

    def sleep_us(self, us):
        if self.clock_hz:
            cycles = (us * self.clock_hz + 500000) // 1000000
            self.ns += us * 1000
            self.run(cycles)
        else:
            self.ns += us * 1000

    def enable(self, name):
        if name != PROJECT:
            return 1
        self.m = keyersim_n.KeyerN(n=NCORES, mem512=MEM512)        # selected: powered up, state unknown until a reset
        self.reset_seen = False
        self._csn_prev = 1
        self._apply_pads()
        self._csn_prev = (self.m.ext_ui >> 2) & 1
        return 0

    def reset(self, hold):
        if hold:
            if not self.in_reset:
                self.in_reset, self.reset_cycles = True, 0
            return
        if not self.in_reset:
            return
        self.in_reset = False
        if self.m is None or not self.reset_cycles:
            return                                   # no clock while it was held: a synchronous reset does not take
        if not (self.m.ext_ui >> 2) & 1:
            self.errors.append("reset released with CS_n low (SEMANTICS 10.1, D-038)")
        self.m.reset()
        self.reset_seen = True

    def clock(self, hz):
        self.clock_hz = hz

    def uart_init(self, uid, baud, tx, rx):
        if not (UI0 <= tx < UI0 + 8 and UO0 <= rx < UO0 + 8):
            raise LinkError("UART %d: tx GPIO%d / rx GPIO%d are not ui / uo pins" % (uid, tx, rx))
        peer = UartPeer(baud, self.clock_hz or 60000000, tx - UI0, rx - UO0)
        old = self.uart.get(uid)
        if old is not None:
            self.uart_tx_gpio = {g: p for g, p in self.uart_tx_gpio.items() if p is not old}
        self.uart[uid] = peer
        self.uart_tx_gpio[tx] = peer
        self._apply_pads()

    def uart_write(self, uid, data):
        self.uart[uid].queue.extend(data)

    def uart_read(self, uid):
        peer = self.uart.get(uid)
        if peer is None:
            return b""
        got = bytes(peer.rx)
        peer.rx = bytearray()
        return got

    def uart_errors(self):
        return [e for p in self.uart.values() for e in p.errors]

    # ---- the link
    def serve(self, up, down):
        """Apply operations from the `up` pipe (a file descriptor) until
        OP_DONE; answers go to `down`. Returns the command's status byte."""
        buf = self._pending if hasattr(self, "_pending") else b""
        self._pending = b""
        while True:
            i = 0
            n = len(buf)
            while i < n:
                op = buf[i]
                if op < 0x80:
                    self.pin_write(op & 0x3F, (op >> 6) & 1)
                    i += 1
                    continue
                if op < 0xC0:
                    os.write(down, bytes([self.pin_read(op & 0x3F)]))
                    i += 1
                    continue
                if op not in PAYLOAD:
                    raise LinkError("unknown opcode 0x%02X" % op)
                need = PAYLOAD[op]
                if need is None:
                    if op == OP_ENABLE:
                        if i + 2 > n:
                            break
                        need = 1 + buf[i + 1]
                    else:                                # OP_UART_WRITE: id, u16 length
                        if i + 4 > n:
                            break
                        need = 3 + (buf[i + 2] | (buf[i + 3] << 8))
                if i + 1 + need > n:
                    break
                p = buf[i + 1:i + 1 + need]
                i += 1 + need
                if op == OP_SLEEP_US:
                    self.sleep_us(int.from_bytes(p, "little"))
                elif op == OP_TICKS_US:
                    os.write(down, ((self.ns // 1000) & 0xFFFFFFFF).to_bytes(4, "little"))
                elif op == OP_PIN_MODE:
                    self.pin_mode(p[0], p[1], p[2])
                elif op == OP_ENABLE:
                    os.write(down, bytes([self.enable(p[1:].decode())]))
                elif op == OP_RESET:
                    self.reset(p[0])
                elif op == OP_CLOCK:
                    self.clock(int.from_bytes(p, "little"))
                elif op == OP_UART_INIT:
                    self.uart_init(p[0], int.from_bytes(p[1:5], "little"), p[5], p[6])
                elif op == OP_UART_WRITE:
                    self.uart_write(p[0], p[3:])
                elif op == OP_UART_READ:
                    got = self.uart_read(p[0])
                    os.write(down, len(got).to_bytes(2, "little") + got)
                elif op == OP_DONE:
                    self._pending = buf[i:]
                    return p[0]
            buf = buf[i:]
            chunk = os.read(up, 65536)
            if not chunk:
                raise LinkError("the board side closed the link")
            buf += chunk
