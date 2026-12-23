/*
 * Keyer: serializer engine (docs/SEMANTICS.md section 15, design note
 * docs/SERIALIZER.md, DECISIONS D-036).
 *
 * One engine shared by both threads: a transmitter and a receiver for the
 * pin pair P = uio[2k], N = uio[2k+1], NRZI (mode 1) or Manchester (mode 2)
 * line coding, optional bit stuffing, CRC-5 (receive) and CRC-16 / CRC-32
 * in one 32-bit register. Half duplex: the receiver runs only while the
 * transmitter is idle (15.4).
 *
 * Timing: the symbol tick is the owner thread's timer tick, taken from the
 * core's registered period / prescale (tm_tick[t] = period[t] != 0 and
 * prescale[t] = 0, 15.1). Everything the core reads from here (rd_st,
 * rd_rx, tx_full, tx_idle, rx_valid, rx_end) is a flop or one gate level
 * from flops, so the engine adds no depth behind the instruction decode:
 * the byte / status selection of SERRX (rd_rx) is made here from rx_valid,
 * and the core only chooses rd_rx or rd_st by the function field, in
 * parallel with its own decode.
 *
 * Inputs from the core are one-cycle strobes of the executing thread's
 * committed instruction: cfg_we (SERCFG), tx_we (SERTX, SERTXC, SERI,
 * SERIC; only when tx_full = 0), rx_ack (SERRX taking a byte or a frame
 * end), st_ack (SERST). A SERCFG overrides every engine update of its
 * cycle and suppresses the engine's pin write (15.2); if it aborts a frame
 * (tx_state != IDLE) it writes idle(m, P, N) of the configuration it
 * replaces instead (15.1, 15.2, DECISIONS D-039).
 *
 * rx_drop (status bit 10, 15.5, 15.7): set by a frame start that discards
 * an untaken byte or frame end, cleared by a read of the status word
 * (st_ack, or rx_ack with rx_valid = 0) and by SERCFG; the set wins.
 *
 * The pin write leaves on pin_*: pin_valid, the pair k, pin_drive (the
 * uio_oe value written), pin_wout (uio_out <= pin_p / pin_n is written
 * too). line(s) / se0(): drive 1, wout 1. NRZI tail release: drive 0,
 * wout 0 (uio_out unchanged). Abort, mode 1: drive 0, wout 1, J (P 0,
 * N 1); mode 2: se0(). keyer_pins applies it only to push-pull pins
 * (od_mask' of 15.1).
 *
 * Mode 3 (15.8, DECISIONS D-087) is an SPI master on the same engine: SCK
 * on P, MOSI on N, MISO the input pin 11 + k (miso_lv[k] = level(c)[11 + k],
 * through the pin unit's synchroniser). cfg bits 2, 3, 5 are read as cpol,
 * cpha, msb. The transmitter reuses tx_sh, tx_n, tx_half (the SCK phase:
 * 1 after a leading edge), tx_state (IDLE, DATA, TAIL) and the holding
 * register; the receive side reuses rx_sh, rx_n, rx_hold, rx_valid, rx_ovr.
 * Two registers are its own: rx_pend (a sampling edge was written at the
 * previous tick) and rx_pipe (a capture due in 2 or 1 cycles). rx_pipe is a
 * 2-bit shift register: a tick with rx_pend loads 2 (2'b10), every other
 * cycle shifts right, so 2 -> 1 -> 0 = rx_pipe - 1 on the reachable values
 * 0, 1, 2, and a capture is taken when rx_pipe[0] = 1 (rx_pipe = 1). Both
 * are 0 outside mode 3 (only a mode-3 tick loads them, SERCFG clears them),
 * so the capture needs no mode gate. A mode-3 write names its pins on
 * pin_sel ({N, P}); every write of modes 1 and 2 has pin_sel = 2'b11.
 *
 * Stage 3b (15.9, DECISIONS D-092): mode 2 receives on the input pin
 * R = 11 + k (miso_lv[k], the pin mode 3 reads as MISO) with its own
 * previous-level flop rx_lr (rx_lr(c + 1) = level(c)[11 + k] in every cycle,
 * not touched by SERCFG); mode 1 still reads P and rx_last. The mode-2 reload
 * after a mid-bit edge is T + (T >> 1) - 2 + (T & 1). Capture and replay
 * group 7 (keyer_capture) is this engine: byte_done / byte_v / frame_end
 * report a received byte and the end of a frame from DATA, and cap_take
 * (capture group 7 armed, no ARM landing) keeps the byte out of rx_hold,
 * rx_valid and rx_ovr; tx_runout is the transmitter's data running out
 * (15.3 rule 4 / 15.8 rule 3 with tx_n = 7 and tx_full = 0), the replay's
 * group-7 underrun. A replay write of the holding register arrives on tx_we
 * like a SERTX (the tile merges the two; they never meet in one cycle).
 *
 * REVIEW SKETCH (review/p3/b_clock_recovery, not part of the chip): the
 * Manchester receiver keeps its window on a filtered phase instead of on the
 * last mid-bit edge. The window (rx_w = 1) is split by the new flop rx_l into
 * the cycles before the expected one (rx_l = 0, rx_cnt != 0), the expected
 * cycle (rx_l = 0, rx_cnt = 0) and the cycles after it (rx_l = 1). A mid-bit
 * edge before or after the expected cycle is counted in rx_fd (side) and
 * rx_fm (count); until FK of one side have come, less FW for every edge on
 * time or on the other side, the reload is one cycle longer (early edge) or
 * shorter (late edge), so the next expected cycle stays where it was. FK = 1
 * is the frozen receiver (every edge is followed). An edge in the idle state (rx_l = 1, rx_cnt = 0)
 * re-times the receiver as before and clears the filter.
 *
 * Register names and widths are those of SEMANTICS 13 / 15.1 / 15.8 / 15.9:
 * the lockstep harness reads them by name. All are reset to 0 by rst_n only.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_ser_cr #(
    parameter [4:0] FK = 5'd16,         // edges of one side before the phase moves (2 to 16)
    parameter [3:0] FW = 4'd1           // what an edge on time or on the other side takes off
) (
    input  wire        clk,
    input  wire        rst_n,
    // instructions committed by the executing thread, one-cycle strobes
    input  wire        cfg_we,          // SERCFG rs
    input  wire [7:0]  cfg_val,         // rs[7:0]
    input  wire        cfg_tid,         // the executing thread: the new owner
    input  wire        tx_we,           // SERTX / SERTXC / SERI / SERIC completes
    input  wire [7:0]  tx_val,          // the byte
    input  wire        tx_val_c,        // 1: the byte is in the CRC (SERTXC, SERIC)
    input  wire        rx_ack,          // SERRX completes (byte or frame end)
    input  wire        st_ack,          // SERST completes (reads the status word)
    // both threads' timers (registered state of the core)
    input  wire [31:0] period,          // {period[1], period[0]}
    input  wire [1:0]  tm_tick,         // bit t: period[t] != 0 and prescale[t] = 0
    // pins
    input  wire [7:0]  level,           // level(c)[7:0]: the uio pins
    input  wire [3:0]  miso_lv,         // level(c)[14:11]: MISO of pair k is bit k (15.8)
    output wire        pin_valid,
    output wire [1:0]  pin_sel,         // the pins written, {N, P}: 2'b11 except in mode 3
    output wire [1:0]  pin_k,
    output wire        pin_drive,       // uio_oe value
    output wire        pin_wout,        // 1: uio_out <= pin_p / pin_n as well
    output wire        pin_p,
    output wire        pin_n,
    // to the core, all from flops
    output wire [15:0] rd_st,           // status(c) (15.7)
    output wire [15:0] rd_rx,           // SERRX result: zext(rx_hold) if rx_valid, else status
    output reg         tx_full,
    output wire        tx_idle,         // tx_state = IDLE
    output reg         rx_valid,
    output reg         rx_end,
    // capture and replay group 7 (15.9 c)
    input  wire        cap_take,        // the capture takes bytes: they do not go to rx_hold
    output wire        byte_done,       // a byte completes (15.5 rx_n = 7 in DATA; 15.8 with rxen)
    output wire [7:0]  byte_v,          // the byte v
    output wire        frame_end,       // end() runs from rx_state = DATA
    output wire        tx_runout        // the transmitter's data runs out in this cycle
);
    localparam [1:0] TX_IDLE = 2'd0, TX_DATA = 2'd1, TX_CRC = 2'd2, TX_TAIL = 2'd3;

    // ---- state (15.1) ------------------------------------------------------
    reg [7:0]  cfg;
    reg        owner;
    reg [7:0]  tx_hold;
    reg        tx_hold_c;
    reg [1:0]  tx_state;
    reg [7:0]  tx_sh;
    reg        tx_c, tx_app;
    reg [4:0]  tx_n;
    reg        tx_half, tx_bit;
    reg [2:0]  tx_ones;
    reg        tx_line;
    reg [31:0] crc_m;
    reg [4:0]  crc5;
    reg        rx_state;
    reg [7:0]  rx_sh;
    reg [2:0]  rx_n;
    reg [2:0]  rx_ones;
    reg        rx_psym, rx_last;
    reg [15:0] rx_cnt;
    reg        rx_w, rx_first;
    reg [7:0]  rx_hold;
    reg        rx_ovr, rx_serr, rx_ferr, rx_c5ok, rx_cok;
    reg        rx_drop;
    reg        rx_pend;                 // 15.8
    reg [1:0]  rx_pipe;                 // 15.8: 0, 1 or 2 (shift register, see above)
    reg        rx_lr;                   // 15.9 a: level of pin 11 + k in the previous cycle
    reg        rx_l;                    // sketch: the window is past the expected cycle
    reg        rx_fd;                   // sketch: side of the edges counted (1: late)
    reg [3:0]  rx_fm;                   // sketch: how many (0 to FK - 1)

    // ---- configuration fields ---------------------------------------------
    wire       mode_on = cfg[0] ^ cfg[1];   // mode 1 or 2
    wire       mode3   = cfg[0] & cfg[1];   // mode 3, SPI master (15.8)
    wire       m1      = cfg[0];            // with mode_on: 1 = NRZI, 0 = Manchester
    wire       stuff   = cfg[2];
    wire       crc32   = cfg[3];
    wire       rxen    = cfg[4];
    wire       rxskip  = cfg[5];
    wire [1:0] k       = cfg[7:6];
    wire       cpol    = cfg[2];            // mode 3 (15.8): the bits stuff, crc32, rxskip
    wire       cpha    = cfg[3];
    wire       msb     = cfg[5];
    assign pin_k = k;

    wire [15:0] T     = owner ? period[31:16] : period[15:0];   // T(c)
    wire        tm    = owner ? tm_tick[1] : tm_tick[0];
    wire        tick  = mode_on & tm;                          // symbol tick, modes 1 and 2
    wire        tick3 = mode3 & tm;                            // symbol tick, mode 3

    wire [31:0] poly_m = crc32 ? 32'hEDB88320 : 32'h0000A001;
    wire [31:0] init_m = crc32 ? 32'hFFFFFFFF : 32'h0000FFFF;
    wire [31:0] res_m  = crc32 ? 32'hDEBB20E3 : 32'h0000B001;
    wire [4:0]  w_last = crc32 ? 5'd31 : 5'd15;                // W - 1

    wire [31:0] crc_m_sh = {1'b0, crc_m[31:1]};
    wire [4:0]  crc5_sh  = {1'b0, crc5[4:1]};

    // the pair's levels during c
    wire sym  = level[{k, 1'b0}];
    wire nsym = level[{k, 1'b1}];

    // ---- status (15.7) -----------------------------------------------------
    assign tx_idle = (tx_state == TX_IDLE);
    assign rd_st   = {5'd0, rx_drop, rx_ferr, rx_serr, rx_ovr, rx_cok, rx_c5ok, rx_end,
                      rx_state, rx_valid, ~tx_idle, tx_full};
    assign rd_rx   = rx_valid ? {8'd0, rx_hold} : rd_st;

    // ---- transmitter (15.3): next state for a symbol tick -------------------
    reg [7:0]  t_sh;
    reg        t_c, t_app, t_take;          // t_take: the holding register is taken
    reg [1:0]  t_state;
    reg [4:0]  t_n;
    reg        t_half, t_bit, t_line;
    reg [2:0]  t_ones;
    reg        t_crc_we;
    reg [31:0] t_crc;
    reg        t_pv;                        // a pin write (before the SERCFG override)
    reg        t_drive, t_pp, t_pn;         // its oe value (1: line / se0, 0: release) and levels
    reg        e_do, e_b, c_do, e_s;        // emit(e_b), count(e_b), NRZI symbol
    reg [1:0]  t_sel;                       // the pins written, {N, P}
    reg        t_pend;                      // mode 3: a sampling edge is written
    reg        t_out;                       // the data runs out (15.9 c's underrun)
    reg [7:0]  t_nx;                        // mode 3: next(tx_sh)

    // mode 3: out(sh) and next(sh) (15.8)
    wire       out_hold = msb ? tx_hold[7] : tx_hold[0];
    wire       out_sh   = msb ? tx_sh[7] : tx_sh[0];
    wire       out_nx   = msb ? tx_sh[6] : tx_sh[1];

    always @(*) begin
        t_sh = tx_sh; t_c = tx_c; t_app = tx_app; t_take = 1'b0;
        t_state = tx_state; t_n = tx_n;
        t_half = tx_half; t_bit = tx_bit; t_line = tx_line; t_ones = tx_ones;
        t_crc_we = 1'b0; t_crc = crc_m;
        t_pv = 1'b0; t_drive = 1'b1; t_pp = 1'b0; t_pn = 1'b0;
        e_do = 1'b0; e_b = 1'b0; c_do = 1'b0; e_s = 1'b0;
        t_sel = 2'b11; t_pend = 1'b0; t_out = 1'b0;
        // the shift of a data bit: right, or left in mode 3 with msb = 1
        t_nx = (mode3 & msb) ? {tx_sh[6:0], 1'b0} : {1'b0, tx_sh[7:1]};
        // Modes 1 and 2 (15.3) and mode 3 (15.8) share the start and the
        // data-bit step. In mode 3 some conditions of 15.3 are false by
        // themselves: m1 = cfg[0] = 1 (no Manchester second half),
        // tx_ones = 0 and tx_app = 0 (mode 3 never writes them, SERCFG
        // clears them), tx_half = 0 in IDLE, and tx_state is never CRC.
        if (tick | tick3) begin
            // mode 3: SCK is ~cpol after a leading edge (rule 2, tx_half = 0)
            // and cpol after a trailing one (rule 3); rules 1 and 4 do not
            // write it (t_sel)
            if (mode3) t_pp = ~(cpol ^ tx_half);
            if (~m1 & tx_half) begin
                // 15.3 rule 1. second half of a Manchester bit: line(tx_bit)
                t_pv = 1'b1; t_pp = tx_bit; t_pn = ~tx_bit;
                t_half = 1'b0;
            end else if (tx_state == TX_IDLE) begin
                // 15.3 rule 2, 15.8 rule 1: start
                if (tx_full) begin
                    t_sh = tx_hold; t_take = 1'b1; t_state = TX_DATA; t_n = 5'd0;
                    if (mode3) begin
                        // MOSI shows the first bit if cpha = 0
                        t_pv = ~cpha; t_sel = 2'b10; t_pn = out_hold;
                    end else begin
                        // no pin is written
                        t_c = tx_hold_c; t_app = tx_hold_c; t_ones = 3'd0; t_line = 1'b0;
                        t_crc_we = 1'b1; t_crc = init_m;
                    end
                end
            end else if (stuff && tx_ones == 3'd6) begin
                // 15.3 rule 3. stuffed zero; no data consumed, no counter moves
                e_do = 1'b1; e_b = 1'b0;
                t_ones = 3'd0;
            end else if (mode3 & ~tx_half & (tx_state != TX_TAIL)) begin
                // 15.8 rule 2. leading edge; MOSI shifts here if cpha = 1
                t_pv = 1'b1; t_half = 1'b1; t_sel = {cpha, 1'b1}; t_pn = out_sh;
                t_pend = ~cpha;
            end else if (tx_state == TX_DATA) begin
                // 15.3 rule 4. data bit; 15.8 rule 3. trailing edge, MOSI
                // shifts here if cpha = 0. In modes 1 and 2 emit() below
                // overrides the MOSI value (t_pn) set here.
                if (mode3) begin
                    t_pv = 1'b1; t_half = 1'b0; t_pend = cpha; t_sel = {~cpha, 1'b1};
                end else begin
                    e_do = 1'b1; e_b = tx_sh[0]; c_do = 1'b1;
                    if (tx_c) begin
                        t_crc_we = 1'b1;
                        t_crc = crc_m_sh ^ ((crc_m[0] ^ tx_sh[0]) ? poly_m : 32'd0);
                    end
                end
                if (tx_n == 5'd7) begin
                    if (tx_full) begin
                        t_sh = tx_hold; t_take = 1'b1; t_n = 5'd0;
                        t_pn = out_hold;
                        if (!mode3) begin t_c = tx_hold_c; t_app = tx_app | tx_hold_c; end
                    end else begin
                        // the data ends; tx_n stays 7 in mode 3 (15.8)
                        t_out = 1'b1;
                        t_state = tx_app ? TX_CRC : TX_TAIL;
                        t_n = {2'b00, {3{mode3}}};
                        t_sel[1] = ~mode3;
                    end
                end else begin
                    t_sh = t_nx; t_n = tx_n + 5'd1;
                    t_pn = out_nx;
                end
            end else if (tx_state == TX_CRC) begin
                // 15.3 rule 5. CRC bit, complemented, bit 0 first
                e_do = 1'b1; e_b = ~crc_m[0]; c_do = 1'b1;
                t_crc_we = 1'b1; t_crc = crc_m_sh;
                if (tx_n == w_last) begin
                    t_n = 5'd0; t_state = TX_TAIL;
                end else begin
                    t_n = tx_n + 5'd1;
                end
            end else if (mode3) begin
                // 15.8 rule 4. end; no pin is written
                t_state = TX_IDLE;
            end else begin
                // 15.3 rule 6. tail. tx_n stays below 4 (mode 1) or 7 (mode 2) here.
                t_n = tx_n + 5'd1;
                if (m1) begin
                    case (tx_n[1:0])
                        2'd0, 2'd1: t_pv = 1'b1;                       // se0()
                        2'd2: begin t_pv = 1'b1; t_pn = 1'b1; end    // line(0): J
                        default: begin                                 // release
                            t_pv = 1'b1; t_drive = 1'b0;
                            t_state = TX_IDLE; t_n = 5'd0;
                        end
                    endcase
                end else begin
                    if (tx_n[2:0] == 3'd0) begin                       // line(1): K
                        t_pv = 1'b1; t_pp = 1'b1;
                    end else if (tx_n[2:0] == 3'd6) begin              // se0()
                        t_pv = 1'b1;
                        t_state = TX_IDLE; t_n = 5'd0;
                    end
                end
            end
            // emit(b) and count(b), modes 1 and 2
            if (e_do) begin
                t_pv = 1'b1;
                if (m1) begin
                    e_s = e_b ? tx_line : ~tx_line;
                    t_line = e_s;
                    t_pp = e_s; t_pn = ~e_s;
                end else begin
                    t_pp = ~e_b; t_pn = e_b;
                    t_bit = e_b; t_half = 1'b1;
                end
            end
            if (c_do & stuff) t_ones = e_b ? tx_ones + 3'd1 : 3'd0;
        end
    end

    // A SERCFG of the same cycle cancels the engine's pin write (15.2). If
    // it aborts a frame (tx_state != IDLE, so the old mode is 1, 2 or 3) it
    // writes idle() of the old pair instead (15.1, 15.8): mode 1
    // write(P, 0, 0), write(N, 1, 0); mode 2 se0(); mode 3 write(P, cpol, 1)
    // alone. One 2:1 mux per port bit on cfg_we, after the engine's own
    // selection.
    assign pin_valid = cfg_we ? ~tx_idle         : t_pv;
    assign pin_sel   = cfg_we ? {~mode3, 1'b1}   : t_sel;
    assign pin_drive = cfg_we ? (~m1 | mode3)    : t_drive;
    assign pin_wout  = cfg_we | t_drive;
    assign pin_p     = cfg_we ? (mode3 & cpol)   : t_pp;
    assign pin_n     = cfg_we ? m1               : t_pn;

    // ---- receiver (15.4 - 15.6): next state ----------------------------------
    wire        rx_run = mode_on & rxen & tx_idle;
    // 15.9 a: mode 2 reads pin 11 + k against rx_lr, mode 1 P against rx_last
    wire        d_m    = miso_lv[k];                // level(c)[11 + k]: MISO (15.8), R (15.9)
    wire        rsym   = m1 ? sym : d_m;
    wire        edge_  = rsym ^ (m1 ? rx_last : rx_lr);
    wire        se0    = ~sym & ~nsym;
    wire        cnt_z  = (rx_cnt == 16'd0);
    wire [15:0] t_half_p = {1'b0, T[15:1]};                 // T >> 1
    wire [15:0] t_m1     = T - 16'd1;                       // T - 1
    // sketch: a mid-bit edge by where it falls in the window
    wire        e_early  = ~rx_l & ~cnt_z;
    wire        e_late   = rx_l & ~cnt_z;
    wire        e_side   = e_early | e_late;                // not on time, not from idle
    wire        f_same   = (rx_fm == 4'd0) | (rx_fd == e_late);
    wire [4:0]  fm_inc   = {1'b0, rx_fm} + 5'd1;
    wire [3:0]  fm_dec   = (rx_fm > FW) ? rx_fm - FW : 4'd0;
    wire        f_shift  = e_side & f_same & (fm_inc == FK);
    wire        f_hold   = edge_ & rx_w & e_side & ~f_shift;  // keep the expected cycle
    // T + (T >> 1) - 2 + (T & 1) (15.9 b): -2 + (T & 1) is {15 ones, T[0]};
    // one more for a held early edge ({16{~T[0]}}), one less for a held
    // late edge ({14 ones, T[0], ~T[0]})
    wire [15:0] t_adj    = !f_hold ? {15'h7FFF, T[0]} :
                           e_early ? {16{~T[0]}} : {14'h3FFF, T[0], ~T[0]};
    wire [15:0] t_15m2   = T + t_half_p + t_adj;
    wire [7:0]  sync     = m1 ? 8'h80 : 8'hD5;

    reg        r_state, r_psym, r_w, r_first, r_valid, r_end;
    reg [7:0]  r_sh, r_hold;
    reg [2:0]  r_n, r_ones;
    reg [15:0] r_cnt;
    reg        r_l, r_fd;
    reg [3:0]  r_fm;
    reg        r_ovr, r_serr, r_ferr, r_c5ok, r_cok;
    reg [4:0]  r_crc5;
    reg        r_crc_we;
    reg [31:0] r_crc;
    reg        do_bit, bit_d, do_end;
    reg        r_fs;                       // a frame starts (15.5)
    reg [7:0]  v;
    reg        r_byte;                     // a byte completes (15.9 c)
    wire       cap = rx_pipe[0];                // rx_pipe = 1: a MISO capture (15.8)

    always @(*) begin
        r_state = rx_state; r_psym = rx_psym; r_w = rx_w; r_first = rx_first;
        r_valid = rx_valid; r_end = rx_end;
        r_sh = rx_sh; r_hold = rx_hold; r_n = rx_n; r_ones = rx_ones; r_cnt = rx_cnt;
        r_l = rx_l; r_fd = rx_fd; r_fm = rx_fm;
        r_ovr = rx_ovr; r_serr = rx_serr; r_ferr = rx_ferr; r_c5ok = rx_c5ok; r_cok = rx_cok;
        r_crc5 = crc5; r_crc_we = 1'b0; r_crc = crc_m;
        do_bit = 1'b0; bit_d = 1'b0; do_end = 1'b0; r_fs = 1'b0; r_byte = 1'b0;
        v = {1'b0, rx_sh[7:1]};
        if (!rx_run) begin
            // 15.4: not running. In mode 3 15.4 does not apply: rx_sh and
            // rx_n are 15.8's; the others hold what SERCFG wrote, which are
            // the values below, so writing them again changes nothing.
            r_state = 1'b0; r_ones = 3'd0; r_psym = 1'b0;
            r_cnt = 16'd0; r_w = 1'b1; r_first = 1'b0;
            r_l = 1'b1; r_fd = 1'b0; r_fm = 4'd0;       // sketch: the idle state
            if (!mode3) begin r_sh = 8'hFF; r_n = 3'd0; end
        end else if (m1) begin
            // 15.6 mode 1 (NRZI)
            if (edge_) r_cnt = t_half_p;
            else if (!cnt_z) r_cnt = rx_cnt - 16'd1;
            else begin
                r_cnt = t_m1;
                if (se0) begin
                    do_end = 1'b1; r_psym = 1'b0;
                end else begin
                    do_bit = 1'b1; bit_d = (sym == rx_psym); r_psym = sym;
                end
            end
        end else begin
            // 15.6 mode 2 (Manchester)
            if (edge_ & rx_w) begin
                r_w = 1'b0; r_l = 1'b0; r_cnt = t_15m2; do_bit = 1'b1; bit_d = d_m;
                if (!e_side | !f_same) r_fm = (rx_l & cnt_z) ? 4'd0 : fm_dec;
                else if (f_shift) r_fm = 4'd0;
                else begin r_fm = fm_inc[3:0]; r_fd = e_late; end
            end else if (!cnt_z) r_cnt = rx_cnt - 16'd1;
            else if (!rx_w) begin
                // the window opens T >> 1 cycles before the expected cycle
                r_w = 1'b1; r_l = 1'b0; r_cnt = t_half_p;
            end else if (!rx_l) begin
                // the expected cycle passes; the window stays open as long as before
                r_l = 1'b1; r_cnt = t_15m2;
            end else do_end = 1'b1;
        end

        // bit(d), 15.5, and the MISO capture of 15.8 (cap: rx_pipe = 1, which
        // is nonzero only in mode 3, where do_bit is 0). A capture is a data
        // bit of a byte as in DATA: rx_state = 0, rx_first = 0 and rx_ones = 0
        // in mode 3 (SERCFG clears them, 15.4 to 15.6 do not apply), and
        // rxen = 1 whenever do_bit (rx_run).
        v = (mode3 & msb) ? {rx_sh[6:0], d_m} : {mode3 ? d_m : bit_d, rx_sh[7:1]};
        if (do_bit | cap) begin
            if (do_bit && rx_state && stuff && rx_ones == 3'd6) begin
                r_ones = 3'd0;                       // stuffed bit, discarded
                if (bit_d) r_serr = 1'b1;
            end else begin
                if (do_bit && rx_state && stuff) r_ones = bit_d ? rx_ones + 3'd1 : 3'd0;
                r_sh = v;
                if (do_bit && !rx_state) begin
                    if (v == sync) begin             // frame start
                        r_fs = 1'b1;
                        r_state = 1'b1; r_n = 3'd0; r_first = 1'b1;
                        r_ones = !stuff ? 3'd0 : m1 ? 3'd1 : 3'd2;
                        r_crc5 = 5'h1F; r_crc_we = 1'b1; r_crc = init_m;
                        r_valid = 1'b0; r_end = 1'b0;
                        r_ovr = 1'b0; r_serr = 1'b0; r_ferr = 1'b0;
                    end
                end else begin
                    if (do_bit && !(rxskip && rx_first)) begin
                        r_crc5 = crc5_sh ^ ((crc5[0] ^ bit_d) ? 5'h14 : 5'd0);
                        r_crc_we = 1'b1;
                        r_crc = crc_m_sh ^ ((crc_m[0] ^ bit_d) ? poly_m : 32'd0);
                    end
                    if (rx_n == 3'd7) begin          // byte complete
                        r_n = 3'd0; r_first = 1'b0;
                        // 15.9 c: a byte the capture takes does not reach rx_hold
                        r_byte = rxen;
                        if (rxen & ~cap_take) begin
                            if (rx_valid) r_ovr = 1'b1;
                            else begin r_hold = v; r_valid = 1'b1; end
                        end
                    end else begin
                        r_n = rx_n + 3'd1;
                    end
                end
            end
        end

        // end(), 15.5
        if (do_end) begin
            if (rx_state) begin
                r_end = 1'b1;
                r_ferr = (rx_n != 3'd0);
                r_c5ok = (crc5 == 5'h06);
                r_cok = (crc_m == res_m);
            end
            r_state = 1'b0; r_sh = 8'hFF; r_n = 3'd0; r_ones = 3'd0; r_first = 1'b0;
        end
    end

    // rx_drop (15.5): a frame start discards an untaken byte (rx_valid, and
    // no SERRX takes it now) or an untaken frame end (rx_end, and no SERRX
    // takes it now: a SERRX takes the frame end only when rx_valid = 0).
    // A read of the status word clears it; the set wins (15.2).
    wire drop_set = r_fs & ((rx_valid & rx_end) | ((rx_valid | rx_end) & ~rx_ack));
    wire st_read  = st_ack | (rx_ack & ~rx_valid);

    // capture and replay group 7 (15.9 c). Not gated by a same-cycle SERCFG:
    // it overrides the serializer's own updates, not these events (15.9 c,
    // spec-questions Q48).
    assign byte_done = r_byte;
    assign byte_v    = v;
    assign frame_end = do_end & rx_state;
    assign tx_runout = t_out;

    // ---- registers -------------------------------------------------------------
    always @(posedge clk) begin
        if (!rst_n) begin
            cfg <= 8'd0; owner <= 1'b0;
            tx_hold <= 8'd0; tx_hold_c <= 1'b0; tx_full <= 1'b0; tx_state <= TX_IDLE;
            tx_sh <= 8'd0; tx_c <= 1'b0; tx_app <= 1'b0; tx_n <= 5'd0;
            tx_half <= 1'b0; tx_bit <= 1'b0; tx_ones <= 3'd0; tx_line <= 1'b0;
            crc_m <= 32'd0; crc5 <= 5'd0;
            rx_state <= 1'b0; rx_sh <= 8'd0; rx_n <= 3'd0; rx_ones <= 3'd0;
            rx_psym <= 1'b0; rx_last <= 1'b0; rx_cnt <= 16'd0; rx_w <= 1'b0; rx_first <= 1'b0;
            rx_hold <= 8'd0; rx_valid <= 1'b0; rx_end <= 1'b0;
            rx_ovr <= 1'b0; rx_serr <= 1'b0; rx_ferr <= 1'b0; rx_c5ok <= 1'b0; rx_cok <= 1'b0;
            rx_drop <= 1'b0; rx_pend <= 1'b0; rx_pipe <= 2'd0; rx_lr <= 1'b0;
            rx_l <= 1'b0; rx_fd <= 1'b0; rx_fm <= 4'd0;
        end else begin
            rx_last <= sym;                          // every cycle, P from cfg(c) (15.1)
            rx_lr <= d_m;                            // every cycle, 11 + k from cfg(c) (15.9 a)
            if (cfg_we) begin
                // SERCFG: overrides every engine update of the cycle (15.2)
                cfg <= cfg_val; owner <= cfg_tid;
                tx_hold <= 8'd0; tx_hold_c <= 1'b0; tx_full <= 1'b0; tx_state <= TX_IDLE;
                tx_sh <= 8'd0; tx_c <= 1'b0; tx_app <= 1'b0; tx_n <= 5'd0;
                tx_half <= 1'b0; tx_bit <= 1'b0; tx_ones <= 3'd0; tx_line <= 1'b0;
                crc_m <= 32'd0; crc5 <= 5'd0;
                rx_state <= 1'b0; rx_sh <= 8'hFF; rx_n <= 3'd0; rx_ones <= 3'd0;
                rx_psym <= 1'b0; rx_cnt <= 16'd0; rx_w <= 1'b1; rx_first <= 1'b0;
                rx_hold <= 8'd0; rx_valid <= 1'b0; rx_end <= 1'b0;
                rx_ovr <= 1'b0; rx_serr <= 1'b0; rx_ferr <= 1'b0; rx_c5ok <= 1'b0; rx_cok <= 1'b0;
                rx_drop <= 1'b0; rx_pend <= 1'b0; rx_pipe <= 2'd0;
                rx_l <= 1'b1; rx_fd <= 1'b0; rx_fm <= 4'd0;
            end else begin
                // holding register: SERTX completes only when tx_full = 0, the
                // transmitter takes it only when tx_full = 1 (15.2)
                if (tx_we) begin tx_hold <= tx_val; tx_hold_c <= tx_val_c; end
                tx_full <= tx_we | (tx_full & ~t_take);
                tx_state <= t_state; tx_sh <= t_sh; tx_c <= t_c; tx_app <= t_app; tx_n <= t_n;
                tx_half <= t_half; tx_bit <= t_bit; tx_ones <= t_ones; tx_line <= t_line;
                // the transmitter's start wins over a receiver step (15.5)
                if (t_crc_we) crc_m <= t_crc;
                else if (r_crc_we) crc_m <= r_crc;
                crc5 <= r_crc5;
                rx_state <= r_state; rx_sh <= r_sh; rx_n <= r_n; rx_ones <= r_ones;
                rx_psym <= r_psym; rx_cnt <= r_cnt; rx_w <= r_w; rx_first <= r_first;
                rx_l <= r_l; rx_fd <= r_fd; rx_fm <= r_fm;
                rx_hold <= r_hold;
                // SERRX clears the flag it took; never the one the engine sets
                // in the same cycle (15.2)
                rx_valid <= r_valid & ~(rx_ack & rx_valid);
                rx_end   <= r_end & ~(rx_ack & ~rx_valid);
                rx_ovr <= r_ovr; rx_serr <= r_serr; rx_ferr <= r_ferr;
                rx_c5ok <= r_c5ok; rx_cok <= r_cok;
                rx_drop <= drop_set | (rx_drop & ~st_read);
                // 15.8: a tick hands rx_pend to the pipe (2, winning over the
                // shift, Q44) and sets it again if its own rule writes a
                // sampling edge
                if (tick3) rx_pend <= t_pend;
                rx_pipe <= {tick3 & rx_pend, rx_pipe[1]};
            end
        end
    end
endmodule
