### 3b. Clock recovery in the serializer's receivers

**Finding.** Both receivers already recover the clock: each re-times on line edges (`docs/SEMANTICS.md` 15.6), so a clock offset never accumulates over a frame. Offset is not a gap in either mode, and low-speed USB has no gap at all. The one open point is 10BASE-T edge jitter, and it is set by 3 samples per half-bit, not by missing clock recovery. The candidate sized below (a filtered phase, 6 register bits) helps only against random jitter, does nothing for worst-case bounded jitter and cuts the offset range from 20 % to 1 %. **I would not spend area on it.**

#### Verdict table (frozen RTL, tag `keyer-s5`)

| Mode | Offset tolerated today | Offset required | Jitter tolerated today | Jitter required | Margin | Verdict |
|---|---|---|---|---|---|---|
| 10BASE-T receive, tile 0 (`keyer_ser`, T = 3), 64 and 1518 bytes | +200,000 / -250,000 ppm, any frame length | 100 ppm transmitter (FACTS E1, unverified) + about 100 ppm for the chip's clock (demo board +92 ppm on one board, FACTS C15) | 16.5 ns between two consecutive edges (17.0 fails), whatever the cause: +-8.0 ns on each edge about an ideal clock (8.5 fails), or 16.5 ns of duty-cycle distortion; Gaussian sigma 2.0 ns | no FACTS row for the receiver. **Unverified (from memory, no FACTS row):** +-13.5 ns at the receiver input (IEEE 802.3 14.3.1.3.1). FACTS E11 (unverified): a transmitter may show +-11 ns after the cable model, measured from a trigger edge | offset: 1,000 times. Jitter: **+3 ns if the 13.5 ns is edge to edge, -5.5 ns if it is each edge about an ideal clock** | offset pass; jitter **open** until the 802.3 receiver clause is fetched, marginal either way |
| USB low speed receive, tiles 0, 1, 2 (`keyer_ser`, `keyer_s0_ser`, T = 40), 8-byte data packet with worst-case stuffing | +68,000 / -69,000 ppm (tokens the same; a handshake +98,000 / -95,000) | 15,000 ppm (FACTS U1; a host is tighter) + about 100 ppm for the chip | to the next transition: +-220 ns with the transmitter 15,200 ppm fast (240 fails), +-260 ns with it 15,200 ppm slow (280 fails), +-300 ns at zero offset | **unverified (from memory, no FACTS row; USB 2.0 Table 7-10):** device receiving +-75 ns next, +-45 ns paired; host receiving +-152 ns next, +-200 ns paired. FACTS has the source side only: a device sends within +-95 / +-150 ns (KT51.9), a host port within +-25 ns (U24) | offset 4.5 times; jitter 2.9 times as a device, 1.4 times as a host | **pass** |

The receiver acts on each interval from one edge to the next, so "paired" jitter matters only through the consecutive intervals it produces (measured: the `--pair` rows equal the `--alt` rows).

#### How each receiver samples today

- **Manchester (15.6 mode 2, 15.9 b).** Every mid-bit edge re-times the receiver. After a mid-bit edge first seen in cycle c, edges in c + 1 to c + 4 are ignored (the bit-boundary edge, nominal c + 3), the next edge in c + 5 to c + 10 is the next mid-bit edge (nominal c + 6), and no edge by c + 10 ends the frame. Two edges d ns apart are seen floor(d / 16.67) or one more cycles apart, depending on phase. So a boundary edge is safe up to 66.67 ns after its mid-bit edge (nominal 50) and a mid-bit edge from 83.33 ns (nominal 100): **+-16.67 ns on the interval between two edges**, and anything from 16.67 to 33.3 ns is phase luck. Lock is per bit: bit time down to 83.33 ns (+20 %) or half-bit up to 66.67 ns (-25 %), for any frame length.
- **NRZI (15.6 mode 1).** Every edge of P (D+) re-times: the line is sampled 21 cycles after the cycle the edge is seen in, then every 40. Bit stuffing bounds the gap between transitions at 7 bit times, so the seventh sample (261 cycles after the edge) must come before the next edge is seen and the next edge must be seen by cycle 301: an interval of nominally 280 cycles may be 262 to 301, which is +6.87 % / -6.98 % of rate, or -300 / +350 ns at zero offset. SE0 at a sample point ends the packet. The NRZI receiver of tiles 1 and 2 is the same logic (`same_as_frozen.sh`: identical logs).

#### Step 1: measurement

Method: `tb/rxsim.cpp` builds the line in real time (a transmitter with its own bit clock, a random start phase per frame, displaced edges), samples it once per chip cycle and drives the pads of `tb/rx_dut.v`, which is the frozen `keyer_pins` (the real two-flop synchroniser) in front of the frozen `keyer_ser` and nothing else. A frame passes if the bytes a `SERRX` loop would read equal the bytes sent, there is one frame end, the CRC verdict is good and no error flag is set. Icarus replaying the same pad levels writes the same log (`crosscheck.sh`: 17 cases, 0 differ). The boundary is the last grid value with no failed frame and the first with one. Fixed seed 20261223.

```sh
export OUT=/tmp/keyer_p3b
CR_VARIANTS="k1:1:1 k8:8:1 k16:16:1" review/p3/b_clock_recovery/build.sh $OUT
review/p3/b_clock_recovery/crosscheck.sh $OUT          # Verilator harness = Icarus
python3 review/p3/b_clock_recovery/sweep.py --out $OUT --variant frozen eth_offset usb_offset eth_jitter usb_jitter
# tables: review/p3/b_clock_recovery/results/frozen_*.tsv
```

| Frozen receiver | Frames per point | Last pass | First fail |
|---|---|---|---|
| 10BASE-T offset, 64 B and 1518 B (5,000 ppm grid) | 2000, 100 | +200,000 / -250,000 ppm | +205,000 / -255,000 (every frame) |
| 10BASE-T, each edge +A or -A at random (`--bin`), at 0 and +-200 ppm | 1000 (64 B), 60 (1518 B) | 8.0 ns | 8.5 ns |
| 10BASE-T, duty-cycle distortion (`--dcd`, either sign) | same | 16.5 ns | 17.0 ns |
| 10BASE-T, uniform in +-A (`--uni`) | same | 8.0 to 8.5 ns | 8.5 to 9.0 ns |
| 10BASE-T, Gaussian sigma (`--gauss`) | same | 2.0 to 3.0 ns | 2.5 to 3.5 ns |
| USB data, 8 bytes of 0xFF, offset (1,000 ppm grid) | 2000 | +68,000 / -69,000 ppm | +69,000 / -70,000 |
| USB token; handshake | 2000 | +68,000 / -69,000; +98,000 / -95,000 | |
| USB data of 0xFF, edges alternately +A, -A (`--alt`: 2A to the next transition) at 0 / +15,200 / -15,200 ppm | 1000 | A = 150 / 110 / 130 ns | 160 / 120 / 140 ns |
| USB, uniform in +-A at 0 / +15,200 / -15,200 ppm | 1000 | 150 / 110 / 140 ns | 160 / 120 / 150 ns |

Every boundary is where the analysis above puts it (8.33 ns, 16.67 ns, 6.87 %, 6.98 %, 300 ns).

What the project's own tests cover: `tools/test_fw_eth_10bt_echo.py` and `test/test_s3b.py` move edges late by 0 or 1 whole cycles on the chip's grid (and show that 2 cycles fail); no test has a real-valued phase or a ppm offset on 10BASE-T. The USB host model runs at exactly 1.5 Mbit/s against the firmware at 50 MHz (33 cycles a bit: a 1 % offset, edges rounded to cycles). `git grep -il 'ppm\|jitter\|drift' origin/fw -- test tools` (and the same on `origin/qa`) finds nothing else on the receive side. The docs claim no tolerance: D-092 states the window "in cycles, not a compliance claim", which the measurement confirms.

Two things follow that the docs do not say. 10BASE-T receive needs no accurate oscillator (`docs/info.md` asks for one for the Ethernet firmware; that is a transmit requirement). And D-092's rejected alternative, sampling on both clock edges, would not have raised the guaranteed figure: the threshold of 75 ns falls on the half-cycle grid, so the dead zone becomes 8.3 ns wide but sits beside it (66.7 to 75, or 75 to 83.3 ns).

Side measurement, same harness: the NRZI receiver at T = 5 (12 Mbit/s at 60 MHz, D+ and D- swapped at the pins) takes +25,000 ppm (30,000 fails), -60,000 ppm with no failure (not swept further), and 12 ns to the next transition at +2,500 ppm (16 ns fails). Full-speed receivers must take +-18.5 ns (**unverified, from memory**). So full speed is a few ns short, again from samples per bit and not from clock recovery.

```sh
$OUT/rxsim_frozen --mode usb --T 5 --kind data --len 8 --ones --frames 2000 --seed 20261223 --ppm 2500 --alt 6   # fail=0; --alt 8: fail=553
```

#### Step 2: the candidate, a filtered phase for the Manchester receiver

**Spec note.** Tile 0, mode 2 only. Today the window for the next mid-bit edge is placed from the last mid-bit edge, so one displaced edge moves the window for the next. The candidate places it from a filtered phase:

- The open window (`rx_w` = 1) is split by one new flop `rx_l` into the cycles before the expected cycle, the expected cycle, and the cycles after it. The window opens, and the frame ends, in the same cycles as today.
- A mid-bit edge before the expected cycle is *early*, after it *late*. Two new registers count them: `rx_fd` (side) and `rx_fm` (count, 4 bits). An early or late edge on the counted side adds 1; an edge on time or on the other side takes 1 off.
- Until the count reaches FK = 16, the reload after an early edge is one cycle longer and after a late edge one cycle shorter, so at T = 3 the next expected cycle stays where it was. At 16 the edge is followed as today and the count clears. An edge from the idle line re-times as today.
- Software sees nothing new: no instruction, configuration bit or status bit; bytes, frame end, CRC verdicts and capture group 7 as before. With every edge on its nominal cycle the receiver is cycle-for-cycle the frozen one. `rx_end` can move by one cycle on a jittered line.
- Unchanged: mode 1 (USB), mode 3, the transmitter, tiles 1 and 2 (`keyer_s0_ser`), the ISA, all firmware. Lineage needs no new constraint: SEMANTICS 17 constraint 6 already excludes mode 2 with `rxen`.

**RTL sketch.** `rtl/keyer_ser_cr.v`, derived from the frozen file by `rtl/make_sketch.py` (11 replacements, `rtl/keyer_ser_cr.diff`, 56 changed lines), Verilog-2005, `verilator --lint-only -Wall` clean. With FK = 1 it is the frozen receiver, and with the default FK the NRZI receiver is untouched: 720 comparisons of byte and status logs, 0 differ (Manchester at T = 1, 2, 3, 8; USB data and tokens; simulation evidence, not a proof).

```sh
python3 review/p3/b_clock_recovery/rtl/make_sketch.py
verilator --lint-only -Wall review/p3/b_clock_recovery/rtl/keyer_ser_cr.v
review/p3/b_clock_recovery/same_as_frozen.sh $OUT
python3 review/p3/b_clock_recovery/sweep.py --out $OUT --variant cr_k16 eth_offset eth_jitter
review/p3/b_clock_recovery/rates.sh $OUT > review/p3/b_clock_recovery/results/rates_eth_200ppm.tsv
```

`cr_k16` is the sketch with its default parameters (FK = 16, FW = 1). Its two tables were re-run at their boundary points with the final sketch: 102 points, 0 differ.

| 10BASE-T, last value with no failed frame | Frozen | Sketch (FK = 16) |
|---|---|---|
| Offset | +200,000 / -250,000 ppm | **+-10,000 ppm** (15,000 fails: the phase moves one cycle per 16 edges) |
| Each edge +A or -A, at +-200 ppm | 8.0 ns | 8.0 ns |
| Duty-cycle distortion, at +-200 ppm | 16.5 ns | 16.0 ns |
| Uniform in +-A, 1518 B, at +-200 ppm | 8.0 ns | 12.5 ns |
| Uniform in +-A, 64 B | 8.0 to 8.5 ns | 9.0 ns, then 1 frame in 1000 up to 11 ns |
| Gaussian sigma, at +-200 ppm | 2.0 to 2.5 ns | 3.5 ns |

| Failed frames at +200 ppm (64 B of 2000; 1518 B of 100) | Frozen | Sketch FK = 16 | Sketch FK = 8 |
|---|---|---|---|
| uniform +-10 ns | 882; 100 | 1; 0 | 1; 0 |
| uniform +-12 ns | 1787; 100 | 8; 0 | 16; 19 |
| uniform +-14 ns | 1999; 100 | 136; 65 | 241; 90 |
| Gaussian sigma 4 ns | 235; 94 | 5; 4 | 2; 1 |
| each edge +-9 ns | 1397; 100 | 785; 100 | 1085; 100 |
| duty-cycle distortion 18 ns | 1396; 100 | 1029; 100 | 1169; 100 |

Why it stops there: with edges in two groups more than one cycle apart (two-point jitter, duty-cycle distortion), a drifting phase passes through positions where two window placements are both valid, and which one survives the next cycle of drift depends on the drift's sign. A first-order filter cannot know that sign. Closing it needs a frequency term or a deferred decision on an edge in the doubtful cycle, both larger than this sketch.

**Area** (each module alone, the recipe of `synth/run_sram.ys`):

| Module | Cells | Flops | Area um^2 | Longest path typ / slow |
|---|---|---|---|---|
| `keyer_ser` (frozen) | 1197 | 134 | 16,705.48 | 3.838 / 6.002 ns |
| `keyer_s0_ser` (frozen, not changed by the candidate) | 1063 | 129 | 15,162.26 | 3.719 / 5.767 ns |
| sketch, FK = 16 | 1299 | 141 | 18,040.96 | 4.134 / 6.415 ns |
| sketch, FK = 8 | 1305 | 141 | 18,042.81 | 3.173 / 4.996 ns |
| sketch, FK = 1 (filter off) | 1303 | 141 | 18,028.41 | 4.273 / 6.645 ns |

**+102 cells, +7 flops, +1,335 um^2** (8.0 % of the serializer; 0.16 % of the layout's 815,458 um^2 of standard cells, about +0.12 points of utilisation before repair buffers). Nearly all of it is there with the filter off: it is the reload adder taking a variable third operand, which a tuned version would replace with a hold or skip of the counter. The sketch declares 6 register bits; the mapped netlist has 7 more flops and I did not trace the seventh.

```sh
LIB=.../sg13cmos5l_stdcell_typ_1p20V_25C.lib review/p3/b_clock_recovery/run_area.sh $OUT   # results/run_area.out
```

**Timing estimate (pre-layout: ABC `stime`, logic only, no wires).** The longest path of the frozen serializer already starts at `rx_cnt`; in the sketch it still does. Four filter settings give 3.17 to 4.27 ns typical against 3.84 ns frozen, which is the spread of ABC's mapping, not a trend: at worst +0.44 ns typical, +0.64 ns slow. At 6.6 ns slow against a 16.667 ns period the serializer is not near the chip's worst path (slow-corner setup slack +2.079 ns in run 51012864700).

**Cost to verify**, judged from stage 3b (specified 2026-12-18, in lockstep the same day, red runs fixed 12-21, merged 12-22):

- Spec: 15.6 mode 2 rewritten, three registers added to 15.1, 15.2, 15.4 and the lockstep name list of section 13, 15.9 b, a DECISIONS entry, and a fetched FACTS row for the 802.3 receiver jitter figure. That row is the blocker: the standard could not be fetched before.
- Golden model (`tools/keyersim.py`) by the model subagent from the spec alone; RTL about 35 lines in `keyer_ser.v`.
- Lockstep: `test/test_s3b.py` and `test/test_ser.py` rerun; the existing stimulus (edges 0 or 1 cycle late) reaches early, late and hold but not a phase move after 16 edges, so a drifting stimulus is new work. This section's harness can supply it.
- Formal: all 12 tasks of `formal/run_ser.sh` rerun. `rt_manch` drives on-grid edges, so it would pass and say nothing about the filter; a new property file for the window and the counter is needed. Lineage proofs rerun unchanged.
- Mutation on `keyer_ser.v`: 625 mutants; 3b's campaign over three modules (1,159 mutants) ran 16 shards with two at the 300-minute limit. About 40 runner-hours, and the filter will leave survivors until a test moves the phase.
- One evidence `gds` (2 h 20 min to 4 h), magic, pdn_check, gl_test; `tools/test_fw_eth_10bt_echo.py` rerun.

**About 2 to 3 session-days and 45 to 50 runner-hours**, roughly half of stage 3b.

#### Recommendation

Do not add it. USB needs nothing. For 10BASE-T the candidate buys random-jitter margin only (frame loss at uniform +-10 ns from 44 % to 0.05 %), leaves the worst-case figure at 16 ns between edges, and gives up the 20 % offset range for 1 %. The useful step costs no area: fetch IEEE 802.3 14.3.1.3 and enter the receiver jitter figure in FACTS. If it is +-13.5 ns edge to edge, the frozen receiver meets it with 3 ns left for the external comparator's rise and fall mismatch, and `docs/info.md` should say so. If it is per edge about an ideal clock, 10BASE-T receive should be described as working with short cables and clean transmitters, and no change this size fixes that at 60 MHz.

#### Not measured, not verified

- The standards' receiver figures (10BASE-T +-13.5 ns, USB Table 7-10 receiver rows, full speed +-18.5 ns) are from memory; FACTS has no row for them.
- The line model is a clean digital level at the pin: no analogue comparator, no metastability, no D+ / D- skew, no noise pulses.
- The repo's cocotb, lockstep and formal suites were not run on the sketch; only this section's harness was.
- Area and timing are for the serializer alone, pre-layout. No layout run.
- The 1518-byte rows use 60 or 100 frames a point, so they bound the failure rate at a few percent, not at zero.
