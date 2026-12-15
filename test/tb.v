`default_nettype none
`timescale 1ns / 1ps

/* Testbench wrapper for cocotb. The bidirectional pads are modelled: uio_in
   follows the DUT's own drive when uio_oe is set and the external level
   (uio_ext, driven by the test) otherwise. */
module tb ();

`ifdef DUMP
  initial begin
    $dumpfile("tb.fst");
    $dumpvars(0, tb);
    #1;
  end
`endif

  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  assign uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext);

  // The IHP flow's gate-level netlist (tt_submission/*.v) has no power ports,
  // so power pins are connected only when USE_POWER_PINS is defined.
`ifdef USE_POWER_PINS
  wire VPWR = 1'b1;
  wire VGND = 1'b0;
`endif

  tt_um_ahan17x_keyer user_project (
`ifdef USE_POWER_PINS
      .VPWR   (VPWR),
      .VGND   (VGND),
`endif
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );

`ifdef COMPAT
  // SEMANTICS 16.4 (D-062): while the host never addresses 0x70-0x73, the
  // pads equal the frozen design's in every cycle. keyer_tile is the frozen
  // top renamed (scripts/check_frozen.sh compares it with rtl-freeze); it
  // runs here beside the Keyer-N top on the same pins, with its own pad
  // model, and the first cycle the pads differ stops the run. A test that
  // addresses the front end clears compat_on first.
  reg compat_on = 1'b1;
  reg compat_armed = 1'b0;
  wire [7:0] f_uo_out, f_uio_out, f_uio_oe;
  wire [7:0] f_uio_in = (f_uio_oe & f_uio_out) | (~f_uio_oe & uio_ext);
  keyer_tile frozen (
      .ui_in  (ui_in),
      .uo_out (f_uo_out),
      .uio_in (f_uio_in),
      .uio_out(f_uio_out),
      .uio_oe (f_uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );
  // Armed at the first clock edge in reset (synchronous reset: before it,
  // both hold X). Compared just before each rising edge.
  always @(posedge clk) if (!rst_n) compat_armed <= 1'b1;
  always @(negedge clk)
    if (compat_on && compat_armed &&
        ({uo_out, uio_out, uio_oe} !== {f_uo_out, f_uio_out, f_uio_oe})) begin
      $display("COMPAT-MISMATCH t=%0t uo %b/%b uio_out %b/%b uio_oe %b/%b (Keyer-N/frozen)",
               $time, uo_out, f_uo_out, uio_out, f_uio_out, uio_oe, f_uio_oe);
      $fatal(1, "Keyer-N pads differ from the frozen design (SEMANTICS 16.4)");
    end
`endif

endmodule
