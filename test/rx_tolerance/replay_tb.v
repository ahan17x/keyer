/*
 * Receive-tolerance harness (docs/RX_TOLERANCE.md). From the design review,
 * docs/REVIEW.md part 3b on branch `review`
 * (review/p3/b_clock_recovery/tb/replay_tb.v, commit db6833f), unchanged
 * below this paragraph.
 *
 * Icarus cross-check of the Verilator harness. Replays a
 * stimulus file written by `rxsim --dump` (one hex digit a cycle:
 * {cfg_we, pad_r, pad_n, pad_p}) into rx_dut.v and writes the same log as
 * `rxsim --log` (cycle, B byte / E status), so the two can be diffed.
 * Plusargs: +stim=FILE +log=FILE +n=CYCLES +T=period +cfg=byte (decimal).
 * Simulation only.
 */
`default_nettype none
`timescale 1ns/1ps
module replay_tb;
    reg         clk = 1'b0, rst_n = 1'b0;
    reg  [3:0]  stim [0:4194303];
    reg  [3:0]  s;
    integer     n, i, fd, tper, cfgv;
    reg [1023:0] stimf, logf;
    wire [15:0] rd_rx, rd_st;
    wire        rx_valid, rx_end;
    wire        rx_ack = rx_valid | rx_end;
    rx_dut dut (
        .clk (clk), .rst_n (rst_n),
        .pad_p (s[0]), .pad_n (s[1]), .pad_r (s[2]),
        .cfg_we (s[3]), .cfg_val (cfgv[7:0]), .t_period (tper[15:0]),
        .rx_ack (rx_ack), .rd_rx (rd_rx), .rd_st (rd_st),
        .rx_valid (rx_valid), .rx_end (rx_end)
    );
    initial begin
        if (!$value$plusargs("stim=%s", stimf)) $finish;
        if (!$value$plusargs("log=%s", logf)) $finish;
        if (!$value$plusargs("n=%d", n)) $finish;
        if (!$value$plusargs("T=%d", tper)) tper = 3;
        if (!$value$plusargs("cfg=%d", cfgv)) cfgv = 26;
        $readmemh(stimf, stim, 0, n - 1);
        fd = $fopen(logf, "w");
        s = 4'd0;
        for (i = 0; i < n; i = i + 1) begin
            s = stim[i];
            rst_n = (i >= 4);
            #1;
            if (rx_ack) begin
                if (rx_valid) $fdisplay(fd, "%0d B %02x", i, rd_rx[7:0]);
                else $fdisplay(fd, "%0d E %04x", i, rd_rx);
            end
            #7 clk = 1'b1;
            #8 clk = 1'b0;
        end
        $fclose(fd);
        $finish;
    end
    wire _unused = &{1'b0, rd_st};
endmodule
