| Pair | State | Host write | Firmware or engine action | Tile | Offsets | Runs | Compared cycles | Not compared (undefined) | Divergences | Model outcomes (offsets where it changes, sampled -8..+8 and ±32) |
|---|---|---|---|---|---|---|---|---|---|---|
| pc_start | PC[1] | PC1 | START by thread 0 (H3) | 0 (512 words) | -32..+32 | 65 | 910,260 | 0 | 0 | 4 (+0, +1, +4) |
| pc_start | PC[1] | PC1 | START by thread 0 (H3) | 1 (keyer-s0) | -32..+32 | 65 | 973,700 | 0 | 0 | 4 (+0, +1, +4) |
| pc_halt | PC[0] | PC0 | HALT of thread 0 | 0 (512 words) | -32..+32 | 65 | 1,052,220 | 0 | 0 | 4 (-7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8) |
| pc_halt | PC[0] | PC0 | HALT of thread 0 | 1 (keyer-s0) | -32..+32 | 65 | 1,115,660 | 0 | 0 | 4 (-7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8) |
| pc_stop | PC[0] | PC0 | STOP of thread 0 by thread 1 | 0 (512 words) | -32..+32 | 65 | 1,326,715 | 0 | 0 | 4 (-7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8) |
| pc_stop | PC[0] | PC0 | STOP of thread 0 by thread 1 | 1 (keyer-s0) | -32..+32 | 65 | 1,390,155 | 0 | 0 | 4 (-7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8) |
| run_halt | running[0] | CTRL run | HALT | 0 (512 words) | -32..+32 | 65 | 243,620 | 0 | 0 | 7 (+0, +2, +4, +6, +8, +32) |
| run_halt | running[0] | CTRL run | HALT | 1 (keyer-s0) | -32..+32 | 65 | 307,060 | 0 | 0 | 7 (+0, +2, +4, +6, +8, +32) |
| stop_start | running[1] | CTRL stop | START | 0 (512 words) | -32..+32 | 65 | 1,300,260 | 0 | 0 | 12 (-2, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| stop_start | running[1] | CTRL stop | START | 1 (keyer-s0) | -32..+32 | 65 | 1,363,700 | 0 | 0 | 12 (-2, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| softreset_start | thread 1 | CTRL soft reset 1 | START of thread 1 | 0 (512 words) | -32..+32 | 65 | 1,300,260 | 0 | 0 | 19 (-8, -7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| softreset_start | thread 1 | CTRL soft reset 1 | START of thread 1 | 1 (keyer-s0) | -32..+32 | 65 | 1,363,700 | 0 | 0 | 19 (-8, -7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| stop_delay_end | DELAY[0] | CTRL stop | DELAY expiring | 0 (512 words) | -32..+32 | 65 | 251,160 | 0 | 0 | 7 (-7, -6, -5, -4, -3, -2, -1, +0, +2, +3, +4, +5, +6, +7, +8) |
| stop_delay_end | DELAY[0] | CTRL stop | DELAY expiring | 1 (keyer-s0) | -32..+32 | 65 | 314,600 | 0 | 0 | 6 (-7, -6, -5, -4, -3, -2, -1, +0, +2) |
| inbox_popnb | inbox 0 | INBOX0 push | POPNB (empty) | 0 (512 words) | -32..+32 | 65 | 269,620 | 0 | 0 | 2 (+0) |
| inbox_popnb | inbox 0 | INBOX0 push | POPNB (empty) | 1 (keyer-s0) | -32..+32 | 65 | 333,060 | 0 | 0 | 2 (+0) |
| inbox_bfe | inbox 0 | INBOX0 push | BFE | 0 (512 words) | -32..+32 | 65 | 243,620 | 0 | 0 | 2 (+0) |
| inbox_bfe | inbox 0 | INBOX0 push | BFE | 1 (keyer-s0) | -32..+32 | 65 | 307,060 | 0 | 0 | 2 (+0) |
| inbox_full_popnb | inbox 0 | INBOX0 push (full) | POPNB | 0 (512 words) | -32..+32 | 65 | 329,940 | 0 | 0 | 2 (+1) |
| inbox_full_popnb | inbox 0 | INBOX0 push (full) | POPNB | 1 (keyer-s0) | -32..+32 | 65 | 393,380 | 0 | 0 | 2 (+1) |
| outbox_pop_pushnb | outbox 0 | OUTBOX0 read (pop, full) | PUSHNB | 0 (512 words) | -32..+32 | 65 | 289,640 | 0 | 0 | 2 (+0) |
| outbox_pop_pushnb | outbox 0 | OUTBOX0 read (pop, full) | PUSHNB | 1 (keyer-s0) | -32..+32 | 65 | 353,080 | 0 | 0 | 2 (+0) |
| fifoclr_popnb | inbox 0 | FIFOCLR inbox 0 | POPNB | 0 (512 words) | -32..+32 | 65 | 283,140 | 0 | 0 | 2 (+0) |
| fifoclr_popnb | inbox 0 | FIFOCLR inbox 0 | POPNB | 1 (keyer-s0) | -32..+32 | 65 | 346,580 | 0 | 0 | 2 (+0) |
| fifoclr_pushnb | outbox 0 | FIFOCLR outbox 0 | PUSHNB | 0 (512 words) | -32..+32 | 65 | 269,750 | 0 | 0 | 2 (+0) |
| fifoclr_pushnb | outbox 0 | FIFOCLR outbox 0 | PUSHNB | 1 (keyer-s0) | -32..+32 | 65 | 333,190 | 0 | 0 | 2 (+0) |
| pinmode_set | uio 0 | PINMODE | SET/CLR on a driven pin | 0 (512 words) | -32..+32 | 65 | 269,750 | 0 | 0 | 19 (-8, -7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| pinmode_set | uio 0 | PINMODE | SET/CLR on a driven pin | 1 (keyer-s0) | -32..+32 | 65 | 333,190 | 0 | 0 | 19 (-8, -7, -6, -5, -4, -3, -2, -1, +0, +1, +2, +3, +4, +5, +6, +7, +8, +32) |
| pinmode_outoe | uio 4-7 | PINMODE | OUTOE, OUTB | 0 (512 words) | -32..+32 | 65 | 269,880 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| pinmode_outoe | uio 4-7 | PINMODE | OUTOE, OUTB | 1 (keyer-s0) | -32..+32 | 65 | 333,320 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| pinmode_pp | od_mask[3] | PINMODE | PP, OEN, SET | 0 (512 words) | -32..+32 | 65 | 261,300 | 0 | 0 | 9 (+0, +3, +4, +5, +6, +7, +8, +32) |
| pinmode_pp | od_mask[3] | PINMODE | PP, OEN, SET | 1 (keyer-s0) | -32..+32 | 65 | 324,740 | 0 | 0 | 9 (+0, +3, +4, +5, +6, +7, +8, +32) |
| irqen_push | IRQ | IRQEN | PUSH (outbox non-empty) | 0 (512 words) | -32..+32 | 65 | 262,535 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| irqen_push | IRQ | IRQEN | PUSH (outbox non-empty) | 1 (keyer-s0) | -32..+32 | 65 | 325,975 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| irqen_halt | IRQ | IRQEN | HALT (halted) | 0 (512 words) | -32..+32 | 65 | 236,405 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| irqen_halt | IRQ | IRQEN | HALT (halted) | 1 (keyer-s0) | -32..+32 | 65 | 299,845 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| arm_disarm | cap_armed | CR_CTRL ARM | CAPC DISARM | 0 (512 words) | -32..+32 | 65 | 333,190 | 0 | 0 | 2 (+0) |
| arm_disarm | cap_armed | CR_CTRL ARM | CAPC DISARM | 1 (keyer-s0) | -32..+32 | 65 | 396,630 | 0 | 0 | 2 (+0) |
| repstart_repstop | rep_active | CR_CTRL START replay | CAPC STOP replay | 0 (512 words) | -32..+32 | 65 | 375,830 | 0 | 0 | 14 (-8, -6, -4, -2, +0, +2, +3, +4, +5, +6, +7, +8, +32) |
| repstart_repstop | rep_active | CR_CTRL START replay | CAPC STOP replay | 1 (keyer-s0) | -32..+32 | 65 | 375,830 | 0 | 0 | 4 (-8, -6, -2, +0) |
| arm_trigger | cap_trig | CR_CTRL ARM | pin change that triggers | 0 (512 words) | -32..+32 | 65 | 358,280 | 0 | 0 | 3 (+3, +7) |
| arm_trigger | cap_trig | CR_CTRL ARM | pin change that triggers | 1 (keyer-s0) | -32..+32 | 65 | 421,720 | 0 | 0 | 3 (+3, +7) |
| capbuf_capture_end | cap_base, cap_len | CAP_BUF | the capture's last entry | 0 (512 words) | -32..+32 | 65 | 260,216 | 106,514 | 0 | 1 (none) |
| capbuf_capture_end | cap_base, cap_len | CAP_BUF | the capture's last entry | 1 (keyer-s0) | -32..+32 | 65 | 430,170 | 0 | 0 | 1 (none) |
| run_engine_fetch | running[0], fetch | CTRL run | capture write (fetch used) | 0 (512 words) | -32..+32 | 65 | 1,432,405 | 0 | 0 | 12 (-8, -7, -5, -3, -1, +1, +3, +4, +6, +8, +32) |
| run_engine_fetch | running[0], fetch | CTRL run | capture write (fetch used) | 1 (keyer-s0) | -32..+32 | 65 | 1,495,845 | 0 | 0 | 12 (-8, -7, -5, -3, -1, +1, +3, +4, +6, +8, +32) |
| imem_write_halt | IMEM | IMEM_DATA pair | HALT (both stopped) | 0 (512 words) | -32..+32 | 65 | 305,500 | 0 | 0 | 2 (+2) |
| imem_write_halt | IMEM | IMEM_DATA pair | HALT (both stopped) | 1 (keyer-s0) | -32..+32 | 65 | 368,940 | 0 | 0 | 2 (+2) |
| pinmode_ser | serializer pins 0, 1 | PINMODE | SERI frame in flight | 0 (512 words) | -32..+32 | 65 | 295,100 | 0 | 0 | 5 (+6, +7, +8, +32) |
| pinmode_ser | serializer pins 0, 1 | PINMODE | SERI frame in flight | 1 (keyer-s0) | -32..+32 | 65 | 358,540 | 0 | 0 | 5 (+6, +7, +8, +32) |
| stop_ser | serializer | CTRL stop + soft reset 0 | SERI frame in flight | 0 (512 words) | -32..+32 | 65 | 285,740 | 0 | 0 | 7 (-2, +0, +4, +5, +8, +32) |
| stop_ser | serializer | CTRL stop + soft reset 0 | SERI frame in flight | 1 (keyer-s0) | -32..+32 | 65 | 349,180 | 0 | 0 | 7 (-2, +0, +4, +5, +8, +32) |
| own_pin | uo pin 18 | OWN | CLR 18 in the old owner | 0 (512 words) | -32..+32 | 65 | 362,050 | 0 | 0 | 10 (+1, +2, +3, +4, +5, +6, +7, +8, +32) |
| pass_pin | uo pin 18 | PASS | CLR/SET 18 | 0 (512 words) | -32..+32 | 65 | 285,090 | 0 | 0 | 17 (-8, -7, -6, -5, -4, -3, -2, -1, +0, +3, +4, +5, +6, +7, +8, +32) |
| loop_sample | tile input pin 11 | LOOP | RDC 11 | 0 (512 words) | -32..+32 | 65 | 277,030 | 0 | 0 | 3 (-2, +4) |
| coresel_cs | cs_k of tile 1 | CORESEL | RDC 10 in tile 1 | 0 (512 words) | -32..+32 | 65 | 286,260 | 0 | 0 | 7 (-8, -6, -5, -1, +2, +3) |
| **total** | | | | 56 pair-tiles | | 3640 | 28,935,616 | | 0 | 54 of 56 change |
