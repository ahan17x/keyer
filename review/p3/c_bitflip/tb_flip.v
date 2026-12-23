/* REVIEW SKETCH (review/p3/c_bitflip): self-checking bench for the hardware-timed
 * flip, on the scratch keyer_xbar (rtl/keyer_xbar.v with rtl/keyer_flip.v).
 *
 * Every cycle from reset, five passed-through pads are compared with a
 * reference written here from the timing rule in keyer_flip.v's header, in
 * absolute cycle numbers (not a copy of the unit's state machine):
 *   pad(c) = level sampled at the end of cycle c;  x(c) = pad(c - 2)[SRC]
 *   the Nth counted edge is seen in cycle c*  =>  hf during c*+1+D .. c*+D+M
 *   passed pad P during c = pad(c - 2)[src_P] ^ owner bit ^ (PASS[P][5] & hf)
 * Passed pads: uo3 = pin 11 flipped, uo4 = pin 11 clean, uio0/uio1 = pins
 * 12/13 flipped (a pair), uo5 = pin 11 with the owner's XOR bit and the flip.
 * Build parameters: NB, MB, DB, SHADOW (iverilog -P tb_flip.NB=1 ...).
 */
`default_nettype none
`timescale 1ns/1ps

module tb_flip;
    parameter NB = 2;
    parameter MB = 2;
    parameter DB = 0;
    parameter SHADOW = 1;
    localparam NC = 3;
    localparam MAXC = 200000;

    reg clk = 1'b0, rst_n = 1'b0;
    always #8.333 clk = ~clk;                       // 60 MHz

    reg  [7:0] ui_in = 8'd0, uio_in = 8'd0;
    reg  [14*8-1:0] pass = {(14*8){1'b0}};
    reg  [8*NC-1:0] uo_t = {(8*NC){1'b0}};
    reg        cfg_we = 1'b0, ctl_we = 1'b0;
    reg  [3:0] cfg_idx = 4'd0;
    reg  [7:0] wdata = 8'd0;
    wire [7:0] uo_out, uio_out, uio_oe, status;
    wire [8*NC-1:0] ui_t;

    keyer_xbar #(.NCORES (NC), .FLIP_NB (NB), .FLIP_MB (MB), .FLIP_DB (DB), .FLIP_SHADOW (SHADOW)) dut (
        .clk (clk), .rst_n (rst_n), .ui_in (ui_in), .uio_in (uio_in), .sel (3'b001),
        .own ({14{3'b001}}), .pass (pass), .loop (40'd0),
        .uo_t (uo_t), .uio_out_t ({(8*NC){1'b0}}), .uio_oe_t ({(8*NC){1'b0}}),
        .front_miso (1'b0),
        .flip_cfg_we (cfg_we), .flip_idx (cfg_idx), .flip_ctl_we (ctl_we),
        .flip_wdata (wdata), .flip_status (status),
        .uo_out (uo_out), .uio_out (uio_out), .uio_oe (uio_oe), .ui_t (ui_t)
    );

    // ---- reference ---------------------------------------------------------------
    integer cyc = 0;                    // the cycle the bench is in the middle of
    reg [15:0] ph [0:MAXC];             // ph[c] = pads sampled at the end of cycle c
    reg        bh [0:MAXC];             // bh[c] = tile 0's uo[5] during cycle c
    integer errors = 0, checks = 0;
    // what the host last wrote
    integer r_n = 0, r_m = 0, r_d = 0;
    reg       r_armed = 1'b0, r_sched = 1'b0, r_rep = 1'b0, r_rise = 1'b0, r_fall = 1'b0;
    reg [3:0] r_src = 4'd0;
    integer r_from = 0, r_seen = 0, r_f0 = 0, r_f1 = 0, r_cstar = -1;
    integer n_eff, m_eff;
    // measured on the pads: where the flipped copy differs from the clean one
    integer d_first = -1, d_last = -1, d_count = 0;

    function [15:0] padat; input integer c; begin padat = (c < 0) ? 16'd0 : ph[c]; end endfunction

    reg x_now, x_prev, hf_ref, e_uo3, e_uo4, e_uo5, e_u0, e_u1;
    reg [15:0] p2;
    integer toggle_every = 3;           // pin 11 (ui[3]) toggles every this many cycles
    integer seed = 32'h5eed;

    task step;                          // to the middle of the next cycle; check it; drive pads
        begin
            @(negedge clk); cyc = cyc + 1;
            p2 = padat(cyc - 2);
            x_now  = p2[r_src];
            x_prev = (padat(cyc - 3) >> r_src) & 1'b1;
            if (r_armed && !r_sched && cyc >= r_from &&
                ((r_rise && x_now && !x_prev) || (r_fall && !x_now && x_prev))) begin
                r_seen = r_seen + 1;
                if (r_seen == n_eff) begin
                    r_sched = 1'b1; r_cstar = cyc;
                    r_f0 = cyc + 1 + r_d; r_f1 = cyc + r_d + m_eff;
                end
            end
            hf_ref = r_sched && cyc >= r_f0 && cyc <= r_f1;
            if (r_sched && cyc == r_f1) begin
                r_sched = 1'b0;
                if (r_rep) begin r_seen = 0; r_from = cyc + 1; end else r_armed = 1'b0;
            end
            if (rst_n && cyc > 8) begin
                e_uo3 = p2[11] ^ hf_ref;
                e_uo4 = p2[11];
                e_uo5 = p2[11] ^ bh[cyc] ^ hf_ref;
                e_u0  = p2[12] ^ hf_ref;
                e_u1  = p2[13] ^ hf_ref;
                checks = checks + 1;
                if (uo_out[3] !== e_uo3 || uo_out[4] !== e_uo4 || uo_out[5] !== e_uo5 ||
                    uio_out[0] !== e_u0 || uio_out[1] !== e_u1 || uio_oe[1:0] !== 2'b11 ||
                    dut.hf !== hf_ref) begin
                    errors = errors + 1;
                    if (errors < 10)
                        $display("MISMATCH cycle %0d: uo3 %b/%b uo4 %b/%b uo5 %b/%b uio0 %b/%b uio1 %b/%b hf %b/%b",
                                 cyc, uo_out[3], e_uo3, uo_out[4], e_uo4, uo_out[5], e_uo5,
                                 uio_out[0], e_u0, uio_out[1], e_u1, dut.hf, hf_ref);
                end
                if (uo_out[3] !== uo_out[4]) begin
                    if (d_first < 0) d_first = cyc;
                    d_last = cyc; d_count = d_count + 1;
                end
            end
            // pads for this cycle (sampled at its end)
            if (rst_n) begin
                if (cyc % toggle_every == 0) ui_in[3] = ~ui_in[3];
                ui_in[7:4] = ui_in[7:4] ^ ($random(seed) & $random(seed) & 4'hF);
                uio_in     = uio_in ^ ($random(seed) & $random(seed) & 8'hFF);
                uo_t[5]    = ($random(seed) & 7) == 0 ? ~uo_t[5] : uo_t[5];
            end
            ph[cyc] = {ui_in, uio_in};
            bh[cyc + 1] = uo_t[5];      // a tile's drive register: seen from the next cycle
        end
    endtask

    task flipn;                         // FLIPN byte i (the write lands at the end of this cycle)
        input [3:0] i; input [7:0] b;
        begin cfg_we = 1'b1; cfg_idx = i; wdata = b; step; cfg_we = 1'b0; end
    endtask
    task program_nmd;                   // N, M, D through FLIPN, least significant byte first
        input integer n; input integer m; input integer d;
        integer k;
        begin
            for (k = 0; k < NB; k = k + 1) flipn(k[3:0], (n >> (8*k)) & 8'hFF);
            for (k = 0; k < MB; k = k + 1) flipn(NB[3:0] + k[3:0], (m >> (8*k)) & 8'hFF);
            for (k = 0; k < DB; k = k + 1) flipn(NB[3:0] + MB[3:0] + k[3:0], (d >> (8*k)) & 8'hFF);
            r_n = n; r_m = m; r_d = (DB > 0) ? d : 0;
        end
    endtask
    task flipc;                         // FLIPC byte 0, written at the end of this cycle
        input [7:0] b;
        begin
            ctl_we = 1'b1; wdata = b;
            r_armed = b[7]; r_rep = b[6] && (SHADOW != 0); r_fall = b[5]; r_rise = b[4]; r_src = b[3:0];
            r_sched = 1'b0; r_seen = 0; r_from = cyc + 2; r_cstar = -1;
            n_eff = (r_n == 0) ? (1 << (8*NB)) : r_n;
            m_eff = (r_m == 0) ? (1 << (8*MB)) : r_m;
            d_first = -1; d_last = -1; d_count = 0;
            step; ctl_we = 1'b0;
        end
    endtask
    task run; input integer n; integer k; begin for (k = 0; k < n; k = k + 1) step; end endtask
    task report;
        input [8*40-1:0] name;
        begin
            $display("%0s: N=%0d M=%0d D=%0d: Nth edge on the copy in cycle c=%0d; flipped copy differs from the clean copy in %0d cycles, c%+0d .. c%+0d; busy=%b",
                     name, r_n, r_m, r_d, r_cstar, d_count, d_first - r_cstar, d_last - r_cstar, status[7]);
        end
    endtask

    initial begin
        ph[0] = 16'd0; bh[0] = 1'b0; bh[1] = 1'b0;
        // uio0 <- pin 12, uio1 <- pin 13, uo3 <- pin 11 (all with bit 5: hardware flip);
        // uo4 <- pin 11 clean; uo5 <- pin 11 with the owner's XOR bit and the flip
        pass[0*8 +: 8]  = 8'hAC;
        pass[1*8 +: 8]  = 8'hAD;
        pass[9*8 +: 8]  = 8'hAB;
        pass[10*8 +: 8] = 8'h8B;
        pass[11*8 +: 8] = 8'hEB;
        run(4); rst_n = 1'b1; run(12);

        // T1: third rising edge of pin 11, five clocks
        program_nmd(3, 5, 0); flipc(8'h9B); run(60); report("T1 rising, one shot");
        // T2: first falling edge, one clock (the narrowest flip)
        program_nmd(1, 1, 0); flipc(8'hAB); run(30); report("T2 falling, M=1");
        // T3: both edges, pin toggling every 2 cycles (15 MHz at a 60 MHz clock), tenth edge
        toggle_every = 2; program_nmd(10, 2, 0); flipc(8'hBB); run(60); report("T3 both edges, 15 MHz");
        // T4: an edge every cycle (30 MHz square wave: every level is one cycle long)
        toggle_every = 1; program_nmd(7, 3, 0); flipc(8'h9B); run(40); report("T4 rising, 30 MHz");
        toggle_every = 5;
        if (DB > 0) begin
            // T5: a delay between the edge and the flip
            program_nmd(2, 4, 7); flipc(8'h9B); run(60); report("T5 delay");
            if (DB == 2) begin program_nmd(2, 4, 300); flipc(8'h9B); run(400); report("T5b delay 300"); end
        end
        if (SHADOW != 0) begin
            // T6: re-arm by FLIPC alone, same N and M
            program_nmd(2, 6, 0); flipc(8'h9B); run(60); flipc(8'h9B); run(60); report("T6 re-armed by FLIPC");
            // T7: REPEAT: every fourth rising edge
            program_nmd(4, 2, 0); flipc(8'hDB); run(400); report("T7 REPEAT (the last of many)");
            // T8: disarm in the middle of a long flip
            program_nmd(1, 200, 0); flipc(8'h9B); run(60); report("T8 a long flip, before ARM=0");
            flipc(8'h1B); run(40);
            $display("T8: after ARM=0 the copies differ in %0d cycles; busy=%b", d_count, status[7]);
        end
        // T9: a count on another pin (pin 14) than the one flipped, a long count and a wide flip
        program_nmd(40, 100, 0); flipc(8'hBE); run(1200); report("T9 trigger pin 14");
        // T10: N = 0 means 2^(8*NB) edges (run only for the one-byte build)
        if (NB == 1) begin
            toggle_every = 1; program_nmd(0, 2, 0); flipc(8'hBB); run(600); report("T10 N=0 is 256");
        end
        $display("checks %0d, mismatches %0d (NB=%0d MB=%0d DB=%0d SHADOW=%0d)", checks, errors, NB, MB, DB, SHADOW);
        if (errors == 0 && checks > 1000) $display("PASS"); else $display("FAIL");
        $finish;
    end
endmodule
