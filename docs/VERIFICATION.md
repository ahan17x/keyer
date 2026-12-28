# Verification

What is checked, by which layer, what each layer has found so far (rows of
`docs/BUGS.md`), what each would miss on its own, and the command that
reproduces every number. Companion to `docs/AREA.md`. State: 2026-12-23,
the frozen chip (three tiles, SEMANTICS 0.14.1, git tag `keyer-s5`). The
counts in the table of layers are those of this tree (2026-12-23) unless a
line says otherwise; the QA
session's `docs/NUMBERS.md` gives the reproducer of each.
Sections that record a campaign or a result of an earlier date say so.

The reference is `docs/SEMANTICS.md`, the cycle-exact contract. The golden
model (`tools/keyersim.py`) and the RTL (`src/`) are written from it by
sessions that cannot read each other's side;
everything below compares one of them, or both, with the contract or with
each other.

`bash scripts/check_all.sh` runs layers 1 to 6 and, through pytest, layers 9 and 11
(about four hours on a GitHub runner: the `check` workflow took 3 h 52 min
in run 50249006939 on s3b and 4 h 01 min in run 50564377851 on master; its
pytest step alone 41 min). Layers 7 and 8 run on GitHub. Layer 10 runs on
GitHub (the `sigrok` workflow) and wherever sigrok-cli is installed.

## The layers

| # | Layer | What it compares | Size | Command |
|---|---|---|---|---|
| 1 | Lint and compile | the RTL against the language rules | Verilator `-Wall`, Icarus `-g2005`, header freshness | `bash scripts/check_all.sh quick` |
| 2 | Model tests | the golden model (one tile, `keyersim.py`; the three-tile chip, `keyersim_n.py`), the assembler, the encoding table and the host driver against SEMANTICS and isa.md | 3,289 pytest cases collected in `tools/` (the 109 judge files of `tools/judges/`, 1,390 cases, included), of which 426 on the timing check of layer 9, 21 on the mutation tool and 388 counted in layer 3 | `python3 -m pytest tools/ -q` (`--collect-only` for the count) |
| 3 | Protocol models | every firmware program against a model of its peer that knows only the protocol; each catalogue protocol (`docs/PROTOCOLS.md`) against its hidden test (judge) | 388 pytest cases in 13 files for the programs before the catalogue; 10 cases of published and hand-built vectors against the USB and Ethernet models; the 104 judged catalogue protocols also passed on s3b's RTL (`protocols` run 50908695029, job `rtl`) | `python3 -m pytest tools/test_fw.py tools/test_fw_*.py tools/test_protomodels.py -q`; `python3 -m pytest tools/judges -q` |
| 4 | Lockstep and host tests | the RTL against the golden model, every cycle from reset, all three tiles, with all host traffic mirrored; the host interface through the pads; the serializer unit bench without the model | 111 cocotb tests in 21 modules (`test` run 51370147465 on master 4969f4d: 107 passed, 4 skipped, 0 failed; the chip's own build, `make NCORES=3 MEM512=1`: 110 and 1); `test/ser_unit` | `cd test && make`; `bash test/ser_unit/run.sh` |
| 5 | Formal | the RTL against properties stated from SEMANTICS, for all inputs | FIFO, pin unit, core (timer, control, thread select), capture and replay, serializer (stuffing, CRC, round trip, SPI master), crossbar (pass-through, sharing, non-interference) | `cd formal && yowasp-sby -f pins.sby && yowasp-sby -f fifo.sby && ./run_core_pdr.sh && yowasp-sby -f capture.sby && yowasp-sby --yosys yowasp-yosys -f ser.sby`; `yowasp-sby -f xbar.sby` |
| 6 | Equivalence | a restructured core against the core it replaces | every flop input and output bit | `bash formal/equiv_core.sh GIT_REF` |
| 6d | Netlist equivalence | the hardened gate-level netlist of a `gds` run against the RTL it was built from, the SRAM macros black boxes (D-104 1) | the freeze's netlist (`gds` run 51012864700): 4,952 of 4,952 netlist flops paired with RTL flops (4,904 by name, 48 by function), the RTL's other 160 flops proved duplicates synthesis merged; 15,312 of 15,312 points proved (every flop's data, clock and reset, 272 macro pin bits, 24 output bits, 160 merge obligations), FSM recoding proved separately; 5 planted bugs fail, a sixth (equivalent) edit passes, and 32 of QA's wrong designs are refused before the proof (`lec` run 51929305443, 2026-12-26) | `bash formal/lec/run.sh NETLIST`; the `lec` workflow after every `gds` run |
| 7 | Gate level | the hardened netlist (and the FPGA netlist) against the whole suite at the pads (lockstep included: the chip model checks all 24 output pads every cycle); a subset with the layout's delays at three corners and 60 MHz (7b) | until the freeze, the pads-only tests: 35 passed, 71 skipped of 106 (`gl_test`, `gds` run 51012864700). Now 109 of the 111 tests run on the netlist and all 109 pass, 2 cannot run there (reasons in section 7); with the layout's delays 13 of 13 pass at each of the three corners (`gl_full` run 51659526282 on that `gds` run; three planted faults fail as they must) | `gl_test` job of the `gds` workflow; `.github/workflows/gl_full.yaml` (input `gds_run`); `bash fpga/alhambra2/sim.sh` |
| 8 | Mutation | the test suite and the proofs against single-line faults in the RTL | the freeze campaign, on `rtl-freeze`'s RTL (2026-12-23): 3,478 mutants, 3,340 killed, 0 survived; 135 equivalent (63 proved by Yosys, 72 on a written reason, 28 of those rows with a reset-sequence miter proof from an earlier campaign on the same line); 3 do not compile. The keyer-s0 copies other than its core are not mutated (keyer-s0's tile: `formal/legacy_s0/make.sh --check` regenerates them from the tag and `equiv.sh` proves the tile equivalent to it). Before it, the single-tile campaign on master 7c6629b (2026-12-11): 2,118 mutants, 2,021 killed, 97 equivalent | the `mutation` workflow; `python3 tools/mutate.py run --only ID,... -j 4`; `python3 tools/mutate.py prove-equivalents docs/mutation_full.jsonl` |
| 9 | Static firmware timing | every `WAITD` of every program against the slots the program can spend before it, on all paths | 38 `WAITD` sites in the 12 programs of 2026-10-05; today all 129 `fw/*.s` pass at 60 MHz with no timing fault, where 77 waits in 38 programs that the check cannot bound (a computed jump, a wait on the host or the peer) carry a written reason (`; timing:`) in place of a bound; QA's count on the firmware branch, 124 programs at 60 and 50 MHz (NUMBERS PG2; `eth_10bt_tx.s` refuses 50 MHz by design) | `python3 tools/keyerasm.py fw/NAME.s --check-timing` |
| 10 | sigrok decode | the waveforms at the pads, read by sigrok's own protocol decoders, against what the test or the firmware meant to send | 12 recordings and one line the script makes, 14 cases, 24 checks (`sigrok` run 50898529605): UART, the host SPI, SPI master and slave, I2C master and slave, I2C and CAN between two tiles, JTAG, SWD, PS/2, WS2812, USB low speed, and MIDI on a line the script makes; 10BASE-T has no sigrok decoder | `KEYER_SIGROK_DIR=$PWD/sigrok_out make -C test`; `bash scripts/sigrok_decoders.sh DIR`; `python3 scripts/sigrok_check.py sigrok_out --decoders DIR` |
| 11 | Receive tolerance | the frozen serializer's two receivers (10BASE-T on tile 0, low-speed USB on tiles 0, 1 and 2) against a line whose transmitter clock is offset by a set ppm and whose edges are moved, in continuous time; the review's measured boundaries (`docs/RX_TOLERANCE.md`) | 98 boundary rows, two points each, the review's frame counts and seed; 11 cases replayed in Icarus with identical logs; about 20 s | `python3 -m pytest tools/test_rx_tolerance.py -q` |

### 1. Lint and compile

Verilator `-Wall` (with `DECLFILENAME` and `UNUSEDSIGNAL` off) and an Icarus
compile of the 21 source files (`info.yaml` `source_files`); `src/keyer_isa.vh` must equal the output
of `tools/keyer_isa.py --vh`; every firmware file must assemble.

Found: nothing that reached the bug ledger; it is the gate that keeps width
and declaration mistakes out of the other layers. Would miss: everything
functional. It is not counted as a kill in mutation testing (D-031).

### 2. Model tests

`tools/test_iss.py` pins the golden model to SEMANTICS instruction by
instruction and rule by rule (slots, synchroniser latency on both thread
parities, timer, timeouts, FIFOs, capture and replay); `tools/test_keyerhost.py`
runs the host driver against a pin-level fake chip, and its capture
listing and decoders (UART, SPI, I2C, USB low speed, 10BASE-T) on
synthetic captures, including the inverse pair `entries_from_wave` /
`expand_capture` and a passive I2C decode with a NACK and a repeated START.

Found: BUGS 8's regression test lives here (the model's synchroniser had
one cycle of latency instead of two). Would miss: any error the model and
its tests share, which is why the model was re-derived from the spec by a
session that never saw the first one (D-012; zero cycles of disagreement
afterwards) and why layer 4 exists.

### 3. Protocol models

| Firmware | Words | Model (knows only the protocol) | Cases |
|---|---|---|---|
| `uart.s` | 43 | 8N1 decoder and stimulus with baud error | 6 |
| `spi_master.s` | 31 | SPI mode 0 slave | 6 |
| `i2c_master.s` | 117 | 24Cxx-style slave with clock stretching; the bus times of 100 and 400 kHz in its judge (`tools/judges/test_fwjudge_i2c_master.py`, 68 tests) | 6 |
| `capture_demo.s` | 17 | the same I2C slave, twice | in layer 4 |
| `spi_slave.s` | 91 | SPI mode 0 master: set-up and hold of MISO, MISO off the bus when deselected, aborts; modes 0 to 3 in its judge (`tools/judges/test_fwjudge_spi_slave.py`, 118 tests) | 20 |
| `i2c_slave.s` | 86 + 2 per data byte | I2C master: START/STOP rules, stretching with a limit, ACK bookkeeping | 36 |
| `jtag_master.s` | 67 | IEEE 1149.1 TAP: 16-state controller, IR, IDCODE, BYPASS, set-up/hold, arbitrary power-up state | 89 |
| `swd.s` | 117 | ADIv5 SW-DP target: dormant start, line reset, select sequence, request parity, ACK, turnarounds, contention | 29 |
| `ps2_host.s` | 79 | PS/2 device: both directions, parity, inhibit, abort and retransmit | 36 |
| `ws2812.s` | 33 | WS2812B decoder: high time and period of every bit against the datasheet windows, reset gap | 19 |
| `can.s` | 256 | CAN 2.0A: a passive decoder on the wired-AND bus and a CAN node model taking part | 13 |
| `usb_ls_device.s` | 253 | USB low-speed host that knows only the USB specification | 59 |
| `eth_10bt_tx.s` | 88 | IEEE 802.3 10BASE-T receiver | 31 |
| `eth_10bt_echo.s` (tile 0) | 58 | the same receiver on the transmit pair, a comparator's output driven onto `ui[3]` | 10 |
| crossbar v2 (`test_fw_xbar_v2.py`) | | firmware on the three-tile model with PASS, XOR and LOOP (a UART passed through with one bit flipped, and others) | 15 |

Cases per program: `python3 -m pytest --collect-only -q tools/FILE` (for
`test_fw.py`, split by test function); words: `python3 tools/keyerasm.py
fw/NAME.s -o /dev/null`. Each program fits a 256-word tile with room for
what must share it (the I2C slave's table of up to 64 bytes takes 128
words), so it runs on any of the three tiles; `eth_10bt_echo.s` needs tile
0's group 7 (SEMANTICS 15.9).

Found: BUGS 1, 4, 5, 6 (firmware: a clobbered carry, a short SCK period, a
long start bit, a wrong status byte); 20 to 25 (a tick between `SETD 0`
and `WAITD` shortening a clock phase in two programs, the SWD write parity,
a late MISO release, an undocumented idle time). The models had their own
bugs: 2, 3, 29; and the tests theirs: 7, 26, 27, 28. Would miss: an
instruction that model and RTL both get wrong in the same way is invisible
here (layer 4 would not see it either; layers 2 and 5 are the guard), and a
protocol rule the model's author misread. Not checked against real devices
yet.

**Vectors from outside the project** (`tools/test_protomodels.py`, 10
cases). The models judge the firmware, and until 2026-10-05 only the
firmware exercised them, so a coding error shared by a model and its
firmware (both were written in this project) had nothing to catch it. The
USB host model and the 10BASE-T receiver model are now checked against
published values and against packets worked out by hand:

| What | Source | Checked in the model |
|---|---|---|
| CRC-5: three token fields with their CRC as sent (`10101000111` -> `10111`, `01011100101` -> `11100`, `00001110010` -> `01110`); residual `01100` | USB-IF white paper "Cyclic Redundancy Checks in USB"; USB 2.0 8.3.5.1 (polynomial and residual) | `crc5`, `token_bytes` |
| CRC-16: data `00 01 02 03` -> `1111011101011110`, `23 45 67 89` -> `0111000000111000`; residual `1000000000001101`; check value 0xB4C8 | the same white paper; USB 2.0 8.3.5.2; the CRC catalogue | `crc16`, `data_bytes` |
| PID check fields | USB 2.0 Table 8-1 | `PID` |
| CRC-32("123456789") = 0xCBF43926; residual 0xDEBB20E3 | IEEE 802.3 3.2.9, the CRC catalogue | `crc32` |
| A 60-byte UDP frame with FCS `B3 31 88 1B` | fpga4fun.com, "10BASE-T FPGA interface" | `crc32`, `frame_bytes`, and the receiver model on the frame as a Manchester waveform (accepted; rejected with one bit flipped) |
| SETUP token to address 0, endpoint 0 (`2D 00 10`) as J/K states; DATA0 with payload `FF` (two stuffed bits) and with payload `F9` (a stuffed bit as the last bit before the end of packet) | built by hand from USB 2.0 7.1.8, 7.1.9 and chapter 8, bit by bit in the test's comments | `encode` (stuffing, NRZI, EOP), and the host model's decoder `_analyse` on the same packets (accepted; rejected with a CRC bit wrong) |

The reference CRC in that file is written in the white paper's form (a
shift-left register over the bits in the order sent), not in the reflected
form the models and the serializer use. USB 2.0 section 8.3.5 itself gives
the polynomials and residuals but no worked numbers; the worked examples
are the white paper's. Found: nothing; the models agreed with every
vector. Would miss: a rule the vectors do not exercise (timing windows,
the handshake state machine): those remain the models' own reading of the
standards.

### 4. Lockstep and host tests

`test/keyer_tb.py` steps the golden model once per RTL clock from reset and
compares the drive registers, PCs, timers, running state, the capture and
replay state, the executing instruction and whether it committed, and the
register file and flags after every commit; every host effect seen at the
RTL's host interface is mirrored into the model in the same cycle. The
firmware of layer 3 runs this way with its protocol models, plus directed
programs, constrained-random instruction streams on both threads with pin
noise, and (new) undefined encodings and the status word in every FIFO
state. The pads-only tests drive the host SPI and the protocol models from
the pads alone, so they also run on a netlist; two of them
(`test_host_capture_decode_i2c`, `test_host_capture_decode_uart`) record
the I2C master's transaction and the UART's bytes with the capture engine
through the driver and check that the driver's decoders recover the
transaction the firmware was told to make, and the entry deltas against
the edge spacing seen at the pads.

The chip has three tiles (tile 0 with 512 words, tiles 1 and 2 the
256-word tile of keyer-s0, SEMANTICS 19), and the harness steps one model
per tile beside the front end and the crossbar. `test_keyer_n.py` runs
tiles together (an I2C controller and target, two CAN nodes; CORESEL,
OWN and IRQSRC with one, two and three tiles), `test_xbar2.py` crossbar v2 (latency 2 for every pin pair,
XOR, LOOP for every input and output), `test_s1.py` the 512-word tile,
`test_s3s.py` and `test_s3b.py` tile 0's SPI master and 10BASE-T receive
with group 7. Since BUGS 100 every lockstep test also compares every
tile's IRQ output with the model's. On branch `h3-rtl`, `test_h3.py` puts
a host PC write in the very cycle a thread STARTs the other, one cycle
earlier and one later, on tile 0 (both PC bytes) and a 256-word tile
(BUGS 154).

Found: BUGS 8 (the model, not the RTL), 14 (found by a functional check
next to the lockstep: the comparison cannot see a wrong program load), 15
(by the model's author asking about reserved pins). Would miss: what both
sides get wrong alike; anything the programs do not exercise (layer 8
measures that); a host action sent outside the lockstep loop; wrong
behaviour confined to states the harness does not compare (it compares what
SEMANTICS section 13 lists).

### 5. Formal

| Proof | Properties | Engine, time |
|---|---|---|
| `fifo.sby` | occupancy bookkeeping (k-induction); first-in first-out data order (BMC to depth 20, `DATA_CHECK`) | z3, about 45 s |
| `pins.sby` | an open-drain pin is never driven high; `uo[1:0]` untouched; synchroniser latency exactly two cycles; edge history exactly two cycles | z3, 1 s |
| `run_core_pdr.sh` | timer T1 to T8, control P3 to P7, thread select S1 and D1; on `waitd-csa` also T9 (a thread that executes and does not complete changes no register, flag or LR and sends nothing out) and P8 (START and STOP act on the other thread only) | abc PDR, 5 to 9 s |
| `xbar.sby` (tasks N = 2, 3, 8) | SEMANTICS 18.4: pass-through equals `xs[src] XOR b` and depends only on its exclusive owner; a shared pin is never driven high; a tile's inputs depend only on the pads, SCK, MOSI, CS_n, `sel` and, through LOOP, the crossbar's outputs | z3, k-induction (depth 3) |
| `enoff.sby` (`run_pdr.sh`, N = 2, 3, 8) | with every PASS and LOOP enable 0, the pads and every tile's inputs are those of section 16 (18.4's first bullet), the host unconstrained | abc PDR |
| `capture.sby` | C1 to C11 (overflow never silent, writes inside the buffer, replay timing exact for every delta, data integrity, port discipline; C11 group 7, the serializer, of SEMANTICS 15.9 c) and ten covers | z3, 1 s |
| `ser.sby` | the stuffer never emits seven consecutive ones, in either mode, and an NRZI frame that starts from J never holds the line for seven symbol ticks (all inputs free); `crc_m` equals an independent bit-serial reference throughout a frame of any length and the appended bits are its complement; known answers for a symbolic 2-byte message under CRC-16 and CRC-32; a transmitter instance through the pin synchroniser into a receiver instance delivers the sync-framed byte, the CRC bytes and a good verdict (NRZI with stuffing at T = 4, Manchester at T = 2, received on pin 11 + k from 0.12; one message byte); mode 3, the SPI master (15.8), all inputs free: SCK toggles at each write, rests at cpol when idle and after an abort, 16 SCK writes per byte, MOSI carries each bit at its sampling edge, each received bit is the MISO pad at the tick after its sampling edge's tick and the byte reaches rx_hold | abc pdr (unbounded) for stuffing, CRC and mode 3, abc bmc3 to depth 88 to 200 for the rest, z3 covers; about 2 min |

Times are from the Mac that wrote them; on a GitHub runner the core PDR
took 6.13 s (`check` run 50249006939). Every proof above passed in that
run, as did those of 6a, 6b and keyer-s0's equivalence (6c).

Found: the saturated-counter underrun rule of the replay engine (spec
question Q16, resolved into SEMANTICS 14.7). The layer's own
infrastructure failed three times: BUGS 10 (a proof compiled out), 11 (a
property file deleted), 19 (a failed proof passing the script); each has a
check now. The serializer's wire-level stuffing property found a precondition the spec had not stated (a frame sent after a `SERCFG` abort that left K on the pair starts with a non-transition, BUGS 41); since SEMANTICS 0.5 (D-039) an abort returns the pair to idle, and the property holds for every frame the engine starts, with S4 proving that each starts from idle; seven seeded faults each fail a task. The round trip is proved for one message byte only; longer frames rest on the lockstep and model tests. Would miss: anything not stated as a property (the host
interface and the top have none); a property proved on a small instance
that fails on the real size (the FIFO is proved at depth 4); a property
that follows the same misreading of the spec as the RTL. In the mutation
sample a proof was the first failing check for 1 of 128 killed mutants;
five capture mutants made the induction stop closing without a
counterexample, which the tool does not count (D-031).

### 6. Equivalence

`formal/equiv_core.sh REF` proves with Yosys that the working-tree
`keyer_core` has the same flops as the core at a git reference and that,
from equal state and inputs, every flop input and output bit is equal.
Used for the one-hot thread select (D-028: 776 of 776 points against the
`sram-macro` core; that session's script was not kept) and for the
carry-save `WAITD` comparison (533 of 533 points against master, 7 s:
`bash formal/equiv_core.sh master` on `waitd-csa`). A seeded off-by-one in
the new adder leaves points unproven, so the script can fail.

Found: in session 3, two faults the core properties of the time would have
let through (a blocked timeout-form wait writing C; START acting on its
own thread); they became properties T9 and P8. Would miss: a fault present
in both versions; anything outside the core.

### 6a. Lineage (D-071)

Each stage of D-071 proves its changed modules cycle-identical to the
previous tag under a constraint that SEMANTICS states. For stage 1 (the
512-word program memory, SEMANTICS 0.7) the constraint is SEMANTICS 17:
programs and host traffic in words 0 to 255, CAP_BUF and REP_BUF written
with bytes 0 and 1 in one transaction while their engine is stopped,
reads of CAP_BUF, REP_BUF and CR_COUNT of at most two bytes, no read of
ID's second byte; MISO compared only where the host samples it.

`formal/lineage_s1.sh` runs the 0.7 `keyer_tile` beside the 0.6.1 tile of
`keyer-s0` (`src/keyer_s0_*`, made from the tag by `formal/legacy_s0/make.sh`)
on the same inputs, with the constraint as assumptions A1 to A9
(`formal/lineage/gen.py`; A7 to A9 are 17's constraints 5 to 7, D-087, D-092), and proves that every pad is equal in every
cycle (MISO at the host's sampling cycles), that each of the 0.6.1 tile's
228 flops equals its 0.7 namesake (zero-extended, 9 stated exceptions),
and that the two program-memory ports act alike on one shared 512-word
memory. k-induction with k = 1 plus BMC depth 24: 355 s and 105 s on a
GitHub runner (`check` run 50249006939), "228 flops matched (11 widened, 9
with a stated exception)". From SEMANTICS 0.14 (D-100) the constraint
gains 8, no host PC write in the cycle the other thread commits `START` on
that thread (assumption A10), because tile 0 now executes the written PC
there (H3 below) and the 0.6.1 tile as tagged did not; on branch `h3-rtl`
the proof compares with the tag as tagged.
`./lineage_s1.sh selftest` breaks the 0.7 tile in two ways inside the
constraint and requires both to fail. `check_all.sh` runs it in place of
the old frozen-tile check. The simulation side: `test/tb.v` runs a 0.6.1
tile beside the 0.7 tile in the lockstep tests and compares its pads.

Found: the model's lineage tests (`tools/test_lineage.py`, beside the
0.6.1 model in `tools/legacy/`) found the four gaps that D-074 closed in
SEMANTICS 17 (CALL at word 255, the address after a transfer ending at
255, `base + n` counting the entries used, MISO after the last byte read)
and BUGS 103 (`fw/i2c_slave.s` relied on 0.6.1's JMPR); the simulation
comparison found BUGS 104; the byte-wise CAP_BUF write (BUGS 105, D-077)
became the proof's assumption A6.
Would miss: a behaviour outside the constraint (programs above word 255
are covered by the model tests and lockstep, not by lineage); anything
outside the tile.

### 6b. Lineage of stage 2 (crossbar v2, D-071)

Stage 2 changes the front end and the crossbar only (the tiles are
unchanged: `check_frozen` passes). The constraint is SEMANTICS 18.5: the
host never addresses 0x74 or 0x75, and no read of MCID clocks a rising SCK
edge of its second byte. `formal/lineage.sby` (N = 2, 3, 8) runs the 0.8
`keyer_front` and `keyer_xbar`, wired as the top wires them, beside
keyer-s0's (`formal/legacy_s0_xbar/`, byte-identical to `src/` at 41acda6
on branch `multi`; check_all compares them) on the same inputs, with the
pads and every tile output free, and proves under that constraint, read
at the SPI pins with 10.1's timing, that the pads, every tile's `ui_in`,
`sel` and `own` are equal in every cycle (PDR, unbounded; 38 s, 46 s and
98 s). Weakening either assumption gives a counterexample.
`formal/enoff.sby` proves 18.4's first bullet with the host unconstrained:
in every cycle in which every PASS and LOOP enable is 0 the same signals
equal keyer-s0's, MISO excepted while a read of 0x73 to 0x75 is acted on.
`formal/xbar.sby` proves 18.4's pass-through, sharing and
non-interference properties (k-induction, depth 3, a full proof: the
crossbar's only state is two-cycle shift registers). Simulation:
`test/test_xbar2.py` (latency 2 for every pin pair, XOR, LOOP for every
j and q, two lockstep tests against the model). Each proof fails on a
deliberately broken crossbar (one UNKNOWN, not a pass). Not proved: the
crossbar at N = 1 (z3 did not finish in 5 minutes; the chip has N = 3,
`SYNTH_PARAMETERS` in `src/config.json`).

### 6c. The 256-word tiles (D-085, D-100)

Tiles 1 and 2 are keyer-s0's tile (SEMANTICS 19). `formal/legacy_s0/make.sh
--check` regenerates `src/keyer_s0_*` from the tag, and
`formal/legacy_s0/equiv.sh` proves the tile in `src/` equivalent to the
tagged one: 5,724 of 5,724 points (`check` run 50249006939). D-100 changes
those tiles by one fix, the H3 fetch mux: on branch `h3-rtl`,
`src/keyer_s0_*` is the tag plus `formal/legacy_s0/d100.patch`, the
equivalence is run against the tag plus that patch, and
`formal/legacy_s0/fix.sh` proves the fixed tile equal to the tag as
tagged, every pad and every flop on one shared memory, under D-100's one
assumption (no host PC write in the cycle the other thread commits `START`
on that thread); its selftest shows the induction failing on exactly that
race without the assumption (BUGS 154). The freeze candidate's `check` run
is the evidence (D-100).

Found: QA's red team 7 read tiles 1 and 2 against keyer-s0's own spec and
found only S6 (below). Would miss: anything outside the tile.

### 6d. Netlist equivalence (D-104 1)

`formal/lec/run.sh NETLIST` proves with Yosys that a `gds` run's netlist
(`tt_submission/tt_um_ahan17x_keyer.v`) does what the RTL says, with the
SRAM macros as black boxes on both sides (method: `formal/lec/README.md`).
The netlist is read with standard-cell models that `formal/lec/cells.py`
makes from the PDK's own simulation models at the run's PDK commit
(FACTS S93, I11-I13), each compared with the PDK's model in Icarus first
(52 cell types, 0 differences). Every netlist flop is paired with an RTL
flop: by any RTL name of the net it drives, or (the 48 read-address
registers Yosys adds to the FIFO memories, which have no name in either
netlist) by simulated next-state function. RTL flops left over must be a
constant or a duplicate of a paired flop, and that is then a proof
obligation. Both designs are cut at flops and macro pins and every cut
point is proved equal: from paired states the netlist loads every flop
with the RTL's next value, clocks it from `clk` on the rising edge, never
resets it asynchronously (each `RESET_B` is a tie-high), and drives the
same values into the macros and onto the pads. The RTL's `x` (variables
a branch leaves unassigned) is a don't care, as synthesis read it.
Synthesis recoded the serializer's 2-bit `tx_state` one-hot in each tile;
the gold side gets the same recoding and step 2b proves it on the whole
RTL by induction (`equiv_make -encfile`, 8,966 points).

On the freeze's netlist (`gds` run 51012864700, commit 384d9a0, whose
`src/` is `rtl-freeze`), run locally with Yosys 0.71 on 2026-12-23:
4,952 of 4,952 netlist flops paired (4,904 by name, 48 by function); the
RTL has 5,112 after Yosys's own mapping, and its other 160 are pad
synchronizers that synthesis merged because another flop samples the same
pad the same number of cycles deep: tiles 1 and 2's `level`, `level2`,
`u_pins.sync1`, `u_pins.lvl_d1` and `u_host` `sck_s`, `mosi_s`, `mosi_q`
(into tile 0's), five in tile 0 (its host interface's SPI synchronizers
and its pin unit's, into each other), the crossbar's `xs`, `xs1` and the
front end's `sck_s`, `mosi_s`. Each is proved to load the same value as
the flop it was merged into; no flop was removed as a constant. 15,312 of 15,312 points proved: EQUIVALENT. Runtime 1,415 s on this Mac with another session's simulation running (FSM proof 414 s, equivalence 966 s, the rest 35 s), peak memory 1.75 GB (the FSM proof; the equivalence 1.36 GB).

Planted bugs (`formal/lec/plant.py`, the first instance in file order that
matches each rule, so the same netlist always gives the same mutants),
each checked with the same script (locally, three at a time, about 27
minutes each; these runs had a later `equiv_struct` pass, since dropped as
it only merged points already proved, so their counts are out of 10,310
merged points rather than 15,312):

| Mutant | Edit | Result |
|---|---|---|
| `invert` | tile 1: an inverter reading `u_core.prescale[1][4]` becomes a buffer | fails: 106 points unproven (`d:tile1.u_tile.u_core.now[1][...]` and others) |
| `swap` | the inputs A1 and B1 of an `a21oi_1` swapped (a crossbar gate that reads tile 2's pin level) | fails: 13 (`uo_out[2]`, pins 11-14's synchronizers in every tile) |
| `reset` | tile 0: the flop of `u_core.sel_io[0]` gets `rst_n` on its asynchronous reset instead of its tie-high | fails: 1 (`r:tile0.u_tile.u_core.sel_io[0]`) |
| `reroute` | crossbar: a `mux4` select moved from `pass[72]` to `pass[73]` | fails: 13 (`uo_out[3]`, pins 11-14's synchronizers) |
| `cut` | tile 1's SRAM: `A_ADDR[3]` cut from its driver | fails: 1 (`m:tile1.u_tile.u_imem.u_sram:A_ADDR[3]`) |
| `commute` | control: the two inputs of a `nand2_1` swapped (equivalent) | passes: all points proved |

The `lec` workflow (`.github/workflows/lec.yaml`) runs the check and the
mutants, one job each, after every successful `gds` run (`workflow_run`,
FACTS G5) and by hand with a run id; it reads the netlist from the run's
`tt_submission` artifact and the RTL at the commit in its
`commit_id.json`, which must equal the run's head commit.

**After QA's red team 14 (D-110, BUGS 193 to 195).** Seven wrong designs
passed the check as it was on 2026-12-23. Structural checks now run before
the proof and refuse them; `formal/lec/README.md` has the table and what is
still not covered. `lec` run 51659445477 (2026-12-24, on the same `gds`
run, checks as of 83cb247): 4,952 of 4,952 netlist flops paired, 15,312 of
15,312 points proved, EQUIVALENT; `commute` passes, `invert`, `swap`,
`reset` and `reroute` fail the proof, `cut` is now refused earlier
(undriven net); QA's seven:

| Design | Refused as |
|---|---|
| `qa_short_q`, `qa_short_d` (a second driver on a flop's output, on its data net) | multiply driven net |
| `qa_own_model` (a cell model in the netlist file) | netlist defines a module |
| `qa_rtl_undriven` (an undriven RTL wire) | undriven net |
| `qa_rtl_simonly` (code synthesis alone reads) | SYNTHESIS |
| `qa_rtl_sens` (an incomplete sensitivity list) | event list |
| `qa_rtl_define` (a define in the configuration) | config key |

**After QA's red team 19 (P2b, BUGS 201).** 18 of 30 new wrong designs
passed those checks: the same faults written another way (a `wand` net, a
pin at z, a bus one net short). The netlist must now have the one form the
freeze's has, cells and SRAMs joined by one-bit wires
(`formal/lec/netlist_form.py`), and the RTL rules are stricter. `lec` run
51929305443 (2026-12-26, the same `gds` run, checks as of 30633fa): the
same counts, 15,312 of 15,312, EQUIVALENT; `commute` passes and the five
planted bugs fail as before; the seven above and 25 designs of the new
round are refused, each for its class. The others, and what catches or
excuses them, are listed in `formal/lec/plant_qa2.py`; one, a function that reads module signals, is
still accepted (`formal/lec/README.md`).

The first GitHub run, 51331690151 (2026-12-23, before these checks), had
the same counts.

Found: no difference between the netlist and the RTL. Would miss: the
macros' insides; anything the cell models get wrong in the same way the
PDK's do (the comparison is against the PDK's own models); layout against
netlist (LVS, in the flow); timing; a fault in Yosys's own semantics
shared by both sides (both are read by Yosys); behaviour before the first
clock edge after reset for the 160 merged flops.

### 7. Gate level

The `gl_test` job simulates the hardened netlist with the PDK cell models
and the vendored macro model and runs the tests that need only the pads
(host interface, the driver's self-tests, UART loopback, capture and
replay demo); the lockstep tests skip. `fpga/alhambra2/sim.sh` does the
same on the Yosys iCE40 netlist, where the program memory and the four
FIFOs are block RAMs. For the Alhambra II (iCE40) build that is the whole
result: synthesis, place and route, and this simulation; that bitstream
has not run on a board (D-035). The Tang Primer 25K build
(`fpga/tangprimer25k`) has: the single-tile chip frozen on 2026-12-11
ran there on 2026-12-14 and 2026-12-15 (`docs/BENCH.md` sections 2 and
4), and the frozen three-tile chip from 2026-12-24 to 2026-12-27
(`docs/bench_1225.md`, BENCH section 8).

Found: two faults of the test configuration on the first run (a missing
primitive file, power pins the netlist does not have; docs/AREA.md), none
in the design. Would miss: timing (STA covers it, docs/AREA.md); anything
the pads-only tests do not do.

**The whole suite on the netlist (D-104 2, 2026-12-23).** Until the
freeze, 71 of the 106 tests skipped at gate level: every lockstep test
compares the RTL's internal state with the model, and nothing inside the
netlist has those names. Now `keyer_tb.Lockstep` (and `test_keyer_n.
LockstepN`) become `keyer_tb.PadLockstep` at gate level (and on the RTL
with `make KEYER_PADS_ONLY=1`): the chip model `keyersim_n.KeyerN` with
its pin-level host interface per tile, built with the chip's NCORES and
MEM512, takes the pads' inputs and must show the netlist's `uo_out`,
`uio_out` and `uio_oe` in every cycle, all 24 bits (MISO is not compared
in the two cases SEMANTICS leaves open, an outbox read past its last push
and an IMEM_DATA read while a thread runs; both counted). At the end of
every `lockstep_firmware` test it reads tile 0's CTRL, STAT, both PCs,
LEVELS and PINOUT over SPI under the same comparison (`PadLockstep.audit`):
which threads run, halted or are blocked, where they stopped. What the
pads cannot show is lost at gate level and kept at RTL: the registers
r0-r7, flags, FIFO contents not read, the RTL's internal signals. The
RTL run is unchanged (it still compares the internal state).

| Test | Runs at gate level | Reason |
|---|---|---|
| 109 of the 111 tests in `test/Makefile`'s modules | yes | the lockstep ones through `PadLockstep`; `test_x2_xor_owner_shared_unowned` reads each tile's pads from the model instead of from inside the top; `test_h3`'s race tests find the cycle of the race from the model's commits; `test_program_memory_macro_static_inputs` reads the pins of all three SRAM instances of the netlist |
| `test_xbar2.test_x2_loop_every_j_and_q` | no | it reads every tile's `ui_in` while the tiles are idle: no pad shows a tile's input. LOOP is covered at the pads by `test_x2_uart_bitflip_loop_lockstep` and `test_x2_random_lockstep` |
| `test_keyer_n.test_n8_miso_in_the_cycle_that_acts_on_csn_high` | no | it needs an eight-tile build (`make NCORES=8`); the netlist is the three-tile chip |

Checks kept at RTL only, inside tests that run at gate level: the program
memory words read from the RTL memory array (`test_imem_write_read`,
`test_s1_imem_data_streaming`, which also read the words back over SPI)
and `test_s1_buf_registers_byte_2`'s look at the capture unit's state.
`test_catalogue` and `test_faults` are not in the Makefile's modules
(other workflows run them) and still skip at gate level.

Shown locally on the freeze's netlist (zero delay; the cell models of the
PDK at `pdk.json`'s version, Icarus 13.0): `test_lockstep_alu_and_branches`
and the macro test pass; `test_xbar2`, `test_h3`, `test_mut_tiles` and
`test_keyer_n` (20 tests): 18 passed and the 2 above skipped, in 2,378 s. A model pad flipped in one cycle fails
the run at that cycle, and a model PC one word off fails the audit
(scratch tests, not kept). The whole suite through the same pads-only
harness on the hybrid RTL (`make KEYER_PADS_ONLY=1 NCORES=3 MEM512=1`):
109 passed, the 2 above skipped (after BUGS 172). The count on the netlist
is `gl_full`'s (below).

**7b. Timing simulation with the layout's delays (D-104 2).** The
layout's SDF files (LibreLane, one per corner at nominal parasitics:
`nom_fast_1p32V_m40C`, `nom_typ_1p20V_25C`, `nom_slow_1p08V_125C`; FACTS
V5) are written into the netlist by `test/sdf_delays.py` as delayed
assignments, one per cell output (its IOPATH delay; arcs to one output
merged: the largest at slow and typical, the smallest at fast) and one per
cell input pin (its INTERCONNECT delay). Icarus's own `$sdf_annotate`
could not be used: it had read an eighth of one SDF after 20 minutes on
this flat netlist and then aborted (FACTS V3). The test clock is 16.666 ns
(60 MHz, the chip's; the SDC's is 16.667 ns, FACTS V6). The tests drive
and read the pads at the test clock's edge, so the DUT is clocked on the
test clock delayed by a fraction of the period, which gives input-pad
paths that fraction and output-pad paths the rest; the script times its
own delays and picks the split that leaves both the same margin. It
refuses an SDF that is not the corner asked for, that holds an entry it
cannot read, or that leaves a connected pin without a wire delay (QA's
P3b, BUGS 199; until 2026-12-26 it left out 191 to 198 of the 108,309 wire
entries, all 0.000 ns, or 0.001 ns on constant nets). Its path
report on the freeze's layout (ns; register times relative to the
register's own clock pin):

| Corner (SDF value, arc merge) | Clock pad to registers | Input pad to register | Register to output pad | Register to register, longest / shortest | DUT clock delay, pad margin |
|---|---|---|---|---|---|
| slow (max, largest) | 1.249 to 1.479 | 7.341 | 8.469 | 14.413 / 0.931 | 7.769, 0.428 |
| typ (typ, largest) | 0.784 to 0.996 | 4.495 | 5.278 | 8.662 / 0.554 | 7.942, 3.447 |
| fast (min, smallest) | 0.531 to 0.707 | 2.730 | 3.232 | 5.009 / 0.269 | 8.082, 5.352 |

They agree with signoff STA (FACTS V7): 16.667 - 0.25 uncertainty - 2.079
slack = 14.34 ns of setup path at slow against 14.41 here (merging arcs is
pessimistic); hold slack 0.053 ns at fast against a shortest path of 0.27
ns (STA adds the hold time and the uncertainty). The output pad paths at
slow, 8.47 ns, are longer than half the period: the input and output
delays of the SDC (3.33 ns each) leave 13.33 ns for either, and the
simulation can give both only 16.67 ns together, which is why the split
is chosen per corner.

No timing check runs (Icarus 13 has none, FACTS V1): a path that misses
the clock shows as a wrong value at a pad in the cycle-by-cycle comparison.
With every delay of the slow corner scaled by 1.5 and by 2,
`test_lockstep_alu_and_branches` fails at cycle 37,627 (MISO, in the end-of-test
audit); at 1.25 it passed before the audit existed. The subset
(`gl_full.yaml`, job `timing`, each corner):

| Group | Tests | What it covers |
|---|---|---|
| tile0 | `test_lockstep_uart_loopback`, `test_s1_id_version`, `test_s1_wrap_511_to_0`, `test_lockstep_replay_host_waveform_and_loopback_capture`, `test_lockstep_capture_groups_and_idle_entries` | tile 0 (512 words): both threads, UART on the pins, the SRAM written over SPI and fetched, the PC wrap at 511; the host interface; capture and replay |
| ser_xbar | `test_lockstep_ser_manchester_tx`, `test_lockstep_ser_nrzi_rx`, `test_x2_pass_latency_two_every_pin_every_source`, `test_x2_random_lockstep` | the serializer out and in; the crossbar: every pin from every source, and random configurations under traffic |
| tiles | `test_every_tile_alu_flags_branches_status`, `test_every_tile_inb_inw_levels`, `test_h3_tile1_256_pc_write_in_start_cycle` | tiles 1 and 2 (256 words, keyer_s0) with tile 0: one program on all three at once (ALU, flags, branches, the timer; INB, INW and the pin levels), and a host PC write racing START on tile 1. |
| n3 | `test_n3_can_tiles_0_2_uart_tile_1` | the three tiles at once on the shared pins: CAN between tiles 0 and 2 (wired-AND) with UART on tile 1; 145 k cycles, its own job (38 min at slow on this Mac) |

Locally (this Mac): `test_lockstep_alu_and_branches` passes at all three
corners; the whole subset, 13 tests, passes at each corner: 13 of 13 at
fast, typ and slow (the n3 test 38 min at slow). On GitHub, `gl_full`
run 51659526282 on `gds` run 51012864700 (2026-12-24): 109 of 109 without
delays, 13 of 13 at each corner, nothing skipped or errored; the earlier
run 51370192306 gave the same counts before red team 15's fixes (BUGS
196). Its controls: the IRQ pad floating fails at cycle 0, a stuck
program counter bit and the slow corner's delays doubled both fail
`test_lockstep_alu_and_branches` at cycle 37,627, and `sdf_delays.py`
refuses an SDF whose flops have no delay (4,952 outputs) and the doubled
delays (a path does not fit the clock). Would still miss:
a path that misses the clock but that no test in the subset exercises
(a late path shows at a pad when a test uses it, not otherwise);
anything outside the subset at speed, and timing checks inside a cell
(setup and hold windows are not modelled: only the path delays are; STA
covers both, docs/AREA.md).

**Power-grid connectivity: `pdn_check` (D-067).** The post's FAQ asks,
after an SRAM power-grid fix, for LVS to match and for "the IR-drop report
says all VPWR/VGND shapes are connected" (FACTS C14, C20). The design uses
Tiny Tapeout's official grid (`Project.ExtendPowerStripes` after
`OpenROAD.GeneratePDN`, D-061). Under LibreLane 3.1.0rc1, OpenROAD's PSM
counts a fixed macro's LEF obstructions as metal (FACTS T23), so the stock
IR-drop step stops on supply stripes crossing the SRAM's Metal4 OBS band
at the VDD!/VDDARRAY! split (FACTS T24), and the flow runs with
`RUN_IRDROP_REPORT` false (D-065). **Tiny Tapeout's own CMOS5L SRAM example
fails the same stock check on this toolchain** (FACTS T25): its final
layout (its run 42110088562, hardened with 3.1.0.dev4, whose report was
clean) checked by `check_power_grid` in `librelane:3.1.0rc1` gives
PSM-0069 on VPWR with nine PSM-0043 shorts against the macro, all inside
the same nine OBS band rectangles as ours (our `pdn_check` run
49684200615, job `example`). The macro's GDS has no Metal4 in any of its
57 Metal4 OBS rectangles (`tools/test_pdn_check.py`): the shorts are in
the abstract only. By Ahan's decision (D-067) there is no in-flow
substitute; the evidence is:

- **`pdn_check`** (`.github/workflows/pdn_check.yaml`,
  `scripts/pdn_check.{py,tcl}`), run on every hardening run (list in
  `scripts/pdn_check_runs.json`; a merge needs it green on the exact run):
  1. PSM's `check_power_grid` on VPWR and VGND of the final ODB, in the
     flow's own image: fails on any unconnected shape or instance, and on
     any short that is not a supply net on Metal4 wholly inside one of an
     SRAM instance's Metal4 OBS rectangles with no Metal4 in the GDS
     (placement and orientation applied per instance);
  2. LibreLane's own `OpenROAD.IRDropReport` on a scratch ODB whose SRAM
     instances use a LEF copy without exactly those rectangles: must say
     "All shapes on net VPWR are connected" and the same for VGND;
  3. its own test: one VPWR rail cut off from the grid must fail pass 2.
  For the frozen chip's layout (`pdn_check` run 51153302734 on `gds` run
  51012864700): 27 shorts on 18 OBS rectangles, 0 problems; both nets
  connected; worst IR drop 0.467 mV (VPWR), 0.421 mV (VGND); the cut rail
  refused. On the candidate before it (`pdn_check` run 50564372178 on
  `gds` run 50219179772) the counts were the same, at 0.338 and 0.332 mV.
  (The first run, 49663652464 at N = 2, gave 18 shorts, nine per
  macro.) Local tests: `tools/test_pdn_check.py` (18).
- **LVS 0** on every merged run (docs/AREA.md).

Before D-061 (master, `rtl-freeze`): D-055's own `check_power_grid` in
`src/pdn_cfg.tcl` with a waiver of four boxes, and the old flow's IR-drop
report on the same stripes (run 48820628745) gave 0.23 mV.

### 8. Mutation

`tools/mutate.py` makes single-line faults in `src/` (operator swaps,
removed negations, flipped constants, inverted conditions, stuck-at on
every `if` condition, enable-like assignment and enable-like instance
port), runs the checks of layers 4 and 5 fastest first and stops at the
first that fails. A kill is a test failure reported in `results.xml` or a
counterexample from a proof, nothing else (D-031). Its own tests
(`tools/test_mutate.py`) include controls for the equivalence step.

**Sample of 2026-10-04** (150 of the 1,535 mutants, seed 1, master at
9838914 plus the protocol tests; rows in `docs/mutation_sample.jsonl`):

| File | Mutants | Killed | Survived | Equivalent | Error | Score |
|---|---|---|---|---|---|---|
| `keyer_capture.v` | 37 | 36 | 0 | 1 | 0 | 100.0% |
| `keyer_core.v` | 34 | 33 | 0 | 1 | 0 | 100.0% |
| `keyer_fifo.v` | 2 | 2 | 0 | 0 | 0 | 100.0% |
| `keyer_host.v` | 45 | 40 | 0 | 5 | 0 | 100.0% |
| `keyer_isa.vh` | 14 | 12 | 0 | 2 | 0 | 100.0% |
| `keyer_pins.v` | 9 | 9 | 0 | 0 | 0 | 100.0% |
| `tt_um_ahan17x_keyer.v` | 9 | 9 | 0 | 0 | 0 | 100.0% |
| **all** | **150** | **141** | **0** | **9** | **0** | **100.0%** |

| Operator | Mutants | Killed | Survived | Equivalent | Error | Score |
|---|---|---|---|---|---|---|
| op | 28 | 28 | 0 | 0 | 0 | 100.0% |
| neg | 6 | 5 | 0 | 1 | 0 | 100.0% |
| const | 50 | 43 | 0 | 7 | 0 | 100.0% |
| cond | 14 | 14 | 0 | 0 | 0 | 100.0% |
| stuck | 52 | 51 | 0 | 1 | 0 | 100.0% |

How it got there. The first pass, against the suite as it stood (26 cocotb
tests), killed 128 and left 22: 15 survivors, 2 proved equivalent by Yosys,
and 5 capture mutants stopped at a proof that no longer closed (then
treated as an error, now as inconclusive). Of those 22:

- 13 were faults nothing looked at. Two fell to tests that already existed
  once the inconclusive proof no longer ended the run, two to the new SPI
  slave and I2C slave lockstep tests (`OEF` had never been executed; the
  outbox-empty status bit), and nine needed new tests, all in
  `test/test_corners.py`:

  | Test | Fault it kills |
  |---|---|
  | `test_lockstep_undefined_encodings` | an undefined ALU1 sub-opcode writing Z |
  | `test_lockstep_status_word_fifo_bits` | `RDS` bit 1 (inbox full) stuck at 0 |
  | `test_thread1_fifos_from_the_host` | the INBOX1 register address decoded as OUTBOX1's: no test had written thread 1's inbox over SPI |
  | `test_two_byte_registers_take_exactly_two_bytes` | CAP_CFG and CAP_BUF written after every byte instead of after byte 1 |
  | `test_miso_is_low_outside_a_transaction` | MISO idling high (SEMANTICS 10.1 since D-033) |
  | `test_lockstep_capture_trigger_needs_a_transition` | the capture triggering on a level that already matched at ARM |
  | `test_lockstep_replay_stop_and_underrun` | the underrun conditions swapped; the prefetch not emptied on STOP or underrun |

- 9 are equivalent: 4 proved by Yosys (two opcode defines the RTL never
  uses, a default the decode always overrides, the `_unused` wire), 5
  listed with reasons in `tools/mutate_equivalents.md` (reset values and a
  reset condition in the host interface whose effect is overwritten before
  anything can read it).

Score of the sample after that: 141 killed of 141 non-equivalent. It is a
sample: in the first pass about one mutant in ten was a real gap, so the
other 1,385 mutants will hold more of them, fewer now that the new tests
exist. The full campaign is the `mutation` workflow (16 shards, started
from the Actions tab; about 51 s per mutant here with four workers, so
roughly 45 minutes a shard on a runner at half this machine's speed). Its
survivors get the same treatment: a test, or a row in
`tools/mutate_equivalents.md`.

**Full campaign of 2026-10-05** (GitHub run 37260274984, 16 shards, on
master a56aae4: the design before the serializer; rows in
`docs/mutation_full.jsonl`). As the runners reported it:

| File | Mutants | Killed | Not killed | Equivalent (Yosys) | Error |
|---|---|---|---|---|---|
| `keyer_capture.v` | 357 | 335 | 18 | 4 | 0 |
| `keyer_core.v` | 426 | 399 | 14 | 13 | 0 |
| `keyer_fifo.v` | 35 | 35 | 0 | 0 | 0 |
| `keyer_host.v` | 357 | 290 | 64 | 3 | 0 |
| `keyer_imem.v` | 15 | 7 | 8 | 0 | 0 |
| `keyer_isa.vh` | 98 | 85 | 1 | 12 | 0 |
| `keyer_pins.v` | 176 | 147 | 23 | 6 | 0 |
| `tt_um_ahan17x_keyer.v` | 78 | 67 | 7 | 4 | 0 |
| **all** | **1,542** | **1,365** | **135** | **42** | **0** |

No mutant ended in error. Every one of the 135 was then judged by the rule
of D-031 and re-run locally (only those mutants, with the new tests in the
suite):

| Verdict | Mutants |
|---|---|
| a test gap, now killed by a new test | 80 |
| equivalent, with a reason in `tools/mutate_equivalents.md` (41 new rows; 5 rows from the sample) | 46 |
| unresolved: SEMANTICS does not define the behaviour the mutant changes (D-038, open) | 9 |

**Score after processing: 1,445 killed, 88 equivalent, 0 errors, 9
survivors: 1,445 of 1,454 non-equivalent mutants, 99.4%.** The nine
survivors are listed in D-038 with what the RTL does; each becomes a kill
or an equivalent once Ahan decides the four questions.

**After D-038 (2026-10-05):** Ahan's answers settled the nine. Five are
kills: `host-931f4e64`, `host-2b5da9fb`, `host-160d459e` and
`host-4bbc0a41` by `test_miso_is_low_except_while_read_data_is_shifted_out`
(MISO sampled in every cycle of writes and of a read's command byte), and
`host-b6056c12` by the fourth byte of the PINS read in
`test_reads_of_ctrl_pins_pinout_and_unmapped_registers`. Four are
equivalent under the contract as it now reads: `host-6c196bbf` (CS_n is
high across the release of reset) and `host-07c66559`, `host-5fe456e3`,
`host-38125bb3` (an IMEM_DATA read while a thread runs is unspecified).
All ten mutants concerned (the nine and `host-c6659575`) were run again
against the full suite: the five kills and five survivors above.
`host-c6659575` stays equivalent; its row now gives the reason for the
case the contract still allows. **1,450 killed, 92 equivalent, 0
survivors: 1,450 of 1,450 non-equivalent mutants** of the design before
the serializer.

The new tests of that campaign, in `test/test_mut_host.py` (10 tests today,
the pads-only ones also run on the gate-level netlist) and
`test/test_mut_core.py` (10; `grep -c '^async def test_'`):

| Test | What had not been looked at |
|---|---|
| `test_irq_follows_each_condition` | each IRQ condition and each IRQEN bit by itself (10 mutants) |
| `test_fifoclr_bits_and_extra_bytes`, `test_byte_0_registers_ignore_further_bytes` | which data byte of a write counts, per register (11) |
| `test_reads_of_ctrl_pins_pinout_and_unmapped_registers` | read-back bytes nobody had read (4) |
| `test_hard_reset_in_the_middle_of_activity` (both modules) | reset applied to non-zero state: every earlier test reset once at time zero (5) |
| `test_imem_data_writes_dropped_while_a_thread_runs`, `test_lockstep_replay_fetches_against_host_and_thread_start`, `test_capture_writes_while_the_host_reads_registers` | memory-port arbitration between host, engines and a starting thread (6) |
| `test_pp_returns_a_pin_to_push_pull` | `PP` had never been executed after `OD` (1) |
| `test_lockstep_pin_modes_and_reserved_pins` | `OEN`/`OEF`/`PP`/`OD` on pins in the other mode, PINMODE on driven pins, pin 24 (14) |
| `test_lockstep_replay_writes_every_group` | replay on every pin group (5) |
| `test_lockstep_delay_jmp_addi_and_soft_reset`, `test_lockstep_delay_count_cleared_under_a_rewritten_word`, `test_lockstep_delay_count_untouched_while_blocked` | the `DELAY` count against stops, soft reset and blocking (11) |
| `test_lockstep_capture_groups_and_idle_entries`, `test_lockstep_capture_queue_while_the_port_is_busy`, `test_lockstep_replay_underrun_at_saturation` | capture groups, idle entries at 4,095 cycles, the queue with the port busy, underrun at saturation (12, among them the 13 mutants on which the capture proof merely stopped closing) |
| `test_program_memory_macro_static_inputs` | the macro's `A_DLY` tie-off: the vendored model ignores it, the silicon does not (1) |

What the campaign says about the suite: the gaps were not in the datapath
(the lockstep comparison kills those) but in three places the sample had
only hinted at: reset of non-zero state, host-register corner bytes, and
pin and capture corners no firmware happens to reach. The 41 new
equivalents are reset values overwritten before anything reads them (the
host's strobes and shift registers, `level2` and the capture queue words
in the first cycles), and seven BIST inputs of the macro that are cut off
by `A_BIST_EN = 0` in the macro's own netlist. One documented equivalent
from the sample, `host-c6659575`, held only if CS_n is high when reset is
released; SEMANTICS 10.1 now requires that (D-038, BUGS 48).


Which check kills first (the fastest failing check, so slow tests are
under-represented):

| Killing check (the fastest that fails) | Mutants |
|---|---|
| `test.test_capture_registers` | 34 |
| `test.test_lockstep_replay_host_waveform_and_loopback_capture` | 30 |
| `test_jtag_master.test_lockstep_jtag_slow_host` | 17 |
| `test.test_fifo_roundtrip_and_status` | 13 |
| `test.test_id_and_registers` | 7 |
| `test.test_lockstep_random_programs` | 5 |
| `test.test_pc_readback_and_soft_reset` | 5 |
| `test.test_pads_uart_loopback` | 4 |
| `test.test_lockstep_alu_and_branches` | 3 |
| `test.test_lockstep_capture_replay_demo` | 2 |
| `test_host.test_host_capture_replay_demo` | 2 |
| `test_corners.test_lockstep_replay_stop_and_underrun` | 2 |
| `test.test_lockstep_pins_timer_delay` | 2 |
| `test_host.test_host_selftests` | 2 |
| `test_corners.test_two_byte_registers_take_exactly_two_bytes` | 2 |
| `formal:pins` | 2 |
| `test_corners.test_lockstep_capture_trigger_needs_a_transition` | 1 |
| `formal:capture` | 1 |
| `test_corners.test_lockstep_status_word_fifo_bits` | 1 |
| `test_i2c_slave.test_lockstep_i2c_slave` | 1 |
| `test_corners.test_lockstep_undefined_encodings` | 1 |
| `test_corners.test_thread1_fifos_from_the_host` | 1 |
| `test_corners.test_miso_is_low_outside_a_transaction` | 1 |
| `test_ps2_host.test_lockstep_ps2_host` | 1 |
| `test_spi_slave.test_lockstep_spi_slave_filler_and_foreign_traffic` | 1 |

**Full campaign of 2026-10-05, second run** (GitHub run 37339747331, 16
shards, 2 h 11 min, on branch `d039` at 103b52d, the commit that
became master: the design with the serializer, D-038 and D-039; rows in
`docs/mutation_full.jsonl`, which this run replaces). 2,118 mutants: the
1,541 of the first campaign that still exist, every one with the verdict
it had, and 577 new ones (499 in `keyer_ser.v`, 40 in the core, 18 in the
pin unit, 10 each in the header and the top). As the runners reported it:

| File | Mutants | Killed | Equivalent (Yosys) | Documented equivalent | Not killed | Error |
|---|---|---|---|---|---|---|
| `keyer_capture.v` | 357 | 348 | 4 | 5 | 0 | 0 |
| `keyer_core.v` | 466 | 453 | 12 | 1 | 0 | 0 |
| `keyer_fifo.v` | 35 | 35 | 0 | 0 | 0 | 0 |
| `keyer_host.v` | 357 | 324 | 3 | 30 | 0 | 0 |
| `keyer_imem.v` | 15 | 8 | 0 | 7 | 0 | 0 |
| `keyer_isa.vh` | 107 | 95 | 12 | 0 | 0 | 0 |
| `keyer_pins.v` | 194 | 181 | 6 | 5 | 2 | 0 |
| `keyer_ser.v` | 499 | 488 | 4 | 0 | 5 | 2 |
| `tt_um_ahan17x_keyer.v` | 88 | 82 | 4 | 2 | 0 | 0 |
| **all** | **2,118** | **2,014** | **45** | **50** | **7** | **2** |

The nine open ones, by the rule of D-031 (each re-run locally afterwards):

| Mutant | What it changes | Outcome |
|---|---|---|
| `pins-1f01193d`, `pins-6aebafec` | a pin command on pin 8 (`ui0`) is taken for `uio0` | killed by three lines added to `test_lockstep_pin_modes_and_reserved_pins`. The first campaign had them killed by the random-program test alone; the serializer changed what that seed generates. A kill that rests on a random program is luck: the directed lines are the test |
| `ser-91be2d9b`, `ser-aa3e5967`, `ser-3ec99bb2` | `rx_drop` set only when a byte and a frame end are both untaken, or only when a `SERRX` completes | killed by the new `test_lockstep_ser_drop_of_a_frame_end_alone` |
| `ser-0ee4765b`, `ser-868ac465` | `rx_drop` set although a `SERRX` takes the item in the cycle of the frame start; cleared by a `SERRX` that returns a byte | killed by the new formal property S6 (`formal/ser_stuff_props.sv`): `rx_drop` as a function of the previous cycle's ports, proved unbounded. No firmware test puts a `SERRX` in the exact cycle of a frame start |
| `ser-4ecb1f42`, `ser-6c7f8fd9` | default values of `e_b` and `bit_d`, read only when their strobe is set | the runner's serializer proof timed out on them; locally Yosys proves both equivalent at the module level |

**Score: 2,021 killed, 97 equivalent (47 by Yosys, 50 documented), 0
errors, 0 survivors: 2,021 of 2,021 non-equivalent mutants.** No RTL or
model fault was found; the campaign found two holes in the suite (the pin
8 boundary and the same-cycle cases of `rx_drop`) and both are closed.

**The documented equivalents, proved where a proof closes (2026-10-06).**
The campaign's equivalence check (`yosys_equiv`) asks for equality from
every state; the 50 documented rows of `tools/mutate_equivalents.md` (the
file has 53 rows today) are equal only
from the states a reset produces, so they rested on written reasons. `python3
tools/mutate.py prove-equivalents` now tries the **reset-sequence miter**
on each: two copies of the chip (the design and the mutant) with the same
pads and the same program-memory read data (the memory instance is
everted out of each copy: its port becomes outputs of the design and its
read data a free input, so the proof covers any memory contents), asserted
equal at `uo_out`, `uio_out`, `uio_oe` and at the memory's write enable,
address and, under the enable, write data, in every cycle from the release
of the first reset on, for every input sequence SEMANTICS 10.1 allows the
host (reset asserted at power-up and held at least three cycles, CS_n high
in the two cycles before a release, SCK half-periods of at least four
cycles, CS_n high at least four cycles between transactions, SCK low when
CS_n falls and when it rises, D-047); the power-up state is all zeros on
both sides and every later reset is checked from every reachable state.
Engines: abc's signal correspondence (which merges the registers of the
two copies that stay equal by induction), then PDR on the AIGER model
(1,200 s per mutant in session 7, 3,600 s in session 8), or with
`--engine` one of `dprove`, `scorr -F 2`, retiming and interpolation;
when correspondence merges every register, a combinational check after
the same reduction decides (BUGS 60). Controls in `tools/test_mutate.py`:
for every engine, a fault visible at a pad after reset gets a
counterexample and a change on an output the top does not use is proved;
the macro branch is skipped. A counterexample is replayed on the
unreduced miter and on the RTL with `tools/miter_cex.py` before it is
believed (BUGS 58).

| Verdict | Mutants | What they are |
|---|---|---|
| proved by the miter (`docs/mutation_full.jsonl` now carries them as `equivalent` with the proof in the note) | 26 (20 in session 7; session 8: `host-37c45961` after D-047, and five rows with `scorr -F 2`) | write pulses and values that reset leaves at 1 for one cycle with a value of 0 (`host-*_we`, `run_val`, `rst_pulse`, `pc_we`, `outbox_pop`, `fifo_clr`, `wdata_q`, `fetch_ok`, `blocked`), the capture queue words `q0`, `q1`, the `uo` edge history (`uo_d1`, `uo_d2`), all in 10 to 25 s |
| no verdict from any engine and no counterexample: the row stands on its written reason | 17 (16 after session 8's campaign, and `host-07c66559`, whose counterexample is a read SEMANTICS 10.4 leaves unspecified) | registers whose stale value is overwritten only by a later host byte or edge (`is_write`, `reg_sel`, `shift_in`, `rx_byte`, `imem_hi`, `imem_lo`, the synchroniser resets, the replay prefetch words and `pf_fly`, `level2` and `lvl_d*`, the `IMEM_DATA` read register of D-038) |
| outside the miter | 7 | the BIST tie-offs inside the macro instantiation, argued from the macro's transistor netlist |

Session 8's campaign refuted two rows: `host-37c45961` exposed a real
fault, an IMEM_DATA pair losing its high byte when CS_n rose one cycle
after the last SCK edge (BUGS 56; SEMANTICS 0.5.1 forbids that timing and
the RTL writes the pair whole anyway, D-047), and `host-07c66559`'s trace
is the read while a thread runs that SEMANTICS 10.4 leaves unspecified
(BUGS 58). The 24 remaining reasons stand unchallenged as far as the
proofs went. What the miter cannot see: a register that the
design resets but never writes otherwise, read with a non-zero power-up
value (the power-up state is zero on both sides); the macro's inside.

**Freeze campaign, session 9 (2026-12-11).** Started on master before
the 8x4 merge, so that it runs alongside the hardening runs. It covers the
merged RTL because the three candidate branches differ from master only
outside the RTL: `git diff master t84-old -- src/*.v`, the same for
`t84-new` and `t84-grt`, and the same against `origin/master` 9402783 (the
commit the workflow checks out) are all empty; the branches change only
`src/config.json`, `info.yaml` and, on (b) and (c), the workflow files.
`tools/mutate.py` mutates `src/*.v`. Run 48822072125 on master 7c6629b (same `src/*.v` as 9402783).

Result. The first attempt ran 13 of 16 shards (1,721 mutants): shard 14
failed in `apt-get` (a 403), shards 0 and 13 at the baseline, where the
`capture` proof gave "ERROR PASS" on the unmutated design (BUGS 64: not
reproduced; it passed in every other shard, in the re-run and locally in
5 s). The three shards were re-run (attempt 2) and the report covers all
**2,118 mutants: 2,021 killed, 0 survivors**, 2 errors, both serializer
proof timeouts (`ser-4ecb1f42`, `ser-8872db12`), re-run locally and both
proved equivalent by Yosys at the module level (597 and 607 s), as in
session 8. `mutate.py prove-equivalents --engine pdr,scorr2 --timeout 300`
on the 50 rows left on written reasons: 26 proved by the reset-sequence
miter (the same 26 as session 8), 16 unknown, 7 skipped (inside the
macro), 1 counterexample, `host-38125bb3` (`imem_re` resets to 1), which
session 8 could not get from any engine. Replayed with
`tools/miter_cex.py`: CTRL = 0x01 (thread 0 runs), then a read of
IMEM_DATA, first difference on MISO in frame 229, the read SEMANTICS 10.4
leaves unspecified (D-038). It refutes nothing, as BUGS 58 says for this
row, and the row stays on its reason. **Final: 2,021 killed, 97
equivalent (27 module level, 20 top level, 26 miter, 24 written reason),
0 survivors, 0 errors: every mutant has the same status as in session 8's
campaign** (`docs/mutation_full.jsonl` replaced; 37 notes updated by
`--update`).

That was the single-tile RTL. **Freeze campaign on the three-tile chip
(2026-12-23).** The default files (2,455 mutants) and `keyer_s0_core.v`
(656) ran in runs 51237659057, 51237673114, 51237686716 (cancelled after
its last shard had written its rows) and 51237699989 on `rtl-freeze`;
the three errors were rerun in 51324891520, and `ser-dfd965b3`, whose
proof timed out there, locally with `--timeout 30000` (equivalent at the
module level, 2,624 s). `keyer_tile.v`, `keyer_front.v` and
`keyer_xbar.v` (367) ran in 51423160652. It left 29 survivors in the
front end and the crossbar that an older run on the same files had
reported killed. Those kills were BUGS 123's flaky test, and the tool
judged both files in the two-tile build, where the three-tile tests are
skipped (BUGS 190). `tools/mutate.py` now runs them in the chip's build,
and run 51449484427 reran the 29 there: 11 killed by
`test_n3_front_end_lockstep` (the CORESEL and IRQSRC byte gating), and 18
reset values with a reason each in `tools/mutate_equivalents.md`.
**Final: 3,478 mutants, 3,340 killed, 0 survived, 135 equivalent (34
module level, 29 top level, 72 on a written reason, of which 28 rows also
carry a reset-sequence miter proof from an earlier campaign on the same
source line, not rerun on this RTL), 3 that do not compile
(`tools/mutate_invalid.md`), 0 errors** (`python3 tools/mutate.py
report docs/mutation_full.jsonl --expected --files ...`: no mutant
without a result). `docs/mutation_full.jsonl` now holds these rows. The
other `keyer_s0_*` files are keyer-s0's tile renamed and are not mutated;
`formal/legacy_s0/make.sh --check` regenerates them from the tag and
`formal/legacy_s0/equiv.sh` proves the tile equivalent to it.

Would miss: faults the operators do not make (two-line faults, timing,
anything inside the macro); code under `KEYER_IMEM_FLOPS` is tested with
that define only; a mutant is judged against the checks of layers 4 and 5,
not against lint or the model tests.

### 9. Static firmware timing

`python3 tools/keyerasm.py fw/NAME.s --check-timing [-v]`
(`tools/keytiming.py`, 394 pytest cases in `tools/test_keytiming.py`). The
other layers run a program and look at what happened on the paths the
stimulus took. This one reads the assembled words and, for every `WAITD`,
bounds the slots the program can spend since the instruction that last set
or advanced the deadline (`SETT`, `SETD` or a `WAITD`) along **any** path,
and compares that with the deadline distance (ticks times the period a
`SETT` loaded, when that is a constant): a `WAITD` that can be reached
late completes at once, and the edge it was to time comes late, on a path
a test may never have taken.

How it bounds a path: register constants and the Z and C flags are tracked
where they are known, so a `DJNZ` on a constant runs exactly that many
times and a branch on a known flag goes one way; `CALL`/`RET` follow the
link register; `DELAY n` costs 1 + n slots. A loop it cannot bound needs
`; bound N` on the branch that closes it. A blocking instruction between
the anchor and the `WAITD` is counted as one slot and named in the report
(the time then depends on an outside event); it is a fault until the
`WAITD` line says why it is intended (`; timing: reason`).

Entries: word 0 and every label no instruction refers to, fallen into or
not (the host can start a thread at any of them), each analysed on its own
with every register, LR and the timer period unknown (BUGS 163). A
`JMPR` on a register that is not a known constant goes to every value a
second analysis proves the register can hold there (a jump table:
every entry, not only the label loaded; BUGS 162); where it cannot bound
them to instructions of the program, from some entry, the `JMPR` is a
fault of its own until its line carries `; timing: reason`. The rules are
in tools/keytiming.py's docstring.

Statuses: `ok`; `LATE` (more slots than the distance); `MARGIN` (after a
`SETD`, on time or not depending on the tick phase); `UNBOUNDED`; `WAITS`;
`period?` (the period is not a visible constant: the report gives the
smallest period for which the path is on time); `JMPR` (a computed jump
whose targets are not bounded). Exit status 1 on `LATE`, `UNBOUNDED`,
`LIMIT`, or an unwaived `WAITS` or `JMPR`.

Result on the twelve programs (default parameters), 2026-10-05: 38 `WAITD`
sites, none late, none unbounded, no annotation needed for a loop. Three
sites wait on a blocking instruction and carry a waiver with the reason:
`ps2_host.s` (a `POP` after `BFE` has seen a byte: cannot block),
`ws2812.s` (a `POPT` whose deadline has passed: cannot block), and
`spi_master.s` (a `PUSH` that blocks only while the host leaves the outbox
full; SCK is low then and CS_n rises later, which is the intended
behaviour). The tightest paths at the 60 MHz default (`-v`): `spi_master.s`
6 slots of 7 at its default divider, `ws2812.s` 8 of 14, `usb_ls_device.s`
15 slots of the 80 it has between the end of the host's packet and its
response (60 if the tick phase is against it). At the clocks of 2026-10-05
these were 8 of 11 (`ws2812.s`, 50 MHz) and 15 of 48 (`usb_ls_device.s`,
48 MHz, the count its header derived by hand).

Checked against the golden model: for `uart.s`, `spi_master.s` and
`ws2812.s` the test runs the program and measures the slots between
deadline instructions; the static figure is never exceeded and is reached
exactly in the bit loops.

Found: nothing in the firmware. Would miss: lateness caused by the value
of a register it cannot see (it then follows both branches, which is
safe, or reports `period?`), a slot lost to the capture engine when a
thread is started (SEMANTICS 2.1), the other thread (it has its own
slots), and timing that does not go through `WAITD` (a `DELAY` loop, a
serializer frame's byte pacing). It checks programs at the parameters they
are assembled with: a smaller divider needs its own run (`-D NAME=VALUE`).

### 10. sigrok decode

Layers 3 and 4 judge the waveforms with protocol models written in this
project, by the same author as the firmware they judge; a misreading of a
protocol shared by a program and its model passes both. This layer reads
the same waveforms with decoders written by others: sigrok's
(libsigrokdecode, FACTS M42).

How. With `KEYER_SIGROK_DIR` set, the cocotb tests of the table below
(twelve recordings) record the pads they use once per clock (`test/sigrok_dump.py`: the level on the pin, the
chip's drive or the outside world's as `tb.v` resolves it) and write a VCD
(timescale 1 ns, time = cycle x the clock period the test means: 50 MHz,
48 MHz for USB) and a JSON with the clock, the channel map, the
parameters a decoder needs (the baud divider) and what the test or the
firmware meant to put on the wire. Without the variable nothing is
sampled. `scripts/sigrok_check.py` runs `sigrok-cli` on each recording with
the decoder stack and options that `test/sigrok_cases.json` gives, turns
the annotations into items with the case's rules, and compares them, in
order, with the JSON's `meant`. A case is data: the melody test's MIDI
line needs a case and no code (`uart` with `midi` stacked on it is already
checked, on a line the script makes). Where a decoder cannot follow a
whole recording the test marks moments in it (`MarkWhen`) and the case
decodes from or up to a mark (`from` restarts the decoders, through the VCD
input's `skip`, FACTS M41).

The decoders are libsigrokdecode master `71f4514430` (FACTS M53), fetched
by `scripts/sigrok_decoders.sh` and run by the installed library through
`SIGROKDECODE_DIR`. The packaged 0.5.3 (Ubuntu 24.04, Homebrew) has a
`ps2` decoder that loses step on back-to-back frames (BUGS 66, FACTS M45).

| Case | Recording (test) | Decoder | Checks |
|---|---|---|---|
| `uart_tx` | `test_lockstep_uart_loopback` | `uart`, 1.25 MBd from the divider | TX bytes, warnings |
| `host_spi` | the same test's host traffic | `spi` mode 0 | 542 MOSI bytes, 542 MISO bytes (0x00 except read data), no warning |
| `spi_master` | `test_lockstep_spi_master` | `spi` mode 0 | MOSI, MISO, warnings |
| `spi_slave` | `test_lockstep_spi_slave` | `spi` mode 0 | MOSI, MISO (whole words; the aborted frame's partial word is not decoded, M47), warnings |
| `i2c_master` | `test_lockstep_i2c_master` | `i2c` | START, address, data, ACK/NACK, repeated START, STOP, in order |
| `i2c_slave` | `test_lockstep_i2c_slave` | `i2c` | the same, up to the 5-bit header and after it (M46) |
| `jtag_master` | `test_lockstep_jtag_reset_idcode_bypass` | `jtag` | the IDCODE, IR and BYPASS scans: register, length, TDI and TDO |
| `swd` | `test_lockstep_swd_connect_dpidr_write_read` | `swd` | line resets, JTAG-to-SWD, requests, ACKs, data, parity |
| `ps2_host` | `test_lockstep_ps2_host` | `ps2` | the device's frames and the parity error, in two windows (host-to-device is not decoded, M44) |
| `ws2812` | `test_lockstep_ws2812_frame_refilled_over_spi` | `rgb_led_ws281x` | seven LEDs in wire order, the reset |
| `usb_ls` | `test_lockstep_usb_enumerate_to_address` | `usb_signalling` + `usb_packet`, low speed | 37 packets (tokens with address and endpoint, data payloads, handshakes), no SYNC or CRC error, two bus resets |
| `i2c_pair` | `test_n_i2c_pair_lockstep` (I2C controller on tile 0, `i2c_slave.s` on tile 1) | `i2c` | the bus between two tiles: START, address, data, ACK/NACK, STOP |
| `can_pair` | `test_n_can_two_tiles_lockstep` (`can.s` on two tiles, `uio[0]` shared) | `can` | identifiers, data, CRC-15 sequence, ACK slot |
| `midi_synthetic` | none: a UART line at 31,250 baud made by the script | `uart` + `midi` | note on, note off |

Result (2026-12-11, this Mac: sigrok-cli 0.7.2, libsigrokdecode 0.5.3 with
the pinned decoders, FACTS M52): all 22 checks of the twelve cases then
agree. With the two-tile cases, 14 cases and 24 checks all agree in the
`sigrok` run 50898529605 on s3b. A negative run on
altered recordings (a changed UART byte, a changed USB payload byte, a
missing recording, a missing decoder) fails each with exit status 1.

Found: no fault in the firmware, the models or the RTL. Five bugs in the
check's own set-up (BUGS 66 to 70): the packaged `ps2` decoder (66),
three cases the decoders cannot read as first written (67, 68, 69: they
are limits of the decoders, each shown in sigrok's source) and an option
written as a fraction (70). The protocol models and sigrok agree on every
item the cases cover: the host model's USB packets and CRCs, the I2C
models' ACK bookkeeping, the TAP's IDCODE and BYPASS, the WS2812 bit
coding, the SPI modes.

Would miss: anything outside the recordings (the error-path tests are
not recorded); timing a decoder tolerates (sigrok's UART decoder read the
UART line correctly with a baud rate 2.5% off (divider 41 for 40), so a slightly wrong
divider passes: layer 3 checks the bit times); everything the decoders do
not decode (host-to-device PS/2, a STOP inside an I2C address byte, a
partial SPI word, 10BASE-T: FACTS M43); and the electrical layer. The
VCD's time is the cycle count times the meant period, so a wrong clock
assumption in a test would be carried into the recording.

### 11. Receive tolerance

How far the transmitter's bit rate and edges can be off before the
receivers lose a frame, on the RTL in `src/` (`docs/RX_TOLERANCE.md` has
the figures, the standards' figures they are set against, and a command
for each). The harness (`test/rx_tolerance/`) is the one an independent design review of the
frozen chip wrote (2026-12-23): a Verilator bench that
samples a continuous-time line once a chip cycle into the real input
synchroniser and serializer. `tools/test_rx_tolerance.py` checks, for each
boundary the review measured, that no frame fails at the last value and at
least one fails at the next; Icarus replays 11 of the line signals and
must log the same bytes in the same cycles. Workflow `rx_tolerance`.

Would miss: anything analogue (comparator, metastability, D+/D- skew,
noise); a loss rate below about one frame in 60 for 1518-byte frames;
whether the standards' 10BASE-T figures are right (IEEE 802.3 could not be
fetched: FACTS E1, E15 are unverified).

## QA findings and how each was resolved

A QA session (DECISIONS D-095, `docs/QA.md`) worked
against the hardware candidate (s3b 00a4941) with a fuzz farm that runs
the RTL of the three-tile chip against the model on every pad, a red team
of fresh subagents given only SEMANTICS, isa.md and the RTL (a finding
counts only with a test that fails on the tree), line and toggle coverage,
and a fuzz of the static timing check. QA's severities: **high** the chip
misbehaves in documented use; **medium** in a use the spec allows but no
shipped firmware or host tool makes; **low** the RTL and the spec disagree
where no documented use can tell; **spec** the spec contradicts itself or
is silent. None was high.

The rule for each resolution (Ahan, DECISIONS D-100 3): change the RTL when
the chip does something a user of the documented chip would call wrong;
change the spec when it was silent, contradicted itself, or the difference
cannot be seen by firmware or a host. One finding went to the RTL; the
other twelve were settled in the spec, as the RTL already behaved, in both
tile kinds (the 256-word tiles must stay keyer-s0's tile, D-085, so an RTL
change there needs its own proof and hardening run).

| # | Severity | What it was | How it was found | Resolution | Why |
|---|---|---|---|---|---|
| H1 | low | A write of IRQEN took effect at the end of e + 3; SEMANTICS 10.2 put every write at e + 4, so `uo[1]` rose one cycle before the spec said. | QA's fuzz farm (smoke run, seed 1); replay `test/qa/repro/h1_irqen_e3.json`. The cocotb lockstep could not see it: since BUGS 100 it copies the RTL's `irq_en` into the model every cycle. | Spec: SEMANTICS 0.12.1, 10.2 and 10.3 say IRQEN is registered at e + 3 (D-096, BUGS 132); the model moved. | A host sees only the IRQ line one cycle sooner, which no documented use can tell; both tile kinds do it, and keyer-s0's tile is hardened with it. |
| H2 | low | Reads longer than 255 data bytes left 10.4's repeating pattern: the byte index saturates, so ID, PINS and the others return one byte for ever. | Red team 2 (`test_redteam_02_long_read_pattern`); replays `h2_long_read*.json`. | Spec: SEMANTICS 0.12.2, 10.4 states the saturation (D-097, BUGS 135); the model follows. | No shipped tool or firmware reads that long, and 10.4 already told firmware not to rely on the pattern; both tile kinds saturate. |
| H2a | low | 0.12.2's fix for H2 was one byte off: the interface's count includes the command byte, so the data index stops at 254, not 255 (ID data byte 255 reads 0x4B, not 0x04), and 10.4 contradicted its own PINS row. | QA, checking D-097 on `qafix` (red team 2's test still failed; the same replays). | Spec: SEMANTICS 0.12.4, 10.4 says 254 (D-100 2, BUGS 152); the model follows. | The spec contradicted itself and the RTL; as H2. |
| H3 | medium | A host PC write landing in the cycle the other thread commits `START` was half applied: the started thread ran the word at its old PC once, then continued from the new PC + 1, so the word at the new PC never ran, with no status. | Red team 5 (`test_redteam_05_pc_write_races_start`, which first checks that START and the write land in the same cycle); replay `h3_pc_start_race.json`. | First settled in the spec as a default (0.12.2, D-097 2, BUGS 136), then reversed by Ahan: **fixed in the RTL** (D-100 1, BUGS 154). Both cores (`keyer_core.v`, `keyer_s0_core.v`) fetch at the PC as it stands after a host PC write applied in that cycle (one 2:1 mux per address bit), so all three tiles behave alike; SEMANTICS 0.14 sections 9 and 10.3 state the original rule again, 17 gains constraint 8 and 19 says the 256-word tile is keyer-s0's with this one fix, its equivalence to the tag under one stated assumption. Checks on branch `h3-rtl`: `test/test_h3.py` (the race on tile 0, both PC bytes, and on a 256-word tile, with the write one cycle earlier and later; fails on the unfixed RTL), core property F1 (`run_core_pdr.sh`), `formal/legacy_s0/fix.sh` and lineage assumption A10, each failing without the fix or the assumption. The evidence runs (`gds`, `check`, mutation on the changed modules, `pdn_check`, gate level) are pending; it is the last RTL change before the freeze. | The chip ran an instruction the host did not ask for and skipped the one it did, silently: a user of the documented chip would call that wrong. |
| S1 | spec | Which byte a host read of an empty outbox returns: section 8 said "the stale head", unspecified only before the first push; the RTL returns the FIFO slot at the read pointer, the model the last byte popped. | QA, setting up the farm's masks; replay `q004_stale_head.json`. | Spec: SEMANTICS 0.12.1, sections 8 and 10.4: an unspecified byte, always (D-096, BUGS 133); the farm masks it. | The spec was ambiguous; no firmware or host tool reads past LEVELS, and defining the byte would tie the spec to one FIFO implementation. |
| S2 | spec | 16.4 promised the frozen design's pads while the host never addresses 0x70 to 0x73, but PASS (0x74) and LOOP (0x75) change the pads without that; section 1 still gave `IMEM[a]` for a in 0..255. | Red team 1 (`test_redteam_01`: after one PASS write `uio_oe`/`uio_out` are 01/01 where the frozen tile drives 00/00). | Spec: SEMANTICS 0.12.1, 16.4 names 0x70 to 0x75 and points at 18.4's exact condition; section 1 says 0..511 (D-096, BUGS 134). | The spec contradicted itself (16.4 against 18); the chip does what 18 says. |
| S3 | spec | 16.1 contradicted itself on pin 10: a tile that is not selected reads CS_n as 1 (first bullet, and the RTL), not the pad (second bullet). | Red team 3 (`test_redteam_03_unselected_tile_reads_cs_pad`). | Spec: SEMANTICS 0.12.2, 16.1's second bullet excepts pin 10; a tile that needs the pad can PASS it to a `uo` pin and LOOP it back (D-097, BUGS 137). | A contradiction; the chip follows the first bullet. |
| S4 | spec | An IMEM_DATA word is read from memory once, at e + 4 of the command byte or of the previous word's high byte, and both its bytes come from that read; 10.2 said each byte is sampled separately. | Red team 4 (`test_redteam_04_imem_read_samples_early`: a capture writing the word inside its read window). | Spec: SEMANTICS 0.12.2, 10.4 (D-097, BUGS 138); the model follows. | 10.2's per-byte rule was written for the other registers; the chip never returns a torn word, which is the better behaviour, and only a host reading a word the capture engine writes at that moment can tell. |
| S5 | spec | A one-byte CAP_CFG write is ignored: the register is written when byte 1 completes, which the spec did not say. | Red team 4 (`test_redteam_04_cap_cfg_one_byte`). | Spec: SEMANTICS 0.12.2, 10.3 (D-097, BUGS 139); the 512-word model then had to stop writing byte by byte (BUGS 145). | The spec was silent; the host driver always sends both bytes. |
| S6 | spec | Bit 3 of the CAP_CFG and REP_CFG group bytes is not stored and reads 0, where 10.4 and 14 said "as written". | Red team 7 (`test_redteam_07_cfg_readback_bit3`). | Spec: SEMANTICS 0.12.3, 10.4 (D-098, BUGS 146). | The bit has no meaning; only a tool that checks its writes by reading back and sets that bit would see it. |
| S7 | spec | Section 9 said a thread started by `START` runs "the very next cycle"; 2.1 says two cycles later when an engine used that cycle's fetch, and the RTL follows 2.1 (16.2's synchronised start had the same gap). | Red team 9 (`test_redteam_09_start_next_cycle`). | Spec: SEMANTICS 0.12.3, sections 9 and 16.2 point at 2.1 (D-098, BUGS 147). | A contradiction; 2.1 already stated the rule. |
| S8 | spec | 14.2 said ARM clears `cap_done`; 14.4 said an ARM with `cap_len = 0` is "done at once", which the RTL does, so after a finished capture such an ARM leaves `cap_done` and its IRQ at 1. | Red team 9 (`test_redteam_09_arm_len0_clears_done`). | Spec: SEMANTICS 0.12.3, 14.2 and 14.4: ARM with length 0 gives `cap_armed` 0, `cap_done` 1 (D-098, BUGS 148). | A contradiction; the RTL follows one of the two sentences. |
| S9 | spec | 10.3 said "further bytes ignored" for some registers only and was silent for PINMODE, IRQEN, FIFOCLR, CR_CTRL, CAP_CFG, CAP_BUF, REP_CFG and REP_BUF. | QA's coverage (two lines of `keyer_s0_host.v` never reached); the farm now sends extra bytes on 4% of writes. | Spec: SEMANTICS 0.12.4, one sentence under 10.3's table (D-100 2, BUGS 153). | The spec was silent; both hosts and the model ignore the bytes. |

QA's check of the spec answers of D-096 to D-099 (`qa` with `qafix`
merged, 2026-12-22): each red-team test rewritten to the new text passes on
the RTL (16 of 16), and the H1 replay shows no divergence against the new
model; red team 2's test still failed, which is H2a. For H3, QA's test
and replay go back to the original rule: they are to fail on the unfixed
RTL and pass on the fix (D-100 1). While following these answers the golden model's own
subagent found three faults in the model (BUGS 145, 149, 150) and one more
place where the spec was loose (Q51, D-099: the IMEM_DATA write condition
is tested in the cycle the high byte completes). QA's two findings in the
static timing check (T1, a computed jump followed only to its loaded
labels; T2, a label fallen into not analysed as an entry) are open for the
tool's owner; with either fixed no shipped program's verdict changes.

**Wording notes** (Ahan, 2026-12-22: not bugs; the chip and the model
agree, the text is loose; no failing test is possible). From red team 6
(the serializer) and red team 9 (SEMANTICS and isa.md read end to end).
None is applied to SEMANTICS 0.14 or isa.md yet (outside this docs pass);
where the datasheet or this file said the same thing, the last column says
so.

| # | Note | Here |
|---|---|---|
| 1 | 15.2 says a committing `SERCFG` overrides every engine update of 15.3 to 15.6 and does not name 15.8's MISO capture, so "an instruction and the engine never write different values to one register in one cycle" is false when `SERCFG` meets `rx_pipe`; the RTL lets `SERCFG` win (QA's sweep: 1,080 runs, model and RTL agree). | |
| 2 | 15.8: "the last bit's capture with cpha = 1 falls at rule 4's tick" holds for the pad sample only; the capture lands two cycles later, when the transmitter is idle. | |
| 3 | A replay-fed SPI frame: `SERWT` right after `CAPC` START completes before the frame is out; the recipe needs RDS bit 8 clear first, which 15.8 does not say. | |
| 4 | Section 4 cites "sections 7.4 and 8.3"; there is no 8.3. | |
| 5 | isa.md 1: "Every blocking instruction has a timeout form", but `WAITD`, `DELAY`, `SERI` and `SERIC` have none. | info.md and SUBMISSION.md now say "every pin, FIFO and serializer wait" and that `WAITD` and `DELAY` end by themselves. |
| 6 | isa.md's list of blocking instructions omits the serializer waits. | info.md lists the serializer's timeout forms. |
| 7 | isa.md's pin table says pins 16-23 read the "driven value"; SEMANTICS 5.2 says 16 and 17 read 0 (the RTL reads 0). | info.md's pin table says firmware reads 0 on `uo[0]`, `uo[1]`. |
| 8 | 16.1 "`ui[3..7]` reach every tile unchanged" and 16.3's input property predate LOOP (18.3 and 18.4 supersede them). | info.md's pin table names LOOP on `ui[3..7]`. |
| 9 | 7.6 calls a soft reset a stop, where 3.2 leaves `running` unchanged. | |
| 10 | isa.md 5a gives the pair `uio[2k]`, `uio[2k+1]` for Manchester receive; 15.9 a says pin 11 + k (tile 0). | info.md says tile 0 receives on `ui[3 + k]`. |

## What no layer covers yet

- Real devices, mostly: no fabricated chip exists. The three-tile chip ran
  as an FPGA build on a Tang Primer 25K at 50 MHz from 2026-12-24 to
  2026-12-27 (BENCH section 8, `docs/bench_1225.md`). Its real peers were
  an OLED, an LED stick, a buzzer and a Mac (USB, through a hub); the
  sweeps of 60 protocols sent and 21 rows received had a logic analyser at
  the other end, which records or plays a fixed pattern and does not react.
  A 60 MHz build sent five frames into a dock's Ethernet port, which
  received all five (BENCH 8.16); its link pulses, measured without a port,
  come 16.0002 ms apart by the analyser's clock (BENCH 8.17; the board's
  own clocks were not counted). The Alhambra II build
  (`fpga/alhambra2/`) is a synthesis and post-synthesis-simulation result
  only. Beyond those runs, the protocol claims rest on the protocol models
  of layer 3.
- The host interface and the top level have no formal properties; they
  rely on layers 4, 7 and 8.
- The lockstep comparison trusts the mirroring of host effects; a fault in
  the harness that mirrored a wrong effect into the model consistently
  would hide the corresponding RTL fault.
- The H3 fix (D-100) is in the frozen chip; its layout run is `gds`
  51012864700 (`gds`, precheck, `gl_test` green; Magic 51153295665 and
  `pdn_check` 51153302734 as the merge rule asks; `docs/AREA.md`).
- Static timing is the flow's, at three process corners; since D-071
  setup at all three corners at 60 MHz, and no max slew or max cap
  violation, are part of the merge rule, but no on-chip clock or pad
  timing has been measured (no silicon).
- USB and 10BASE-T are checked against protocol models and, on the FPGA,
  against one real peer each: a Mac took the USB keyboard through a hub
  (BENCH 8.12: a fail on the harness's limit, then a pass), and a dock's Ethernet port took five transmitted frames
  through two resistors (BENCH 8.16). 10BASE-T receive has met no real
  link partner. The electrical layer (levels, edge rates, the transformer)
  is outside the simulation and was not measured at the port.
  USB low speed is also read by sigrok's decoders (layer 10); 10BASE-T has
  no third-party decoder in sigrok (FACTS M43).
