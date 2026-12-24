"""Synthetic case for the learner's development (docs/LEARN.md): a pulse
distance code of 38 kHz carrier bursts with a leader, 32 bits. One message
fits the capture memory, two back to back do not. Not a catalogue protocol."""
SYNTH = True
FW = "irpd32.s"
CLK_HZ = 1_000_000
TX = [21]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (342 + 171 + 32 * 85 + 21 + 1530) + 100) * 26


def judge(rig, messages):
    """What a receiver reads: a leader, 32 bits by the pause after each
    burst, a closing burst; the frames in order are the messages. The
    pause between frames is not judged (it must be over 400 periods)."""
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "synth"))
    import bursts as B
    got = []
    for f in B.frames(rig.edges(TX[0]), 26, 400):
        assert len(f) == 34, "a frame of %d bursts" % len(f)
        assert B.near(f[0][0], 342, 0.05) and B.near(f[0][1], 171, 0.1), "leader %r" % (f[0],)
        v = 0
        for k, (n, q) in enumerate(f[1:33]):
            assert B.near(n, 21) and (B.near(q, 21) or B.near(q, 64)), "bit %d: %r" % (k, (n, q))
            v |= (1 if q > 42 else 0) << k
        assert B.near(f[33][0], 21), "closing burst %r" % (f[33],)
        b = [(v >> (8 * i)) & 255 for i in range(4)]
        assert b[1] == b[0] ^ 255 and b[3] == b[2] ^ 255, "complement bytes wrong: %r" % b
        got.append([b[0], b[2]])
    assert got == [list(m) for m in messages], "sent %r, read %r" % (messages, got)
