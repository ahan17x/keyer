# Fuzz farm mutation sensitivity

- shard None: 10 run seeds from 1000000 (2,172,017 cycles compared on the unmutated design), budget 2,000,000 cycles / 300.0 s per mutant; expectations 77.5 s wall; unmutated design diverged on 0 seeds; src 926914b9ed
- shard None: 10 run seeds from 1000000 (2,172,017 cycles compared on the unmutated design), budget 2,000,000 cycles / 300.0 s per mutant; expectations 0.3 s wall; unmutated design diverged on 0 seeds; src 926914b9ed

**6 mutants**: caught 3, missed 3. Caught 3 of 6 decided (50.0 %).

Weighted by stratum (file, operator) size, the estimate for all eligible mutants: 33.4 % caught.

Compared cycles to the first divergence (caught): median 847,440, 90th percentile 995,428, max 995,428, min 293,622.

| caught within | mutants |
|---|---|
| 10,000 cycles | 0 |
| 100,000 cycles | 0 |
| 1,000,000 cycles | 3 |
| 10,000,000 cycles | 3 |
| 100,000,000 cycles | 3 |

| File | caught | missed | other | caught / decided | median cycles |
|---|---|---|---|---|---|
| keyer_core.v | 1 | 0 | 0 | 100 % | 847,440 |
| keyer_fifo.v | 1 | 0 | 0 | 100 % | 293,622 |
| keyer_isa.vh | 0 | 1 | 0 | 0 % | - |
| keyer_ser.v | 1 | 2 | 0 | 33 % | 995,428 |

| Operator | caught | missed | other | caught / decided | median cycles |
|---|---|---|---|---|---|
| cond | 1 | 0 | 0 | 100 % | 847,440 |
| const | 2 | 2 | 0 | 50 % | 293,622 |
| stuck | 0 | 1 | 0 | 0 % | - |

## Missed

- `isa-daa7e8ac` keyer_isa.vh:81 (const, 4'd10 -> 4'd11, 2,172,017 cycles): ``define KEYER_INW     4'd11  // major E: rd = level[15:0]`
- `ser-e45a0202` keyer_ser.v:488 (stuck, d_m -> 1'b1, 2,172,017 cycles): `rx_lr <= 1'b1;                            // every cycle, 11 + k from cfg(c) (15.9 a)`
- `ser-22ee0534` keyer_ser.v:500 (const, 1'b0 -> 1'b1, 2,172,017 cycles): `rx_drop <= 1'b1; rx_pend <= 1'b0; rx_pipe <= 2'd0;`

## Caught

| id | file:line | op | cycles | run seed | cycle in run | secs |
|---|---|---|---|---|---|---|
| `fifo-7f947882` | keyer_fifo.v:41 | const | 293,622 | 1000002 | 39927 | 5.2 |
| `core-db7e5311` | keyer_core.v:492 | cond | 847,440 | 1000004 | 83303 | 8.6 |
| `ser-06d2d4df` | keyer_ser.v:161 | const | 995,428 | 1000005 | 87007 | 9.0 |
