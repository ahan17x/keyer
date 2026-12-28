// Does a planted bug that passes the proofs change what the chip does? The
// frozen top with the foundry's memory model: write 0x1234 to words 0 and 200
// of tile 0 over SPI, read them, reset, read again; the pads during reset; MCID
// of the tile (byte 1 is 4 for 512 words, 3 for 256).
// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module harm_tb;
    reg clk = 0, rst_n = 0; reg [7:0] ui = 8'h04; wire [7:0] uo, uio_out, uio_oe;
    always #10 clk = ~clk;
    tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'd1)) dut (.ui_in(ui), .uo_out(uo), .uio_in(8'd0), .uio_out(uio_out),
        .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
    reg [7:0] r, a, b; integer i;
    task cyc(input integer n); begin repeat (n) @(posedge clk); #2; end endtask
    task sel; begin cyc(8); ui[2] = 0; cyc(8); end endtask
    task des; begin cyc(8); ui[2] = 1; cyc(12); end endtask
    task xfer(input [7:0] v); for (i = 7; i >= 0; i = i - 1) begin
        ui[1] = v[i]; cyc(6); r[i] = uo[0]; ui[0] = 1; cyc(6); ui[0] = 0; end endtask
    task addr(input [7:0] w); begin sel; xfer(8'h84); xfer(w); des; end endtask
    task put(input [7:0] w, input [15:0] v); begin addr(w); sel; xfer(8'h85); xfer(v[7:0]); xfer(v[15:8]); des; end endtask
    task get(input [7:0] w); begin addr(w); sel; xfer(8'h05); xfer(0); a = r; xfer(0); b = r; des;
        $write(" word%0d=%h%h", w, b, a); end endtask
    task reset; begin rst_n = 0; cyc(5); $write(" [reset uo=%b oe=%b out=%b]", uo, uio_oe, uio_out); rst_n = 1; cyc(5); end endtask
    initial begin
        reset; put(0, 16'h1234); put(200, 16'h1234); get(0); get(200); reset; get(0); get(200);
        sel; xfer(8'h0F); xfer(0); xfer(0); a = r; des; $display(" version=%0d", a); $finish;
    end
endmodule
