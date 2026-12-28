#!/bin/bash
# run_all.sh CLONE WORKDIR LOGDIR: baseline, every mutant, the simulations, the red team's own properties.
set -u
H="$(cd "$(dirname "$0")" && pwd)"; C="$1"; W="$2"; L="$3"; mkdir -p "$W" "$L"
if [ -z "${SKIP_BASE:-}" ]; then
  BUILD="$W/base" TMO=600 nice -n 10 python3 -B "$C/formal/timing/run.py" > "$L/baseline.log" 2>&1
  nice -n 10 python3 "$H/rt.py" "$C" "$W/mut" c01_wait_twice c02_rst_pc > "$L/mutants_1.log" 2>&1
fi
A="p01_pinmode_drop p02_ser_sel_drop p03_ser_wout_drop p04_od_defer p05_set_releases p06_uo16 p07_pin24 p08_level2_15
 p09_rep_uio p10_reset_oe p11_outb_prev t01_run_swap t02_rst_swap t03_pcwe_swap t04_push_swap t07_inempty1 t08_cmd_run
 t09_cmd_rep t10_cmd_ser t11_fetch_re h01_clr_then_rst"
B="c03_halt_starts c07_reset_run1 c05_bp_level2 c06_bdr_late c08_reset_vals c15_push1_lost f01_full15 k01_cap_steal
 c10_serrx_end c11_wtf_pin23 c12_delay_200 c13_tick_run c14_wrap_8000 c16_start_pcwe"
[ -z "${SKIP_A:-}" ] && nice -n 10 python3 "$H/rt.py" "$C" "$W/mut" $A > "$L/mutants_2.log" 2>&1
nice -n 10 python3 "$H/rt.py" "$C" "$W/mut" $B > "$L/mutants_3.log" 2>&1
nice -n 10 python3 "$H/sim.py" "$C" "$W/sim" > "$L/sim.log" 2>&1
nice -n 10 python3 "$H/extra.py" "$C" "$W/extra" > "$L/extra.log" 2>&1
nice -n 10 python3 "$H/rt.py" "$C" "$W/off" --official c01_wait_twice c03_halt_starts > "$L/official.log" 2>&1
nice -n 10 python3 "$H/rt.py" "$C" "$W/mut" h02_ctrl_again > "$L/mutants_4.log" 2>&1   # slow: PDR may not finish
echo "all done" >> "$L/extra.log"
