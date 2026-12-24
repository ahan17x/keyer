`default_nettype none
`timescale 1ns / 1ps

/* Testbench top for test/test_peers_usb.py (run with test/peers_usb.mk): the
   chip's top level, tt_um_ahan17x_keyer (RTL, or the gate-level netlist with
   GL_TEST), on a low-speed USB cable with an outside host's packet layer,
   OpenCores usbhostslave 2.2's usbHost (fetched by scripts/peers_usb_fetch.sh,
   not in this repository), at its own 48 MHz clock. Ours, except usbHost.

   The cable. The chip's D+ is uio4 and D- is uio5 (fw/usb_hid_keyboard.s's
   contract); the chip drives a line only while its uio_oe bit is set. The
   board has the low-speed 1.5 kOhm pull-up on its D- line (to 3.3 V), the
   host 15 kOhm pull-downs on both of its lines (USB 2.0 section 7.1.5.1,
   peers/usb facts PU.7, PU.8). Each line is resolved here: a driver wins
   over the resistors; with nobody driving, the line with the board's
   pull-up reads 1 (1.5 kOhm against 15 kOhm) and the other 0; the chip and
   the host driving one line to different levels gives X and counts in
   `contention`.

   Faults (test_peers_usb.py's planted faults; all 0 in the real run):
     fault_swap  the cable crosses D+ and D-: the board's D+ (uio4) reaches
                 the host's D- and the board's D- (with the pull-up) the
                 host's D+.
     fault_crc   the chip's drive reaches the cable one bit time (BIT_CYCLES
                 clocks) late, and in each packet longer than 24 bit times
                 (a data packet; a handshake is 16) the last bit cell before
                 the EOP is inverted (J and K swapped). In NRZI that flips
                 one decoded bit, the last of the packet, which is the last
                 bit of its CRC16 (or a stuff bit after it).

   uio_in: as test/tb.v, a pin the chip drives reads the chip's own drive;
   otherwise the cable's level (D+, D-) or uio_ext (the other pins). The
   wishbone master (wbm_*) is ours: one access per toggle of wbm_go, timed
   as usbhostslave's model/wb_master_model.v times it (strobe from a rising
   edge until a rising edge that sees ack). */
module peers_usb_tb ();

  parameter NCORES = 3;
  parameter [7:0] MEM512 = 8'h01;
  parameter BIT_CYCLES = 40;           // one low-speed bit at 60 MHz

`ifdef DUMP
  initial begin
    $dumpfile("peers_usb_tb.fst");
    $dumpvars(0, peers_usb_tb);
    #1;
  end
`endif

  // ---------------------------------------------------------------- chip
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;
  wire [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

`ifdef USE_POWER_PINS
  wire VPWR = 1'b1;
  wire VGND = 1'b0;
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
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );

  // -------------------------------------------------------------- faults
  reg fault_swap = 1'b0;
  reg fault_crc = 1'b0;

  // the chip's drive of its D+ (uio4) and D- (uio5)
  wire c_en_p = (uio_oe[4] === 1'b1);
  wire c_en_m = (uio_oe[5] === 1'b1);
  wire c_p = uio_out[4];
  wire c_m = uio_out[5];

  // fault_crc: a delay line of one bit time, and the inversion
  // BIT_CYCLES + 1 deep: after rising edge k the line shows the chip's drive
  // of edge k - BIT_CYCLES
  reg [BIT_CYCLES:0] dl_en_p = 0, dl_en_m = 0, dl_p = 0, dl_m = 0;
  integer pkt_cycles = 0;
  reg in_se0_seen = 1'b0;
  integer inv_left = 0;
  integer crc_flips = 0;
  wire c_any = c_en_p | c_en_m;
  wire c_se0 = c_any && c_p === 1'b0 && c_m === 1'b0;
  always @(posedge clk) begin
    dl_en_p <= {dl_en_p[BIT_CYCLES-1:0], c_en_p};
    dl_en_m <= {dl_en_m[BIT_CYCLES-1:0], c_en_m};
    dl_p <= {dl_p[BIT_CYCLES-1:0], c_p === 1'b1};
    dl_m <= {dl_m[BIT_CYCLES-1:0], c_m === 1'b1};
    if (!c_any) begin
      pkt_cycles <= 0;
      in_se0_seen <= 1'b0;
    end else begin
      pkt_cycles <= pkt_cycles + 1;
      if (c_se0) in_se0_seen <= 1'b1;
    end
    // the first SE0 of a long packet enters the line now; the cell that
    // leaves the line during the next BIT_CYCLES clocks is the last one
    // before it
    if (fault_crc && c_se0 && !in_se0_seen && pkt_cycles > 24 * BIT_CYCLES) begin
      inv_left <= BIT_CYCLES;
      crc_flips <= crc_flips + 1;
    end else if (inv_left > 0)
      inv_left <= inv_left - 1;
  end
  wire inv = inv_left > 0;
  wire d_en_p = fault_crc ? dl_en_p[BIT_CYCLES] : c_en_p;
  wire d_en_m = fault_crc ? dl_en_m[BIT_CYCLES] : c_en_m;
  wire d_p = fault_crc ? (dl_p[BIT_CYCLES] ^ inv) : c_p;
  wire d_m = fault_crc ? (dl_m[BIT_CYCLES] ^ inv) : c_m;

  // ---------------------------------------------------------------- host
  reg hclk;
  reg hrst;
  wire [7:0] wb_rdat;
  wire wb_ack;
  reg [7:0] wb_adr = 8'h00;
  reg [7:0] wb_wdat = 8'h00;
  reg wb_we = 1'b0;
  reg wb_stb = 1'b0;
  wire host_sof_int, host_conn_int, host_resume_int, host_done_int;
  wire [1:0] h_out;                    // {D+, D-}
  wire h_out_tick, h_in_tick;
  wire h_en;
  wire h_fullspeed;
  wire [1:0] h_in;

  usbHost #(.HOST_FIFO_DEPTH(64), .HOST_FIFO_ADDR_WIDTH(6)) u_host (
      .clk_i               (hclk),
      .rst_i               (hrst),
      .address_i           (wb_adr),
      .data_i              (wb_wdat),
      .data_o              (wb_rdat),
      .we_i                (wb_we),
      .strobe_i            (wb_stb),
      .ack_o               (wb_ack),
      .usbClk              (hclk),
      .hostSOFSentIntOut   (host_sof_int),
      .hostConnEventIntOut (host_conn_int),
      .hostResumeIntOut    (host_resume_int),
      .hostTransDoneIntOut (host_done_int),
      .USBWireDataIn       (h_in),
      .USBWireDataInTick   (h_in_tick),
      .USBWireDataOut      (h_out),
      .USBWireDataOutTick  (h_out_tick),
      .USBWireCtrlOut      (h_en),
      .USBFullSpeed        (h_fullspeed)
  );

  // the wishbone master
  reg wbm_go = 1'b0;       // toggled by the test to start an access
  reg wbm_we = 1'b0;
  reg [7:0] wbm_adr = 8'h00;
  reg [7:0] wbm_wdat = 8'h00;
  reg wbm_done = 1'b0;     // toggles when the access is over
  reg [7:0] wbm_rdat = 8'h00;
  reg wbm_seen = 1'b0;
  always @(posedge hclk) begin
    if (wb_stb) begin
      if (wb_ack === 1'b1) begin
        wb_stb <= 1'b0;
        wb_we <= 1'b0;
        wbm_rdat <= wb_rdat;
        wbm_done <= ~wbm_done;
      end
    end else if (wbm_go != wbm_seen) begin
      wbm_seen <= wbm_go;
      wb_adr <= wbm_adr;
      wb_wdat <= wbm_wdat;
      wb_we <= wbm_we;
      wb_stb <= 1'b1;
    end
  end

  // --------------------------------------------------------------- cable
  // host side line A is the host's D+, line B its D-. Normal cable: A is
  // the board's D+ (uio4), B the board's D- (uio5, with the pull-up).
  wire a_c_en = fault_swap ? d_en_m : d_en_p;
  wire a_c_v  = fault_swap ? d_m : d_p;
  wire b_c_en = fault_swap ? d_en_p : d_en_m;
  wire b_c_v  = fault_swap ? d_p : d_m;
  wire a_pull = fault_swap ? 1'b1 : 1'b0;  // the line that carries the board's D- reads 1 when idle
  wire b_pull = fault_swap ? 1'b0 : 1'b1;

  function resolve;
    input h_drive, h_val, c_drive, c_val, pull;
    begin
      if (h_drive && c_drive)
        resolve = (h_val === c_val) ? h_val : 1'bx;
      else if (h_drive)
        resolve = h_val;
      else if (c_drive)
        resolve = c_val;
      else
        resolve = pull;
    end
  endfunction

  wire h_drive = (h_en === 1'b1);
  wire line_a = resolve(h_drive, h_out[1], a_c_en, a_c_v, a_pull);   // host D+
  wire line_b = resolve(h_drive, h_out[0], b_c_en, b_c_v, b_pull);   // host D-
  assign h_in = {line_a, line_b};

  // the board's D+ and D- as the chip's pads see them
  wire board_p = fault_swap ? line_b : line_a;
  wire board_m = fault_swap ? line_a : line_b;
  wire [7:0] cable_in = {uio_ext[7:6], board_m, board_p, uio_ext[3:0]};
  assign uio_in = (uio_oe & uio_out) | (~uio_oe & cable_in);

  // both ends driving one line to different levels
  integer contention = 0;
  always @(posedge hclk)
    if (h_drive && ((a_c_en && h_out[1] !== a_c_v) || (b_c_en && h_out[0] !== b_c_v)))
      contention <= contention + 1;

  // edges of the chip's own drive (activity count for the log)
  integer chip_packets = 0;
  reg c_any_q = 1'b0;
  always @(posedge clk) begin
    c_any_q <= c_any;
    if (c_any && !c_any_q) chip_packets <= chip_packets + 1;
  end

endmodule
