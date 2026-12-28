// Task tile_M / s0tile_M (2026-12-28): the way back to the host, from the
// ports of the host interface to the tile's MISO and IRQ outputs. The host
// interface is the frozen module; every other unit is a stand-in with free
// outputs. tile_U shows that each value below is, at that port and in every
// cycle, the unit's own; so together: what a pad shows of a register, when.
//   M1  uo_out[0]: which byte of which register is read, in which cycle, and
//       each of its bits on the pin (10.1, 10.2, 10.4); 0 at all other times
//   M2  IMEM_ADDR and the address of every IMEM_DATA word, and when a word
//       is read (10.3, 10.4)
//   M3  uo_out[1]: the eight IRQ conditions and IRQEN, written at the end of
//       e + 3 (10.3, 11)
`define H_CSN ui_in[2]
`ifdef Q_S0
    localparam MW = 8;
    localparam [7:0] M_VER = 8'd3;                  // 19
`else
    localparam MW = 9;
    localparam [7:0] M_VER = 8'd4;
`endif
    reg r_pv = 1'b0;
    always @(posedge clk) r_pv <= 1'b1;
    always @(*) if (!r_pv) assume(!rst_n);
    wire r_ok = r_pv && rst_n;
`include "spi_ref.svh"
    wire m_stop = u_host.running == 2'b00;
    wire m_wr   = h_done && !h_cmd && h_wr;
    // M2
    reg [MW-1:0] m_adr;
    reg          m_we, m_re, m_re1;
    reg [15:0]   m_word;
    always @(posedge clk) begin
        m_we  <= rst_n && m_wr && h_reg == 7'h05 && h_ph && m_stop;                          // e + 4 of a high byte
        m_re  <= rst_n && h_rd && m_stop && (h_cmd ? h_byte[6:0] == 7'h05 : h_reg == 7'h05 && h_ph);
        m_re1 <= rst_n && m_re;
        if (!rst_n) begin m_adr <= 0; m_word <= 16'd0; end
        else begin
            if (m_we || (h_rd && !h_cmd && h_reg == 7'h05 && h_ph && m_stop)) m_adr <= m_adr + 1'b1;
            if (m_wr && h_reg == 7'h04 && h_nd == 4'd0) m_adr <= h_byte;
`ifndef Q_S0
            if (m_wr && h_reg == 7'h04 && h_nd == 4'd1) m_adr <= {h_byte[0], m_adr[7:0]};
`endif
            if (m_re1) m_word <= u_host.imem_rdata;
        end
    end
    // M3
    reg [7:0] m_en;
    always @(posedge clk) if (!rst_n) m_en <= 8'd0;
        else if (m_wr && h_reg == 7'h0C && h_nd == 4'd0) m_en <= h_byte;
    wire [7:0] m_irq = {u_host.cr_status[5], u_host.cr_status[2], u_host.inbox1_count == 5'd0,
                        u_host.inbox0_count == 5'd0, u_host.halted[1], u_host.halted[0],
                        u_host.outbox1_count != 5'd0, u_host.outbox0_count != 5'd0};
    // M1. the table of 10.4: byte i of the register's pattern
    wire [1:0] i4 = h_idx[1:0];
    wire       i2 = h_idx[0];
    reg  [7:0] m_v;
    always @(*) begin
        m_v = 8'd0;
        case (h_reg)
            7'h00: m_v = {6'd0, u_host.running};
            7'h01: m_v = {2'd0, u_host.blocked, u_host.halted, u_host.running};
            7'h02: m_v = i2 ? u_host.pc0 >> 8 : u_host.pc0;
            7'h03: m_v = i2 ? u_host.pc1 >> 8 : u_host.pc1;
            7'h04: m_v = i2 ? m_adr >> 8 : m_adr;
            7'h05: m_v = h_ph ? m_word[15:8] : m_word[7:0];
            7'h07: m_v = u_host.outbox0_rdata;
            7'h09: m_v = u_host.outbox1_rdata;
            7'h0A: m_v = i4 == 2'd0 ? u_host.inbox0_count : i4 == 2'd1 ? u_host.outbox0_count
                         : i4 == 2'd2 ? u_host.inbox1_count : u_host.outbox1_count;
            7'h0B: m_v = u_host.od_mask;
            7'h0C: m_v = m_en;
            7'h0D: m_v = i4 == 2'd0 ? u_host.level[7:0] : i4 == 2'd1 ? u_host.level[15:8]
                         : i4 == 2'd2 ? u_host.uo_out : 8'd0;
            7'h0F: m_v = i2 ? M_VER : 8'h4B;
            7'h10: m_v = i2 ? u_host.uio_oe : u_host.uio_out;
            7'h11: m_v = u_host.cr_status;
            7'h12: m_v = i2 ? u_host.cap_cfg_rd[15:8] : u_host.cap_cfg_rd[7:0];
            7'h14: m_v = u_host.rep_cfg_rd;
`ifdef Q_S0
            7'h13: m_v = i2 ? u_host.cap_buf_rd[15:8] : u_host.cap_buf_rd[7:0];
            7'h15: m_v = i2 ? u_host.rep_buf_rd[15:8] : u_host.rep_buf_rd[7:0];
            7'h16: m_v = i2 ? u_host.cr_count[15:8] : u_host.cr_count[7:0];
`else
            7'h13: m_v = i4 == 2'd0 ? u_host.cap_buf_rd[7:0] : i4 == 2'd1 ? u_host.cap_buf_rd[16:9]
                         : i4 == 2'd2 ? {6'd0, u_host.cap_buf_rd[17], u_host.cap_buf_rd[8]} : 8'd0;
            7'h15: m_v = i4 == 2'd0 ? u_host.rep_buf_rd[7:0] : i4 == 2'd1 ? u_host.rep_buf_rd[16:9]
                         : i4 == 2'd2 ? {6'd0, u_host.rep_buf_rd[17], u_host.rep_buf_rd[8]} : 8'd0;
            7'h16: m_v = i4 == 2'd0 ? u_host.cr_count[7:0] : i4 == 2'd1 ? u_host.cr_count[16:9]
                         : i4 == 2'd2 ? {6'd0, u_host.cr_count[17], u_host.cr_count[8]} : 8'd0;
`endif
            default: ;
        endcase
    end
    // the byte is sampled at the first falling edge after the byte before it
    // and shifts one bit per falling edge; the pin shows its top bit
    reg       m_pend;
    reg [7:0] m_sh;
    always @(posedge clk)
        if (!rst_n || !h_on) begin m_pend <= 1'b0; m_sh <= 8'd0; end
        else begin
            if (h_rd) m_pend <= 1'b1;
            else if (h_dn) m_pend <= 1'b0;
            if (h_dn) m_sh <= m_pend ? m_v : {m_sh[6:0], 1'b0};
        end
    always @(*) if (r_ok) begin
        assert(uo_out[0] == m_sh[7]);                                                        // M1
        assert(uo_out[1] == ((m_irq & m_en) != 8'd0));                                       // M3
        assert(u_host.imem_addr == m_adr && u_host.imem_re == m_re && u_host.imem_we == m_we);  // M2
    end
    // ties of the reference to the interface's own registers, asserted too
    always @(*) if (r_ok) begin
        assert(u_host.sck_s == h_sck && u_host.mosi_s == h_mosi && u_host.csn_s == h_csn);
        assert(u_host.bitcnt == h_n && u_host.shift_in == h_sh && u_host.byte_done == h_done && u_host.rx_byte == h_byte);
        assert(u_host.byte_idx == (h_cmd ? 8'd0 : h_idx + 8'd1) && h_idx <= 8'd254);
        assert(h_nd == (h_idx > 8'd15 ? 4'd15 : h_idx[3:0]) && (!h_cmd || (h_idx == 8'd0 && !h_ph)));
        assert(h_cmd || h_idx == 8'd254 || h_ph == h_idx[0]);
        assert(u_host.is_write == h_wr && u_host.reg_sel == h_reg);
        assert(u_host.imem_hi == (h_ph && h_reg == 7'h05));
        assert(u_host.load_pending == m_pend && u_host.tx_shift == m_sh && u_host.irq_en == m_en);
        assert(u_host.imem_re_d == m_re1 && u_host.imem_rd_q == m_word);
    end
