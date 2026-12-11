# Test of the PSM waiver in src/pdn_cfg.tcl (DECISIONS D-055): the procs are
# cut out of that file and fed PSM error reports. real.rpt is the VPWR report
# of run 48849707575 (21-openroad-generatepdn/VPWR-grid-errors.rpt); the
# others are it altered by hand. Run: tclsh scripts/pdn_waiver_test/run.tcl
set here [file dirname [file normalize [info script]]]
set src [open [file join $here .. .. src pdn_cfg.tcl] r]
set text [read $src]; close $src
set a [string first "set ::keyer_psm_waived" $text]
set b [string first "# Wrap LibreLane" $text]
eval [string range $text $a [expr {$b - 1}]]
set fails 0
proc expect {name net file failed want} {
    set why [keyer_psm_verdict $net [file join $::here $file] $failed]
    set ok [expr {($why eq "") == ($want eq "pass")}]
    puts [format "%-6s %-28s %-5s %s" [expr {$ok ? "OK" : "WRONG"}] $name $want [lindex [split $why "\n"] 0]]
    if {!$ok} { incr ::fails }
}
expect "real report (attempt 2)"   VPWR real.rpt  1 pass
expect "no violations, check ok"   VPWR empty.rpt 0 pass
expect "fifth short"               VPWR fifth.rpt 1 fail
expect "one box moved"             VPWR moved.rpt 1 fail
expect "only three of the four"    VPWR three.rpt 1 fail
expect "other violation type"      VPWR type.rpt  1 fail
expect "other net in srcs"         VPWR net.rpt   1 fail
expect "same four on VGND"         VGND real.rpt  1 fail
expect "failed, empty report"      VPWR empty.rpt 1 fail
puts "wrong: $fails"
exit $fails
