# RM_IHPSG13_1P_512x16_c2_bm_bist

IHP foundry-provided 512 x 16 single-port SRAM macro with bit mask and BIST
(1024 bytes), the Keyer program memory from SEMANTICS 0.7 / ISA version 4
(DECISIONS D-071 stage 1, D-072; FACTS I10). Vendored so that the Tiny
Tapeout `gds` workflow hardens against a fixed copy. It replaces the
256 x 16 macro of SEMANTICS 0.6.1 (`macro/RM_IHPSG13_1P_256x16_c2_bm_bist/`).

## Source and licence

- Repository: <https://github.com/IHP-GmbH/IHP-Open-PDK>, branch `dev`,
  commit `5f23aff571cb29c668955e32656835bf797b6208` (2026-12-15), path
  `ihp-sg13g2/libs.ref/sg13g2_sram/{gds,lef,cdl,lib,verilog}/`.
- Licence: Apache-2.0 (the IHP Open PDK licence). These files are unmodified:
  each one's git blob hash equals the blob at that commit.
- sha256: `RM_IHPSG13_1P_512x16_c2_bm_bist.lef`
  `845c080938b5e9d1200774190430dad67eea7f1e209fb3094488614e70bb1c2c`,
  `RM_IHPSG13_1P_512x16_c2_bm_bist.gds`
  `478b0e29801c2c3d285c42b668a2e51f3326efc31c67793b77a5ee7c4ea11bf6`
  (FACTS I10 quotes their first eight digits).
- The cmos5l PDK carries no SRAM of its own: `ihp-sg13cmos5l/libs.ref/
  sg13cmos5l_sram` is a symlink to the SG13G2 macros (FACTS I8), so this is
  the SG13G2 macro re-exported. Macros may go on the CMOS5L shuttle (FACTS
  I9).

## Files

| File | What it is |
|---|---|
| `RM_IHPSG13_1P_512x16_c2_bm_bist.gds` | layout, streamed into the final GDS |
| `RM_IHPSG13_1P_512x16_c2_bm_bist.lef` | abstract: `SIZE 236.8 BY 191.34`, `CLASS BLOCK`, `SYMMETRY X Y R90` |
| `RM_IHPSG13_1P_512x16_c2_bm_bist.cdl` | transistor netlist, for LVS (blackboxed in Magic) |
| `RM_IHPSG13_1P_512x16_c2_bm_bist_{typ_1p20V_25C,fast_1p32V_m55C,slow_1p08V_125C}.lib` | timing corners |
| `RM_IHPSG13_1P_512x16_c2_bm_bist.v`, `RM_IHPSG13_1P_core_behavioral_bm_bist.v` | simulation model (wrapper + behavioural core); `test/Makefile` compiles both with `-DFUNCTIONAL` for the RTL and gate-level cocotb runs. The behavioural core is byte-identical to the one vendored with the 256 x 16 macro |

The port-only blackbox for synthesis and lint is `src/RM_IHPSG13_1P_512x16_c2_bm_bist.v`
(the `nl` entry of `MACROS` in `src/config.json`); it is not in `info.yaml`.

## Flow recipe

The same as the 256 x 16's (`macro/RM_IHPSG13_1P_256x16_c2_bm_bist/README.md`):
`src/config.json` (`MACROS`, `PDN_MACRO_CONNECTIONS`, `PDN_CFG`, the Magic
waivers and the `FP_PDN_V*` stripe keys), `src/pdn_cfg.tcl` and
`Project.ExtendPowerStripes` (D-061). Per FACTS I10 the 512 x 16 has the
256 x 16's pins at the same positions plus `A_ADDR[8]` and
`A_BIST_ADDR[8]`, the same width (236.8 um) and the same 57 Metal4 OBS
rectangles, so the stripe geometry is reused unchanged; only the height
differs (191.34 um against 118.78 um). The supply pins are the same three
(`VDD!`, `VDDARRAY!`, `VSS!`).
