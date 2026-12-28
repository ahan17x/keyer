// Task core_V / s0core_V (QA's P1b, 2026-12-28): what every instruction
// leaves in the registers, the flags and the timers, from SEMANTICS 3, 4, 6,
// 8, 11, 12 and 15.2: which register, its value, and that nothing else
// changes. The core is the frozen module, every input free in every cycle.
// x_* is what each register must hold in this cycle, computed in the cycle
// before from the registers, the word and the inputs; it is compared with
// the register itself in every cycle after the first.
//   V1  the sixteen registers       V3  NOW, period, prescale, DEADLINE (6)
//   V2  Z and C of both threads     V4  the period and tick outputs (15.1)
`default_nettype none
`include "keyer_isa.vh"
module timing_values (input wire clk, input wire rst_in);
    // reset is low in the first cycle, and whenever it likes after that
    reg r_pv = 1'b0;
    always @(posedge clk) r_pv <= 1'b1;
    wire rst_n = rst_in && r_pv;
`ifdef Q_S0
    localparam VW = 8;
`else
    localparam VW = 9;
    wire host_pc_hi = $anyseq;
`endif
    wire [15:0] ir = $anyseq;
    wire        fetch_ok = $anyseq;
    wire [23:0] level = $anyseq, level2 = $anyseq;
    wire [15:0] inbox_rdata = $anyseq;
    wire [1:0]  inbox_empty = $anyseq, inbox_full = $anyseq, outbox_full = $anyseq, outbox_empty = $anyseq;
    wire        host_run_we = $anyseq;
    wire [1:0]  host_run_val = $anyseq, host_rst = $anyseq, host_pc_we = $anyseq;
    wire [7:0]  host_pc_val = $anyseq;
    wire        cap_active = $anyseq, rep_active = $anyseq;
    wire        ser_tx_full = $anyseq, ser_tx_idle = $anyseq, ser_rx_valid = $anyseq, ser_rx_end = $anyseq;
    wire [15:0] ser_rd_st = $anyseq, ser_rd_rx = $anyseq;
    keyer_core u_core (
        .clk(clk), .rst_n(rst_n), .fetch_addr(), .imem_rdata(ir), .fetch_ok(fetch_ok), .level(level), .level2(level2),
        .pin_valid(), .pin_op(), .pin_pin(), .pin_data(), .inbox_rdata(inbox_rdata), .inbox_empty(inbox_empty),
        .inbox_full(inbox_full), .inbox_pop(), .outbox_wdata(), .outbox_push(), .outbox_full(outbox_full),
        .outbox_empty(outbox_empty), .host_run_we(host_run_we), .host_run_val(host_run_val), .host_rst(host_rst),
`ifndef Q_S0
        .host_pc_hi(host_pc_hi),
`endif
        .host_pc_we(host_pc_we), .host_pc_val(host_pc_val), .running(), .halted(), .blocked(), .pc0_out(), .pc1_out(),
        .cr_ctrl_we(), .cr_ctrl_val(), .cap_active(cap_active), .rep_active(rep_active), .ser_cfg_we(), .ser_tx_we(),
        .ser_tx_c(), .ser_wdata(), .ser_rx_ack(), .ser_st_ack(), .ser_tx_full(ser_tx_full), .ser_tx_idle(ser_tx_idle),
        .ser_rx_valid(ser_rx_valid), .ser_rx_end(ser_rx_end), .ser_rd_st(ser_rd_st), .ser_rd_rx(ser_rd_rx),
        .tm_tick(), .tm_period(), .dbg_retire(), .dbg_tid(), .dbg_pc(), .dbg_ir());

    reg  [15:0] v_cyc;                                // CYC (1): cycles since the reset
    always @(posedge clk) v_cyc <= rst_n ? v_cyc + 16'd1 : 16'd0;
    wire        tid  = v_cyc[0];
    wire        exec = fetch_ok && u_core.running[tid];                                   // 2.1
    wire [127:0] v_rf = tid ? u_core.v_regs[255:128] : u_core.v_regs[127:0];
    wire [VW-1:0] v_lrt = tid ? u_core.v_lr[2*VW-1:VW] : u_core.v_lr[VW-1:0];
    wire [15:0] q_now = tid ? u_core.v_now[31:16] : u_core.v_now[15:0];
    wire [15:0] q_dl  = tid ? u_core.v_dl[31:16] : u_core.v_dl[15:0];
    wire [15:0] q_d0  = q_now - q_dl;
    wire [15:0] q_tgt = q_dl + {8'd0, ir[7:0]};
    wire [15:0] q_dk  = q_now - q_tgt;
    wire        q_reach0 = !q_d0[15];                 // reached(NOW, DEADLINE)
    wire        q_reachk = !q_dk[15];                 // reached(NOW, DEADLINE + k)
    wire [3:0] q_maj   = ir[15:12];
    wire       q_misc  = (q_maj == `KEYER_MAJ_MISC);
    wire       q_xfer  = (q_maj == `KEYER_MAJ_XFER);
    wire       q_pinm  = (q_maj == `KEYER_MAJ_PIN);
    wire       q_waitd = q_misc && (ir[11:8] == `KEYER_WAITD);
    wire       q_delay = q_misc && (ir[11:8] == `KEYER_DELAY);
    wire       q_seri  = q_misc && (ir[11:8] == `KEYER_SERI || ir[11:8] == `KEYER_SERIC);
    wire       q_halt  = q_misc && (ir[11:8] == `KEYER_HALT);
    wire       q_stop  = q_misc && (ir[11:8] == `KEYER_STOP);
    wire       q_wt0   = q_pinm && (ir[11:8] == `KEYER_WT0);
    wire       q_wt1   = q_pinm && (ir[11:8] == `KEYER_WT1);
    wire       q_wtr   = q_pinm && (ir[11:8] == `KEYER_WTR);
    wire       q_wtf   = q_pinm && (ir[11:8] == `KEYER_WTF);
    wire       q_push  = q_xfer && (ir[8:5] == `KEYER_PUSH);
    wire       q_pop   = q_xfer && (ir[8:5] == `KEYER_POP);
    wire       q_ser   = q_xfer && (ir[8:5] == `KEYER_SER);
    wire [3:0] q_g     = ir[`KEYER_SER_G_MSB:`KEYER_SER_G_LSB];
    wire       q_stx   = q_ser && (q_g == `KEYER_SERG_TX || q_g == `KEYER_SERG_TXC);
    wire       q_srx   = q_ser && (q_g == `KEYER_SERG_RX);
    wire       q_swt   = q_ser && (q_g == `KEYER_SERG_WT);
    // the waits that have a timeout form (7.4, 15.2), and their T bit
    wire       q_twait = q_wt0 || q_wt1 || q_wtr || q_wtf || q_push || q_pop || q_stx || q_srx || q_swt;
    wire       q_tbit  = q_pinm ? ir[`KEYER_PIN_TBIT] : ir[`KEYER_XFER_TBIT];
    wire [31:0] q_lv32  = {8'd0, level};
    wire [31:0] q_lv232 = {8'd0, level2};
    wire        q_lv    = q_lv32[ir[4:0]];
    wire        q_lv2   = q_lv232[ir[4:0]];
    reg         q_base;                               // base condition (7.2, 7.3, 15.2)
    always @(*) begin
        q_base = 1'b0;
        if (q_wt0)  q_base = !q_lv;
        if (q_wt1)  q_base = q_lv;
        if (q_wtr)  q_base = q_lv && !q_lv2;
        if (q_wtf)  q_base = !q_lv && q_lv2;
        if (q_push) q_base = !outbox_full[tid];
        if (q_pop)  q_base = !inbox_empty[tid];
        if (q_stx || q_seri) q_base = !ser_tx_full;
        if (q_srx)  q_base = ser_rx_valid || ser_rx_end;
        if (q_swt)  q_base = ser_tx_idle && !ser_tx_full;
    end

    wire [2:0]  v_g = ir[11:9];
    wire [15:0] v_a = v_rf[{v_g, 4'd0} +: 16];
    wire [15:0] v_b = v_rf[{ir[8:6], 4'd0} +: 16];
    wire        v_cin = u_core.v_c[tid];
    wire [7:0]  v_n = ir[7:0];
    wire [15:0] v_sx = {{8{ir[7]}}, ir[7:0]};
    wire        v_alu2 = (q_maj == `KEYER_MAJ_ALU2);
    wire        v_alu1 = (q_maj == `KEYER_MAJ_ALU1);
    wire [31:0] v_lv32 = {8'd0, level};
    wire        v_lv   = v_lv32[ir[4:0]];
    wire [7:0]  v_hd   = tid ? inbox_rdata[15:8] : inbox_rdata[7:0];
    wire        v_room = !outbox_full[tid];
    wire        v_data = !inbox_empty[tid];
    wire        v_rx   = ser_rx_valid || ser_rx_end;
    wire [15:0] v_rds  = {7'd0, rep_active, cap_active, tid, u_core.running[!tid], q_reach0,
                          outbox_full[tid], outbox_empty[tid], inbox_full[tid], inbox_empty[tid]};   // 11
    wire [15:0] v_lr16 = {{(16-VW){1'b0}}, v_lrt};
    reg         v_we, v_zw, v_cw, v_z, v_c;           // rd, Z and C are written, and with what
    reg  [15:0] v_r;
    reg  [16:0] v_s;
    always @(*) begin
        v_we = 1'b0; v_zw = 1'b0; v_cw = 1'b0; v_c = 1'b0; v_r = 16'd0; v_s = 17'd0;
        if (v_alu2) begin
            v_we = 1'b1; v_zw = 1'b1;
            case (ir[5:2])
                `KEYER_ADD: begin v_s = v_a + v_b;                 v_cw = 1'b1; v_c = v_s[16]; end
                `KEYER_ADC: begin v_s = v_a + v_b + v_cin;         v_cw = 1'b1; v_c = v_s[16]; end
                `KEYER_SUB: begin v_s = v_a - v_b;                 v_cw = 1'b1; v_c = v_a < v_b; end
                `KEYER_SBC: begin v_s = v_a - v_b - v_cin;         v_cw = 1'b1; v_c = {1'b0, v_a} < {1'b0, v_b} + v_cin; end
                `KEYER_CMP: begin v_s = v_a - v_b; v_we = 1'b0;    v_cw = 1'b1; v_c = v_a < v_b; end
                `KEYER_AND: v_s = v_a & v_b;
                `KEYER_TST: begin v_s = v_a & v_b; v_we = 1'b0; end
                `KEYER_OR:  v_s = v_a | v_b;
                `KEYER_XOR: v_s = v_a ^ v_b;
                `KEYER_MOV: v_s = v_b;
                default: begin v_we = 1'b0; v_zw = 1'b0; end
            endcase
            v_r = v_s[15:0];
        end
        if (v_alu1) begin
            v_we = 1'b1; v_zw = 1'b1;
            case (ir[8:5])
                `KEYER_SHL:  begin v_r = v_a << 1;                 v_cw = 1'b1; v_c = v_a[15]; end
                `KEYER_SHR:  begin v_r = v_a >> 1;                 v_cw = 1'b1; v_c = v_a[0]; end
                `KEYER_RCL:  begin v_r = (v_a << 1) | v_cin;       v_cw = 1'b1; v_c = v_a[15]; end
                `KEYER_RCR:  begin v_r = (v_a >> 1) | (v_cin ? 16'h8000 : 16'd0); v_cw = 1'b1; v_c = v_a[0]; end
                `KEYER_NOT:  v_r = v_a ^ 16'hFFFF;
                `KEYER_NEG:  begin v_r = (v_a ^ 16'hFFFF) + 16'd1; v_cw = 1'b1; v_c = v_a != 16'd0; end
                `KEYER_INC:  begin v_r = v_a + 16'd1;              v_cw = 1'b1; v_c = v_a == 16'hFFFF; end
                `KEYER_DEC:  begin v_r = v_a + 16'hFFFF;           v_cw = 1'b1; v_c = v_a == 16'd0; end
                `KEYER_SWAP: v_r = {v_a[7:0], v_a[15:8]};
                `KEYER_REV8: v_r = {v_a[15:8], v_a[0], v_a[1], v_a[2], v_a[3], v_a[4], v_a[5], v_a[6], v_a[7]};
                `KEYER_DJNZ: begin v_r = v_a + 16'hFFFF; v_zw = 1'b0; end
                default: begin v_we = 1'b0; v_zw = 1'b0; end
            endcase
        end
        case (q_maj)
            `KEYER_MAJ_ADDI: begin v_s = {1'b0, v_a} + {1'b0, v_sx}; v_r = v_s[15:0]; v_we = 1'b1; v_zw = 1'b1;
                                   v_cw = 1'b1; v_c = v_s[16]; end
            `KEYER_MAJ_ANDI: begin v_r = v_a & {8'd0, v_n}; v_we = 1'b1; v_zw = 1'b1; end
            `KEYER_MAJ_ORI:  begin v_r = v_a | {8'd0, v_n}; v_we = 1'b1; v_zw = 1'b1; end
            `KEYER_MAJ_XORI: begin v_r = v_a ^ {8'd0, v_n}; v_we = 1'b1; v_zw = 1'b1; end
            `KEYER_MAJ_LDI:  begin v_r = {8'd0, v_n}; v_we = 1'b1; end
            `KEYER_MAJ_LDIH: begin v_r = {v_n, v_a[7:0]}; v_we = 1'b1; end
            `KEYER_MAJ_CMPI: begin v_r = v_a - {8'd0, v_n}; v_zw = 1'b1; v_cw = 1'b1; v_c = v_a < {8'd0, v_n}; end
            default: ;
        endcase
        if (q_pinm && ir[11:8] == `KEYER_RDC) begin v_cw = 1'b1; v_c = v_lv; end
        if (q_maj == `KEYER_MAJ_PINR && ir[8:6] == `KEYER_INR) begin v_we = 1'b1; v_zw = 1'b1; v_r = {15'd0, v_lv}; end
        if (q_misc && ir[11:8] == `KEYER_SETC) begin v_cw = 1'b1; v_c = 1'b1; end
        if (q_misc && ir[11:8] == `KEYER_CLC)  begin v_cw = 1'b1; v_c = 1'b0; end
        if (q_xfer) case (ir[8:5])
            `KEYER_POP:    begin v_we = v_data; v_r = {8'd0, v_hd}; end
            `KEYER_POPNB:  begin v_we = v_data; v_r = {8'd0, v_hd}; v_cw = 1'b1; v_c = v_data; end
            `KEYER_PUSHNB: begin v_cw = 1'b1; v_c = v_room; end
            `KEYER_RDS:    begin v_we = 1'b1; v_r = v_rds; end
            `KEYER_RDCYC:  begin v_we = 1'b1; v_r = v_cyc; end
            `KEYER_RDT:    begin v_we = 1'b1; v_r = q_d0; end
            `KEYER_INB:    begin v_we = 1'b1; v_zw = 1'b1; v_r = {8'd0, level[7:0]}; end
            `KEYER_INW:    begin v_we = 1'b1; v_zw = 1'b1; v_r = level[15:0]; end
            `KEYER_RDLR:   begin v_we = 1'b1; v_r = v_lr16; end
            `KEYER_SER: begin
                if (q_g == `KEYER_SERG_ST) begin v_we = 1'b1; v_r = ser_rd_st; end
                if (q_g == `KEYER_SERG_RX) begin v_we = v_rx; v_r = ser_rd_rx; end
            end
            default: ;
        endcase
        v_z = (v_r == 16'd0);
        if (q_pinm && ir[11:8] == `KEYER_TSTP) begin v_zw = 1'b1; v_z = !v_lv; end
        if (q_srx) begin v_zw = v_rx; v_z = !ser_rx_valid; end
        // 7.4: a timeout form that completes: C = 0 if its base condition held
        if (q_twait) begin v_cw = q_tbit && (q_base || q_reach0); v_c = !q_base; end
    end
    wire v_sett = exec && q_xfer && ir[8:5] == `KEYER_SETT;
    wire v_setd = exec && q_misc && ir[11:8] == `KEYER_SETD;
    wire v_wtd  = exec && q_waitd && q_reachk;

    // the registers in the cycle after
    reg  [255:0] x_regs;
    reg  [1:0]   x_z, x_c;
    reg  [31:0]  x_now, x_dl, x_period, x_presc;
    reg  [255:0] n_regs;
    reg  [1:0]   n_z, n_c;
    reg  [31:0]  n_now, n_dl, n_period, n_presc;
    integer t;
    always @(*) begin
        n_regs = u_core.v_regs; n_z = u_core.v_z; n_c = u_core.v_c;
        n_now = u_core.v_now; n_dl = u_core.v_dl; n_period = u_core.v_period; n_presc = u_core.v_presc;
        // V1, V2: only the executing thread, only rd and the flags the table marks
        if (exec && v_we) n_regs[{tid, v_g, 4'd0} +: 16] = v_r;
        if (exec && v_zw) n_z[tid] = v_z;
        if (exec && v_cw) n_c[tid] = v_c;
        // V3: the tick of 6.1 for both threads, then SETT, SETD, WAITD (6.2),
        // then the soft reset (3.2)
        for (t = 0; t < 2; t = t + 1) begin
            if (n_period[16*t +: 16] != 16'd0) begin
                if (n_presc[16*t +: 16] == 16'd0) begin
                    n_now[16*t +: 16] = n_now[16*t +: 16] + 16'd1;
                    n_presc[16*t +: 16] = n_period[16*t +: 16] - 16'd1;
                end else n_presc[16*t +: 16] = n_presc[16*t +: 16] - 16'd1;
            end
        end
        if (v_setd) n_dl[{tid, 4'd0} +: 16] = q_now + {8'd0, v_n};
        if (v_wtd)  n_dl[{tid, 4'd0} +: 16] = q_tgt;
        if (v_sett) begin
            n_period[{tid, 4'd0} +: 16] = v_a;
            n_presc[{tid, 4'd0} +: 16] = v_a == 16'd0 ? 16'd0 : v_a - 16'd1;
            n_now[{tid, 4'd0} +: 16] = 16'd0; n_dl[{tid, 4'd0} +: 16] = 16'd0;
        end
        for (t = 0; t < 2; t = t + 1) if (host_rst[t]) begin
            n_z[t] = 1'b0; n_c[t] = 1'b0;
            n_period[16*t +: 16] = 16'd0; n_presc[16*t +: 16] = 16'd0;
            n_now[16*t +: 16] = 16'd0; n_dl[16*t +: 16] = 16'd0;
        end
    end
    always @(posedge clk) begin                       // 3.1: all 0 after a reset
        x_regs <= rst_n ? n_regs : 256'd0; x_z <= rst_n ? n_z : 2'd0; x_c <= rst_n ? n_c : 2'd0;
        x_now <= rst_n ? n_now : 32'd0; x_dl <= rst_n ? n_dl : 32'd0;
        x_period <= rst_n ? n_period : 32'd0; x_presc <= rst_n ? n_presc : 32'd0;
    end
    wire [255:0] r_mask = {256{r_pv}};
    genvar g;
    generate for (g = 0; g < 16; g = g + 1) begin : v1
        always @(*) assert((u_core.v_regs[16*g +: 16] & r_mask[15:0]) == (x_regs[16*g +: 16] & r_mask[15:0]));      // V1
    end endgenerate
    always @(*) begin
        assert((u_core.v_z & r_mask[1:0]) == (x_z & r_mask[1:0]) && (u_core.v_c & r_mask[1:0]) == (x_c & r_mask[1:0]));  // V2
        assert((u_core.v_now & r_mask[31:0]) == (x_now & r_mask[31:0]));                                             // V3
        assert((u_core.v_dl & r_mask[31:0]) == (x_dl & r_mask[31:0]));
        assert((u_core.v_period & r_mask[31:0]) == (x_period & r_mask[31:0]));
        assert((u_core.v_presc & r_mask[31:0]) == (x_presc & r_mask[31:0]));
        // V4. the serializer's period and tick are each thread's own (15.1)
        if (r_pv) begin
            assert(u_core.tm_period == u_core.v_period);
            assert(u_core.tm_tick[0] == (u_core.v_period[15:0]  != 16'd0 && u_core.v_presc[15:0]  == 16'd0));
            assert(u_core.tm_tick[1] == (u_core.v_period[31:16] != 16'd0 && u_core.v_presc[31:16] == 16'd0));
            // ties of the core's own slot counters to this module's
            assert(u_core.cyc == v_cyc);
            assert(u_core.sel_rf == (2'b01 << tid) && u_core.sel_tm == (2'b01 << tid)
                   && u_core.sel_pc == (2'b01 << tid) && u_core.sel_io == (2'b01 << tid));
        end
    end
endmodule
