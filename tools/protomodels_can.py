"""CAN 2.0A protocol model: frame encoder, passive bus decoder and an active
node, for exercising fw/can.s on the golden model (and in lockstep on the
RTL). Written from the Bosch CAN Specification 2.0, Part A (docs/FACTS.md
S80, rows O20 to O27), not from the firmware.

Levels are the wired-AND bus: 0 = dominant, 1 = recessive (O20).

Frame (O21 to O24): SOF (0), ID-10 .. ID-0, RTR (0 for a data frame), two
reserved bits sent dominant (IDE and r0 in Part B terms), DLC3 .. DLC0, the
data bytes MSB first, CRC-15 (O22) over the destuffed SOF .. data; SOF to
the end of the CRC sequence stuffed (a complementary bit after five equal
bits, O24); then the CRC delimiter (1), the ACK slot (1 from the
transmitter, 0 from any receiver that accepts the frame), the ACK
delimiter (1), seven EOF bits (1) and three intermission bits (1).

Timing: `bit` cycles per bit, the sample point `sample` cycles after the
start of the bit. The decoder and the node hard-synchronise on the
falling edge that starts a frame while the bus is idle (O27): that cycle is
the start of the SOF bit. They do not resynchronise inside a frame; every
node in the tests runs from the same clock.

CanDecoder.on_level(cycle, level) records every frame it sees:
  frames   dicts: start (cycle of SOF), id, rtr, dlc, data (bytes), crc
           (received), crc_ok, acked (ACK slot dominant), stuffed (number of
           stuff bits), bits (the frame as sent on the bus, one level per
           bit, from SOF to the end of EOF, as far as it got), end (cycle
           of the last EOF sample), errors (list of strings)
  errors   (text, cycle) for anything outside the rules: "stuff error",
           "form error: <field>", "crc error", "dlc > 8"

CanNode is a CAN node: queue(frame) adds a frame to send; on_cycle(cycle,
level) returns the level the node drives this cycle (1 = released). It takes
part in arbitration (O25: sends recessive, reads dominant, withdraws and
becomes a receiver), acknowledges every frame with a good CRC that it did
not send (O23), retransmits a frame that lost arbitration or got no ACK as
soon as the bus is idle again (O25), and signals an ACK error with an
active error flag of six dominant bits (O26). Records: sent (frames sent
and acknowledged, with the cycle of the SOF), received (as CanDecoder),
lost (cycle, id) for every lost arbitration, ack_errors (cycle, id).
"""

CRC15_POLY = 0x4599


def crc15(bits):
    """CRC_RG of the specification (O22): initialised to 0, one destuffed bit
    at a time."""
    crc = 0
    for b in bits:
        nxt = (b & 1) ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if nxt:
            crc ^= CRC15_POLY
    return crc


def bits_of(value, n):
    return [(value >> (n - 1 - i)) & 1 for i in range(n)]


def frame_fields(ident, data=(), rtr=0, dlc=None):
    """Destuffed SOF .. CRC sequence as a list of bits."""
    if not 0 <= ident < 2048:
        raise ValueError("an 11-bit identifier")
    data = bytes(data)
    if dlc is None:
        dlc = len(data)
    assert 0 <= dlc <= 15 and len(data) == (0 if rtr else min(dlc, 8))
    b = [0] + bits_of(ident, 11) + [rtr, 0, 0] + bits_of(dlc, 4)
    for byte in data:
        b += bits_of(byte, 8)
    return b + bits_of(crc15(b), 15)


def stuff(bits):
    """Insert a complementary bit after every five equal bits (O24); a stuff
    bit counts as the first of the next run."""
    out, last, run = [], None, 0
    for b in bits:
        out.append(b)
        run = run + 1 if b == last else 1
        last = b
        if run == 5:
            out.append(1 - b)
            last, run = 1 - b, 1
    return out


def frame_levels(ident, data=(), rtr=0, acked=True):
    """The whole frame as the bus shows it, SOF to the end of EOF."""
    return stuff(frame_fields(ident, data, rtr)) + [1, 0 if acked else 1, 1] + [1] * 7


class _Rx:
    """Field parser for one frame, fed one sampled bus level per bit."""

    def __init__(self, start):
        self.f = dict(start=start, id=None, rtr=None, dlc=None, data=b"", crc=None,
                      crc_ok=None, acked=None, stuffed=0, bits=[], end=None, errors=[])
        self.d = []           # destuffed bits
        self.last, self.run = None, 0
        self.need = None      # destuffed length up to the end of the CRC
        self.tail = None      # bit index after the CRC sequence (fixed form)
        self.done = False

    def bit(self, v):
        """Returns an error string, or None."""
        f = self.f
        f["bits"].append(v)
        if self.tail is None:
            if self.run == 5:                       # a stuff bit is due
                if v == self.last:
                    return "stuff error"
                f["stuffed"] += 1
                self.last, self.run = v, 1
                if self.need is not None and len(self.d) == self.need:
                    self.tail = 0
                return None
            self.run = self.run + 1 if v == self.last else 1
            self.last = v
            self.d.append(v)
            n = len(self.d)
            if n == 1 and v != 0:
                return "form error: sof"
            if n == 19:
                d = self.d
                f["id"] = int("".join(map(str, d[1:12])), 2)
                f["rtr"] = d[12]
                f["dlc"] = int("".join(map(str, d[15:19])), 2)
                nbytes = 0 if f["rtr"] else min(f["dlc"], 8)
                if f["dlc"] > 8:
                    f["errors"].append("dlc > 8")
                self.need = 19 + 8 * nbytes + 15
            if self.need is not None and n == self.need:
                body = self.d[:-15]
                f["data"] = bytes(int("".join(map(str, body[19 + 8 * i:27 + 8 * i])), 2)
                                  for i in range((len(body) - 19) // 8))
                f["crc"] = int("".join(map(str, self.d[-15:])), 2)
                f["crc_ok"] = f["crc"] == crc15(body)
                if self.run != 5:
                    self.tail = 0
            return None
        # fixed form: CRC delimiter, ACK slot, ACK delimiter, EOF x 7
        k = self.tail
        self.tail += 1
        if k == 0:
            return None if v == 1 else "form error: crc delimiter"
        if k == 1:
            self.f["acked"] = v == 0
            return None
        if k == 2:
            return None if v == 1 else "form error: ack delimiter"
        if v != 1:
            return "form error: eof"
        if k == 9:
            self.done = True
        return None


class CanDecoder:
    """Passive: samples the bus and records frames (module docstring)."""

    def __init__(self, bit, sample):
        assert 0 < sample < bit
        self.bit, self.sample = bit, sample
        self.frames, self.errors = [], []
        self.prev = 1
        self.rx = None
        self.t0 = None          # cycle of the current bit grid's origin
        self.k = 0              # bits sampled in this frame
        self.idle_from = 0      # cycle from which the bus counts as idle
        self.recessive = 0      # consecutive recessive samples after an error

    def on_level(self, cycle, level):
        if self.rx is None:
            if self.prev == 1 and level == 0 and cycle >= self.idle_from:
                self.rx = _Rx(cycle)
                self.t0, self.k = cycle, 0
            self.prev = level
            return
        self.prev = level
        if cycle != self.t0 + self.k * self.bit + self.sample:
            return
        self.k += 1
        if self.rx.f["errors"] and self.rx.f["errors"][-1] == "aborted":
            # after an error: wait for 11 recessive bits (error delimiter and
            # intermission) before the bus is idle again
            self.recessive = self.recessive + 1 if level == 1 else 0
            if self.recessive >= 11:
                self.rx = None
            return
        err = self.rx.bit(level)
        if err:
            self.errors.append((err, cycle))
            self.rx.f["errors"] += [err, "aborted"]
            self.frames.append(self.rx.f)
            self.recessive = 0
            return
        if self.rx.done:
            f = self.rx.f
            f["end"] = cycle
            if f["crc_ok"] is False:
                self.errors.append(("crc error", cycle))
            self.frames.append(f)
            self.rx = None
            # intermission: three recessive bits from the end of EOF's bit
            self.idle_from = self.t0 + (self.k + 3) * self.bit


class CanNode:
    """Active node (module docstring)."""

    def __init__(self, bit, sample, ack=True):
        assert 0 < sample < bit
        self.bit, self.sample, self.ack = bit, sample, ack
        self.pending = []
        self.sent, self.received, self.lost, self.ack_errors = [], [], [], []
        self.prev = 1
        self.mode = "idle"      # idle, frame, error
        self.tx = None          # the frame being sent: list of bus levels to SOF..CRC end
        self.out = 1
        self.t0 = 0
        self.k = 0
        self.idle_from = 0
        self.flag_left = 0
        self.recessive = 0
        self.rx = None
        self.transmitting = False

    def queue(self, ident, data=()):
        self.pending.append((ident, bytes(data)))

    def _start(self, cycle, transmit):
        self.mode, self.t0, self.k = "frame", cycle, 0
        self.rx = _Rx(cycle)
        self.transmitting = transmit
        if transmit:
            ident, data = self.pending[0]
            self.tx = stuff(frame_fields(ident, data))

    def _bit_level(self, i):
        """Level this node drives during bit i of the frame."""
        if self.transmitting:
            if i < len(self.tx):
                return self.tx[i]
            return 1                                   # delimiter, ACK slot, EOF
        if self.ack and self.rx.tail == 1 and self.rx.f["crc_ok"]:
            return 0                                   # ACK slot
        return 1

    def on_cycle(self, cycle, level):
        """`level` is the bus during this cycle; returns what to drive next
        cycle."""
        prev, self.prev = self.prev, level
        if self.mode == "idle":
            if prev == 1 and level == 0 and cycle >= self.idle_from:
                self._start(cycle, False)              # hard sync on someone's SOF
                self.out = 1
            elif self.pending and cycle + 1 >= self.idle_from and level == 1:
                self._start(cycle + 1, True)           # our SOF starts next cycle
                self.out = 0
                return self.out
            else:
                return 1
        t = cycle - self.t0
        if t < 0:
            return self.out
        if self.mode == "error":
            if t == self.k * self.bit + self.sample:
                self.k += 1
                if self.flag_left:
                    self.flag_left -= 1
                else:
                    self.recessive = self.recessive + 1 if level == 1 else 0
                    if self.recessive >= 11:
                        self.mode = "idle"
                        self.idle_from = cycle + 1
            if t % self.bit == 0 and t // self.bit >= self.k:
                self.out = 0 if self.flag_left else 1
            return self.out
        if t % self.bit == 0:
            self.out = self._bit_level(t // self.bit)
        if t == self.k * self.bit + self.sample:
            i = self.k
            self.k += 1
            sent = self._bit_level(i)
            err = None
            if self.transmitting and sent != level:
                rx = self.rx
                data_bit = rx.tail is None and rx.run != 5
                in_arb = data_bit and 1 <= len(rx.d) <= 12      # ID-10 .. ID-0, RTR
                ack_slot = rx.tail == 1
                if sent == 1 and in_arb:
                    self.lost.append((cycle, self.pending[0][0]))
                    self.transmitting = False          # arbitration lost: receiver now
                    self.out = 1
                elif not (sent == 1 and ack_slot):
                    err = "bit error"
            err = err or self.rx.bit(level)
            if self.transmitting and self.rx.tail == 2 and not self.rx.f["acked"] and not err:
                err = "ack error"
                self.ack_errors.append((cycle, self.pending[0][0]))
            if err:
                self.mode, self.flag_left, self.recessive = "error", 6, 0
                self.t0, self.k = self.t0 + (i + 1) * self.bit, 0
                self.out = 1
                return self.out
            if self.rx.done:
                f = self.rx.f
                f["end"] = cycle
                if self.transmitting:
                    ident, data = self.pending.pop(0)
                    self.sent.append(dict(id=ident, data=data, start=f["start"]))
                else:
                    self.received.append(f)
                self.mode = "idle"
                self.idle_from = self.t0 + (self.k + 3) * self.bit
                self.transmitting = False
                self.out = 1
        return self.out
