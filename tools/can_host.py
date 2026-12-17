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


# ---- two tiles of a Keyer-N chip on one CAN wire (uio0, D-064) ------------------

async def pair(transport, frames, clk_hz=None, limit_polls=400):
    """Run fw/can.s on tiles 0 and 1 of a Keyer-N chip, uio0 owned by both
    (the wired-AND of SEMANTICS 16.3), and send frames[k] (a list of (id,
    data)) from tile k. Both tiles start in the same cycle (one CTRL write
    to both). Returns, per tile, (records, tx) where records are the parsed
    OUTBOX0 records (every frame on the wire, its own included) and tx the
    OUTBOX1 bytes (1 sent, 2 lost and retrying). `transport` is any
    keyerhost transport: SerialTransport on the board, ModelTransport on the
    Keyer-N model. fw/can.s is built for clk_hz, keyerhost.CLOCK_HZ (the
    chip's 60 MHz, D-066) if None."""
    import os
    import keyerasm
    from keyerhost import CLOCK_HZ, CoreSelect, KeyerHost
    if clk_hz is None:
        clk_hz = CLOCK_HZ
    fw = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw", "can.s")
    with open(fw) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": clk_hz})
    both = KeyerHost(CoreSelect(transport, 0b11))
    tiles = [KeyerHost(transport, core=k) for k in range(2)]
    await both.stop()
    await both.load_program(keyerasm.to_list(words, size=max(words) + 1))   # the words it has, as before 512-word images
    await both.set_pc(1, syms["feed"])
    await tiles[0].own([0b11] + [0b01] * 13)            # the CAN wire shared, the rest tile 0's
    queues = [[pack_frame(i, d) for i, d in fr] for fr in frames]
    for k in range(2):                                   # the first frame of each before the start
        if queues[k]:
            await tiles[k].push(1, queues[k].pop(0))
    await both.run(0b11)
    rx, tx = [[], []], [[], []]
    want = sum(len(f) for f in frames)
    for _ in range(limit_polls):
        for k in range(2):
            rx[k] += await tiles[k].pop(0)
            tx[k] += await tiles[k].pop(1)
            if queues[k] and (await tiles[k].levels())[2] <= 16 - FRAME_BYTES:
                await tiles[k].push(1, queues[k].pop(0))
        recs = [parse_records(r)[0] for r in rx]
        if all(len(r) >= want for r in recs) and all(t.count(1) == len(f) for t, f in zip(tx, frames)):
            break
        await transport.idle(2000)
    await both.stop()
    return [(parse_records(rx[k])[0], tx[k]) for k in range(2)]


def main(argv=None):
    """python3 tools/can_host.py --serial PORT [--clk HZ]: the two-tile
    exchange of BENCH 5 on the board (0x244 from tile 0, 0x245 from tile 1).
    --clk is the chip's clock, 60 MHz by default (D-066); the Tang Primer
    25K build runs at 50 MHz: --clk 50000000 there."""
    import argparse
    import keyerhost
    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("--serial", required=True)
    ap.add_argument("--clk", type=int, default=keyerhost.CLOCK_HZ,
                    help="the chip's clock, Hz (default %(default)s; the Tang Primer build: 50000000)")
    a = ap.parse_args(argv)
    frames = [[(0x244, b"\x01\x02\x03")], [(0x245, b"\xAA")]]
    t = keyerhost.SerialTransport(a.serial, clock_hz=a.clk)
    try:
        got = keyerhost.run_sync(pair(t, frames, a.clk))
    finally:
        t.close()
    ok = True
    for k, (recs, tx) in enumerate(got):
        print("tile %d: sent %s" % (k, " ".join("%02X" % b for b in tx)))
        for r in recs:
            print("  id 0x%03X data %s %s" % (r["id"], r["data"].hex(" "), "ok" if r["ok"] else "ERROR"))
        ok &= [(r["id"], r["data"], r["ok"]) for r in recs] == [(0x244, b"\x01\x02\x03", True), (0x245, b"\xAA", True)]
    ok &= got[0][1] == [1] and got[1][1] == [2, 1]
    print("pair OK" if ok else "pair NOT OK")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
