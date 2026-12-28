"""Synthetic case for the learner's development (docs/LEARN.md): a pulse
distance frame with a bit that changes from message to message (state
across messages). Not a catalogue protocol."""
SYNTH = True
FW = "toggle.s"
CLK_HZ = 12_000_000
TX = [18]
MESSAGE = [range(256)]
N = 3


def cycles(messages, clk_hz):
    return (len(messages) * (9 + 9 * 4 + 1 + 40) + 10) * 300
