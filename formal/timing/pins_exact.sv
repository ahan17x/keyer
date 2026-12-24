// Task pins_X / s0pins_X (from QA's red team 13, 2026-12-24, D-110 2):
// the other direction of the pin part, written from
// SEMANTICS 5.2 and 5.3, for keyer_pins and (Q_S0) keyer_s0_pins, unchanged,
// seen through their ports, every input free.
//   X1/X2  a core pinwrite changes its pin at the end of the cycle in which
//          it is sent, unless a later writer of the same cycle (replay,
//          serializer, host PINMODE; 5.3 order) writes the same pin
//   X3     level2(c) = level(c - 2) (5.2)
//   X4     level(c)[15:0] = pad(c - 2), level(c)[23:16] = uo_out(c) (5.2)
`default_nettype none
module timing_pins_x (
    input wire clk, input wire rst_n,
    input wire [7:0] ui_in, input wire [7:0] uio_in,
    input wire cmd_valid, input wire [2:0] cmd_op, input wire [4:0] cmd_pin, input wire [7:0] cmd_data,
    input wire rep_valid, input wire [2:0] rep_group, input wire [3:0] rep_mask, input wire [3:0] rep_data,
    input wire ser_valid, input wire [1:0] ser_sel, input wire [1:0] ser_k, input wire ser_drive,
    input wire ser_wout, input wire ser_p, input wire ser_n,
    input wire host_mode_we, input wire [7:0] host_mode_val
);
    wire [7:0] uio_out, uio_oe, uo_out, od_mask;
    wire [23:0] level, level2;
`ifdef Q_S0
    keyer_s0_pins dut (
`else
    keyer_pins dut (
        .ser_sel(ser_sel),
`endif
        .clk(clk), .rst_n(rst_n), .ui_in(ui_in), .uio_in(uio_in),
        .uio_out(uio_out), .uio_oe(uio_oe), .uo_out(uo_out),
        .cmd_valid(cmd_valid), .cmd_op(cmd_op), .cmd_pin(cmd_pin), .cmd_data(cmd_data),
        .rep_valid(rep_valid), .rep_group(rep_group), .rep_mask(rep_mask), .rep_data(rep_data),
        .ser_valid(ser_valid), .ser_k(ser_k), .ser_drive(ser_drive), .ser_wout(ser_wout),
        .ser_p(ser_p), .ser_n(ser_n),
        .host_mode_we(host_mode_we), .host_mode_val(host_mode_val), .od_mask(od_mask),
        .level(level), .level2(level2));

    reg x_pv = 1'b0;
    reg [1:0] x_n = 2'd0;                 // cycles since the start, saturating at 3
    always @(posedge clk) begin x_pv <= 1'b1; if (x_n != 2'd3) x_n <= x_n + 2'd1; end
    always @(*) if (!x_pv) assume(!rst_n);

    // replay writes pin q iff its group holds q and the mask bit is set (14.7)
    wire        rep_hits = rep_valid && rep_group == cmd_pin[4:2] && rep_mask[cmd_pin[1:0]];
    wire        is_wr    = cmd_valid && cmd_op == 3'd0;            // pinwrite(pin, data[0])
    reg         chk_uo, chk_uio, val;
    reg  [2:0]  bitn;
    always @(posedge clk) begin
        chk_uo  <= rst_n && is_wr && cmd_pin >= 5'd18 && cmd_pin <= 5'd23 && !rep_hits;
        chk_uio <= rst_n && is_wr && cmd_pin <= 5'd7 && !od_mask[cmd_pin[2:0]] && !rep_hits
                   && !(ser_valid && ser_k == cmd_pin[2:1]) && !host_mode_we;
        bitn    <= cmd_pin[2:0];
        val     <= cmd_data[0];
    end
    always @(posedge clk) if (x_pv && $past(rst_n) && rst_n) begin
        if (chk_uo)  assert(uo_out[bitn] == val);                    // X1
        if (chk_uio) assert(uio_out[bitn] == val);                   // X2
        assert(level[23:16] == uo_out);                              // X4
        if (x_n >= 2'd2 && $past(rst_n, 2)) begin
            assert(level2 == $past(level, 2));                       // X3
            assert(level[15:0] == $past({ui_in, uio_in}, 2));        // X4
        end
    end
`ifdef Q_S0
    wire _unused = &{1'b0, ser_sel};
`endif
endmodule
