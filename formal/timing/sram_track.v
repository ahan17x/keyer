// Program memory for task tile_U: the SRAM macros with one word of memory,
// at an address `trk` that is free but constant. A read of that address
// returns, one cycle later, the word last written to it; a read of any other
// address, a read before the first write and the cycle after a write return
// a free value. `trk` can be every address, so what is proved with it holds
// for every word. That the macro behaves like this is the foundry's model's
// claim, assumed here and not proved.
`default_nettype none
module RM_IHPSG13_1P_512x16_c2_bm_bist (
    input wire A_CLK, input wire A_MEN, input wire A_WEN, input wire A_REN,
    input wire [8:0] A_ADDR, input wire [15:0] A_DIN, input wire A_DLY,
    output wire [15:0] A_DOUT, input wire [15:0] A_BM,
    input wire A_BIST_CLK, input wire A_BIST_EN, input wire A_BIST_MEN,
    input wire A_BIST_WEN, input wire A_BIST_REN,
    input wire [8:0] A_BIST_ADDR, input wire [15:0] A_BIST_DIN, input wire [15:0] A_BIST_BM);
    wire [8:0] trk = $anyconst;
    timing_sram_word u_w (.clk(A_CLK), .hit(A_MEN && A_ADDR == trk), .we(A_WEN), .re(A_REN && !A_BIST_EN),
                          .bm(A_BM), .d(A_DIN), .q(A_DOUT));
endmodule
module RM_IHPSG13_1P_256x16_c2_bm_bist (
    input wire A_CLK, input wire A_MEN, input wire A_WEN, input wire A_REN,
    input wire [7:0] A_ADDR, input wire [15:0] A_DIN, input wire A_DLY,
    output wire [15:0] A_DOUT, input wire [15:0] A_BM,
    input wire A_BIST_CLK, input wire A_BIST_EN, input wire A_BIST_MEN,
    input wire A_BIST_WEN, input wire A_BIST_REN,
    input wire [7:0] A_BIST_ADDR, input wire [15:0] A_BIST_DIN, input wire [15:0] A_BIST_BM);
    wire [7:0] trk = $anyconst;
    timing_sram_word u_w (.clk(A_CLK), .hit(A_MEN && A_ADDR == trk), .we(A_WEN), .re(A_REN && !A_BIST_EN),
                          .bm(A_BM), .d(A_DIN), .q(A_DOUT));
endmodule
module timing_sram_word (
    input wire clk, input wire hit, input wire we, input wire re, input wire [15:0] bm, input wire [15:0] d,
    output wire [15:0] q);
    reg [15:0] word;
    reg        rd;
    wire [15:0] any = $anyseq;
    always @(posedge clk) begin
        if (hit && we) word <= (d & bm) | (word & ~bm);
        rd <= hit && re && !we;
    end
    assign q = rd ? word : any;
endmodule
