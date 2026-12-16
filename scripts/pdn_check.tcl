# OpenROAD side of scripts/pdn_check.py (D-067). Run in LibreLane's image:
#   openroad -exit -no_splash scripts/pdn_check.tcl
# with the environment
#   PDN_CHECK_ODB   the run's final ODB (read only)
#   PDN_CHECK_MODE  check: print every macro instance and run PSM's
#                         check_power_grid on VPWR and VGND (pass 1)
#                   swap:  read PDN_CHECK_LEF (each macro LEF without the
#                         waived OBS rectangles; a list, as PDN_CHECK_MACRO)
#                         as new libraries, swap every instance of each
#                         PDN_CHECK_MACRO to its copy and write
#                         PDN_CHECK_OUT (pass 2's input; nothing else changes)
#                   break: as swap, then delete one via of VPWR's special
#                         wiring (the check's own test: pass 2 must fail)
read_db $::env(PDN_CHECK_ODB)
set block [ord::get_db_block]
set dbu [$block getDefUnits]

proc um {v} { return [format %.4f [expr {double($v) / $::dbu}]] }

switch $::env(PDN_CHECK_MODE) {
    check {
        foreach inst [$block getInsts] {
            set m [$inst getMaster]
            if {[$m getType] eq "BLOCK"} {
                set loc [$inst getLocation]
                puts "MACRO_INST [$inst getName] [$m getName] [um [lindex $loc 0]] [um [lindex $loc 1]] [$inst getOrient]"
            }
        }
        foreach net {VPWR VGND} {
            if {[catch {check_power_grid -net $net -error_file $::env(PDN_CHECK_DIR)/$net-psm.rpt} err]} {
                puts "PDN_CHECK check_power_grid $net: $err"
            } else {
                puts "PDN_CHECK check_power_grid $net: no error"
            }
        }
    }
    swap - break {
        # PDN_CHECK_MACRO and PDN_CHECK_LEF are lists in the same order, one
        # entry per SRAM type (the hybrid of D-083 has two)
        if {[llength $::env(PDN_CHECK_MACRO)] != [llength $::env(PDN_CHECK_LEF)]} {
            error "PDN_CHECK: one stripped LEF per macro"
        }
        foreach macro $::env(PDN_CHECK_MACRO) lef $::env(PDN_CHECK_LEF) {
            read_lef -library $lef
            set lib [[ord::get_db] findLib [file rootname [file tail $lef]]]
            if {$lib eq "NULL" || $lib eq ""} { error "PDN_CHECK: the stripped LEF $lef did not load as a library" }
            set new [$lib findMaster $macro]
            if {$new eq "NULL" || $new eq ""} { error "PDN_CHECK: $macro not in the stripped LEF" }
            set n 0
            foreach inst [$block getInsts] {
                if {[[$inst getMaster] getName] eq $macro} {
                    if {![$inst swapMaster $new]} { error "PDN_CHECK: swapMaster failed on [$inst getName]" }
                    incr n
                }
            }
            puts "PDN_CHECK swapped $n instances of $macro to the stripped LEF"
            if {$n == 0} { error "PDN_CHECK: no instance of $macro" }
        }
        if {$::env(PDN_CHECK_MODE) eq "break"} {
            # cut one standard-cell row's VPWR rail off the grid: delete
            # every via that touches the Metal1 rail nearest the die's middle
            set boxes {}
            foreach sw [[$block findNet VPWR] getSWires] { lappend boxes {*}[$sw getWires] }
            set ymid [expr {([[$block getDieArea] yMin] + [[$block getDieArea] yMax]) / 2}]
            set rail ""; set best 1e18
            foreach b $boxes {
                if {![$b isVia] && [[$b getTechLayer] getName] eq "Metal1"} {
                    set d [expr {abs(([$b yMin] + [$b yMax]) / 2 - $ymid)}]
                    if {$d < $best} { set best $d; set rail $b }
                }
            }
            if {$rail eq ""} { error "PDN_CHECK: no VPWR Metal1 rail" }
            set cut 0
            foreach b $boxes {
                if {[$b isVia] && [$b xMax] > [$rail xMin] && [$b xMin] < [$rail xMax] &&
                    [$b yMax] > [$rail yMin] && [$b yMin] < [$rail yMax]} {
                    odb::dbSBox_destroy $b
                    incr cut
                }
            }
            puts "PDN_CHECK break: the VPWR rail at y [um [$rail yMin]] to [um [$rail yMax]] cut off ($cut vias deleted)"
            if {$cut == 0} { error "PDN_CHECK: no via on the rail" }
        }
        write_db $::env(PDN_CHECK_OUT)
    }
    default { error "PDN_CHECK_MODE must be check, swap or break" }
}
