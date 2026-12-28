// What the tile's program does in this cycle, decoded for tile_P, tile_U and
// tile_R from three things only: the word on the program memory's read port,
// the core's registers (core_view.sv) and the tile's own pins. Nothing here
// reads an output of the core's execute logic. A name like u_ser.cfg_we is
// the unit's own port or register, not the tile's net that should reach it:
// run.py declares it (Yosys hierconn) and flattens the model, so a wire
// crossed, inverted or delayed in the tile's port list is seen.
`include "keyer_isa.vh"
`ifdef Q_S0
    localparam PW = 8;
`else
    localparam PW = 9;
`endif
    reg r_pv = 1'b0;
    always @(posedge clk) r_pv <= 1'b1;
    always @(*) if (!r_pv) assume(!rst_n);
    wire r_ok = r_pv && rst_n;

    // SEMANTICS 1: cycle 0 is thread 0's; 2.1: which fetches are valid
    reg r_t, r_fv;
    wire r_used = u_host.imem_we || u_host.imem_re || u_cr.mem_we || u_cr.mem_re;
    always @(posedge clk) begin
        r_t  <= rst_n && !r_t;
        r_fv <= rst_n && !r_used;
    end
    wire [15:0] w = u_imem.rdata;
    wire        x = r_fv && u_core.running[r_t];               // executes (2.1)

    // 5.1, 5.2: the pads two and four cycles ago; the tile's own uo now and
    // two cycles ago. All 0 for the first cycles after a reset.
    wire [15:0] r_pad = {ui_in, uio_in};
    reg  [15:0] r_p1, r_p2, r_p3, r_p4;
    reg  [5:0]  r_u1, r_u2;
    always @(posedge clk)
        if (!rst_n) begin
            r_p1 <= 16'd0; r_p2 <= 16'd0; r_p3 <= 16'd0; r_p4 <= 16'd0; r_u1 <= 6'd0; r_u2 <= 6'd0;
        end else begin
            r_p1 <= r_pad; r_p2 <= r_p1; r_p3 <= r_p2; r_p4 <= r_p3; r_u1 <= uo_out[7:2]; r_u2 <= r_u1;
        end
    wire [23:0] r_lv  = {uo_out[7:2], 2'b00, r_p2};
    wire [23:0] r_lv2 = {r_u2, 2'b00, r_p4};
    wire [31:0] r_l1  = {8'd0, r_lv};
    wire [31:0] r_l2  = {8'd0, r_lv2};
    wire        lv    = r_l1[w[4:0]];
    wire        lv2   = r_l2[w[4:0]];

    // the slot owner's registers
    wire [127:0] r_rf  = r_t ? u_core.v_regs[255:128] : u_core.v_regs[127:0];
    wire [15:0]  rs    = r_rf[{w[11:9], 4'd0} +: 16];         // the operand at [11:9]
    wire         r_c   = u_core.v_c[r_t];
    wire [15:0]  r_now = r_t ? u_core.v_now[31:16] : u_core.v_now[15:0];
    wire [15:0]  r_dl  = r_t ? u_core.v_dl[31:16] : u_core.v_dl[15:0];
    wire [15:0]  r_df  = r_now - r_dl;
    wire         r_rch = !r_df[15];                            // reached(NOW, DEADLINE)
    wire [PW-1:0] r_pc = r_t ? u_core.v_pc[2*PW-1:PW] : u_core.v_pc[PW-1:0];

    // decode (12, 15.2, keyer_isa.vh)
    wire m_pin  = w[15:12] == `KEYER_MAJ_PIN;
    wire m_pinr = w[15:12] == `KEYER_MAJ_PINR;
    wire m_xf   = w[15:12] == `KEYER_MAJ_XFER;
    wire m_misc = w[15:12] == `KEYER_MAJ_MISC;
    wire [3:0] op = w[11:8];                                   // PIN, MISC
    wire [3:0] xo = w[8:5];                                    // XFER
    wire i_set  = m_pin && op == `KEYER_SET;
    wire i_clr  = m_pin && op == `KEYER_CLR;
    wire i_wrc  = m_pin && op == `KEYER_WRC;
    wire i_oen  = m_pin && op == `KEYER_OEN;
    wire i_oef  = m_pin && op == `KEYER_OEF;
    wire i_od   = m_pin && op == `KEYER_OD;
    wire i_pp   = m_pin && op == `KEYER_PP;
    wire i_wt0  = m_pin && op == `KEYER_WT0;
    wire i_wt1  = m_pin && op == `KEYER_WT1;
    wire i_wtr  = m_pin && op == `KEYER_WTR;
    wire i_wtf  = m_pin && op == `KEYER_WTF;
    wire i_outr = m_pinr && w[8:6] == `KEYER_OUTR;
    wire i_outb = m_xf && xo == `KEYER_OUTB;
    wire i_outoe = m_xf && xo == `KEYER_OUTOE;
    wire i_pushx = m_xf && xo == `KEYER_PUSH;
    wire i_popx  = m_xf && xo == `KEYER_POP;
    wire i_push = i_pushx || (m_xf && xo == `KEYER_PUSHNB);
    wire i_pop  = i_popx  || (m_xf && xo == `KEYER_POPNB);
    wire i_capc = m_xf && xo == `KEYER_CAPC;
    wire i_ser  = m_xf && xo == `KEYER_SER;
    wire [3:0] sg = w[`KEYER_SER_G_MSB:`KEYER_SER_G_LSB];
    wire i_scfg = i_ser && sg == `KEYER_SERG_CFG;
    wire i_stxr = i_ser && (sg == `KEYER_SERG_TX || sg == `KEYER_SERG_TXC);
    wire i_seri = m_misc && (op == `KEYER_SERI || op == `KEYER_SERIC);
    wire i_stx  = i_stxr || i_seri;
    wire i_srx  = i_ser && sg == `KEYER_SERG_RX;
    wire i_sst  = i_ser && sg == `KEYER_SERG_ST;
    wire i_swt  = i_ser && sg == `KEYER_SERG_WT;
    wire i_pinw = i_set || i_clr || i_wrc || i_outr;           // pinwrite(p, v) (5.3)
    wire i_pcmd = i_pinw || i_oen || i_oef || i_od || i_pp || i_outb || i_outoe;
    wire r_v    = i_outr ? rs[0] : i_set || (i_wrc && r_c);
    wire [2:0] r_op = i_pinw ? 3'd0 : i_oen ? 3'd1 : i_oef ? 3'd2 : i_od ? 3'd3 : i_pp ? 3'd4
                      : i_outb ? 3'd5 : 3'd6;
    // the strobes a word sends when its thread executes it (7.3, 14.2, 15.2)
    wire       s_cfg  = x && i_scfg;
    wire       s_tx   = x && i_stx && !u_ser.tx_full;
    wire [7:0] s_txv  = i_seri ? w[7:0] : rs[7:0];
    wire       s_txc  = i_seri ? op == `KEYER_SERIC : sg == `KEYER_SERG_TXC;
    wire       s_rx   = x && i_srx && (u_ser.rx_valid || u_ser.rx_end);
    wire       s_st   = x && i_sst;
    wire       s_capc = x && i_capc;

    // Ties of the reference to the design's own registers. They are asserted
    // like everything else, not assumed: with them the rest follows in one
    // step, without them PDR has to find each of them by itself.
    always @(*) if (r_ok) begin
        assert(u_core.tid == r_t && u_core.fetch_ok == r_fv);
        assert(u_core.sel_rf == (2'b01 << r_t) && u_core.sel_tm == (2'b01 << r_t)
               && u_core.sel_pc == (2'b01 << r_t) && u_core.sel_io == (2'b01 << r_t));
`ifdef REAL_PINS
        assert(u_pins.sync1 == r_p1 && u_pins.sync2 == r_p2 && u_pins.lvl_d1 == r_p3 && u_pins.lvl_d2 == r_p4);
        assert(u_pins.uo_d1 == {r_u1, 2'b00} && u_pins.uo_d2 == {r_u2, 2'b00} && u_pins.uo_out == {uo_out[7:2], 2'b00});
`endif
    end
