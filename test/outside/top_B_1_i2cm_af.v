`default_nettype none
`timescale 1ns / 1ps
// Part B, pair 1 (docs/outside_cores.md section 2): pair 1's top
// (alexforencich's i2c_master, Keyer's fw/i2c_slave.s: SCL uio2, SDA uio3)
// with one of the core's two line drives entering Keyer on ui7: sel = 0
// its SDA drive, 1 its SCL drive. The crossbar passes ui7 (PASS, tile 1's
// XOR) to uio4, and the uio4 pad is the core's contribution to that line's
// wired-AND; the other line is as in Part A.
// For the harness (partb.py): refpad = Keyer's SCL pad (uio2), raw = the
// core's drive on ui7, copy = the uio4 pad, t1_bit = tile 1's uio4 output.
module top_B_1_i2cm_af ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  reg sel;
  wire [7:0] uo_out, uio_out, uio_oe;

  wire core_scl_o, core_scl_t, core_sda_o, core_sda_t;
  wire raw = sel ? core_scl_o : core_sda_o;
  wire copy = uio_oe[4] ? uio_out[4] : 1'b1;
  wire [7:0] k_drv = ~(uio_oe & ~uio_out);
  wire scl = k_drv[2] & (sel ? copy : core_scl_o);
  wire sda = k_drv[3] & (sel ? core_sda_o : copy);
  wire [7:0] line = {uio_ext[7:4], sda, scl, uio_ext[1:0]};
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & line);
  wire [7:0] ui_k = {raw, ui_in[6:0]};
  wire refpad = scl;
  wire ksda = k_drv[3];                       // Keyer's own SDA drive
  wire t1_bit = user_project.uio_out_t[12];

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_k), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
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
