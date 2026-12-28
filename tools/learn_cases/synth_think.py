"""Synthetic case for the learner's development (docs/LEARN.md): clock
pulses once at the start, then frames with a CRC that the device takes a
data-dependent time to work out before each. Not a catalogue protocol."""
SYNTH = True
FW = "think.s"
CLK_HZ = 12_000_000
TX = [18, 19]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return 600 + len(messages) * (26 * 60 + 6 * 30 + 150) + 200


def _crc8(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else c << 1
    return c


def judge(rig, messages):
    """The speaker takes a data-dependent time before each frame, so its
    own waveform is no yardstick to the cycle: the frames are read as a
    receiver would, the data line taken at every rising clock edge."""
    ck, dat = rig.edges(18), rig.edges(19)

    def level(t):
        v = dat[0][1]
        for x in dat:
            if x[0] > t:
                break
            v = x[1]
        return v

    bits = [level(t) for i, (t, v) in enumerate(ck) if i and v == 1]
    want = [1] * 8
    for m in messages:
        word = (m[0] << 16) | (m[1] << 8) | _crc8(m)
        want += [0] + [(word >> (23 - i)) & 1 for i in range(24)] + [1]
    assert bits == want, "read %s, want %s" % ("".join(map(str, bits)), "".join(map(str, want)))
