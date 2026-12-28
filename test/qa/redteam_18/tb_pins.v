// Directed checks of the pin unit against SEMANTICS 5; T selects one.
`default_nettype none
module tb;
  reg clk=0, rst_n=0; always #5 clk=~clk;
  reg cv=0; reg [2:0] op=0; reg [4:0] pin=0; reg [7:0] d=0; reg sv=0, sd=0, sw=0, sp=0, sn=0; reg [1:0] sel=3, k=0; reg hm=0; reg [7:0] hv=0;
  wire [7:0] o, oe, uo, od; wire [23:0] level, level2; integer bad=0;
  `PINS dut(.clk(clk),.rst_n(rst_n),.ui_in(8'd0),.uio_in(8'd0),.uio_out(o),.uio_oe(oe),.uo_out(uo),.cmd_valid(cv),.cmd_op(op),.cmd_pin(pin),.cmd_data(d),
   .rep_valid(1'b0),.rep_group(3'd0),.rep_mask(4'd0),.rep_data(4'd0),.ser_valid(sv),
`ifdef HAS_HI
   .ser_sel(sel),
`endif
   .ser_k(k),.ser_drive(sd),.ser_wout(sw),.ser_p(sp),.ser_n(sn),.host_mode_we(hm),.host_mode_val(hv),.od_mask(od),.level(level),.level2(level2));
  task cmd(input [2:0] o_, input [4:0] p_, input [7:0] d_); begin cv=1; op=o_; pin=p_; d=d_; @(negedge clk); cv=0; sv=0; hm=0; end endtask
  task chk(input ok, input [8*90-1:0] s); if (!ok) begin bad=bad+1; $display("  %0s", s); end endtask
  initial begin
    repeat(3) @(negedge clk); rst_n=1;
    case(`T)
    1: begin hm=1; hv=8'h80; cmd(0,3,1); chk(o[3]===1, "SET 3 with a PINMODE write of 0x80 in the same cycle: uio_out[3] is not 1 (5.3)"); end
    2: begin sv=1; sel=2'b01; k=0; sd=1; sw=1; sp=0; cmd(0,1,1); chk(o[1]===1, "SET 1 with a serializer write of pin 0 only: uio_out[1] is not 1 (5.3, 15.8)"); end
    3: begin sv=1; k=0; sd=0; sw=0; cmd(0,0,1); chk(o[0]===1, "SET 0 with a serializer release (wout 0): uio_out[0] is not 1 (5.3)"); end
    4: begin cmd(3,2,0); cmd(0,2,0); chk(oe[2]===1, "CLR 2 on an open-drain pin: uio_oe[2] is not 1 in the next cycle (5.3)");
             repeat(50) @(negedge clk); chk(oe[2]===1, "... nor 50 cycles later"); cmd(0,20,1); $display("  after the next pin command (SET 20) uio_oe[2] = %b", oe[2]); end
    5: begin cmd(1,4,0); cmd(0,4,1); chk(o[4]===1 && oe[4]===1, "OEN 4, SET 4: the pad is not driven high (5.3: uio_oe unchanged)"); end
    6: begin cmd(0,16,1); #1 chk(level[16]===0, "SET 16: level[16] is not 0 (5.2, 5.3)"); end
    7: begin cmd(0,26,1); chk(uo===8'd0, "SET 26 (reserved pin) writes uo_out (5.1)"); end
    8: begin chk(oe===8'd0, "uio_oe is not 0 after reset (3.1)"); end
    9: begin cmd(5,0,8'hA5); chk(o===8'hA5, "OUTB A5: uio_out is not A5 in the next cycle (5.3)"); end
    endcase
    $display("%s", bad ? "VIOLATION" : "OK"); $finish(0);
  end
endmodule
