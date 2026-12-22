"""Keyer host driver: one API, three transports.

The Keyer chip is driven over its SPI slave (mode 0, MSB first; SCK on ui[0],
MOSI on ui[1], CS_n on ui[2], MISO on uo[0]; register map in docs/isa.md
section 6). This module is the host side: load a program, set PCs, run and
stop threads, push and pop the FIFOs without overrunning them, read status
and pins, read the capture buffer, load and start a replay; and, on the PC
side, list a capture's timing and decode it with the protocol models of
tools/protomodels*.py (docs/CAPTURE.md section 5).

    host = KeyerHost(transport)
    await host.load_program(words)
    await host.run(0b01)
    await host.push(0, b"hello")
    data = await host.pop(0, 5, wait=True)

Three transports implement the same three calls, `xfer(cmd, data)`,
`idle(cycles)` and `reset()`:

- `SimTransport(dut, pads)`: drives the pads of the cocotb testbench
  (test/tb.v). Used by test/test_host.py.
- `BoardTransport(...)`: the Tiny Tapeout demo board. Runs under MicroPython
  on the board's RP2350 and bit-bangs the four pins.
- `BridgeTransport(send, recv, wait_us)`: the FPGA build of
  fpga/tangprimer25k, whose UART-to-SPI bridge makes the SPI transactions;
  `SerialTransport(port)` runs it over pyserial (`--serial PORT`).

The first two use the same `BitBangSPI`, so the code that wiggles SCK, MOSI and CS_n on
the board is the code the simulation exercises; only the four pin functions
and the delay differ. No transaction may be in progress when the chip's
reset is released: CS_n must be high from two core clocks before `rst_n`
rises (SEMANTICS 10.1, DECISIONS D-038). Every transport enforces it:
`reset()` parks the SPI pins (CS_n high, SCK and MOSI low) before it asserts
reset and keeps them parked until after the release, refuses to run inside a
transaction, and `xfer()` refuses to start while reset is asserted. Every call is a coroutine so that one test body runs on
both: under cocotb it is awaited, on the board `run_sync()` drives it to
completion (nothing there really suspends). The `selftest_*` functions at the
bottom are such bodies; `test/test_host.py` runs them in simulation and
`python3 tools/keyerhost.py selftest` (or `keyerhost.main(["selftest"])` at
the MicroPython prompt) runs them on the board.

`keyersim_n.ModelTransport(m)` runs the same calls on the Keyer-N golden
model (pytest, no RTL). On Keyer-N (SEMANTICS 16) `KeyerHost(t, core=K)`
or the command prefix `--core K` sends every transaction to tile K only
(`CoreSelect` writes CORESEL before each one); without it nothing changes.
The command prefix puts CORESEL back as it was when the command ends
(BUGS 142); `KeyerHost(t, core=K)` leaves it on K.

Two files. This one is what the demo board runs: the registers, BitBangSPI,
BoardTransport, CoreSelect, KeyerHost, the self-tests and the command
interpreter (`command`, `main`). tools/keyerhost_pc.py holds what only a PC
runs: SimTransport, the bridge transports, the capture listing and
decoders, the PC command line (`_pc_main`). Every name of keyerhost_pc is
a name of this module too (a module __getattr__ loads it on first use), so
CPython callers see one module as before. The split exists for the board:
`mpremote mount` makes it compile this file from source, and MicroPython
compiles a whole file at once. Measured on the MicroPython 1.29.0 unix port
(64-bit; the RP2350 is 32-bit, so its figures are smaller): importing the
single file of 2026-12-21 needed a heap of 295 KB and held 58 KB; this file
alone needs 157 KB and holds 32 KB (docs/FACTS.md T50; tools/test_dayone.py
checks it imports in 192 KB without loading the PC half).

MicroPython-compatible: no imports beyond the standard ones at module level,
and no `await` inside a comprehension (BUGS 140; tools/test_dayone.py checks
this file). tools/dayone/run.py runs this file under MicroPython
against the chip model (docs/DAY_ONE.md). The board transport has NOT been
run on hardware yet (no chip exists); the pin numbers follow the demo board
firmware's GPIO map (docs in the class).

SPDX-License-Identifier: Apache-2.0
"""

# ---- register map (docs/isa.md section 6) ---------------------------------
R_CTRL, R_STAT, R_PC0, R_PC1, R_IMEM_ADDR, R_IMEM_DATA = 0x00, 0x01, 0x02, 0x03, 0x04, 0x05
R_INBOX0, R_OUTBOX0, R_INBOX1, R_OUTBOX1, R_LEVELS, R_PINMODE = 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B
R_IRQEN, R_PINS, R_FIFOCLR, R_ID, R_PINOUT = 0x0C, 0x0D, 0x0E, 0x0F, 0x10
R_CR_CTRL, R_CAP_CFG, R_CAP_BUF, R_REP_CFG, R_REP_BUF, R_CR_COUNT = 0x11, 0x12, 0x13, 0x14, 0x15, 0x16
# Keyer-N host front end (SEMANTICS 16.2); a single-tile chip ignores them (reads 0)
R_CORESEL, R_IRQSRC, R_OWN, R_MCID = 0x70, 0x71, 0x72, 0x73
OWN_BYTES = 14          # OWN data byte i: pin i (uio[i]) for i < 8, pin 10 + i (uo[i - 6]) for 8..13
# crossbar v2 (SEMANTICS 18, front-end version 2): a version-1 front end and a
# single-tile chip ignore them (writes) and read 0
R_PASS, R_LOOP = 0x74, 0x75
PASS_BYTES = 14         # PASS data byte i: the same pin as OWN data byte i
LOOP_BYTES = 5          # LOOP data byte j: input pin 11 + j (ui[3 + j])


def pass_byte(src, xor=False, enable=True):
    """A PASS byte (SEMANTICS 18.2): the pin shows input pin `src` (0-15:
    uio 0-7, ui 0-7) two cycles late, XORed with its exclusive owner's
    output bit if `xor`. A shared pin ignores it."""
    if not 0 <= src <= 15:
        raise KeyerError("PASS source is an input pin 0-15, not %r" % (src,))
    return (0x80 if enable else 0) | (0x40 if xor else 0) | src


def loop_byte(q, enable=True):
    """A LOOP byte (SEMANTICS 18.3): every tile reads uo[q] (q 0-7; 0 MISO,
    1 IRQ) in place of the ui pad."""
    if not 0 <= q <= 7:
        raise KeyerError("LOOP source is uo 0-7, not %r" % (q,))
    return (0x80 if enable else 0) | q

FIFO_DEPTH = 16
# The chip's core clock, the transports' default: the clock it is hardened at
# (60 MHz, gds 49663652464; DECISIONS D-066), and every firmware's default
# CLK_HZ. The Tang Primer 25K build runs on its 50 MHz crystal: pass
# clock_hz=50000000 there, and build its firmware with -D CLK_HZ=50000000.
CLOCK_HZ = 60000000
RESET_GUARD = 4         # core clocks CS_n is held high around a reset edge (the chip needs 2 before release)
ID_BYTE = 0x4B          # 'K'
# Program memory (SEMANTICS 2.4, 0.7): 512 words from ISA version 4, 256
# before. Addresses, PCs and the capture and replay bases, lengths and
# counts carry bit 8 in a byte the 0.6.1 chip ignores or does not have
# (10.3, 10.4); KeyerHost writes that byte only for a value that needs it
# and reads it only from a chip whose ID says version 4 or later, so its
# traffic for programs and buffers below word 256 is what it always was.
IMEM_WORDS = 512
WIDE_ISA = 4            # the first ISA version with 9-bit addresses
CR_ARM, CR_DISARM, CR_START, CR_STOP = 1, 2, 4, 8


class KeyerError(Exception):
    pass


class KeyerTimeout(KeyerError):
    pass


def run_sync(coro):
    """Drive a coroutine that never really suspends (the board transport) to
    completion and return its result. Works on CPython and MicroPython."""
    try:
        while True:
            coro.send(None)
    except StopIteration as e:
        return e.value if hasattr(e, "value") else None


# ---- SPI ---------------------------------------------------------------------

class BitBangSPI:
    """Mode 0 SPI master over four pin functions.

    set_sck(v), set_mosi(v), set_csn(v) drive a pin, get_miso() reads one;
    half() is a coroutine that waits half an SCK period (it may return at
    once on a slow host). Timing per bit: MOSI and SCK low, half, SCK high,
    sample MISO, half. A transaction is CS_n low, half, command byte, data
    bytes, SCK low, half, CS_n high, two halves. The chip needs each half to
    be at least 4 core clocks and CS_n high for at least 4 (SEMANTICS 10.1).

    `busy` is true from CS_n low to CS_n high; `in_reset` is set by the
    transport while it holds the chip in reset. xfer() raises KeyerError
    while `in_reset`, and park() (the idle pin state: CS_n high, SCK and MOSI
    low) raises inside a transaction, so a reset can never be released over
    a transaction (SEMANTICS 10.1, DECISIONS D-038).
    """

    def __init__(self, set_sck, set_mosi, set_csn, get_miso, half):
        self.set_sck, self.set_mosi, self.set_csn, self.get_miso, self.half = \
            set_sck, set_mosi, set_csn, get_miso, half
        self.busy = False
        self.in_reset = False

    def park(self):
        """Drive the idle state. Called by a transport before it asserts
        reset; the pins then stay parked until the reset is released."""
        if self.busy:
            raise KeyerError("reset inside a host transaction: CS_n must be high when reset is released")
        self.set_sck(0)
        self.set_mosi(0)
        self.set_csn(1)

    async def _byte(self, b):
        got = 0
        for i in range(7, -1, -1):
            self.set_sck(0)
            self.set_mosi((b >> i) & 1)
            await self.half()
            self.set_sck(1)
            got = (got << 1) | (self.get_miso() & 1)
            await self.half()
        return got

    async def xfer(self, cmd, data):
        """Send cmd, then the data bytes; returns the bytes clocked in during
        the data phase (meaningful for reads)."""
        if self.in_reset:
            raise KeyerError("host transaction while reset is asserted")
        if self.busy:
            raise KeyerError("host transaction inside another")
        self.set_sck(0)
        self.set_mosi(0)
        self.busy = True
        self.set_csn(0)
        await self.half()
        await self._byte(cmd)
        rx = []
        for b in data:
            rx.append(await self._byte(b))
        self.set_sck(0)
        self.set_mosi(0)
        await self.half()
        self.set_csn(1)
        self.busy = False
        await self.half()
        await self.half()
        return rx


class BoardTransport:
    """The Tiny Tapeout demo board, under MicroPython on its RP2350.

    Pins (firmware GPIO map of the v3 demo board, `GPIOMapTTDBv3`): ui_in[0..7]
    are GP17..GP24 and uo_out[0..7] are GP33..GP40, so SCK = GP17, MOSI = GP18,
    CS_n = GP19, MISO = GP33. The older RP2040 board (`GPIOMapTT04`) has
    ui_in[0..2] on GP9..GP11 and uo_out[0] on GP5: pass board="tt04", or
    explicit GPIO numbers in `pins`. MicroPython bit-banging runs at tens of
    kHz, far below the chip's SCK limit of clk/8, so `half_us` can stay 0.

    `setup()` selects and clocks the project through the board's SDK
    (`ttboard`) when it is present: enable the design, hold reset, start the
    project clock, release reset, with the SPI pins parked (CS_n high) all
    the while. Without the SDK it only configures the four pins; select and
    clock the project by other means first, and reset it only while no
    transaction is in progress (the constructor leaves CS_n high).

    NOT yet run on hardware.
    """

    BOARDS = {"dbv3": {"sck": 17, "mosi": 18, "csn": 19, "miso": 33},
              "tt04": {"sck": 9, "mosi": 10, "csn": 11, "miso": 5}}

    def __init__(self, board="dbv3", pins=None, half_us=0, clock_hz=CLOCK_HZ):
        import machine
        import time
        p = dict(self.BOARDS[board])
        if pins:
            p.update(pins)
        self._time, self.half_us, self.clock_hz = time, half_us, clock_hz
        self._sck = machine.Pin(p["sck"], machine.Pin.OUT, value=0)
        self._mosi = machine.Pin(p["mosi"], machine.Pin.OUT, value=0)
        self._csn = machine.Pin(p["csn"], machine.Pin.OUT, value=1)
        self._miso = machine.Pin(p["miso"], machine.Pin.IN)
        self.spi = BitBangSPI(self._sck.value, self._mosi.value, self._csn.value, self._miso.value, self._half)
        self._tt = None

    def setup(self, project="tt_um_ahan17x_keyer"):
        """Select, clock and reset the project via the demo board SDK."""
        from ttboard.demoboard import DemoBoard
        tt = DemoBoard.get()
        self.spi.park()
        self.spi.in_reset = True
        getattr(tt.shuttle, project).enable()
        tt.reset_project(True)
        tt.clock_project_PWM(self.clock_hz)
        self._guard()
        tt.reset_project(False)
        self._guard()
        self.spi.in_reset = False
        self._tt = tt
        return tt

    def _guard(self):
        self._time.sleep_us(max(1, (RESET_GUARD * 1000000) // self.clock_hz))

    async def reset(self):
        """Hard reset through the SDK with the SPI pins parked."""
        if self._tt is None:
            raise KeyerError("no board SDK: call setup() first, or reset the project with CS_n high")
        self.spi.park()
        self.spi.in_reset = True
        self._guard()
        self._tt.reset_project(True)
        self._guard()
        self._tt.reset_project(False)
        self._guard()
        self.spi.in_reset = False

    async def _half(self):
        if self.half_us:
            self._time.sleep_us(self.half_us)

    async def xfer(self, cmd, data):
        return await self.spi.xfer(cmd, data)

    async def idle(self, cycles):
        self._time.sleep_us(max(1, (cycles * 1000000) // self.clock_hz))


# ---- the driver ----------------------------------------------------------------

class CoreSelect:
    """Keyer-N (SEMANTICS 16.2): a transport that writes CORESEL = `mask`
    before every transaction of the transport it wraps, so the transaction
    reaches the tiles in `mask` (bit k = tile k). The CORESEL write is a
    harmless transaction for the tiles selected before it, and `sel` takes
    the new value when the front end acts on CS_n high at its end, before
    the next transaction starts. `idle()` and `reset()` pass through."""

    def __init__(self, transport, mask):
        self.inner, self.mask = transport, mask & 0xFF
        if hasattr(transport, "xfer_batch"):
            self.xfer_batch = self._xfer_batch

    async def xfer(self, cmd, data):
        await self.inner.xfer(0x80 | R_CORESEL, [self.mask])
        return await self.inner.xfer(cmd, data)

    async def _xfer_batch(self, ops):
        return (await self.inner.xfer_batch([(0x80 | R_CORESEL, [self.mask])] + list(ops)))[1:]

    async def idle(self, cycles):
        await self.inner.idle(cycles)

    async def reset(self):
        await self.inner.reset()


class KeyerHost:
    """Everything a host does with the chip. `transport` provides
    `xfer(cmd, data)`, `idle(cycles)` and `reset()`. All methods are coroutines.
    On Keyer-N, core=K sends every transaction to tile K only (CoreSelect);
    without it the transactions go to whichever tiles CORESEL last selected
    (tile 0 after reset), exactly as on the single-tile chip."""

    def __init__(self, transport, poll_idle=200, poll_limit=2000, core=None):
        self.core = core
        if core is not None:
            if not 0 <= core < 8:
                raise KeyerError("core %r: Keyer-N has tiles 0 to 7" % (core,))
            transport = CoreSelect(transport, 1 << core)
        self.t = transport
        self.poll_idle = poll_idle        # core clocks between polls while waiting
        self.poll_limit = poll_limit      # polls before a wait gives up
        self.isa = None                   # the chip's ISA version, once an ID read has seen 'K'

    # -- raw register access
    async def write(self, reg, data):
        await self.t.xfer(0x80 | (reg & 0x7F), [b & 0xFF for b in data])

    async def read(self, reg, n):
        return await self.t.xfer(reg & 0x7F, [0] * n)

    async def batch(self, ops):
        """Register writes and reads, in order: [("w", reg, data) or ("r",
        reg, n)]. Returns the read results, None for a write. Over the
        bridge they share one round trip of the serial link; other
        transports run them one by one."""
        x = [((0x80 | (reg & 0x7F)), [b & 0xFF for b in arg]) if op == "w" else (reg & 0x7F, [0] * arg)
             for op, reg, arg in ops]
        if hasattr(self.t, "xfer_batch"):
            res = await self.t.xfer_batch(x)
        else:
            res = []
            for c, d in x:                # no await in a comprehension: MicroPython refuses it (BUGS 140)
                res.append(await self.t.xfer(c, d))
        return [r if op == "r" else None for (op, _, _), r in zip(ops, res)]

    async def reset(self):
        """Hard reset of the chip. The transport keeps CS_n high across it
        (SEMANTICS 10.1) and raises KeyerError inside a transaction."""
        await self.t.reset()

    # -- identity, control, status
    async def id(self):
        """(id byte, ISA version); the id byte is 0x4B ('K'). Remembers the
        version (self.isa) when the id byte is right."""
        b = await self.read(R_ID, 2)
        if b[0] == ID_BYTE:
            self.isa = b[1]
        return b[0], b[1]

    async def wide(self):
        """Whether the chip has 512 words and 9-bit addresses (ISA version 4
        or later). One ID read the first time, then remembered."""
        if self.isa is None:
            await self.id()
        return self.isa is not None and self.isa >= WIDE_ISA

    async def _need_wide(self, what, value):
        """Refuse a 9-bit value on a chip with a 256-word memory, which
        would silently drop bit 8."""
        if not 0 <= value < IMEM_WORDS:
            raise KeyerError("%s %d out of range 0..%d" % (what, value, IMEM_WORDS - 1))
        if value >= 256 and not await self.wide():
            raise KeyerError("%s %d needs a 512-word chip (ISA version %d or later; this one says %s)"
                             % (what, value, WIDE_ISA, self.isa))

    async def _need_span(self, base, n):
        """Words base .. base + n - 1 (n <= 512, wrapping at 512): past word
        255 they need a 512-word chip."""
        if n > IMEM_WORDS:
            raise KeyerError("%d words: the program memory has %d" % (n, IMEM_WORDS))
        await self._need_wide("address", base)
        if n and base + n > 256:
            await self._need_wide("address", 256)

    @staticmethod
    def _addr_bytes(a):
        """The two data bytes of an IMEM_ADDR or PC write (10.3): a[7:0],
        then a[8] in bit 0. 0 for an address below 256, as always."""
        return [a & 0xFF, (a >> 8) & 1]

    async def _buf_bytes(self, what, base, length):
        """CAP_BUF / REP_BUF data bytes (10.3): base[7:0], length[7:0], and
        byte 2 (bit 0 base[8], bit 1 length[8]) only when one needs it;
        bytes 0 and 1 clear the bit 8 they own."""
        await self._need_wide(what + " base", base)
        await self._need_wide(what + " length", length)
        data = [base & 0xFF, length & 0xFF]
        if base >= 256 or length >= 256:
            data.append((base >> 8) & 1 | ((length >> 8) & 1) << 1)
        return data

    async def _read_9bit_pair(self, reg):
        """CAP_BUF, REP_BUF or CR_COUNT read as two 9-bit values (10.4):
        three bytes from a 512-word chip, two (bit 8 = 0) from an older one."""
        if await self.wide():
            b = await self.read(reg, 3)
            return b[0] | (b[2] & 1) << 8, b[1] | ((b[2] >> 1) & 1) << 8
        b = await self.read(reg, 2)
        return b[0], b[1]

    async def run(self, mask):
        """Set the RUN bits: bit 0 thread 0, bit 1 thread 1 (a 0 stops)."""
        await self.write(R_CTRL, [mask & 3])

    async def stop(self):
        await self.run(0)

    async def soft_reset(self, mask):
        """Soft-reset the threads in mask (timer, flags, LR, FIFOs; PC and
        registers stay), leaving the RUN bits as they are."""
        run = (await self.read(R_CTRL, 1))[0] & 3
        await self.write(R_CTRL, [((mask & 3) << 2) | run])

    async def status(self):
        s = (await self.read(R_STAT, 1))[0]
        return {"running": [s & 1, (s >> 1) & 1], "halted": [(s >> 2) & 1, (s >> 3) & 1],
                "blocked": [(s >> 4) & 1, (s >> 5) & 1], "raw": s}

    async def wait_halted(self, tid):
        """Poll until thread tid has halted."""
        for _ in range(self.poll_limit):
            if (await self.status())["halted"][tid]:
                return
            await self.t.idle(self.poll_idle)
        raise KeyerTimeout("thread %d did not halt" % tid)

    # -- program memory and PCs (both threads must be stopped for memory access)
    async def load_program(self, words, base=0):
        """Write words at base, base + 1, ... (at most 512; the address wraps
        at 512, SEMANTICS 10.3). Past word 255 it needs a 512-word chip."""
        await self._need_span(base, len(words))
        await self.write(R_IMEM_ADDR, self._addr_bytes(base))
        data = []
        for w in words:
            data.append(w & 0xFF)
            data.append((w >> 8) & 0xFF)
        await self.write(R_IMEM_DATA, data)

    async def read_program(self, base, n):
        """n words from base (wrapping at 512, SEMANTICS 10.4)."""
        await self._need_span(base, n)
        await self.write(R_IMEM_ADDR, self._addr_bytes(base))
        rb = await self.read(R_IMEM_DATA, 2 * n)
        return [rb[2 * i] | (rb[2 * i + 1] << 8) for i in range(n)]

    async def set_pc(self, tid, pc):
        """Accepted only while thread tid is stopped. Byte 1 is PC[8]."""
        await self._need_wide("pc", pc)
        await self.write(R_PC0 + tid, self._addr_bytes(pc))

    async def get_pc(self, tid):
        """The 9-bit PC: byte 0 PC[7:0], byte 1 bit 0 PC[8] (0 on a
        256-word chip)."""
        b = await self.read(R_PC0 + tid, 2)
        return b[0] | (b[1] & 1) << 8

    # -- FIFOs, with level checks
    async def levels(self):
        """[inbox0, outbox0, inbox1, outbox1] occupancies (0..16)."""
        return await self.read(R_LEVELS, 4)

    async def push(self, tid, data):
        """Push bytes into thread tid's inbox. The inbox is 16 deep and the
        chip drops writes to a full inbox, so each transaction carries no
        more than the free space; waits (with polling) for the thread to make
        room. Returns the number of bytes pushed."""
        data = [b & 0xFF for b in data]
        i, polls = 0, 0
        while i < len(data):
            free = FIFO_DEPTH - (await self.levels())[2 * tid]
            if free <= 0:
                polls += 1
                if polls > self.poll_limit:
                    raise KeyerTimeout("inbox %d stayed full (%d of %d bytes pushed)" % (tid, i, len(data)))
                await self.t.idle(self.poll_idle)
                continue
            n = min(free, len(data) - i)
            await self.write(R_INBOX0 + 2 * tid, data[i:i + n])
            i += n
            polls = 0
        return i

    async def pop(self, tid, n=None, wait=False):
        """Pop bytes from thread tid's outbox, never more than it holds (a
        read of an empty outbox returns a stale byte). n=None: whatever is
        there now. wait=True: poll until n bytes have arrived."""
        out, polls = [], 0
        while True:
            avail = (await self.levels())[1 + 2 * tid]
            want = avail if n is None else min(avail, n - len(out))
            if want:
                out += await self.read(R_OUTBOX0 + 2 * tid, want)
                polls = 0
            if n is None or len(out) >= n or not wait:
                return out
            polls += 1
            if polls > self.poll_limit:
                raise KeyerTimeout("outbox %d: %d of %d bytes arrived" % (tid, len(out), n))
            await self.t.idle(self.poll_idle)

    async def fifo_clear(self, mask):
        """bit 0 inbox 0, bit 1 outbox 0, bit 2 inbox 1, bit 3 outbox 1."""
        await self.write(R_FIFOCLR, [mask & 0xF])

    # -- pins
    async def pins(self):
        """(uio levels, ui levels, firmware uo outputs), synchronised."""
        b = await self.read(R_PINS, 3)
        return b[0], b[1], b[2]

    async def pinout(self):
        """(uio_out, uio_oe): what the chip drives on the bidirectional pins."""
        b = await self.read(R_PINOUT, 2)
        return b[0], b[1]

    async def pinmode(self, od_mask=None):
        """Set (or just read) the open-drain mask of uio[7:0]."""
        if od_mask is not None:
            await self.write(R_PINMODE, [od_mask & 0xFF])
        return (await self.read(R_PINMODE, 1))[0]

    async def irq_enable(self, mask):
        await self.write(R_IRQEN, [mask & 0xFF])

    # -- capture and replay (docs/CAPTURE.md)
    async def capture_config(self, group, mask, trigger_pattern=0, trigger_mask=0, base=0x80, length=64):
        """Watch pins 4*group .. 4*group+3 under `mask`; trigger when the
        group matches `trigger_pattern` under `trigger_mask` after not
        matching (mask 0: at once); record into program memory words
        base .. base+length-1."""
        await self.write(R_CAP_CFG, [(group & 7) | ((mask & 0xF) << 4),
                                     (trigger_pattern & 0xF) | ((trigger_mask & 0xF) << 4)])
        await self.write(R_CAP_BUF, await self._buf_bytes("capture", base, length))

    async def capture_arm(self):
        await self.write(R_CR_CTRL, [CR_ARM])

    async def capture_disarm(self):
        await self.write(R_CR_CTRL, [CR_DISARM])

    async def cr_status(self):
        s = (await self.read(R_CR_CTRL, 1))[0]
        return {"capture_active": s & 1, "triggered": (s >> 1) & 1, "capture_done": (s >> 2) & 1,
                "overflow": (s >> 3) & 1, "replay_active": (s >> 4) & 1, "replay_done": (s >> 5) & 1,
                "underrun": (s >> 6) & 1, "raw": s}

    async def cr_counts(self):
        """(entries recorded, entries applied), 9 bits each on a 512-word
        chip (CR_COUNT's third byte)."""
        return await self._read_9bit_pair(R_CR_COUNT)

    async def wait_capture_done(self):
        for _ in range(self.poll_limit):
            if (await self.cr_status())["capture_done"]:
                return
            await self.t.idle(self.poll_idle)
        raise KeyerTimeout("capture did not finish")

    async def wait_replay_done(self):
        for _ in range(self.poll_limit):
            if (await self.cr_status())["replay_done"]:
                return
            await self.t.idle(self.poll_idle)
        raise KeyerTimeout("replay did not finish")

    async def capture_read(self, base=None):
        """Read the recorded entries as (delta, pins) pairs (SEMANTICS 14.4:
        the first delta is 0; an idle entry repeats the previous pins with
        delta 4095). Both threads must be stopped (the program memory port).
        `base` defaults to the configured capture base; the number of
        entries is CR_COUNT's count of entries written."""
        if (await self.read(R_CTRL, 1))[0] & 3:
            raise KeyerError("stop both threads before reading the capture buffer")
        n = (await self.cr_counts())[0]
        if base is None:
            base = (await self._read_9bit_pair(R_CAP_BUF))[0]
        return [(w >> 4, w & 0xF) for w in await self.read_program(base, n)]

    capture_drain = capture_read            # the original name

    async def capture_settings(self):
        """(group, watch mask, trigger pattern, trigger mask, base, length)
        as configured (CAP_CFG and CAP_BUF read back)."""
        c = await self.read(R_CAP_CFG, 2)
        b = await self._read_9bit_pair(R_CAP_BUF)
        return c[0] & 7, c[0] >> 4, c[1] & 0xF, c[1] >> 4, b[0], b[1]

    async def replay_config(self, group, mask, base=0x80, length=0):
        """Drive pins 4*group .. 4*group+3 under `mask` from the entries at
        base; length 0 replays as many entries as the last capture recorded."""
        await self.write(R_REP_CFG, [(group & 7) | ((mask & 0xF) << 4)])
        await self.write(R_REP_BUF, await self._buf_bytes("replay", base, length))

    async def replay_load(self, entries, base=0x80):
        """Write a waveform: entries are (delta, pins), delta 0..4095 cycles
        since the previous entry (the first entry's delta is ignored)."""
        words = []
        for d, p in entries:
            if not 0 <= d <= 4095:
                raise KeyerError("delta %d out of range 0..4095 (use idle entries for longer gaps)" % d)
            words.append((d << 4) | (p & 0xF))
        await self.load_program(words, base=base)

    async def replay_start(self):
        await self.write(R_CR_CTRL, [CR_START])

    async def replay_stop(self):
        await self.write(R_CR_CTRL, [CR_STOP])

    # -- Keyer-N host front end (SEMANTICS 16.2)
    async def coresel(self, mask=None):
        """Write (if given) and read the tile select `sel`: bit k = tile k.
        The new value applies from the next transaction on."""
        if mask is not None:
            await self.write(R_CORESEL, [mask & 0xFF])
        return (await self.read(R_CORESEL, 1))[0]

    async def own(self, owners=None):
        """Write (if given) and read the pin owners: a list of up to 14
        masks, entry i for pin i (uio[i]) when i < 8 and for pin 10 + i
        (uo[i - 6]) when i is 8..13; bit k = tile k. A shorter list leaves
        the later pins as they are."""
        if owners is not None:
            if len(owners) > OWN_BYTES:
                raise KeyerError("OWN has %d bytes" % OWN_BYTES)
            await self.write(R_OWN, [b & 0xFF for b in owners])
        return await self.read(R_OWN, OWN_BYTES)

    async def passthru(self, cfg=None):
        """Write (if given) and read PASS (SEMANTICS 18.2): a list of up to
        14 bytes in OWN's order (pass_byte() builds one); a shorter list
        leaves the later pins as they are. Front-end version 2."""
        if cfg is not None:
            if len(cfg) > PASS_BYTES:
                raise KeyerError("PASS has %d bytes" % PASS_BYTES)
            await self.write(R_PASS, [b & 0xFF for b in cfg])
        return await self.read(R_PASS, PASS_BYTES)

    async def loop(self, cfg=None):
        """Write (if given) and read LOOP (SEMANTICS 18.3): up to 5 bytes,
        entry j for ui[3 + j] (loop_byte() builds one); a shorter list
        leaves the later inputs as they are. Front-end version 2."""
        if cfg is not None:
            if len(cfg) > LOOP_BYTES:
                raise KeyerError("LOOP has %d bytes" % LOOP_BYTES)
            await self.write(R_LOOP, [b & 0xFF for b in cfg])
        return await self.read(R_LOOP, LOOP_BYTES)

    async def irqsrc(self):
        """Bit k = tile k's IRQ."""
        return (await self.read(R_IRQSRC, 1))[0]

    async def mcid(self):
        """(N, front-end version: 1 = SEMANTICS 16, 2 = with PASS and
        LOOP, section 18). A single-tile chip reads (0, 0)."""
        b = await self.read(R_MCID, 2)
        return b[0], b[1]


# ---- self-test bodies: run unchanged on the board and in simulation --------------
# Each takes a KeyerHost and needs nothing connected to the chip's pins.

# loop: pop r0 / inc r0 / push r0 / bra loop   (tools/test_keyerhost.py checks
# these words against the assembler)
ECHO_PROGRAM = [0xE020, 0x10C0, 0xE000, 0x90FC]


async def selftest_id(host):
    ident, version = await host.id()
    assert ident == ID_BYTE, "ID byte 0x%02X, expected 0x4B" % ident
    await host.stop()
    st = await host.status()
    assert st["running"] == [0, 0], st
    return version


async def selftest_program_memory(host):
    """The whole program memory (512 words on ISA version 4 and later, 256
    before) and both PCs, bit 8 included where the chip has it."""
    await host.stop()
    wide = await host.wide()
    size = IMEM_WORDS if wide else 256
    words = [(i * 0x1357 + 0x2468) & 0xFFFF for i in range(size)]
    await host.load_program(words)
    got = await host.read_program(0, size)
    assert got == words, "program memory read-back differs at %s" % [i for i in range(size) if got[i] != words[i]][:8]
    if wide:
        await host.set_pc(0, 0x1A5)
        await host.set_pc(1, 0x15A)
        assert await host.get_pc(0) == 0x1A5 and await host.get_pc(1) == 0x15A
    await host.set_pc(0, 0x12)
    await host.set_pc(1, 0x34)
    assert await host.get_pc(0) == 0x12 and await host.get_pc(1) == 0x34


async def selftest_fifo_echo(host, count=40):
    """Thread 0 echoes inbox bytes + 1 to its outbox. Sends more than the
    FIFO depth so that the level checks do the work."""
    await host.stop()
    await host.soft_reset(0b11)
    await host.load_program(ECHO_PROGRAM + [0] * 4)
    await host.set_pc(0, 0)
    await host.run(0b01)
    data = [(7 * i + 3) & 0xFF for i in range(count)]
    got = []
    for i in range(0, count, 12):
        chunk = data[i:i + 12]
        assert await host.push(0, chunk) == len(chunk)
        got += await host.pop(0, len(chunk), wait=True)
    assert got == [(b + 1) & 0xFF for b in data], got
    st = await host.status()
    assert st["running"][0] and st["blocked"][0], st       # waiting in POP
    assert await host.levels() == [0, 0, 0, 0]
    await host.stop()


async def selftest_capture_replay(host):
    """Replay a host-written waveform on uo2/uo3 (pin group 4) while
    capturing the same group: the uo pins read back what is driven, so no
    wiring is needed. The capture must reproduce the deltas."""
    await host.stop()
    wave = [(0, 0x4), (5, 0xC), (3, 0x8), (9, 0x0), (40, 0x4), (2, 0xC), (7, 0x0)]
    await host.replay_load(wave, base=0x40)
    await host.replay_config(group=4, mask=0xC, base=0x40, length=len(wave))
    await host.capture_config(group=4, mask=0xC, trigger_pattern=0x4, trigger_mask=0xC, base=0x80, length=len(wave))
    await host.capture_arm()
    st = await host.cr_status()
    assert st["capture_active"] and not st["triggered"], st
    await host.replay_start()
    await host.wait_replay_done()
    await host.wait_capture_done()
    st = await host.cr_status()
    assert not st["overflow"] and not st["underrun"], st
    assert await host.cr_counts() == (len(wave), len(wave))
    got = await host.capture_drain()
    assert got == [(0, 0x4)] + wave[1:], got
    assert (await host.pins())[2] == 0x00                 # the waveform ends with both pins low


async def selftest_all(host):
    version = await selftest_id(host)
    await selftest_program_memory(host)
    await selftest_fifo_echo(host)
    await selftest_capture_replay(host)
    return version


# ---- command line -------------------------------------------------------------------

USAGE = """keyerhost commands (run on the demo board under MicroPython, or from a
PC with --port to forward them to the board through mpremote, or from a PC
with --serial PORT to run them over the Tang Primer 25K build's UART-to-SPI
bridge, fpga/tangprimer25k/README.md). Words, bytes,
addresses and masks are hex; thread numbers, counts and every --option value
are decimal:
  id                         identity byte and ISA version
  status                     running / halted / blocked per thread, FIFO levels
  reset                      hard reset of the chip (SPI pins parked)
  load WORD WORD ...         load program words (hex) at address 0
                             [PC: load FILE.s [-D NAME=VALUE ...] | load FILE.hex]
                             (a .s is built for CLK_HZ 60 MHz, the chip's clock,
                             unless -D CLK_HZ=...; the Tang Primer build runs at
                             50 MHz: -D CLK_HZ=50000000 there)
  pc TID ADDR                set a thread's PC (thread stopped)
  run MASK | stop            start threads (bit 0, bit 1) / stop both
  push TID BYTE ...          push bytes (hex) into a thread's inbox
  pop TID [N]                pop N bytes (default: all available) from its outbox
  pins                       uio, ui and uo levels, and the uio drive state
  capture GROUP MASK TPAT TMASK BASE LEN    configure and arm a capture
  capture status             capture/replay status bits and counts
  capture disarm             stop recording (the entries so far stay)
  capture read [BASE]        print the recorded entries, one "delta pins" line
                             each, after a "# capture group G mask M" line
                             (threads stopped)   [PC: --save F also writes them to F]
  capture listing [BASE] [--clock HZ] [--names 2=SCL,3=SDA]
                             timing listing of the recorded entries
  capture decode PROTO [BASE] [--clock HZ] [--KEY VALUE ...]
                             decode the entries; PROTO and its keys (bit
                             numbers 0-3 inside the group, periods in cycles):
                               uart --bit 2 --period N (or --baud B with --clock)
                               spi  --sck 0 --mosi 1 --csn 2 [--miso 3]
                               i2c  --scl 2 --sda 3
                               usb  --dp 0 --dm 1 --bit_cycles 32
                               manchester --p 0 --n 1 --clk_ns 25.0
                             also --initial V (group level before the trigger)
                             and --tail N (cycles the last level is held)
                             [listing and decode, PC: run on the PC; --file F
                             decodes a saved "capture read" instead of the board]
  capture ... --group G      the pin group, if not the one in CAP_CFG
  drain                      print the recorded entries (delta pins)
  replay GROUP MASK BASE LEN start a replay (LEN 0: the last capture's length)
  selftest                   run the built-in self-tests
  Keyer-N (several tiles):
  --core K COMMAND ...       send the command's transactions to tile K only
  mcid                       number of tiles and front-end version
  coresel [MASK]             set (and print) the tile select, bit k = tile k
  own [MASK ...]             set (and print) the owners of pins 0-7, 18-23
  pass [BYTE ...]            set (and print) PASS, in own's order: 80 enable,
                             40 XOR with the owner's bit, low 4 bits the source pin 0-15
  loop [BYTE ...]            set (and print) LOOP for ui3..ui7: 80 enable, low 3 bits uo q
  irqsrc                     which tiles raise IRQ (bit k = tile k)
"""


def _options(args):
    """Split [positional ...] [--key value ...]; values are decimal numbers
    (an int if possible, else a float) or kept as text."""
    pos, opts, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            if i + 1 >= len(args):
                raise KeyerError("option %s needs a value" % a)
            v = args[i + 1]
            try:
                v = int(v)
            except ValueError:
                try:
                    v = float(v)
                except ValueError:
                    pass
            opts[a[2:]] = v
            i += 2
        else:
            pos.append(a)
            i += 1
    return pos, opts


def format_capture(entries, group, mask):
    """The text of `capture read`: a header line, then one "delta pins" line
    per entry (parse_capture() reads it back)."""
    lines = ["# capture group %d mask %X entries %d" % (group, mask, len(entries))]
    return "\n".join(lines + ["%4d %X" % e for e in entries])


async def _capture_command(host, args):
    sub = args[0]
    if sub == "status":
        st = await host.cr_status()
        n, k = await host.cr_counts()
        return "capture %s%s%s%s | replay %s%s%s | recorded %d applied %d" % (
            "active" if st["capture_active"] else "idle", " triggered" if st["triggered"] else "",
            " done" if st["capture_done"] else "", " OVERFLOW" if st["overflow"] else "",
            "active" if st["replay_active"] else "idle", " done" if st["replay_done"] else "",
            " UNDERRUN" if st["underrun"] else "", n, k)
    if sub == "disarm":
        await host.capture_disarm()
        return "disarmed"
    pos, opts = _options(args[1:])
    if sub == "decode":
        pos = pos[1:]
    base = int(pos[0], 16) if pos else None
    group, mask = (await host.capture_settings())[:2]
    if "group" in opts:
        group = opts["group"]
    entries = await host.capture_read(base)
    if sub == "read":
        return format_capture(entries, group, mask)
    from keyerhost_pc import capture_report       # listing and decoders: the PC half, loaded only here
    return capture_report(sub, args[1:], entries, group, mask)


async def command(host, argv):
    """Run one command; returns the text to print."""
    def num(s):
        return int(s, 16)
    if argv and argv[0] == "--core":
        if len(argv) < 3:
            raise KeyerError("--core K COMMAND ...")
        # the command's transactions go to tile K only (CoreSelect writes
        # CORESEL before each); afterwards the tile select is put back as it
        # was, so a later command without --core goes where it went before
        # (BUGS 142). Not after `reset` (which sets it to tile 0) or
        # `coresel` (which sets it on purpose).
        prev = (await host.read(R_CORESEL, 1))[0]
        inner = KeyerHost(host.t, host.poll_idle, host.poll_limit, core=int(argv[1]))
        try:
            return await command(inner, argv[2:])
        finally:
            if argv[2] not in ("reset", "coresel"):
                await host.write(R_CORESEL, [prev])
    cmd, args = argv[0], argv[1:]
    if cmd == "mcid":
        return "tiles %d front end version %d" % await host.mcid()
    if cmd == "coresel":
        return "coresel %02X" % await host.coresel(num(args[0]) if args else None)
    if cmd == "own":
        return "own " + " ".join("%02X" % b for b in await host.own([num(a) for a in args] if args else None))
    if cmd == "pass":
        return "pass " + " ".join("%02X" % b for b in await host.passthru([num(a) for a in args] if args else None))
    if cmd == "loop":
        return "loop " + " ".join("%02X" % b for b in await host.loop([num(a) for a in args] if args else None))
    if cmd == "irqsrc":
        return "irqsrc %02X" % await host.irqsrc()
    if cmd == "id":
        return "id 0x%02X version %d" % await host.id()
    if cmd == "status":
        st = await host.status()
        return "running %s halted %s blocked %s levels %s" % (st["running"], st["halted"], st["blocked"], await host.levels())
    if cmd == "reset":
        await host.reset()
        return "reset"
    if cmd == "load":
        await host.stop()
        await host.load_program([num(a) for a in args])
        await host.set_pc(0, 0)            # a program starts at word 0, not where the last one stopped (BUGS 141)
        await host.set_pc(1, 0)
        return "loaded %d words" % len(args)
    if cmd == "pc":
        await host.set_pc(int(args[0]), num(args[1]))
        return "pc%d = 0x%02X" % (int(args[0]), await host.get_pc(int(args[0])))   # 3 digits past 0xFF
    if cmd == "run":
        await host.run(num(args[0]))
        return "running %s" % (await host.status())["running"]
    if cmd == "stop":
        await host.stop()
        return "stopped"
    if cmd == "push":
        return "pushed %d" % await host.push(int(args[0]), [num(a) for a in args[1:]])
    if cmd == "pop":
        got = await host.pop(int(args[0]), int(args[1]) if len(args) > 1 else None)
        return " ".join("%02X" % b for b in got)
    if cmd == "pins":
        return "uio %02X ui %02X uo %02X | uio_out %02X uio_oe %02X" % (await host.pins() + await host.pinout())
    if cmd == "capture" and args and args[0] in ("read", "listing", "decode", "status", "disarm"):
        return await _capture_command(host, args)
    if cmd == "capture":
        g, m, tp, tm, base, ln = [num(a) for a in args]
        await host.capture_config(g, m, tp, tm, base, ln)
        await host.capture_arm()
        return "armed"
    if cmd == "drain":
        return "\n".join("%4d %X" % e for e in await host.capture_drain())
    if cmd == "replay":
        g, m, base, ln = [num(a) for a in args]
        await host.replay_config(g, m, base, ln)
        await host.replay_start()
        return "replay started"
    if cmd == "selftest":
        return "selftest passed, ISA version %d" % await selftest_all(host)
    raise KeyerError("unknown command %r\n%s" % (cmd, USAGE))


_board = None       # the board transport of this interpreter session


def main(argv):
    """On the board: keyerhost.main(["status"]). The first call of an
    interpreter session creates the board transport and, if the SDK is
    there, selects, clocks and resets the project; later calls (and later
    mpremote invocations, which keep the interpreter) reuse it, so the chip
    keeps its state between commands. `reset` resets it on purpose."""
    global _board
    if _board is None:
        transport = BoardTransport()
        try:
            transport.setup()
        except ImportError:
            pass
        _board = transport
    print(run_sync(command(KeyerHost(_board), argv)))


def __getattr__(name):
    # Everything of the PC half (tools/keyerhost_pc.py) is a name of this
    # module too, for CPython callers (`keyerhost.SimTransport`,
    # `from keyerhost import decode_capture`); it is loaded on first use, so
    # the board never compiles it unless asked to.
    if name.startswith("__"):
        raise AttributeError(name)
    import keyerhost_pc
    try:
        return getattr(keyerhost_pc, name)
    except AttributeError:
        raise AttributeError("module 'keyerhost' has no attribute %r" % name)


if __name__ == "__main__":
    import sys
    if sys.implementation.name == "micropython":
        main(sys.argv[1:] or ["selftest"])
    else:
        import keyerhost_pc
        sys.exit(keyerhost_pc._pc_main(sys.argv[1:]))
