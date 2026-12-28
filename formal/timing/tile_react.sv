// Task tile_R / s0tile_R (QA's P1b, gap K, 2026-12-28): what the serializer
// and the capture and replay unit DO with a strobe, in the cycle after the
// slot that sends it. The core, the serializer and the capture unit are the
// frozen modules; the pin unit, the FIFOs, the host interface and the
// program memory are stand-ins with free outputs. tile_U shows that a strobe
// reaches the unit's port; this shows that the unit's registers change at
// the end of that same cycle, from the word on the memory's read port on.
//   R1  SERCFG, SERTX to SERIC, SERRX, SERST (15.2), the holding register
//       and what else may write it (15.3, 15.9 c)
//   R2  the transmitter starts, and takes a byte, only in a symbol tick of
//       the owner's timer, and starts in the first one it can (15.1, 15.3, 15.8)
//   R3  ARM, DISARM, START and STOP from CAPC and from the host (14.2, 14.5)
//   R4  the host's CAP_CFG, CAP_BUF, REP_CFG and REP_BUF writes (10.3)
//   R5  the serializer's byte, frame end and run-out in the capture and
//       replay unit, and the replay's byte in the serializer (15.9 c)
//   R6  the memory port has one user a cycle, and an engine takes only a
//       cycle whose fetch is for a thread that is not running (14.1)
`include "tile_ref.svh"
    localparam [1:0] TX_IDLE = 2'd0, TX_DATA = 2'd1;
    wire h_ctl = u_host.cr_ctrl_we;
    wire a_arm = (h_ctl && u_host.cr_ctrl_val[0]) || (s_capc && rs[0]);
    wire a_dis = (h_ctl && u_host.cr_ctrl_val[1]) || (s_capc && rs[1]);
    wire a_sta = (h_ctl && u_host.cr_ctrl_val[2]) || (s_capc && rs[2]);
    wire a_stp = (h_ctl && u_host.cr_ctrl_val[3]) || (s_capc && rs[3]);
    wire [PW-1:0] a_n = u_cr.rep_len != 0 ? u_cr.rep_len : u_cr.cap_w;
    // 15.1: the symbol tick, from the owner's timer registers
    wire a_per = u_ser.owner ? u_core.v_period[31:16] != 16'd0 : u_core.v_period[15:0] != 16'd0;
    wire a_pre = u_ser.owner ? u_core.v_presc[31:16] == 16'd0 : u_core.v_presc[15:0] == 16'd0;
`ifdef Q_S0
    wire a_mode = u_ser.cfg[1:0] == 2'd1 || u_ser.cfg[1:0] == 2'd2;                 // 3 is off (19)
    wire a_repw = 1'b0;
    wire [8:0] a_repv = 9'd0;
`else
    wire a_mode = u_ser.cfg[1:0] != 2'd0;
    wire a_repw = u_cr.rep_tx_we;
    wire [8:0] a_repv = u_cr.rep_tx_val;
`endif
    wire a_tick = a_mode && a_per && a_pre;
    wire a_half = u_ser.cfg[1:0] == 2'd2 && u_ser.tx_half;                          // 15.3 rule 1
    wire a_strt = a_tick && !a_half && u_ser.tx_state == TX_IDLE && u_ser.tx_full;  // rule 2
    wire [15:0] a_stat = {5'd0, u_ser.rx_drop, u_ser.rx_ferr, u_ser.rx_serr, u_ser.rx_ovr, u_ser.rx_cok,
                          u_ser.rx_c5ok, u_ser.rx_end, u_ser.rx_state, u_ser.rx_valid,
                          u_ser.tx_state != TX_IDLE, u_ser.tx_full};                // 15.7

    always @(*) if (r_ok) begin
        assert(u_ser.tx_idle == (u_ser.tx_state == TX_IDLE));
        assert(u_ser.rd_st == a_stat);
        assert(u_ser.rd_rx == (u_ser.rx_valid ? {8'd0, u_ser.rx_hold} : a_stat));
        assert(!(a_repw && (s_tx || s_cfg || u_ser.tx_full)));                      // the case tile_U's U1 leaves out
        // R6
        assert(!(u_cr.mem_we && u_cr.mem_re));
        if (u_cr.mem_we || u_cr.mem_re)
            assert(!u_host.imem_we && !u_host.imem_re && !u_core.running[!r_t]);
        assert(u_cr.cap_active == (u_cr.cap_armed || u_cr.q_count != 2'd0));        // 14.8
        assert(u_cr.status == {1'b0, u_cr.rep_under, u_cr.rep_done, u_cr.rep_active, u_cr.cap_ovf,
                               u_cr.cap_done, u_cr.cap_trig, u_cr.cap_active});
        // the abort's idle(m, P, N) goes out in the slot of the SERCFG (15.2)
        if (s_cfg) begin
            assert(u_ser.pin_valid == (u_ser.tx_state != TX_IDLE));
            if (u_ser.pin_valid) begin
                assert(u_ser.pin_k == u_ser.cfg[7:6] && u_ser.pin_wout);
                if (u_ser.cfg[1:0] == 2'd1) assert(!u_ser.pin_drive && !u_ser.pin_p && u_ser.pin_n);
                if (u_ser.cfg[1:0] == 2'd2) assert(u_ser.pin_drive && !u_ser.pin_p && !u_ser.pin_n);
`ifndef Q_S0
                if (u_ser.cfg[1:0] == 2'd3) assert(u_ser.pin_drive && u_ser.pin_p == u_ser.cfg[2]);
                assert(u_ser.pin_sel == (u_ser.cfg[1:0] == 2'd3 ? 2'b01 : 2'b11));
`endif
            end
        end else if (u_ser.pin_valid) assert(a_tick);                               // R2
    end

    always @(posedge clk) if (r_ok && $past(rst_n)) begin
        // R1
        if ($past(s_cfg)) begin
            assert(u_ser.cfg == $past(rs[7:0]) && u_ser.owner == $past(r_t));
            assert(!u_ser.tx_full && u_ser.tx_hold == 8'd0 && !u_ser.tx_hold_c && u_ser.tx_state == TX_IDLE);
            assert(u_ser.tx_sh == 8'd0 && !u_ser.tx_c && !u_ser.tx_app && u_ser.tx_n == 5'd0 && !u_ser.tx_half
                   && !u_ser.tx_bit && u_ser.tx_ones == 3'd0 && !u_ser.tx_line && u_ser.crc_m == 32'd0
                   && u_ser.crc5 == 5'd0);
            assert(!u_ser.rx_state && u_ser.rx_sh == 8'hFF && u_ser.rx_n == 3'd0 && u_ser.rx_ones == 3'd0
                   && !u_ser.rx_psym && u_ser.rx_cnt == 16'd0 && u_ser.rx_w && !u_ser.rx_first
                   && u_ser.rx_hold == 8'd0 && !u_ser.rx_valid && !u_ser.rx_end && !u_ser.rx_ovr
                   && !u_ser.rx_serr && !u_ser.rx_ferr && !u_ser.rx_c5ok && !u_ser.rx_cok && !u_ser.rx_drop);
`ifndef Q_S0
            assert(!u_ser.rx_pend && u_ser.rx_pipe == 2'd0);
`endif
        end else begin
            assert(u_ser.cfg == $past(u_ser.cfg) && u_ser.owner == $past(u_ser.owner));
            if ($past(s_tx)) assert(u_ser.tx_full && u_ser.tx_hold == $past(s_txv) && u_ser.tx_hold_c == $past(s_txc));
            else if ($past(a_repw))
                assert(u_ser.tx_full && {u_ser.tx_hold_c, u_ser.tx_hold} == $past(a_repv));                  // R5
            else begin
                assert(u_ser.tx_hold == $past(u_ser.tx_hold) && u_ser.tx_hold_c == $past(u_ser.tx_hold_c));
                if (u_ser.tx_full) assert($past(u_ser.tx_full));
                else if ($past(u_ser.tx_full)) assert($past(a_tick));                                        // R2
            end
            // SERRX takes the byte, or else the frame end and the drop flag
            if ($past(s_rx && u_ser.rx_valid)) assert(!u_ser.rx_valid);
            if ($past(s_rx && !u_ser.rx_valid)) assert(!u_ser.rx_end);
            if ($past(s_st || (s_rx && !u_ser.rx_valid)))
                assert(!u_ser.rx_drop || (u_ser.rx_state && !$past(u_ser.rx_state)));
            // and nothing else does, but a frame start (15.5)
            if (!(u_ser.rx_state && !$past(u_ser.rx_state))) begin
                if (!$past(s_rx && u_ser.rx_valid) && $past(u_ser.rx_valid))
                    assert(u_ser.rx_valid && u_ser.rx_hold == $past(u_ser.rx_hold));
                if (!$past(s_rx && !u_ser.rx_valid) && $past(u_ser.rx_end)) assert(u_ser.rx_end);
                if (!$past(s_st || (s_rx && !u_ser.rx_valid)) && $past(u_ser.rx_drop)) assert(u_ser.rx_drop);
            end
            // R2
            if (u_ser.tx_state != $past(u_ser.tx_state) || u_ser.tx_sh != $past(u_ser.tx_sh)
                || u_ser.tx_n != $past(u_ser.tx_n)) assert($past(a_tick));
            if ($past(a_strt)) assert(u_ser.tx_state == TX_DATA && u_ser.tx_n == 5'd0
                                      && u_ser.tx_sh == $past(u_ser.tx_hold) && !u_ser.tx_full);
            else if ($past(u_ser.tx_state) == TX_IDLE) assert(u_ser.tx_state == TX_IDLE);
        end
        // R3
        if ($past(a_arm)) begin
            assert(u_cr.cap_armed == ($past(u_cr.cap_len) != 0) && u_cr.cap_done == ($past(u_cr.cap_len) == 0));
            assert(!u_cr.cap_trig && !u_cr.cap_ovf && u_cr.cap_n == 0 && u_cr.cap_w == 0 && u_cr.q_count == 2'd0
                   && u_cr.cap_was_armed);
        end else begin
            if (u_cr.cap_armed) assert($past(u_cr.cap_armed && !a_dis));
            assert(u_cr.cap_was_armed == $past(u_cr.cap_was_armed));
            if (u_cr.cap_w != $past(u_cr.cap_w))
                assert($past(u_cr.mem_we) && u_cr.cap_w == $past(u_cr.cap_w) + 1'b1);
        end
        if ($past(a_sta)) begin
            assert(u_cr.rep_active == ($past(a_n) != 0) && u_cr.rep_done == ($past(a_n) == 0));
            assert(!u_cr.rep_under && u_cr.rep_k == 0 && u_cr.rep_f == 0 && u_cr.rep_dt == 12'd0
                   && u_cr.pf_count == 2'd0 && !u_cr.pf_fly);
        end else begin
            if ($past(a_stp)) assert(!u_cr.rep_active && u_cr.rep_done);
            if (u_cr.rep_active) assert($past(u_cr.rep_active) && u_cr.rep_done == $past(u_cr.rep_done));
        end
        // R4
        if ($past(u_host.cap_cfg_we)) begin
            assert(u_cr.cap_group == $past(u_host.cap_cfg_val[2:0]) && u_cr.cap_mask == $past(u_host.cap_cfg_val[7:4]));
            assert(u_cr.cap_tpat == $past(u_host.cap_cfg_val[11:8]) && u_cr.cap_tmask == $past(u_host.cap_cfg_val[15:12]));
        end else assert(u_cr.cap_cfg_rd == $past(u_cr.cap_cfg_rd));
        if ($past(u_host.rep_cfg_we))
            assert(u_cr.rep_group == $past(u_host.rep_cfg_val[2:0]) && u_cr.rep_mask == $past(u_host.rep_cfg_val[7:4]));
        else assert(u_cr.rep_cfg_rd == $past(u_cr.rep_cfg_rd));
        if (!$past(u_host.cap_buf_we)) assert(u_cr.cap_buf_rd == $past(u_cr.cap_buf_rd));
        if (!$past(u_host.rep_buf_we)) assert(u_cr.rep_buf_rd == $past(u_cr.rep_buf_rd));
`ifdef Q_S0
        if ($past(u_host.cap_buf_we)) assert({u_cr.cap_len, u_cr.cap_base} == $past(u_host.cap_buf_val));
        if ($past(u_host.rep_buf_we)) assert({u_cr.rep_len, u_cr.rep_base} == $past(u_host.rep_buf_val));
`else
        if ($past(u_host.cap_buf_we)) case ($past(u_host.buf_idx))
            2'd0: assert(u_cr.cap_base == {1'b0, $past(u_host.cap_buf_val)} && u_cr.cap_len == $past(u_cr.cap_len));
            2'd1: assert(u_cr.cap_len == {1'b0, $past(u_host.cap_buf_val)} && u_cr.cap_base == $past(u_cr.cap_base));
            2'd2: assert({u_cr.cap_len, u_cr.cap_base} == $past({u_host.cap_buf_val[1], u_cr.cap_len[7:0],
                                                                  u_host.cap_buf_val[0], u_cr.cap_base[7:0]}));
            default: ;
        endcase
        if ($past(u_host.rep_buf_we)) case ($past(u_host.buf_idx))
            2'd0: assert(u_cr.rep_base == {1'b0, $past(u_host.rep_buf_val)} && u_cr.rep_len == $past(u_cr.rep_len));
            2'd1: assert(u_cr.rep_len == {1'b0, $past(u_host.rep_buf_val)} && u_cr.rep_base == $past(u_cr.rep_base));
            2'd2: assert({u_cr.rep_len, u_cr.rep_base} == $past({u_host.rep_buf_val[1], u_cr.rep_len[7:0],
                                                                  u_host.rep_buf_val[0], u_cr.rep_base[7:0]}));
            default: ;
        endcase
        // R5: group 7 (15.9 c)
        if ($past(u_cr.cap_armed && u_cr.cap_group == 3'd7 && !a_arm)) begin
            if ($past(u_ser.byte_done)) begin
                assert(u_cr.cap_n == $past(u_cr.cap_n) + 1'b1 && u_cr.cap_trig);
                if ($past(u_cr.q_count) == 2'd0) assert(u_cr.q_count == 2'd1 && u_cr.q0 == {8'd0, $past(u_ser.byte_v)});
                if (!$past(s_cfg)) assert(u_ser.rx_valid == $past(u_ser.rx_valid && !s_rx));
            end else assert(u_cr.cap_n == $past(u_cr.cap_n));
            if ($past(u_ser.frame_end)) assert(!u_cr.cap_armed);
        end
        if ($past(u_cr.rep_active && u_cr.rep_group == 3'd7 && !a_sta)) begin
            assert($past(u_ser.tx_runout) == (u_cr.rep_under && !$past(u_cr.rep_under)) || $past(u_cr.rep_under));
            if ($past(u_ser.tx_runout)) assert(!u_cr.rep_active && u_cr.rep_done && u_cr.rep_under);
            if (u_cr.rep_k != $past(u_cr.rep_k)) assert($past(a_repw));
        end
        if ($past(a_repw)) assert($past(u_cr.rep_active && u_cr.rep_group == 3'd7 && !a_sta && !a_stp && !u_ser.tx_runout));
`endif
    end
