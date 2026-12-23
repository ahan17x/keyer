/* REVIEW (review/p3/d_direct_pass): keyer_xbar (NCORES = 3) with bit 4 of every
 * PASS byte forced to 0 when B4OFF = 1. Used on both sides of the equivalence
 * check: the frozen crossbar ignores bit 4, the sketch must equal it then. */
`default_nettype none

module p3_xbar_wrap #(
    parameter B4OFF = 1
) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire [7:0]    ui_in,
    input  wire [7:0]    uio_in,
    input  wire [2:0]    sel,
    input  wire [41:0]   own,
    input  wire [111:0]  pass,
    input  wire [39:0]   loop,
    input  wire [23:0]   uo_t,
    input  wire [23:0]   uio_out_t,
    input  wire [23:0]   uio_oe_t,
    input  wire          front_miso,
    output wire [7:0]    uo_out,
    output wire [7:0]    uio_out,
    output wire [7:0]    uio_oe,
    output wire [23:0]   ui_t
);
    wire [111:0] pass_m = (B4OFF != 0) ? (pass & ~{14{8'h10}}) : pass;
    keyer_xbar #(.NCORES (3)) u_xbar (
        .clk (clk), .rst_n (rst_n), .ui_in (ui_in), .uio_in (uio_in), .sel (sel),
        .own (own), .pass (pass_m), .loop (loop),
        .uo_t (uo_t), .uio_out_t (uio_out_t), .uio_oe_t (uio_oe_t),
        .front_miso (front_miso),
        .uo_out (uo_out), .uio_out (uio_out), .uio_oe (uio_oe), .ui_t (ui_t)
    );
endmodule
