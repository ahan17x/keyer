// Timing theorem, pin part (docs/PROOFS.md): the drive registers of a tile's
// pin unit change only at the end of a cycle in which one of its four
// write ports is used. For keyer_pins and, with Q_S0 defined, keyer_s0_pins
// (which has no ser_sel). The unit is the frozen file, read unchanged and
// seen through its ports; every input is free in every cycle.
//   P1. No core command, no replay write, no serializer write and no host
//       PINMODE write in a cycle: uio_out, uio_oe, uo_out and od_mask are
//       the same in the next cycle.
//   P2. uo_out changes only by a core command or a replay write.
`default_nettype none
module timing_pins (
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

    reg q_pv = 1'b0;
    always @(posedge clk) q_pv <= 1'b1;
    always @(*) if (!q_pv) assume(!rst_n);
    always @(posedge clk) if (q_pv && $past(rst_n) && rst_n) begin
        if (!$past(cmd_valid) && !$past(rep_valid) && !$past(ser_valid) && !$past(host_mode_we))
            assert(uio_out == $past(uio_out) && uio_oe == $past(uio_oe)
                   && uo_out == $past(uo_out) && od_mask == $past(od_mask));          // P1
        if (uo_out != $past(uo_out)) assert($past(cmd_valid) || $past(rep_valid));     // P2
    end
`ifdef Q_S0
    wire _unused = &{1'b0, ser_sel, level, level2};
`else
    wire _unused = &{1'b0, level, level2};
`endif
endmodule
