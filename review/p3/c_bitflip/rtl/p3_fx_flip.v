/* REVIEW (review/p3): the chip's host front end and crossbar without the
 * tiles, wired as tt_um_ahan17x_keyer wires them; the tile buses are ports.
 * Sources of review/p3/c_bitflip/rtl (the flip unit). Used only to measure area and timing of the non-tile
 * logic, so that candidates 3c and 3d are compared like for like. */
`default_nettype none

module p3_fx_flip #(
    parameter NCORES = 3,
    parameter FLIP_NB = 2,
    parameter FLIP_MB = 2,
    parameter FLIP_DB = 0,
    parameter FLIP_SHADOW = 1
) (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       clk,
    input  wire       rst_n,
    input  wire [8*NCORES-1:0] uo_t,
    input  wire [8*NCORES-1:0] uio_out_t,
    input  wire [8*NCORES-1:0] uio_oe_t,
    output wire [8*NCORES-1:0] ui_t
);
    wire [NCORES-1:0]    sel, irq;
    wire [14*NCORES-1:0] own;
    wire [14*8-1:0]      pass;
    wire [5*8-1:0]       loop;
    wire                 front_miso;
    wire                 flip_cfg_we, flip_ctl_we;
    wire [3:0]           flip_idx;
    wire [7:0]           flip_wdata, flip_status;
    genvar k;
    generate
        for (k = 0; k < NCORES; k = k + 1) begin : g_irq
            assign irq[k] = uo_t[k*8 + 1];
        end
    endgenerate
    keyer_front #(.NCORES (NCORES)) u_front (
        .clk (clk), .rst_n (rst_n),
        .sck (ui_in[0]), .mosi (ui_in[1]), .csn (ui_in[2]), .miso (front_miso),
        .irq (irq), .sel (sel), .own (own), .pass (pass), .loop (loop),
        .flip_cfg_we (flip_cfg_we), .flip_idx (flip_idx), .flip_ctl_we (flip_ctl_we),
        .flip_wdata (flip_wdata), .flip_status (flip_status)
    );
    keyer_xbar #(.NCORES (NCORES), .FLIP_NB (FLIP_NB), .FLIP_MB (FLIP_MB),
                 .FLIP_DB (FLIP_DB), .FLIP_SHADOW (FLIP_SHADOW)) u_xbar (
        .clk (clk), .rst_n (rst_n), .ui_in (ui_in), .uio_in (uio_in), .sel (sel),
        .own (own), .pass (pass), .loop (loop),
        .uo_t (uo_t), .uio_out_t (uio_out_t), .uio_oe_t (uio_oe_t),
        .front_miso (front_miso),
        .flip_cfg_we (flip_cfg_we), .flip_idx (flip_idx), .flip_ctl_we (flip_ctl_we),
        .flip_wdata (flip_wdata), .flip_status (flip_status),
        .uo_out (uo_out), .uio_out (uio_out), .uio_oe (uio_oe), .ui_t (ui_t)
    );
endmodule
