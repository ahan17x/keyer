/* REVIEW SKETCH (review/p3/c_bitflip): keyer-s5's keyer_front.v with the hardware-timed
 * bit flip added by mk_rtl.py. Not part of the chip. */
/*
 * Keyer-N host front end (SEMANTICS 16.2 and 18, DECISIONS D-062, D-073).
 *
 * Listens to every host SPI transaction with the timing of SEMANTICS 10.1
 * and 10.2 (the same synchronisers and byte timing as keyer_host) and owns
 * six registers that every tile ignores:
 *   0x70 CORESEL  write byte 0 bits N-1:0 = next sel (copied into sel when
 *                 the front end acts on CS_n high); read sel, then 0
 *   0x71 IRQSRC   read bit k = tile k's IRQ (uo_k[1]) when sampled, then 0
 *   0x72 OWN      data byte i (0..13) = own[pin(i)], written at the end of
 *                 e + 4 of that byte; read own[pin(i)] for i = 0..13, then 0
 *   0x73 MCID     read N, then the front-end version (2), then 0
 *   0x74 PASS     data byte i (0..13) = pass[pin(i)], all 8 bits, timing as
 *                 OWN; read pass[pin(i)] for i = 0..13, then 0 (18)
 *   0x75 LOOP     data byte j (0..4) = loop[j], all 8 bits, timing as OWN;
 *                 read loop[j] for j = 0..4, then 0 (18)
 * Byte i of OWN and PASS is stored as own[i], pass[i]; keyer_xbar maps i to
 * the pin (i = 0..7 uio[i], i = 8..13 uo[i-6]). Reads past the listed bytes
 * return 0 for every further byte (the byte counter saturates at 15;
 * spec-questions R26). 0x76 and 0x77 decode as front-end registers with no
 * bytes: a write is ignored and a read returns 0, as a tile would return,
 * which is what an unnamed register does (and costs no decode gate).
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_front #(
    parameter NCORES = 2
) (
    input  wire                 clk,
    input  wire                 rst_n,
    input  wire                 sck,
    input  wire                 mosi,
    input  wire                 csn,
    output reg                  miso,
    input  wire [NCORES-1:0]    irq,          // uo_k[1] of every tile
    output reg  [NCORES-1:0]    sel,          // tile k sees CS_n | ~sel[k]
    output wire [14*NCORES-1:0] own,          // own[i] = own[i*NCORES +: NCORES]
    output wire [14*8-1:0]      pass,         // pass[i] = pass[i*8 +: 8] (PASS byte i)
    output wire [5*8-1:0]       loop,         // loop[j] = loop[j*8 +: 8] (LOOP byte j)
    output wire                 flip_cfg_we,  // 0x76 FLIPN: data byte flip_idx is written
    output wire [3:0]           flip_idx,
    output wire                 flip_ctl_we,  // 0x77 FLIPC: byte 0 is written
    output wire [7:0]           flip_wdata,
    input  wire [7:0]           flip_status   // read of FLIPC byte 0
);
    // register numbers 0x70..0x77: command bits 6:3 = 4'b1110, bits 2:0 below
    localparam [2:0] F_CORESEL = 3'd0, F_IRQSRC = 3'd1, F_OWN = 3'd2, F_MCID = 3'd3,
                     F_PASS = 3'd4, F_LOOP = 3'd5, F_FLIPN = 3'd6, F_FLIPC = 3'd7;
    localparam [7:0] FRONT_VERSION = 8'd3;
    localparam [7:0] NC8 = NCORES[7:0];
    localparam [NCORES-1:0] TILE0 = 1;   // the mask of tile 0

    // ---- synchronisers and edge detection (as keyer_host) ------------------
    reg [2:0] sck_s, mosi_s, csn_s;
    always @(posedge clk) begin
        if (!rst_n) begin sck_s <= 3'b000; mosi_s <= 3'b000; csn_s <= 3'b111; end
        else begin
            sck_s  <= {sck_s[1:0], sck};
            mosi_s <= {mosi_s[1:0], mosi};
            csn_s  <= {csn_s[1:0], csn};
        end
    end
    wire sck_rise = sck_s[1] & ~sck_s[2];
    wire sck_fall = ~sck_s[1] & sck_s[2];
    wire active   = ~csn_s[1];

    // ---- receive -------------------------------------------------------------
    // The eighth rising pad edge of a byte in cycle e is acted on in e + 2;
    // done1 is high in e + 3 (byte complete), done2 in e + 4, when a write
    // is applied (registered at the end of e + 4, SEMANTICS 10.2). shift_in
    // holds the byte from e + 3 until the next rising edge is acted on
    // (e + 10 at the earliest).
    reg [2:0] bitcnt;
    reg [7:0] shift_in;
    reg       done1, done2;
    reg [3:0] byte_idx;          // 0 = command; 1 + i after data byte i - 1; saturates at 15
    reg       is_write;
    reg       hit;               // the command names one of 0x70..0x77
    reg [2:0] rsel;
    reg       load_pending;
    reg [7:0] tx_shift;
    reg [NCORES-1:0] sel_next;
    reg       sel_pend;
    reg [NCORES-1:0] own_r [0:13];
    reg [7:0] pass_r [0:13];
    reg [7:0] loop_r [0:4];

    wire cmd_phase = (byte_idx == 4'd0);
    wire [3:0] data_idx = byte_idx - 4'd1;   // data byte just finished (done2) or about to be sent (load)

    always @(posedge clk) begin
        if (!rst_n || !active) begin
            bitcnt <= 3'd0; done1 <= 1'b0; done2 <= 1'b0; byte_idx <= 4'd0;
            load_pending <= 1'b0; shift_in <= 8'd0;
            if (!rst_n) begin is_write <= 1'b0; hit <= 1'b0; rsel <= 3'd0; end
        end else begin
            done1 <= 1'b0;
            done2 <= done1;
            if (sck_rise) begin
                bitcnt   <= bitcnt + 3'd1;
                shift_in <= {shift_in[6:0], mosi_s[1]};
                if (bitcnt == 3'd7) done1 <= 1'b1;
            end
            if (done2) begin
                if (byte_idx != 4'hF) byte_idx <= byte_idx + 4'd1;
                if (cmd_phase) begin
                    is_write     <= shift_in[7];
                    hit          <= (shift_in[6:3] == 4'b1110);
                    rsel         <= shift_in[2:0];
                    load_pending <= ~shift_in[7];
                end else if (!is_write) begin
                    load_pending <= 1'b1;
                end
            end
            if (sck_fall && load_pending) load_pending <= 1'b0;
        end
    end

    // ---- register writes -----------------------------------------------------
    wire wr_data = done2 & ~cmd_phase & is_write & hit;
    assign flip_cfg_we = wr_data && rsel == F_FLIPN;
    assign flip_ctl_we = wr_data && rsel == F_FLIPC && data_idx == 4'd0;
    assign flip_idx    = data_idx;
    assign flip_wdata  = shift_in;
    integer i;
    always @(posedge clk) begin
        if (!rst_n) begin
            sel      <= TILE0;
            sel_next <= {NCORES{1'b0}};
            sel_pend <= 1'b0;
            for (i = 0; i < 14; i = i + 1) own_r[i] <= TILE0;
            for (i = 0; i < 14; i = i + 1) pass_r[i] <= 8'd0;
            for (i = 0; i < 5; i = i + 1) loop_r[i] <= 8'd0;
        end else begin
            if (wr_data && rsel == F_CORESEL && data_idx == 4'd0) begin
                sel_next <= shift_in[NCORES-1:0];
                sel_pend <= 1'b1;
            end
            // one decoded enable per byte: an array write indexed by the
            // 4-bit data_idx made Yosys build the missing entries 14, 15
            // (and LOOP's 5 to 7) as unreset flops, written never
            for (i = 0; i < 14; i = i + 1) begin
                if (wr_data && rsel == F_OWN && data_idx == i[3:0])
                    own_r[i] <= shift_in[NCORES-1:0];
                if (wr_data && rsel == F_PASS && data_idx == i[3:0])
                    pass_r[i] <= shift_in;
            end
            for (i = 0; i < 5; i = i + 1)
                if (wr_data && rsel == F_LOOP && data_idx == i[3:0])
                    loop_r[i] <= shift_in;
            // the first cycle the front end acts on CS_n high (16.2)
            if (!active && sel_pend) begin
                sel      <= sel_next;
                sel_pend <= 1'b0;
            end
        end
    end

    genvar g;
    generate
        for (g = 0; g < 14; g = g + 1) begin : own_out
            assign own[g*NCORES +: NCORES] = own_r[g];
            assign pass[g*8 +: 8] = pass_r[g];
        end
        for (g = 0; g < 5; g = g + 1) begin : loop_out
            assign loop[g*8 +: 8] = loop_r[g];
        end
    endgenerate

    // ---- read data -------------------------------------------------------------
    // byte data_idx of OWN, PASS and LOOP; 0 past the last byte (16.2, 18)
    reg [NCORES-1:0] own_rd;
    reg [7:0]        pass_rd, loop_rd;
    integer r;
    always @(*) begin
        own_rd = {NCORES{1'b0}}; pass_rd = 8'd0; loop_rd = 8'd0;
        for (r = 0; r < 14; r = r + 1)
            if (data_idx == r[3:0]) begin own_rd = own_r[r]; pass_rd = pass_r[r]; end
        for (r = 0; r < 5; r = r + 1)
            if (data_idx == r[3:0]) loop_rd = loop_r[r];
    end
    reg [7:0] rd_byte;
    always @(*) begin
        rd_byte = 8'd0;
        if (hit) case (rsel)
            F_CORESEL: if (data_idx == 4'd0) rd_byte[NCORES-1:0] = sel;
            F_IRQSRC:  if (data_idx == 4'd0) rd_byte[NCORES-1:0] = irq;
            F_OWN:     rd_byte[NCORES-1:0] = own_rd;
            F_MCID:    if (data_idx == 4'd0) rd_byte = NC8;
                       else if (data_idx == 4'd1) rd_byte = FRONT_VERSION;
            F_PASS:    rd_byte = pass_rd;
            F_LOOP:    rd_byte = loop_rd;
            F_FLIPC:   if (data_idx == 4'd0) rd_byte = flip_status;
            default: ;
        endcase
    end

    // ---- transmit (as keyer_host): MISO 0 unless a read byte is shifted out ----
    always @(posedge clk) begin
        if (!rst_n || !active) begin
            tx_shift <= 8'd0; miso <= 1'b0;
        end else begin
            if (sck_fall) begin
                if (load_pending) tx_shift <= rd_byte;
                else tx_shift <= {tx_shift[6:0], 1'b0};
            end
            miso <= sck_fall ? (load_pending ? rd_byte[7] : tx_shift[6]) : tx_shift[7];
        end
    end
endmodule
