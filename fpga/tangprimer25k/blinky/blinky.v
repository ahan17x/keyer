`default_nettype none
// Blinky for the Tang Primer 25K Dock: 50 MHz on E2 (core board Y1100),
// a square wave of about 1.5 Hz on PMOD J4 pin 5 (C11), and the same
// signal inverted on J4 pin 6 (C10). S1 (H11, high when pressed) holds the
// counter. Only for checking the open toolchain and the board.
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
    assign led_b = ~ctr[24];
endmodule
