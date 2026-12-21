# QA cocotb benches on the chip as built: the top with NCORES = 3 and
# MEM512 = 1 (the hybrid, SEMANTICS 19), RTL only, no frozen-tile or
# lineage comparison beside it (test/tb.v without COMPAT or LINEAGE).
# Usage: make -C test/qa MODULE=test_redteam_01   (several: comma separated)
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
QA_DIR  := $(CURDIR)
TEST_DIR := $(abspath $(QA_DIR)/..)
SRC_DIR := $(abspath $(QA_DIR)/../../src)
PROJECT_SOURCES := $(shell sed -En 's/^PROJECT_SOURCES *[+]?= *//p' $(TEST_DIR)/Makefile)
MACRO_DIR := $(abspath $(QA_DIR)/../../macro)
MACRO_MODELS  = $(MACRO_DIR)/RM_IHPSG13_1P_512x16_c2_bm_bist/RM_IHPSG13_1P_core_behavioral_bm_bist.v
MACRO_MODELS += $(MACRO_DIR)/RM_IHPSG13_1P_512x16_c2_bm_bist/RM_IHPSG13_1P_512x16_c2_bm_bist.v
MACRO_MODELS += $(MACRO_DIR)/RM_IHPSG13_1P_256x16_c2_bm_bist/RM_IHPSG13_1P_256x16_c2_bm_bist.v
NCORES ?= 3
MEM512 ?= 1
export KEYER_NCORES := $(NCORES)
export KEYER_MEM512 := $(MEM512)
SIM_BUILD ?= sim_build/qa_$(SIM)_n$(NCORES)_m$(MEM512)
COMPILE_ARGS += -DFUNCTIONAL -I$(SRC_DIR)
ifeq ($(SIM),verilator)
# coverage builds (docs/QA.md, Coverage): line, branch (in line), toggle
COMPILE_ARGS += -GNCORES=$(NCORES) -GMEM512=$(MEM512) --no-timing -Wno-fatal -Wno-lint -Wno-style
ifeq ($(VCOV),1)
COMPILE_ARGS += --coverage-line --coverage-toggle --coverage-user
endif
else
COMPILE_ARGS += -Ptb.NCORES=$(NCORES) -Ptb.MEM512=$(MEM512)
endif
ifeq ($(DUMP),1)
COMPILE_ARGS += -DDUMP
endif
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES)) $(MACRO_MODELS) $(TEST_DIR)/tb.v
TOPLEVEL = tb
MODULE ?= test_qa_smoke
COCOTB_TEST_MODULES = $(MODULE)
export PYTHONPATH := $(QA_DIR):$(TEST_DIR):$(abspath $(QA_DIR)/../../tools):$(PYTHONPATH)
ifneq ($(wildcard $(QA_DIR)/../../.venv/bin),)
export PATH := $(abspath $(QA_DIR)/../../.venv/bin):$(PATH)
endif
COCOTB_CONFIG := $(firstword $(wildcard $(QA_DIR)/../../.venv/bin/cocotb-config) cocotb-config)
include $(shell $(COCOTB_CONFIG) --makefiles)/Makefile.sim
