// QA coverage (docs/QA.md, Coverage): the same covers as
// defaults_props.sv for the keyer-s0 tile of the hybrid (tiles 1 and 2).
// Each cover but QA_S0_CONTROL is expected to FAIL (unreachable).
`default_nettype none
`include "keyer_s0_isa.vh"
module defaults_s0_props (
    input wire clk, input wire rst_n,
    input wire [15:0] imem_rdata, input wire fetch_ok,
    input wire [23:0] level, input wire [23:0] level2,
    input wire [15:0] inbox_rdata, input wire [1:0] inbox_empty, input wire [1:0] inbox_full,
    input wire [1:0] outbox_full, input wire [1:0] outbox_empty,
    input wire host_run_we, input wire [1:0] host_run_val, input wire [1:0] host_rst,
    input wire [1:0] host_pc_we, input wire [7:0] host_pc_val,
    input wire cap_active, input wire rep_active,
    input wire ser_tx_full, input wire ser_tx_idle, input wire ser_rx_valid, input wire ser_rx_end,
    input wire [15:0] ser_rd_st, input wire [15:0] ser_rd_rx,
    input wire [2:0] cond, input wire [3:0] f, input wire [3:0] maj
);
    wire pin_valid; wire [2:0] pin_op;
    keyer_s0_core #(.NTHREADS(2)) dut (
        .clk(clk), .rst_n(rst_n), .fetch_addr(), .imem_rdata(imem_rdata), .fetch_ok(fetch_ok),
        .level(level), .level2(level2),
        .pin_valid(pin_valid), .pin_op(pin_op), .pin_pin(), .pin_data(),
        .inbox_rdata(inbox_rdata), .inbox_empty(inbox_empty), .inbox_full(inbox_full), .inbox_pop(),
        .outbox_wdata(), .outbox_push(), .outbox_full(outbox_full), .outbox_empty(outbox_empty),
        .host_run_we(host_run_we), .host_run_val(host_run_val), .host_rst(host_rst),
        .host_pc_we(host_pc_we), .host_pc_val(host_pc_val),
        .running(), .halted(), .blocked(), .pc0_out(), .pc1_out(),
        .cr_ctrl_we(), .cr_ctrl_val(), .cap_active(cap_active), .rep_active(rep_active),
        .ser_cfg_we(), .ser_tx_we(), .ser_tx_c(), .ser_wdata(), .ser_rx_ack(), .ser_st_ack(),
        .ser_tx_full(ser_tx_full), .ser_tx_idle(ser_tx_idle), .ser_rx_valid(ser_rx_valid), .ser_rx_end(ser_rx_end),
        .ser_rd_st(ser_rd_st), .ser_rd_rx(ser_rd_rx),
        .tm_tick(), .tm_period(), .dbg_retire(), .dbg_tid(), .dbg_pc(), .dbg_ir());

    always @(*) begin
        // keyer_s0_pins.v:156 (`default` of `case (cmd_op)`): no pin op 7
`ifdef QA_S0_CONTROL
        cover (pin_valid && pin_op == 3'd6);
`endif
`ifdef QA_S0_PINOP7
        cover (pin_valid && pin_op == 3'd7);
`endif
        // keyer_s0_core.v:406 (`default` of the BCC condition case)
`ifdef QA_S0_BCC_DEFAULT
        cover (cond != `KEYER_S0_COND_RA && cond != `KEYER_S0_COND_EQ && cond != `KEYER_S0_COND_NE && cond != `KEYER_S0_COND_CS &&
               cond != `KEYER_S0_COND_CC && cond != `KEYER_S0_COND_FE && cond != `KEYER_S0_COND_FNE && cond != `KEYER_S0_COND_DR);
`endif
        // keyer_s0_core.v:478 (`default` of the XFER function case)
`ifdef QA_S0_XFER_DEFAULT
        cover (f != `KEYER_S0_PUSH && f != `KEYER_S0_POP && f != `KEYER_S0_RDS && f != `KEYER_S0_RDCYC &&
               f != `KEYER_S0_SETT && f != `KEYER_S0_RDT && f != `KEYER_S0_PUSHNB && f != `KEYER_S0_POPNB &&
               f != `KEYER_S0_OUTB && f != `KEYER_S0_INB && f != `KEYER_S0_INW && f != `KEYER_S0_OUTOE &&
               f != `KEYER_S0_RDLR && f != `KEYER_S0_JMPR && f != `KEYER_S0_CAPC && f != `KEYER_S0_SER);
`endif
        // keyer_s0_core.v:508 (`default` of the major case)
`ifdef QA_S0_MAJ_DEFAULT
        cover (maj != `KEYER_S0_MAJ_ALU2 && maj != `KEYER_S0_MAJ_ALU1 && maj != `KEYER_S0_MAJ_ADDI && maj != `KEYER_S0_MAJ_ANDI &&
               maj != `KEYER_S0_MAJ_ORI && maj != `KEYER_S0_MAJ_XORI && maj != `KEYER_S0_MAJ_LDI && maj != `KEYER_S0_MAJ_LDIH &&
               maj != `KEYER_S0_MAJ_CMPI && maj != `KEYER_S0_MAJ_BCC && maj != `KEYER_S0_MAJ_BPIN && maj != `KEYER_S0_MAJ_JMP &&
               maj != `KEYER_S0_MAJ_PIN && maj != `KEYER_S0_MAJ_PINR && maj != `KEYER_S0_MAJ_XFER && maj != `KEYER_S0_MAJ_MISC);
`endif
    end
endmodule
