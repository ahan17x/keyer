# gl_full.yaml lines 97-110 (job `delays`, step "Write the delay netlists"), verbatim except the
# cells= line: the PDK's sg13cmos5l_stdcell.v is replaced by a stub with the same module names and
# output ports (../cells_stub.v, which reproduces the CI run's printed counts exactly), and the
# GITHUB_STEP_SUMMARY line, which is dropped.
final=gds_logs/runs/wokwi/final
nl=$final/nl/tt_um_ahan17x_keyer.nl.v
# the SDF belongs to this netlist: it must be the one tt_submission holds
cmp $nl tt_submission/tt_um_ahan17x_keyer.v
cells="../cells_stub.v"
for m in macro/*/RM_IHPSG13_1P_*_c2_bm_bist.v; do cells="$cells $m"; done
mkdir -p gl_timing
for c in fast:nom_fast_1p32V_m40C:min:min typ:nom_typ_1p20V_25C:typ:max slow:nom_slow_1p08V_125C:max:max; do
  IFS=: read name corner pick merge <<< "$c"
  echo "== $name ($corner, --pick $pick --merge $merge)" | tee -a gl_timing/paths.txt
  python3 test/sdf_delays.py $nl $final/sdf/$corner/tt_um_ahan17x_keyer__$corner.sdf \
    gl_timing/$name.v --pick $pick --merge $merge --cells $cells | tee -a gl_timing/paths.txt
done
