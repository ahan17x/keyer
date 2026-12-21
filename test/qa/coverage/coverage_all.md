# Coverage: all three builds

From: cov-2_255-0, cov-2_255-1, cov-2_255-2, cov-3_1-0, cov-3_1-1, cov-3_1-2, cov-3_255-0, cov-3_255-1, cov-3_255-2

| Module | Line | Branch | Toggle (bit transitions) |
|---|---|---|---|
| keyer_capture | 77/77 (100.0%) | - | 1080/1134 (95.2%) |
| keyer_core | 199/203 (98.0%) | - | 2762/3022 (91.4%) |
| keyer_fifo | 10/10 (100.0%) | - | 336/336 (100.0%) |
| keyer_front | 70/70 (100.0%) | - | 958/960 (99.8%) |
| keyer_host | 128/128 (100.0%) | - | 951/968 (98.2%) |
| keyer_imem | - | - | 86/86 (100.0%) |
| keyer_pins | 37/38 (97.4%) | - | 620/660 (93.9%) |
| keyer_s0_capture | 31/63 (49.2%) | - | 240/1064 (22.6%) |
| keyer_s0_core | 150/203 (73.9%) | - | 2439/2988 (81.6%) |
| keyer_s0_fifo | 10/10 (100.0%) | - | 150/336 (44.6%) |
| keyer_s0_host | 83/121 (68.6%) | - | 738/974 (75.8%) |
| keyer_s0_imem | - | - | 84/84 (100.0%) |
| keyer_s0_pins | 28/38 (73.7%) | - | 478/656 (72.9%) |
| keyer_s0_ser | 12/78 (15.4%) | - | 321/1286 (25.0%) |
| keyer_s0_tile | 3/3 (100.0%) | - | 810/1246 (65.0%) |
| keyer_ser | 94/94 (100.0%) | - | 1199/1380 (86.9%) |
| keyer_tile | 3/3 (100.0%) | - | 1226/1292 (94.9%) |
| keyer_xbar | 3/3 (100.0%) | - | 1472/1494 (98.5%) |
| tt_um_ahan17x_keyer | - | - | 669/680 (98.4%) |
| **all** | 938/1142 (82.1%) | - | 16619/20646 (80.5%) |

## Uncovered lines and branches

### keyer_core

- `keyer_core.v:408` line if: ``KEYER_COND_FNE: if (!in_empty) pc_next = pc_rel8;`
- `keyer_core.v:410` line case: `default: ;`
- `keyer_core.v:482` line case: `default: ;`
- `keyer_core.v:512` line case: `default: ;`

### keyer_pins

- `keyer_pins.v:159` line case: `default: ;`

### keyer_s0_capture

- `keyer_s0_capture.v:78` line if: `if (cap_cfg_we) begin`
- `keyer_s0_capture.v:82` line if: `if (cap_buf_we) begin cap_base <= cap_buf_val[7:0]; cap_len <= cap_buf_val[15:8]; end`
- `keyer_s0_capture.v:83` line if: `if (rep_cfg_we) begin rep_group <= rep_cfg_val[2:0]; rep_mask <= rep_cfg_val[7:4]; end`
- `keyer_s0_capture.v:84` line if: `if (rep_buf_we) begin rep_base <= rep_buf_val[7:0]; rep_len <= rep_buf_val[15:8]; end`
- `keyer_s0_capture.v:111` line case: `3'd1: nib = level[7:4];`
- `keyer_s0_capture.v:112` line case: `3'd2: nib = level[11:8];`
- `keyer_s0_capture.v:113` line case: `3'd3: nib = level[15:12];`
- `keyer_s0_capture.v:114` line case: `3'd4: nib = level[19:16];`
- `keyer_s0_capture.v:115` line case: `3'd5: nib = level[23:20];`
- `keyer_s0_capture.v:116` line case: `default: nib = 4'd0;`
- `keyer_s0_capture.v:142` line elsif: `if (arm) armed_n = (cap_len != 8'd0);    // length 0: done at once`
- `keyer_s0_capture.v:143` line if: `else if (disarm | last | lost) armed_n = 1'b0;`
- `keyer_s0_capture.v:145` line if: `if (arm) q_count_n = 2'd0;`
- `keyer_s0_capture.v:164` line if: `if (trig_now) cap_trig <= 1'b1;`
- `keyer_s0_capture.v:165` line if: `if (lost) cap_ovf <= 1'b1;`
- `keyer_s0_capture.v:166` line elsif: `if (produce) begin`
- `keyer_s0_capture.v:170` line if: `end else if (cap_armed & cap_trig) begin`
- `keyer_s0_capture.v:173` line if: `if (cap_wr) begin`
- `keyer_s0_capture.v:177` line if: `if (push) begin                       // lands at position q_count - cap_wr`
- `keyer_s0_capture.v:178` line if: `if (~q_count[1] & (~q_count[0] | cap_wr)) q0 <= entry;`
- `keyer_s0_capture.v:178` line else: `if (~q_count[1] & (~q_count[0] | cap_wr)) q0 <= entry;`
- `keyer_s0_capture.v:181` line if: `if (arm) begin`
- `keyer_s0_capture.v:219` line if: `if (stop | under | fin) begin rep_active <= 1'b0; rep_done <= 1'b1; end`
- `keyer_s0_capture.v:220` line if: `if (under) rep_under <= 1'b1;`
- `keyer_s0_capture.v:221` line elsif: `if (apply) begin`
- `keyer_s0_capture.v:224` line if: `end else if (rep_active && rep_dt != 12'd4095) begin`
- `keyer_s0_capture.v:227` line if: `if (rep_rd) rep_f <= rep_f + 8'd1;`
- `keyer_s0_capture.v:231` line if: `if (apply) pf0 <= pf1;`
- `keyer_s0_capture.v:232` line if: `if (pf_fly) begin`
- `keyer_s0_capture.v:233` line if: `if (~pf_count[0] | apply) pf0 <= mem_rdata;`
- `keyer_s0_capture.v:233` line else: `if (~pf_count[0] | apply) pf0 <= mem_rdata;`
- `keyer_s0_capture.v:236` line if: `if (start) begin`

### keyer_s0_core

- `keyer_s0_core.v:350` line case: ``KEYER_S0_AND: wr_val = A & B;`
- `keyer_s0_core.v:351` line case: ``KEYER_S0_OR:  wr_val = A | B;`
- `keyer_s0_core.v:355` line case: ``KEYER_S0_TST: begin wr_val = A & B; wr_en = 1'b0; end`
- `keyer_s0_core.v:356` line case: ``KEYER_S0_ADC: begin sum = {1'b0, A} + {1'b0, B} + {16'd0, C}; wr_val = sum[15:0]; c_we = 1'b1; c_val = sum[16`
- `keyer_s0_core.v:357` line case: ``KEYER_S0_SBC: begin sum = {1'b0, A} - {1'b0, B} - {16'd0, C}; wr_val = sum[15:0]; c_we = 1'b1; c_val = sum[16`
- `keyer_s0_core.v:358` line case: `default: begin wr_en = 1'b0; z_we = 1'b0; end`
- `keyer_s0_core.v:369` line case: ``KEYER_S0_NOT:  wr_val = ~A;`
- `keyer_s0_core.v:370` line case: ``KEYER_S0_NEG:  begin wr_val = 16'd0 - A; c_we = 1'b1; c_val = ~a_zero; end`
- `keyer_s0_core.v:379` line case: `default: begin wr_en = 1'b0; z_we = 1'b0; end`
- `keyer_s0_core.v:403` line case: ``KEYER_S0_COND_FE:  if (in_empty)  pc_next = pc_rel8;`
- `keyer_s0_core.v:403` line if: ``KEYER_S0_COND_FE:  if (in_empty)  pc_next = pc_rel8;`
- `keyer_s0_core.v:403` line else: ``KEYER_S0_COND_FE:  if (in_empty)  pc_next = pc_rel8;`
- `keyer_s0_core.v:404` line case: ``KEYER_S0_COND_FNE: if (!in_empty) pc_next = pc_rel8;`
- `keyer_s0_core.v:404` line if: ``KEYER_S0_COND_FNE: if (!in_empty) pc_next = pc_rel8;`
- `keyer_s0_core.v:404` line else: ``KEYER_S0_COND_FNE: if (!in_empty) pc_next = pc_rel8;`
- `keyer_s0_core.v:405` line if: ``KEYER_S0_COND_DR:  if (tm_reached) pc_next = pc_rel8;`
- `keyer_s0_core.v:406` line case: `default: ;`
- `keyer_s0_core.v:420` line case: ``KEYER_S0_OEF:  begin pin_valid = 1'b1; pin_op = 3'd2; end`
- `keyer_s0_core.v:422` line case: ``KEYER_S0_PP:   begin pin_valid = 1'b1; pin_op = 3'd4; end`
- `keyer_s0_core.v:429` line case: ``KEYER_S0_TSTP: begin z_we = 1'b1; z_val = ~lv; end`
- `keyer_s0_core.v:430` line case: `default: ;`
- `keyer_s0_core.v:437` line case: `default: ;`
- `keyer_s0_core.v:447` line case: ``KEYER_S0_RDCYC: begin wr_en = 1'b1; wr_val = cyc; end`
- `keyer_s0_core.v:449` line case: ``KEYER_S0_RDT:  begin wr_en = 1'b1; wr_val = tm_diff; end`
- `keyer_s0_core.v:451` line case: ``KEYER_S0_POPNB:  begin pop_req = ~in_empty; wr_en = ~in_empty; wr_val = {8'd0, in_head}; c_we = 1'b1; c_val =`
- `keyer_s0_core.v:453` line case: ``KEYER_S0_INB:   begin wr_en = 1'b1; wr_val = {8'd0, level[7:0]}; z_we = 1'b1; z_val = (level[7:0] == 8'd0); e`
- `keyer_s0_core.v:458` line case: ``KEYER_S0_CAPC:  cr_ctrl_we = 1'b1;`
- `keyer_s0_core.v:461` line case: ``KEYER_S0_SER: begin`
- `keyer_s0_core.v:464` line case: ``KEYER_S0_SERG_CFG: ser_cfg_req = 1'b1;`
- `keyer_s0_core.v:465` line case: ``KEYER_S0_SERG_TX, `KEYER_S0_SERG_TXC: begin`
- `keyer_s0_core.v:468` line case: ``KEYER_S0_SERG_RX: begin`
- `keyer_s0_core.v:473` line case: ``KEYER_S0_SERG_ST: begin wr_en = 1'b1; ser_st_req = 1'b1; end`
- `keyer_s0_core.v:474` line case: ``KEYER_S0_SERG_WT: begin is_wait = 1'b1; wait_base = ser_tx_idle & ~ser_tx_full; end`
- `keyer_s0_core.v:475` line case: `default: ;`
- `keyer_s0_core.v:478` line case: `default: ;`
- `keyer_s0_core.v:487` line case: ``KEYER_S0_DELAY: begin`
- `keyer_s0_core.v:488` line if: `if (dly_cur == 8'd0) begin`
- `keyer_s0_core.v:488` line else: `if (dly_cur == 8'd0) begin`
- `keyer_s0_core.v:489` line if: `if (imm8 == 8'd0) done = 1'b1;`
- `keyer_s0_core.v:489` line else: `if (imm8 == 8'd0) done = 1'b1;`
- `keyer_s0_core.v:496` line case: ``KEYER_S0_SETC:  begin c_we = 1'b1; c_val = 1'b1; end`
- `keyer_s0_core.v:497` line case: ``KEYER_S0_CLC:   begin c_we = 1'b1; c_val = 1'b0; end`
- `keyer_s0_core.v:498` line case: ``KEYER_S0_START: do_start = 1'b1;`
- `keyer_s0_core.v:499` line case: ``KEYER_S0_STOP:  do_stop = 1'b1;`
- `keyer_s0_core.v:502` line case: ``KEYER_S0_SERI, `KEYER_S0_SERIC: begin`
- `keyer_s0_core.v:505` line case: `default: ;`
- `keyer_s0_core.v:508` line case: `default: ;`
- `keyer_s0_core.v:601` line if: `if (host_rst[tt]) begin`
- `keyer_s0_core.v:628` line elsif: `if (delay_load) delay[tp] <= imm8;`
- `keyer_s0_core.v:629` line if: `else if (delay_dec) delay[tp] <= dly_cur - 8'd1;`
- `keyer_s0_core.v:637` line if: `if (xo_pc[tp] & do_start) begin running[tp] <= 1'b1; halted[tp] <= 1'b0; end`
- `keyer_s0_core.v:638` line if: `if (xo_pc[tp] & do_stop)  begin running[tp] <= 1'b0; delay[tp] <= 8'd0; end`
- `keyer_s0_core.v:652` line if: `if (host_rst[tp]) begin`

### keyer_s0_host

- `keyer_s0_host.v:166` line case: `R_STAT:    rd_byte = {2'd0, blocked, halted, running};`
- `keyer_s0_host.v:168` line case: `R_PC0:       rd_byte = byte_idx[0] ? pc0 : 8'd0;`
- `keyer_s0_host.v:182` line case: `R_PINS: case (byte_idx[1:0])`
- `keyer_s0_host.v:183` line case: `2'd1: rd_byte = level[7:0];`
- `keyer_s0_host.v:184` line case: `2'd2: rd_byte = level[15:8];`
- `keyer_s0_host.v:185` line case: `2'd3: rd_byte = uo_out;`
- `keyer_s0_host.v:186` line case: `default: rd_byte = 8'd0;`
- `keyer_s0_host.v:189` line case: `R_PINOUT: rd_byte = byte_idx[0] ? uio_out : uio_oe;`
- `keyer_s0_host.v:190` line case: `R_CR_CTRL:  rd_byte = cr_status;`
- `keyer_s0_host.v:191` line case: `R_CAP_CFG:  rd_byte = byte_idx[0] ? cap_cfg_rd[7:0] : cap_cfg_rd[15:8];`
- `keyer_s0_host.v:192` line case: `R_CAP_BUF:  rd_byte = byte_idx[0] ? cap_buf_rd[7:0] : cap_buf_rd[15:8];`
- `keyer_s0_host.v:193` line case: `R_REP_CFG:  rd_byte = rep_cfg_rd;`
- `keyer_s0_host.v:194` line case: `R_REP_BUF:  rd_byte = byte_idx[0] ? rep_buf_rd[7:0] : rep_buf_rd[15:8];`
- `keyer_s0_host.v:195` line case: `R_CR_COUNT: rd_byte = byte_idx[0] ? cr_count[7:0] : cr_count[15:8];`
- `keyer_s0_host.v:257` line else: `R_CTRL: if (data_idx == 8'd0) begin`
- `keyer_s0_host.v:260` line case: `R_PC0: if (data_idx == 8'd0) pc_we[0] <= 1'b1;`
- `keyer_s0_host.v:260` line if: `R_PC0: if (data_idx == 8'd0) pc_we[0] <= 1'b1;`
- `keyer_s0_host.v:260` line else: `R_PC0: if (data_idx == 8'd0) pc_we[0] <= 1'b1;`
- `keyer_s0_host.v:266` line else: `R_PINMODE: if (data_idx == 8'd0) pinmode_we <= 1'b1;`
- `keyer_s0_host.v:267` line else: `R_IRQEN:   if (data_idx == 8'd0) irq_en <= rx_byte;`
- `keyer_s0_host.v:268` line case: `R_FIFOCLR: if (data_idx == 8'd0) fifo_clr <= rx_byte[3:0];`
- `keyer_s0_host.v:268` line if: `R_FIFOCLR: if (data_idx == 8'd0) fifo_clr <= rx_byte[3:0];`
- `keyer_s0_host.v:268` line else: `R_FIFOCLR: if (data_idx == 8'd0) fifo_clr <= rx_byte[3:0];`
- `keyer_s0_host.v:269` line case: `R_CR_CTRL: if (data_idx == 8'd0) cr_ctrl_we <= 1'b1;`
- `keyer_s0_host.v:269` line if: `R_CR_CTRL: if (data_idx == 8'd0) cr_ctrl_we <= 1'b1;`
- `keyer_s0_host.v:269` line else: `R_CR_CTRL: if (data_idx == 8'd0) cr_ctrl_we <= 1'b1;`
- `keyer_s0_host.v:270` line case: `R_CAP_CFG: if (data_idx == 8'd1) cap_cfg_we <= 1'b1;`
- `keyer_s0_host.v:270` line if: `R_CAP_CFG: if (data_idx == 8'd1) cap_cfg_we <= 1'b1;`
- `keyer_s0_host.v:270` line else: `R_CAP_CFG: if (data_idx == 8'd1) cap_cfg_we <= 1'b1;`
- `keyer_s0_host.v:271` line case: `R_CAP_BUF: if (data_idx == 8'd1) cap_buf_we <= 1'b1;`
- `keyer_s0_host.v:271` line if: `R_CAP_BUF: if (data_idx == 8'd1) cap_buf_we <= 1'b1;`
- `keyer_s0_host.v:271` line else: `R_CAP_BUF: if (data_idx == 8'd1) cap_buf_we <= 1'b1;`
- `keyer_s0_host.v:272` line case: `R_REP_CFG: if (data_idx == 8'd0) rep_cfg_we <= 1'b1;`
- `keyer_s0_host.v:272` line if: `R_REP_CFG: if (data_idx == 8'd0) rep_cfg_we <= 1'b1;`
- `keyer_s0_host.v:272` line else: `R_REP_CFG: if (data_idx == 8'd0) rep_cfg_we <= 1'b1;`
- `keyer_s0_host.v:273` line case: `R_REP_BUF: if (data_idx == 8'd1) rep_buf_we <= 1'b1;`
- `keyer_s0_host.v:273` line if: `R_REP_BUF: if (data_idx == 8'd1) rep_buf_we <= 1'b1;`
- `keyer_s0_host.v:273` line else: `R_REP_BUF: if (data_idx == 8'd1) rep_buf_we <= 1'b1;`

### keyer_s0_pins

- `keyer_s0_pins.v:133` line else: `end else if (pin_is_uo && (uo_allowed & uo_bit) != 8'd0) begin`
- `keyer_s0_pins.v:137` line else: `OP_OEN: if ((pin_bit & ~od_mask) != 8'd0) n_uio_oe = uio_oe | pin_bit;`
- `keyer_s0_pins.v:138` line case: `OP_OEF: if ((pin_bit & ~od_mask) != 8'd0) n_uio_oe = uio_oe & ~pin_bit;`
- `keyer_s0_pins.v:138` line if: `OP_OEF: if ((pin_bit & ~od_mask) != 8'd0) n_uio_oe = uio_oe & ~pin_bit;`
- `keyer_s0_pins.v:138` line else: `OP_OEF: if ((pin_bit & ~od_mask) != 8'd0) n_uio_oe = uio_oe & ~pin_bit;`
- `keyer_s0_pins.v:139` line else: `OP_OD: if (pin_bit != 8'd0) begin`
- `keyer_s0_pins.v:144` line case: `OP_PP: if (pin_bit != 8'd0) n_od = od_mask & ~pin_bit;`
- `keyer_s0_pins.v:144` line if: `OP_PP: if (pin_bit != 8'd0) n_od = od_mask & ~pin_bit;`
- `keyer_s0_pins.v:144` line else: `OP_PP: if (pin_bit != 8'd0) n_od = od_mask & ~pin_bit;`
- `keyer_s0_pins.v:156` line case: `default: ;`

### keyer_s0_ser

- `keyer_s0_ser.v:154` line if: `if (tick) begin`
- `keyer_s0_ser.v:155` line elsif: `if (~m1 & tx_half) begin`
- `keyer_s0_ser.v:159` line elsif: `end else if (tx_state == TX_IDLE) begin`
- `keyer_s0_ser.v:161` line if: `if (tx_full) begin`
- `keyer_s0_ser.v:161` line else: `if (tx_full) begin`
- `keyer_s0_ser.v:166` line elsif: `end else if (stuff && tx_ones == 3'd6) begin`
- `keyer_s0_ser.v:170` line elsif: `end else if (tx_state == TX_DATA) begin`
- `keyer_s0_ser.v:173` line if: `if (tx_c) begin`
- `keyer_s0_ser.v:173` line else: `if (tx_c) begin`
- `keyer_s0_ser.v:177` line if: `if (tx_n == 5'd7) begin`
- `keyer_s0_ser.v:177` line else: `if (tx_n == 5'd7) begin`
- `keyer_s0_ser.v:179` line if: `if (tx_full) begin`
- `keyer_s0_ser.v:179` line else: `if (tx_full) begin`
- `keyer_s0_ser.v:188` line if: `end else if (tx_state == TX_CRC) begin`
- `keyer_s0_ser.v:188` line else: `end else if (tx_state == TX_CRC) begin`
- `keyer_s0_ser.v:192` line if: `if (tx_n == w_last) begin`
- `keyer_s0_ser.v:192` line else: `if (tx_n == w_last) begin`
- `keyer_s0_ser.v:200` line if: `if (m1) begin`
- `keyer_s0_ser.v:200` line else: `if (m1) begin`
- `keyer_s0_ser.v:202` line case: `2'd0, 2'd1: t_pv = 1'b1;                       // se0()`
- `keyer_s0_ser.v:203` line case: `2'd2: begin t_pv = 1'b1; t_pn = 1'b1; end    // line(0): J`
- `keyer_s0_ser.v:204` line case: `default: begin                                 // release`
- `keyer_s0_ser.v:210` line elsif: `if (tx_n[2:0] == 3'd0) begin                       // line(1): K`
- `keyer_s0_ser.v:212` line if: `end else if (tx_n[2:0] == 3'd6) begin              // se0()`
- `keyer_s0_ser.v:212` line else: `end else if (tx_n[2:0] == 3'd6) begin              // se0()`
- `keyer_s0_ser.v:219` line if: `if (e_do) begin`
- `keyer_s0_ser.v:219` line else: `if (e_do) begin`
- `keyer_s0_ser.v:221` line if: `if (m1) begin`
- `keyer_s0_ser.v:221` line else: `if (m1) begin`
- `keyer_s0_ser.v:230` line if: `if (c_do & stuff) t_ones = e_b ? tx_ones + 3'd1 : 3'd0;`
- `keyer_s0_ser.v:230` line else: `if (c_do & stuff) t_ones = e_b ? tx_ones + 3'd1 : 3'd0;`
- `keyer_s0_ser.v:280` line if: `end else if (m1) begin`
- `keyer_s0_ser.v:280` line else: `end else if (m1) begin`
- `keyer_s0_ser.v:282` line elsif: `if (edge_) r_cnt = t_half_p;`
- `keyer_s0_ser.v:283` line if: `else if (!cnt_z) r_cnt = rx_cnt - 16'd1;`
- `keyer_s0_ser.v:283` line else: `else if (!cnt_z) r_cnt = rx_cnt - 16'd1;`
- `keyer_s0_ser.v:286` line if: `if (se0) begin`
- `keyer_s0_ser.v:286` line else: `if (se0) begin`
- `keyer_s0_ser.v:294` line elsif: `if (edge_ & rx_w) begin`
- `keyer_s0_ser.v:296` line elsif: `end else if (!cnt_z) r_cnt = rx_cnt - 16'd1;`
- `keyer_s0_ser.v:297` line if: `else if (!rx_w) begin`
- `keyer_s0_ser.v:297` line else: `else if (!rx_w) begin`
- `keyer_s0_ser.v:304` line if: `if (do_bit) begin`
- `keyer_s0_ser.v:305` line if: `if (rx_state && stuff && rx_ones == 3'd6) begin`
- `keyer_s0_ser.v:305` line else: `if (rx_state && stuff && rx_ones == 3'd6) begin`
- `keyer_s0_ser.v:307` line if: `if (bit_d) r_serr = 1'b1;`
- `keyer_s0_ser.v:307` line else: `if (bit_d) r_serr = 1'b1;`
- `keyer_s0_ser.v:309` line if: `if (rx_state && stuff) r_ones = bit_d ? rx_ones + 3'd1 : 3'd0;`
- `keyer_s0_ser.v:309` line else: `if (rx_state && stuff) r_ones = bit_d ? rx_ones + 3'd1 : 3'd0;`
- `keyer_s0_ser.v:311` line if: `if (!rx_state) begin`
- `keyer_s0_ser.v:311` line else: `if (!rx_state) begin`
- `keyer_s0_ser.v:312` line if: `if (v == sync) begin             // frame start`
- `keyer_s0_ser.v:312` line else: `if (v == sync) begin             // frame start`
- `keyer_s0_ser.v:321` line if: `if (!(rxskip && rx_first)) begin`
- `keyer_s0_ser.v:321` line else: `if (!(rxskip && rx_first)) begin`
- `keyer_s0_ser.v:326` line if: `if (rx_n == 3'd7) begin          // byte complete`
- `keyer_s0_ser.v:326` line else: `if (rx_n == 3'd7) begin          // byte complete`
- `keyer_s0_ser.v:328` line if: `if (rx_valid) r_ovr = 1'b1;`
- `keyer_s0_ser.v:328` line else: `if (rx_valid) r_ovr = 1'b1;`
- `keyer_s0_ser.v:338` line if: `if (do_end) begin`
- `keyer_s0_ser.v:339` line if: `if (rx_state) begin`
- `keyer_s0_ser.v:339` line else: `if (rx_state) begin`
- `keyer_s0_ser.v:371` line if: `if (cfg_we) begin`
- `keyer_s0_ser.v:386` line if: `if (tx_we) begin tx_hold <= tx_val; tx_hold_c <= tx_val_c; end`
- `keyer_s0_ser.v:391` line elsif: `if (t_crc_we) crc_m <= t_crc;`
- `keyer_s0_ser.v:392` line if: `else if (r_crc_we) crc_m <= r_crc;`

## Signals with an untoggled bit

- **keyer_capture**: cap_cfg_rd[] (2); hdelta[] (6); level[] (4); pf0[] (6); pf1[] (6); q1[] (14); rep_buf_rd[] (3); rep_cfg_rd[] (2); rep_len[] (3); status[] (2); target[] (6)
- **keyer_core**: deadline[][] (16); delay[][] (16); inbox_full[] (2); level2[] (4); level[] (4); lr[][] (2); lvl232[] (20); lvl32[] (20); now[][] (12); outbox_full[] (2); period[][] (16); prescale[][] (12); rds_word[] (14); regs[][] (4); ser_rd_rx[] (10); ser_rd_st[] (10); ser_word[] (10); tid16[] (30); tm_base[] (6); tm_cpa[] (2); tm_cs_c[] (3); tm_cs_s[] (2); tm_cs_x[] (2); tm_cs_y[] (3); tm_cs_z[] (8); tm_dl[] (6); tm_now[] (2); tm_period[] (16); tm_sum[] (6)
- **keyer_front**: irq[] (2)
- **keyer_host**: cap_cfg_rd[] (2); cr_status[] (2); inbox1_count[] (2); outbox1_count[] (2); rep_buf_rd[] (3); rep_cfg_rd[] (2); uo_out[] (4)
- **keyer_pins**: level2[] (4); level[] (4); n_uo[] (4); rep_uio[] (2); rep_uo[] (4); uo_allowed[] (10); uo_d1[] (4); uo_d2[] (4); uo_out[] (4)
- **keyer_s0_capture**: apply (2); arm (2); armed_n (2); cap_active (2); cap_armed (2); cap_base[] (16); cap_buf_rd[] (32); cap_buf_we (2); cap_cfg_rd[] (32); cap_cfg_we (2); cap_done (2); cap_dt[] (24); cap_group[] (6); cap_last[] (8); cap_len[] (16); cap_mask[] (8); cap_n[] (16); cap_n_inc[] (15); cap_ovf (2); cap_tmask[] (8); cap_tpat[] (8); cap_trig (2); cap_w[] (16); cap_was_armed (2); cap_wr (2); core_ctrl_we (2); count[] (32); disarm (2); entry[] (32); fin (2); hdelta[] (24); head (2); host_ctrl_we (2); k0 (1); last (2); level[] (4); lost (2); match_now (1); match_prev (1); mem_addr[] (16); mem_re (2); mem_wdata[] (32); mem_we (2); n_rep[] (16); pf0[] (32); pf1[] (32); pf_count[] (4); pf_fly (2); pf_occ[] (4); produce (2); push (2); q0[] (32); q1[] (32); q_count[] (4); q_count_n[] (4); q_full (2); q_nempty (2); rec_now (2); rep_active (2); rep_base[] (16); rep_buf_rd[] (32); rep_buf_we (2); rep_cfg_rd[] (16); rep_cfg_we (2); rep_data[] (8); rep_done (2); rep_dt[] (24); rep_f[] (16); rep_group[] (6); rep_k[] (16); rep_k_inc[] (15); rep_keep (2); rep_len[] (16); rep_mask[] (8); rep_n[] (16); rep_rd (2); rep_under (2); rep_valid (2); s[] (8); start (2); status[] (16); stop (2); target[] (23); trig_now (2); under (2); was_n (2)
- **keyer_s0_core**: cap_active (2); cr_ctrl_we (2); deadline[][] (30); delay[][] (32); delay_dec (2); delay_load (2); dly_cur[] (16); do_start (2); do_stop (2); halted[] (2); host_pc_we[] (2); host_rst[] (4); in_full (2); in_head[] (2); inbox_full[] (4); inbox_rdata[] (8); level2[] (4); level[] (4); lvl232[] (20); lvl32[] (20); now[][] (22); out_full (2); outbox_full[] (4); period[][] (28); prescale[][] (12); rds_word[] (22); regs[][] (56); rep_active (2); rf_thr[] (16); ser_cfg_req (2); ser_cfg_we (2); ser_rd_rx[] (32); ser_rd_st[] (32); ser_rx_ack (2); ser_rx_end (2); ser_rx_req (2); ser_rx_valid (2); ser_st_ack (2); ser_st_req (2); ser_tx_full (2); ser_tx_idle (1); ser_tx_req (2); ser_tx_we (2); ser_word[] (32); tid16[] (30); tm_base[] (6); tm_cpa[] (2); tm_cs_c[] (3); tm_cs_s[] (2); tm_cs_x[] (2); tm_cs_y[] (3); tm_cs_z[] (10); tm_dl[] (6); tm_k[] (4); tm_now[] (2); tm_period[] (28); tm_sum[] (6)
- **keyer_s0_fifo**: clear (2); count[] (2); full (2); mem[][] (180)
- **keyer_s0_host**: cap_buf_rd[] (32); cap_buf_we (2); cap_cfg_rd[] (32); cap_cfg_we (2); cr_count[] (32); cr_ctrl_we (2); cr_status[] (16); fifo_clr[] (8); halted[] (2); imem_rd_q[] (8); inbox0_count[] (2); inbox1_count[] (2); irq_cond[] (6); irq_en[] (14); od_mask[] (6); outbox0_count[] (4); outbox1_count[] (2); outbox1_rdata[] (2); pc_we[] (2); rep_buf_rd[] (32); rep_buf_we (2); rep_cfg_rd[] (16); rep_cfg_we (2); rst_pulse[] (4); uo_out[] (4)
- **keyer_s0_pins**: level2[] (4); level[] (4); n_od[] (6); n_uo[] (4); od_mask[] (6); rep_d8[] (16); rep_data[] (8); rep_group[] (6); rep_mask[] (8); rep_uio[] (16); rep_uo[] (16); rep_valid (2); ser_drive (1); ser_k[] (4); ser_n (2); ser_p (2); ser_pair[] (16); ser_v8[] (16); ser_valid (2); ser_w[] (16); ser_wout (1); uo_allowed[] (10); uo_d1[] (4); uo_d2[] (4); uo_out[] (4)
- **keyer_s0_ser**: T[] (10); bit_d (2); c_do (2); cfg[] (16); cfg_we (2); cnt_z (1); crc32 (2); crc5[] (10); crc5_sh[] (10); crc_m[] (64); crc_m_sh[] (64); do_bit (2); do_end (2); drop_set (2); e_b (2); e_do (2); e_s (2); init_m[] (48); k[] (4); m1 (2); mode_on (2); owner (2); period[] (28); pin_drive (1); pin_k[] (4); pin_n (2); pin_p (2); pin_valid (2); pin_wout (1); poly_m[] (61); r_c5ok (2); r_cnt[] (32); r_cok (2); r_crc5[] (10); r_crc[] (64); r_crc_we (2); r_end (2); r_ferr (2); r_first (2); r_fs (2); r_hold[] (16); r_n[] (6); r_ones[] (6); r_ovr (2); r_psym (2); r_serr (2); r_sh[] (8); r_state (2); r_valid (2); r_w (1); rd_rx[] (32); rd_st[] (32); res_m[] (60); rx_ack (2); rx_c5ok (2); rx_cnt[] (32); rx_cok (2); rx_drop (2); rx_end (2); rx_ferr (2); rx_first (2); rx_hold[] (16); rx_n[] (6); rx_ones[] (6); rx_ovr (2); rx_psym (2); rx_run (2); rx_serr (2); rx_state (2); rx_valid (2); rxen (2); rxskip (2); st_ack (2); st_read (2); stuff (2); sync[] (11); t_2m1[] (2); t_app (2); t_bit (2); t_c (2); t_crc[] (64); t_crc_we (2); t_drive (1); t_half (2); t_half_p[] (10); t_line (2); t_m1[] (1); t_n[] (10); t_ones[] (6); t_pn (2); t_pp (2); t_pv (2); t_sh[] (16); t_state[] (4); t_take (2); tick (2); tx_app (2); tx_bit (2); tx_c (2); tx_full (2); tx_half (2); tx_hold[] (16); tx_hold_c (2); tx_idle (1); tx_line (2); tx_n[] (10); tx_ones[] (6); tx_sh[] (16); tx_state[] (4); tx_we (2); v[] (2); w_last[] (6)
- **keyer_s0_tile**: cap_active (2); cap_buf_rd[] (32); cap_buf_we (2); cap_cfg_rd[] (32); cap_cfg_we (2); core_cr_we (2); cr_access (2); cr_count[] (32); cr_mem_addr[] (16); cr_mem_re (2); cr_mem_wdata[] (32); cr_mem_we (2); cr_status[] (16); ena (1); fifo_clr[] (8); halted[] (2); host_cr_we (2); inbox_count[][] (4); inbox_full[] (4); inbox_rdata[][] (8); level2[] (4); level[] (4); od_mask[] (6); outbox_count[][] (6); outbox_full[] (4); outbox_rdata[][] (2); pc_we[] (2); rep_active (2); rep_buf_rd[] (32); rep_buf_we (2); rep_cfg_rd[] (16); rep_cfg_we (2); rep_data[] (8); rep_group[] (6); rep_mask[] (8); rep_valid (2); rst_pulse[] (4); ser_cfg_we (2); ser_pin_drive (1); ser_pin_k[] (4); ser_pin_n (2); ser_pin_p (2); ser_pin_valid (2); ser_pin_wout (1); ser_rd_rx[] (32); ser_rd_st[] (32); ser_rx_ack (2); ser_rx_end (2); ser_rx_valid (2); ser_st_ack (2); ser_tx_full (2); ser_tx_idle (1); ser_tx_we (2); tm_period[] (28); uo_fw[] (4)
- **keyer_ser**: T[] (4); crc5_sh[] (2); crc_m_sh[] (2); init_m[] (16); period[] (16); poly_m[] (33); r_cnt[] (22); rd_rx[] (10); rd_st[] (10); res_m[] (26); rx_cnt[] (22); sync[] (7); t_2m1[] (1); t_half_p[] (6); w_last[] (4)
- **keyer_tile**: cap_cfg_rd[] (2); cr_status[] (2); ena (1); inbox_count[][] (2); inbox_full[] (2); level2[] (4); level[] (4); outbox_count[][] (2); outbox_full[] (2); rep_buf_rd[] (3); rep_cfg_rd[] (2); ser_rd_rx[] (10); ser_rd_st[] (10); tm_period[] (16); uo_fw[] (4)
- **keyer_xbar**: bidir[].b (2); bidir[].multi (2); bidir[].out[] (6); out_p[] (2); outs[].multi (2); uio_out_t[] (6); uo_t[] (2)
- **tt_um_ahan17x_keyer**: ena (1); irq[] (2); uio_out_t[] (6); uo_t[] (2)
