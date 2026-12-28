# The outside USB host on the chip (test/test_peers_usb.py). Run from test/
# after `bash ../scripts/peers_usb_fetch.sh`:
#
#   make -f peers_usb.mk                          RTL, the enumeration
#   make -f peers_usb.mk PEERS_USB_CASE=crc       a planted fault (crc, nofw, swap, badlen)
#   make -f peers_usb.mk GATES=yes                the gate-level netlist (test/gate_level_netlist.v, PDK_ROOT)
#
# The chip's configuration (NCORES=3, MEM512=1) at 60 MHz; the host core
# (usbhostslave's usbHost, Verilog) at 48 MHz in the same simulator; the
# host stack (TinyUSB, C) in a shared library the test loads with ctypes.
# Neither outside project is in the repository (scripts/peers_usb_fetch.sh).
# This file is ours; it does not change test/Makefile and takes the chip's
# source list from it.

SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES := $(shell sed -n 's/^PROJECT_SOURCES *+*= *//p' $(PWD)/Makefile)
MACRO_DIR     = $(PWD)/../macro/RM_IHPSG13_1P_512x16_c2_bm_bist
MACRO_MODELS  = $(MACRO_DIR)/RM_IHPSG13_1P_core_behavioral_bm_bist.v
MACRO_MODELS += $(MACRO_DIR)/RM_IHPSG13_1P_512x16_c2_bm_bist.v
MACRO_MODELS += $(PWD)/../macro/RM_IHPSG13_1P_256x16_c2_bm_bist/RM_IHPSG13_1P_256x16_c2_bm_bist.v

# the outside projects, at the commits scripts/peers_usb_fetch.sh pins
PEERS_USB_EXT ?= $(PWD)/peers_usb_ext
UHS_REV  = 3508a22f1c3df7cd3c86fd2e6e6a12e025c90305
TUSB_REV = dae3f9a366bfcddbf9dcf1b48d7500286a849539
UHS      = $(PEERS_USB_EXT)/usbhostslave-$(UHS_REV)
TUSB     = $(PEERS_USB_EXT)/tinyusb-$(TUSB_REV)
ifeq ($(wildcard $(UHS)/.peers_usb_ok),)
$(error usbhostslave is not in $(UHS): run bash scripts/peers_usb_fetch.sh)
endif
ifeq ($(wildcard $(TUSB)/.peers_usb_ok),)
$(error TinyUSB is not in $(TUSB): run bash scripts/peers_usb_fetch.sh)
endif
UHS_RTL  = $(UHS)/RTL
# usbHost and what it instantiates (the host half; usbhostslave's own
# usbDevice/sim/filelist.icarus lists the same directories)
UHS_SOURCES  = $(wildcard $(UHS_RTL)/buffers/*.v) $(UHS_RTL)/busInterface/wishBoneBI.v
UHS_SOURCES += $(wildcard $(UHS_RTL)/hostController/*.v) $(wildcard $(UHS_RTL)/hostSlaveMux/*.v)
UHS_SOURCES += $(wildcard $(UHS_RTL)/serialInterfaceEngine/*.v) $(UHS_RTL)/wrapper/usbHost.v

PEERS_USB_CASE ?= enum
export PEERS_USB_CASE
export KEYER_NCORES := 3
export KEYER_MEM512 := 1

# usbhostslave's files first: they rely on implicit nets (`default_nettype
# wire), and every file of the chip sets `default_nettype none, which would
# carry over into files compiled after it
VERILOG_SOURCES  = $(UHS_SOURCES)

ifneq ($(GATES),yes)
SIM_BUILD        = sim_build/peers_usb_rtl
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -Ppeers_usb_tb.NCORES=3
COMPILE_ARGS    += -Ppeers_usb_tb.MEM512=1
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
VERILOG_SOURCES += $(MACRO_MODELS)
else
# as test/Makefile's gate-level build
SIM_BUILD        = sim_build/peers_usb_gl
COMPILE_ARGS    += -DGL_TEST
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -DSIM
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/verilog/sg13cmos5l_io.v
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v
VERILOG_SOURCES += $(MACRO_MODELS)
VERILOG_SOURCES += $(PWD)/gate_level_netlist.v
endif

COMPILE_ARGS    += -I$(SRC_DIR) -I$(UHS_RTL)/include
ifeq ($(DUMP),1)
COMPILE_ARGS    += -DDUMP
endif
VERILOG_SOURCES += $(PWD)/peers_usb_tb.v
TOPLEVEL = peers_usb_tb
COCOTB_TEST_MODULES = test_peers_usb
COCOTB_RESULTS_FILE ?= $(SIM_BUILD)/results_$(PEERS_USB_CASE).xml

export PYTHONPATH := $(PWD)/../tools:$(PYTHONPATH)
ifneq ($(wildcard $(PWD)/../.venv/bin),)
export PATH := $(PWD)/../.venv/bin:$(PATH)
endif

# TinyUSB's host stack, our controller driver, and TinyUSB's example HID
# application, as one shared library (test_peers_usb.py loads it)
PEERS_USB_LIB    = $(abspath $(SIM_BUILD))/libpeers_tusb.so
export PEERS_USB_LIB
CUSTOM_SIM_DEPS += $(PEERS_USB_LIB)
TUSB_CFLAGS  = -std=gnu11 -O1 -fPIC -Wall -Wno-unused-function -Wno-pointer-to-int-cast
TUSB_CFLAGS += -I$(PWD)/peers_usb -I$(TUSB)/src -I$(TUSB)/examples/host/cdc_msc_hid/src
TUSB_SOURCES = $(TUSB)/src/tusb.c $(TUSB)/src/common/tusb_fifo.c $(TUSB)/src/host/usbh.c \
               $(TUSB)/src/host/hub.c $(TUSB)/src/class/hid/hid_host.c
TUSB_APP     = $(TUSB)/examples/host/cdc_msc_hid/src/hid_app.c
CC ?= cc

COCOTB_CONFIG := $(firstword $(wildcard $(PWD)/../.venv/bin/cocotb-config) cocotb-config)
include $(shell $(COCOTB_CONFIG) --makefiles)/Makefile.sim

$(PEERS_USB_LIB): $(PWD)/peers_usb/hcd_sim.c $(PWD)/peers_usb/tusb_config.h $(PWD)/peers_usb/glue_stdio.h \
                  $(PWD)/peers_usb/bsp/board_api.h $(TUSB_SOURCES) $(TUSB_APP) | $(SIM_BUILD)
	$(CC) $(TUSB_CFLAGS) -c -o $(abspath $(SIM_BUILD))/hid_app.o -include $(PWD)/peers_usb/glue_stdio.h \
	  -Dtuh_hid_mount_cb=app_hid_mount_cb -Dtuh_hid_umount_cb=app_hid_umount_cb \
	  -Dtuh_hid_report_received_cb=app_hid_report_received_cb $(TUSB_APP)
	$(CC) $(TUSB_CFLAGS) -shared -o $@ $(PWD)/peers_usb/hcd_sim.c $(TUSB_SOURCES) $(abspath $(SIM_BUILD))/hid_app.o
