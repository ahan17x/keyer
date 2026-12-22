# Outside cores, Part A (docs/outside_cores.md): Keyer's three-tile RTL and
# one outside core in one Verilog top, both at 50 MHz, one cocotb module per
# pair. The cores are read from ~/.cache/keyer-outside (OUTSIDE overrides),
# fetched at their pinned commits by scripts/outside_cores.sh; nothing of
# theirs is copied here and nothing of theirs is run.
#
#   make PAIR=8_uart_af         # one pair (the names: make list)
#   make all                    # every pair, one after the other
#
# SPDX-License-Identifier: Apache-2.0

PAIRS = 1_i2cm_af 2_i2cs_af 3_i2cm_oc 4_i2cs_fielding 5_spim_nandland \
        6a_spis_nandland 6b_spis_nandland_ser 7_spim_oc 8_uart_af 9_uart_16550 10_can_oc
PAIR ?= 8_uart_af

SIM ?= icarus
TOPLEVEL_LANG ?= verilog
OUTSIDE ?= $(HOME)/.cache/keyer-outside

# Keyer: the chip's sources and macro models, as test/Makefile lists them
# (that file is the reference; this list is a copy of it).
SRC_DIR = $(PWD)/../../src
PROJECT_SOURCES = keyer_fifo.v keyer_imem.v keyer_pins.v keyer_core.v keyer_host.v keyer_capture.v keyer_ser.v keyer_tile.v
PROJECT_SOURCES += keyer_s0_fifo.v keyer_s0_imem.v keyer_s0_pins.v keyer_s0_core.v keyer_s0_host.v keyer_s0_capture.v keyer_s0_ser.v keyer_s0_tile.v
PROJECT_SOURCES += keyer_front.v keyer_xbar.v tt_um_ahan17x_keyer.v
MACRO_DIR     = $(PWD)/../../macro/RM_IHPSG13_1P_512x16_c2_bm_bist
MACRO_MODELS  = $(MACRO_DIR)/RM_IHPSG13_1P_core_behavioral_bm_bist.v
MACRO_MODELS += $(MACRO_DIR)/RM_IHPSG13_1P_512x16_c2_bm_bist.v
MACRO_MODELS += $(PWD)/../../macro/RM_IHPSG13_1P_256x16_c2_bm_bist/RM_IHPSG13_1P_256x16_c2_bm_bist.v
KEYER_SOURCES = $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES)) $(MACRO_MODELS)
COMPILE_ARGS += -DFUNCTIONAL -I$(SRC_DIR)
# The chip: three tiles, tile 0 with 512 words (src/config.json SYNTH_PARAMETERS)

# Each pair's core sources, defines and include paths (only those the core offers)
CORE_1_i2cm_af         = $(OUTSIDE)/alexforencich_verilog-i2c/rtl/i2c_master.v
CORE_2_i2cs_af         = $(OUTSIDE)/alexforencich_verilog-i2c/rtl/i2c_slave.v
CORE_3_i2cm_oc         = $(addprefix $(OUTSIDE)/freecores_i2c/rtl/verilog/,i2c_master_bit_ctrl.v i2c_master_byte_ctrl.v i2c_master_top.v)
INC_3_i2cm_oc          = -I$(OUTSIDE)/freecores_i2c/rtl/verilog
CORE_4_i2cs_fielding   = $(addprefix $(OUTSIDE)/freecores_i2cslave/rtl/,i2cSlave.v serialInterface.v registerInterface.v)
INC_4_i2cs_fielding    = -I$(OUTSIDE)/freecores_i2cslave/rtl
HARNESS_5_spim_nandland = $(PWD)/spi_timing.v
CORE_5_spim_nandland   = $(addprefix $(OUTSIDE)/nandland_spi-master/Verilog/source/,SPI_Master.v SPI_Master_With_Single_CS.v)
CORE_6a_spis_nandland  = $(OUTSIDE)/nandland_spi-slave/Verilog/source/SPI_Slave.v
CORE_6b_spis_nandland_ser = $(CORE_6a_spis_nandland)
HARNESS_7_spim_oc      = $(PWD)/spi_timing.v
CORE_7_spim_oc         = $(addprefix $(OUTSIDE)/freecores_spi/rtl/verilog/,spi_clgen.v spi_shift.v spi_top.v)
INC_7_spim_oc          = -I$(OUTSIDE)/freecores_spi/rtl/verilog
CORE_8_uart_af         = $(addprefix $(OUTSIDE)/alexforencich_verilog-uart/rtl/,uart.v uart_rx.v uart_tx.v)
CORE_9_uart_16550      = $(addprefix $(OUTSIDE)/olofk_uart16550/rtl/verilog/,raminfr.v uart_receiver.v uart_regs.v uart_rfifo.v uart_sync_flops.v uart_tfifo.v uart_top.v uart_transmitter.v uart_wb.v)
INC_9_uart_16550       = -I$(OUTSIDE)/olofk_uart16550/rtl/verilog

CORE_10_can_oc         = $(addprefix $(OUTSIDE)/freecores_can/rtl/verilog/,can_acf.v can_bsp.v can_btl.v can_crc.v can_fifo.v can_ibo.v can_register.v can_register_asyn.v can_register_asyn_syn.v can_register_syn.v can_registers.v can_top.v)
INC_10_can_oc          = -I$(OUTSIDE)/freecores_can/rtl/verilog -I$(OUTSIDE)/freecores_can/bench/verilog
DEF_10_can_oc          = -DCAN_WISHBONE_IF
# can_bsp.v names a port `do`, a keyword from SystemVerilog on: this pair is
# compiled as Verilog-2005 (the last -g wins over cocotb's -g2012).
GEN_10_can_oc          = -g2005

# Part B (docs/outside_cores.md section 2, Keyer's recovery): one top and
# one test module per pair, B_<pair> (partb.py and README.md); the core's
# files, include paths and defines are the Part A pair's. Pair 5's B11 runs
# with SCK at clk / 100 (HALF 50, its own build: nandland's half period is a
# parameter), the others at Part A's rates.
PAIRS_B = B_1_i2cm_af B_2_i2cs_af B_3_i2cm_oc B_4_i2cs_fielding B_5_spim_nandland \
          B_5_spim_nandland_b11 B_6b_spis_nandland_ser B_7_spim_oc B_8_uart_af B_9_uart_16550 B_10_can_oc
$(foreach p,$(PAIRS),$(eval CORE_B_$(p) = $(CORE_$(p)))$(eval INC_B_$(p) = $(INC_$(p)))$(eval DEF_B_$(p) = $(DEF_$(p)))$(eval GEN_B_$(p) = $(GEN_$(p))))
CORE_B_5_spim_nandland_b11 = $(CORE_5_spim_nandland)
DEF_B_5_spim_nandland_b11  = -DHALF=50
TOP_B_5_spim_nandland_b11  = top_B_5_spim_nandland

PAIR_ID := $(word 1,$(subst _, ,$(PAIR)))
# The core first: Keyer's files and the tops set `default_nettype none,
# which would carry into a core that relies on implicit nets (i2c_slave.v
# declares its edge wires by assign).
TOP = $(or $(TOP_$(PAIR)),top_$(PAIR))
VERILOG_SOURCES = $(CORE_$(PAIR)) $(KEYER_SOURCES) $(HARNESS_$(PAIR)) $(PWD)/$(TOP).v
COMPILE_ARGS += $(INC_$(PAIR)) $(DEF_$(PAIR)) $(GEN_$(PAIR))
SIM_BUILD = sim_build/$(PAIR)
TOPLEVEL = $(TOP)
COCOTB_TOPLEVEL = $(TOP)
COCOTB_TEST_MODULES = test_$(PAIR)
COCOTB_RESULTS_FILE = results_$(PAIR).xml


.DEFAULT_GOAL := sim
.PHONY: all list partb
all:
	@fail=; for p in $(PAIRS); do $(MAKE) --no-print-directory PAIR=$$p || fail="$$fail $$p"; done; \
	if [ -n "$$fail" ]; then echo "outside cores: failed:$$fail"; exit 1; else echo "outside cores: every pair passed"; fi

partb:
	@fail=; for p in $(PAIRS_B); do $(MAKE) --no-print-directory PAIR=$$p || fail="$$fail $$p"; done; \
	if [ -n "$$fail" ]; then echo "outside cores Part B: failed:$$fail"; exit 1; else echo "outside cores Part B: every row passed"; fi

list:
	@echo Part A: $(PAIRS)
	@echo Part B: $(PAIRS_B)

# `make all` runs one make per pair from a plain environment: cocotb's
# makefiles are read (and the virtualenv put on PATH) only in those, so a
# pair run by `make all` is the same as one run by hand.
ifeq ($(filter all list partb,$(MAKECMDGOALS)),)
export PYTHONPATH := $(PWD)/../../tools:$(PWD)/..:$(PWD):$(PYTHONPATH)
ifneq ($(wildcard $(PWD)/../../.venv/bin),)
export PATH := $(PWD)/../../.venv/bin:$(PATH)
endif
COCOTB_CONFIG := $(firstword $(wildcard $(PWD)/../../.venv/bin/cocotb-config) cocotb-config)
include $(shell $(COCOTB_CONFIG) --makefiles)/Makefile.sim
endif
