# Post-synthesis simulation of the GW5A netlist: the host-interface and
# pads-only cocotb tests of test/ (the set the ASIC's gate-level job runs)
# against what Yosys made of the design for the Tang Primer 25K, block RAMs
# included. The lockstep tests read RTL internals and skip, as they do at
# gate level.
#
#   make -C fpga/tangprimer25k sim        (bash fpga/tangprimer25k/sim.sh does this)
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
HERE     := $(PWD)
TEST_DIR := $(HERE)/../../test
SRC_DIR  := $(HERE)/../../src
YOSYS_DATDIR := $(shell yosys-config --datdir)
NETLIST  ?= $(HERE)/build/keyer_gw5a_netlist.v
SYNTH_OPTS ?= -nolutram -noalu

SIM_BUILD        ?= build/sim
COCOTB_RESULTS_FILE = $(SIM_BUILD)/results.xml
CELLS_SIM        := $(HERE)/build/cells_sim_noblockram.v
VERILOG_SOURCES  = $(NETLIST) $(CELLS_SIM) $(HERE)/sim_spx9.v $(HERE)/sim_dpx9b.v $(TEST_DIR)/tb.v
TOPLEVEL         = tb
COCOTB_TEST_MODULES = test,test_host
export GATES := yes
export PYTHONPATH := $(TEST_DIR):$(TEST_DIR)/../tools:$(PYTHONPATH)
ifneq ($(wildcard $(HERE)/../../.venv/bin),)
export PATH := $(HERE)/../../.venv/bin:$(PATH)
endif
COCOTB_CONFIG := $(firstword $(wildcard $(HERE)/../../.venv/bin/cocotb-config) cocotb-config)

.DEFAULT_GOAL := sim

# the Tiny Tapeout top alone (no board wrapper), so test/tb.v can instantiate it;
# the same memory directive as build.sh
$(NETLIST): $(wildcard $(SRC_DIR)/*.v) $(SRC_DIR)/keyer_isa.vh
	mkdir -p build
	yosys -q -l build/synth_sim.log -p "read_verilog -DKEYER_IMEM_FLOPS -I$(SRC_DIR) \
	  $(SRC_DIR)/keyer_fifo.v $(SRC_DIR)/keyer_imem.v $(SRC_DIR)/keyer_pins.v $(SRC_DIR)/keyer_core.v \
	  $(SRC_DIR)/keyer_host.v $(SRC_DIR)/keyer_capture.v $(SRC_DIR)/keyer_ser.v $(SRC_DIR)/keyer_crc.v $(SRC_DIR)/keyer_tile.v $(SRC_DIR)/keyer_front.v $(SRC_DIR)/keyer_xbar.v $(SRC_DIR)/tt_um_ahan17x_keyer.v; \
	  hierarchy -top tt_um_ahan17x_keyer; setattr -set ram_style \"block\" keyer_fifo/m:mem; \
	  synth_gowin -top tt_um_ahan17x_keyer -family gw5a $(SYNTH_OPTS); write_verilog -noattr $(NETLIST)"

# Yosys's cell library without its port-only SPX9, which sim_spx9.v models
# (DPX9B is not in cells_sim.v; sim_dpx9b.v models it)
$(CELLS_SIM): $(YOSYS_DATDIR)/gowin/cells_sim.v
	mkdir -p build
	awk '/^module SPX9[ (]/{skip=1} !skip{print} skip&&/^endmodule/{skip=0}' $< > $@

sim: $(CELLS_SIM)

# make's built-in rule `%: %.sh` would otherwise copy sim.sh to a file named
# sim when the target sim is asked for (BUGS 72)
%: %.sh
.PHONY: sim

include $(shell $(COCOTB_CONFIG) --makefiles)/Makefile.sim
