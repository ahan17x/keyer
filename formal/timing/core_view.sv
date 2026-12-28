// Read-only view of the core's architectural registers for the tile tasks
// tile_P, tile_U and tile_R (formal/timing/run.py). Included before the final
// endmodule of a copy of the frozen core; it adds wires and nothing else, so
// a property at the tile can start from the registers SEMANTICS 13 names
// and not from what the core sends out. Thread t is at bits t of each vector.
    wire [16*8*NT-1:0] v_regs;
    wire [2*$bits(pc_cur)-1:0] v_pc = {pc[1], pc[0]};
    wire [2*$bits(pc_cur)-1:0] v_lr = {lr[1], lr[0]};
    wire [1:0]  v_z = {fz[1], fz[0]};
    wire [1:0]  v_c = {fc[1], fc[0]};
    wire [31:0] v_now = {now[1], now[0]};
    wire [31:0] v_dl = {deadline[1], deadline[0]};
    wire [31:0] v_period = {period[1], period[0]};
    wire [31:0] v_presc = {prescale[1], prescale[0]};
    genvar vi;
    generate for (vi = 0; vi < 8*NT; vi = vi + 1) begin : v_g
        assign v_regs[16*vi +: 16] = regs[vi];
    end endgenerate
