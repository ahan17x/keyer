"""FlexRay: a receiving node's view of one channel, written from the FlexRay
Protocol Specification V2.1 Rev. A (facts.md SK2.1) and the TJA1080A data
sheet (SK2.2), not from sigrok's decoder.

What a frame looks like on the RxD line of the bus driver (K2.x ids are rows
of facts.md):

    idle HIGH (RxD high while the bus is idle, K2.14)
    TSS   LOW for gdTSSTransmitter bits (3 to 5 at 2.5 Mbit/s, K2.8)
    FSS   one HIGH bit (K2.9)
    for each byte of header (5), payload (2 * length) and frame CRC (3):
          BSS = HIGH, LOW (K2.10), then the 8 bits, most significant first
    FES   LOW, HIGH (K2.11)
    idle  HIGH; a receiver needs cChannelIdleDelimiter = 11 HIGH bits to see
          the channel idle again (K2.12)

Header (40 bits, K2.15 to K2.19): reserved, payload preamble indicator,
null frame indicator, sync frame indicator, startup frame indicator, frame
ID (11), payload length in two-byte words (7), header CRC (11), cycle count
(6). The header CRC covers sync, startup, ID and length (20 bits; K2.20);
the frame CRC covers every header and payload bit from the reserved bit on
(K2.21). Both use the register algorithm of the specification's section
4.5.1 (K2.22).

The receiver samples each bit in its middle and re-synchronises on the
HIGH-to-LOW edge inside every byte start sequence, as the specification's
decoder does (its section 3.2.2 uses that edge for bit synchronisation).
"""

import bisect
import collections

BIT_RATE = 2_500_000           # K2.5, K2.6: 2.5 Mbit/s, gdBit = 400 ns
TSS_MIN, TSS_MAX = 3, 5        # K2.8: gdTSSTransmitter at 2.5 Mbit/s
CID = 11                       # K2.12: cChannelIdleDelimiter
HCRC_POLY, HCRC_INIT, HCRC_SIZE = 0x385, 0x01A, 11          # K2.20
CRC_POLY, CRC_SIZE = 0x5D6DCB, 24                            # K2.21
CRC_INIT = {"A": 0xFEDCBA, "B": 0xABCDEF}                    # K2.21


def crc(bits, size, init, poly):
    """Section 4.5.1 of the specification, bit by bit in network order."""
    reg = init
    top = 1 << (size - 1)
    mask = (1 << size) - 1
    for b in bits:
        nxt = (1 if b else 0) ^ (1 if reg & top else 0)
        reg = (reg << 1) & mask
        if nxt:
            reg ^= poly
    return reg


def bits_of(data, n=8):
    """The bits of `data` (bytes, or an int of n bits), most significant first."""
    if isinstance(data, int):
        return [(data >> (n - 1 - i)) & 1 for i in range(n)]
    out = []
    for b in data:
        out += [(b >> (7 - i)) & 1 for i in range(8)]
    return out


def header_crc(sync, startup, fid, length):
    return crc([sync, startup] + bits_of(fid, 11) + bits_of(length, 7),
               HCRC_SIZE, HCRC_INIT, HCRC_POLY)


def frame_crc(header_and_payload, channel="A"):
    return crc(bits_of(header_and_payload), CRC_SIZE, CRC_INIT[channel], CRC_POLY)


Frame = collections.namedtuple(
    "Frame", "reserved ppi nf sync startup fid length hcrc cycle payload")


def header_bytes(f):
    """The five header bytes in transmission order."""
    v = 0
    for x, n in ((f.reserved, 1), (f.ppi, 1), (f.nf, 1), (f.sync, 1), (f.startup, 1),
                 (f.fid, 11), (f.length, 7), (f.hcrc, 11), (f.cycle, 6)):
        v = (v << n) | (x & ((1 << n) - 1))
    return bytes((v >> (32 - 8 * i)) & 0xFF for i in range(5))


def make_frame(fid, cycle, payload, sync=0, startup=0, ppi=0, nf=1):
    """A frame with its header CRC filled in (the host's job, K2.20)."""
    assert len(payload) % 2 == 0 and len(payload) <= 254
    length = len(payload) // 2
    return Frame(0, ppi, nf, sync, startup, fid, length,
                 header_crc(sync, startup, fid, length), cycle, bytes(payload))


def parse_header(h):
    v = int.from_bytes(bytes(h), "big")
    fields = []
    pos = 40
    for n in (1, 1, 1, 1, 1, 11, 7, 11, 6):
        pos -= n
        fields.append((v >> pos) & ((1 << n) - 1))
    return fields


# ---------------------------------------------------------------- receiver

Received = collections.namedtuple(
    "Received", "frame crc errors tss_start fss_start fes_end idle_after")


class Line:
    """A level as a function of time from an edge list [(t, level)]."""

    def __init__(self, edges):
        self.t = [e[0] for e in edges]
        self.v = [e[1] for e in edges]

    def level(self, t):
        i = bisect.bisect_right(self.t, t) - 1
        return self.v[i] if i >= 0 else self.v[0]

    def next_edge(self, t, level=None):
        """The first edge strictly after t (to `level` if given), or None."""
        i = bisect.bisect_right(self.t, t)
        while i < len(self.t):
            if level is None or self.v[i] == level:
                return self.t[i]
            i += 1
        return None


def receive(edges, bit, channel="A", t_end=None):
    """Decode every frame on an RxD edge list (times in any unit; `bit` is
    one bit time in the same unit). Returns [Received]. A frame whose bits
    run past the recording is returned with the error 'truncated'."""
    line = Line(edges)
    end = t_end if t_end is not None else (edges[-1][0] + 100 * bit if edges else 0)
    out = []
    t = edges[0][0] if edges else 0
    while True:
        fall = line.next_edge(t, 0) if line.level(t) == 1 else t
        if fall is None or fall >= end:
            break
        rise = line.next_edge(fall, 1)
        if rise is None:
            break
        errors = []
        tss_bits = (rise - fall) / bit
        if not (TSS_MIN - 0.25 <= tss_bits <= TSS_MAX + 0.25):
            errors.append("TSS of %.2f bits (3 to 5)" % tss_bits)
        fss = rise
        if line.level(fss + 0.5 * bit) != 1:
            errors.append("FSS not HIGH")
        anchor = fss + bit            # the start of the first BSS
        data = []
        nbytes = 5
        k = 0
        truncated = False
        while k < nbytes:
            if anchor + 10 * bit > end:
                truncated = True
                break
            if line.level(anchor + 0.5 * bit) != 1:
                errors.append("BSS of byte %d: first bit not HIGH" % k)
            f = line.next_edge(anchor + 0.5 * bit, 0)
            if f is None or abs(f - (anchor + bit)) > 0.5 * bit:
                errors.append("BSS of byte %d: no HIGH-to-LOW edge" % k)
                f = anchor + bit
            if line.level(f + 0.5 * bit) != 0:
                errors.append("BSS of byte %d: second bit not LOW" % k)
            byte = 0
            for j in range(8):
                byte = (byte << 1) | line.level(f + (1.5 + j) * bit)
            data.append(byte)
            anchor = f + 9 * bit
            k += 1
            if k == 5:
                nbytes = 5 + 2 * parse_header(data)[6] + 3
        if truncated:
            out.append(Received(None, None, errors + ["truncated"], fall, fss, None, None))
            break
        if line.level(anchor + 0.5 * bit) != 0 or line.level(anchor + 1.5 * bit) != 1:
            errors.append("FES is not LOW, HIGH")
        fes_end = anchor + 2 * bit
        r, ppi, nf, sync, startup, fid, length, hcrc, cycle = parse_header(data[:5])
        payload = bytes(data[5:5 + 2 * length])
        fr = Frame(r, ppi, nf, sync, startup, fid, length, hcrc, cycle, payload)
        got_crc = int.from_bytes(bytes(data[-3:]), "big")
        if hcrc != header_crc(sync, startup, fid, length):
            errors.append("header CRC 0x%03X, expected 0x%03X"
                          % (hcrc, header_crc(sync, startup, fid, length)))
        want = frame_crc(bytes(data[:-3]), channel)
        if got_crc != want:
            errors.append("frame CRC 0x%06X, expected 0x%06X" % (got_crc, want))
        if r != 0:
            errors.append("reserved bit is 1")
        if fid == 0:
            errors.append("frame ID 0")
        if startup and not sync:
            errors.append("startup frame that is not a sync frame")
        if not nf and ppi:
            errors.append("null frame with the payload preamble indicator set")
        nxt = line.next_edge(fes_end - 0.5 * bit, 0)
        idle_after = None if nxt is None else (nxt - fes_end) / bit
        if nxt is not None and idle_after < CID:
            errors.append("only %.2f idle bits after the FES (%d)" % (idle_after, CID))
        out.append(Received(fr, got_crc, errors, fall, fss, fes_end, idle_after))
        if nxt is None:
            break
        t = nxt - 1e-9
    return out
