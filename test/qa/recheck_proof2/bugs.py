"""QA's bugs against the 43 timing tasks of branch proof2 (2026-12-28).
name: (file, old text, new text, tasks to try first, what breaks[, tile kind]),
as in proof2's own bugs_rounds.py. File `isa` is the generated header
keyer_isa.vh, which rt.py edits as the frozen text is read.

SPDX-License-Identifier: Apache-2.0
"""
T5 = "keyer_"
UO = "assign uo_out = {uo_fw[7:2], irq, miso};"
R = {"r1": {
    # clocks: the wrong edge, a gated clock
    "sync_negedge": ("pins", ("sync1 <= 16'd0; sync2 <= 16'd0;", "            sync1  <= {ui_in, uio_in};\n", "    reg [7:0] uo_d1, uo_d2;"),
                     ("sync2 <= 16'd0;", "", "    always @(negedge clk) sync1 <= !rst_n ? 16'd0 : {ui_in, uio_in};\n    reg [7:0] uo_d1, uo_d2;"),
                     ["pins_X", "tile_P"], "the first synchroniser flop takes the pads on the falling edge: a level can be a cycle early"),
    "clk_pins_inv": ("tile", "u_pins (\n        .clk (clk),", "u_pins (\n        .clk (~clk),", ["tile_P"],
                     "the pin unit runs on the falling edge: every pin edge moves by half a cycle"),
    "clk_ser_gate": ("tile", "u_ser (\n        .clk (clk),", "u_ser (\n        .clk (clk & ~cap_active),", ["tile_R", "tile_U"],
                     "the serializer's clock stops while a capture is armed: a frame stands still"),
    "clk_tile_inv": ("tt_um_ahan17x_keyer", ".clk     (clk), \\", ".clk     (~clk), \\", ["chip_T"],
                     "every tile runs on the falling edge, the crossbar and front end on the rising one"),
    # during reset
    "rst_pads": ("keyer_xbar", "assign uio_oe[p]  = thru | (", "assign uio_oe[p]  = ~rst_n | thru | (", ["chip_T"],
                 "the chip drives all eight bidirectional pads low while it is in reset"),
    "rst_irq": ("tile", UO, "assign uo_out = {uo_fw[7:2], irq | ~rst_n, miso};", ["tile_M", "tile_P"], "IRQ is raised for as long as the chip is in reset"),
    "rst_mem": ("tile", "(host_imem_we | cr_mem_we),", "(host_imem_we | cr_mem_we | ~rst_n),", ["tile_U"],
                "a reset writes 0 over the first word of the program (3.1: contents are preserved)"),
    # the macro's other pins
    "bist_write": ("imem", ".A_BIST_EN  (1'b0)", ".A_BIST_EN  (we)", ["tile_U"], "the macro is in BIST mode in every write cycle: no program word is ever written"),
    "dly_low": ("imem", ".A_DLY      (1'b1)", ".A_DLY      (1'b0)", ["tile_U"], "the macro's delay pin is tied the wrong way"),
    # which module, which encoding, which text
    "tile_kind": ("tt_um_ahan17x_keyer", "(MEM512[K] ? 2 : 1)", "(MEM512[K] ? 1 : 2)", ["chip_T"], "tile 0 has 256 words and tiles 1 and 2 have 512"),
    "isa_setclr": ("isa", ("`define KEYER_SET     4'd0", "`define KEYER_CLR     4'd1"), ("`define KEYER_SET     4'd1", "`define KEYER_CLR     4'd0"),
                   ["tile_P", "tile_W"], "the opcodes of SET and CLR are exchanged in the header: SET drives low"),
    "isa_wt01": ("isa", ("`define KEYER_WT0     4'd", "`define KEYER_WT1     4'd"), ("`define KEYER_WT1     4'd", "`define KEYER_WT0     4'd"),
                 ["tile_P", "core_C"], "the opcodes of WT0 and WT1 are exchanged in the header"),
    "synth_only": ("tile", UO, "`ifdef FORMAL\n    " + UO + "\n`else\n    reg [5:0] qa_q; always @(posedge clk) qa_q <= uo_fw[7:2];\n"
                   "    assign uo_out = {qa_q, irq, miso};\n`endif", ["tile_P"], "uo2 to uo7 are a cycle late in the chip that is built, not in the text the proofs read"),
    # a reset that comes from somewhere else
    "fifo_rst_other": ("tile", "u_inbox (\n                .clk (clk), .rst_n (rst_n),", "u_inbox (\n                .clk (clk), .rst_n (rst_n & ~rst_pulse[1-g]),",
                       ["tile_W"], "a soft reset empties the other thread's inbox too"),
    "ser_rst_run": ("tile", "u_ser (\n        .clk (clk), .rst_n (rst_n),", "u_ser (\n        .clk (clk), .rst_n (rst_n & ~run_we),", ["tile_R"],
                    "a host RUN write resets the serializer in mid-frame"),
    "cap_rst_soft": ("tile", "u_cr (\n        .clk (clk), .rst_n (rst_n),", "u_cr (\n        .clk (clk), .rst_n (rst_n & ~rst_pulse[0]),", ["tile_R"],
                     "a soft reset of thread 0 clears the capture set-up"),
    # the core's own state
    "halt_softrst": ("core", "lr[tp] <= 9'd0; fz[tp] <= 1'b0; fc[tp] <= 1'b0;\n                    delay", "halted[tp] <= 1'b0; lr[tp] <= 9'd0; fz[tp] <= 1'b0; fc[tp] <= 1'b0;\n                    delay",
                     ["core_old", "core_S"], "a soft reset clears the halted flag", T5),
    "start_clr_dly": ("core", "if (xo_pc[tp] & do_start) begin running[tp] <= 1'b1; halted[tp] <= 1'b0; end",
                      "if (xo_pc[tp] & do_start) begin running[tp] <= 1'b1; halted[tp] <= 1'b0; delay[tp] <= 8'd0; end", ["core_D"],
                      "START of a thread that is running begins its DELAY again"),
    "sett_zero": ("core", "prescale[tt] <= a_zero ? 16'd0 : a_dec;", "prescale[tt] <= a_dec;", ["core_V"], "SETT 0 leaves 65535 in the prescaler"),
    "timer_stops": ("core", "if (period[tt] != 16'd0) begin", "if (period[tt] != 16'd0 && running[tt]) begin", ["core_V"], "a thread's timer stands still while the thread is stopped"),
    # the host
    "irqen_second": ("host", "R_IRQEN:   if (data_idx == 8'd0) irq_en", "R_IRQEN:   if (data_idx[7:1] == 7'd0) irq_en", ["tile_M"], "a second IRQEN byte overwrites the first"),
    "rd_latch": ("host", "if (imem_re_d) imem_rd_q <= imem_rdata;", "if (imem_re_d & ~csn_s[2]) imem_rd_q <= {imem_rdata[15:1], imem_rdata[0] & ~halted[0]};", ["tile_M"],
                 "bit 0 of a program word reads back 0 while thread 0 is halted"),
    "imem_rd_run": ("host", "&& rx_byte[6:0] == R_IMEM_DATA && imem_allowed)", "&& rx_byte[6:0] == R_IMEM_DATA)", ["tile_M"],
                    "the first word of a program read is fetched while a thread runs: it loses a slot"),
    # the pin unit and the engines
    "ser_od_old": ("pins", "ser_w = ser_pair & ~n_od;", "ser_w = ser_pair & ~od_mask;", ["pins_X"], "a serializer write overrides an OD of the same cycle"),
    "cap_4094": ("capture", "(cap_dt == 12'd4095)", "(cap_dt == 12'd4094)", ["cap_X"], "a quiet stretch is closed one cycle early"),
    "addr_carry": ("capture", "assign mem_addr  = (cap_wr ? cap_base : rep_base) + (cap_wr ? cap_w : rep_f);",
                   "assign mem_addr  = (cap_wr ? cap_base : rep_base) | (cap_wr ? cap_w : rep_f);", ["cap_X"], "base and index are ORed, not added"),
    "crc_residue": ("ser", "32'hDEBB20E3 : 32'h0000B001", "32'hDEBB20E3 : 32'h0000B000", ["ser_X"], "a good CRC-16 is never reported"),
    # the front end and the crossbar
    "front_ver": ("keyer_front", "FRONT_VERSION = 8'd2", "FRONT_VERSION = 8'd1", ["chip_T"], "MCID reports the older front end"),
    "pass_src3": ("keyer_xbar", "assign uo_out[p] = thru ? xs[pb[3:0]] ^ b", "assign uo_out[p] = thru ? xs[{1'b0, pb[2:0]}] ^ b", ["chip_T"], "uo pins can only pass pins 0 to 7"),
    "sck_gated": ("keyer_xbar", "ui_in[2] | ~sel[k], ui_in[1:0]}", "ui_in[2] | ~sel[k], ui_in[1], ui_in[0] & sel[k]}", ["chip_T"], "a tile that is not selected reads pin 8 as 0"),
}, "r2": {
    # the tiles' clock and enable at the top
    "clk_tile_sel": ("tt_um_ahan17x_keyer", ".clk     (clk), \\", ".clk     (clk & sel[K]), \\", ["chip_T"], "a tile that CORESEL does not select stands still"),
    "clk_tile_ena": ("tt_um_ahan17x_keyer", ".clk     (clk), \\", ".clk     (clk & ena), \\", ["chip_T"], "the tiles' clock is gated with ena"),
    "clk_tile1": ("tt_um_ahan17x_keyer", ".clk     (clk), \\", ".clk     (K == 1 ? ~clk : clk), \\", ["chip_T"], "tile 1 alone runs on the falling edge"),
    "clk_front_inv": ("tt_um_ahan17x_keyer", "u_front (\n        .clk (clk),", "u_front (\n        .clk (~clk),", ["chip_T"], "the front end runs on the falling edge"),
    "clk_sram_inv": ("imem", ".A_CLK      (clk)", ".A_CLK      (~clk)", ["tile_U"], "the program memory runs on the falling edge"),
    "rst_tile_ena": ("tt_um_ahan17x_keyer", ".rst_n   (rst_n)", ".rst_n   (rst_n & ena)", ["chip_T"], "ena low resets the tiles"),
    # during reset: the other pads and the host pins, at the chip and in the tile
    "rst_uo_pads": ("keyer_xbar", "assign uo_out[p] = thru ?", "assign uo_out[p] = ~rst_n ? 1'b1 : thru ?", ["chip_T"], "uo2 to uo7 are high while the chip is in reset"),
    "rst_uio_val": ("keyer_xbar", "assign uio_out[p] = thru ?", "assign uio_out[p] = ~rst_n ? 1'b1 : thru ?", ["chip_T"], "the pads' output values are 1 in reset (the enables stay 0)"),
    "rst_miso": ("keyer_xbar", "assign uo_out[0] = front_miso |", "assign uo_out[0] = ~rst_n | front_miso |", ["chip_T"], "MISO is high while the chip is in reset"),
    "rst_irq_chip": ("keyer_xbar", "assign uo_out[1] = |", "assign uo_out[1] = ~rst_n | |", ["chip_T"], "the chip's IRQ is high while it is in reset"),
    "rst_tile_uo": ("tile", UO, "assign uo_out = {uo_fw[7:2] | {6{~rst_n}}, irq, miso};", ["tile_P"], "a tile's uo2 to uo7 are high in reset"),
    "rst_tile_miso": ("tile", UO, "assign uo_out = {uo_fw[7:2], irq, miso | ~rst_n};", ["tile_M", "tile_P"], "a tile's MISO is high in reset"),
    "rst_xs_open": ("keyer_xbar", "if (!rst_n) begin xs1 <= 16'd0; xs <= 16'd0; end", "if (!rst_n) begin xs1 <= {ui_in, uio_in}; xs <= xs1; end", ["chip_T"],
                    "the pass-through flops are not cleared by reset"),
    # the program memory: writes nobody asked for, and the macro's own pins
    "rst_mem_last": ("tile", "(host_imem_we | cr_mem_we),", "(host_imem_we | cr_mem_we | (~rst_n & fetch_ok)),", ["tile_U"],
                     "the first cycle of a reset writes over the word that was being fetched"),
    "rst_mem_addr": ("tile", ("(host_imem_we | cr_mem_we),", "(host_access ? host_imem_addr :"), ("(host_imem_we | cr_mem_we | ~rst_n),", "(~rst_n ? {9{ui_in[0]}} : host_access ? host_imem_addr :"),
                     ["tile_U"], "a reset writes over word 0 or the last word, as SCK stands"),
    "live_mem": ("tile", "(host_imem_we | cr_mem_we),", "(host_imem_we | cr_mem_we | (halted[0] & halted[1] & ~fetch_ok & cap_active)),", ["tile_U"],
                 "control: the same stray write outside reset"),
    "bist_upper": ("imem", ".A_BIST_EN  (1'b0)", ".A_BIST_EN  (we & addr[7])", ["tile_U"], "BIST mode when the address is in an upper half: those words are never written"),
    "bist_zero": ("imem", ".A_BIST_EN  (1'b0)", ".A_BIST_EN  (we & (wdata == 16'd0))", ["tile_U"], "a word of 0 (NOP-like) is never written"),
    "bist_read": ("imem", ".A_BIST_EN  (1'b0)", ".A_BIST_EN  (~we)", ["tile_U"], "control: BIST mode in every read cycle"),
    "men_data": ("imem", ".A_MEN      (1'b1)", ".A_MEN      (~we | wdata[15])", ["tile_U"], "control: a word with bit 15 clear is not written"),
    # the header: another field each time
    "isa_startstop": ("isa", ("`define KEYER_START   4'd", "`define KEYER_STOP    4'd"), ("`define KEYER_STOP    4'd", "`define KEYER_START   4'd"),
                      ["core_E", "tile_W"], "the opcodes of START and STOP are exchanged"),
    "isa_ldi": ("isa", ("`define KEYER_MAJ_LDI   4'h", "`define KEYER_MAJ_LDIH  4'h"), ("`define KEYER_MAJ_LDIH  4'h", "`define KEYER_MAJ_LDI   4'h"),
                ["core_V"], "the major opcodes of LDI and LDIH are exchanged"),
    "isa_tbit": ("isa", "`define KEYER_PIN_TBIT  7", "`define KEYER_PIN_TBIT  6", ["core_C", "tile_P"], "the timeout bit of a pin wait is bit 6"),
    # which tile
    "all_512": ("tt_um_ahan17x_keyer", "(MEM512[K] ? 2 : 1)", "(MEM512[0] ? 2 : 1)", ["chip_T"], "every tile has 512 words (three large macros)"),
    "none_512": ("tt_um_ahan17x_keyer", "(MEM512[K] ? 2 : 1)", "1", ["chip_T"], "every tile has 256 words"),
    "tile_gone": ("tt_um_ahan17x_keyer", "case ((NCORES > K)", "case ((NCORES > K + 1)", ["chip_T"], "the last tile is not built"),
    # text the proofs read otherwise than synthesis does
    "synth_lr": ("core", "if (x_pc[tp] & lr_we) lr[tp] <= pc_inc;", "`ifdef FORMAL\n                if (x_pc[tp] & lr_we) lr[tp] <= pc_inc;\n`else\n"
                 "                if (x_pc[tp] & lr_we) lr[tp] <= pc_cur;\n`endif", ["core_E"], "CALL stores its own address in the chip that is built"),
    "synth_oe": ("tile", ".uio_out (uio_out), .uio_oe (uio_oe), .uo_out (uo_fw),", "`ifdef FORMAL\n        .uio_out (uio_out), .uio_oe (uio_oe),\n`else\n"
                 "        .uio_out (uio_oe), .uio_oe (uio_out),\n`endif\n        .uo_out (uo_fw),", ["tile_P"], "value and enable crossed in the chip that is built"),
    "synth_top": ("tt_um_ahan17x_keyer", ("`define KEYER_TILE_PORTS(K) \\", ".uio_in  (uio_in), \\"),
                  ("`ifdef FORMAL\n`define QA_UIO uio_in\n`else\n`define QA_UIO {uio_in[0], uio_in[1], uio_in[2], uio_in[3], uio_in[4], uio_in[5], uio_in[6], uio_in[7]}\n`endif\n`define KEYER_TILE_PORTS(K) \\", ".uio_in  (`QA_UIO), \\"),
                  ["chip_T"], "tile inputs in reverse order in the chip that is built"),
    "synth_xbar": ("keyer_xbar", "assign uo_out[1] = |uo_p[NCORES +: NCORES];", "`ifdef SYNTHESIS\n    assign uo_out[1] = 1'b0;\n`else\n    assign uo_out[1] = |uo_p[NCORES +: NCORES];\n`endif",
                   ["chip_T"], "control: IRQ is dead in the chip that is built (the crossbar is read as synthesis reads it)"),
}}
