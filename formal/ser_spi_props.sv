// keyer_ser mode 3, the SPI master (SEMANTICS 15.8, DECISIONS D-087),
// formal/ser.sby tasks `spi` (unbounded, abc pdr) and `spi_cover`.
//
// One engine with every input free, as in ser_stuff_props.sv: SERCFG with
// any value at any time (any mode, so mode 3 is entered and left, and a
// frame of any mode is aborted; any cpol, cpha, msb, rxen, owner, pair),
// SERTX with any byte at any time, any SERRX and SERST, any tick pattern
// on either thread, any uio levels, and any MISO pad levels. MISO reaches
// the engine through a model of the pin unit's two-flop synchroniser (5.2),
// so the properties speak of the pad. A reset in cycle 0 is assumed. Only the engine's ports are observed; its registers are not
// read. The core's contract that a SERTX completes only when tx_full = 0
// (15.2) is assumed, as the holding register is mirrored from tx_we. The
// pins of all four pairs are modelled as the engine's pin port
// leaves them (every uio pin push-pull, no other writer), as in
// ser_stuff_props.sv.
//
// In mode 3 (the configuration of the last SERCFG has mode 3):
// P1  Pins. Every engine write goes to pair k only (pin_k = k), drives
//     (uio_oe 1, uio_out written) and names at least one pin; writes happen
//     only in symbol ticks (or as the abort's idle(3)). Outside mode 3
//     every write names both pins of the pair (modes 1 and 2 unchanged).
// P2  SCK is a clean clock: once the engine has written SCK in this
//     configuration, each of its SCK writes changes the level.
// P3  SCK rests at cpol: whenever the transmitter is idle after the engine
//     has written SCK, uio_out[P] = cpol and uio_oe[P] = 1 (every frame ends
//     with SCK at cpol).
// P4  Abort: a SERCFG while the transmitter is busy writes only SCK, to
//     cpol of the configuration it replaces, on its pair; the next cycle
//     SCK is there and driven.
// P5  16 SCK edges per byte: between two bytes taken from the holding
//     register the engine writes SCK exactly 16 times, and from the last
//     byte taken to the return to idle as well; never more than 16.
// P6  MOSI: at every sampling edge (the leading SCK edge if cpha = 0, the
//     trailing one if cpha = 1) MOSI is not written in the same cycle, is
//     driven, and carries bit i of the byte being sent, i counting the
//     sampling edges of that byte, in the order msb selects; at most 8 per
//     byte.
// P7  MISO: bit i of a received byte is the MISO pad level in the cycle of
//     the first symbol tick after the tick that wrote bit i's sampling
//     edge (15.8, "So bit i of a byte is ..."), bits counted across frames
//     from the last SERCFG. Two cycles after that tick, a byte's last bit
//     is captured: with rxen = 1, the next cycle rx_valid is 1 and SERRX
//     returns the byte (if rx_valid was 0), or rx_ovr (status bit 7) is 1
//     (if it was 1). With rxen = 0, rx_valid never rises. While the capture
//     takes bytes (cap_take, 15.9 c) a completed byte does neither.
// P8  Mode 3 raises no frame status: rx_end, rx_state = DATA and the bits
//     5, 6, 8, 9, 10 of the status word stay 0 in mode 3.
// P9  Capture group 7 (15.9 c, D-092), cap_take free in every cycle: in
//     mode 3 byte_done is 1 exactly in the cycle a byte's last bit is
//     captured with rxen = 1, byte_v is then the byte of P7's reference,
//     frame_end stays 0; if cap_take is 1 in that cycle the byte reaches
//     neither rx_hold (a valid byte stays), rx_valid nor rx_ovr.
`default_nettype none
module ser_spi_props (
    input wire        clk,
    input wire        rst_n,
    input wire        cfg_we,
    input wire [7:0]  cfg_val,
    input wire        cfg_tid,
    input wire        tx_we,
    input wire [7:0]  tx_val,
    input wire        tx_val_c,
    input wire        rx_ack,
    input wire        st_ack,
    input wire [31:0] period,
    input wire [1:0]  tm_tick,
    input wire [7:0]  level,
    input wire [3:0]  miso_pad,
    input wire        cap_take
);
    reg f_init = 1'b1;
    always @(posedge clk) f_init <= 1'b0;
    always @(*) if (f_init) assume(!rst_n);
    // the core's contract: SERTX completes only when tx_full = 0 (15.2)
    always @(*) assume(!(tx_we && tx_full));

    // the pin unit's synchroniser for MISO: level(c) = pad(c - 2) (5.2)
    reg [3:0] f_s1, f_s2;
    always @(posedge clk)
        if (!rst_n) begin f_s1 <= 4'd0; f_s2 <= 4'd0; end
        else begin f_s1 <= miso_pad; f_s2 <= f_s1; end

    wire        pin_valid, pin_drive, pin_wout, pin_p, pin_n, tx_full, tx_idle, rx_valid, rx_end;
    wire [1:0]  pin_k, pin_sel;
    wire [15:0] rd_st, rd_rx;
    wire        byte_done, frame_end, tx_runout;
    wire [7:0]  byte_v;
    keyer_ser dut (
        .clk(clk), .rst_n(rst_n), .cfg_we(cfg_we), .cfg_val(cfg_val), .cfg_tid(cfg_tid),
        .tx_we(tx_we), .tx_val(tx_val), .tx_val_c(tx_val_c), .rx_ack(rx_ack), .st_ack(st_ack),
        .period(period), .tm_tick(tm_tick), .level(level), .miso_lv(f_s2),
        .pin_valid(pin_valid), .pin_sel(pin_sel), .pin_k(pin_k), .pin_drive(pin_drive),
        .pin_wout(pin_wout), .pin_p(pin_p), .pin_n(pin_n),
        .rd_st(rd_st), .rd_rx(rd_rx), .tx_full(tx_full), .tx_idle(tx_idle),
        .rx_valid(rx_valid), .rx_end(rx_end),
        .cap_take(cap_take), .byte_done(byte_done), .byte_v(byte_v), .frame_end(frame_end),
        .tx_runout(tx_runout));

    // ---- the configuration, from the SERCFG strobe -------------------------
    reg  [7:0] f_cfg;
    reg        f_owner;
    always @(posedge clk)
        if (!rst_n) begin f_cfg <= 8'd0; f_owner <= 1'b0; end
        else if (cfg_we) begin f_cfg <= cfg_val; f_owner <= cfg_tid; end
    wire       m3   = (f_cfg[1:0] == 2'd3);
    wire       cpol = f_cfg[2];
    wire       cpha = f_cfg[3];
    wire       rxen = f_cfg[4];
    wire       msb  = f_cfg[5];
    wire [1:0] kk   = f_cfg[7:6];
    wire       tick = (f_cfg[1:0] != 2'd0) && tm_tick[f_owner];
    wire       tick3 = m3 && tm_tick[f_owner];

    // ---- uio_out / uio_oe as the engine's writes leave them ---------------
    reg  [7:0] f_out, f_oe;
    wire [7:0] wmask = pin_valid ? ({6'd0, pin_sel} << {pin_k, 1'b0}) : 8'd0;
    always @(posedge clk)
        if (!rst_n) begin f_out <= 8'd0; f_oe <= 8'd0; end
        else begin
            f_oe <= (f_oe & ~wmask) | ({8{pin_drive}} & wmask);
            if (pin_wout) f_out <= (f_out & ~wmask) | ({4{pin_n, pin_p}} & wmask);
        end
    wire sck    = f_out[{kk, 1'b0}];          // uio_out[P], during c
    wire sck_oe = f_oe[{kk, 1'b0}];
    wire mosi   = f_out[{kk, 1'b1}];
    wire mosi_oe = f_oe[{kk, 1'b1}];

    // engine writes of SCK and MOSI in mode 3 (not the abort's)
    wire wP = m3 && !cfg_we && pin_valid && pin_sel[0];
    wire wN = m3 && !cfg_we && pin_valid && pin_sel[1];
    wire samp = wP && (pin_p == (cpha ? cpol : !cpol));   // a sampling edge is written

    // ---- previous-cycle observations ---------------------------------------
    reg f_live, f_cfgq, f_fullq, f_idleq, f_validq;
    always @(posedge clk) begin
        f_live <= rst_n; f_cfgq <= cfg_we; f_fullq <= tx_full; f_idleq <= tx_idle;
        f_validq <= rx_valid;
    end
    wire live = !f_init && rst_n && f_live;
    // the transmitter took the holding register at the end of the last cycle
    // (tx_full falls only by a take or a SERCFG; SERTX needs tx_full = 0)
    wire took  = live && !f_cfgq && f_fullq && !tx_full;
    // the transmitter returned to idle at the end of the last cycle
    wire ended = live && !f_cfgq && !f_idleq && tx_idle;

    // ---- P2, P3, P5, P6 bookkeeping -----------------------------------------
    reg       f_known;      // the engine wrote SCK since the last SERCFG
    reg       f_first;      // no byte taken since the last SERCFG
    reg [4:0] f_e;          // SCK writes since the last take
    reg [7:0] f_hold;       // the holding register's byte (SERTX)
    reg [7:0] f_cur;        // the byte being sent
    reg [3:0] f_i;          // its sampling edges so far
    wire [7:0] cur = took ? f_hold : f_cur;
    wire [3:0] i   = took ? 4'd0 : f_i;
    wire       bit_i = msb ? cur[3'd7 - i[2:0]] : cur[i[2:0]];
    always @(posedge clk)
        if (!rst_n || cfg_we) begin
            f_known <= 1'b0; f_first <= 1'b1; f_e <= 5'd0; f_i <= 4'd0;
            if (!rst_n) f_hold <= 8'd0;
            if (!rst_n) f_cur <= 8'd0;
        end else begin
            if (wP) f_known <= 1'b1;
            if (took) f_first <= 1'b0;
            f_e <= (took ? 5'd0 : f_e) + {4'd0, wP};
            if (tx_we) f_hold <= tx_val;
            if (took) f_cur <= f_hold;
            f_i <= i + {3'd0, samp};
        end

    // ---- P4: an abort of mode 3 in the last cycle ---------------------------
    wire abort3 = cfg_we && !tx_idle && m3;
    reg       f_ab, f_ab_cpol;
    reg [1:0] f_ab_k;
    always @(posedge clk) begin
        f_ab <= rst_n && abort3; f_ab_cpol <= cpol; f_ab_k <= kk;
    end

    // ---- P7: the MISO reference, from the pad -------------------------------
    reg       f_pend;       // a sampling edge was written, no tick since
    reg [7:0] f_rsh;        // received bits
    reg [2:0] f_rn;
    reg [1:0] f_due;        // a byte's last bit was sampled 2 or 1 cycles ago (count down)
    reg [7:0] f_rbyte;      // the last complete byte
    wire       d    = miso_pad[kk];
    wire [7:0] rv   = msb ? {f_rsh[6:0], d} : {d, f_rsh[7:1]};
    wire       samp_now = tick3 && f_pend;   // the pad is sampled in this cycle
    always @(posedge clk)
        if (!rst_n || cfg_we) begin
            f_pend <= 1'b0; f_rsh <= 8'hFF; f_rn <= 3'd0; f_due <= 2'd0;
            if (!rst_n) f_rbyte <= 8'd0;
        end else begin
            if (tick3) f_pend <= samp;
            f_due <= {1'b0, f_due[1]};
            if (samp_now) begin
                f_rsh <= rv; f_rn <= f_rn + 3'd1;
                if (f_rn == 3'd7) begin f_rbyte <= rv; f_due <= 2'd2; end
            end
        end
    reg f_cap, f_cap_v, f_cap_en;   // the capture cycle was the last cycle; rx_valid then; rxen
    reg f_cap_tk, f_cap_ack, f_cap_ovr;   // and cap_take, SERRX, rx_ovr then
    reg [7:0] f_cap_rx;                   // and rd_rx's byte then
    always @(posedge clk) begin
        f_cap <= rst_n && !cfg_we && f_due == 2'd1;
        f_cap_v <= rx_valid; f_cap_en <= rxen;
        f_cap_tk <= cap_take; f_cap_ack <= rx_ack; f_cap_ovr <= rd_st[7]; f_cap_rx <= rd_rx[7:0];
    end

    always @(*) if (!f_init && rst_n) begin
        // P1
        if (pin_valid) assert(pin_sel != 2'd0 && pin_k == kk);
        if (pin_valid && !cfg_we) assert(tick);
        if (pin_valid && !cfg_we && !m3) assert(pin_sel == 2'b11);
        if (m3 && pin_valid) assert(pin_drive && pin_wout);
        // P2
        if (wP && f_known) assert(pin_p != sck);
        // P3
        if (m3 && f_known && tx_idle) assert(sck == cpol && sck_oe);
        // P4 (the write)
        if (abort3) assert(pin_valid && pin_sel == 2'b01 && pin_p == cpol);
        if (cfg_we && tx_idle) assert(!pin_valid);
        // P5
        if (m3) assert(f_e <= 5'd16);
        if (m3 && took) assert(f_e == (f_first ? 5'd0 : 5'd16));
        if (m3 && ended) assert(f_e == 5'd16);
        // P6
        if (samp) assert(!wN && mosi_oe && mosi == bit_i && i < 4'd8);
        // P8
        if (m3) assert(!rx_end && rd_st[3] == 1'b0 && rd_st[6:5] == 2'b00 && rd_st[10:8] == 3'd0);
    end
    // P4 (the state it leaves)
    always @(*) if (!f_init && f_ab)
        assert(f_out[{f_ab_k, 1'b0}] == f_ab_cpol && f_oe[{f_ab_k, 1'b0}]);
    // P7: rx_valid rises in mode 3 only through a capture, and the capture
    // delivers the reference byte
    always @(*) if (live && m3 && !f_cfgq) begin
        if (!f_validq && rx_valid) assert(f_cap && f_cap_en && !f_cap_tk && rd_rx[7:0] == f_rbyte);
        if (f_cap && f_cap_en && !f_cap_tk && !f_cap_v) assert(rx_valid && rd_rx == {8'd0, f_rbyte});
        if (f_cap && f_cap_en && !f_cap_tk && f_cap_v) assert(rd_st[7]);
        // P9: a byte the capture takes leaves rx_hold, rx_valid and rx_ovr alone
        if (f_cap && f_cap_tk)
            assert(rd_st[7] == f_cap_ovr && rx_valid == (f_cap_v && !f_cap_ack) &&
                   (!rx_valid || rd_rx[7:0] == f_cap_rx));
    end
    // P9: the byte reported to the capture (15.9 c)
    always @(*) if (live && m3) begin
        assert(byte_done == (rxen && f_due == 2'd1));
        if (byte_done) assert(byte_v == f_rbyte);
        assert(!frame_end);
    end

    // non-vacuity (task spi_cover)
    always @(*) if (!f_init && rst_n && f_live) begin
        cover(m3 && !cpha && f_cap && f_cap_en && rx_valid);       // a byte received, cpha 0
        cover(m3 && cpha && msb && f_cap && f_cap_en && rx_valid); // the same, cpha 1, MSB first
        cover(m3 && took && !f_first);                             // a second byte taken
        cover(m3 && ended && cpol);                                // a frame ends, cpol 1
        cover(abort3 && f_known && sck != cpol);                   // an abort mid-bit
        cover(m3 && f_cap && f_cap_en && f_cap_tk);                // a byte taken by the capture
    end
endmodule
