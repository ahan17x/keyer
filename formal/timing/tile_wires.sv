// Task tile_W / s0tile_W (QA's red team 18, 2026-12-26: findings C to H):
// the tile's own wiring between the host's strobes, the core, the pin unit
// and the FIFOs. Included before the final endmodule of a copy of the tile.
// The core, the pin unit and the FIFOs are the frozen modules. The host
// interface, capture and replay, the serializer and the program memory are
// replaced by stand-ins with the same ports whose outputs are free values
// in every cycle (run.py, free_stub): whatever the frozen ones could send,
// in any combination, is among those, so what holds here holds with them.
//   W1  the drive registers are, in every cycle, what 5.3 makes of the cycle
//       before: the pin instruction that completed (decoded here from the
//       word in front of the slot owner; a WRC, OUTR, OUTB or OUTOE value is
//       the core's, proved in core_E), replay, serializer, PINMODE, in that
//       order (pin_ref.sv), and nothing else; 0 after a reset
//   W2  the host's RUN bits, soft resets and PC writes, HALT, START and STOP
//       act on the thread they name, and nothing else does (2.3, 3.2, 10.3)
//   W3  the FIFOs: a thread's push and pop and the host's act on the FIFO
//       they name; FIFOCLR bits and the soft reset empty the ones they name;
//       empty is 0 entries and full is 16 (8, 10.3)
`include "keyer_isa.vh"
    reg w_pv = 1'b0;
    always @(posedge clk) w_pv <= 1'b1;
    always @(*) if (!w_pv) assume(!rst_n);

    wire [15:0] w_ir   = dbg_ir;
    wire        w_pin  = w_ir[15:12] == `KEYER_MAJ_PIN;
    wire        w_xf   = w_ir[15:12] == `KEYER_MAJ_XFER;
    wire        w_misc = w_ir[15:12] == `KEYER_MAJ_MISC;
    wire [3:0]  w_op   = w_ir[11:8];
    wire        w_set  = w_pin && w_op == `KEYER_SET;
    wire        w_clr  = w_pin && w_op == `KEYER_CLR;
    wire        w_pw   = w_set || w_clr || (w_pin && w_op == `KEYER_WRC)
                         || (w_ir[15:12] == `KEYER_MAJ_PINR && w_ir[8:6] == `KEYER_OUTR);
    reg  [2:0]  w_c;
    always @(*) begin
        w_c = 3'd7;
        if (w_pw) w_c = 3'd0;
        if (w_pin && w_op == `KEYER_OEN) w_c = 3'd1;
        if (w_pin && w_op == `KEYER_OEF) w_c = 3'd2;
        if (w_pin && w_op == `KEYER_OD)  w_c = 3'd3;
        if (w_pin && w_op == `KEYER_PP)  w_c = 3'd4;
        if (w_xf && w_ir[8:5] == `KEYER_OUTB)  w_c = 3'd5;
        if (w_xf && w_ir[8:5] == `KEYER_OUTOE) w_c = 3'd6;
    end
    wire [7:0] w_out, w_oe, w_od, w_uo;
    timing_pin_ref w_ref (
        .out(uio_out), .oe(uio_oe), .od(od_mask), .uo(uo_fw),
        .c_v(dbg_retire), .c_op(w_c), .c_pin(w_ir[4:0]),
        .c_data(w_set ? 8'd1 : w_clr ? 8'd0 : pin_data),
        .r_v(rep_valid), .r_g(rep_group), .r_m(rep_mask), .r_d(rep_data),
`ifdef Q_S0
        .s_sel(2'b11),
`else
        .s_sel(ser_pin_sel),
`endif
        .s_v(ser_pin_valid), .s_k(ser_pin_k), .s_e(ser_pin_drive), .s_w(ser_pin_wout),
        .s_p(ser_pin_p), .s_n(ser_pin_n), .h_v(pinmode_we), .h_m(pinmode_val),
        .n_out(w_out), .n_oe(w_oe), .n_od(w_od), .n_uo(w_uo));

    wire [1:0] w_me     = 2'b01 << dbg_tid;                    // the slot owner, the other thread
    wire [1:0] w_ot     = 2'b10 >> dbg_tid;
    wire [1:0] w_commit = {2{dbg_retire}} & w_me;
    wire       w_halt   = dbg_retire && w_misc && w_op == `KEYER_HALT;
    wire       w_start  = dbg_retire && w_misc && w_op == `KEYER_START;
    wire       w_stop   = dbg_retire && w_misc && w_op == `KEYER_STOP;
    wire       w_sett   = dbg_retire && w_xf && w_ir[8:5] == `KEYER_SETT;
    wire [1:0] w_run    = run_we ? run_val
                          : (running | (w_ot & {2{w_start}})) & ~(w_ot & {2{w_stop}}) & ~(w_me & {2{w_halt}});
    integer w;
    always @(posedge clk) if (w_pv && !$past(rst_n))
        assert(uio_out == 8'd0 && uio_oe == 8'd0 && od_mask == 8'd0 && uo_fw == 8'd0 && running == 2'b00
               && inbox_empty == 2'b11 && outbox_empty == 2'b11);
    always @(posedge clk) if (w_pv && $past(rst_n) && rst_n) begin
        assert(uio_out == $past(w_out) && uio_oe == $past(w_oe)
               && od_mask == $past(w_od) && uo_fw == $past(w_uo));                       // W1
        assert(running == $past(w_run));                                                 // W2
        for (w = 0; w < 2; w = w + 1) begin
            if ($past(rst_pulse[w])) assert(tm_period[16*w +: 16] == 16'd0);
            else if (!$past(w_sett && w_me[w])) assert(tm_period[16*w +: 16] == $past(tm_period[16*w +: 16]));
        end
    end
    // PC writes (one block per thread: the PCs are two wires)
`ifdef Q_S0
    wire [7:0] w_pc0 = pc_val, w_pc1 = pc_val;
`else
    wire [8:0] w_pc0 = pc_hi ? {pc_val[0], core_pc0[7:0]} : {1'b0, pc_val};
    wire [8:0] w_pc1 = pc_hi ? {pc_val[0], core_pc1[7:0]} : {1'b0, pc_val};
`endif
    always @(posedge clk) if (w_pv && $past(rst_n) && rst_n) begin
        if ($past(pc_we[0] && !running[0])) assert(core_pc0 == $past(w_pc0));
        else if (!$past(w_commit[0])) assert(core_pc0 == $past(core_pc0));
        if ($past(pc_we[1] && !running[1])) assert(core_pc1 == $past(w_pc1));
        else if (!$past(w_commit[1])) assert(core_pc1 == $past(core_pc1));
    end
    // W3. The thread's own strobes are decoded from the word: PUSH, PUSHNB,
    // POP and POPNB complete or do nothing, and act iff the FIFO allows it
    // (7.3, 8); a word that executes is one fetched for a running thread.
    wire       w_x = fetch_ok && running[dbg_tid];
    wire [1:0] w_push = w_me & {2{w_x && w_xf && (w_ir[8:5] == `KEYER_PUSH || w_ir[8:5] == `KEYER_PUSHNB)}};
    wire [1:0] w_pop  = w_me & {2{w_x && w_xf && (w_ir[8:5] == `KEYER_POP  || w_ir[8:5] == `KEYER_POPNB)}};
    genvar wg;
    generate for (wg = 0; wg < 2; wg = wg + 1) begin : w_fifo
        wire [4:0] ni = (fifo_clr[2*wg] || rst_pulse[wg]) ? 5'd0
                        : inbox_count[wg] + {4'd0, inbox_push[wg] && inbox_count[wg] != 5'd16}
                          - {4'd0, w_pop[wg] && inbox_count[wg] != 5'd0};
        wire [4:0] no = (fifo_clr[2*wg+1] || rst_pulse[wg]) ? 5'd0
                        : outbox_count[wg] + {4'd0, w_push[wg] && outbox_count[wg] != 5'd16}
                          - {4'd0, outbox_pop[wg] && outbox_count[wg] != 5'd0};
        always @(*) if (w_pv && rst_n) begin
            assert(inbox_count[wg] <= 5'd16 && outbox_count[wg] <= 5'd16);
            assert(inbox_empty[wg] == (inbox_count[wg] == 5'd0) && inbox_full[wg] == (inbox_count[wg] == 5'd16));
            assert(outbox_empty[wg] == (outbox_count[wg] == 5'd0) && outbox_full[wg] == (outbox_count[wg] == 5'd16));
        end
        always @(posedge clk) if (w_pv && $past(rst_n) && rst_n)
            assert(inbox_count[wg] == $past(ni) && outbox_count[wg] == $past(no));
    end endgenerate
