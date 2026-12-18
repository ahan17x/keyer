/*
 * Keyer: pin unit.
 *
 * Pin space seen by firmware: 0-7 uio (bidirectional, push-pull or
 * open-drain per pin), 8-15 ui (inputs), 16-23 uo (outputs; 16 and 17 are
 * owned by the host interface and ignore firmware writes).
 *
 * Inputs go through a two-flop synchroniser. `level` is the synchronised
 * pad level (for 16-23, the driven value); `level2` is `level` two cycles
 * earlier, for edge detection.
 *
 * In open-drain mode uio_out is forced to 0 so the pad is never driven high:
 * writing 0 drives low (oe=1), writing 1 releases (oe=0).
 *
 * A second command port carries the replay engine's apply (SEMANTICS 14.7):
 * pinwrite(4 * rep_group + i, rep_data[i]) for every i with rep_mask[i]
 * set, applied after the core's command of the same cycle (so it sees the
 * pin modes that command leaves) and before the host PINMODE write.
 *
 * A third port carries the serializer's write to its pair uio[2k],
 * uio[2k+1] (SEMANTICS 15.1, 15.3), applied after the replay and before
 * the host PINMODE write (5.3), and only to pins that are push-pull in
 * od_mask' (the mask after the core's command): uio_oe <= ser_drive, and
 * with ser_wout = 1 also uio_out <= ser_p / ser_n. line(s) / se0() are
 * drive 1, wout 1; the NRZI tail's release is drive 0, wout 0 (uio_out
 * unchanged); the NRZI abort's idle() is drive 0, wout 1 (J in the output
 * registers, DECISIONS D-039). ser_sel ({N, P}) names the pins of the pair
 * written: both for modes 1 and 2, one or both for the SPI master of mode 3
 * (15.8: SCK on P, MOSI on N). It never writes an open-drain pin, so the
 * invariant uio_out & od_mask = 0 is kept.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_pins (
    input  wire        clk,
    input  wire        rst_n,
    // pads
    input  wire [7:0]  ui_in,
    input  wire [7:0]  uio_in,
    output reg  [7:0]  uio_out,
    output reg  [7:0]  uio_oe,
    output reg  [7:0]  uo_out,          // bits 1:0 are overridden by the host interface in the top
    // core command, at most one per cycle
    input  wire        cmd_valid,
    input  wire [2:0]  cmd_op,          // see localparams
    input  wire [4:0]  cmd_pin,
    input  wire [7:0]  cmd_data,        // bit 0 for single-pin ops, a byte for OUTB/OUTOE
    // replay engine: pinwrite of the masked pins of a 4-pin group
    input  wire        rep_valid,
    input  wire [2:0]  rep_group,       // pins 4g..4g+3; 2, 3 (ui) and 6, 7 (24-31) do nothing
    input  wire [3:0]  rep_mask,
    input  wire [3:0]  rep_data,
    // serializer: write of the pair uio[2k] (P), uio[2k+1] (N)
    input  wire        ser_valid,
    input  wire [1:0]  ser_sel,         // the pins written: bit 0 P, bit 1 N
    input  wire [1:0]  ser_k,
    input  wire        ser_drive,       // uio_oe value written to the pair
    input  wire        ser_wout,        // 1: uio_out <= ser_p / ser_n as well
    input  wire        ser_p,
    input  wire        ser_n,
    // host
    input  wire        host_mode_we,
    input  wire [7:0]  host_mode_val,
    output reg  [7:0]  od_mask,
    // to the core
    output wire [23:0] level,
    output wire [23:0] level2
);
    localparam OP_WRITE = 3'd0;   // pinwrite(pin, data[0])
    localparam OP_OEN   = 3'd1;
    localparam OP_OEF   = 3'd2;
    localparam OP_OD    = 3'd3;
    localparam OP_PP    = 3'd4;
    localparam OP_OUTB  = 3'd5;   // pinwrite(i, data[i]) for i in 0..7
    localparam OP_OUTOE = 3'd6;   // uio_oe = data for push-pull pins

    // ---- input synchronisers -------------------------------------------
    reg [15:0] sync1, sync2, lvl_d1, lvl_d2;
    always @(posedge clk) begin
        if (!rst_n) begin
            sync1 <= 16'd0; sync2 <= 16'd0; lvl_d1 <= 16'd0; lvl_d2 <= 16'd0;
        end else begin
            sync1  <= {ui_in, uio_in};
            sync2  <= sync1;
            lvl_d1 <= sync2;
            lvl_d2 <= lvl_d1;
        end
    end
    reg [7:0] uo_d1, uo_d2;
    always @(posedge clk) begin
        if (!rst_n) begin uo_d1 <= 8'd0; uo_d2 <= 8'd0; end
        else begin uo_d1 <= uo_out; uo_d2 <= uo_d1; end
    end
    assign level  = {uo_out, sync2};
    assign level2 = {uo_d2, lvl_d2};

    // ---- drive registers -----------------------------------------------
    wire [7:0] pin_bit  = (cmd_pin < 5'd8) ? (8'd1 << cmd_pin[2:0]) : 8'd0;
    wire       pin_is_uo = (cmd_pin >= 5'd16) && (cmd_pin < 5'd24);   // 24-31 reserved: no effect
    wire [7:0] uo_bit   = 8'd1 << cmd_pin[2:0];
    wire [7:0] uo_allowed = 8'hFC;                      // 16, 17 reserved

    // replay: the pins it writes, as uio and uo bit masks (uo[1:0] reserved)
    wire [7:0] rep_d8   = {rep_data, rep_data};
    wire [7:0] rep_uio  = !rep_valid ? 8'd0 :
                          (rep_group == 3'd0) ? {4'd0, rep_mask} :
                          (rep_group == 3'd1) ? {rep_mask, 4'd0} : 8'd0;
    wire [7:0] rep_uo   = !rep_valid ? 8'd0 :
                          (rep_group == 3'd4) ? {4'd0, rep_mask & 4'b1100} :
                          (rep_group == 3'd5) ? {rep_mask, 4'd0} : 8'd0;

    // serializer: the pair's bits, and its values repeated over the four pairs
    wire [7:0] ser_pair = !ser_valid ? 8'd0 : ({6'd0, ser_sel} << {ser_k, 1'b0});
    wire [7:0] ser_v8   = {4{ser_n, ser_p}};
    reg  [7:0] ser_w;                    // the pair's push-pull pins in od_mask'

    // next-state computed in a procedural block to keep OD rules in one place
    reg [7:0] n_uio_out, n_uio_oe, n_od, n_uo;
    integer i;
    always @(*) begin
        n_uio_out = uio_out;
        n_uio_oe  = uio_oe;
        n_od      = od_mask;
        n_uo      = uo_out;
        if (cmd_valid) begin
            case (cmd_op)
                OP_WRITE: begin
                    if (pin_bit != 8'd0) begin
                        if ((od_mask & pin_bit) != 8'd0) begin
                            n_uio_out = uio_out & ~pin_bit;
                            n_uio_oe  = cmd_data[0] ? (uio_oe & ~pin_bit) : (uio_oe | pin_bit);
                        end else begin
                            n_uio_out = cmd_data[0] ? (uio_out | pin_bit) : (uio_out & ~pin_bit);
                        end
                    end else if (pin_is_uo && (uo_allowed & uo_bit) != 8'd0) begin
                        n_uo = cmd_data[0] ? (uo_out | uo_bit) : (uo_out & ~uo_bit);
                    end
                end
                OP_OEN: if ((pin_bit & ~od_mask) != 8'd0) n_uio_oe = uio_oe | pin_bit;
                OP_OEF: if ((pin_bit & ~od_mask) != 8'd0) n_uio_oe = uio_oe & ~pin_bit;
                OP_OD: if (pin_bit != 8'd0) begin
                    n_od      = od_mask | pin_bit;
                    n_uio_oe  = uio_oe & ~pin_bit;
                    n_uio_out = uio_out & ~pin_bit;
                end
                OP_PP: if (pin_bit != 8'd0) n_od = od_mask & ~pin_bit;
                OP_OUTB: begin
                    for (i = 0; i < 8; i = i + 1) begin
                        if (od_mask[i]) begin
                            n_uio_out[i] = 1'b0;
                            n_uio_oe[i]  = ~cmd_data[i];
                        end else begin
                            n_uio_out[i] = cmd_data[i];
                        end
                    end
                end
                OP_OUTOE: n_uio_oe = (uio_oe & od_mask) | (cmd_data & ~od_mask);
                default: ;
            endcase
        end
        ser_w = ser_pair & ~n_od;
        // replay pinwrite, on the state the core's command left (5.3 rules):
        // push-pull uio_out <= v; open-drain uio_out <= 0, uio_oe <= ~v; uo <= v
        n_uio_oe  = (n_uio_oe & ~(rep_uio & n_od)) | (~rep_d8 & rep_uio & n_od);
        n_uio_out = (n_uio_out & ~rep_uio) | (rep_d8 & rep_uio & ~n_od);
        n_uo      = (n_uo & ~rep_uo) | (rep_d8 & rep_uo);
        // serializer write(p, v, e) on the push-pull pins of its pair (15.1)
        n_uio_oe  = ser_drive ? (n_uio_oe | ser_w) : (n_uio_oe & ~ser_w);
        n_uio_out = (n_uio_out & ~(ser_w & {8{ser_wout}})) | (ser_v8 & ser_w & {8{ser_wout}});
        if (host_mode_we) begin                      // host PINMODE: applied last
            n_od      = host_mode_val;
            n_uio_oe  = n_uio_oe & ~host_mode_val;
            n_uio_out = n_uio_out & ~host_mode_val;
        end
    end

    always @(posedge clk) begin
        if (!rst_n) begin
            uio_out <= 8'd0; uio_oe <= 8'd0; od_mask <= 8'd0; uo_out <= 8'd0;
        end else begin
            uio_out <= n_uio_out;
            uio_oe  <= n_uio_oe;
            od_mask <= n_od;
            uo_out  <= n_uo;
        end
    end
endmodule
