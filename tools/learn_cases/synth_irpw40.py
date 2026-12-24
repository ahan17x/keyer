"""Synthetic case for the learner's development (docs/LEARN.md): a pulse
width code of 40 kHz carrier bursts, 32 bits; a message with many ones
does not fit the capture memory. Not a catalogue protocol."""
SYNTH = True
FW = "irpw40.s"
CLK_HZ = 2_000_000
TX = [18]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (96 + 24 + 32 * 96 + 1020) + 100) * 50


def judge(rig, messages):
    """What a receiver reads: a leader, 32 bits by the length of each
    burst; the frames in order are the messages. The pause between frames
    is not judged (it must be over 60 periods)."""
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "synth"))
    import bursts as B
    got = []
    for f in B.frames(rig.edges(TX[0]), 50, 60):
        assert len(f) == 33, "a frame of %d bursts" % len(f)
        assert B.near(f[0][0], 96, 0.05) and B.near(f[0][1], 24), "leader %r" % (f[0],)
        v = 0
        for k, (n, q) in enumerate(f[1:]):
            assert (B.near(n, 36, 0.1) or B.near(n, 72, 0.1)) and (q is None or B.near(q, 24)), "bit %d: %r" % (k, (n, q))
            v |= (1 if n > 54 else 0) << k
        got.append([(v >> (8 * i)) & 255 for i in range(4)])
    assert got == [list(m) for m in messages], "sent %r, read %r" % (messages, got)
