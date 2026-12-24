#!/usr/bin/env python3
"""Split the cocotb suite into shards for the gate-level workflow
(.github/workflows/gl_full.yaml, D-104 2).

    python3 test/gl_shards.py --shards N      # the matrix, as JSON, on stdout
    python3 test/gl_shards.py --timing        # the timing jobs' groups, as JSON
    python3 test/gl_shards.py --list          # every test, one per line

The tests are every `async def` with a decorator in the modules of
test/Makefile's COCOTB_TEST_MODULES (found by reading the files, so a new
test is sharded without an edit here). Each is weighed by the cycles it
simulated in an RTL run of master (KCYCLES, thousands; 10 when not
listed) and the shards are filled heaviest first, each test to the
lightest shard. A shard is {"shard": k, "modules": "a,b", "filter":
"^(a\\.t1|b\\.t2)\\Z", "kcycles": w}: test/Makefile's COCOTB_TEST_MODULES
and COCOTB_TEST_FILTER (a regex searched in "module.test"; \\Z, not $,
because cocotb's Makefile.inc puts the filter unquoted in a shell command
and make would expand a $: pass it as COCOTB_TEST_FILTER='"<filter>"').

A filter puts cocotb (2.1, regression.py) in TESTCASE mode, which runs a
test even when its decorator says skip. So the tests that skip at gate
level (NOT_AT_GATE_LEVEL, D-106) are left out of every shard here, and
test/gl_report.py --expect-all lists them as not run, with the reason,
instead of as missing.

TIMING_GROUPS is the subset gl_full runs with the layout's delays, one job
per group and corner (docs/VERIFICATION.md 7b), in the same form; gl_full's
`timing` matrix and test/gl_report.py --expect-timing both read it, so a
test renamed or dropped from a group fails the report instead of leaving
the group one test short (red team 15 G5).
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# thousands of cycles each test took in an RTL run of master (the test
# workflow, default build); tests under 10 thousand are left at the default
KCYCLES = {
    "test_s3b.test_s3b_random_group7_lockstep": 249,
    "test_s3s.test_s3s_random_spi_lockstep": 152,
    "test_host.test_host_selftests": 151,
    "test_host.test_lockstep_host_selftests": 151,
    "test_s1.test_s1_imem_data_streaming": 138,
    "test_keyer_n.test_n_i2c_pair_lockstep": 115,
    "test_s3s.test_s3s_fw_spi_master": 110,
    "test_keyer_n.test_n_can_two_tiles_lockstep": 109,
    "test.test_lockstep_i2c_master": 103,
    "test_usb_ls_device.test_lockstep_usb_enumerate_to_address": 93,
    "test.test_imem_write_read": 84,
    "test_host.test_host_capture_decode_i2c": 84,
    "test_usb_ls_device.test_lockstep_usb_error_paths": 73,
    "test_s1.test_s1_capture_400_and_replay": 61,
    "test.test_pads_capture_replay_demo": 58,
    "test.test_lockstep_capture_replay_demo": 58,
    "test_s3b.test_s3b_group7_apply_held_by_sertx_and_sercfg": 57,
    "test.test_lockstep_i2c_timeout": 55,
    "test_host.test_host_capture_decode_uart": 52,
    "test_host.test_host_uart_loopback": 49,
    "test_host.test_host_capture_replay_demo": 49,
    "test_s3b.test_s3b_fw_eth_10bt_echo": 47,
    "test.test_lockstep_uart_loopback": 41,
    "test.test_lockstep_spi_master": 41,
    "test.test_pads_uart_loopback": 39,
    "test_ser.test_lockstep_ser_random_tx_heavy": 39,
    "test_ser.test_lockstep_ser_random_rx_heavy": 39,
    "test_ser.test_lockstep_ser_random_mixed": 39,
    "test.test_lockstep_alu_and_branches": 38,
    "test_corners.test_lockstep_replay_stop_and_underrun": 38,
    "test.test_lockstep_pins_timer_delay": 37,
    "test_keyer_n.test_n_front_end_lockstep": 37,
    "test.test_pc_readback_and_soft_reset": 36,
    "test_corners.test_lockstep_status_word_fifo_bits": 36,
    "test_corners.test_thread1_fifos_from_the_host": 36,
    "test_mut_host.test_lockstep_replay_fetches_against_host_and_thread_start": 36,
    "test.test_fifo_roundtrip_and_status": 35,
    "test_xbar2.test_x2_random_lockstep": 30,
    "test_eth_10bt_tx.test_lockstep_eth_pulses_and_frame": 30,
    "test_swd.test_lockstep_swd_connect_dpidr_write_read": 26,
    "test_eth_10bt_tx.test_lockstep_eth_two_frames": 26,
    "test.test_lockstep_random_programs": 22,
    "test_ws2812.test_lockstep_ws2812_frame_refilled_over_spi": 22,
    "test_swd.test_lockstep_swd_wait_parity_error_and_silence": 22,
    "test_ps2_host.test_lockstep_ps2_host_full_outbox": 20,
    "test_i2c_slave.test_lockstep_i2c_slave": 20,
    "test_ps2_host.test_lockstep_ps2_host": 19,
    "test_ser.test_lockstep_ser_nrzi_rx": 18,
    "test_xbar2.test_x2_pass_latency_two_every_pin_every_source": 17,
    "test_i2c_slave.test_lockstep_i2c_slave_timeouts": 17,
    "test_xbar2.test_x2_loop_every_j_and_q": 16,
    "test_xbar2.test_x2_uart_bitflip_loop_lockstep": 16,
    "test_jtag_master.test_lockstep_jtag_reset_idcode_bypass": 16,
    "test_jtag_master.test_lockstep_jtag_slow_host": 15,
    "test_ws2812.test_lockstep_ws2812_underrun_then_next_frame": 15,
    "test_mut_host.test_irq_follows_each_condition": 14,
    "test_corners.test_lockstep_undefined_encodings": 13,
    "test_xbar2.test_x2_registers_read_back_and_reset": 12,
    "test_spi_slave.test_lockstep_spi_slave": 11,
    "test.test_id_and_registers": 10,
    "test_spi_slave.test_lockstep_spi_slave_filler_and_foreign_traffic": 10,
    "test_ser.test_lockstep_ser_nrzi_tx_usb_rate": 10,
    "test_mut_core.test_lockstep_replay_writes_every_group": 10,
    "test_mut_core.test_lockstep_capture_groups_and_idle_entries": 10,
}
DEFAULT_K = 10

# the tests whose skip guard is true in the gate-level build (D-106), with
# the reason the test gives; anything else that skips there must be added
NOT_AT_GATE_LEVEL = {
    "test_xbar2.test_x2_loop_every_j_and_q":
        "reads every tile's ui_in while the tiles are idle; no pad shows it "
        "(LOOP is checked at the pads by test_x2_uart_bitflip_loop_lockstep and test_x2_random_lockstep)",
    "test_keyer_n.test_n8_miso_in_the_cycle_that_acts_on_csn_high":
        "needs an eight-tile build (make NCORES=8); the netlist has three tiles",
}

# gl_full's timing subset (D-104 2; docs/VERIFICATION.md 7b): group name ->
# the tests it runs; results file timing_<corner>_<group>.xml
TIMING_GROUPS = {
    # tile 0 (512 words): both threads, UART pins, the SRAM through the
    # host and the fetch, the program counter wrap; capture and replay
    "tile0": ["test.test_lockstep_uart_loopback",
              "test_s1.test_s1_id_version",
              "test_s1.test_s1_wrap_511_to_0",
              "test.test_lockstep_replay_host_waveform_and_loopback_capture",
              "test_mut_core.test_lockstep_capture_groups_and_idle_entries"],
    # the serializer (Manchester out, NRZI in) and the crossbar
    "ser_xbar": ["test_ser.test_lockstep_ser_manchester_tx",
                 "test_ser.test_lockstep_ser_nrzi_rx",
                 "test_xbar2.test_x2_pass_latency_two_every_pin_every_source",
                 "test_xbar2.test_x2_random_lockstep"],
    # tiles 1 and 2 (256 words, keyer_s0) with tile 0: one program on all
    # three at once (ALU, flags, branches, timer; INB, INW and the pin
    # levels), and the host's PC write racing START on tile 1
    "tiles": ["test_mut_tiles.test_every_tile_alu_flags_branches_status",
              "test_mut_tiles.test_every_tile_inb_inw_levels",
              "test_h3.test_h3_tile1_256_pc_write_in_start_cycle"],
    # the three tiles at once on the shared pins: CAN between tiles 0 and 2
    # with UART on tile 1 (145 k cycles: 38 min at slow on a developer Mac,
    # about 2 h on a runner)
    "n3": ["test_keyer_n.test_n3_can_tiles_0_2_uart_tile_1"],
}
TIMING_CORNERS = ("fast", "typ", "slow")


def filter_for(ts):
    """COCOTB_TEST_FILTER for exactly the tests ts ("module.test")."""
    return "^(%s)\\Z" % "|".join(re.escape(t) for t in sorted(ts))


def timing_groups():
    """gl_full's timing matrix: [{"name", "modules", "filter"}]."""
    return [{"name": g, "modules": ",".join(dict.fromkeys(t.split(".")[0] for t in ts)),
             "filter": filter_for(ts)} for g, ts in TIMING_GROUPS.items()]


def modules():
    text = open(os.path.join(HERE, "Makefile")).read()
    return re.search(r"^COCOTB_TEST_MODULES\s*=\s*(\S+)", text, re.M).group(1).split(",")


def tests():
    out = []
    for m in modules():
        lines = open(os.path.join(HERE, m + ".py")).read().split("\n")
        for i, ln in enumerate(lines):
            d = re.match(r"async def (\w+)\(", ln)
            if d and i and lines[i - 1].startswith("@"):
                out.append("%s.%s" % (m, d.group(1)))
    return out


def shards(n):
    bins = [[0, []] for _ in range(n)]
    run = [t for t in tests() if t not in NOT_AT_GATE_LEVEL]
    for t in sorted(run, key=lambda t: -KCYCLES.get(t, DEFAULT_K)):
        b = min(bins, key=lambda b: b[0])
        b[0] += KCYCLES.get(t, DEFAULT_K)
        b[1].append(t)
    out = []
    for k, (w, ts) in enumerate(sorted(bins, key=lambda b: -b[0])):
        mods = sorted({t.split(".")[0] for t in ts})
        out.append({"shard": k, "modules": ",".join(mods), "kcycles": w,
                    "filter": filter_for(ts)})
    return out


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--shards", type=int)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--timing", action="store_true")
    a = ap.parse_args(argv)
    if a.list:
        print("\n".join(tests()))
    elif a.timing:
        print(json.dumps(timing_groups()))
    else:
        print(json.dumps(shards(a.shards)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
