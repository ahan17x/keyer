#!/usr/bin/env python3
"""review/p1/mkideas.py: regenerate the scratch RTL of every idea under review/p1/rtl/<idea>/
from the frozen sources (git show keyer-s5:src/...). Each edit is an exact textual
replacement that must match the stated number of times, so a change in the frozen file
makes the script fail instead of producing something else. The generated files are
checked in; this script is their definition."""
import os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, '..', '..')
def frozen(f): return subprocess.check_output(['git', '-C', ROOT, 'show', 'keyer-s5:src/' + f]).decode()
def sub(s, old, new, n=1):
    assert s.count(old) == n, (old, s.count(old), n)
    return s.replace(old, new)
def emit(idea, f, s):
    d = os.path.join(HERE, 'rtl', idea); os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f)
    if not (os.path.exists(p) and open(p).read() == s): open(p, 'w').write(s)
def variants():   # (file prefix, macro prefix) of the 512-word tile and the keyer-s0 tile
    return (('keyer_', 'KEYER_'), ('keyer_s0_', 'KEYER_S0_'))

# ---- fifo_mem2reg: the FIFO storage as plain registers (no memory inference) -------------
def fifo_mem2reg(s):
    return sub(s, '    reg [WIDTH-1:0] mem [0:DEPTH-1];',
                  '    (* mem2reg *) reg [WIDTH-1:0] mem [0:DEPTH-1];   // review: no inferred read port, no read-pointer copy')

# ---- alu_share: one 17-bit adder for ADD SUB CMP ADC SBC INC ADDI CMPI; NEG from A - 1 ----
def alu_share(s, K):
    s = sub(s, "    wire        a_zero = (A == 16'd0);\n", """    wire        a_zero = (A == 16'd0);

    // review idea alu_share: the adder of ADD SUB CMP ADC SBC (ALU2), INC (ALU1), ADDI and
    // CMPI. al_sum = A + (operand ^ sub) + carry-in over 17 bits, so bit 16 is the carry
    // of an addition and the borrow of a subtraction, as in the frozen arms. The controls
    // are only read by the arms that use al_sum, so they are decoded as don't-care
    // elsewhere. NEG is ~(A - 1) = -A, from the decrementer DEC and DJNZ already have.
    wire        al_2    = (maj == `KMAJ_ALU2);
    wire        al_1    = (maj == `KMAJ_ALU1);
    wire        al_addi = (maj == `KMAJ_ADDI);
    wire        al_f_s  = (ir[5:2] == `KSUB) | (ir[5:2] == `KCMP) | (ir[5:2] == `KSBC);
    wire        al_sub  = al_2 ? al_f_s : ~(al_1 | al_addi);          // CMPI subtracts
    wire [15:0] al_op   = al_2 ? B : ({16{~al_1}} & {{8{ir[7] & al_addi}}, imm8});
    wire        al_cin  = al_2 ? ((ir[5:2] == `KADC) ? C : (ir[5:2] == `KSBC) ? ~C : al_f_s)
                               : (al_1 | al_sub);
    wire [16:0] al_sum  = {1'b0, A} + ({1'b0, al_op} ^ {17{al_sub}}) + {16'd0, al_cin};
""".replace('`K', '`' + K))
    for old in ("sum = {1'b0, A} + {1'b0, B};", "sum = {1'b0, A} + {1'b0, B} + {16'd0, C};",
                "sum = {1'b0, A} - {1'b0, B} - {16'd0, C};", "sum = {1'b0, A} + 17'd1;",
                "sum = {1'b0, A} + {1'b0, simm8};", "sum = {1'b0, A} - {9'd0, imm8};"):
        s = sub(s, old, 'sum = al_sum;')
    s = sub(s, "sum = {1'b0, A} - {1'b0, B};", 'sum = al_sum;', 2)        # SUB and CMP
    s = sub(s, "wr_val = 16'd0 - A;", 'wr_val = ~a_dec;')
    return s

# ---- pcrel_share: one adder for the three PC-relative targets ------------------------------
def pcrel_share(s, K, w):
    if w == 9:
        s = sub(s, "    wire [8:0] pc_rel8 = pc_inc + {ir[7], imm8};\n    wire [8:0] pc_rel6 = pc_inc + {{3{ir[5]}}, ir[5:0]};\n    wire [8:0] pc_rel5 = pc_inc + {{4{ir[4]}}, ir[4:0]};\n",
"""    // review idea pcrel_share: one adder; the offset is chosen by the major opcode
    // (BCC off8, BPIN off6, otherwise DJNZ's off5), each arm reads the one it selects
    wire [8:0] pc_off  = (maj == `KMAJ_BCC)  ? {ir[7], imm8} :
                         (maj == `KMAJ_BPIN) ? {{3{ir[5]}}, ir[5:0]} : {{4{ir[4]}}, ir[4:0]};
    wire [8:0] pc_rel  = pc_inc + pc_off;
    wire [8:0] pc_rel8 = pc_rel;
    wire [8:0] pc_rel6 = pc_rel;
    wire [8:0] pc_rel5 = pc_rel;
""".replace('`K', '`' + K))
    else:
        s = sub(s, "    wire [7:0] pc_rel8 = pc_inc + imm8;                     // sext(off8) wraps the same way\n    wire [7:0] pc_rel6 = pc_inc + {{2{ir[5]}}, ir[5:0]};\n    wire [7:0] pc_rel5 = pc_inc + {{3{ir[4]}}, ir[4:0]};\n",
"""    // review idea pcrel_share: one adder; the offset is chosen by the major opcode
    // (BCC off8, BPIN off6, otherwise DJNZ's off5), each arm reads the one it selects
    wire [7:0] pc_off  = (maj == `KMAJ_BCC)  ? imm8 :
                         (maj == `KMAJ_BPIN) ? {{2{ir[5]}}, ir[5:0]} : {{3{ir[4]}}, ir[4:0]};
    wire [7:0] pc_rel  = pc_inc + pc_off;
    wire [7:0] pc_rel8 = pc_rel;
    wire [7:0] pc_rel6 = pc_rel;
    wire [7:0] pc_rel5 = pc_rel;
""".replace('`K', '`' + K))
    return s

# ---- zdet_share: one zero detector on the result bus instead of one per case arm ----------
def zdet_share(s, K):
    # every arm that sets z_val = (wr_val == 0) or an equal expression takes the shared one;
    # CMPI puts its difference on wr_val (wr_en stays 0, so nothing is written)
    s = sub(s, "            z_val = (wr_val == 16'd0);\n", "            z_res = 1'b1;\n", 2)
    s = sub(s, "z_we = 1'b1; z_val = (wr_val == 16'd0);", "z_we = 1'b1; z_res = 1'b1;", 4)
    s = sub(s, "z_we = 1'b1; z_val = (sum[15:0] == 16'd0);", "wr_val = sum[15:0]; z_we = 1'b1; z_res = 1'b1;")
    s = sub(s, "z_we = 1'b1; z_val = (level[7:0] == 8'd0);", "z_we = 1'b1; z_res = 1'b1;")
    s = sub(s, "z_we = 1'b1; z_val = (level[15:0] == 16'd0);", "z_we = 1'b1; z_res = 1'b1;")
    s = sub(s, "    reg        z_we, z_val, c_we, c_val;\n", "    reg        z_we, z_val, c_we, c_val;\n    reg        z_res;                    // review idea zdet_share: Z is (wr_val == 0)\n")
    s = sub(s, "        z_we = 1'b0; z_val = 1'b0; c_we = 1'b0; c_val = 1'b0;\n", "        z_we = 1'b0; z_val = 1'b0; c_we = 1'b0; c_val = 1'b0; z_res = 1'b0;\n")
    s = sub(s, "        // Blocking waits (7.2-7.4).", "        if (z_res) z_val = (wr_val == 16'd0);\n\n        // Blocking waits (7.2-7.4).")
    return s

# ---- ser_reload: the mode-2 reload from T - 1, one adder instead of two (512-word tile only)
def ser_reload(s):
    s = sub(s, "    wire [15:0] t_m1     = T - 16'd1;                       // T - 1\n",
               "    wire [16:0] t_m1x    = {1'b0, T} - 17'd1;               // review: T - 1 with its borrow (T = 0)\n    wire [15:0] t_m1     = t_m1x[15:0];                     // T - 1\n")
    s = sub(s, "    wire [15:0] t_15m2   = T + t_half_p + {15'h7FFF, T[0]};\n",
               "    // review idea ser_reload: (T - 1) >> 1 = (T >> 1) - 1 + (T & 1) for T > 0, and with\n    // the borrow shifted in also for T = 0, so T + (T >> 1) - 2 + (T & 1) is one addition\n    wire [15:0] t_15m2   = t_m1 + {t_m1x[16], t_m1[15:1]};\n")
    return s

# ---- fifo_muxtree: as fifo_mem2reg, with the read written as a binary mux tree --------------
# (mem2reg alone leaves the read as a decoded AND-OR; a delay-oriented mapping makes that
# larger than the mux4 tree the inferred memory gets)
def fifo_muxtree(s):
    s = fifo_mem2reg(s)
    s = sub(s, "    assign rd_data = mem[rd_ptr[AW-1:0]];\n",
"""    // review idea fifo_muxtree: level lv of the tree selects on rd_ptr[lv]
    reg [WIDTH*DEPTH-1:0] rt;
    integer lv, k;
    always @(*) begin
        for (k = 0; k < DEPTH; k = k + 1) rt[WIDTH*k +: WIDTH] = mem[k];
        for (lv = 0; lv < AW; lv = lv + 1)
            for (k = 0; k < (DEPTH >> (lv + 1)); k = k + 1)
                rt[WIDTH*k +: WIDTH] = rd_ptr[lv] ? rt[WIDTH*(2*k+1) +: WIDTH] : rt[WIDTH*(2*k) +: WIDTH];
    end
    assign rd_data = rt[WIDTH-1:0];
""")
    return s

for pre, K in variants():
    emit('fifo_muxtree', pre + 'fifo.v', fifo_muxtree(frozen(pre + 'fifo.v')))
    emit('fifo_mem2reg', pre + 'fifo.v', fifo_mem2reg(frozen(pre + 'fifo.v')))
    core = frozen(pre + 'core.v'); w = 9 if pre == 'keyer_' else 8
    emit('alu_share', pre + 'core.v', alu_share(core, K))
    emit('pcrel_share', pre + 'core.v', pcrel_share(core, K, w))
    emit('zdet_share', pre + 'core.v', zdet_share(core, K))
    emit('all', pre + 'core.v', zdet_share(pcrel_share(alu_share(core, K), K, w), K))
    emit('all', pre + 'fifo.v', fifo_mem2reg(frozen(pre + 'fifo.v')))
    # best: the ideas that are proven and save area (zdet_share does not)
    emit('best', pre + 'core.v', pcrel_share(alu_share(core, K), K, w))
    emit('best', pre + 'fifo.v', fifo_mem2reg(frozen(pre + 'fifo.v')))
    # core_share: the three core datapath ideas together, nothing else
    emit('core_share', pre + 'core.v', zdet_share(pcrel_share(alu_share(core, K), K, w), K))
emit('ser_reload', 'keyer_ser.v', ser_reload(frozen('keyer_ser.v')))
emit('all', 'keyer_ser.v', ser_reload(frozen('keyer_ser.v')))
emit('best', 'keyer_ser.v', ser_reload(frozen('keyer_ser.v')))
print('ideas written under', os.path.join(HERE, 'rtl'))
