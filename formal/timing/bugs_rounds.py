"""The attack rounds of docs/PROOFS.md (2026-12-28): twenty new bugs each,
anywhere between a pad of the chip and the logic behind it. Entries as in
run.py's BUGS: name: (file, old text, new text, tasks expected to see it,
what breaks[, tile kind only]). Run them with attack.py."""

T5, T0 = "keyer_", "keyer_s0_"

ROUNDS = {1: {
    # outputs: enable, host pins
    "oe_late": ("tile", ("    // ---- pins -", ".uio_oe (uio_oe), .uo_out (uo_fw),", "wire [7:0]  uo_fw;"),
                ("    // ---- the pins -", ".uio_oe (r1_oe), .uo_out (uo_fw),",
                 "wire [7:0]  uo_fw, r1_oe;\n    reg [7:0] r1_q; always @(posedge clk) r1_q <= r1_oe;\n    assign uio_oe = r1_q;"),
                ["tile_P"], "a pin's output enable follows its value one cycle late"),
    "miso_irq_swap": ("tile", "assign uo_out = {uo_fw[7:2], irq, miso};", "assign uo_out = {uo_fw[7:2], miso, irq};",
                      ["tile_P", "tile_M"], "MISO and IRQ crossed at the tile's outputs"),
    # the way in
    "sync_oneflop": ("pins", "assign level  = {uo_out, sync2};", "assign level  = {uo_out, sync2[15:8], sync1[7:0]};",
                     ["tile_P", "pins_X"], "the uio pins pass one flop, not two: every level a cycle early"),
    "od_readback": ("pins", "sync1  <= {ui_in, uio_in};", "sync1  <= {ui_in, uio_in & ~(uio_oe & ~uio_out)};",
                    ["tile_P", "pins_X"], "a pin driven low reads 0 whatever the pad shows"),
    "ser_miso_shift": ("tile", ".miso_lv (level[14:11]),", ".miso_lv (level[15:12]),", ["tile_U"],
                       "the serializer reads MISO and Manchester input from the pin above", T5),
    "ser_level_late": ("tile", ("    // ---- serializer (SEMANTICS 15) -", "        .level (level[7:0])"),
                       ("    reg [7:0] r1_lv; always @(posedge clk) r1_lv <= level[7:0];\n    // ---- the serializer (SEMANTICS 15) -",
                        "        .level (r1_lv)"), ["tile_U"], "the serializer sees the USB pair one cycle late"),
    "ser_period_t0": ("tile", ".period (tm_period),", ".period ({tm_period[15:0], tm_period[15:0]}),", ["tile_U"],
                      "a receiver owned by thread 1 uses thread 0's bit time"),
    "cap_swap_banks": ("tile", "        .level (level), .running (running), .tid (dbg_tid),",
                       "        .level ({level[23:16], level[7:0], level[15:8]}), .running (running), .tid (dbg_tid),", ["tile_U"],
                       "capture groups 0-1 watch ui and groups 2-3 watch uio"),
    "cap_tid_inv": ("tile", ".running (running), .tid (dbg_tid), .host_busy", ".running (running), .tid (~dbg_tid), .host_busy",
                    ["tile_U"], "the engines take the running thread's fetches"),
    # configuration and data on the way to a unit
    "capcfg_bytes": ("tile", ".cap_cfg_val (cap_cfg_val),\n        .cap_buf_we (cap_buf_we), .cap_buf_val (cap_buf_val),\n        .rep_cfg_we (rep_cfg_we), .rep_cfg_val (rep_cfg_val),\n        .rep_buf_we (rep_buf_we), .rep_buf_val (rep_buf_val), .buf_idx (buf_idx),\n        .core",
                     ".cap_cfg_val ({cap_cfg_val[7:0], cap_cfg_val[15:8]}),\n        .cap_buf_we (cap_buf_we), .cap_buf_val (cap_buf_val),\n        .rep_cfg_we (rep_cfg_we), .rep_cfg_val (rep_cfg_val),\n        .rep_buf_we (rep_buf_we), .rep_buf_val (rep_buf_val), .buf_idx (buf_idx),\n        .core",
                     ["tile_U"], "CAP_CFG arrives with its two bytes exchanged", T5),
    "rep_data_rev": ("tile", ".rep_mask (rep_mask), .rep_data (rep_data),\n        .ser_valid",
                     ".rep_mask (rep_mask), .rep_data ({rep_data[0], rep_data[1], rep_data[2], rep_data[3]}),\n        .ser_valid",
                     ["tile_P"], "a replay writes its four pins in reverse order"),
    "outbox_cross": ("tile", ".outbox0_rdata (outbox_rdata[0]), .outbox1_rdata (outbox_rdata[1]),",
                     ".outbox0_rdata (outbox_rdata[1]), .outbox1_rdata (outbox_rdata[0]),", ["tile_U"],
                     "the host reads each outbox's bytes from the other"),
    "pins_stale": ("host", "2'd2: rd_byte = level[15:8];", "2'd2: rd_byte = {level[15:9], sck_s[1]};", ["tile_M"],
                   "the host's PINS read shows SCK in place of pin 8's level (the same pad, by another flop)"),
    # First written with the port's address priority turned round, engine over
    # host. That edit changes nothing the chip can do: tile_R's R6 proves that
    # the two never use the port in one cycle. This one took its place.
    "mem_entry_live": ("tile", ".wdata (host_imem_we ? host_imem_wdata : cr_mem_wdata),",
                       ".wdata (host_imem_we ? host_imem_wdata : {cr_mem_wdata[15:4], level[3:0]}),", ["tile_U"],
                       "a captured entry is stored with the pins of the write cycle, not the recorded ones"),
    # inside the units behind the pins
    "miso_cap_late": ("ser", "rx_pipe <= {tick3 & rx_pend, rx_pipe[1]};", "rx_pipe <= {rx_pipe[0] & 1'b0 | (tick3 & rx_pend), rx_pipe[1] & ~rx_n[2]};",
                      ["ser_X"], "SPI master: MISO is not taken for the second half of a byte", T5),
    "tx_se0_short": ("ser", "2'd0, 2'd1: t_pv = 1'b1;                       // se0()",
                     "2'd0: t_pv = 1'b1;\n                        2'd1: begin t_pv = 1'b1; t_pn = 1'b1; end", ["ser_X"],
                     "USB end of packet: SE0 lasts one bit time, not two"),
    "cap_dt_long": ("capture", "                cap_last <= s;\n                cap_dt <= 12'd1;", "                cap_last <= s;\n                cap_dt <= 12'd2;",
                    ["cap_X"], "every captured interval is one cycle too long", T5),
    # the chip's own wiring
    "xs_oneflop": ("keyer_xbar", "xs1 <= {ui_in, uio_in}; xs <= xs1;", "xs1 <= {ui_in, uio_in}; xs <= {ui_in, uio_in};", ["chip_T"],
                   "a passed-through pin follows its source after one cycle, not two"),
    "tile_uio_gate": ("keyer_xbar", "assign ui_hi[3 + p] = lb[7] ? uo_out[lb[2:0]] : ui_in[3 + p];",
                      "assign ui_hi[3 + p] = lb[7] ? uo_t[lb[2:0]] : ui_in[3 + p];", ["chip_T"],
                      "a loopback shows tile 0's bit, not the crossbar's output"),
    "coresel_now": ("keyer_front", "            if (!active && sel_pend) begin", "            if (sel_pend) begin", ["chip_T"],
                    "CORESEL changes the selected tile while CS_n is still low"),
}, 2: {
    # the FIFOs
    "fifo_overwrite": ("fifo", "if (do_push) mem[", "if (push) mem[", ["fifo_X"], "a push into a full FIFO overwrites the oldest byte"),
    "fifo_full_15": ("fifo", "assign full    = (wr_ptr[AW-1:0] == rd_ptr[AW-1:0]) && (wr_ptr[AW] != rd_ptr[AW]);",
                     "assign full    = (count >= 15);", ["tile_W"], "a FIFO is full with 15 bytes, not 16"),
    "fifo_head_next": ("fifo", "assign rd_data = mem[rd_ptr[AW-1:0]];", "assign rd_data = mem[rd_ptr[AW-1:0] + {{(AW-1){1'b0}}, pop}];",
                       ["fifo_X"], "a pop returns the byte after the oldest"),
    # the host interface
    "host_sck_early": ("host", "wire sck_rise = sck_s[1] & ~sck_s[2];", "wire sck_rise = sck_s[0] & ~sck_s[1];", ["tile_H", "tile_M"],
                       "MOSI is sampled from the cycle before SCK rose"),
    "irq_halt_swap": ("host", "inbox1_count == 5'd0, inbox0_count == 5'd0, halted,",
                      "inbox1_count == 5'd0, inbox0_count == 5'd0, halted[0], halted[1],", ["tile_M"],
                      "the two threads' halted interrupts are crossed"),
    "host_addr_wrap": ("host", "imem_addr_q <= imem_addr_q + 9'd1;   // mod 512",
                       "imem_addr_q <= {imem_addr_q[8], imem_addr_q[7:0] + 8'd1};", ["tile_M"],
                       "a program load wraps at word 256", T5),
    "host_idx_wrap": ("host", "if (byte_idx != 8'hFF) byte_idx <= byte_idx + 8'd1;", "byte_idx <= byte_idx + 8'd1;", ["tile_H"],
                      "after 256 bytes under one CS_n the byte count starts again"),
    # the core
    "bpin_zero_ext": ("core", "{{3{ir[5]}}, ir[5:0]}", "{3'd0, ir[5:0]}", ["core_V"], "a pin branch cannot go backwards", T5),
    "lr_self": ("core", "lr[tp] <= pc_inc;", "lr[tp] <= pc_cur;", ["core_V"], "JAL stores its own address"),
    "tmo_flag_tie": ("core", "c_we = wait_tmo; c_val = ~wait_base;", "c_we = wait_tmo; c_val = tm_reached;", ["core_V"],
                     "a timed wait whose event comes with the deadline reports a timeout"),
    "stop_keeps_dly": ("core", "if (xo_pc[tp] & do_stop)  begin running[tp] <= 1'b0; delay[tp] <= 8'd0; end",
                       "if (xo_pc[tp] & do_stop)  begin running[tp] <= 1'b0; end", ["core_S", "core_V"],
                       "STOP leaves the other thread's DELAY half counted"),
    "deadline_carry": ("core", "wire [15:0] tm_sum     = tm_base + {8'd0, imm8};",
                       "wire [15:0] tm_sum     = {tm_base[15:12], tm_base[11:0] + {4'd0, imm8}};", ["core_V"],
                       "DEADLINE loses the carry into bit 12"),
    # the pins
    "outb_no_release": ("pins", "n_uio_oe[i]  = ~cmd_data[i];", "n_uio_oe[i]  = uio_oe[i] | ~cmd_data[i];", ["tile_P"],
                        "OUTB never releases an open-drain pin"),
    "uo_edge_early": ("pins", "assign level2 = {uo_d2, lvl_d2};", "assign level2 = {uo_d1, lvl_d2};", ["tile_P"],
                      "an edge wait on one of the chip's own outputs compares with the wrong cycle"),
    # the engines
    "crc_unstuffed": ("ser", "e_do = 1'b1; e_b = ~crc_m[0]; c_do = 1'b1;", "e_do = 1'b1; e_b = ~crc_m[0];", ["ser_X"],
                      "ones in the CRC field are not counted for bit stuffing"),
    "ovr_overwrites": ("ser", "if (rx_valid) r_ovr = 1'b1;", "if (rx_valid) begin r_ovr = 1'b1; r_hold = v; end", ["ser_X"],
                       "a byte lost to overrun replaces the one still waiting"),
    "ovf_stays_armed": ("capture", "disarm | last | lost", "disarm | last", ["cap_X"], "a capture that overflows records on, with a hole"),
    "underrun_silent": ("capture", "(head ? (rep_dt > target) :", "(head ? 1'b0 :", ["cap_X"], "a replay that is too late hangs without the flag"),
    # the chip
    "wand_is_or": ("keyer_xbar", "(multi ? &(~o | v) : |(o & v))", "(|(o & v))", ["chip_T"], "two owners of an output pin are ORed, not ANDed"),
    "irqsrc_masked": ("keyer_front", "rd_byte[NCORES-1:0] = irq;", "rd_byte[NCORES-1:0] = irq & sel;", ["chip_T"],
                      "IRQSRC shows only the selected tiles"),
}}
