// Task pins_X / s0pins_X (D-110 2; from QA's red team 13, made complete
// after its red team 18): the pin unit against a reference written from
// SEMANTICS 3.1, 5.2 and 5.3, for keyer_pins and (Q_S0) keyer_s0_pins,
// unchanged, seen through their ports, every input free.
//   X1  uio_out, uio_oe, od_mask and uo_out are, in every cycle, what 5.3
//       makes of their values in the cycle before and the writers of that
//       cycle (pin_ref.sv): every command, every pin, both pin modes, every
//       combination of writers; and 0 after a reset
//   X3  level2(c) = level(c - 2) (5.2)
//   X4  level(c)[15:0] = pad(c - 2), level(c)[23:16] = uo_out(c) (5.2)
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

    wire [7:0] r_out, r_oe, r_od, r_uo;
    timing_pin_ref r (
        .out(uio_out), .oe(uio_oe), .od(od_mask), .uo(uo_out),
        .c_v(cmd_valid), .c_op(cmd_op), .c_pin(cmd_pin), .c_data(cmd_data),
        .r_v(rep_valid), .r_g(rep_group), .r_m(rep_mask), .r_d(rep_data),
`ifdef Q_S0
        .s_sel(2'b11),
`else
        .s_sel(ser_sel),
`endif
        .s_v(ser_valid), .s_k(ser_k), .s_e(ser_drive), .s_w(ser_wout), .s_p(ser_p), .s_n(ser_n),
        .h_v(host_mode_we), .h_m(host_mode_val),
        .n_out(r_out), .n_oe(r_oe), .n_od(r_od), .n_uo(r_uo));
    always @(posedge clk) if (x_pv && !$past(rst_n))
        assert(uio_out == 8'd0 && uio_oe == 8'd0 && od_mask == 8'd0 && uo_out == 8'd0
               && level == 24'd0 && level2 == 24'd0);                // X1, 3.1
    always @(posedge clk) if (x_pv && $past(rst_n) && rst_n) begin
        assert(uio_out == $past(r_out) && uio_oe == $past(r_oe)
               && od_mask == $past(r_od) && uo_out == $past(r_uo));  // X1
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
