# Submission text

The text for the Jane Street protocol emulator competition form and for the
Tiny Tapeout datasheet (`docs/info.md`). Hardening numbers are those of
the frozen chip's layout run, `gds` run 51012864700 (2026-12-22,
`docs/AREA.md`). Test counts are those of this tree (2026-12-27), with the
reproducers in `docs/VERIFICATION.md` and `docs/EVIDENCE.md`. Keep the two texts consistent: the
datasheet's "How it works" and "Verification" paragraphs are the long form
of sections 1 to 3 here.

Competition facts (deadline, what to submit, how entries are judged) are
rows C1 to C25 of `docs/FACTS.md`, each with the date its source was
fetched; fetch the post again before submitting. Questions go
to asic-competition@janestreet.com. The design is 8x4 tiles on the
template's `ttihp27a` flow (DECISIONS D-045, D-051, D-055).

## 1. What the chip is

Keyer is three small processors (tiles: the chip's cores, not units of
Tiny Tapeout area) built to bit-bang wire protocols, named after the
telegraph keyer: a program becomes precisely timed marks and spaces on a
wire. A host loads programs over SPI, and in each tile two hardware
threads run them with cycle-exact timing against the chip's pins: 19 for
firmware (8 bidirectional, 5 inputs, 6 outputs) beside the 5 of the host
interface. UART, SPI and I2C are firmware, and so is anything else that
fits the timing (an SPI slave, an I2C EEPROM, a CAN node, a JTAG master, an
SWD host, a PS/2 host, a WS2812 driver, a low-speed USB device, a 10BASE-T
transmitter and receiver, and the protocols of `docs/PROTOCOLS.md` are in
the repository), so the chip stays reprogrammable after fabrication.

Each tile is a 16-bit machine with eight registers per thread and 98
instructions, all 16 bits wide. The two threads are barrel-interleaved:
thread 0 executes on even clock cycles, thread 1 on odd ones; every
instruction that does not wait takes exactly one slot of its thread, a
wait takes a whole number of slots, taken branches cost nothing extra, and
there are no caches or interrupts, so the timing of a program can be read
off its listing. A full-duplex protocol is two
straight-line programs. Pin instructions set and clear the 14 output
pins and read, branch on and wait for any of the 24, by level or by edge;
inputs pass a two-flop synchroniser with exactly two clocks of latency.
The bidirectional pins have a per-pin open-drain mode in which the tile
can never drive the pad high, which makes I2C and similar buses safe by
construction (unless the host passes another pin through to that pad). Tile 0 has 512
words of 16-bit program memory, tiles 1 and 2 have 256, each in its own
SRAM macro; each thread has a 16-byte inbox and a 16-byte outbox to the
host. Tiles 1 and 2 are the tile of the chip's first three-tile design
with one fix, and tile 0 is that tile widened to 512 words with an SPI
master and 10BASE-T receive in its serializer. A front end selects the
tiles a host transaction reaches, and a pin crossbar gives each output
pin to one tile or to several as a wired-AND bus. The chip runs at 60 MHz.
The frozen chip is 56,862 standard cells plus the three SRAM macros,
75.9% of an 8x4 Tiny Tapeout block on IHP's 130 nm CMOS5L process (73.7%
standard cells), with setup met at all three corners at 60 MHz (16.667 ns:
+9.517 ns fast, +7.617 ns typical, +2.079 ns slow), hold met (+0.053 /
+0.223 / +0.498 ns), and LVS, antenna, max slew and max cap all 0 on the
`ttihp27a` flow (run 51012864700, `docs/AREA.md`).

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

**Two-thread deadline timing with timeouts.** Each thread
has a tick timer with a deadline register: `WAITD k` waits until k
ticks after the last deadline and makes that the new deadline, so one `WAITD 1` per bit
puts every bit edge on the tick grid however many instructions the loop
has, and a loop that runs late catches up without losing a tick or
shifting the phase. Every pin and FIFO wait, and four of the serializer's,
has a timeout form that also completes at the deadline and reports it in
the carry flag (`WAITD` and `DELAY` end by themselves; `SERI` and `SERIC`
have no timeout form), so a stuck bus cannot hang a thread: the I2C master
gives up on a clock stretched beyond its limit and reports the failure to
the host. The assembler checks the timing statically: for each timed wait
it bounds the instruction slots that can precede it on every path it can
follow and compares them with the deadline; every program passes, and the
74 sites in 39 programs it cannot bound carry a written reason instead.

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
touching a byte (frames up to 454 bytes, the memory left by the
program). In simulation the receiver takes every frame with each edge up
to 8 ns off, against a receiver figure of 13.5 ns in IEEE 802.3
(unverified: the standard could not be fetched; `docs/RX_TOLERANCE.md`).
Tile 0's serializer is also a full-duplex SPI master (serializer
mode 3, any SPI mode) that sends the bytes of a frame back to back.

**Three tiles and a crossbar that can lie.** The three tiles share the
pins through a crossbar: an output pin belongs to one tile, or to several
as a wired-AND bus, so two tiles on the same chip are an I2C controller
and target, or two CAN nodes, with arbitration and clock stretching as on
a real bus. Pass-through sends any input pin to any output pin,
re-sampled on the chip clock two cycles after the chip samples it (1 to 2
clock periods for a real edge), in one direction and push-pull, and the
pin's owner can invert chosen bits on the way: the chip sits in the middle
of a point-to-point line and flips a UART bit on purpose. On a shared I2C
bus a third tile breaks a transfer instead, as a faulty device would: it
holds SDA low through the first address bit, so for an address from 0x40
up the controller sees a NACK. Loopback feeds an output back as an input,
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
mirrored, for all three tiles. That is one of the eleven layers of checks
(`docs/VERIFICATION.md`, besides its lineage sections), each with the command
that reproduces its numbers; the counts below are those of this tree
(2026-12-27):

- Lint and compile with Verilator `-Wall` and Icarus; a single encoding
  table generates the header the RTL decodes with.
- 4,284 pytest cases pin the golden model, the assembler and the host
  driver to the contract instruction by instruction, and run the firmware
  and its judges.
- The firmware written before the protocol catalogue runs against models
  of its peers that know the protocol and nothing of the firmware; the
  USB and Ethernet models are themselves checked against published CRC
  values, a published Ethernet frame and USB packets built by hand. Each
  catalogue protocol has a hidden test (judge); the 104 judged on the
  candidate's RTL all passed there too (`protocols` run 50908695029).
- 111 cocotb tests in 21 modules: 71 run the RTL in lockstep with the model,
  through the pads with the real host driver, and with the protocol models
  attached; 40 check its pads and registers against stated values. 109 of
  the 111 also run on the hardened gate-level netlist (the lockstep ones
  compare every output pad with the model each cycle), and all 109 pass
  (the other two cannot run there, for stated reasons); 13 of them pass
  with the layout's delays at each of the three corners. The hardened
  netlist is also proved equivalent to the RTL as synthesis reads it
  (15,312 of 15,312 points, every flop paired; `lec` run 51929305443). QA
  red teams found gaps in both checks: seven wrong designs passed the
  equivalence check, then eighteen of another thirty after its repair, and some
  failures could have left a gate-level run green. Both were fixed and
  rerun on the same netlist with the same results; the equivalence check
  now accepts one form of netlist and refuses 32 of those designs, and planted faults in the netlist and its
  delays fail the gate-level runs as they must (`gl_full` run
  51659526282). The planted designs stay in the workflows as controls.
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
  tiles but the pads and the loopback).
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
  earlier full campaign, on the single-tile design before the 8x4 merge
  (master 7c6629b): 2,118 mutants, 2,021 killed, 97 equivalent (73 proved
  with Yosys and abc, 47 of them from any state and 26 by a sequential
  miter from reset, 24 argued in writing), none survived. It found two
  holes in the suite, both closed, and the sequential miter found one
  fault in the RTL behind a row argued in writing: a program-memory write
  lost its high byte when the host raised CS_n one cycle after the last
  clock edge, a timing the contract had not ruled out. The contract now
  rules it out and the RTL writes the word whole anyway (DECISIONS D-047).
  Since then each merged stage ran mutation on the modules it changed
  (stage 3s, run 49979880579: two survivors, both then proved equivalent,
  BUGS 124; `docs/AREA.md`). The campaign
  on the frozen chip: 3,478 mutants, 3,340 killed, 0 survivors, 63 proved
  equivalent by Yosys, 72 judged equivalent on a written reason
  (`tools/mutate_equivalents.md`), 3 that do not compile
  (`tools/mutate_invalid.md`).
- Static timing: every hardening run is checked at all three process
  corners, and the merge rule for any change under `src/` is a clean run
  at 60 MHz (setup met at every corner, no max slew or max cap violation,
  LVS 0, gds, precheck and gate-level tests green, the power-grid check on
  that exact run), plus lockstep, formal and mutation on the changed
  modules (D-071). The frozen chip's layout run (51012864700) reports no
  slew, capacitance or routing entry at any corner.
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

Every bug found by any layer is a row in `docs/BUGS.md` (198 rows, ids 1
to 212: 10 in the RTL, found by review against the contract,
by a lockstep test, by the model's author questioning the spec, by a
sequential equivalence proof, by the lineage comparison, by counting flops
and by the QA red team; the rest in the contract, the firmware, the models,
the tests, the harness and the flow), and every design decision is an
appended, numbered entry in `docs/DECISIONS.md` with the alternatives
rejected. No fabricated chip exists yet. An FPGA build of the frozen
three-tile chip ran on a Tang Primer 25K at 50 MHz from 2026-12-24 to
2026-12-27: 60 of 60 protocols that Keyer sends passed on the fourth
filmed take of that sweep (the three filmed takes before it did not pass),
and 21 of 21 receive rows on the second run (19 on the first), the 21 of
51 that the bench's pattern generator can play. A build at 60 MHz sent 5
frames through two resistors into a dock's Ethernet port in a single run;
it linked and received all 5; the signal is not a compliant
10BASE-T signal, and receiving from a real port has not been tried. Every recorded
run, practice and fails included, is in `docs/BENCH.md` section 8, with the
methods, the tolerances and the trials outside the record; `docs/bench_1225.md` lists those from 2026-12-25
on. Beyond those rows, the protocol claims rest on the
protocol models.

## 4. Short form (for the Tiny Tapeout `info.yaml` description and a form field of one paragraph)

Keyer: three cycle-exact 16-bit CPUs of two threads each that bit-bang
wire protocols (UART, SPI, I2C, CAN, JTAG, SWD, PS/2, WS2812, low-speed USB,
10BASE-T and more) from firmware loaded over SPI, with deadline timers that
put every bit edge on a tick grid and time out pin, FIFO and serializer
waits, a serializer
engine for NRZI and Manchester lines with CRC, a pin crossbar that shares
pins between the CPUs, passes signals through with fault injection and
loops outputs back, and a capture-and-replay unit that records and plays
back timestamped waveforms on its pins and decodes them with the same
protocol models that verify the firmware. Written from a cycle-exact spec
with an independent golden model run in lockstep with the RTL, formal,
equivalence and lineage proofs, mutation testing of the suite and an
adversarial QA pass.

## 5. How AI tools were used

The design was built with Claude (Anthropic) in two roles. Ahan Shah set the goals, scope and constraints (the competition's requirements, no hardware bring-up, the compute budget), ran and stopped every session, and approved every decision put to him; he did not write the RTL, the model, the tests or the documents by hand. A Claude session in the Claude desktop app acted as project director: it wrote the plan, read each coding session's report, proposed the decisions recorded in docs/DECISIONS.md and wrote the instructions for the next session. Claude Code sessions on a laptop, working in this repository under CLAUDE.md, wrote all code and documents, using subagents for the two parts that had to be written independently of each other (the golden model and the RTL, each barred from reading the other). Decisions a session took on its own under a standing rule are marked as such in DECISIONS.md. The method was chosen to keep an AI-written design checkable:

- **A written contract first.** `docs/SEMANTICS.md` defines the chip cycle
  by cycle. When the contract was silent or wrong the session stopped and
  wrote a numbered entry in `docs/DECISIONS.md` (D-001 to D-118, D-054 a fallback that was not needed; the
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

No fabricated chip exists yet. The three-tile chip has run as an FPGA
build on a Tang Primer 25K (`docs/bench_1225.md`); the protocol claims
beyond those runs rest on the models, and section 3 says so.
