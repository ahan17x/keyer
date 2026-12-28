// Red team's own properties (not the project's): what no project task asserts
// about the core. From SEMANTICS 2.2, 2.3, 2.4, 3.1, 5.2, 6.2.
`ifdef Q_E
    wire [3:0]  e_maj = ir[15:12];
    wire        e_bcc = e_maj == `KEYER_MAJ_BCC, e_bp = e_maj == `KEYER_MAJ_BPIN;
    wire        e_ctl = e_bcc || e_bp || e_maj == `KEYER_MAJ_JMP
                      || (e_maj == `KEYER_MAJ_ALU1 && ir[8:5] == `KEYER_DJNZ)
                      || (e_maj == `KEYER_MAJ_XFER && ir[8:5] == `KEYER_JMPR)
                      || (e_maj == `KEYER_MAJ_MISC && ir[11:8] == `KEYER_RET);
    wire [31:0] e_lv  = {8'd0, level};
    wire [15:0] e_d0  = now[tid] - deadline[tid];
    wire        e_tkn = e_bp ? (e_lv[ir[10:6]] == ir[11]) : !e_d0[15];
    wire [15:0] e_off = e_bp ? {{10{ir[5]}}, ir[5:0]} : {{8{ir[7]}}, ir[7:0]};
    reg [$bits(pc_cur)-1:0] e_next;
    always @(*) begin
        e_next = pc[tid] + 1'b1;
        if ((e_bp || (e_bcc && ir[11:9] == `KEYER_COND_DR)) && e_tkn) e_next = pc[tid] + 1'b1 + e_off[$bits(pc_cur)-1:0];
    end
    integer et;
    always @(posedge clk) if (f_past_valid && $past(rst_n) && rst_n) begin
        // E1 (2.2, 2.4): a commit moves the PC to PC + 1, or BP0/BP1/BDR to its target
        if ($past(commit && (!e_ctl || e_bp || (e_bcc && ir[11:9] == `KEYER_COND_DR))))
            assert(pc[$past(tid)] == $past(e_next));
        // E2 (2.3): a thread starts only by a host RUN bit or a decoded START
        for (et = 0; et < NT; et = et + 1)
            if (!$past(running[et]) && running[et])
                assert($past(host_run_we && host_run_val[et]) || $past(commit && f_start && otid == et));
    end
    // E3 (3.1): the reset state
    always @(posedge clk) if (f_past_valid && !$past(rst_n)) begin
        assert(cyc == 16'd0 && running == {NT{1'b0}} && halted == {NT{1'b0}} && blocked == {NT{1'b0}});
        for (et = 0; et < NT; et = et + 1)
            assert(pc[et] == 0 && now[et] == 16'd0 && deadline[et] == 16'd0 && period[et] == 16'd0
                   && prescale[et] == 16'd0 && delay[et] == 8'd0);
    end
`endif
