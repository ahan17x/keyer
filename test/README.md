# Sample testbench for a Tiny Tapeout project

This is a sample testbench for a Tiny Tapeout project. It uses [cocotb](https://docs.cocotb.org/en/stable/) to drive the DUT and check the outputs.
See below to get started or for more information, check the [website](https://tinytapeout.com/hdl/testing/).

## Setting up

1. Edit [Makefile](Makefile) and modify `PROJECT_SOURCES` to point to your Verilog files.
2. Edit [tb.v](tb.v) and replace `tt_um_example` with your module name.

## How to run

To run the RTL simulation:

```sh
make -B
```

To build the Keyer-N top with another number of tiles (1 to 8; default 2,
D-062, D-069), pass `NCORES`: it reaches the top's parameter through
`tb.v`, each value builds in its own `sim_build/rtl_n<N>`, and the tests
read it from `KEYER_NCORES`. The N = 3 tests in `test_keyer_n.py` run only
in a three-tile build and are skipped otherwise:

```sh
make NCORES=3
```

To run gatelevel simulation, first harden your project and copy `../runs/wokwi/results/final/verilog/gl/{your_module_name}.v` to `gate_level_netlist.v`.

Then run:

```sh
make -B GATES=yes
```

The protocol catalogue through the pads only (`test_catalogue_pads.py`: the
Keyer-N golden model compared with the design's pads every cycle, no
internal signals), which runs on the RTL and on the netlist; the
`gl_catalogue` workflow runs every judge this way on a gds run's netlist.
On the RTL, in the chip's configuration, for some judges and the two
negative controls:

```sh
make NCORES=3 MEM512=1 SIM_BUILD=sim_build/catalogue_pads_n3_m1 \
     COCOTB_RESULTS_FILE=sim_build/catalogue_pads_n3_m1/results.xml \
     COCOTB_TEST_MODULES=test_catalogue_pads KEYER_CATALOGUE=uart,dali,control
```

`KEYER_CATALOGUE_AGREE=1` also runs each judge in `test_catalogue.py`'s RTL
lockstep in the same process and requires the two recordings to be equal.
With `GATES=yes` (and `SIM_BUILD=sim_build/gl_catalogue`) the same command
runs on `gate_level_netlist.v`.

If you wish to save the waveform in VCD format instead of FST format, edit tb.v to use `$dumpfile("tb.vcd");` and then run:

```sh
make -B FST=
```

This will generate `tb.vcd` instead of `tb.fst`.

## How to view the waveform file

Using GTKWave

```sh
gtkwave tb.fst tb.gtkw
```

Using Surfer

```sh
surfer tb.fst
```
