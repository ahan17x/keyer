"""Synthetic case for the learner's development (docs/LEARN.md): serial
7E2, three characters a message, 38400 baud at 12 MHz (312.5 cycles a
bit, the timer at 313). Not a catalogue protocol."""
SYNTH = True
FW = "ser7e2.s"
CLK_HZ = 12_000_000
TX = [19]
MESSAGE = [range(128)] * 3
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * 3 * 11 + 12) * 313
