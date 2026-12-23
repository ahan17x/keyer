/*
 * Receive-tolerance harness (docs/RX_TOLERANCE.md). From the design review,
 * docs/REVIEW.md part 3b on branch `review`
 * (review/p3/b_clock_recovery/tb/rx_dut.v, commit db6833f), unchanged
 * below this paragraph. Built against src/ as it is (the frozen chip).
 *
 * The smallest wrapper that puts the chip's real input
 * synchroniser (keyer_pins, or keyer_s0_pins for tiles 1 and 2) in front of
 * the serializer engine, with nothing else of the tile. Pair k = 0:
 * pad_p = uio_in[0] (P, D+ of a low-speed bus), pad_n = uio_in[1] (N, D-),
 * pad_r = ui_in[3] (pin 11, the Manchester receive input of 15.9 a).
 *
 * The transmitter never runs (no tx_we, no timer tick), so the receiver
 * reads only T = period[owner]. rx_ack is "a SERRX completes in the first
 * cycle it can": the harness (or the Icarus bench) raises it in every cycle
 * with rx_valid or rx_end set, and logs rd_rx.
 *
 * Build-time macros: SER_MOD (keyer_ser, keyer_s0_ser or a sketch with
 * keyer_ser's ports), SER_PARAMS (its parameter list, if any), PINS_MOD, and S0 (the engine has keyer_s0_ser's
 * shorter port list: no miso_lv, pin_sel, capture ports).
 * Simulation only; never synthesised, never read by info.yaml.
 */
`default_nettype none
`ifndef SER_MOD
 `define SER_MOD keyer_ser
`endif
`ifndef PINS_MOD
 `define PINS_MOD keyer_pins
`endif
`ifndef SER_PARAMS
 `define SER_PARAMS
`endif

module rx_dut (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        pad_p,
    input  wire        pad_n,
    input  wire        pad_r,
    input  wire        cfg_we,
    input  wire [7:0]  cfg_val,
    input  wire [15:0] t_period,
    input  wire        rx_ack,
    output wire [15:0] rd_rx,
    output wire [15:0] rd_st,
    output wire        rx_valid,
    output wire        rx_end
);
    wire [23:0] level, level2;
    wire [7:0]  uio_out, uio_oe, uo_out, od_mask;
    wire        pin_valid, pin_drive, pin_wout, pin_p, pin_n;
    wire [1:0]  pin_k;
    wire        tx_full, tx_idle;

`ifdef S0
    `PINS_MOD u_pins (
        .clk (clk), .rst_n (rst_n),
        .ui_in ({4'd0, pad_r, 3'd0}), .uio_in ({6'd0, pad_n, pad_p}),
        .uio_out (uio_out), .uio_oe (uio_oe), .uo_out (uo_out),
        .cmd_valid (1'b0), .cmd_op (3'd0), .cmd_pin (5'd0), .cmd_data (8'd0),
        .rep_valid (1'b0), .rep_group (3'd0), .rep_mask (4'd0), .rep_data (4'd0),
        .ser_valid (pin_valid), .ser_k (pin_k),
        .ser_drive (pin_drive), .ser_wout (pin_wout), .ser_p (pin_p), .ser_n (pin_n),
        .host_mode_we (1'b0), .host_mode_val (8'd0), .od_mask (od_mask),
        .level (level), .level2 (level2)
    );
    `SER_MOD `SER_PARAMS u_ser (
        .clk (clk), .rst_n (rst_n),
        .cfg_we (cfg_we), .cfg_val (cfg_val), .cfg_tid (1'b0),
        .tx_we (1'b0), .tx_val (8'd0), .tx_val_c (1'b0),
        .rx_ack (rx_ack), .st_ack (1'b0),
        .period ({16'd0, t_period}), .tm_tick (2'b00),
        .level (level[7:0]),
        .pin_valid (pin_valid), .pin_k (pin_k),
        .pin_drive (pin_drive), .pin_wout (pin_wout), .pin_p (pin_p), .pin_n (pin_n),
        .rd_st (rd_st), .rd_rx (rd_rx), .tx_full (tx_full), .tx_idle (tx_idle),
        .rx_valid (rx_valid), .rx_end (rx_end)
    );
`else
    wire [1:0]  pin_sel;
    wire        byte_done, frame_end, tx_runout;
    wire [7:0]  byte_v;
    `PINS_MOD u_pins (
        .clk (clk), .rst_n (rst_n),
        .ui_in ({4'd0, pad_r, 3'd0}), .uio_in ({6'd0, pad_n, pad_p}),
        .uio_out (uio_out), .uio_oe (uio_oe), .uo_out (uo_out),
        .cmd_valid (1'b0), .cmd_op (3'd0), .cmd_pin (5'd0), .cmd_data (8'd0),
        .rep_valid (1'b0), .rep_group (3'd0), .rep_mask (4'd0), .rep_data (4'd0),
        .ser_valid (pin_valid), .ser_sel (pin_sel), .ser_k (pin_k),
        .ser_drive (pin_drive), .ser_wout (pin_wout), .ser_p (pin_p), .ser_n (pin_n),
        .host_mode_we (1'b0), .host_mode_val (8'd0), .od_mask (od_mask),
        .level (level), .level2 (level2)
    );
    `SER_MOD `SER_PARAMS u_ser (
        .clk (clk), .rst_n (rst_n),
        .cfg_we (cfg_we), .cfg_val (cfg_val), .cfg_tid (1'b0),
        .tx_we (1'b0), .tx_val (8'd0), .tx_val_c (1'b0),
        .rx_ack (rx_ack), .st_ack (1'b0),
        .period ({16'd0, t_period}), .tm_tick (2'b00),
        .level (level[7:0]), .miso_lv (level[14:11]),
        .pin_valid (pin_valid), .pin_sel (pin_sel), .pin_k (pin_k),
        .pin_drive (pin_drive), .pin_wout (pin_wout), .pin_p (pin_p), .pin_n (pin_n),
        .rd_st (rd_st), .rd_rx (rd_rx), .tx_full (tx_full), .tx_idle (tx_idle),
        .rx_valid (rx_valid), .rx_end (rx_end),
        .cap_take (1'b0), .byte_done (byte_done), .byte_v (byte_v),
        .frame_end (frame_end), .tx_runout (tx_runout)
    );
    wire _unused_cap = &{1'b0, pin_sel, byte_done, byte_v, frame_end, tx_runout};
`endif
    wire _unused = &{1'b0, level[23:15], level[10:8], level2, uio_out, uio_oe, uo_out,
                     od_mask, tx_full, tx_idle};
endmodule
