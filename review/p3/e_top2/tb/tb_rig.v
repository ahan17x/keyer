// review/p3/e_top2/tb/tb_rig.v: one core, the frozen pin unit and a program memory,
// with the monitors the testbench reads. Simulation only.
// The core instantiated is `TB_CORE (keyer_core, keyer_core_frozen, ...); run_tb.sh
// makes the copy tb_rig_frozen from this file. With `TB_S0 the core is a keyer-s0
// core (8-bit PC, no host_pc_hi).
`default_nettype none
`timescale 1ns/1ps

module `TB_RIG (
    input wire       clk,
    input wire       rst_n,
    input wire [7:0] ui,
    input wire [7:0] ext,       // what the outside drives on uio when the chip does not
    input wire       run_we,
    input wire [1:0] run_val,
    input wire       thr,       // the thread under test
    input wire [8:0] tstart     // PC of the first word of the sequence under test
);
    reg  [15:0] mem [0:511];
    reg  [15:0] rdata;
    wire [23:0] level, level2;
    wire        pin_valid;
    wire [2:0]  pin_op;
    wire [4:0]  pin_pin;
    wire [7:0]  pin_data;
    wire [7:0]  uio_out, uio_oe, uo_out, od_mask;
    wire [7:0]  uio_in = (uio_oe & uio_out) | (~uio_oe & ext);
    wire [1:0]  running, halted, blocked;
`ifdef TB_S0
    wire [7:0]  fetch_addr;
    always @(posedge clk) rdata <= mem[{1'b0, fetch_addr}];
`else
    wire [8:0]  fetch_addr;
    always @(posedge clk) rdata <= mem[fetch_addr];
`endif

    `TB_CORE u_core (
        .clk (clk), .rst_n (rst_n),
        .fetch_addr (fetch_addr), .imem_rdata (rdata), .fetch_ok (1'b1),
        .level (level), .level2 (level2),
        .pin_valid (pin_valid), .pin_op (pin_op), .pin_pin (pin_pin), .pin_data (pin_data),
        .inbox_rdata (16'd0), .inbox_empty (2'b11), .inbox_full (2'b00), .inbox_pop (),
        .outbox_wdata (), .outbox_push (), .outbox_full (2'b00), .outbox_empty (2'b11),
        .host_run_we (run_we), .host_run_val (run_val), .host_rst (2'b00),
`ifndef TB_S0
        .host_pc_hi (1'b0),
`endif
        .host_pc_we (2'b00), .host_pc_val (8'd0),
        .running (running), .halted (halted), .blocked (blocked), .pc0_out (), .pc1_out (),
        .cr_ctrl_we (), .cr_ctrl_val (), .cap_active (1'b0), .rep_active (1'b0),
        .ser_cfg_we (), .ser_tx_we (), .ser_tx_c (), .ser_wdata (), .ser_rx_ack (), .ser_st_ack (),
        .ser_tx_full (1'b0), .ser_tx_idle (1'b1), .ser_rx_valid (1'b0), .ser_rx_end (1'b0),
        .ser_rd_st (16'd0), .ser_rd_rx (16'd0), .tm_tick (), .tm_period (),
        .dbg_retire (), .dbg_tid (), .dbg_pc (), .dbg_ir ()
    );

    keyer_pins u_pins (
        .clk (clk), .rst_n (rst_n), .ui_in (ui), .uio_in (uio_in),
        .uio_out (uio_out), .uio_oe (uio_oe), .uo_out (uo_out),
        .cmd_valid (pin_valid), .cmd_op (pin_op), .cmd_pin (pin_pin), .cmd_data (pin_data),
        .rep_valid (1'b0), .rep_group (3'd0), .rep_mask (4'd0), .rep_data (4'd0),
        .ser_valid (1'b0), .ser_sel (2'd0), .ser_k (2'd0), .ser_drive (1'b0), .ser_wout (1'b0),
        .ser_p (1'b0), .ser_n (1'b0),
        .host_mode_we (1'b0), .host_mode_val (8'd0), .od_mask (od_mask),
        .level (level), .level2 (level2)
    );

    // ---- monitors: sampled in the middle of each cycle --------------------------
    integer cy;                  // cycle number (SEMANTICS 1): 0 = first cycle with rst_n high
    integer e0;                  // first slot in which the word at tstart is evaluated
    integer c0;                  // the slot in which it completes
    integer ns;                  // pin commands from e0 on
    integer s_first, s_last;     // cycles of the first and the last of them
    integer t_halt;              // the slot in which HALT executes
    integer s_cyc [0:255];       // cycle of each pin command
    reg     s_dat [0:255];       // its data bit
    reg [4:0] s_pinm [0:255];    // its pin
    always @(posedge clk) cy <= rst_n ? cy + 1 : 0;
    always @(negedge clk) begin
        if (!rst_n) begin
            e0 = -1; c0 = -1; ns = 0; s_first = -1; s_last = -1; t_halt = -1;
        end else begin
            if (u_core.exec && u_core.tid == thr && {1'b0, u_core.pc_cur} == {1'b0, tstart}) begin
                if (e0 < 0) e0 = cy;
                if (u_core.commit && c0 < 0) c0 = cy;
            end
            if (pin_valid) begin
                if (ns < 256) begin s_cyc[ns] = cy; s_dat[ns] = pin_data[0]; s_pinm[ns] = pin_pin; end
                if (ns == 0) s_first = cy;
                s_last = cy; ns = ns + 1;
            end
            if (u_core.exec && u_core.do_halt && t_halt < 0) t_halt = cy;
        end
    end
endmodule
