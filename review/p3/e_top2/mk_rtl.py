#!/usr/bin/env python3
"""review/p3/e_top2/mk_rtl.py: regenerate the RTL sketches of candidate 3e from the frozen
sources (git show keyer-s5:src/...).

  rtl/A/   tick-timed pin writes  SETW CLRW WRCW p, k  and  OUTRW p, rs
  rtl/B/   pin shifts             SHLO SHRO p, r / SHLI SHRI r, p, each with a wait-one-tick form
  rtl/AB/  both

Each directory gets keyer_core.v (tile 0's core) and keyer_s0_core.v (the core of tiles 1
and 2), the header of new names each includes beside the frozen keyer_isa.vh, and the
diff against the frozen file (*.patch). Every edit is an exact textual replacement that
must match once, so a change in the frozen file makes this script fail instead of
producing something else. The generated files are checked in; this script is their
definition. The s0 core takes the same edits with the KEYER_S0_ prefix.

The new names live in keyer_isa_top2.vh only because this is a sketch: in the chip they
would be rows of tools/keyer_isa.py and the header would be regenerated (CLAUDE.md, "one
encoding table")."""
import os, subprocess, sys, difflib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
REF = os.environ.get('REF', 'keyer-s5')

HDR = '''// REVIEW sketch (review/p3/e_top2): names for the two additions sized in REVIEW.md 3e.
// In the chip these would be rows of tools/keyer_isa.py, not a second header.
`ifndef KEYER_ISA_TOP2_VH
`define KEYER_ISA_TOP2_VH

// A. tick-timed pin writes: SET CLR WRC (major C) with the T bit set wait as
//    WAITD k does, k = 1 + the K field; OUTR (major D) with the W bit set, k = 1
`define KEYER_PIN_K_MSB 6
`define KEYER_PIN_K_LSB 5
`define KEYER_PINR_WBIT 5

// B. pin shifts (major D); the W bit makes the wait-one-tick form
`define KEYER_SHLO    3'd2  // major D: C = rd[15]; rd <<= 1; pinwrite(p, C)
`define KEYER_SHRO    3'd3  // major D: C = rd[0]; rd >>= 1; pinwrite(p, C)
`define KEYER_SHLI    3'd4  // major D: rd = {rd[14:0], level[p]}; C = old rd[15]
`define KEYER_SHRI    3'd5  // major D: rd = {level[p], rd[15:1]}; C = old rd[0]

`endif
'''

E_INC = ('`include "keyer_isa.vh"\n',
         '`include "keyer_isa.vh"\n`include "keyer_isa_top2.vh"\n')

TM_OLD = '''    wire [15:0] tm_sum     = tm_base + {8'd0, imm8};
    wire [7:0]  tm_k       = tm_misc ? imm8 : 8'd0;
'''
# A and AB: k = 1 + K in major PIN, 1 in major PINR
TM_A = '''    // REVIEW sketch, tick-timed forms. tw_k is their k: 1 + the K field in major PIN
    // (SETW CLRW WRCW), 1 in major PINR. Only SETD, WAITD and the tick-timed forms
    // write DEADLINE, so the addend needs the major alone. tm_k, the K of the
    // completion test: in major PINR nothing but a tick-timed form reads tm_reached;
    // in major PIN only the timeout forms of the pin waits (K = 0) and the
    // tick-timed writes (K = k) do. So the decode in front of the compressor is
    // the major and "is a pin wait", not the whole sub-opcode and the T bit.
    wire        tm_pinr    = (maj == `KEYER_MAJ_PINR);
    wire        tm_pin     = (maj == `KEYER_MAJ_PIN);
    wire        tm_pinwt   = (ir[11:8] == `KEYER_WT0) | (ir[11:8] == `KEYER_WT1) |
                             (ir[11:8] == `KEYER_WTR) | (ir[11:8] == `KEYER_WTF);
    wire [2:0]  tw_k       = tm_pinr ? 3'd1
                                     : {1'b0, ir[`KEYER_PIN_K_MSB:`KEYER_PIN_K_LSB]} + 3'd1;
    wire [7:0]  tm_addend  = tm_misc ? imm8 : {5'd0, tw_k};
    wire [15:0] tm_sum     = tm_base + {8'd0, tm_addend};
    wire [7:0]  tm_k       = tm_misc ? imm8
                           : (tm_pinr | (tm_pin & ~tm_pinwt)) ? {5'd0, tw_k} : 8'd0;
'''
# B alone: only major PINR has tick-timed forms, always with k = 1
TM_B = '''    // REVIEW sketch, tick-timed forms of the pin shifts: k = 1. Only SETD, WAITD
    // and the tick-timed forms write DEADLINE, so the addend needs the major alone;
    // in major PINR nothing but a tick-timed form reads tm_reached, so K = 1 there.
    wire        tm_pinr    = (maj == `KEYER_MAJ_PINR);
    wire [7:0]  tm_addend  = tm_misc ? imm8 : 8'd1;
    wire [15:0] tm_sum     = tm_base + {8'd0, tm_addend};
    wire [7:0]  tm_k       = tm_misc ? imm8 : {7'd0, tm_pinr};
'''

E_DECL = ('''    reg        is_wait, wait_base, wait_tmo;
''', '''    reg        is_wait, wait_base, wait_tmo;
    reg        tw;                       // REVIEW sketch: a tick-timed form
''')
E_DFLT = ('''        is_wait = 1'b0; wait_base = 1'b0; wait_tmo = 1'b0;
''', '''        is_wait = 1'b0; wait_base = 1'b0; wait_tmo = 1'b0;
        tw = 1'b0;
''')

PIN_OLD = [
    "                `KEYER_SET:  begin pin_valid = 1'b1; pin_op = 3'd0; pin_data = 8'd1; end\n",
    "                `KEYER_CLR:  begin pin_valid = 1'b1; pin_op = 3'd0; pin_data = 8'd0; end\n",
    "                `KEYER_WRC:  begin pin_valid = 1'b1; pin_op = 3'd0; pin_data = {7'd0, C}; end\n",
]
PIN_A = [s.replace(" end\n", " tw = ir[`KEYER_PIN_TBIT]; end\n") for s in PIN_OLD]

OUTR_OLD = "                `KEYER_OUTR: begin pin_valid = 1'b1; pin_op = 3'd0; pin_data = {7'd0, A[0]}; end\n"
OUTR_A = OUTR_OLD.replace(" end\n", " tw = ir[`KEYER_PINR_WBIT]; end\n")
INR_OLD = "                `KEYER_INR:  begin wr_en = 1'b1; wr_val = {15'd0, lv}; z_we = 1'b1; z_val = ~lv; end\n"
SHIFTS = INR_OLD + '''                // REVIEW sketch, pin shifts: SHL / SHR with the bit shifted out also written
                // to the pin; RCL / RCR with the pin level in place of C as the bit shifted in
                `KEYER_SHLO: begin
                    wr_en = 1'b1; wr_val = {A[14:0], 1'b0}; z_we = 1'b1; z_val = (wr_val == 16'd0);
                    c_we = 1'b1; c_val = A[15];
                    pin_valid = 1'b1; pin_op = 3'd0; pin_data = {7'd0, A[15]};
                    tw = ir[`KEYER_PINR_WBIT];
                end
                `KEYER_SHRO: begin
                    wr_en = 1'b1; wr_val = {1'b0, A[15:1]}; z_we = 1'b1; z_val = (wr_val == 16'd0);
                    c_we = 1'b1; c_val = A[0];
                    pin_valid = 1'b1; pin_op = 3'd0; pin_data = {7'd0, A[0]};
                    tw = ir[`KEYER_PINR_WBIT];
                end
                `KEYER_SHLI: begin
                    wr_en = 1'b1; wr_val = {A[14:0], lv}; z_we = 1'b1; z_val = (wr_val == 16'd0);
                    c_we = 1'b1; c_val = A[15];
                    tw = ir[`KEYER_PINR_WBIT];
                end
                `KEYER_SHRI: begin
                    wr_en = 1'b1; wr_val = {lv, A[15:1]}; z_we = 1'b1; z_val = (wr_val == 16'd0);
                    c_we = 1'b1; c_val = A[0];
                    tw = ir[`KEYER_PINR_WBIT];
                end
'''

WAIT_OLD = '''        if (is_wait) begin
            done = wait_base | (wait_tmo & tm_reached);
            c_we = wait_tmo; c_val = ~wait_base;
        end
'''
WAIT_A = WAIT_OLD + '''
        // REVIEW sketch. A tick-timed pin write completes iff reached(NOW,
        // DEADLINE + k), as WAITD k does (6.2); then DEADLINE <= DEADLINE + k and
        // the pin is written in that slot. Blocked, nothing leaves the core (2.2).
        if (tw) begin
            done = tm_reached; dl_we = 1'b1;
            pin_valid = pin_valid & tm_reached;
        end
'''
WAIT_B = WAIT_OLD + '''
        // REVIEW sketch. A tick-timed form completes iff reached(NOW, DEADLINE + k),
        // as WAITD k does (6.2); then DEADLINE <= DEADLINE + k and its effects
        // happen in that slot. Blocked, nothing is written (2.2): the pin strobe,
        // and the register and Z writes, whose enables use "executes" (D1 below),
        // are gated here; C and the PC are written on "commits" already.
        if (tw) begin
            done = tm_reached; dl_we = 1'b1;
            pin_valid = pin_valid & tm_reached;
            wr_en = wr_en & tm_reached; z_we = z_we & tm_reached;
        end
'''

def edits(variant):
    a, b = 'A' in variant, 'B' in variant
    e = [E_INC, (TM_OLD, TM_A if a else TM_B), E_DECL, E_DFLT]
    if a:
        e += list(zip(PIN_OLD, PIN_A)) + [(OUTR_OLD, OUTR_A)]
    if b:
        e += [(INR_OLD, SHIFTS)]
    e += [(WAIT_OLD, WAIT_B if b else WAIT_A)]
    return e

def s0(text):
    return text.replace('KEYER_', 'KEYER_S0_').replace('keyer_isa', 'keyer_s0_isa')

def frozen(name):
    return subprocess.check_output(['git', '-C', ROOT, 'show', '%s:src/%s' % (REF, name)]).decode()

def main():
    for core, tr in (('keyer_core.v', lambda x: x), ('keyer_s0_core.v', s0)):
        src = frozen(core)
        for variant in ('A', 'B', 'AB'):
            out = src
            for old, new in edits(variant):
                old, new = tr(old), tr(new)
                assert out.count(old) == 1, (core, variant, old, out.count(old))
                out = out.replace(old, new)
            d = os.path.join(HERE, 'rtl', variant)
            os.makedirs(d, exist_ok=True)
            open(os.path.join(d, core), 'w').write(out)
            hname = tr('keyer_isa_top2.vh')
            open(os.path.join(d, hname), 'w').write(tr(HDR))
            diff = difflib.unified_diff(src.splitlines(True), out.splitlines(True),
                                        'a/src/' + core, 'b/src/' + core)
            open(os.path.join(d, core.replace('.v', '.patch')), 'w').write(''.join(diff))
            print('%-3s %-16s +%d lines' % (variant, core, out.count('\n') - src.count('\n')))

if __name__ == '__main__':
    main()
