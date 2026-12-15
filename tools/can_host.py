"""Host side of fw/can.s: pack a frame for INBOX1, read the records from
OUTBOX0. Written from the CAN 2.0A frame layout (docs/FACTS.md O21) and
the host protocol in the firmware's header, not from its code.

A record is the destuffed bits from ID-10 to the last CRC bit (33 + 8n
bits, n = min(DLC, 8)) MSB first in 5 + n bytes, then two status bytes:
the receiver's CRC register after the last CRC bit, low byte first. Both
0 means the CRC was good; bit 0 of the first set means an error ended the
frame (the record is then padded with 0 bits).
"""

FRAME_BYTES = 12


def frame_bits(ident, data=(), rtr=0, dlc=None):
    """SOF .. the last data bit, without stuffing or CRC."""
    data = bytes(data)
    if dlc is None:
        dlc = len(data)
    assert 0 <= ident < 2048 and 0 <= dlc <= 15 and len(data) == min(dlc, 8)
    bits = [0] + [(ident >> (10 - i)) & 1 for i in range(11)] + [rtr, 0, 0]
    bits += [(dlc >> (3 - i)) & 1 for i in range(4)]
    for b in data:
        bits += [(b >> (7 - i)) & 1 for i in range(8)]
    return bits


def pack_frame(ident, data=(), rtr=0, dlc=None):
    """The 12 bytes the host pushes into INBOX1."""
    bits = frame_bits(ident, data, rtr, dlc)
    bits += [0] * (8 * FRAME_BYTES - len(bits))
    return [sum(bits[8 * i + j] << (7 - j) for j in range(8)) for i in range(FRAME_BYTES)]


def parse_records(stream):
    """Split OUTBOX0 bytes into records: dicts with id, rtr, dlc, data, crc
    (the 15 CRC bits as sent), residue (16-bit status), ok, error, bits."""
    out, i = [], 0
    stream = list(stream)
    while i + 3 <= len(stream):
        dlc = ((stream[i + 1] & 3) << 2) | (stream[i + 2] >> 6)
        n = min(dlc, 8)
        size = 5 + n
        if i + size + 2 > len(stream):
            break
        rec = stream[i:i + size]
        bits = [(b >> (7 - j)) & 1 for b in rec for j in range(8)][:33 + 8 * n]
        val = lambda a, k: sum(bits[a + j] << (k - 1 - j) for j in range(k))  # noqa: E731
        residue = stream[i + size] | (stream[i + size + 1] << 8)
        out.append(dict(
            id=val(0, 11), rtr=bits[11], dlc=dlc,
            data=bytes(val(18 + 8 * j, 8) for j in range(n)),
            crc=val(18 + 8 * n, 15), residue=residue,
            ok=residue == 0, error=bool(residue & 1), bits=bits,
            pad=rec[-1] & 0x7F))
        i += size + 2
    return out, stream[i:]
