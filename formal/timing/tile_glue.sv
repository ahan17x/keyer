// Task tile_G / s0tile_G (from QA's red team 13, 2026-12-24, D-110 2):
// the timing theorem's C and P parts restated AT THE TILE, through the tile's own wiring, from SEMANTICS 2.1, 2.2, 5.2, 5.3,
// 7.2, 7.3, 15.2 (not from the RTL). Included before the final endmodule of
// a copy of keyer_tile / keyer_s0_tile, as tile_props.sv is. Uses only tile
// wires: dbg_retire (commit), dbg_tid, dbg_ir (the word in front of the slot
// owner), running, fetch_ok, the pin unit's level/level2 and drive
// registers, the FIFOs' flags, the serializer's flags, rep_valid,
// ser_pin_valid, pinmode_we. Every pin free; memory read data free.
`include "keyer_isa.vh"
    reg g_pv = 1'b0;
    always @(posedge clk) g_pv <= 1'b1;
    always @(*) if (!g_pv) assume(!rst_n);

    wire [15:0] g_ir  = dbg_ir;
    wire [3:0]  g_maj = g_ir[15:12];
    wire        g_x   = fetch_ok && running[dbg_tid];           // executes (2.1)
    wire [4:0]  g_p   = g_ir[4:0];
    wire [31:0] g_l1  = {8'd0, level};
    wire [31:0] g_l2  = {8'd0, level2};
    wire        g_lv  = g_l1[g_p];
    wire        g_lv2 = g_l2[g_p];
    wire        g_pin = (g_maj == `KEYER_MAJ_PIN);
    wire        g_xf  = (g_maj == `KEYER_MAJ_XFER);
    wire [3:0]  g_op  = g_ir[11:8];
    wire [3:0]  g_xop = g_ir[8:5];
    wire [3:0]  g_sg  = g_ir[`KEYER_SER_G_MSB:`KEYER_SER_G_LSB];
    wire        g_tp  = g_ir[`KEYER_PIN_TBIT];
    wire        g_tx  = g_ir[`KEYER_XFER_TBIT];
    // the instructions that write a pin (5.3, isa.md)
    wire        g_pinw = (g_pin && (g_op == `KEYER_SET || g_op == `KEYER_CLR || g_op == `KEYER_OEN
                                    || g_op == `KEYER_OEF || g_op == `KEYER_OD || g_op == `KEYER_PP
                                    || g_op == `KEYER_WRC))
                       || (g_maj == `KEYER_MAJ_PINR && g_ir[8:6] == `KEYER_OUTR)
                       || (g_xf && (g_xop == `KEYER_OUTB || g_xop == `KEYER_OUTOE));

    always @(*) if (g_pv && rst_n) begin
        // G0 (S at the tile): a commit only in a slot whose owner executes
        if (dbg_retire) assert(g_x);
        // G1 (C at the tile): base-form waits, condition observed on the
        // tile's own pin unit, FIFOs and serializer
        if (g_x && g_pin && !g_tp) begin
            if (g_op == `KEYER_WT0) assert(dbg_retire == !g_lv);
            if (g_op == `KEYER_WT1) assert(dbg_retire == g_lv);
            if (g_op == `KEYER_WTR) assert(dbg_retire == (g_lv && !g_lv2));
            if (g_op == `KEYER_WTF) assert(dbg_retire == (!g_lv && g_lv2));
        end
        if (g_x && g_xf && !g_tx) begin
            if (g_xop == `KEYER_PUSH) assert(dbg_retire == !outbox_full[dbg_tid]);
            if (g_xop == `KEYER_POP)  assert(dbg_retire == !inbox_empty[dbg_tid]);
        end
        if (g_x && g_xf && !g_tx && g_xop == `KEYER_SER) begin
            if (g_sg == `KEYER_SERG_TX || g_sg == `KEYER_SERG_TXC) assert(dbg_retire == !ser_tx_full);
            if (g_sg == `KEYER_SERG_RX) assert(dbg_retire == (ser_rx_valid || ser_rx_end));
            if (g_sg == `KEYER_SERG_WT) assert(dbg_retire == (ser_tx_idle && !ser_tx_full));
        end
        if (g_x && g_maj == `KEYER_MAJ_MISC && (g_op == `KEYER_SERI || g_op == `KEYER_SERIC))
            assert(dbg_retire == !ser_tx_full);
    end

    // G2/G3 (P at the tile): the drive registers change only at the end of a
    // cycle in which a pin instruction commits or another port writes; a
    // committed SET/CLR changes its pin at the end of exactly that slot.
    reg       g_chk_uo, g_chk_uio, g_val;
    reg [2:0] g_bit;
    always @(posedge clk) begin
        g_chk_uo  <= rst_n && dbg_retire && g_pin && (g_op == `KEYER_SET || g_op == `KEYER_CLR)
                     && g_p >= 5'd18 && g_p <= 5'd23 && !rep_valid;
        g_chk_uio <= rst_n && dbg_retire && g_pin && (g_op == `KEYER_SET || g_op == `KEYER_CLR)
                     && g_p <= 5'd7 && !od_mask[g_p[2:0]] && !rep_valid && !ser_pin_valid && !pinmode_we;
        g_bit <= g_p[2:0];
        g_val <= (g_op == `KEYER_SET);
    end
    always @(posedge clk) if (g_pv && $past(rst_n) && rst_n) begin
        if (!$past(dbg_retire && g_pinw) && !$past(rep_valid) && !$past(ser_pin_valid) && !$past(pinmode_we))
            assert(uio_out == $past(uio_out) && uio_oe == $past(uio_oe) && od_mask == $past(od_mask)
                   && uo_fw[7:2] == $past(uo_fw[7:2]));                                     // G2
        if (g_chk_uo)  assert(uo_fw[g_bit] == g_val);                                       // G3
        if (g_chk_uio) assert(uio_out[g_bit] == g_val);                                     // G3
        // G4 (10.5, D-099): the host's memory requests are generated only
        // while both threads are stopped (decided in the cycle before)
        if (host_access) assert(!$past(running[0]) && !$past(running[1]));
    end
    // G5 (10.3): a soft reset comes only from a CTRL write and a FIFO clear
    // only from a FIFOCLR write; one host byte is never both
    always @(*) if (g_pv && rst_n) assert(!(rst_pulse != 2'b00 && fifo_clr != 4'd0));
