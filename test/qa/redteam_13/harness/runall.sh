#!/bin/bash
# rt13: every mutant on its suite tasks (should catch) and on the new test tasks
H=$(cd "$(dirname "$0")/formal/timing" && pwd); W=${W:-$(mktemp -d)}; mkdir -p "$W"; cd "$W"
# W: the work directory (default a new temporary one)
export TMO=${TMO:-600}
run() { BUILD=$W/$1 nice -n 19 python3 $H/rt.py --mut "$@" 2>&1 | grep '^TIMING'; }
BUILD=$W/frozen nice -n 19 python3 $H/rt.py --frozen tile_G s0tile_G pins_X s0pins_X core_R s0core_R 2>&1 | grep '^TIMING'
run c_tick_long core_old core_C
run c_sett_stopped core_old core_S
run c_serrx_noend core_C
run c_delay_runwe core_D
run c_run_order core_old core_S core_H core_C core_R
run c_host_nostop core_R core_old core_H core_D
run p_cmd_late pins_P pins_X
run p_rep_drops_core pins_P pins_X
run p_level2_uo pins_P pins_X
run p_sync3 pins_P pins_X
run t_pin_pipe tile_F tile_G
run t_level_swap tile_F tile_G
run t_outbox_flip tile_F tile_G
run t_host_allowed tile_F
run t_fetchok_rd tile_F
run cap_parity tile_F
run h_mem_owner tile_F tile_G
run h_fifoclr_rst tile_F tile_G
