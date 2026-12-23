`default_nettype none
`timescale 1ns / 1ps
// Pair 10 (docs/outside_cores.md): the OpenCores CAN controller
// (freecores/can, can_top, Igor Mohor; SJA1000-compatible, its Wishbone
// option CAN_WISHBONE_IF) and Keyer's fw/can.s on tile 0 (the bus on uio0,
// open drain; uo2 to uo6 are its threads' private pins). The bus is the
// AND of the core's tx_o and Keyer's drive (0 when its uio output enable
// is set and its output is 0), released to 1 (recessive); the core's rx_i
// and Keyer's uio0 read it. Both at 50 MHz.
module top_10_can_oc ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;

  wire core_tx;
  wire [7:0] k_drv = ~(uio_oe & ~uio_out);
  wire bus = k_drv[0] & core_tx;
  wire [7:0] line = {uio_ext[7:1], bus};
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & line);

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  reg  [7:0] wb_adr;
  reg  [7:0] wb_dat_w;
  wire [7:0] wb_dat_r;
  reg        wb_we, wb_stb, wb_cyc;
  wire       wb_ack, bus_off_on, irq_on, clkout;

  can_top core (
      .wb_clk_i(clk), .wb_rst_i(!core_rst_n), .wb_dat_i(wb_dat_w), .wb_dat_o(wb_dat_r),
      .wb_cyc_i(wb_cyc), .wb_stb_i(wb_stb), .wb_we_i(wb_we), .wb_adr_i(wb_adr), .wb_ack_o(wb_ack),
      .clk_i(clk), .rx_i(bus), .tx_o(core_tx), .bus_off_on(bus_off_on), .irq_on(irq_on),
      .clkout_o(clkout));
endmodule
