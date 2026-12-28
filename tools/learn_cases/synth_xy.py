"""Synthetic case for the learner's development (docs/LEARN.md): a clock
that never stops, a sync line and two data lines that each send a 20-bit
frame at the same time; an idle frame when no message waits. Not a
catalogue protocol."""
SYNTH = True
FW = "xy.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20, 21]
MESSAGE = [range(256)] * 4
N = 3


def cycles(messages, clk_hz):
    return (len(messages) + 4) * 20 * 40 + 200
