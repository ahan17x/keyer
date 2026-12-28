// Red team's own property (not the project's): a committed SET/CLR lands at
// the end of its slot, exempting only a writer that names that very pin
// (SEMANTICS 5.3), open-drain pins included, at the tile.
`include "keyer_isa.vh"
    reg g_pv = 1'b0;
    always @(posedge clk) g_pv <= 1'b1;
    always @(*) if (!g_pv) assume(!rst_n);
    wire [15:0] g_ir = dbg_ir;
    wire [4:0]  g_p  = g_ir[4:0];
    wire        g_w  = dbg_retire && g_ir[15:12] == `KEYER_MAJ_PIN && (g_ir[11:8] == `KEYER_SET || g_ir[11:8] == `KEYER_CLR);
    wire        g_rh = rep_valid && rep_group == g_p[4:2] && rep_mask[g_p[1:0]];
`ifdef RT_S0
    wire [1:0]  g_sel = 2'b11;
`else
    wire [1:0]  g_sel = ser_pin_sel;
`endif
    wire        g_so = ser_pin_valid && ser_pin_k == g_p[2:1] && g_sel[g_p[0]];   // writes uio_oe[p]
    wire        g_sd = g_so && ser_pin_wout;                                      // and uio_out[p]
    wire        g_hh = pinmode_we && pinmode_val[g_p[2:0]];
    reg c_uo, c_pp, c_oe, c_od, g_v, g_oe; reg [2:0] g_b;
    always @(posedge clk) begin
        c_uo <= rst_n && g_w && g_p >= 5'd18 && g_p <= 5'd23 && !g_rh;
        c_pp <= rst_n && g_w && g_p <= 5'd7 && !od_mask[g_p[2:0]] && !g_rh && !g_sd && !g_hh;
        c_oe <= rst_n && g_w && g_p <= 5'd7 && !od_mask[g_p[2:0]] && !g_so && !g_hh;
        c_od <= rst_n && g_w && g_p <= 5'd7 &&  od_mask[g_p[2:0]] && !g_rh && !g_hh;
        g_v <= g_ir[11:8] == `KEYER_SET; g_b <= g_p[2:0]; g_oe <= uio_oe[g_p[2:0]];
    end
    always @(posedge clk) if (g_pv && $past(rst_n) && rst_n) begin
        if (c_uo) assert(uo_fw[g_b] == g_v);
        if (c_pp) assert(uio_out[g_b] == g_v);
        if (c_oe) assert(uio_oe[g_b] == g_oe);
        if (c_od) assert(uio_oe[g_b] == !g_v && !uio_out[g_b]);
    end
