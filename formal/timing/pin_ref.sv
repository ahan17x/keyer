// The drive registers' next state, from SEMANTICS 5.3 alone, one pin at a
// time: the writers of a cycle in order (the core's pin command, the replay,
// the serializer, the host's PINMODE write), each on the result of the one
// before. Used by pins_X (against the pin unit's ports) and tile_W (against
// the tile's wires and the instruction). Combinational; no state of its own.
//   c_op  0 pinwrite(c_pin, c_data[0])  1 OEN  2 OEF  3 OD  4 PP
//         5 OUTB c_data                 6 OUTOE c_data      7 nothing
`default_nettype none
module timing_pin_ref (
    input wire [7:0] out, input wire [7:0] oe, input wire [7:0] od, input wire [7:0] uo,
    input wire c_v, input wire [2:0] c_op, input wire [4:0] c_pin, input wire [7:0] c_data,
    input wire r_v, input wire [2:0] r_g, input wire [3:0] r_m, input wire [3:0] r_d,
    input wire s_v, input wire [1:0] s_sel, input wire [1:0] s_k, input wire s_e, input wire s_w,
    input wire s_p, input wire s_n,
    input wire h_v, input wire [7:0] h_m,
    output reg [7:0] n_out, output reg [7:0] n_oe, output reg [7:0] n_od, output reg [7:0] n_uo
);
    integer p;
    reg o, e, m;
    always @(*) begin
        for (p = 0; p < 8; p = p + 1) begin
            o = out[p]; e = oe[p]; m = od[p];
            if (c_v) begin
                if (c_op == 3'd0 && c_pin == p) begin
                    if (m) begin o = 1'b0; e = !c_data[0]; end else o = c_data[0];
                end
                if (c_op == 3'd1 && c_pin == p && !m) e = 1'b1;
                if (c_op == 3'd2 && c_pin == p && !m) e = 1'b0;
                if (c_op == 3'd3 && c_pin == p) begin m = 1'b1; e = 1'b0; o = 1'b0; end
                if (c_op == 3'd4 && c_pin == p) m = 1'b0;
                if (c_op == 3'd5) begin
                    if (m) begin o = 1'b0; e = !c_data[p]; end else o = c_data[p];
                end
                if (c_op == 3'd6 && !m) e = c_data[p];
            end
            if (r_v && r_g == p / 4 && r_m[p % 4]) begin                    // 14.7
                if (m) begin o = 1'b0; e = !r_d[p % 4]; end else o = r_d[p % 4];
            end
            if (s_v && s_k == p / 2 && s_sel[p % 2] && !m) begin            // 15.1, 15.3
                e = s_e;
                if (s_w) o = (p % 2) ? s_n : s_p;
            end
            if (h_v) begin m = h_m[p]; if (m) begin e = 1'b0; o = 1'b0; end end
            n_out[p] = o; n_oe[p] = e; n_od[p] = m;
        end
        n_uo = uo;
        for (p = 2; p < 8; p = p + 1) begin                                  // pins 18 to 23
            if (c_v && c_op == 3'd0 && c_pin == 16 + p) n_uo[p] = c_data[0];
            if (r_v && r_g == 4 + p / 4 && r_m[p % 4]) n_uo[p] = r_d[p % 4];
        end
    end
endmodule
