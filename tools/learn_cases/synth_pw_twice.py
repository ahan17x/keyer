"""Synthetic case for the learner's development (docs/LEARN.md): a pulse
width frame of two bytes that is sent twice with a gap. Not a catalogue
protocol."""
SYNTH = True
FW = "pw_twice.s"
CLK_HZ = 12_000_000
TX = [22]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (2 * (12 + 16 * 4 + 40) + 80) + 10) * 240
