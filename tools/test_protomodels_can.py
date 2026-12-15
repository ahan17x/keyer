"""The CAN model against the specification's own numbers (docs/FACTS.md O20
to O28): the CRC-15 check value from the CRC catalogue, the stuffing rule,
a frame decoded back, arbitration between two model nodes, ACK and the
ACK error. Run: python3 -m pytest tools/test_protomodels_can.py -q
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import protomodels_can as pc  # noqa: E402


def test_crc15_check_value():
    # CRC-15/CAN: check = 0x059E over the ASCII bytes "123456789", MSB first
    # (FACTS O22, from the CRC catalogue S3)
    bits = []
    for ch in b"123456789":
        bits += pc.bits_of(ch, 8)
    assert pc.crc15(bits) == 0x059E


def test_crc15_by_polynomial_division():
    # O22 defines the CRC as the remainder of (bits * x^15) / generator; an
    # independent long division
    gen = (1 << 15) | 0x4599
    for msg in ([1], [0, 1, 1, 0, 1], [1] * 40, [1, 0] * 33):
        v = int("".join(map(str, msg)), 2) << 15
        for sh in range(v.bit_length() - 16, -1, -1):
            if v >> (sh + 15) & 1:
                v ^= gen << sh
        assert pc.crc15(msg) == v


def test_stuffing_rule():
    assert pc.stuff([0] * 5) == [0] * 5 + [1]
    assert pc.stuff([1] * 10) == [1] * 5 + [0] + [1] * 5 + [0]
    # a stuff bit starts the next run: 0 x5, stuff 1, then four 1s make five
    assert pc.stuff([0] * 5 + [1] * 4) == [0] * 5 + [1] + [1] * 4 + [0]
    assert pc.stuff([0, 1] * 10) == [0, 1] * 10


def run_bus(nodes, cycles, decoder=None, extra=None):
    """Wired-AND of the nodes' outputs, one cycle at a time."""
    drive = [1] * len(nodes)
    levels = []
    for c in range(cycles):
        level = min(drive + ([extra(c)] if extra else []))
        levels.append(level)
        if decoder:
            decoder.on_level(c, level)
        drive = [n.on_cycle(c, level) for n in nodes]
    return levels


def test_decoder_reads_an_encoded_frame():
    bit, sample = 40, 35
    lv = [1] * 50 + [x for x in pc.frame_levels(0x123, b"\x01\xff\x00", acked=True) for _ in range(bit)] + [1] * 400
    d = pc.CanDecoder(bit, sample)
    for c, v in enumerate(lv):
        d.on_level(c, v)
    assert d.errors == []
    (f,) = d.frames
    assert (f["id"], f["dlc"], f["data"], f["crc_ok"], f["acked"]) == (0x123, 3, b"\x01\xff\x00", True, True)
    assert f["start"] == 50


def test_decoder_flags_a_stuff_error():
    bit, sample = 20, 17
    lv = pc.stuff(pc.frame_fields(0x7F0, b"")) # ID 0x7F0: 0 1111111 0000 ...
    i = lv.index(1)
    # find a stuff bit (the bit after five equal bits) and flip it
    run, last = 0, None
    for k, b in enumerate(lv):
        run = run + 1 if b == last else 1
        last = b
        if run == 5:
            lv[k + 1] = b
            break
    wave = [1] * 30 + [x for x in lv for _ in range(bit)] + [1] * 600
    d = pc.CanDecoder(bit, sample)
    for c, v in enumerate(wave):
        d.on_level(c, v)
    assert d.errors and d.errors[0][0] == "stuff error"
    assert i >= 0


def test_two_nodes_arbitrate_lower_id_wins_and_loser_retries():
    bit, sample = 32, 28
    a, b = pc.CanNode(bit, sample), pc.CanNode(bit, sample)
    a.queue(0x245, b"\xaa")
    b.queue(0x244, b"\x55\x01")          # lower ID: wins
    d = pc.CanDecoder(bit, sample)
    run_bus([a, b], 400 * bit, d)
    assert d.errors == []
    assert [(f["id"], f["data"], f["acked"]) for f in d.frames] == [
        (0x244, b"\x55\x01", True), (0x245, b"\xaa", True)]
    assert [x[1] for x in a.lost] == [0x245] and b.lost == []
    assert [s["id"] for s in a.sent] == [0x245] and [s["id"] for s in b.sent] == [0x244]
    assert [f["id"] for f in a.received] == [0x244]
    assert [f["id"] for f in b.received] == [0x245]
    # the retry starts in the first bit after the intermission (O23)
    first, second = d.frames
    assert second["start"] == first["end"] - sample + 4 * bit


def test_alone_on_the_bus_gets_an_ack_error_and_retries():
    bit, sample = 20, 17
    a = pc.CanNode(bit, sample)
    a.queue(0x100, b"")
    d = pc.CanDecoder(bit, sample)
    run_bus([a], 300 * bit, d)
    assert len(a.ack_errors) >= 2 and a.sent == []
    assert all(f["acked"] is False for f in d.frames if f["acked"] is not None)
