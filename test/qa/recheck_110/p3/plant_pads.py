"""New pad faults for the catalogue's gate-level harness on the stand-in netlist
(the RTL in one file, red team 15): QA Q-010, P3 re-check. SPDX-License-Identifier: Apache-2.0
  python3 plant_pads.py clean.v OUTDIR"""
import re
import sys
C = {
    "p1_miso_z": "assign uo_out = {uo_int[7:1], 1'bz}; assign uio_out = uio_o; assign uio_oe = uio_e;",
    "p2_miso_x_when_1": "assign uo_out = {uo_int[7:1], uo_int[0] ? 1'bx : 1'b0}; assign uio_out = uio_o; assign uio_oe = uio_e;",
    "p3_oe7_z": "assign uo_out = uo_int; assign uio_out = uio_o; assign uio_oe = {1'bz, uio_e[6:0]};",
    "p4_uo5_late": "reg q; always @(posedge clk) q <= uo_int[5]; assign uo_out = {uo_int[7:6], q, uo_int[4:0]}; assign uio_out = uio_o; assign uio_oe = uio_e;",
    "p5_miso_x_idle": "reg [3:0] n; always @(posedge clk) n <= n + 1'b1; assign uo_out = {uo_int[7:1], (n[3:1] == 0) ? 1'bx : uo_int[0]}; assign uio_out = uio_o; assign uio_oe = uio_e;",
    "p6_glitch": "reg [13:0] n; always @(posedge clk) if (!rst_n) n <= 0; else n <= n + 1'b1; assign uo_out = uo_int; assign uio_out = uio_o ^ {7'd0, n == 14'd14000}; assign uio_oe = uio_e;",
}
t = open(sys.argv[1]).read()
a = ".uo_out (uo_out), .uio_out (uio_out), .uio_oe (uio_oe), .ui_t (ui_t)\n    );"
assert t.count(a) == 1
k = t.index("    keyer_xbar #(.NCORES (NCORES)) u_xbar (")
for n, s in C.items():
    u = t[:k] + "    wire [7:0] uo_int, uio_o, uio_e;\n" + t[k:].replace(
        a, ".uo_out (uo_int), .uio_out (uio_o), .uio_oe (uio_e), .ui_t (ui_t)\n    );\n    " + s + "  // PLANT " + n, 1)
    open("%s/%s.v" % (sys.argv[2], n), "w").write(u)
    print(n)
