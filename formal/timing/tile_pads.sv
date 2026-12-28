// Task tile_P / s0tile_P (QA's P1b, gap J, 2026-12-28): from the program's
// word to the tile's own ports, and from the ports to what the program does.
// The core, the pin unit and the FIFOs are the frozen modules, every other
// unit a stand-in with free outputs (run.py, free_stub).
//   P1  uio_out, uio_oe and uo_out[7:2] of the TILE during c + 1 are what 5.3
//       makes of the tile's outputs during c and of the writers of c: the
//       pin instruction the slot owner executes (word and registers), the
//       replay, the serializer and PINMODE as they leave their units. 0
//       after a reset (3.1).
//   P2  uo_out[1:0] of the tile are the host interface's IRQ and MISO (5.1)
//   P3  every read of a pin sees the TILE's inputs of two cycles earlier, or
//       the tile's uo_out of the same cycle (5.2): WT0 to WTF and their
//       timeout forms, BP0/BP1, RDC, TSTP, INR, INB, INW: when it completes,
//       the PC, the flag and the register after it (2.2, 7.2, 7.4, 12)
`include "tile_ref.svh"
    // P1. od: the open-drain mask is not a port of the tile; the reference
    // keeps its own.
    reg  [7:0] p_od;
    wire [7:0] n_out, n_oe, n_od, n_uo;
    timing_pin_ref p_ref (
        .out(uio_out), .oe(uio_oe), .od(p_od), .uo({uo_out[7:2], 2'b00}),
        .c_v(x && i_pcmd), .c_op(r_op), .c_pin(w[4:0]), .c_data(i_pinw ? {7'd0, r_v} : rs[7:0]),
        .r_v(u_cr.rep_valid), .r_g(u_cr.rep_group), .r_m(u_cr.rep_mask), .r_d(u_cr.rep_data),
`ifdef Q_S0
        .s_sel(2'b11),
`else
        .s_sel(u_ser.pin_sel),
`endif
        .s_v(u_ser.pin_valid), .s_k(u_ser.pin_k), .s_e(u_ser.pin_drive), .s_w(u_ser.pin_wout),
        .s_p(u_ser.pin_p), .s_n(u_ser.pin_n),
        .h_v(u_host.pinmode_we), .h_m(u_host.pinmode_val),
        .n_out(n_out), .n_oe(n_oe), .n_od(n_od), .n_uo(n_uo));
    always @(posedge clk) p_od <= rst_n ? n_od : 8'd0;
    always @(posedge clk) if (r_pv && !$past(rst_n))
        assert(uio_out == 8'd0 && uio_oe == 8'd0 && uo_out[7:2] == 6'd0);
    always @(posedge clk) if (r_ok && $past(rst_n))
        assert(uio_out == $past(n_out) && uio_oe == $past(n_oe) && uo_out[7:2] == $past(n_uo[7:2]));   // P1
    always @(*) if (r_ok) begin
        assert(uo_out[1:0] == {u_host.irq, u_host.miso});                                             // P2
        assert(u_pins.od_mask == p_od);
    end

    // P3
    wire p_wait = i_wt0 || i_wt1 || i_wtr || i_wtf;
    wire p_base = i_wt0 ? !lv : i_wt1 ? lv : i_wtr ? lv && !lv2 : !lv && lv2;
    wire p_tb   = w[`KEYER_PIN_TBIT];
    wire p_done = p_base || (p_tb && r_rch);
    wire p_bp   = w[15:12] == `KEYER_MAJ_BPIN;
    wire p_blv  = r_l1[w[10:6]];
    wire p_rdc  = m_pin && op == `KEYER_RDC;
    wire p_tst  = m_pin && op == `KEYER_TSTP;
    wire p_inr  = m_pinr && w[8:6] == `KEYER_INR;
    wire p_inb  = m_xf && xo == `KEYER_INB;
    wire p_inw  = m_xf && xo == `KEYER_INW;
    wire [15:0] p_in = p_inr ? {15'd0, lv} : p_inb ? {8'd0, r_lv[7:0]} : r_lv[15:0];
    wire [15:0] p_o6 = {{10{w[5]}}, w[5:0]};
    // what the slot owner's PC, C, Z and rd are after this cycle
    reg          q_pcv, q_cv, q_zv, q_rv, q_cx, q_zx, q_t;
    reg [PW-1:0] q_pc;
    reg [15:0]   q_r;
    reg [2:0]    q_rd;
    always @(posedge clk) begin
        q_t   <= r_t;
        q_pcv <= r_ok && x && (p_wait || p_bp);
        q_pc  <= p_bp ? (p_blv == w[11] ? r_pc + 1'b1 + p_o6[PW-1:0] : r_pc + 1'b1)
                      : p_done ? r_pc + 1'b1 : r_pc;
        q_cv  <= r_ok && x && !u_host.rst_pulse[r_t] && (p_rdc || (p_wait && p_tb && p_done));
        q_cx  <= p_rdc ? lv : !p_base;
        q_zv  <= r_ok && x && !u_host.rst_pulse[r_t] && (p_tst || p_inr || p_inb || p_inw);
        q_zx  <= p_tst ? !lv : p_in == 16'd0;
        q_rv  <= r_ok && x && (p_inr || p_inb || p_inw);
        q_r   <= p_in;
        q_rd  <= w[11:9];
    end
    wire [PW-1:0]  p_pc1 = q_t ? u_core.v_pc[2*PW-1:PW] : u_core.v_pc[PW-1:0];
    wire [127:0]   p_rf1 = q_t ? u_core.v_regs[255:128] : u_core.v_regs[127:0];
    always @(*) if (r_ok) begin
        if (q_pcv) assert(p_pc1 == q_pc);
        if (q_cv)  assert(u_core.v_c[q_t] == q_cx);
        if (q_zv)  assert(u_core.v_z[q_t] == q_zx);
        if (q_rv)  assert(p_rf1[{q_rd, 4'd0} +: 16] == q_r);
    end
