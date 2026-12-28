# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES = keyer_fifo.v keyer_imem.v keyer_pins.v keyer_core.v keyer_host.v keyer_capture.v keyer_ser.v keyer_tile.v
# keyer-s0's tile, the 256-word tile of SEMANTICS 19 (D-085, D-100), made
# from the tag by formal/legacy_s0/make.sh
PROJECT_SOURCES += keyer_s0_fifo.v keyer_s0_imem.v keyer_s0_pins.v keyer_s0_core.v keyer_s0_host.v keyer_s0_capture.v keyer_s0_ser.v keyer_s0_tile.v
PROJECT_SOURCES += keyer_front.v keyer_xbar.v tt_um_ahan17x_keyer.v
# The vendored simulation model of the SRAM program memory (D-025), needed for
# both the RTL and the gate-level case: keyer_imem instantiates the macro by
# default and the gate-level netlist does too. The behavioural core comes
# first because the wrapper instantiates it; -DFUNCTIONAL selects that path.
# The port-only blackboxes src/RM_IHPSG13_1P_*_bm_bist.v are NOT compiled
# here: they would redefine the modules. The 256 x 16 wrapper is for the
# 256-word tiles (SEMANTICS 19, MEM512); it shares the behavioural core,
# whose two vendored copies are identical, so the core is compiled once.
MACRO_DIR     = $(PWD)/../macro/RM_IHPSG13_1P_512x16_c2_bm_bist
MACRO_MODELS  = $(MACRO_DIR)/RM_IHPSG13_1P_core_behavioral_bm_bist.v
MACRO_MODELS += $(MACRO_DIR)/RM_IHPSG13_1P_512x16_c2_bm_bist.v
MACRO_MODELS += $(PWD)/../macro/RM_IHPSG13_1P_256x16_c2_bm_bist/RM_IHPSG13_1P_256x16_c2_bm_bist.v

# Keyer-N: the number of tiles in the RTL build (D-062, D-069), 1 to 8:
# `make NCORES=3` builds three. tb.v passes it to the top's NCORES parameter
# (RTL only), and the tests read it from KEYER_NCORES. Each value has its own
# build directory, since a changed -P does not make cocotb recompile. The
# gate-level netlist has the chip's N, set by SYNTH_PARAMETERS in
# src/config.json (D-080), so a GATES=yes run takes it from there (BUGS 113).
ifeq ($(GATES),yes)
CHIP_NCORES := $(shell sed -n 's/.*"NCORES=\([0-9][0-9]*\)".*/\1/p' $(PWD)/../src/config.json)
NCORES ?= $(or $(CHIP_NCORES),2)
endif
NCORES ?= 2
export KEYER_NCORES := $(NCORES)

# Program memory per tile (SEMANTICS 19, D-085), a decimal bit mask: bit k
# = 1 gives tile k 512 words, 0 keyer-s0's 256-word tile. 255 (every tile
# 512) is the RTL default; `make NCORES=3 MEM512=1` is the hybrid chip. A
# gate-level run takes the chip's value from SYNTH_PARAMETERS, as NCORES.
ifeq ($(GATES),yes)
CHIP_MEM512 := $(shell sed -n 's/.*"MEM512=\([0-9][0-9]*\)".*/\1/p' $(PWD)/../src/config.json)
MEM512 ?= $(or $(CHIP_MEM512),255)
endif
MEM512 ?= 255
export KEYER_MEM512 := $(MEM512)

ifneq ($(GATES),yes)

# RTL simulation:
SIM_BUILD				= sim_build/rtl$(if $(filter-out 2,$(NCORES)),_n$(NCORES))$(if $(filter-out 255,$(MEM512)),_m$(MEM512))
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -Ptb.NCORES=$(NCORES)
COMPILE_ARGS    += -Ptb.MEM512=$(MEM512)
# One tile runs beside the top and must match it (tb.v, SEMANTICS 16.4).
COMPILE_ARGS    += -DCOMPAT
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
VERILOG_SOURCES += $(MACRO_MODELS)
# The 0.6.1 tile runs beside that tile and must match it while a test stays
# inside the lineage constraint (tb.v, SEMANTICS 17, D-072). It is
# keyer_s0_tile, from src/keyer_s0_* (keyer-s0's tile with the identifiers
# renamed keyer_s0_* and D-100's fix, already in PROJECT_SOURCES), with the 256 x 16 model
# as its program memory, as the top's 256-word tiles have. LINEAGE=0 leaves
# it out.
LINEAGE ?= 1
ifeq ($(LINEAGE),1)
COMPILE_ARGS    += -DLINEAGE
endif

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl$(if $(GL_TIMING),_timing_$(GL_TIMING))
COMPILE_ARGS    += -DGL_TEST
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -DSIM
# Timing simulation (D-104 2): GATES=yes GL_TIMING=<corner> GL_NETLIST=<the
# netlist test/sdf_delays.py wrote with that corner's SDF delays>. tb.v
# then clocks the DUT on the test clock delayed by the netlist's
# KEYER_DUT_CLK_DELAY (its comment says why), and the test clock is
# KEYER_CLK_PS, 16666 ps (60 MHz) unless set (sdf_delays.py --period-ps).
ifneq ($(GL_TIMING),)
COMPILE_ARGS    += -DGL_TIMING
KEYER_CLK_PS    ?= 16666
export KEYER_CLK_PS
endif
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/verilog/sg13cmos5l_io.v
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v
# the cell models instantiate primitives (ihp_mux2, ...) defined here; the
# template omits it and the gate-level compile fails without it (docs/AREA.md)
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v
VERILOG_SOURCES += $(MACRO_MODELS)

# this gets copied in by the GDS action workflow (a timing run passes the
# netlist test/sdf_delays.py wrote as GL_NETLIST)
GL_NETLIST      ?= $(PWD)/gate_level_netlist.v
VERILOG_SOURCES += $(GL_NETLIST)

# With SDF timing (docs/GL_SDF.md, docs/GL_SDF_HARNESS.md): `make GATES=yes
# SDF=nom_typ_1p20V_25C` (or nom_fast_1p32V_m40C, nom_slow_1p08V_125C)
# compiles the netlist with Icarus's specify paths and interconnect delays
# on and annotates that corner's file at time zero (tb.v, `ifdef SDF). The
# file is SDF_DIR/<corner>/tt_um_ahan17x_keyer__<corner>.sdf, the gds run's
# runs/wokwi/final/sdf/ tree; tools/gl_sdf.py filter copies it into the
# build directory without the SRAM entries, on which Icarus aborts. Each
# corner has its own build directory. The clock period is 16.667 ns
# (KEYER_CLK_PS, read by test_catalogue_pads.py) unless set.
ifneq ($(SDF),)
SIM_BUILD				= sim_build/gl_sdf_$(SDF)
SDF_DIR         ?= $(PWD)/sdf
SDF_SRC          = $(SDF_DIR)/$(SDF)/tt_um_ahan17x_keyer__$(SDF).sdf
SDF_FILTERED     = $(abspath $(SIM_BUILD))/keyer_$(SDF).sdf
COMPILE_ARGS    += -gspecify -ginterconnect -DSDF -DSDF_FILE=\"$(SDF_FILTERED)\"
CUSTOM_SIM_DEPS += $(SDF_FILTERED)
export KEYER_SDF := $(SDF)
KEYER_CLK_PS    ?= 16667
export KEYER_CLK_PS
# SDF_SRAM=1 (with SDF) adds what the SDF build leaves out: the SRAM's
# clock-to-output delay at the corner, from the SRAM entries of the same
# file (tools/gl_sdf.py sram-model), in a copy of the SRAM core model in
# the build directory. Only for the check of docs/GL_SDF.md section 8; the
# drawn cases run without it.
ifneq ($(SDF_SRAM),)
SIM_BUILD        = sim_build/gl_sdf_$(SDF)_sram
SDF_SRAM_CORE    = $(abspath $(SIM_BUILD))/sram_core_$(SDF).v
export KEYER_SDF_SRAM := $(SDF_SRAM)
VERILOG_SOURCES := $(patsubst $(MACRO_DIR)/RM_IHPSG13_1P_core_behavioral_bm_bist.v,$(SDF_SRAM_CORE),$(VERILOG_SOURCES))
CUSTOM_SIM_DEPS += $(SDF_SRAM_CORE)
endif
endif

endif

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)
# Waveform dump is opt-in: make DUMP=1
ifeq ($(DUMP),1)
COMPILE_ARGS    += -DDUMP
endif
# The assembler, ISS and protocol models live in ../tools
export PYTHONPATH := $(PWD)/../tools:$(PYTHONPATH)
# Use the repo's virtualenv if scripts/setup_mac.sh created one
ifneq ($(wildcard $(PWD)/../.venv/bin),)
export PATH := $(PWD)/../.venv/bin:$(PATH)
endif

# Include the testbench sources:
VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
COCOTB_TEST_MODULES = test,test_s1,test_xbar2,test_keyer_n,test_host,test_corners,test_jtag_master,test_ws2812,test_ps2_host,test_i2c_slave,test_spi_slave,test_swd,test_ser,test_s3s,test_s3b,test_usb_ls_device,test_eth_10bt_tx,test_mut_host,test_mut_core,test_h3,test_mut_tiles

# include cocotb's make rules to take care of the simulator setup
# cocotb-config is taken from the repo's virtualenv when it exists
# (scripts/setup_mac.sh): $(shell ...) runs when make parses this file, before
# the PATH export above can help, so a plain `make` would otherwise fail with
# "cocotb-config: Command not found" (docs/SETUP.md).
COCOTB_CONFIG := $(firstword $(wildcard $(PWD)/../.venv/bin/cocotb-config) cocotb-config)
include $(shell $(COCOTB_CONFIG) --makefiles)/Makefile.sim

# Tiny Tapeout's test workflow and its gl_test action end with
# `! grep failure results.xml`. cocotb 2 writes failures="0" into every
# results file, which that grep matches, so a passing run was reported as a
# failure (DECISIONS D-023, D-027). When the run has no <failure> element the
# attribute is dropped, so that check means what it was written to mean. The
# default goal runs the simulation and then this step.
.DEFAULT_GOAL := keyer_all
.PHONY: keyer_all
keyer_all: sim
	@$(PYTHON_BIN) -c "import re; p='$(COCOTB_RESULTS_FILE)'; s=open(p).read(); open(p,'w').write(s if '<failure' in s else re.sub(' failures=.0.', '', s))"

# The SDF build's filtered file (above): the corner's file without the SRAM
# entries, written into the build directory.
ifeq ($(GATES),yes)
ifneq ($(SDF),)
$(SDF_FILTERED): $(SDF_SRC) $(PWD)/../tools/gl_sdf.py | $(SIM_BUILD)
	$(PYTHON_BIN) $(PWD)/../tools/gl_sdf.py filter $< $@
ifneq ($(SDF_SRAM),)
$(SDF_SRAM_CORE): $(SDF_SRC) $(MACRO_DIR)/RM_IHPSG13_1P_core_behavioral_bm_bist.v $(PWD)/../tools/gl_sdf.py | $(SIM_BUILD)
	$(PYTHON_BIN) $(PWD)/../tools/gl_sdf.py sram-model $(SDF_SRC) $(MACRO_DIR)/RM_IHPSG13_1P_core_behavioral_bm_bist.v $@
endif
endif
endif
