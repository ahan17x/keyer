/*
 * Keyer-N host front end (SEMANTICS 16.2, DECISIONS D-062).
 *
 * Listens to every host SPI transaction with the timing of SEMANTICS 10.1
 * and 10.2 (the same synchronisers and byte timing as keyer_host) and owns
 * four registers that every tile ignores:
 *   0x70 CORESEL  write byte 0 bits N-1:0 = next sel (copied into sel when
 *                 the front end acts on CS_n high); read sel, then 0
 *   0x71 IRQSRC   read bit k = tile k's IRQ (uo_k[1]) when sampled, then 0
 *   0x72 OWN      data byte i (0..13) = own[pin(i)], written at the end of
 *                 e + 4 of that byte; read own[pin(i)] for i = 0..13, then 0
 *   0x73 MCID     read N, then 1, then 0
 * Byte i of OWN is stored as own[i]; keyer_xbar maps i to the pin (i = 0..7
 * uio[i], i = 8..13 uo[i-6]). Reads past the listed bytes return 0 for every
 * further byte (the byte counter saturates at 15; spec-questions R26).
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
    output wire [14*NCORES-1:0] own           // own[i] = own[i*NCORES +: NCORES]
);
    // register numbers 0x70..0x73: command bits 6:2 = 5'b11100, bits 1:0 below
    localparam [1:0] F_CORESEL = 2'd0, F_IRQSRC = 2'd1, F_OWN = 2'd2, F_MCID = 2'd3;
    localparam [7:0] FRONT_VERSION = 8'd1;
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
    reg       hit;               // the command names one of 0x70..0x73
    reg [1:0] rsel;
    reg       load_pending;
    reg [7:0] tx_shift;
    reg [NCORES-1:0] sel_next;
    reg       sel_pend;
    reg [NCORES-1:0] own_r [0:13];

    wire cmd_phase = (byte_idx == 4'd0);
    wire [3:0] data_idx = byte_idx - 4'd1;   // data byte just finished (done2) or about to be sent (load)

    always @(posedge clk) begin
        if (!rst_n || !active) begin
            bitcnt <= 3'd0; done1 <= 1'b0; done2 <= 1'b0; byte_idx <= 4'd0;
            load_pending <= 1'b0; shift_in <= 8'd0;
            if (!rst_n) begin is_write <= 1'b0; hit <= 1'b0; rsel <= 2'd0; end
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
                    hit          <= (shift_in[6:2] == 5'b11100);
                    rsel         <= shift_in[1:0];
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
    integer i;
    always @(posedge clk) begin
        if (!rst_n) begin
            sel      <= TILE0;
            sel_next <= {NCORES{1'b0}};
            sel_pend <= 1'b0;
            for (i = 0; i < 14; i = i + 1) own_r[i] <= TILE0;
        end else begin
            if (wr_data && rsel == F_CORESEL && data_idx == 4'd0) begin
                sel_next <= shift_in[NCORES-1:0];
                sel_pend <= 1'b1;
            end
            if (wr_data && rsel == F_OWN && byte_idx != 4'hF)
                own_r[data_idx] <= shift_in[NCORES-1:0];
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
        end
    endgenerate

    // ---- read data -------------------------------------------------------------
    reg [7:0] rd_byte;
    always @(*) begin
        rd_byte = 8'd0;
        if (hit) case (rsel)
            F_CORESEL: if (data_idx == 4'd0) rd_byte[NCORES-1:0] = sel;
            F_IRQSRC:  if (data_idx == 4'd0) rd_byte[NCORES-1:0] = irq;
            F_OWN:     if (byte_idx != 4'hF) rd_byte[NCORES-1:0] = own_r[data_idx];
            F_MCID:    if (data_idx == 4'd0) rd_byte = NC8;
                       else if (data_idx == 4'd1) rd_byte = FRONT_VERSION;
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
