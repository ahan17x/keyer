// fifo_exact.sv's view of the FIFO's bytes: byte i of the memory at [8i+7:8i].
    wire [127:0] v_mem;
    genvar vg;
    generate for (vg = 0; vg < 16; vg = vg + 1) begin : v_m
        assign v_mem[8*vg +: 8] = mem[vg];
    end endgenerate
