<!-- Draft for TinyTapeout/ttihp-cmos5l-sram-example. Ahan posts it himself (D-067).
     Evidence: FACTS T23 to T26, docs/VERIFICATION.md layer 7. -->

# IR-drop report fails with PSM-0069 on LibreLane 3.1.0rc1 (`ttihp27a`): stripes over the SRAM's Metal4 OBS band

**Summary.** With `tt-gds-action@ttihp27a` (LibreLane 3.1.0rc1), the
example's power-grid recipe (`Project.ExtendPowerStripes` after
`OpenROAD.GeneratePDN`) no longer passes `OpenROAD.IRDropReport`. The
README's post-hardening check ("the IR drop report ... must say that all
shapes on VPWR and VGND are connected") then can't be met. The cause looks
like the macro's LEF abstract, not real metal.

**Reproduced on the example itself.** We took the final ODB from this
repository's run 42110088562 (commit 15ac9bc856, hardened with LibreLane
3.1.0.dev4, where the IR-drop report said "All shapes on net VPWR are
connected"). We ran `check_power_grid -net VPWR` / `-net VGND` on it in
`ghcr.io/librelane/librelane:3.1.0rc1`, the image `ttihp27a` pulls:

```
[WARNING PSM-0043] Shorted shape on net VPWR to instance sram at (7.620um, 77.355um) - (10.430um, 83.475um), layer: Metal4.
... (nine in all, x = 7.62 to 235.90 um, all at y = 77.355 to 83.475 um)
[ERROR PSM-0069] Check connectivity failed on VPWR.
[INFO PSM-0040] All shapes on net VGND are connected.
```

Our own design (same macro and recipe, one or two instances) fails the same
way in a full `ttihp27a` run: `OpenROAD.IRDropReport` stops with PSM-0069.

**Why.** OpenROAD v26.4.post5 (in 3.1.0rc1) treats a fixed instance's LEF
obstructions, minus its own pins, as metal that a supply shape may not
touch (`IRSolver::getMasterObstructions`, `ir_short.cpp`). At the
VDD!/VDDARRAY! split, `RM_IHPSG13_1P_256x16_c2_bm_bist.lef` has a Metal4
OBS band (local y 39.085 to 45.205 um: `RECT 0 39.085 9.62 45.205` and
eight more). Every stripe that ExtendPowerStripes runs across the array
crosses it. Each of the nine shorts lies wholly inside one of those
rectangles (FS placement at y = 3.78 maps local 39.085..45.205 to die
77.355..83.475).

The macro's GDS has **no Metal4 in any of the LEF's 57 Metal4 OBS
rectangles**. GDS layer 50 is Metal4 (datatype 2 covers all 56 Metal4 pin
rectangles of the LEF), and a boolean AND of each OBS rectangle with layer
50 is empty. So the "short" exists in the abstract only; LVS and the
KLayout DRC of the precheck, which read the GDS, are clean. The LEF is
byte-identical to the PDK's (`ihp-sg13g2/libs.ref/sg13g2_sram/lef`,
sha256 `bea0d602…`, at IHP-Open-PDK `e73adb4` and `89d42ee`). The same
OBS also explains the Metal4 "illegal overlaps" your `config.json` notes
for Magic.

**What we do meanwhile.** We keep `RUN_IRDROP_REPORT` off and, after each
run, run PSM ourselves. Pass 1 classifies every short: it must be a supply
net on Metal4, wholly inside one of the SRAM instance's GDS-empty OBS
rectangles, with nothing unconnected. Pass 2 runs LibreLane's own
`OpenROAD.IRDropReport` on a scratch ODB whose SRAM instances use a LEF
copy without exactly those rectangles; it must report all shapes
connected on both nets. A cut VPWR rail must fail pass 2. Nothing we
deliver uses the modified LEF. Happy to share the scripts.

**Questions.**
1. Is a clean IR-drop report expected for SRAM designs on `ttihp27a`, or is
   PSM-0069 on these OBS shorts acceptable for submission if LVS and
   precheck pass?
2. Would a LEF without the Metal4 OBS band (the GDS has no Metal4 there)
   be the intended fix, upstream in the PDK, given the FAQ's "don't edit
   only the LEF"?

Versions: `tt-gds-action@ttihp27a`, LibreLane 3.1.0rc1, OpenROAD
v26.4.post5, IHP-Open-PDK `e73adb4` (ihp-sg13cmos5l).
