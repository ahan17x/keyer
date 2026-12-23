# Fuzz farm mutation sensitivity

- shard 0/3: 198 run seeds from 1000000 (47,200,910 cycles compared on the unmutated design), budget 50,000,000 cycles / 600.0 s per mutant; expectations 1442.5 s wall; unmutated design diverged on 0 seeds; src 11695feda6
- shard 1/3: 198 run seeds from 1000000 (47,200,910 cycles compared on the unmutated design), budget 50,000,000 cycles / 600.0 s per mutant; expectations 901.2 s wall; unmutated design diverged on 0 seeds; src 11695feda6
- shard 2/3: 198 run seeds from 1000000 (47,200,910 cycles compared on the unmutated design), budget 50,000,000 cycles / 600.0 s per mutant; expectations 715.0 s wall; unmutated design diverged on 0 seeds; src 11695feda6

**10 mutants**: missed 10. Caught 0 of 10 decided (0.0 %).

Weighted by stratum (file, operator) size, the estimate for all eligible mutants: 0.0 % caught.

| File | caught | missed | other | caught / decided | median cycles |
|---|---|---|---|---|---|
| keyer_host.v | 0 | 10 | 0 | 0 % | - |

| Operator | caught | missed | other | caught / decided | median cycles |
|---|---|---|---|---|---|
| const | 0 | 10 | 0 | 0 % | - |

## Missed

- `host-22b5c8d5` keyer_host.v:252 (const, 1'b0 -> 1'b1, 47,200,910 cycles): `run_we <= 1'b1; run_val <= 2'b00; rst_pulse <= 2'b00; pc_we <= 2'b00; pc_hi <= 1'b0;`
- `host-10f29c80` keyer_host.v:252 (const, 2'b00 -> 2'b01, 47,200,910 cycles): `run_we <= 1'b0; run_val <= 2'b01; rst_pulse <= 2'b00; pc_we <= 2'b00; pc_hi <= 1'b0;`
- `host-a5bc710a` keyer_host.v:252 (const, 2'b00 -> 2'b01, 47,200,910 cycles): `run_we <= 1'b0; run_val <= 2'b00; rst_pulse <= 2'b01; pc_we <= 2'b00; pc_hi <= 1'b0;`
- `host-071ac845` keyer_host.v:252 (const, 2'b00 -> 2'b01, 47,200,910 cycles): `run_we <= 1'b0; run_val <= 2'b00; rst_pulse <= 2'b00; pc_we <= 2'b01; pc_hi <= 1'b0;`
- `host-63c4ca61` keyer_host.v:252 (const, 1'b0 -> 1'b1, 47,200,910 cycles): `run_we <= 1'b0; run_val <= 2'b00; rst_pulse <= 2'b00; pc_we <= 2'b00; pc_hi <= 1'b1;`
- `host-d81089a2` keyer_host.v:254 (const, 1'b0 -> 1'b1, 47,200,910 cycles): `imem_we <= 1'b0; imem_re <= 1'b1; imem_addr_q <= 9'd0; imem_lo <= 8'd0;`
- `host-43363609` keyer_host.v:254 (const, 8'd0 -> 8'd1, 47,200,910 cycles): `imem_we <= 1'b0; imem_re <= 1'b0; imem_addr_q <= 9'd0; imem_lo <= 8'd1;`
- `host-e9389d44` keyer_host.v:257 (const, 1'b0 -> 1'b1, 47,200,910 cycles): `rep_cfg_we <= 1'b1; rep_buf_we <= 1'b0; buf_idx <= 2'd0;`
- `host-21b26bcf` keyer_host.v:257 (const, 1'b0 -> 1'b1, 47,200,910 cycles): `rep_cfg_we <= 1'b0; rep_buf_we <= 1'b1; buf_idx <= 2'd0;`
- `host-d5b69466` keyer_host.v:257 (const, 2'd0 -> 2'd1, 47,200,910 cycles): `rep_cfg_we <= 1'b0; rep_buf_we <= 1'b0; buf_idx <= 2'd1;`

## Caught

| id | file:line | op | cycles | run seed | cycle in run | secs |
|---|---|---|---|---|---|---|
