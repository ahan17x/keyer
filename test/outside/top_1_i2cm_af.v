`default_nettype none
`timescale 1ns / 1ps
// Pair 1 (docs/outside_cores.md): alexforencich's i2c_master (AXI-stream
// commands) and Keyer's fw/i2c_slave.s on tile 0 (SCL uio2, SDA uio3,
// open drain). Each line is the AND of every side's drive, released to 1
// as by a pull-up; Keyer drives a line low when its output enable is set
// and its output is 0. Both at 50 MHz.
module top_1_i2cm_af ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uo_out, uio_out, uio_oe;

  wire core_scl_o, core_scl_t, core_sda_o, core_sda_t;
  wire [7:0] k_drv = ~(uio_oe & ~uio_out);          // 0 where Keyer pulls low
  wire scl = k_drv[2] & core_scl_o;
  wire sda = k_drv[3] & core_sda_o;
  wire [7:0] line = {uio_ext[7:4], sda, scl, uio_ext[1:0]};
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & line);

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  reg  [6:0] cmd_address;
  reg        cmd_start, cmd_read, cmd_write, cmd_write_multiple, cmd_stop, cmd_valid;
  wire       cmd_ready;
  reg  [7:0] s_tdata;
  reg        s_tvalid, s_tlast;
  wire       s_tready;
  wire [7:0] m_tdata;
  wire       m_tvalid, m_tlast;
  wire       busy, bus_control, bus_active, missed_ack;

  i2c_master core (
      .clk(clk), .rst(!core_rst_n),
      .s_axis_cmd_address(cmd_address), .s_axis_cmd_start(cmd_start), .s_axis_cmd_read(cmd_read),
      .s_axis_cmd_write(cmd_write), .s_axis_cmd_write_multiple(cmd_write_multiple),
      .s_axis_cmd_stop(cmd_stop), .s_axis_cmd_valid(cmd_valid), .s_axis_cmd_ready(cmd_ready),
      .s_axis_data_tdata(s_tdata), .s_axis_data_tvalid(s_tvalid), .s_axis_data_tready(s_tready),
      .s_axis_data_tlast(s_tlast),
      .m_axis_data_tdata(m_tdata), .m_axis_data_tvalid(m_tvalid), .m_axis_data_tready(1'b1),
      .m_axis_data_tlast(m_tlast),
      .scl_i(scl), .scl_o(core_scl_o), .scl_t(core_scl_t),
      .sda_i(sda), .sda_o(core_sda_o), .sda_t(core_sda_t),
      .busy(busy), .bus_control(bus_control), .bus_active(bus_active), .missed_ack(missed_ack),
      .prescale(16'd125), .stop_on_idle(1'b0));

  reg [15:0] n_missed_ack;
  always @(posedge clk)
    if (!core_rst_n) n_missed_ack <= 0;
    else n_missed_ack <= n_missed_ack + missed_ack;
endmodule
