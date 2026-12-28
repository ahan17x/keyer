// Task tile_H / s0tile_H (QA's red team 18, 2026-12-26: findings G and H):
// every strobe the host interface sends into the tile, from the tile's own
// pads. Included before the final endmodule of a copy of the tile. The host
// interface is the frozen module; every other unit is a stand-in with free
// outputs (run.py, free_stub), so nothing is assumed about them. The three
// SPI pads are free too: the reference below is SEMANTICS 10.1 to 10.3 read
// cycle by cycle, and the frozen interface agrees with it for every
// waveform, inside the constraints of 10.1 or not.
//   e        cycle of the pad edge of a byte's eighth SCK rise
//   e + 2    acted on (10.1); e + 3 the byte is complete; e + 4 the strobe
// Checked: which strobe, in which cycle, its thread or bit, and its value.
// Not checked: the address of an IMEM_DATA word, IRQEN, and every read
// (MISO, 10.4), but for the outbox pop.
    reg h_pv = 1'b0;
    always @(posedge clk) h_pv <= 1'b1;
    always @(*) if (!h_pv) assume(!rst_n);

    reg [2:0] h_sck, h_mosi, h_csn;                 // bit i: the pad i + 1 cycles ago
    reg [2:0] h_n;                                  // bits of the byte so far
    reg [6:0] h_sh;
    reg       h_done;                               // e + 3
    reg [7:0] h_byte;
    reg [2:0] h_k;                                  // bytes before this one; 5 = 5 or more
    reg       h_wr, h_ph;                           // write; IMEM_DATA: this byte is a high one
    reg [6:0] h_reg;
    reg [7:0] h_prev;                               // the data byte before this one
    wire      h_on  = !h_csn[1];
    wire      h_up  = h_sck[1] && !h_sck[2];
    always @(posedge clk) begin
        if (!rst_n) begin
            h_sck <= 3'b000; h_mosi <= 3'b000; h_csn <= 3'b111;
            h_n <= 3'd0; h_sh <= 7'd0; h_done <= 1'b0; h_byte <= 8'd0; h_k <= 3'd0;
            h_wr <= 1'b0; h_ph <= 1'b0; h_reg <= 7'd0; h_prev <= 8'd0;
        end else begin
            h_sck <= {h_sck[1:0], ui_in[0]}; h_mosi <= {h_mosi[1:0], ui_in[1]}; h_csn <= {h_csn[1:0], ui_in[2]};
            if (h_done && h_k != 3'd0) h_prev <= h_byte;
            if (!h_on) begin
                h_n <= 3'd0; h_done <= 1'b0; h_k <= 3'd0; h_ph <= 1'b0; h_sh <= 7'd0; h_byte <= 8'd0;
            end else begin
                h_done <= h_up && h_n == 3'd7;
                if (h_up) begin
                    h_n <= h_n + 3'd1; h_sh <= {h_sh[5:0], h_mosi[1]};
                    if (h_n == 3'd7) h_byte <= {h_sh, h_mosi[1]};
                end
                if (h_done) begin
                    if (h_k != 3'd5) h_k <= h_k + 3'd1;
                    if (h_k == 3'd0) begin h_wr <= h_byte[7]; h_reg <= h_byte[6:0]; end
                    else h_ph <= !h_ph;
                end
            end
        end
    end
    // e + 4: what the byte that completed in e + 3 does
    reg        s_w, s_r;                            // a data byte of a write, of a read
    reg [2:0]  s_k;                                 // which: 1 = data byte 0
    reg [6:0]  s_reg;
    reg [7:0]  s_v, s_p;
    reg        s_ph, s_stop;
    always @(posedge clk) begin
        s_w <= rst_n && h_done && h_k != 3'd0 && h_wr;
        s_r <= rst_n && h_done && h_k != 3'd0 && !h_wr;
        s_k <= h_k; s_reg <= h_reg; s_v <= h_byte; s_p <= h_prev; s_ph <= h_ph;
        s_stop <= running == 2'b00;
    end
    wire s_b0 = s_w && s_k == 3'd1, s_b1 = s_w && s_k == 3'd2, s_b2 = s_w && s_k == 3'd3;
    always @(*) if (h_pv && rst_n) begin
        assert(run_we == (s_b0 && s_reg == 7'h00));                                        // CTRL
        if (run_we) assert(run_val == s_v[1:0]);
        assert(rst_pulse == ((s_b0 && s_reg == 7'h00) ? s_v[3:2] : 2'b00));
        assert(fifo_clr == ((s_b0 && s_reg == 7'h0E) ? s_v[3:0] : 4'd0));                  // FIFOCLR
        assert(inbox_push == {s_w && s_reg == 7'h08, s_w && s_reg == 7'h06});              // INBOX0/1
        if (inbox_push != 2'b00) assert(inbox_wdata == s_v);
        assert(outbox_pop == {s_r && s_reg == 7'h09, s_r && s_reg == 7'h07});              // OUTBOX0/1 reads
        assert(pinmode_we == (s_b0 && s_reg == 7'h0B));                                    // PINMODE
        if (pinmode_we) assert(pinmode_val == s_v);
        assert(host_imem_we == (s_w && s_reg == 7'h05 && s_ph && s_stop));                 // IMEM_DATA
        if (host_imem_we) assert(host_imem_wdata == {s_v, s_p});
        assert(!(host_imem_we && host_imem_re));                                           // tile_U assumes this
        assert(host_cr_we == (s_b0 && s_reg == 7'h11));                                    // CR_CTRL
        if (host_cr_we) assert(host_cr_val == s_v);
        assert(cap_cfg_we == (s_b1 && s_reg == 7'h12));                                    // CAP_CFG
        if (cap_cfg_we) assert(cap_cfg_val == {s_v, s_p});
        assert(rep_cfg_we == (s_b0 && s_reg == 7'h14));                                    // REP_CFG
        if (rep_cfg_we) assert(rep_cfg_val == s_v);
`ifdef Q_S0
        assert(pc_we == {s_b0 && s_reg == 7'h03, s_b0 && s_reg == 7'h02});                 // PC0/1 (19)
        assert(cap_buf_we == (s_b1 && s_reg == 7'h13) && rep_buf_we == (s_b1 && s_reg == 7'h15));
        if (cap_buf_we) assert(cap_buf_val == {s_v, s_p});
        if (rep_buf_we) assert(rep_buf_val == {s_v, s_p});
`else
        assert(pc_we == {(s_b0 || s_b1) && s_reg == 7'h03, (s_b0 || s_b1) && s_reg == 7'h02});
        if (pc_we != 2'b00) assert(pc_hi == s_b1);
        assert(cap_buf_we == ((s_b0 || s_b1 || s_b2) && s_reg == 7'h13));                  // CAP_BUF
        assert(rep_buf_we == ((s_b0 || s_b1 || s_b2) && s_reg == 7'h15));                  // REP_BUF
        if (cap_buf_we) assert(cap_buf_val == s_v);
        if (rep_buf_we) assert(rep_buf_val == s_v);
        if (cap_buf_we || rep_buf_we) assert(buf_idx == (s_b0 ? 2'd0 : s_b1 ? 2'd1 : 2'd2));
`endif
        if (pc_we != 2'b00) assert(pc_val == s_v);
    end
