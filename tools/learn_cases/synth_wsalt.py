"""Synthetic case for the learner's development (docs/LEARN.md): two
16-bit words to a message with a word select, the clock only while a
message is sent. Not a catalogue protocol."""
SYNTH = True
FW = "wsalt.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 4
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (32 * 24 + 140) + 300
