#!/bin/bash
# sim.sh gl NETLIST | rtl ROOT   (extra iverilog args after)
S=${SCRATCH:?}; W=$S/rtp2/work; K=$1; X=$2; shift 2
A=$S/m_p2/macro/RM_IHPSG13_1P_512x16_c2_bm_bist; B=$S/m_p2/macro/RM_IHPSG13_1P_256x16_c2_bm_bist
M="$A/RM_IHPSG13_1P_core_behavioral_bm_bist.v $A/RM_IHPSG13_1P_512x16_c2_bm_bist.v $B/RM_IHPSG13_1P_256x16_c2_bm_bist.v"
if [ $K = gl ]; then F="$X $W/pdk/sg13cmos5l_stdcell.v $W/pdk/sg13cmos5l_udp.v"; D="-DGL"
else D="-I$X/src"; F=$(grep -oE '^    - "[^"]+' $X/info.yaml | sed 's/.*"//' | grep '\.v$' | sed "s#^#$X/src/#" | tr '\n' ' '); [ -n "${VH:-}" ] && F="$X/src/$VH $F"; fi
nice -n 10 iverilog -g2005 -DFUNCTIONAL $D "$@" -o $W/s_$$.vvp $W/tb_regs.v $F $M 2>&1 | grep -v "dangling\|timescale" | grep -iE "error|padding|port" | head -4
nice -n 10 vvp -n $W/s_$$.vvp | grep '^  '; rm -f $W/s_$$.vvp
