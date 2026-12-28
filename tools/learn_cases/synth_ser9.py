"""Synthetic case for the learner's development (docs/LEARN.md): serial
with nine data bits (9N1), two characters a message, each given as its low
byte and its ninth bit. Not a catalogue protocol."""
SYNTH = True
FW = "ser9.s"
CLK_HZ = 60_000_000
TX = [18]
MESSAGE = [range(256), [0, 1], range(256), [0, 1]]
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * 2 * 12 + 12) * 240
