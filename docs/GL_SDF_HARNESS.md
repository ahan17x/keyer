# The SDF harness (docs/GL_SDF.md section 4)

The harness that runs the pre-registered subset of `docs/GL_SDF.md`: each
drawn judge's case through the pads of gds run 51012864700's netlist, with
one corner's SDF delays annotated, at a 16.667 ns clock. Built and checked
on 2026-12-23 before any drawn case ran. Everything on this page about
Icarus is what it did here, with the command; nothing is from its
documentation.

## 1. What it does

```sh
cd test
GATES=yes make SDF=nom_typ_1p20V_25C SDF_DIR=<gds run>/runs/wokwi/final/sdf \
    COCOTB_TEST_MODULES=test_catalogue_pads KEYER_CATALOGUE=<judge>
```

`SDF=<corner>` (`nom_fast_1p32V_m40C`, `nom_typ_1p20V_25C`,
`nom_slow_1p08V_125C`) in a `GATES=yes` build (`test/Makefile`):

- compiles the netlist with `-gspecify -ginterconnect -DSDF` into its own
  build directory, `sim_build/gl_sdf_<corner>`;
- copies `SDF_DIR/<corner>/tt_um_ahan17x_keyer__<corner>.sdf` into that
  directory without the SRAM entries (`tools/gl_sdf.py filter`, section 4);
- `test/tb.v` (`ifdef SDF`) calls `$sdf_annotate` on that copy for the
  instance `user_project` in an `initial` block, at time zero;
- sets `KEYER_CLK_PS` to 16667 unless given; `test/test_catalogue_pads.py`
  reads it (when unset there, the clock stays 20 ns, as before).

`SDF_SRAM=1` with `SDF` (build directory `sim_build/gl_sdf_<corner>_sram`)
also adds the SRAM's clock-to-output delay, which the plain SDF build
leaves out: `tools/gl_sdf.py sram-model` writes a copy of the SRAM core
model whose `A_DOUT` follows the read register by the largest `IOPATH
A_CLK A_DOUT` of that macro in the same corner's SDF (one value per macro
size), and the build compiles that copy in place of the vendored one. It
is used only for the SRAM-delay check (section 3); the drawn cases do not
use it.

Without `SDF` nothing changes: `tb.v` is identical after the preprocessor
for the plain RTL and gate-level builds (`iverilog -E`, whitespace and
comments aside), `make -n` prints the same commands as at 0cfc668, and the
plain RTL pads mode prints the same lines for ir_rc5 and both controls
(cycles compared, t0, the controls' cycles and messages) as 0cfc668's.

The workflow is `.github/workflows/gl_sdf.yaml`: the draw, the two checks
at the three corners, the 36 cases, the count (section 6).
`tools/test_gl_sdf.py` keeps the workflow, the testbench, this page and
`tools/gl_sdf.py` consistent.

## 2. Where it drives and samples

The netlist's SDC (gds run 51012864700, `runs/wokwi/final/sdc/tt_um_ahan17x_keyer.sdc`
in `GDS_logs`) constrains every input with `set_input_delay 3.3334` and
every output with `set_output_delay 3.3334`, both from the rising edge of
`clk` at the port, period 16.667 ns, uncertainty 0.25 ns. The harness
puts its two points where that SDC's timing holds:

| | Plain runs (RTL, gate level) | SDF build |
|---|---|---|
| The test writes `ui_in`, `uio_ext`, `rst_n`, `ena` | at the rising edge that starts cycle k | the same |
| The design gets them | at once (zero delay) | **3.334 ns after that edge** (`tb.v`: `always @(posedge clk) #3.334`), the SDC's input delay rounded up to the testbench's 1 ps |
| The design samples them | at the next rising edge | the same edge |
| The pads of cycle k are compared | in the ReadOnly phase of the edge that starts cycle k, after the zero-delay update | **at the rising edge that ends cycle k**: `tb.v` copies `uo_out`, `uio_out`, `uio_oe` into `sdf_uo`, `sdf_uio_out`, `sdf_uio_oe` at that edge, before any delayed change, and the test compares the copies in that edge's ReadOnly phase |
| The host's MISO sample (`SpiMaster`) | right after the rising edge | the same point: with delays it reads the pad before the edge, the value of the cycle just ended |

Inputs: an input changes 3.334 ns after an edge, the point the SDC's input
paths are timed from; the run's STA (section 1 of GL_SDF.md: setup slack
+2.079 ns or more, hold slack +0.053 ns or more at 16.667 ns) covers both
the setup window of the next edge and the hold window of the edge before.
`tb.v` stops the run (`SDF-INPUT`, `$fatal`) if the test changes an input
anywhere but at a rising edge before its 3.334 ns point.

Outputs: the pads are sampled one full period after the edge that
launched them, later than the SDC's required time (16.667 - 3.333 ns), so
the condition is that every clock-to-pad delay is under the period and
above zero (a change at the edge itself would race the copy). The delays
check (section 3) measures both on every pad that changes.

The inputs reach the model exactly as before: `PadLockstep` reads them in
the ReadOnly phase of the edge that starts the cycle, after every writer,
and steps the model; the comparison of that cycle's pads waits one edge
(`_run_sdf`, `finish()` for the last cycle). The negative controls of the
plain run (`tamper`, `force_ui`) apply to the same cycles.

## 3. The two checks, at each corner

`test/test_gl_sdf.py` runs the control judge's case (ir_rc5, the shortest:
14,622 cycles compared, its sigrok check and the readback) at the corner.

**Delays present** (`test_sdf_delays`, then `tools/gl_sdf.py delays` over
the three reports). `tb.v` times every 0/1 change of each of the 24 pad
bits from the last rising edge, from the first edge with the netlist's
`rst_n` high. ir_rc5 changes two pads, uo0 (MISO) and uo5. The named pad
is uo0.

Measured 2026-12-23 on this Mac (`GATES=yes make SDF=<corner>
COCOTB_TEST_MODULES=test_gl_sdf COCOTB_TEST_FILTER=test_sdf_delays`, the
PDK cell models at the run's PDK commit e73adb40):

| Corner | Case | uo0 (MISO), 7 changes | uo5, 21 changes | Result |
|---|---|---|---|---|
| fast, 1.32 V, -40 C | passed, 14,622 cycles compared | 1036 to 1116 ps | 1747 to 1847 ps | > 0 and < 16,667 ps |
| typical, 1.20 V, 25 C | passed, 14,622 cycles compared | 1490 to 1610 ps | 2573 to 2733 ps | > 0 and < 16,667 ps |
| slow, 1.08 V, 125 C | passed, 14,622 cycles compared | 2280 to 2470 ps | 4042 to 4253 ps | > 0 and < 16,667 ps |

`tools/gl_sdf.py delays` over the three reports: uo0's fewest ps fast 1036
< typical 1490 < slow 2280, its most 1116 < 1610 < 2470: **delays
present: pass**. The latest pad change after an edge, 4.253 ns at the slow
corner, is 12.4 ns before the edge that samples it.

**Negative control** (`test_sdf_control_short_clock`, then
`tools/gl_sdf.py control`): the same case at the slow corner with a 10 ns
clock must fail the comparison.

**Result: the control did not fail.** At the slow corner with
`KEYER_CLK_PS=10000` the case passed: 14,622 cycles compared at the pads,
the sigrok check and the readback as at 16.667 ns
(`test_sdf_control_short_clock` reported "control: the case passed at
10000 ps on the slow corner"; `tools/gl_sdf.py control`: FAIL). The
annotation was whole (4952 `TIMINGCHECK not supported` messages, one per
flop, as in the other runs).

Why, from the run's own STA report
(`58-openroad-stapostpnr/nom_slow_1p08V_125C/max.rpt` in `GDS_logs`): all
1000 setup paths it lists at the slow corner start at an SRAM (458 at
`tile0.u_tile.u_imem.u_sram`, 301 at tile 2's, 241 at tile 1's; corrected
from "all at tile 0's", first written here and in FB-036), with slack
2.079 to 4.336 ns; the worst has its data arrival at 15.404 ns. The SDF gives that SRAM a clock-to-data
delay of 6.3 ns at the slow corner (`IOPATH A_CLK A_DOUT[0]`, 6.320 /
6.204), and the simulated SRAM has none (section 4). In the simulation
those paths are about 6.3 ns shorter, near 9.1 ns, under 10 ns. Every
other path at the slow corner has more than 4.336 ns of slack and is not
in the report. GL_SDF.md section 4 takes the slow corner's critical path
as 14.588 ns; with the SRAM's delay not simulated, the simulated critical
path is shorter, and 10 ns is not below it in this harness.

The pre-registered control cannot fail as registered. GL_SDF.md sections
1 to 7 are frozen; Ahan decided (F-020, recorded in GL_SDF.md section 8):

- **Replacement control: 7.5 ns, measured.** `test_sdf_sweep` ran ir_rc5
  at the slow corner at 9.5, 9.0, 8.5, 8.0, 7.5 and 7.0 ns in one
  simulator process (annotated once, each period from reset): passed down
  to 8.0 ns, failed at 7.5 and 7.0 ns (both at cycle 5483, uo5).
  `CONTROL_CLK_PS` is 7500; `tools/gl_sdf.py control` requires that period
  and a failed comparison.
- **SRAM-delay check: the 10 ns control rerun with the SRAM's delay.** In
  the `SDF_SRAM=1` build (section 1; 6.387 ns for the 512 x 16 and 5.123
  ns for the 256 x 16 at the slow corner), ir_rc5 passed at 16.667 ns
  (14,622 cycles) and failed at 10 ns (cycle 4849, uo5). `tools/gl_sdf.py
  sram-check` requires both outcomes.

`checks_count` runs both; the workflow runs no drawn case until they and
the delays check pass. The drawn cases run without the SRAM's delay: the
timing simulation does not include it, and static timing analysis covers
it (GL_SDF.md section 8).

## 4. What Icarus 13 does with this SDF (observed)

Icarus Verilog 13.0 (stable) (v13_0), Homebrew, on this Mac; the
workflow installs Tiny Tapeout's 13.0 build.

- **Both `-gspecify` and `-ginterconnect` are needed.** On the full
  netlist with a two-entry file (one `INTERCONNECT clk delaybuf_0_clk.A`,
  0.101 / 0.081 ns, and the `IOPATH A X` of `delaybuf_0_clk`, 0.127 /
  0.122 ns), timing `delaybuf_0_clk`'s A and X after a clock edge at 10 ns:
  - both flags: A at 10.101, X at 10.231 (rise); A at 20.081, X at 20.201
    (fall): both entries applied;
  - `-gspecify` only: `Error: Could not find net. Did you run iverilog with
    '-ginterconnect'?` and `Could not find intermodpath!`; A at 10.000, X at
    10.130: the cell delay only;
  - `-ginterconnect` only: `Unable to match ModPath A -> X`; A and X at
    10.101: the interconnect only;
  - neither: no message at all, and A and X at 10.000: `$sdf_annotate`
    applies nothing and says nothing.
- **Cell delays are rounded to 10 ps**: the cell library's modules are
  `timescale 1ns/10ps` (0.127 became 0.13, 0.122 became 0.12);
  interconnect delays keep 1 ps.
- **The SRAM entries stop the simulator.** On the unfiltered typical file
  with both flags, vvp printed `Submodule tile0 in port path not found!`
  (then `u_tile`, `u_imem`, `u_sram`) at line 24338, the first
  `INTERCONNECT` to `tile0\.u_tile\.u_imem\.u_sram.A_WEN`, and aborted:
  `Assertion failed: (0), function vpi_scan, file vpi_iter.cc, line 71`,
  exit 134. The SDF's escaped instance name is split at its dots. So
  `tools/gl_sdf.py filter` drops every CELL that is not a sg13cmos5l_ cell
  (the 3 CELL entries of the SRAM instances, `RM_IHPSG13_1P_512x16_c2_bm_bist`
  and two `RM_IHPSG13_1P_256x16_c2_bm_bist`) and every INTERCONNECT with an
  escaped name (337 INTERCONNECT entries, all to or from the SRAM pins),
  the same counts in all three files, and refuses if it finds anything
  else. These are the SRAM entries GL_SDF.md section 4 already leaves
  unapplied (the macros' behavioural model has no specify block); the
  dropped INTERCONNECTs also leave the wires to and from the SRAM pins
  without delay. The SRAM's own clock-to-data delay (3.8 ns typical, 6.3
  ns slow in the file) is not simulated.
- **What the annotation prints** on the filtered file (typical): `Chosen
  value not defined` for lines 9 and 11 (`VOLTAGE 1.200::1.200`,
  `TEMPERATURE 25.000::25.000`, header lines with no typical value);
  `Could not insert intermodpath!` for line 22, `INTERCONNECT ui_in[6]
  ANTENNA_4.A` (an antenna diode's input; that one entry is not applied);
  and `TIMINGCHECK not supported` 4952 times, once per flop (the file has
  4952 `sg13cmos5l_dfrbpq_1` cells, each with SETUP, HOLD, RECOVERY and
  REMOVAL). No other message.
- **Timing checks are not evaluated.** Compiling the cell library with
  `-gspecify` prints `Timing checks are not supported` 108 times, 69 of them
  adding `Delayed reference and data signals become copies of the original
  reference and data signals`: the flop model's `delayed_D` and
  `delayed_CLK` are the undelayed `D` and `CLK`. A setup or hold violation
  shows only as a wrong captured value, as GL_SDF.md section 4 says.
- **Speed.** `$sdf_annotate` runs inside the simulator at time zero and
  takes most of a short case's time: vvp looks up each of the 107,972
  INTERCONNECT and 51,715 CELL entries by name in a flat scope (macOS
  `sample` of the running vvp: `sdf_interconnect_delays` ->
  `get_port_handle` -> `vpi_handle_by_name`, then `sdf_select_instance`).

| Corner | `$sdf_annotate` | Then ir_rc5's 14,622 cycles | ms a cycle |
|---|---|---|---|
| fast, 16.667 ns | 1935 s | 265 s | 18.2 |
| typical, 16.667 ns | 1346 s in all (not split: measured before the split was added) | | |
| slow, 16.667 ns | 1858 s | 300 s | 20.5 |
| slow, 10 ns (the registered control) | 1888 s | 312 s | 21.3 |
| slow, sweep 9.5 to 7.0 ns | 914 s | 110 s at 9.5 ns, 72 s at 8.0 ns | 7.6 to 4.9 |
| slow with the SRAM's delay, 16.667 then 10 ns | 916 s | 102 s at 16.667 ns | 7.0 |

Wall time on this Mac while two to four other simulations ran (load 5 to
30 on 8 cores; the last two rows at load 3 to 6, two simulations), from `test_gl_sdf.py`'s own clock. For comparison, the
plain RTL pads mode ran ir_rc5 here at 25,474 simulated ns a second, and
gl_catalogue run 51260621552's `rtl` job ran uart, lm75 and sdcard_spi_m3
at 23,736 to 24,112 on GitHub's runner.

## 5. Not covered

- The case harness is the plain one with the two points above; the
  judges' line models still act once per cycle, at the edge.
- The negative control as registered does not fail (section 3); the
  replacement is the measured 7.5 ns.
- The dropped INTERCONNECTs and the SRAM's clock-to-data delay (section
  4): the timing simulation does not include the SRAM's delay, and static
  timing analysis covers it (GL_SDF.md section 8). The SRAM-delay check
  adds the delay to one case only; the cells' timing checks (not evaluated); the pads and the board
  (GL_SDF.md section 7).

## 6. The workflow and its time limit

`.github/workflows/gl_sdf.yaml`, started by hand or by a push whose head
commit message holds `[gl-sdf]`; every job is gated on that. `draw` reads
R from section 8 of `docs/GL_SDF.md` (the `R = ...` line, with SHA-256 of
the recorded signature equal to it; `tools/gl_sdf.py draw`) or from the
`randomness` input, which must then equal section 8's; `prepare` keeps gds
run 51012864700's netlist and `runs/wokwi/final/sdf/` from its
`tt_submission` and `GDS_logs` artifacts; `checks` runs the two checks at
each corner and `checks_count` compares them; `case` runs the 36 cases,
one simulator process each; `count` prints each judge's status at each
corner (passed, failed, not run, no result) and exits 1 unless all 36
passed and the checks passed.

Sizing, from section 4's numbers: a case is the annotation (22 to 32
min) and then about 20 ms a cycle. The drawn twelve are 750,906 cycles in
`tools/gl_catalogue.py weight()`; the longest, swim (163,779 cycles),
comes to about 87 min, the shortest, max72xx (17,300), about 37.
`CASE_MINUTES = 300` (the simulator is stopped there; the case is "not
run") leaves 3.4 times the longest; the case job's own limit is 340 min
and the checks job's 300 (three annotations and four runs at the slow
corner: the delays check, the 7.5 ns control, and the SRAM-delay check at
16.667 and 10 ns; about 110 min at this page's slower rates), inside the 6 h job limit (docs/FACTS.md G1).
