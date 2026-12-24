# Red team 15: the gate-level and SDF runs' controls (Q-009 item 4)

A fresh subagent asked whether gl_full, gl_catalogue and the GL_SDF plan can
report PASS on a wrong netlist, unapplied delays, an empty comparison or a
silent skip. `report.md` is its report. No PDK here, so no gate-level
simulation ran locally: SDF faults were shown through `sdf_delays.py` and
gl_full's step script (`sdf/job/step.sh`, run as GitHub runs it,
`bash -e`), catalogue faults on a stand-in (`GATES=yes` with the RTL as
netlist, `h/makefile_standin.diff`), report faults on copies of run
51370192306's results (`report_plants/`).

`sdf/job/` expects `tt_submission/` and `gds_logs/` beside step.sh: fetch
them with `gh run download 51012864700 -n tt_submission` and
`-n GDS_logs`; `sdf/make_sdf_plants.py` writes the planted SDFs from them.
