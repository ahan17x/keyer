`default_nettype none
`timescale 1ns / 1ps
// Pair 8 (docs/outside_cores.md): alexforencich's uart (AXI stream) and
// Keyer's fw/uart.s on tile 0. Keyer TX uo2 -> the core's rxd; the core's
// txd -> Keyer RX ui3. Both at 50 MHz; the core's prescale is
// Fclk / (baud * 8) = 50e6 / (115200 * 8) = 54 (its README), Keyer's
// BAUD_DIV 434 (fw/uart.s).
module top_8_uart_af ();
  reg clk;
  reg rst_n;
  reg core_rst_n;
  reg ena;
  reg [7:0] ui_in;        // host SPI on bits 2:0 (keyer_tb.Pads)
  reg [7:0] uio_ext;      // pull-ups
  wire [7:0] uo_out, uio_out, uio_oe;
  wire [7:0] uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext);

  wire core_txd;
  wire [7:0] ui_k = {ui_in[7:4], core_txd, ui_in[2:0]};

  tt_um_ahan17x_keyer #(.NCORES(3), .MEM512(8'h01)) user_project (
      .ui_in(ui_k), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst_n));

  // the core's stream ports, driven and watched by the test
  reg  [7:0] s_tdata;
  reg        s_tvalid;
  wire       s_tready;
  wire [7:0] m_tdata;
  wire       m_tvalid;
  wire tx_busy, rx_busy, rx_overrun_error, rx_frame_error;

  uart #(.DATA_WIDTH(8)) core (
      .clk(clk), .rst(!core_rst_n),
      .s_axis_tdata(s_tdata), .s_axis_tvalid(s_tvalid), .s_axis_tready(s_tready),
      .m_axis_tdata(m_tdata), .m_axis_tvalid(m_tvalid), .m_axis_tready(1'b1),
      .rxd(uo_out[2]), .txd(core_txd),
      .tx_busy(tx_busy), .rx_busy(rx_busy),
      .rx_overrun_error(rx_overrun_error), .rx_frame_error(rx_frame_error),
      .prescale(16'd54));

  // the core's error strobes, counted from its reset release
  reg [15:0] n_frame_err, n_overrun_err;
  always @(posedge clk)
    if (!core_rst_n) begin
      n_frame_err <= 0;
      n_overrun_err <= 0;
    end else begin
      n_frame_err <= n_frame_err + rx_frame_error;
      n_overrun_err <= n_overrun_err + rx_overrun_error;
    end
endmodule
