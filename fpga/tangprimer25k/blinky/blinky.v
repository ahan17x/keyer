`default_nettype none
// Blinky for the Tang Primer 25K Dock: 50 MHz on E2 (core board Y1100),
// a square wave of 50 MHz / 2^25 = 1.49 Hz on PMOD J4 pin 5 (C11), and one
// of twice that, 2.98 Hz, on J4 pin 6 (C10), so a capture tells the two
// pins (and the socket's two rows) apart. S1 (H11, high when pressed) holds
// the counter. Only for checking the open toolchain and the board.
module blinky (
    input  wire clk,
    input  wire s1,
    output wire led_a,
    output wire led_b
);
    reg [24:0] ctr = 25'd0;
    always @(posedge clk)
        if (!s1) ctr <= ctr + 25'd1;
    assign led_a = ctr[24];
    assign led_b = ctr[23];
endmodule
