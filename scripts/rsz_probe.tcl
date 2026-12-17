# rsz_probe.tcl (D-090 probe; .github/workflows/rsz_probe.yaml): run in place
# of LibreLane's repair_design_postgrt.tcl, inside OpenROAD.RepairDesignPostGRT,
# so the step's own environment, ODB and liberty files are loaded. Reports
# what the resizer sees on one net (RSZ_PROBE_NET) on every corner, then runs
# repair_design at each margin in RSZ_PROBE_MARGINS on the same design and
# reports again. Writes nothing back.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
source $::env(SCRIPTS_DIR)/openroad/common/resizer.tcl

read_current_odb
set_propagated_clock [all_clocks]
set_dont_touch_objects
source $::env(SCRIPTS_DIR)/openroad/common/set_rc.tcl
source $::env(SCRIPTS_DIR)/openroad/common/grt.tcl
estimate_parasitics -global_routing

if {![info exists ::env(RSZ_PROBE_NET)]} { set ::env(RSZ_PROBE_NET) {tile1.u_tile.dbg_ir[9]} }
if {![info exists ::env(RSZ_PROBE_MARGINS)]} { set ::env(RSZ_PROBE_MARGINS) "40 60" }
set net_name $::env(RSZ_PROBE_NET)
proc probe_report {tag} {
    global net_name
    puts "RSZ_PROBE ==== $tag"
    # brackets in the name are literal, not a glob class
    set pat [string map {[ \\[ ] \\]} $net_name]
    foreach c [split $::env(STA_CORNERS) " "] {
        puts "RSZ_PROBE corner $c"
        report_net -corner $c -digits 4 [get_nets $pat]
    }
    report_check_types -max_capacitance -violators
}

probe_report "after GRT, before repair_design"
foreach margin [split $::env(RSZ_PROBE_MARGINS) " "] {
    log_cmd repair_design -verbose -max_wire_length $::env(GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH) \
        -slew_margin $::env(GRT_DESIGN_REPAIR_MAX_SLEW_PCT) -cap_margin $margin
    probe_report "after repair_design -cap_margin $margin"
}
