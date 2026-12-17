# T2-41 `mcp230xx` (Microchip MCP230xx): judge report

Tier 2: sigrok's `mcp230xx` is stacked on `i2c`; the judge decodes
`["i2c:scl=scl:sda=sda", "mcp230xx:type=MCP23017"]` and no layer may show a
warning or error annotation.

## Role, pins, rate, clock

- **Role: Keyer is the I2C controller (master)**; the judge models the
  expanders (MCP23017 at 0x20 and 0x25, BANK = 0, sequential mode; nothing
  at 0x27). Why: the decoder's content is register writes and reads, and
  as controller the firmware produces all of it (control byte, register
  address, write data, the write-then-Sr read form the decoder requires)
  and must also receive (ACK bits, read data, which go to the outbox).
  The device role would need the expander's 22-byte register file, and
  Keyer has no data memory (8 registers per thread), plus 16 GPIO pins it
  does not have; a host-in-the-loop bridge would put a real-time inbox
  dependency inside every read. The controller role needs neither.
- **Pins**: SCL uio4 (pin 4), SDA uio5 (pin 5), open drain with the
  bench pull-ups. Inside the bench set (F-007); 2 of the 4 uio pins.
- **Rate**: I2C Standard-mode, at most 100 kHz (UM10204 table 11);
  suggested 5 us low / 5 us high, CLK_HZ / 200000 cycles per half period
  (300 at 60 MHz, 250 at 50 MHz, i.e. 150 / 125 slots). Plenty of room.
- **Judge clock**: 60 and 50 MHz (no lower `CLK_HZ`; a run is about 6 ms,
  ~370k cycles at 60 MHz). `rtl_case` runs 72,750 cycles at 60 MHz
  (60,625 at 50 MHz); no `RTL_CLK_HZ` needed.

## Host interface

Inbox: write `A, R, N, data x N`; read `0x80|A, R, N` (A = A2..A0,
R = 0x00..0x15, N = 1..8, R + N <= 0x16). Outbox per message: `0x00`
(control byte ACKed) or `0x01` (NACK: firmware sends STOP at once and
drops the message's data bytes), then for an ACKed read the N bytes.

## What the judge checks (test_judge_mcp230xx.py)

- `fits`: 256 words; `--check-timing` passes at 60 and 50 MHz and with no
  `-D`, and prints no LATE, UNBOUNDED or LIMIT line, even waived.
- `decodes` (60 and 50 MHz): 10 seeded messages (writes and reads of 1-8
  bytes to two expanders, one write and one read to the empty 0x27, a port
  read after direction/polarity writes). Checks the decoder's
  "Write/Read <REG>: hh" list against the expected list (register names
  from the datasheet's table, not from the decoder), no warnings, the
  expander model's errors (SDA driven high against the expander, SCL rising
  before the expander's data was valid), the model's byte log including the
  controller's ACK/NACK bits (NACK on the last byte read), and the outbox.
- `timing` (60 and 50 MHz): tLOW 4.7, tHIGH 4.0, SCL period 10 us,
  tHD;STA 4.0, tSU;STA 4.7, tSU;STO 4.0, tBUF 4.7, data changes 1 cycle to
  3.45 us after the SCL fall (tVD;DAT) and 250 ns before the rise
  (tSU;DAT), no SDA and SCL change in one cycle, every SCL edge inside a
  transfer, bus idle at the end. Before the first START (reset is not an
  edge) tBUF/tSU;STA are not checked.
- `broken`: SDA inverted over one bit of the first register byte.
- Self-checks (no firmware): the judge's own controller model decodes and
  passes timing at nominal timing and at two sets of limits, at both
  clocks; the timing check refuses seven waveforms that each break one
  limit; the expander model reports a push-pull SDA and a controller that
  ACKs the last byte; a broken copy fails; a `halt` firmware fails.
- `rtl_case`: write IODIRA/IODIRB = 0F/F0 at 0x20, read GPIOA/GPIOB
  (8 inbox bytes), check = decode only (plus the model's error list).
  Checked on the model controller at 60 and 50 MHz.

Run: 8 tests pass without firmware; the 8 firmware tests fail with
"fw/mcp230xx.s not found: the firmware has not been written yet". The
whole file runs in about 5 s now; with firmware it should take well under
a minute (about 1.1 M golden-model cycles in total).

## Fetched (2026-12-17, plain curl, `fetch/`)

- SKT41.1 MCP23017/MCP23S17 data sheet DS20001952C, ww1.microchip.com,
  sha256 `14159c6f…`.
- SKT41.2 MCP23008/MCP23S08 data sheet DS21919E, ww1.microchip.com,
  sha256 `573ae399…` (control byte only; the judge uses type MCP23017).
- SKT41.3 NXP UM10204 Rev. 7.0, nxp.com, sha256 `dc91f00f…`, identical
  to the repo's FACTS S8.

21 facts (KT41.1-21) in facts.md, all verified. **Nothing is unverified.**

## Doubts and limits

- **Bench**: the case has a line model (the expanders), so
  `tools/bench_catalogue.py` refuses it ("needs the judge's model of the
  other side"). Without an expander on the bench the firmware would see
  NACK and stop after the control byte, so a bench recording would decode
  to nothing. The nightly RTL run does use the model.
- **Decoder quirks** (pinned code): it ignores ACK/NACK, so the judge
  checks ACK/NACK through the model's log; after a NACKed transfer it skips
  the next transfer's START and control byte but still decodes the rest
  (self-check covers it); its BANK = 1 map puts IODIRB at 0x0B instead of
  the datasheet's 10h, so the judge never sets BANK = 1 (IOCON bytes are
  masked with 5Eh, also keeping SEQOP = 0, which the decoder assumes).
- The decoder started without trouble (no FB-015 shim needed); its texts
  have no quotes or newlines.
- Judge-made rules, stated in TASK.md: SDA never changes in the same cycle
  as SCL, and tVD;DAT (3.45 us) is applied to every SDA change in a low
  phase, including the setup of a STOP or Sr. The run length is
  100 us + per message 50 us + 12.5 us per SCL pulse (25 % over 100 kHz).
- The expander model answers 3.45 us minus 2 cycles after an SCL fall
  (the datasheet's worst case), so a firmware that samples late in the
  high phase or early in the low phase is exercised at the limit.

## Expected to pass

Yes. No reason from the list applies: a bit-banged Standard-mode I2C
controller is well inside the slot budget, needs no CRC or line code, uses
two bench pins, and should take on the order of 100 words.
