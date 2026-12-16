// SEMANTICS 18.4, first bullet, with the front end in the proof (D-075):
// with every pass[P][7] = 0 and every loop[j][7] = 0 the pads and every
// tile's inputs are those of section 16, except uo[0] (MISO) while the host
// reads 0x73 to 0x75. The 0.8 keyer_front + keyer_xbar run beside keyer-s0's
// (formal/legacy_s0_xbar/, as in lineage_props.sv) on the same inputs, with
// no constraint on the host at all: it may write and read PASS and LOOP
// (enable bits included) and read MCID's version byte. In every cycle in
// which the 0.8 front end's PASS and LOOP enables are all 0: uo[7:1],
// uio_out, uio_oe, every tile's ui_in, sel and own equal s0's, and uo[0]
// does too unless the transaction being acted on is a read of 0x73, 0x74
// or 0x75 (from its command byte up to and including the cycle that acts on
// CS_n high, 10.1). The transaction is followed by a monitor on the SPI
// pins with 10.1's timing, as in lineage_props.sv.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module enoff_props #(parameter N = 2) (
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
    // a read of 0x73 to 0x75 being acted on, up to and including the cycle
    // that acts on CS_n high
    reg rd_new;
    always @(posedge clk)
        if (!rst_n || a_csn) rd_new <= 1'b0;
        else if (a_rise && m_bit == 3'd7 && m_nbyte == 2'd0)
            rd_new <= (m_byte == 8'h73 || m_byte == 8'h74 || m_byte == 8'h75);

    reg all_off;
    always @* begin
        all_off = 1'b1;
        for (k = 0; k < 14; k = k + 1) if (pass[k*8 + 7]) all_off = 1'b0;
        for (k = 0; k < 5; k = k + 1) if (loop[k*8 + 7]) all_off = 1'b0;
    end

    always @(*) if (!init && all_off) begin
        assert (uo_out[7:1] == uo_s0[7:1]);
        if (!rd_new) assert (uo_out[0] == uo_s0[0]);
        assert (uio_out == uio_out_s0);
        assert (uio_oe == uio_oe_s0);
        assert (ui_t == ui_s0);
        assert (sel == sel_s0);
        assert (own == own_s0);
    end
endmodule
