// Formal-only program memory stubs for formal/lineage_s1.sh: the two tiles'
// keyer_imem / keyer_s0_imem become ports without a body, and the miter
// (lineage_top.v) drives their rdata from one shared memory that both
// tiles address (SEMANTICS 17: words 0 to 255 are the same words in both).
`default_nettype none
module keyer_imem (
    input  wire        clk,
    input  wire        we,
    input  wire [8:0]  addr,
    input  wire [15:0] wdata,
    output wire [15:0] rdata
);
    // named copies of the ports, kept through flattening for the probes
    (* keep *) wire        p_we    = we;
    (* keep *) wire [8:0]  p_addr  = addr;
    (* keep *) wire [15:0] p_wdata = wdata;
    (* keep *) wire [15:0] p_rdata;               // driven by the miter
    assign rdata = p_rdata;
endmodule

module keyer_s0_imem (
    input  wire        clk,
    input  wire        we,
    input  wire [7:0]  addr,
    input  wire [15:0] wdata,
    output wire [15:0] rdata
);
    // named copies of the ports, kept through flattening for the probes
    (* keep *) wire        p_we    = we;
    (* keep *) wire [7:0]  p_addr  = addr;
    (* keep *) wire [15:0] p_wdata = wdata;
    (* keep *) wire [15:0] p_rdata;               // driven by the miter
    assign rdata = p_rdata;
endmodule
`default_nettype wire
