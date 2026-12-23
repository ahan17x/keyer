// REVIEW sketch (review/p3/e_top2): names for the two additions sized in REVIEW.md 3e.
// In the chip these would be rows of tools/keyer_s0_isa.py, not a second header.
`ifndef KEYER_S0_ISA_TOP2_VH
`define KEYER_S0_ISA_TOP2_VH

// A. tick-timed pin writes: SET CLR WRC (major C) with the T bit set wait as
//    WAITD k does, k = 1 + the K field; OUTR (major D) with the W bit set, k = 1
`define KEYER_S0_PIN_K_MSB 6
`define KEYER_S0_PIN_K_LSB 5
`define KEYER_S0_PINR_WBIT 5

// B. pin shifts (major D); the W bit makes the wait-one-tick form
`define KEYER_S0_SHLO    3'd2  // major D: C = rd[15]; rd <<= 1; pinwrite(p, C)
`define KEYER_S0_SHRO    3'd3  // major D: C = rd[0]; rd >>= 1; pinwrite(p, C)
`define KEYER_S0_SHLI    3'd4  // major D: rd = {rd[14:0], level[p]}; C = old rd[15]
`define KEYER_S0_SHRI    3'd5  // major D: rd = {level[p], rd[15:1]}; C = old rd[0]

`endif
