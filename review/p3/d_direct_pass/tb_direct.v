/* REVIEW (review/p3/d_direct_pass): self-checking bench for the direct pass-through
 * sketch. The sketch crossbar and keyer-s5's (renamed keyer_xbar_s5 by run_tb.sh)
 * get the same random stimulus (NCORES = 3). The pads change in the middle of
 * the clock period, away from the edge. Checked a moment after every change:
 *   - an output whose PASS byte does not select the direct path equals the
 *     frozen crossbar's, bit for bit (uo_out, uio_out, uio_oe, ui_t);
 *   - an output that does equals the frozen value with the synchronised
 *     source bit replaced by the pad's level NOW (no clock in between):
 *         frozen ^ xs[src] ^ pad[src]      (xs: the bench's own two flops)
 *   - a tile input looped back from a uo pin (LOOP, 18.3) follows that pin,
 *     so it too carries the pad's level when the pin is passed directly.
 * Simulation only. */
`default_nettype none
`timescale 1ns/1ps

module tb_direct;
    parameter DSRC = 8;
    parameter [13:0] DMASK = 14'h3FFF;
    parameter N = 20000;

    reg clk = 0, rst_n = 0;
    reg [7:0] ui_in = 0, uio_in = 0;
    reg [2:0] sel = 0;
    reg [41:0] own = 0;
    reg [111:0] pass = 0;
    reg [39:0] loop = 0;
    reg [23:0] uo_t = 0, uio_out_t = 0, uio_oe_t = 0;
    reg front_miso = 0;
    wire [7:0] uo_g, uio_g, oe_g, uo_d, uio_d, oe_d;
    wire [23:0] ui_g, ui_d;

    keyer_xbar_s5 #(.NCORES (3)) gold (
        .clk (clk), .rst_n (rst_n), .ui_in (ui_in), .uio_in (uio_in), .sel (sel), .own (own),
        .pass (pass), .loop (loop), .uo_t (uo_t), .uio_out_t (uio_out_t), .uio_oe_t (uio_oe_t),
        .front_miso (front_miso), .uo_out (uo_g), .uio_out (uio_g), .uio_oe (oe_g), .ui_t (ui_g));
    keyer_xbar #(.NCORES (3), .DIRECT_SRC (DSRC), .DIRECT_MASK (DMASK)) dut (
        .clk (clk), .rst_n (rst_n), .ui_in (ui_in), .uio_in (uio_in), .sel (sel), .own (own),
        .pass (pass), .loop (loop), .uo_t (uo_t), .uio_out_t (uio_out_t), .uio_oe_t (uio_oe_t),
        .front_miso (front_miso), .uo_out (uo_d), .uio_out (uio_d), .uio_oe (oe_d), .ui_t (ui_d));

    // the bench's own copy of the two synchroniser flops
    reg [15:0] r1 = 0, r2 = 0;
    always @(posedge clk) begin
        if (!rst_n) begin r1 <= 0; r2 <= 0; end
        else begin r1 <= {ui_in, uio_in}; r2 <= r1; end
    end
    wire [15:0] pads = {ui_in, uio_in};

    integer i, o, checks = 0, direct_checks = 0, errors = 0, seed = 20261223;
    reg [7:0] pb; reg [2:0] ow; reg thru, dsel, exp, got;
    reg [7:0] eu, eo; reg [23:0] et; reg [7:0] lb;

    task check;
        begin
            eu = uio_g; eo = uo_g;
            for (o = 0; o < 14; o = o + 1) begin
                pb = pass[o*8 +: 8]; ow = own[o*3 +: 3];
                thru = pb[7] & ~((ow & (ow - 3'd1)) != 0);
                dsel = thru & pb[4] & DMASK[o] & ((DSRC == 16) | pb[3]);
                if (dsel) begin
                    direct_checks = direct_checks + 1;
                    if (o < 8) eu[o] = uio_g[o] ^ r2[pb[3:0]] ^ pads[pb[3:0]];
                    else       eo[o-6] = uo_g[o-6] ^ r2[pb[3:0]] ^ pads[pb[3:0]];
                end
            end
            et = ui_g;
            for (o = 0; o < 5; o = o + 1) begin
                lb = loop[o*8 +: 8];
                if (lb[7]) begin et[3 + o] = eo[lb[2:0]]; et[11 + o] = eo[lb[2:0]]; et[19 + o] = eo[lb[2:0]]; end
            end
            checks = checks + 1;
            if (uio_d !== eu || uo_d !== eo || oe_d !== oe_g || ui_d !== et) begin
                errors = errors + 1;
                if (errors < 10) $display("MISMATCH t=%0t uio %b/%b uo %b/%b oe %b/%b ui_t %h/%h", $time, uio_d, eu, uo_d, eo, oe_d, oe_g, ui_d, et);
            end
        end
    endtask

    always #8.333 clk = ~clk;

    initial begin
        repeat (3) @(posedge clk);
        #1 rst_n = 1;
        for (i = 0; i < N; i = i + 1) begin
            @(posedge clk); #1;
            // registered inputs of the crossbar change just after the edge
            uo_t = $random(seed); uio_out_t = $random(seed); uio_oe_t = $random(seed);
            front_miso = $random(seed); sel = $random(seed);
            if (i % 16 == 0) begin
                pass = {$random(seed), $random(seed), $random(seed), $random(seed)};
                for (o = 0; o < 14; o = o + 1)        // mostly passed, mostly direct
                    if ($random(seed) & 3) pass[o*8 + 7] = 1'b1;
                own = {$random(seed), $random(seed)};
                for (o = 0; o < 14; o = o + 1)        // mostly one owner or none
                    if ($random(seed) & 3) own[o*3 +: 3] = 3'd1 << ($random(seed) & 3);
                loop = {$random(seed), $random(seed)};
            end
            #1 check;
            #4 ui_in = $random(seed); uio_in = $random(seed);     // pads move mid-period
            #0.1 check;                                         // seen at once, no clock
            #3 ui_in = ui_in ^ (8'd1 << ($random(seed) & 7));     // a second edge, same period
            #0.1 check;
        end
        $display("tb_direct DSRC=%0d DMASK=%h: %0d checks, %0d direct-output checks, %0d mismatches: %s",
                 DSRC, DMASK, checks, direct_checks, errors, (errors == 0 && direct_checks > 1000) ? "PASS" : "FAIL");
        $finish;
    end
endmodule
