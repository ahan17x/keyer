`default_nettype none
`timescale 1ns / 1ps

/* Testbench wrapper for cocotb. The bidirectional pads are modelled: uio_in
   follows the DUT's own drive when uio_oe is set and the external level
   (uio_ext, driven by the test) otherwise. */
module tb ();

  // Keyer-N tiles in the RTL build (test/Makefile: make NCORES=3 sets it
  // with -Ptb.NCORES). The gate-level netlist has no parameter: it is built
  // with the top's default.
  parameter NCORES = 2;
  // Program memory per tile (SEMANTICS 19, D-085): bit k = 1 gives tile k
  // 512 words, 0 keyer-s0's 256-word tile (test/Makefile MEM512, -Ptb.MEM512).
  parameter [7:0] MEM512 = 8'hFF;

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

`ifdef SDF
  // The SDF build (test/Makefile SDF=<corner>, docs/GL_SDF_HARNESS.md). The
  // test writes ui_in, uio_ext, rst_n and ena at a rising clock edge, as in
  // every other build; the netlist gets them SDF_IN_DELAY later, the input
  // delay of the run's SDC (set_input_delay 3.3334 on every input), and
  // samples them at the next rising edge, the same edge as in the other
  // builds. The pads are sampled at each rising edge into sdf_uo,
  // sdf_uio_out and sdf_uio_oe (the values before the edge: every path
  // from clk to a pad has a delay), and the test compares those.
  `define SDF_IN_DELAY 3.334
  `define TB_UI      sdf_ui
  `define TB_UIO_EXT sdf_uio_ext
  `define TB_ENA     sdf_ena
  `define TB_RST_N   sdf_rst_n
  reg [7:0] sdf_ui, sdf_uio_ext;
  reg sdf_ena, sdf_rst_n;
  reg sdf_applied = 1'b0;
  always @(posedge clk) begin
    #(`SDF_IN_DELAY);
    sdf_ui = ui_in;
    sdf_uio_ext = uio_ext;
    sdf_ena = ena;
    sdf_rst_n = rst_n;
    sdf_applied = 1'b1;
  end
  always @(negedge clk) sdf_applied = 1'b0;
  // The test may change an input only at a rising edge, before it is
  // applied: anywhere else the netlist would see it a cycle late.
  always @(ui_in or uio_ext or ena or rst_n)
    if ($realtime > 0 && (sdf_applied || clk !== 1'b1)) begin
      $display("SDF-INPUT t=%0t: an input changed away from a rising clock edge", $realtime);
      $fatal(1, "the SDF build applies inputs %0.3f ns after the rising edge they are written at", `SDF_IN_DELAY);
    end
  reg [7:0] sdf_uo, sdf_uio_out, sdf_uio_oe;
  always @(posedge clk) begin
    sdf_uo <= uo_out;
    sdf_uio_out <= uio_out;
    sdf_uio_oe <= uio_oe;
  end
  // Clock to pad: for each pad bit {uio_oe, uio_out, uo_out} (bit 0 = uo0),
  // the fewest and most ps from the last rising edge to a 0/1 change, and
  // the number of changes, from the first edge with the netlist's rst_n
  // high (test/test_gl_sdf.py reads them).
  wire [23:0] sdf_pads = {uio_oe, uio_out, uo_out};
  reg [24*32-1:0] sdf_dmin, sdf_dmax, sdf_nchg;
  realtime sdf_rise = 0.0;
  reg sdf_measure = 1'b0;
  initial begin
    sdf_dmin = {24{32'hFFFFFFFF}};
    sdf_dmax = 0;
    sdf_nchg = 0;
  end
  always @(posedge clk) begin
    sdf_rise = $realtime;
    if (sdf_rst_n === 1'b1) sdf_measure = 1'b1;
  end
  genvar sdf_i;
  generate
    for (sdf_i = 0; sdf_i < 24; sdf_i = sdf_i + 1) begin : sdf_pad
      reg prev = 1'bx;
      integer d;
      always @(sdf_pads[sdf_i]) begin
        if (sdf_measure && (prev === 1'b0 || prev === 1'b1) &&
            (sdf_pads[sdf_i] === 1'b0 || sdf_pads[sdf_i] === 1'b1)) begin
          d = $rtoi(($realtime - sdf_rise) * 1000.0 + 0.5);
          if (d < sdf_dmin[sdf_i*32 +: 32]) sdf_dmin[sdf_i*32 +: 32] = d;
          if (d > sdf_dmax[sdf_i*32 +: 32]) sdf_dmax[sdf_i*32 +: 32] = d;
          sdf_nchg[sdf_i*32 +: 32] = sdf_nchg[sdf_i*32 +: 32] + 1;
        end
        prev = sdf_pads[sdf_i];
      end
    end
  endgenerate
  // One corner's file, filtered by tools/gl_sdf.py (test/Makefile), on the
  // netlist at time zero.
  initial $sdf_annotate(`SDF_FILE, user_project);
`else
  `define TB_UI      ui_in
  `define TB_UIO_EXT uio_ext
  `define TB_ENA     ena
  `define TB_RST_N   rst_n
`endif

  assign uio_in = (uio_oe & uio_out) | (~uio_oe & `TB_UIO_EXT);

  // The IHP flow's gate-level netlist (tt_submission/*.v) has no power ports,
  // so power pins are connected only when USE_POWER_PINS is defined.
`ifdef USE_POWER_PINS
  wire VPWR = 1'b1;
  wire VGND = 1'b0;
`endif

`ifdef GL_TIMING
  // Timing simulation of the netlist with the layout's delays
  // (test/sdf_delays.py writes them into the netlist; test/Makefile
  // GL_TIMING=<corner>; D-104 2). The tests drive the pads just after a
  // rising edge of clk and read them in that edge's read-only phase, as in
  // zero-delay simulation. With real delays the pads cannot change in the
  // instant of the edge the DUT acts on, so the DUT's clock is clk delayed
  // by KEYER_DUT_CLK_DELAY ns (transport delay), which sdf_delays.py
  // defines at the top of the netlist it writes. What the test drives after
  // edge c reaches the DUT's edge that delay later (the edge zero-delay
  // simulation calls the end of cycle c); what the test reads at edge c+1
  // was launched by that DUT edge. So every path from an input pad to a
  // register has the delay, and every path from a register to an output
  // pad has the period minus it (the clock tree counted in both; the SDC
  // gives each 13.33 ns, its input and output delays being 3.33 ns of 16.67);
  // sdf_delays.py splits the period so both keep the same margin, and a
  // longer path shows as a cycle-exact mismatch. Paths between registers
  // have the whole period, as in silicon. The test clock's period is
  // KEYER_CLK_PS (keyer_tb.clock()), which sdf_delays.py --period-ps must
  // match.
  reg dut_clk;
  always @(clk) dut_clk <= #(`KEYER_DUT_CLK_DELAY) clk;
`else
  wire dut_clk = clk;
`endif

`ifdef GL_TEST
  tt_um_ahan17x_keyer user_project (
`else
  tt_um_ahan17x_keyer #(.NCORES (NCORES), .MEM512 (MEM512)) user_project (
`endif
`ifdef USE_POWER_PINS
      .VPWR   (VPWR),
      .VGND   (VGND),
`endif
      .ui_in  (`TB_UI),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (`TB_ENA),
      .clk    (dut_clk),
      .rst_n  (`TB_RST_N)
  );

  // Cycle cap (BUGS 98): every test starts with a reset, so a test that
  // runs more than KEYER_CYCLE_CAP cycles past its last reset is hung (the
  // longest, test_n_i2c_pair_lockstep, takes about 115,000). Raise it with
  // +keyer_cycle_cap=N.
  integer keyer_cycle_cap = 1000000;
  integer cycles_since_reset = 0;
  initial if ($value$plusargs("keyer_cycle_cap=%d", keyer_cycle_cap)) ;
  always @(posedge clk)
    if (!rst_n) cycles_since_reset <= 0;
    else begin
      cycles_since_reset <= cycles_since_reset + 1;
      if (cycles_since_reset >= keyer_cycle_cap) begin
        $display("KEYER CYCLE CAP: %0d cycles since the last reset (BUGS 98)", cycles_since_reset);
        $fatal(1, "a test ran past the cycle cap");
      end
    end

`ifdef COMPAT
  // SEMANTICS 16.4 (D-062): while the host never addresses 0x70-0x73, the
  // pads equal one tile's in every cycle. keyer_tile is the tile of the
  // current SEMANTICS (0.7 from D-072; the frozen top renamed until then); it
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

`ifdef LINEAGE
  // SEMANTICS 17 (D-072): under the lineage constraint a 0.7 tile is
  // cycle-identical at its pads to the 0.6.1 tile. keyer_s0_tile is the
  // 0.6.1 tile (src/keyer_s0_*, made by formal/legacy_s0/make.sh from tag
  // keyer-s0 with the identifiers renamed; the 256 x 16 SRAM model) with
  // D-100's one fix, which the 0.7 tile has too, so a host PC write in the
  // START cycle (constraint 8 of section 17) is inside this comparison;
  // formal/lineage_s1.sh compares with the tag itself. It runs
  // on the same pins as `frozen` (the 0.7 tile, above; needs COMPAT) with
  // its own pad model, and the first cycle the two tiles' pads differ stops
  // the run. Comparing the two tiles, not the top, keeps the check
  // independent of the front end (16.4 is the other check). A test whose
  // traffic leaves the constraint (a program or host traffic past word 255,
  // byte 2 of CAP_BUF / REP_BUF / CR_COUNT, the ISA version byte of ID)
  // clears lineage_on before that traffic (test/test.py lineage_off()).
  reg lineage_on = 1'b1;
  reg lineage_armed = 1'b0;
  wire [7:0] s0_uo_out, s0_uio_out, s0_uio_oe;
  wire [7:0] s0_uio_in = (s0_uio_oe & s0_uio_out) | (~s0_uio_oe & uio_ext);
  keyer_s0_tile s0 (
      .ui_in  (ui_in),
      .uo_out (s0_uo_out),
      .uio_in (s0_uio_in),
      .uio_out(s0_uio_out),
      .uio_oe (s0_uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );
  // The exceptions the constraint leaves (docs/spec-questions.md Q29, Q31):
  // the SCK fall that ends a read's last data byte loads the next byte
  // (10.2), and MISO shows its bit 7 until the cycle that acts on CS_n high
  // (10.1). No host samples it, but it differs from 0.6.1 when that next
  // byte differs: (a) after two bytes of CAP_BUF, REP_BUF or CR_COUNT, the
  // third byte (0 in 0.7, byte 0 again in 0.6.1, whose pattern has period
  // 2); (b) after an IMEM_DATA read that ends with word 255, the low byte of
  // word 256 (0.7) or of word 0 (0.6.1). MISO is not compared in those two
  // states of the 0.7 tile's host; every other pad, and MISO elsewhere, is.
  wire [6:0] lin_reg = frozen.u_host.reg_sel;
  wire lin_rd = !frozen.u_host.is_write;
  wire lin_tail = lin_rd && ((frozen.u_host.byte_idx[1:0] == 2'd3 &&
                              (lin_reg == 7'h13 || lin_reg == 7'h15 || lin_reg == 7'h16)) ||
                             (lin_reg == 7'h05 && frozen.u_host.imem_addr_q[8]));
  wire [7:0] lin_mask = {7'h7F, ~lin_tail};
  always @(posedge clk) if (!rst_n) lineage_armed <= 1'b1;
  always @(negedge clk)
    if (lineage_on && lineage_armed &&
        ({f_uo_out & lin_mask, f_uio_out, f_uio_oe} !== {s0_uo_out & lin_mask, s0_uio_out, s0_uio_oe})) begin
      $display("LINEAGE-MISMATCH t=%0t uo %b/%b uio_out %b/%b uio_oe %b/%b (0.7 tile/0.6.1 tile)",
               $time, f_uo_out, s0_uo_out, f_uio_out, s0_uio_out, f_uio_oe, s0_uio_oe);
      $fatal(1, "a 0.7 tile's pads differ from the 0.6.1 tile's (SEMANTICS 17)");
    end
`endif

endmodule
