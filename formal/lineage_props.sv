// SEMANTICS 18.5 (D-073, D-071 stage 2 (c)): the 0.8 front end and crossbar
// (src/keyer_front.v, src/keyer_xbar.v) are cycle-identical to keyer-s0's
// (formal/legacy_s0_xbar/, byte-identical to src/ at branch multi, renamed
// keyer_front_s0 and keyer_xbar_s0 by lineage.sby) under 18.5's constraint.
//
// Both pairs are wired as their tops wire them (src/tt_um_ahan17x_keyer.v
// now; at multi the tile inputs were {ui[7:3], ui[2] | ~sel[k], ui[1:0]}
// and irq[k] = uo_k[1]) and receive the same inputs in every cycle: the
// pads ui_in and uio_in and every tile output (uo_k, uio_out_k, uio_oe_k)
// are free, and the reset is free after the first cycle (which is in
// reset). Asserted in every cycle after the first: the pads uo_out,
// uio_out, uio_oe, every tile's ui_in, and sel and own, are equal.
//
// The constraint, as assumptions on the SPI pins only (no DUT signal is
// used): a monitor observes ui[0..2] with section 10.1's timing (an edge
// on the pad in cycle e is acted on in e + 2; CS_n reads high and SCK and
// MOSI low in the two cycles after a reset) and counts acted SCK rising
// edges while CS_n is low, eight to a byte, from CS_n's fall.
//   A1  the command byte's bits 6:0 are never 0x74 or 0x75 (the host never
//       addresses PASS or LOOP, read or write);
//   A2  in a transaction whose command byte is 0x73 (read MCID) there is no
//       SCK rising edge after the eighth of data byte 0, i.e. the host
//       never clocks MCID's second byte (the version: 1 at s0, 2 now).
// A2 is slightly stronger than "never takes the second byte": the falling
// edge that follows data byte 0 is allowed (it loads byte 1, whose MSB is
// 0 in both), a further rising edge is not.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module lineage_props #(parameter N = 2) (
    input wire            clk,
    input wire            rst_n,
    input wire [7:0]      ui_in,
    input wire [7:0]      uio_in,
    input wire [8*N-1:0]  uo_t,
    input wire [8*N-1:0]  uio_out_t,
    input wire [8*N-1:0]  uio_oe_t
);
    reg init = 1'b1;
    always @(posedge clk) init <= 1'b0;
    always @(*) if (init) assume (!rst_n);

    wire [N-1:0] irq;
    genvar g;
    generate for (g = 0; g < N; g = g + 1) begin : ir
        assign irq[g] = uo_t[g*8 + 1];
    end endgenerate

    // ---- 0.8 ------------------------------------------------------------------
    wire [N-1:0]    sel;
    wire [14*N-1:0] own;
    wire [14*8-1:0] pass;
    wire [5*8-1:0]  loop;
    wire            miso;
    wire [7:0]      uo_out, uio_out, uio_oe;
    wire [8*N-1:0]  ui_t;
    keyer_front #(.NCORES(N)) front (
        .clk(clk), .rst_n(rst_n), .sck(ui_in[0]), .mosi(ui_in[1]), .csn(ui_in[2]),
        .miso(miso), .irq(irq), .sel(sel), .own(own), .pass(pass), .loop(loop));
    keyer_xbar #(.NCORES(N)) xbar (
        .clk(clk), .rst_n(rst_n), .ui_in(ui_in), .uio_in(uio_in), .sel(sel),
        .own(own), .pass(pass), .loop(loop),
        .uo_t(uo_t), .uio_out_t(uio_out_t), .uio_oe_t(uio_oe_t), .front_miso(miso),
        .uo_out(uo_out), .uio_out(uio_out), .uio_oe(uio_oe), .ui_t(ui_t));

    // ---- keyer-s0 (0.6.1) -------------------------------------------------------
    wire [N-1:0]    sel_s0;
    wire [14*N-1:0] own_s0;
    wire            miso_s0;
    wire [7:0]      uo_s0, uio_out_s0, uio_oe_s0;
    keyer_front_s0 #(.NCORES(N)) front_s0 (
        .clk(clk), .rst_n(rst_n), .sck(ui_in[0]), .mosi(ui_in[1]), .csn(ui_in[2]),
        .miso(miso_s0), .irq(irq), .sel(sel_s0), .own(own_s0));
    keyer_xbar_s0 #(.NCORES(N)) xbar_s0 (
        .own(own_s0), .uo_t(uo_t), .uio_out_t(uio_out_t), .uio_oe_t(uio_oe_t),
        .front_miso(miso_s0), .uo_out(uo_s0), .uio_out(uio_out_s0), .uio_oe(uio_oe_s0));
    reg [8*N-1:0] ui_s0;
    integer k;
    always @* for (k = 0; k < N; k = k + 1)
        ui_s0[k*8 +: 8] = {ui_in[7:3], ui_in[2] | ~sel_s0[k], ui_in[1:0]};

    // ---- the host's transactions, seen with 10.1's timing ------------------------
    reg [2:0] h1, h2, h3;           // ui[2:0] one, two and three cycles ago (no reset)
    reg [1:0] cyc;                  // cycles since reset, saturating at 3
    always @(posedge clk) begin
        h1 <= ui_in[2:0]; h2 <= h1; h3 <= h2;
        if (!rst_n) cyc <= 2'd0;
        else if (cyc != 2'd3) cyc <= cyc + 2'd1;
    end
    wire a_sck  = (cyc >= 2'd2) & h2[0];       // acted SCK, MOSI, CS_n
    wire a_mosi = (cyc >= 2'd2) & h2[1];
    wire a_csn  = (cyc <  2'd2) | h2[2];
    wire a_prev = (cyc >= 2'd3) & h3[0];       // acted SCK one cycle earlier
    wire a_rise = a_sck & ~a_prev;

    reg [2:0] m_bit;                // rising edges of the current byte
    reg [6:0] m_sh;                 // bits so far, MSB first
    reg [1:0] m_nbyte;              // complete bytes, saturating at 3
    reg [7:0] m_cmd;
    wire [7:0] m_byte = {m_sh, a_mosi};        // the byte the eighth edge completes
    always @(posedge clk) begin
        if (!rst_n || a_csn) begin
            m_bit <= 3'd0; m_sh <= 7'd0; m_nbyte <= 2'd0;
        end else if (a_rise) begin
            m_bit <= m_bit + 3'd1;
            m_sh  <= m_byte[6:0];
            if (m_bit == 3'd7) begin
                if (m_nbyte == 2'd0) m_cmd <= m_byte;
                if (m_nbyte != 2'd3) m_nbyte <= m_nbyte + 2'd1;
            end
        end
    end
    always @(*) if (!init && rst_n && !a_csn && a_rise) begin
        if (m_bit == 3'd7 && m_nbyte == 2'd0)                              // A1
            assume (m_byte[6:0] != 7'h74 && m_byte[6:0] != 7'h75);
        if (m_nbyte >= 2'd2) assume (m_cmd != 8'h73);                      // A2
    end

    always @(*) if (!init) begin
        assert (uo_out == uo_s0);
        assert (uio_out == uio_out_s0);
        assert (uio_oe == uio_oe_s0);
        assert (ui_t == ui_s0);
        assert (sel == sel_s0);
        assert (own == own_s0);
    end
endmodule
