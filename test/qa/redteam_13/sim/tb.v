// rt13 simulation test: one tile, behavioural program memory (KEYER_IMEM_FLOPS),
// program preloaded, thread 0 started by a host CTRL write over SPI.
//   TEST_PIN : every committed SET/CLR 18 shows on uo_out[2] in the next cycle (SEMANTICS 5.3)
//   TEST_PUSH: PUSH by thread 0 completes iff its own outbox is not full (SEMANTICS 7.3)
`timescale 1ns/1ps
`default_nettype none
module tb;
    reg clk = 0, rst_n = 0;
    reg [7:0] ui_in = 8'b0000_0100;   // CS_n high, SCK low
    reg [7:0] uio_in = 8'h00;
    wire [7:0] uo_out, uio_out, uio_oe;
`ifdef S0
    keyer_s0_tile dut (.ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
                       .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
`else
    keyer_tile dut (.ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
                    .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
`endif
    always #5 clk = ~clk;
    integer cyc = 0;
    always @(posedge clk) cyc <= cyc + 1;

    task tick(input integer n); integer k; begin for (k = 0; k < n; k = k + 1) @(negedge clk); end endtask
    task spi_byte(input [7:0] b); integer i; begin
        for (i = 7; i >= 0; i = i - 1) begin
            ui_in[1] = b[i]; tick(6); ui_in[0] = 1'b1; tick(6); ui_in[0] = 1'b0;
        end
    end endtask
    task spi_write1(input [6:0] reg_, input [7:0] d); begin
        ui_in[2] = 1'b0; tick(6); spi_byte({1'b1, reg_}); spi_byte(d); tick(6); ui_in[2] = 1'b1; tick(8);
    end endtask

    integer checks = 0, errors = 0;
    // TEST_PIN: commit of SET/CLR pin 18 in cycle c -> uo_out[2] == value during c + 1
    reg pend = 0, pend_v = 0;
    always @(posedge clk) begin
        pend   <= rst_n && dut.dbg_retire && dut.dbg_ir[15:12] == 4'hC
                  && (dut.dbg_ir[11:8] == 4'd0 || dut.dbg_ir[11:8] == 4'd1) && dut.dbg_ir[4:0] == 5'd18;
        pend_v <= (dut.dbg_ir[11:8] == 4'd0);
    end
`ifdef TEST_PIN
    always @(negedge clk) if (pend) begin
        checks = checks + 1;
        if (uo_out[2] !== pend_v) begin
            errors = errors + 1;
            if (errors <= 3) $display("cycle %0d: SET/CLR 18 committed in cycle %0d, uo_out[2] = %b, expected %b",
                                      cyc, cyc - 1, uo_out[2], pend_v);
        end
    end
`endif
`ifdef TEST_PUSH
    // mid-cycle: thread 0 executes PUSH r0 (base form)
    always @(negedge clk) if (rst_n && dut.fetch_ok && dut.dbg_tid == 1'b0 && dut.running[0]
                               && dut.dbg_ir[15:12] == 4'hE && dut.dbg_ir[8:5] == 4'd0 && !dut.dbg_ir[4]) begin
        checks = checks + 1;
        if (dut.dbg_retire !== !dut.outbox_full[0]) begin
            errors = errors + 1;
            if (errors <= 3) $display("cycle %0d: PUSH by thread 0, own outbox full = %b, completes = %b",
                                      cyc, dut.outbox_full[0], dut.dbg_retire);
        end
    end
`endif

`ifdef TEST_WT
    // mid-cycle: thread 0 executes WT0/WT1 11 (base form): completes iff level[11] (7.2),
    // level being the pin unit's synchronised level, pad(c - 2) (5.2)
    always @(negedge clk) if (rst_n && dut.fetch_ok && dut.dbg_tid == 1'b0 && dut.running[0]
                               && dut.dbg_ir[15:12] == 4'hC && !dut.dbg_ir[7] && dut.dbg_ir[4:0] == 5'd11
                               && (dut.dbg_ir[11:8] == 4'd6 || dut.dbg_ir[11:8] == 4'd7)) begin
        checks = checks + 1;
        if (dut.dbg_retire !== (dut.dbg_ir[8] ? dut.level[11] : !dut.level[11])) begin
            errors = errors + 1;
            if (errors <= 3) $display("cycle %0d: WT%0d 11 with level[11] = %b, completes = %b",
                                      cyc, dut.dbg_ir[8], dut.level[11], dut.dbg_retire);
        end
    end
    initial begin : drive_pin   // ui[3] toggles every 13 cycles
        @(posedge rst_n); forever begin repeat (13) @(negedge clk); ui_in[3] = ~ui_in[3]; end
    end
`endif
    integer toggles = 0; reg last18 = 0;
    always @(negedge clk) begin if (uo_out[2] != last18) toggles = toggles + 1; last18 = uo_out[2]; end
    initial begin
        $readmemh(`PROG, dut.u_imem.mem);
        tick(4); rst_n = 1; tick(10);
        spi_write1(7'h00, 8'h01);          // CTRL: RUN0 = 1
`ifdef TEST_HMEM
        // TEST_HMEM: while thread 0 runs, the host writes 8 words at 0x80 (IMEM_ADDR,
        // IMEM_DATA). 10.3/10.5: a pair completed while a thread runs is dropped,
        // so the program memory must be unchanged.
        tick(50);
        ui_in[2] = 1'b0; tick(6); spi_byte(8'h84); spi_byte(8'h80); tick(6); ui_in[2] = 1'b1; tick(8);
        ui_in[2] = 1'b0; tick(6); spi_byte(8'h85);
        repeat (8) begin spi_byte(8'h34); spi_byte(8'h12); end
        tick(6); ui_in[2] = 1'b1; tick(8);
        begin : chk integer a; for (a = 8'h80; a < 8'h88; a = a + 1) begin
            checks = checks + 1;
            if (dut.u_imem.mem[a] !== 16'h0000) begin
                errors = errors + 1;
                $display("IMEM[0x%0h] = %h written by the host while thread 0 was running", a, dut.u_imem.mem[a]);
            end
        end end
`endif
`ifdef TEST_FCLR
        // TEST_FCLR: a FIFOCLR write (empty both FIFOs of thread 0) must not touch the
        // thread's timer (10.3, 3.2): the tick-driven toggling of pin 18 goes on
        tick(100);
        spi_write1(7'h0E, 8'h03);
        toggles = 0; tick(200);
        checks = 1;
        if (toggles < 20) begin errors = 1; $display("pin 18 toggled %0d times in the 200 cycles after FIFOCLR", toggles); end
        else $display("pin 18 toggled %0d times in the 200 cycles after FIFOCLR", toggles);
`endif
        tick(400);
        if (checks == 0) begin $display("FAIL: nothing checked"); $finish; end
        if (errors) $display("FAIL: %0d of %0d checks", errors, checks);
        else        $display("PASS: %0d checks", checks);
        $finish;
    end
endmodule
