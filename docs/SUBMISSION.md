# Submission text

The text for the Jane Street protocol emulator competition form and for the
Tiny Tapeout datasheet (`docs/info.md`). Hardening numbers are those of
`docs/AREA.md`, run 50219179772 (2026-12-18, the stage-3b candidate, the
last hardened design); the freeze candidate, which adds the H3 fix
(DECISIONS D-100), gets its own `gds` run, and its figures replace these
before submission. Test counts are as of s3b 00a4941 (2026-12-21) with the
reproducers in `docs/VERIFICATION.md`. Keep the two texts consistent: the
datasheet's "How it works" and "Verification" paragraphs are the long form
of sections 1 to 3 here.

Competition facts (deadline, what to submit, how entries are judged) are
rows C1 to C25 of `docs/FACTS.md`, each with the date its source was
fetched; fetch the post again before submitting. Questions go
to asic-competition@janestreet.com. The design is 8x4 tiles on the
template's `ttihp27a` flow (DECISIONS D-045, D-051, D-055).

## 1. What the chip is

Keyer is three small processors (tiles) built to bit-bang wire protocols,
named after the telegraph keyer: a program becomes precisely timed marks
and spaces on a wire. A host loads programs over SPI, and in each tile two
hardware threads run them with cycle-exact timing against the chip's 24
I/O pins. UART, SPI and I2C are firmware, and so is anything else that
fits the timing (an SPI slave, an I2C EEPROM, a CAN node, a JTAG master, an
SWD host, a PS/2 host, a WS2812 driver, a low-speed USB device, a 10BASE-T
transmitter and receiver, and the protocols of `docs/PROTOCOLS.md` are in
the repository), so the chip stays reprogrammable after fabrication.

Each tile is a 16-bit machine with eight registers per thread and 98
instructions in one 16-bit format. The two threads are barrel-interleaved:
thread 0 executes on even clock cycles, thread 1 on odd ones, every
instruction takes exactly one slot of its thread, taken branches cost
nothing extra, and there are no caches, stalls or interrupts, so the timing
of a program can be read off its listing. A full-duplex protocol is two
straight-line programs. Pin instructions set, clear, read, branch on and
wait for any of the 24 pins, by level or by edge; inputs pass a two-flop
synchroniser with exactly two clocks of latency. The bidirectional pins
have a per-pin open-drain mode in which the pad can never be driven high,
which makes I2C and similar buses safe by construction. Tile 0 has 512
words of 16-bit program memory, tiles 1 and 2 have 256, each in its own
SRAM macro; each thread has a 16-byte inbox and a 16-byte outbox to the
host. Tiles 1 and 2 are the tile of the earlier tag `keyer-s0` with one
fix (D-100), and tile 0 is that tile widened to 512 words with an SPI
master and 10BASE-T receive in its serializer. A front end selects the
tiles a host transaction reaches, and a pin crossbar gives each output
pin to one tile or to several as a wired-AND bus. The chip runs at 60 MHz.
The stage-3b candidate is 56,839 standard cells plus the three SRAM
macros, 76.2% of an 8x4 Tiny Tapeout block on IHP's 130 nm CMOS5L process
(74.0% standard cells), with setup met at all three corners at 60 MHz
(16.667 ns: +9.182 ns fast, +7.210 ns typical, +2.767 ns slow), hold met,
and LVS, antenna, max slew and max cap all 0 on the `ttihp27a` flow (run
50219179772, `docs/AREA.md`).

## 2. What is unique about it

**Capture and replay with decoding.** The same pins are a small logic
analyser and waveform generator. A capture records timestamped edges on a
group of four pins, from a trigger condition on (an I2C START is one
setting), as 16-bit entries in program-memory words the program does not
use; an edge is never lost silently. A replay drives a recorded or
host-written waveform back on the pins with the recorded timing, cycle for
cycle, through the normal pin rules, so open-drain pins stay safe. Both
engines use the program memory in the slots of a thread that is not
running, and in no others, so the firmware under test keeps its exact timing while it is
being recorded. The host driver reads a capture back, prints it as a timing
listing and decodes it with the protocol models the project already uses
to judge its firmware: UART, SPI, I2C, low-speed USB and 10BASE-T
Manchester. A transaction can be recorded from a real device, inspected,
edited and played back at the device, or played back at the chip's own
firmware under test.

**Two-thread deadline timing with a timeout on every wait.** Each thread
has a tick timer with a deadline register: `WAITD k` waits until the timer
reaches the deadline and advances it by k ticks, so one `WAITD 1` per bit
puts every bit edge on the tick grid however many instructions the loop
has, and a loop that runs late catches up without losing a tick or
shifting the phase. Every pin, FIFO and serializer wait has a timeout
form that also completes at the deadline and reports it in the carry flag
(`WAITD` and `DELAY` end by themselves), so a stuck bus cannot hang a thread: the I2C master gives up on
a clock stretched beyond its limit and reports the failure to the host.
The assembler checks the timing statically: for every timed wait of every
program it bounds the instruction slots that can precede it on any path and
compares them with the deadline.

**A serializer that reaches USB and Ethernet.** One engine per tile does
the bit level of coded serial lines, so firmware works in bytes: a shift
register clocked by the owning thread's timer, NRZI or Manchester coding,
bit stuffing, CRC-5, CRC-16 and CRC-32, J, K and SE0 on a pin pair, sync
and end-of-frame detection, and framing status with a sticky overrun bit.
With it, a 253-word program is a low-speed USB device that enumerates
against a USB host model (bus reset, SETUP, IN and OUT on endpoint 0, data
toggles, descriptors, SET_ADDRESS, SET_CONFIGURATION), and an 88-word
program transmits 10BASE-T link pulses and Ethernet frames with CRC-32
that a receiver model checks against the standard's timing templates. On
tile 0 the Manchester receiver has its own input pin, and the capture and
replay engines can take the serializer as their group 7: a received frame
goes straight into program memory and a frame in memory goes out at the
line rate, so a 58-word program echoes every good 10BASE-T frame without
touching a byte. Tile 0's serializer is also a full-duplex SPI master
(mode 3) that sends the bytes of a frame back to back.

**Three tiles and a crossbar that can lie.** The three tiles share the
pins through a crossbar: an output pin belongs to one tile, or to several
as a wired-AND bus, so two tiles on the same chip are an I2C controller
and target, or two CAN nodes, with arbitration and clock stretching as on
a real bus. Pass-through sends any input pin to any output pin with
exactly two clocks of latency, and the pin's owner can invert chosen bits
on the way: the chip sits between two devices and flips a UART bit or
NACKs an I2C byte on purpose. Loopback feeds an output back as an input,
so a controller, a target and an analyser can run inside the chip with
nothing wired outside.

## 3. How it was verified

The behaviour is defined cycle by cycle in a written contract
(`docs/SEMANTICS.md`), and the spec wins: if the model, the RTL and the spec
disagree, the spec is the reference and a change to it is a recorded
decision. A Python golden model and the Verilog RTL were written from the
contract independently, by sessions that could not read each other's
side, and the two are run in lockstep from reset in simulation: the model
steps once per RTL clock and every drive register, program counter, timer,
capture and replay state, serializer register, executing instruction and
register-file write is compared every cycle, with all host traffic
mirrored, for all three tiles. Ten layers of checks sit on top of that
(`docs/VERIFICATION.md`, besides its lineage sections), each with the command
that reproduces its numbers; the counts below are those of s3b 00a4941
(2026-12-21):

- Lint and compile with Verilator `-Wall` and Icarus; a single encoding
  table generates the header the RTL decodes with.
- 2,972 pytest cases pin the golden model, the assembler and the host
  driver to the contract instruction by instruction, and run the firmware
  and its judges.
- The firmware written before the protocol catalogue runs against models
  of its peers that know the protocol and nothing of the firmware (385 cases in 13 files); the
  USB and Ethernet models are themselves checked against published CRC
  values, a published Ethernet frame and USB packets built by hand. Each
  catalogue protocol has a hidden test (judge); the 104 judged on the
  candidate's RTL all passed there too (`protocols` run 50908695029).
- 102 cocotb tests in 19 modules run the RTL in lockstep with the model,
  through the pads with the real host driver, and with the protocol models
  attached; 35 of them, those that read nothing but the pads, also pass on the
  hardened gate-level netlist.
- A gap in the lockstep itself, found and closed (BUGS 100): until
  December 2026 no lockstep test compared the interrupt output. The host
  writes the interrupt-enable register with no pulse the harness mirrors,
  so the model's copy stayed 0 and its interrupt line never rose; the
  comparison of `uo[1]` was therefore never made. The three-core lockstep
  found it the first time it enabled an interrupt on a tile. The harness
  now copies the register into the model every cycle and compares every
  tile's interrupt with the model's in every lockstep test; all pass.
- Formal proofs with SymbiYosys and abc: the FIFO (occupancy and
  first-in-first-out order), the pin unit (an open-drain pin is never
  driven high, synchroniser latency exactly two cycles), the core's timer
  and control rules, thread selection and completion, the capture and
  replay engines (an overflow is never silent, replay timing is exact for
  every delta, writes stay inside the buffer), the serializer (the stuffer
  never emits seven consecutive ones, the CRC equals an independent
  bit-serial reference, a transmitter into a receiver delivers the byte
  and a good verdict, the SPI master's every edge) and the crossbar
  (pass-through latency, a shared pin never driven high, no path between
  tiles but the pads).
- Equivalence and lineage: a restructured core is proved with Yosys to
  have the same flops as the core it replaces and, from equal state and
  inputs, every flop input and output equal. Each stage of the
  three-tile chip is proved cycle-identical to the previous tag under a
  constraint the contract states, and the 256-word tiles equal keyer-s0's
  tile (5,724 of 5,724 points); with the H3 fix that equivalence takes one
  stated assumption (D-100).
- Mutation testing of the test suite itself: single-line faults in the RTL
  (operator swaps, removed negations, flipped constants, inverted
  conditions, stuck-at on every condition, enable and strobe), each killed
  by a test failure or a formal counterexample or shown equivalent. The
  last full campaign, on the single-tile design before the 8x4 merge
  (master 7c6629b): 2,118 mutants, 2,021 killed, 97 equivalent (73 proved
  with Yosys and abc, 47 of them from any state and 26 by a sequential
  miter from reset, 24 argued in writing), none survived. It found two
  holes in the suite, both closed, and the sequential miter found one
  fault in the RTL behind a row argued in writing: a program-memory write
  lost its high byte when the host raised CS_n one cycle after the last
  clock edge, a timing the contract had not ruled out. The contract now
  rules it out and the RTL writes the word whole anyway (DECISIONS D-047).
  Since then each merged stage ran mutation on the modules it changed
  (stage 3s, run 49979880579: 0 survivors, `docs/AREA.md`); stage 3b's and
  the freeze candidate's runs are part of the freeze evidence (D-100).
- Static timing: every hardening run is checked at all three process
  corners, and the merge rule for any change under `src/` is a clean run
  at 60 MHz (setup met at every corner, no max slew or max cap violation,
  LVS 0, gds, precheck and gate-level tests green, the power-grid check on
  that exact run), plus lockstep, formal and mutation on the changed
  modules (D-071). The last run (50219179772) reports no slew, capacitance
  or routing entry at any corner.
- An adversarial QA session (D-095): a fuzz farm running the RTL against
  the model on every pad, a red team given the contract and the RTL and nothing else,
  line and toggle coverage, and a fuzz of the static timing check. Against
  the chip and its contract it reported 13 findings; one (H3: a host PC
  write landing in the cycle one thread STARTs the other) was fixed in the
  RTL, and twelve, where the contract was silent or contradicted itself or
  no firmware or host could see the difference, were settled in the
  contract (`docs/VERIFICATION.md` has the table). Two more are in the
  static timing check (QA's T1, T2) and change no verdict on the shipped
  firmware.

Every bug found by any layer is a row in `docs/BUGS.md` (153 rows, ids 1
to 154 with no 128: 10 in the RTL, found by review against the contract,
by a lockstep test, by the model's author questioning the spec, by a
sequential equivalence proof, by the lineage comparison, by counting flops
and by the QA red team; the rest in the contract, the firmware, the models,
the tests, the harness and the flow), and every design decision is an
appended, numbered entry in `docs/DECISIONS.md` with the alternatives
rejected. No fabricated chip exists yet, and the three-tile chip has not
run on a board: an FPGA build of the earlier single-tile chip (frozen on
2026-12-11) ran on a Tang Primer 25K on 2026-12-14 and 2026-12-15
(`docs/BENCH.md` sections 2 and 4). Every protocol claim rests on the
protocol models.

## 4. Short form (for the Tiny Tapeout `info.yaml` description and a form field of one paragraph)

Keyer: three cycle-exact 16-bit CPUs of two threads each that bit-bang
wire protocols (UART, SPI, I2C, CAN, JTAG, SWD, PS/2, WS2812, low-speed USB,
10BASE-T and more) from firmware loaded over SPI, with deadline timers that
put every bit edge on a tick grid and time out every wait, a serializer
engine for NRZI and Manchester lines with CRC, a pin crossbar that shares
pins between the CPUs, passes signals through with fault injection and
loops outputs back, and a capture-and-replay unit that records and plays
back timestamped waveforms on its 24 pins and decodes them with the same
protocol models that verify the firmware. Written from a cycle-exact spec
with an independent golden model run in lockstep with the RTL, formal,
equivalence and lineage proofs, mutation testing of the suite and an
adversarial QA pass.

## 5. How AI tools were used

The design was built with Claude (Anthropic) in two roles. Ahan Shah set the goals, scope and constraints (the competition's requirements, no hardware bring-up, the compute budget), ran and stopped every session, and approved every decision put to him; he did not write the RTL, the model, the tests or the documents by hand. A Claude session in the Claude desktop app acted as project director: it wrote the plan, read each coding session's report, proposed the decisions recorded in docs/DECISIONS.md and wrote the instructions for the next session. Claude Code sessions on a laptop, working in this repository under CLAUDE.md, wrote all code and documents, using subagents for the two parts that had to be written independently of each other (the golden model and the RTL, each barred from reading the other). Decisions a session took on its own under a standing rule are marked as such in DECISIONS.md. The method was chosen to keep an AI-written design checkable:

- **A written contract first.** `docs/SEMANTICS.md` defines the chip cycle
  by cycle. When the contract was silent or wrong the session stopped and
  wrote a numbered entry in `docs/DECISIONS.md` (D-001 to D-100, D-054 a fallback that was not needed; the
  questions the model's author put to the spec are in
  `docs/spec-questions.md`).
- **Two implementations that could not read each other.** The golden model
  (`tools/keyersim.py`) and the RTL (`src/`) were written from the
  contract by separate agent sessions, each barred from opening the other
  side (each agent's tool permissions denied it the other side's files). They run in lockstep every cycle;
  a disagreement is a bug in one of them or a hole in the contract (BUGS
  8, 12 to 15).
- **Protocol models that know the protocol, not the firmware,** judge the firmware, and
  the external facts they rest on are listed with their sources and a
  status in `docs/FACTS.md`; where a primary source could not be fetched
  the row and the file that uses it say "unverified".
- **Checks that do not depend on trusting the author**: formal proofs,
  equivalence and lineage proofs, mutation testing of the test suite,
  three-corner static timing on every hardening run, and a QA session
  whose one job was to break the chip and the contract (D-095). Every bug any of
  them found, including bugs in the tests and the tools, is a row in
  `docs/BUGS.md`.
- The sessions worked under a standing instruction file and kept a
  running log of what each did and verified; both are process files of the
  private development repository and are not part of this release.

No fabricated chip exists yet, and the three-tile chip has not run on a
board (an FPGA build of the earlier single-tile chip ran on a Tang Primer
25K on 2026-12-14 and 2026-12-15, `docs/BENCH.md` sections 2 and 4);
every protocol claim rests on the models, and section 3 says so.
