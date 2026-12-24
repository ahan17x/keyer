`default_nettype none
`timescale 1ns / 1ps
// Pair 2 (docs/outside_cores.md): alexforencich's i2c_slave (AXI stream,
// address 0x50) and Keyer's fw/i2c_master.s on tile 0 (SCL uio2, SDA
// uio3, open drain). Each line is the AND of every side's drive, released
// to 1 as by a pull-up; Keyer drives a line low when its output enable is
// set and its output is 0. Both at 50 MHz.
module top_2_i2cs_af ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;

  wire core_scl_o, core_scl_t, core_sda_o, core_sda_t;
  wire [7:0] k_drv = ~(uio_oe & ~uio_out);
  wire scl = k_drv[2] & core_scl_o;
  wire sda = k_drv[3] & core_sda_o;
  wire [7:0] line = {uio_ext[7:4], sda, scl, uio_ext[1:0]};
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & line);

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  reg  [7:0] s_tdata;
  reg        s_tvalid, s_tlast;
  wire       s_tready;
  wire [7:0] m_tdata;
  wire       m_tvalid, m_tlast;
  wire       busy, bus_addressed, bus_active;
  wire [6:0] bus_address;

  i2c_slave core (
      .clk(clk), .rst(!core_rst_n), .release_bus(1'b0),
      .s_axis_data_tdata(s_tdata), .s_axis_data_tvalid(s_tvalid), .s_axis_data_tready(s_tready),
      .s_axis_data_tlast(s_tlast),
      .m_axis_data_tdata(m_tdata), .m_axis_data_tvalid(m_tvalid), .m_axis_data_tready(1'b1),
      .m_axis_data_tlast(m_tlast),
      .scl_i(scl), .scl_o(core_scl_o), .scl_t(core_scl_t),
      .sda_i(sda), .sda_o(core_sda_o), .sda_t(core_sda_t),
      .busy(busy), .bus_address(bus_address), .bus_addressed(bus_addressed), .bus_active(bus_active),
      .enable(1'b1), .device_address(7'h50), .device_address_mask(7'h7F));

  // read-data handshakes on s_axis (each one a byte the core took to send)
  reg [15:0] n_s_taken;
  always @(posedge clk)
    if (!core_rst_n) n_s_taken <= 0;
    else n_s_taken <= n_s_taken + (s_tvalid & s_tready);
endmodule
