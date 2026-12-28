// Task fifo_X / s0fifo_X (attack round 2, 2026-12-28): one byte FIFO of a
// thread alone (SEMANTICS 8), every input free in every cycle.
//   F1  the count, empty and full are those of a queue of 16 bytes, cycle by
//       cycle: a push adds one unless it is full, a pop takes one unless it
//       is empty, a clear empties it
//   F2  every byte comes out once, in order, unchanged: one push, chosen
//       freely, is followed from its place at the tail to the head, and the
//       head shows it for as long as it is there
`default_nettype none
module timing_fifo_x (input wire clk, input wire rst_in);
    reg r_pv = 1'b0;
    always @(posedge clk) r_pv <= 1'b1;
    wire rst_n = rst_in && r_pv;
    wire       clear = $anyseq, push = $anyseq, pop = $anyseq, pick = $anyseq;
    wire [7:0] wr_data = $anyseq;
    wire [7:0] rd_data;
    wire       empty, full;
    wire [4:0] count;
    keyer_fifo u_fifo (.clk(clk), .rst_n(rst_n), .clear(clear), .push(push), .wr_data(wr_data), .pop(pop),
                       .rd_data(rd_data), .empty(empty), .full(full), .count(count));
    reg  [4:0] n;                                    // bytes queued
    reg        t_on;                                 // the followed byte is queued
    reg  [4:0] t_pos;                                // bytes ahead of it
    reg  [7:0] t_val;
    wire       in_ = push && n != 5'd16, out_ = pop && n != 5'd0;
    always @(posedge clk) begin
        if (!rst_n || clear) begin n <= 5'd0; t_on <= 1'b0; t_pos <= 5'd0; t_val <= 8'd0; end
        else begin
            n <= n + {4'd0, in_} - {4'd0, out_};
            if (t_on && out_) begin
                if (t_pos == 5'd0) t_on <= 1'b0; else t_pos <= t_pos - 5'd1;
            end
            if (!t_on && in_ && pick) begin t_on <= 1'b1; t_pos <= n - {4'd0, out_}; t_val <= wr_data; end
        end
    end
    wire [3:0] t_at = u_fifo.rd_ptr[3:0] + t_pos[3:0];
    always @(*) if (r_pv) begin
        assert(count == n && empty == (n == 5'd0) && full == (n == 5'd16));                 // F1
        assert(n <= 5'd16 && (!t_on || t_pos < n));
        if (t_on && t_pos == 5'd0) assert(rd_data == t_val);                                // F2
        assert(u_fifo.wr_ptr - u_fifo.rd_ptr == n);
        if (t_on) assert(u_fifo.v_mem[{t_at, 3'b000} +: 8] == t_val);
    end
endmodule
