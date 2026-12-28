# Coverage: the hybrid, fuzz farm alone

From: cov-fuzz

| Module | Line | Branch | Toggle (bit transitions) |
|---|---|---|---|
| keyer_capture | 77/77 (100.0%) | - | 1128/1134 (99.5%) |
| keyer_core | 199/203 (98.0%) | - | 2906/3022 (96.2%) |
| keyer_fifo | 10/10 (100.0%) | - | 336/336 (100.0%) |
| keyer_front | 70/70 (100.0%) | - | 960/960 (100.0%) |
| keyer_host | 123/128 (96.1%) | - | 962/968 (99.4%) |
| keyer_imem | - | - | 86/86 (100.0%) |
| keyer_pins | 37/38 (97.4%) | - | 646/660 (97.9%) |
| keyer_s0_capture | 63/63 (100.0%) | - | 1058/1064 (99.4%) |
| keyer_s0_core | 200/203 (98.5%) | - | 2872/2988 (96.1%) |
| keyer_s0_fifo | 10/10 (100.0%) | - | 336/336 (100.0%) |
| keyer_s0_host | 119/121 (98.3%) | - | 968/974 (99.4%) |
| keyer_s0_imem | - | - | 84/84 (100.0%) |
| keyer_s0_pins | 37/38 (97.4%) | - | 642/656 (97.9%) |
| keyer_s0_ser | 78/78 (100.0%) | - | 1173/1286 (91.2%) |
| keyer_s0_tile | 3/3 (100.0%) | - | 1219/1246 (97.8%) |
| keyer_ser | 94/94 (100.0%) | - | 1267/1380 (91.8%) |
| keyer_tile | 3/3 (100.0%) | - | 1265/1292 (97.9%) |
| keyer_xbar | 3/3 (100.0%) | - | 1494/1494 (100.0%) |
| tt_um_ahan17x_keyer | - | - | 679/680 (99.9%) |
| **all** | 1126/1142 (98.6%) | - | 20081/20646 (97.3%) |

## Uncovered lines and branches

### keyer_core

- `keyer_core.v:410` line case: `default: ;`
- `keyer_core.v:482` line case: `default: ;`
- `keyer_core.v:493` line if: `if (imm8 == 8'd0) done = 1'b1;`
- `keyer_core.v:512` line case: `default: ;`

### keyer_host

- `keyer_host.v:279` line else: `R_PC1: if (data_idx[7:1] == 7'd0) begin pc_we[1] <= 1'b1; pc_hi <= data_idx[0]; end`
- `keyer_host.v:289` line else: `R_FIFOCLR: if (data_idx == 8'd0) fifo_clr <= rx_byte[3:0];`
- `keyer_host.v:290` line else: `R_CR_CTRL: if (data_idx == 8'd0) cr_ctrl_we <= 1'b1;`
- `keyer_host.v:292` line else: `R_CAP_BUF: if (data_idx < 8'd3) begin cap_buf_we <= 1'b1; buf_idx <= data_idx[1:0]; end`
- `keyer_host.v:294` line else: `R_REP_BUF: if (data_idx < 8'd3) begin rep_buf_we <= 1'b1; buf_idx <= data_idx[1:0]; end`

### keyer_pins

- `keyer_pins.v:159` line case: `default: ;`

### keyer_s0_core

- `keyer_s0_core.v:406` line case: `default: ;`
- `keyer_s0_core.v:478` line case: `default: ;`
- `keyer_s0_core.v:508` line case: `default: ;`

### keyer_s0_host

- `keyer_s0_host.v:268` line else: `R_FIFOCLR: if (data_idx == 8'd0) fifo_clr <= rx_byte[3:0];`
- `keyer_s0_host.v:272` line else: `R_REP_CFG: if (data_idx == 8'd0) rep_cfg_we <= 1'b1;`

### keyer_s0_pins

- `keyer_s0_pins.v:156` line case: `default: ;`

## Signals with an untoggled bit

- **keyer_capture**: cap_cfg_rd[] (2); rep_cfg_rd[] (2); status[] (2)
- **keyer_core**: lvl232[] (16); lvl32[] (16); rds_word[] (14); ser_rd_rx[] (10); ser_rd_st[] (10); ser_word[] (10); tid16[] (30); tm_cpa[] (2); tm_cs_z[] (8)
- **keyer_host**: cap_cfg_rd[] (2); cr_status[] (2); rep_cfg_rd[] (2)
- **keyer_pins**: rep_uo[] (4); uo_allowed[] (10)
- **keyer_s0_capture**: cap_cfg_rd[] (2); rep_cfg_rd[] (2); status[] (2)
- **keyer_s0_core**: lvl232[] (16); lvl32[] (16); rds_word[] (14); ser_rd_rx[] (10); ser_rd_st[] (10); ser_word[] (10); tid16[] (30); tm_cpa[] (2); tm_cs_z[] (8)
- **keyer_s0_host**: cap_cfg_rd[] (2); cr_status[] (2); rep_cfg_rd[] (2)
- **keyer_s0_pins**: rep_uo[] (4); uo_allowed[] (10)
- **keyer_s0_ser**: crc5_sh[] (2); crc_m_sh[] (2); init_m[] (16); poly_m[] (33); rd_rx[] (10); rd_st[] (10); res_m[] (26); sync[] (7); t_2m1[] (1); t_half_p[] (2); w_last[] (4)
- **keyer_s0_tile**: cap_cfg_rd[] (2); cr_status[] (2); ena (1); rep_cfg_rd[] (2); ser_rd_rx[] (10); ser_rd_st[] (10)
- **keyer_ser**: crc5_sh[] (2); crc_m_sh[] (2); init_m[] (16); poly_m[] (33); rd_rx[] (10); rd_st[] (10); res_m[] (26); sync[] (7); t_2m1[] (1); t_half_p[] (2); w_last[] (4)
- **keyer_tile**: cap_cfg_rd[] (2); cr_status[] (2); ena (1); rep_cfg_rd[] (2); ser_rd_rx[] (10); ser_rd_st[] (10)
- **tt_um_ahan17x_keyer**: ena (1)
