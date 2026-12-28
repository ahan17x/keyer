// The host's SPI transaction read cycle by cycle from SEMANTICS 10.1, 10.2
// and 10.4, for tile_M and chip_T. The including file gives H_CSN, the chip
// select pin as the unit under test sees it. e = the cycle of a byte's
// eighth SCK rise on the pad.
    reg [2:0] h_sck, h_mosi, h_csn;                 // bit i: the pin i + 1 cycles ago
    reg [2:0] h_n;                                  // bits of the byte so far
    reg [6:0] h_sh;
    reg       h_done;                               // e + 3: the byte is complete
    reg [7:0] h_byte;
    reg       h_cmd, h_wr;                          // the byte is the command; a write
    reg [6:0] h_reg;
    reg [7:0] h_idx;                                // index of the data byte, saturating at 254 (10.4)
    reg [3:0] h_nd;                                 // data bytes completed, saturating at 15
    reg       h_ph;                                 // IMEM_DATA: the byte is a high one
    wire      h_on = !h_csn[1];
    wire      h_up = h_sck[1] && !h_sck[2];
    wire      h_dn = !h_sck[1] && h_sck[2];
    wire      h_rd = h_done && !(h_cmd ? h_byte[7] : h_wr);   // a byte after which a read goes on
    always @(posedge clk) begin
        if (!rst_n) begin h_sck <= 3'b000; h_mosi <= 3'b000; h_csn <= 3'b111; end
        else begin
            h_sck <= {h_sck[1:0], ui_in[0]}; h_mosi <= {h_mosi[1:0], ui_in[1]}; h_csn <= {h_csn[1:0], `H_CSN};
        end
        if (!rst_n || !h_on) begin
            h_n <= 3'd0; h_sh <= 7'd0; h_done <= 1'b0; h_byte <= 8'd0; h_cmd <= 1'b1; h_idx <= 8'd0; h_nd <= 4'd0;
            h_ph <= 1'b0;
            if (!rst_n) begin h_wr <= 1'b0; h_reg <= 7'd0; end
        end else begin
            h_done <= h_up && h_n == 3'd7;
            if (h_up) begin
                h_n <= h_n + 3'd1; h_sh <= {h_sh[5:0], h_mosi[1]};
                if (h_n == 3'd7) h_byte <= {h_sh, h_mosi[1]};
            end
            if (h_done) begin
                h_cmd <= 1'b0;
                if (h_cmd) begin h_wr <= h_byte[7]; h_reg <= h_byte[6:0]; end
                else begin
                    if (h_idx != 8'd254) h_idx <= h_idx + 8'd1;
                    if (h_nd != 4'd15) h_nd <= h_nd + 4'd1;
                    h_ph <= !h_ph;
                end
            end
        end
    end
