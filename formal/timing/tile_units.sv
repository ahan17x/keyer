// Task tile_U / s0tile_U (QA's P1b, gap K, 2026-12-28): what arrives at the
// input ports of every unit of the tile, in the cycle SEMANTICS states and
// with its value. The core, the pin unit, the FIFOs and the memory wrapper
// are the frozen modules; the host interface, capture and replay and the
// serializer are stand-ins with free outputs. "The executing instruction"
// is the word on the memory's read port, decoded in tile_ref.svh.
//   U1  serializer (15.1, 15.2): SERCFG, SERTX to SERIC, SERRX and SERST
//       arrive during the slot that executes them, with rs[7:0] or n, the
//       CRC mark and the executing thread; replay group 7 writes the holding
//       register through the same port (15.9 c); each thread's period and
//       tick are that thread's
//   U2  capture and replay (14.1, 14.2, 14.5, 10.3, 15.9 c): CAPC and the
//       five host strobes, with their values; levels, running, tid, the
//       serializer's bytes, frame ends and run-outs
//   U3  the core: the word, whether it is a fetch (2.1), the FIFOs' heads
//       and flags, the engines' status, the host's controls
//   U4  the FIFOs: the thread's and the host's push, pop, clear and byte (8)
//   U5  the host interface: its pads, and every value a host read returns (10.4)
//   U6  the program memory (10.5, 14.1): host before capture before replay
//       before the fetch of the next slot's thread at its PC after this
//       cycle's host PC write (10.3); every word executed or read is the
//       last one written to that address
`include "tile_ref.svh"
    wire u_repw;
`ifdef Q_S0
    assign u_repw = 1'b0;
`else
    assign u_repw = u_cr.rep_tx_we;
`endif
    always @(*) if (r_ok) begin
        // U1
        assert(u_ser.cfg_we == s_cfg);
        if (s_cfg) assert(u_ser.cfg_val == rs[7:0] && u_ser.cfg_tid == r_t);
        assert(u_ser.tx_we == (s_tx || u_repw));
        if (s_tx && !u_repw) assert(u_ser.tx_val == s_txv && u_ser.tx_val_c == s_txc);
        assert(u_ser.rx_ack == s_rx);
        assert(u_ser.st_ack == s_st);
        assert(u_ser.period == u_core.v_period);
        assert(u_ser.tm_tick[0] == (u_core.v_period[15:0]  != 16'd0 && u_core.v_presc[15:0]  == 16'd0));
        assert(u_ser.tm_tick[1] == (u_core.v_period[31:16] != 16'd0 && u_core.v_presc[31:16] == 16'd0));
        assert(u_ser.level == r_lv[7:0]);
        // U2
        assert(u_cr.level == r_lv && u_cr.running == u_core.running && u_cr.tid == r_t);
        assert(u_cr.host_busy == (u_host.imem_we || u_host.imem_re));
        assert(u_cr.core_ctrl_we == s_capc);
        if (s_capc) assert(u_cr.core_ctrl_val == rs[3:0]);
        assert(u_cr.host_ctrl_we == u_host.cr_ctrl_we);
        if (u_host.cr_ctrl_we) assert(u_cr.host_ctrl_val == u_host.cr_ctrl_val[3:0]);
        assert(u_cr.cap_cfg_we == u_host.cap_cfg_we && u_cr.cap_buf_we == u_host.cap_buf_we);
        assert(u_cr.rep_cfg_we == u_host.rep_cfg_we && u_cr.rep_buf_we == u_host.rep_buf_we);
        if (u_host.cap_cfg_we) assert(u_cr.cap_cfg_val == u_host.cap_cfg_val);
        if (u_host.cap_buf_we) assert(u_cr.cap_buf_val == u_host.cap_buf_val);
        if (u_host.rep_cfg_we) assert(u_cr.rep_cfg_val == u_host.rep_cfg_val);
        if (u_host.rep_buf_we) assert(u_cr.rep_buf_val == u_host.rep_buf_val);
        assert(u_cr.mem_rdata == w);
`ifndef Q_S0
        if (u_repw) assert(u_ser.tx_val == u_cr.rep_tx_val[7:0] && u_ser.tx_val_c == u_cr.rep_tx_val[8]);
        assert(u_ser.miso_lv == r_lv[14:11] && u_ser.cap_take == u_cr.cap_take);
        if (u_host.cap_buf_we || u_host.rep_buf_we) assert(u_cr.buf_idx == u_host.buf_idx);
        assert(u_cr.ser_byte == u_ser.byte_done && u_cr.ser_fend == u_ser.frame_end);
        if (u_ser.byte_done) assert(u_cr.ser_v == u_ser.byte_v);
        assert(u_cr.ser_tx_full == u_ser.tx_full && u_cr.ser_runout == u_ser.tx_runout);
        assert(u_cr.ser_cfg_we == s_cfg && u_cr.ser_tx_we == s_tx);
        assert(u_core.host_pc_hi == u_host.pc_hi);
`endif
        // U3
        assert(u_core.imem_rdata == w && u_core.fetch_ok == r_fv);
        assert(u_core.level == r_lv && u_core.level2 == r_lv2);
        assert(u_core.cap_active == u_cr.cap_active && u_core.rep_active == u_cr.rep_active);
        assert(u_core.ser_tx_full == u_ser.tx_full && u_core.ser_tx_idle == u_ser.tx_idle);
        assert(u_core.ser_rx_valid == u_ser.rx_valid && u_core.ser_rx_end == u_ser.rx_end);
        assert(u_core.ser_rd_st == u_ser.rd_st && u_core.ser_rd_rx == u_ser.rd_rx);
        assert(u_core.host_run_we == u_host.run_we && u_core.host_rst == u_host.rst_pulse);
        if (u_host.run_we) assert(u_core.host_run_val == u_host.run_val);
        assert(u_core.host_pc_we == u_host.pc_we);
        if (u_host.pc_we != 2'b00) assert(u_core.host_pc_val == u_host.pc_val);
        // U5
        assert({u_host.csn, u_host.mosi, u_host.sck} == ui_in[2:0]);
        assert(u_host.imem_rdata == w && u_host.imem_allowed == (u_core.running == 2'b00));
        assert(u_host.running == u_core.running && u_host.halted == u_core.halted && u_host.blocked == u_core.blocked);
        assert({u_host.pc1, u_host.pc0} == u_core.v_pc);
        assert(u_host.level == r_lv[15:0] && u_host.uo_out == {uo_out[7:2], 2'b00});
        assert(u_host.uio_out == uio_out && u_host.uio_oe == uio_oe && u_host.od_mask == u_pins.od_mask);
        assert(u_host.cr_status == u_cr.status && u_host.cr_count == u_cr.count);
        assert(u_host.cap_cfg_rd == u_cr.cap_cfg_rd && u_host.cap_buf_rd == u_cr.cap_buf_rd);
        assert(u_host.rep_cfg_rd == u_cr.rep_cfg_rd && u_host.rep_buf_rd == u_cr.rep_buf_rd);
        // the pin unit's other inputs; what it makes of them is tile_P's P1
        assert(u_pins.host_mode_we == u_host.pinmode_we);
    end

    // U4. occupancy of each FIFO (8): its own count port, tied to its flags
    // by tile_W's W3. Thread 0's, then thread 1's.
    always @(*) if (r_ok) begin
        assert(fifos[0].u_inbox.clear  == (u_host.fifo_clr[0]   || u_host.rst_pulse[0]));
        assert(fifos[0].u_outbox.clear == (u_host.fifo_clr[1] || u_host.rst_pulse[0]));
        assert(fifos[0].u_inbox.push == u_host.inbox_push[0] && fifos[0].u_outbox.pop == u_host.outbox_pop[0]);
        if (u_host.inbox_push[0]) assert(fifos[0].u_inbox.wr_data == u_host.inbox_wdata);
        assert(fifos[0].u_inbox.pop   == (x && r_t == 1'b0 && i_pop  && fifos[0].u_inbox.count  != 5'd0));
        assert(fifos[0].u_outbox.push == (x && r_t == 1'b0 && i_push && fifos[0].u_outbox.count != 5'd16));
        if (x && r_t == 1'b0 && i_push) assert(fifos[0].u_outbox.wr_data == rs[7:0]);
        assert(u_core.inbox_rdata[7:0] == fifos[0].u_inbox.rd_data);
        assert(u_core.inbox_empty[0]  == (fifos[0].u_inbox.count  == 5'd0));
        assert(u_core.inbox_full[0]   == (fifos[0].u_inbox.count  == 5'd16));
        assert(u_core.outbox_empty[0] == (fifos[0].u_outbox.count == 5'd0));
        assert(u_core.outbox_full[0]  == (fifos[0].u_outbox.count == 5'd16));
        assert(fifos[0].u_inbox.count <= 5'd16 && fifos[0].u_outbox.count <= 5'd16);
        assert(fifos[1].u_inbox.clear  == (u_host.fifo_clr[2]   || u_host.rst_pulse[1]));
        assert(fifos[1].u_outbox.clear == (u_host.fifo_clr[3] || u_host.rst_pulse[1]));
        assert(fifos[1].u_inbox.push == u_host.inbox_push[1] && fifos[1].u_outbox.pop == u_host.outbox_pop[1]);
        if (u_host.inbox_push[1]) assert(fifos[1].u_inbox.wr_data == u_host.inbox_wdata);
        assert(fifos[1].u_inbox.pop   == (x && r_t == 1'b1 && i_pop  && fifos[1].u_inbox.count  != 5'd0));
        assert(fifos[1].u_outbox.push == (x && r_t == 1'b1 && i_push && fifos[1].u_outbox.count != 5'd16));
        if (x && r_t == 1'b1 && i_push) assert(fifos[1].u_outbox.wr_data == rs[7:0]);
        assert(u_core.inbox_rdata[15:8] == fifos[1].u_inbox.rd_data);
        assert(u_core.inbox_empty[1]  == (fifos[1].u_inbox.count  == 5'd0));
        assert(u_core.inbox_full[1]   == (fifos[1].u_inbox.count  == 5'd16));
        assert(u_core.outbox_empty[1] == (fifos[1].u_outbox.count == 5'd0));
        assert(u_core.outbox_full[1]  == (fifos[1].u_outbox.count == 5'd16));
        assert(fifos[1].u_inbox.count <= 5'd16 && fifos[1].u_outbox.count <= 5'd16);
        assert(u_host.outbox0_rdata == fifos[0].u_outbox.rd_data && u_host.outbox1_rdata == fifos[1].u_outbox.rd_data);
        assert(u_host.inbox0_count == fifos[0].u_inbox.count && u_host.inbox1_count == fifos[1].u_inbox.count);
        assert(u_host.outbox0_count == fifos[0].u_outbox.count && u_host.outbox1_count == fifos[1].u_outbox.count);
    end

    // U6
    wire u_h = u_host.imem_we || u_host.imem_re;
    wire u_e = u_cr.mem_we || u_cr.mem_re;
    wire [PW-1:0] u_pco = r_t ? u_core.v_pc[PW-1:0] : u_core.v_pc[2*PW-1:PW];   // the other thread's PC
    wire          u_pcw = u_host.pc_we[!r_t] && !u_core.running[!r_t];
`ifdef Q_S0
    wire [PW-1:0] u_pcn = u_pcw ? u_host.pc_val : u_pco;
`else
    wire [PW-1:0] u_pcn = !u_pcw ? u_pco : u_host.pc_hi ? {u_host.pc_val[0], u_pco[7:0]} : {1'b0, u_host.pc_val};
`endif
    wire [PW-1:0] u_adr = u_h ? u_host.imem_addr : u_e ? u_cr.mem_addr : u_pcn;
    wire          u_we  = u_host.imem_we || (!u_h && u_cr.mem_we);
    wire [15:0]   u_wd  = u_host.imem_we ? u_host.imem_wdata : u_cr.mem_wdata;
    // a stand-in may ask for things the frozen units never do at once
    always @(*) if (r_ok) begin
        assume(!(u_host.imem_we && u_host.imem_re));      // proved in tile_H
        assume(!(u_h && u_e));                            // proved in tile_R
    end
    reg           m_set, m_rd;                            // the tracked word is written; it was read
    reg [15:0]    m_w;
    reg [PW-1:0]  m_adr;
    always @(posedge clk) begin
        if (!r_pv) m_set <= 1'b0;
        else if (u_imem.we && u_imem.addr == u_imem.u_sram.trk) begin m_set <= 1'b1; m_w <= u_imem.wdata; end
        m_rd  <= !u_imem.we && u_imem.addr == u_imem.u_sram.trk;
        m_adr <= u_adr;
    end
    always @(*) if (r_ok) begin
        assert(u_imem.we == u_we && u_imem.addr == u_adr);
        if (u_we) assert(u_imem.wdata == u_wd);
        if (m_set && m_rd) assert(w == m_w);
        if (m_set) assert(u_imem.u_sram.u_w.word == m_w);
        assert(m_rd == u_imem.u_sram.u_w.rd);
        if (x) assert(m_adr == r_pc);                     // what executes was fetched at the PC (2.1)
    end
