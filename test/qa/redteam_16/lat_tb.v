// Independent latency testbench for tt_um_ahan17x_keyer (RT16).
// Programs the chip only through its SPI host interface (SEMANTICS 10, 16.2,
// 18), then sweeps the phase of an input edge within the clock period and
// prints, per edge: output-edge time minus input-edge time.
//
// The only hierarchical reference is a read of tile 0's cycle counter
// (u_core.cyc) to label the cycle e in which the input edge falls, so the
// "5 when e + 2 is one of the thread's slots" rule can be checked.
//
// Plusargs:
//   +MODE=0  pass-through: +SRC=<0..15> +DST=<0..7 uio | 18..23 uo> +XOR=<0|1>
//            (XOR=1: tile 1 owns DST and holds its bit at 1)
//   +MODE=1  answer: +THREAD=<0|1> +TILE=<0..2> (firmware answer.hex on uo[5])
//   +STEP=<ps> phase step; +PHI0=<ps> first phase; +GAP=<cycles> between edges
//   +TLO, +THI clock half periods in ps (default 8334 / 8333: T = 16667 ps)
//   +NPAR=<1|2> edge-cycle parities to cover (2: e even and e odd)
//   +FIXE=<0|1>: 1 = do not rotate the edge cycle
`timescale 1ps/1ps
`default_nettype none
module lat_tb;
    reg clk = 0, rst_n = 0;
    reg [7:0] ui_in = 8'b0000_0100;      // CS_n high from time 0
    reg [7:0] drv_uio = 8'hFF;           // pull-ups
    wire [7:0] uo_out, uio_out, uio_oe;
    wire [7:0] uio_in;
    genvar gi;
    generate for (gi = 0; gi < 8; gi = gi + 1) begin : pad
        assign uio_in[gi] = uio_oe[gi] ? uio_out[gi] : drv_uio[gi];
    end endgenerate

    tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'd1)) dut (
        .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
        .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));

    integer TLO, THI, T;
    initial begin
        if (!$value$plusargs("TLO=%d", TLO)) TLO = 8334;
        if (!$value$plusargs("THI=%d", THI)) THI = 8333;
        T = TLO + THI;
    end
    always begin #(TLO) clk = 1; #(THI) clk = 0; end

    // last rising edge time
    time t_rise;
    always @(posedge clk) t_rise = $time;

    // ---------------- SPI host (mode 0, MSB first) ----------------
    localparam H = 5;   // SCK half period in core cycles (>= 4)
    task wcyc(input integer n); begin repeat (n) @(negedge clk); end endtask
    task spi_start; begin ui_in[0] = 0; ui_in[2] = 0; wcyc(H); end endtask
    task spi_byte(input [7:0] b);
        integer i;
        begin
            for (i = 7; i >= 0; i = i - 1) begin
                ui_in[1] = b[i]; wcyc(H); ui_in[0] = 1; wcyc(H); ui_in[0] = 0;
            end
        end
    endtask
    task spi_end; begin wcyc(H); ui_in[2] = 1; ui_in[1] = 0; wcyc(2*H); end endtask
    task wr1(input [6:0] reg_, input [7:0] d);
        begin spi_start; spi_byte({1'b1, reg_}); spi_byte(d); spi_end; end
    endtask

    reg [15:0] img [0:511];
    task load(input integer n);
        integer i;
        begin
            spi_start; spi_byte(8'h84); spi_byte(8'h00); spi_end;    // IMEM_ADDR = 0
            spi_start; spi_byte(8'h85);
            for (i = 0; i < n; i = i + 1) begin spi_byte(img[i][7:0]); spi_byte(img[i][15:8]); end
            spi_end;
        end
    endtask

    // ---------------- measurement ----------------
    integer MODE, SRC, DST, XOR, THREAD, TILE, STEP, PHI0, GAP, NPAR, FIXE, NW;
    reg [8*64-1:0] hexfile;
    reg in_lvl;
    function out_lvl(input dummy);
        out_lvl = (DST >= 18) ? uo_out[DST-16] : uio_out[DST];
    endfunction
    task set_in(input v);
        begin
            if (SRC < 8) drv_uio[SRC] = v; else ui_in[SRC-8] = v;
        end
    endtask

    // output change monitor
    time t_out; integer nchg; reg armed = 0;
    wire obit = (MODE == 1) ? uo_out[5] : ((DST >= 18) ? uo_out[DST-16] : uio_out[DST]);
    always @(obit) if (armed) begin
        if (nchg == 0) t_out = $time;
        nchg = nchg + 1;
    end

    integer phi, par, dir, e, ncy, exp_lvl, bad, runs, k;
    time t_in;
    initial begin
        if (!$value$plusargs("MODE=%d", MODE)) MODE = 0;
        if (!$value$plusargs("SRC=%d", SRC)) SRC = 15;
        if (!$value$plusargs("DST=%d", DST)) DST = 0;
        if (!$value$plusargs("XOR=%d", XOR)) XOR = 0;
        if (!$value$plusargs("THREAD=%d", THREAD)) THREAD = 0;
        if (!$value$plusargs("TILE=%d", TILE)) TILE = 0;
        if (!$value$plusargs("STEP=%d", STEP)) STEP = 97;
        if (!$value$plusargs("PHI0=%d", PHI0)) PHI0 = 1;
        if (!$value$plusargs("GAP=%d", GAP)) GAP = 14;
        if (!$value$plusargs("NPAR=%d", NPAR)) NPAR = 2;
        if (!$value$plusargs("FIXE=%d", FIXE)) FIXE = 0;
        bad = 0; runs = 0;

        // reset: CS_n high throughout, SCK low
        wcyc(10); rst_n = 1; wcyc(10);

        if (MODE == 0) begin
            if (XOR) begin
                if (!$value$plusargs("FLIP=%s", hexfile)) hexfile = "flip.hex";
                $readmemh(hexfile, img);
                wr1(7'h70, 8'h02);          // CORESEL = tile 1
                load(2);                    // SET 0 / HALT (or SET 18+q)
                wr1(7'h00, 8'h01);          // CTRL: run thread 0 of tile 1
                wr1(7'h70, 8'h01);          // CORESEL = tile 0
            end
            // OWN byte i for DST: i = DST (uio) or DST - 10 (uo)
            spi_start; spi_byte(8'hF2);
            for (k = 0; k <= ((DST >= 18) ? DST - 10 : DST); k = k + 1)
                spi_byte((k == ((DST >= 18) ? DST - 10 : DST)) ? (XOR ? 8'h02 : 8'h01) : 8'h01);
            spi_end;
            // PASS byte for DST
            spi_start; spi_byte(8'hF4);
            for (k = 0; k <= ((DST >= 18) ? DST - 10 : DST); k = k + 1)
                spi_byte((k == ((DST >= 18) ? DST - 10 : DST)) ? {1'b1, XOR[0], 2'b00, SRC[3:0]} : 8'h00);
            spi_end;
        end else begin
            if (!$value$plusargs("PROG=%s", hexfile)) hexfile = "answer.hex";
            $readmemh(hexfile, img);
            if (TILE != 0) begin
                // uo[5] (OWN byte 11) to TILE; the others stay with tile 0
                spi_start; spi_byte(8'hF2);
                for (k = 0; k <= 11; k = k + 1) spi_byte((k == 11) ? (8'h01 << TILE) : 8'h01);
                spi_end;
                wr1(7'h70, 8'h01 << TILE);
            end
            load(5);
            wr1(7'h00, 8'h01 << THREAD);    // CTRL: run the thread (PC = 0 after reset)
        end
        wcyc(20);

        in_lvl = 0; set_in(0); wcyc(GAP);
        if (MODE == 2) begin : pulses
            // +MODE=2: answer firmware; pulse trains of high width W and low
            // width L cycles (4 pulses each), edges at phase PHI0; count the
            // answers on uo[5] (8 expected).
            integer W_, L_, p_, cnt;
            reg prev;
            for (W_ = 1; W_ <= 8; W_ = W_ + 1)
            for (L_ = 1; L_ <= 10; L_ = L_ + 1)
            for (par = 0; par < 2; par = par + 1) begin
                wcyc(30);
                @(posedge clk); #1;
                if (dut.tile0.u_tile.u_core.cyc[0] != par[0]) begin @(posedge clk); #1; end
                #(PHI0 - 1);
                cnt = 0; prev = uo_out[5];
                fork
                    begin
                        for (p_ = 0; p_ < 4; p_ = p_ + 1) begin
                            set_in(1); #(W_ * T); set_in(0); #(L_ * T);
                        end
                        #(30 * T);
                    end
                    begin : count
                        forever begin
                            @(uo_out[5]); cnt = cnt + 1;
                        end
                    end
                join_any
                disable count;
                $display("P W=%0d L=%0d par=%0d answers=%0d of 8 out=%b", W_, L_, par, cnt, uo_out[5]);
                // resynchronise the firmware: if the output is high it is in
                // WTF; send one long low pulse is not enough, so restart it
                if (uo_out[5] !== 1'b0 || cnt != 8) begin
                    wr1(7'h00, 8'h00);                  // stop
                    spi_start; spi_byte(8'h82 + 8'h01 * THREAD); spi_byte(8'h00); spi_end; // PC = 0
                    wr1(7'h00, 8'h01 << THREAD);        // run
                    // output may be left high by an unanswered fall: clear it by a full slow pulse
                    if (uo_out[5] !== 1'b0) begin set_in(1); wcyc(20); set_in(0); wcyc(20); end
                end
            end
            $finish;
        end
        $display("# MODE=%0d SRC=%0d DST=%0d XOR=%0d THREAD=%0d TILE=%0d T=%0d out=%b",
                 MODE, SRC, DST, XOR, THREAD, TILE, T, obit);
        for (par = 0; par < NPAR; par = par + 1)
        for (phi = PHI0; phi < T; phi = phi + STEP)
        for (dir = 1; dir >= 0; dir = dir - 1) begin
            // align: the edge falls in a cycle e of parity par (tile 0's cyc)
            @(posedge clk); #1;
            if (!FIXE && (dut.tile0.u_tile.u_core.cyc[0] != par[0])) begin @(posedge clk); #1; end
            e = dut.tile0.u_tile.u_core.cyc;
            #(phi - 1);
            nchg = 0; armed = 1;
            t_in = $time; in_lvl = dir[0]; set_in(dir[0]);
            wcyc(GAP);
            armed = 0;
            exp_lvl = (MODE == 1) ? dir : (dir ^ XOR);
            ncy = (t_out - t_in + phi + T/2) / T;
            if (nchg != 1 || obit !== exp_lvl[0]) begin
                bad = bad + 1;
                $display("BAD phi=%0d dir=%0d nchg=%0d out=%b exp=%0d", phi, dir, nchg, obit, exp_lvl);
            end
            $display("R %0d %0d %0d %0d %0d %0d", dir, e, phi, (nchg ? t_out - t_in : -1), ncy, nchg);
            runs = runs + 1;
        end
        $display("# runs=%0d bad=%0d", runs, bad);
        $finish;
    end
endmodule
