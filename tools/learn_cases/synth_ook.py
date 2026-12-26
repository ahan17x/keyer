"""Synthetic case for the learner's development (docs/LEARN.md): a pulse
code of carrier bursts. Not a catalogue protocol."""
SYNTH = True
FW = "ook.s"
CLK_HZ = 12_000_000
TX = [18]
MESSAGE = [range(256)]
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (64 + 32 + 16 * 64 + 16 + 400) + 100) * 158
