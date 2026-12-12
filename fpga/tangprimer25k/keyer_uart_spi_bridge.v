/*
 * UART-to-SPI host bridge for the Tang Primer 25K build of Keyer.
 *
 * Board glue only, not part of the chip: it lets tools/keyerhost.py drive
 * the chip's SPI host interface (docs/isa.md section 6, SEMANTICS 10) over
 * the Dock's USB serial port (the BL616 debugger's UART). The chip's RTL is
 * unchanged; this module sits where the RP2350 of the Tiny Tapeout demo
 * board would.
 *
 * Serial protocol (8N1, CLKS_PER_BIT core clocks per bit; host to bridge):
 *
 *   'X' len_lo len_hi cmd d0 .. d(len-1)
 *       One SPI transaction: CS_n low, the command byte, len data bytes,
 *       CS_n high. The bridge answers 'x' as soon as the command byte has
 *       gone out, then one byte per data byte: what MISO carried while that
 *       data byte was shifted (meaningful for reads). CS_n stays low while
 *       the bridge waits for the next data byte, with SCK low.
 *   'R' Chip reset: with CS_n high (and parked so since the end of the last
 *       transaction), rst_n low for RST_CYCLES, high again, a guard of
 *       GUARD cycles; then the answer 'r'. Satisfies SEMANTICS 10.1 (CS_n
 *       high from two cycles before rst_n rises).
 *   'I' Identify: answers 'K' 'B' VERSION flags, where flags bit 0 is set
 *       if an answer byte was ever dropped (answer FIFO full) and bit 1 if
 *       a byte that is not a command arrived while idle. 'I' clears them.
 *   Any other byte while idle is dropped and sets flags bit 1.
 *
 * SPI timing: mode 0, MSB first, HALF core clocks per SCK half-period
 * (default 8, twice the chip's minimum of 4), MOSI changed with SCK low,
 * MISO sampled in the cycle SCK rises (it has been stable for HALF cycles:
 * the chip changes it two to three cycles after a falling edge). CS_n
 * falls and rises with SCK low, HALF cycles from the nearest SCK edge, and
 * stays high at least GUARD cycles between transactions (chip: 4).
 *
 * Throughput: each data byte costs 16 * HALF + a few cycles on the SPI side
 * and 10 * CLKS_PER_BIT on the UART, so the SPI side always waits for the
 * UART and the answer stream runs at the same rate as the request stream;
 * the answer FIFO (16 bytes) absorbs the 'x' and the identify answer.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module keyer_uart_spi_bridge #(
    parameter integer CLKS_PER_BIT = 434,   // 50 MHz / 115200 = 434.03
    parameter integer HALF         = 8,
    parameter integer GUARD        = 16,
    parameter integer RST_CYCLES   = 16,
    parameter [7:0]   VERSION      = 8'd1
) (
    input  wire clk,
    input  wire rst_n,          // the bridge's own reset (power-on), not the chip's
    input  wire uart_rx,
    output wire uart_tx,
    output reg  spi_sck,
    output reg  spi_mosi,
    output reg  spi_csn,
    input  wire spi_miso,
    output reg  chip_rst_n,
    output wire busy            // high while a transaction or a reset is in progress
);
    // ------------------------------------------------------------ UART receive
    reg  [1:0]  rx_sync;
    reg  [15:0] rx_cnt;
    reg  [3:0]  rx_bit;
    reg  [7:0]  rx_shift;
    reg         rx_busy;
    reg  [7:0]  rx_data;
    reg         rx_valid;       // one-cycle strobe

    always @(posedge clk) begin
        rx_valid <= 1'b0;
        if (!rst_n) begin
            rx_sync  <= 2'b11;
            rx_cnt   <= 16'd0;
            rx_bit   <= 4'd0;
            rx_shift <= 8'd0;
            rx_busy  <= 1'b0;
            rx_data  <= 8'd0;
        end else begin
            rx_sync <= {rx_sync[0], uart_rx};
            if (!rx_busy) begin
                if (!rx_sync[1]) begin                  // start bit seen
                    rx_busy <= 1'b1;
                    rx_cnt  <= CLKS_PER_BIT / 2;        // to the middle of the start bit
                    rx_bit  <= 4'd0;
                end
            end else if (rx_cnt != 16'd0) begin
                rx_cnt <= rx_cnt - 16'd1;
            end else begin
                rx_cnt <= CLKS_PER_BIT - 1;
                if (rx_bit == 4'd0) begin
                    if (rx_sync[1]) rx_busy <= 1'b0;    // a glitch, not a start bit
                    rx_bit <= 4'd1;
                end else if (rx_bit <= 4'd8) begin
                    rx_shift <= {rx_sync[1], rx_shift[7:1]};
                    rx_bit   <= rx_bit + 4'd1;
                end else begin                          // stop bit
                    rx_busy <= 1'b0;
                    if (rx_sync[1]) begin
                        rx_data  <= rx_shift;
                        rx_valid <= 1'b1;
                    end
                end
            end
        end
    end

    // ------------------------------------------------- answer FIFO and UART send
    reg  [7:0] fifo [0:15];
    reg  [3:0] f_wr, f_rd;
    reg  [4:0] f_cnt;
    reg        push;
    reg  [7:0] push_data;
    reg        dropped;

    reg  [15:0] tx_cnt;
    reg  [3:0]  tx_bit;
    reg  [9:0]  tx_shift;
    reg         tx_busy;
    reg         tx_line;
    assign uart_tx = tx_line;

    wire pop = !tx_busy && (f_cnt != 5'd0);

    always @(posedge clk) begin
        if (push && f_cnt != 5'd16)
            fifo[f_wr] <= push_data;
    end

    always @(posedge clk) begin
        if (!rst_n) begin
            f_wr     <= 4'd0;
            f_rd     <= 4'd0;
            f_cnt    <= 5'd0;
            tx_cnt   <= 16'd0;
            tx_bit   <= 4'd0;
            tx_shift <= 10'h3FF;
            tx_busy  <= 1'b0;
            tx_line  <= 1'b1;
        end else begin
            if (push && f_cnt != 5'd16) f_wr <= f_wr + 4'd1;
            if (pop) f_rd <= f_rd + 4'd1;
            f_cnt <= f_cnt + ((push && f_cnt != 5'd16) ? 5'd1 : 5'd0) - (pop ? 5'd1 : 5'd0);

            if (pop) begin
                tx_busy  <= 1'b1;
                tx_shift <= {1'b1, fifo[f_rd], 1'b0};   // stop, data LSB first, start
                tx_bit   <= 4'd0;
                tx_cnt   <= 16'd0;
            end else if (tx_busy) begin
                if (tx_cnt != 16'd0) begin
                    tx_cnt <= tx_cnt - 16'd1;
                end else if (tx_bit == 4'd10) begin
                    tx_busy <= 1'b0;
                end else begin
                    tx_line  <= tx_shift[0];
                    tx_shift <= {1'b1, tx_shift[9:1]};
                    tx_bit   <= tx_bit + 4'd1;
                    tx_cnt   <= CLKS_PER_BIT - 1;
                end
            end
        end
    end

    // ------------------------------------------------------------ command engine
    localparam [3:0] S_IDLE = 4'd0, S_LEN0 = 4'd1, S_LEN1 = 4'd2, S_CMD = 4'd3,
                     S_CSLO = 4'd4, S_SHIFT = 4'd5, S_WAITB = 4'd6, S_END = 4'd7,
                     S_CSHI = 4'd8, S_RST = 4'd9, S_RSTG = 4'd10, S_ID = 4'd11;

    reg [3:0]  st;
    reg [15:0] len;
    reg [7:0]  sh_out, sh_in;
    reg [3:0]  nbit;
    reg        phase;           // 0: SCK low half, 1: SCK high half
    reg [7:0]  wait_cnt;
    reg        is_cmd;          // the byte being shifted is the command byte
    reg        bad;
    reg [1:0]  id_k;

    assign busy = (st != S_IDLE);

    always @(posedge clk) begin
        push <= 1'b0;
        if (!rst_n) begin
            st         <= S_IDLE;
            len        <= 16'd0;
            sh_out     <= 8'd0;
            sh_in      <= 8'd0;
            nbit       <= 4'd0;
            phase      <= 1'b0;
            wait_cnt   <= 8'd0;
            is_cmd     <= 1'b0;
            bad        <= 1'b0;
            dropped    <= 1'b0;
            id_k       <= 2'd0;
            push_data  <= 8'd0;
            spi_sck    <= 1'b0;
            spi_mosi   <= 1'b0;
            spi_csn    <= 1'b1;
            chip_rst_n <= 1'b1;
        end else begin
            if (push && f_cnt == 5'd16) dropped <= 1'b1;
            case (st)
            S_IDLE: if (rx_valid) begin
                case (rx_data)
                "X": st <= S_LEN0;
                "R": begin st <= S_RST; wait_cnt <= RST_CYCLES; chip_rst_n <= 1'b0; end
                "I": begin st <= S_ID; id_k <= 2'd0; end
                default: bad <= 1'b1;
                endcase
            end
            S_LEN0: if (rx_valid) begin len[7:0]  <= rx_data; st <= S_LEN1; end
            S_LEN1: if (rx_valid) begin len[15:8] <= rx_data; st <= S_CMD; end
            S_CMD: if (rx_valid) begin
                sh_out   <= rx_data;
                is_cmd   <= 1'b1;
                spi_csn  <= 1'b0;                       // SCK is low
                wait_cnt <= HALF;
                st       <= S_CSLO;
            end
            S_CSLO: if (wait_cnt != 8'd1) wait_cnt <= wait_cnt - 8'd1;
                    else begin
                        nbit     <= 4'd8;
                        phase    <= 1'b0;
                        spi_mosi <= sh_out[7];
                        wait_cnt <= HALF;
                        st       <= S_SHIFT;
                    end
            S_SHIFT: if (wait_cnt != 8'd1) wait_cnt <= wait_cnt - 8'd1;
                else if (!phase) begin                  // end of the low half: rise, sample
                    spi_sck  <= 1'b1;
                    sh_in    <= {sh_in[6:0], spi_miso};
                    phase    <= 1'b1;
                    wait_cnt <= HALF;
                end else begin                          // end of the high half: fall
                    spi_sck  <= 1'b0;
                    phase    <= 1'b0;
                    wait_cnt <= HALF;
                    if (nbit != 4'd1) begin
                        nbit     <= nbit - 4'd1;
                        sh_out   <= {sh_out[6:0], 1'b0};
                        spi_mosi <= sh_out[6];
                    end else begin                      // byte done, SCK now low
                        spi_mosi  <= 1'b0;
                        push      <= 1'b1;
                        push_data <= is_cmd ? "x" : sh_in;
                        is_cmd    <= 1'b0;
                        if (len == 16'd0) st <= S_END;
                        else              st <= S_WAITB;
                    end
                end
            S_WAITB: if (rx_valid) begin
                sh_out   <= rx_data;
                len      <= len - 16'd1;
                nbit     <= 4'd8;
                phase    <= 1'b0;
                spi_mosi <= rx_data[7];
                wait_cnt <= HALF;
                st       <= S_SHIFT;
            end
            S_END: if (wait_cnt != 8'd1) wait_cnt <= wait_cnt - 8'd1;   // HALF with SCK low
                   else begin
                       spi_csn  <= 1'b1;
                       wait_cnt <= GUARD;
                       st       <= S_CSHI;
                   end
            S_CSHI: if (wait_cnt != 8'd1) wait_cnt <= wait_cnt - 8'd1;
                    else st <= S_IDLE;
            S_RST: if (wait_cnt != 8'd1) wait_cnt <= wait_cnt - 8'd1;
                   else begin
                       chip_rst_n <= 1'b1;
                       wait_cnt   <= GUARD;
                       st         <= S_RSTG;
                   end
            S_RSTG: if (wait_cnt != 8'd1) wait_cnt <= wait_cnt - 8'd1;
                    else begin
                        push      <= 1'b1;
                        push_data <= "r";
                        st        <= S_IDLE;
                    end
            S_ID: begin
                push <= 1'b1;
                case (id_k)
                2'd0: push_data <= "K";
                2'd1: push_data <= "B";
                2'd2: push_data <= VERSION;
                default: begin push_data <= {6'd0, bad, dropped}; bad <= 1'b0; dropped <= 1'b0; end
                endcase
                id_k <= id_k + 2'd1;
                if (id_k == 2'd3) st <= S_IDLE;
            end
            default: st <= S_IDLE;
            endcase
        end
    end
endmodule
