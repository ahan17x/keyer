// QA fuzz farm: the RTL top (Verilator) on a stimulus file, pads out.
// Stimulus: 3 bytes per cycle: {bit0 rst_n, bit1 ena}, ui_in, uio_ext.
// Output: 3 bytes per cycle: uo_out, uio_out, uio_oe, sampled during the
// cycle (after the edge that begins it, with that cycle's inputs applied),
// which is what the golden model's pads() gives before its step().
// The bidirectional pads are modelled as test/tb.v does:
// uio_in = (uio_oe & uio_out) | (~uio_oe & uio_ext).
// Usage: harness STIM OUT [+verilator+seed+N +verilator+rand+reset+2]
#include <cstdio>
#include <cstdlib>
#include <vector>
#include "Vtt_um_ahan17x_keyer.h"
#include "verilated.h"

int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "usage: harness STIM OUT [verilator args]\n"); return 2; }
    VerilatedContext *ctx = new VerilatedContext;
    ctx->commandArgs(argc - 2, argv + 2);
    FILE *fi = fopen(argv[1], "rb");
    if (!fi) { perror(argv[1]); return 2; }
    std::vector<unsigned char> in;
    unsigned char buf[1 << 16];
    size_t n;
    while ((n = fread(buf, 1, sizeof buf, fi)) > 0) in.insert(in.end(), buf, buf + n);
    fclose(fi);
    size_t cycles = in.size() / 3;
    std::vector<unsigned char> out(cycles * 3);
    Vtt_um_ahan17x_keyer *top = new Vtt_um_ahan17x_keyer{ctx};
    top->clk = 0;
    top->rst_n = 0;
    top->ena = 1;
    top->ui_in = 0x04;
    top->uio_in = 0xFF;
    top->eval();
    for (size_t c = 0; c < cycles; c++) {
        unsigned char f = in[3 * c], ui = in[3 * c + 1], ext = in[3 * c + 2];
        top->rst_n = f & 1;
        top->ena = (f >> 1) & 1;
        top->ui_in = ui;
        top->uio_in = (top->uio_oe & top->uio_out) | (~top->uio_oe & ext);
        top->eval();
        // the pads are a function of registered state (SEMANTICS 16.3, 18.2);
        // settle once more in case uio_in reached them anyway
        top->uio_in = (top->uio_oe & top->uio_out) | (~top->uio_oe & ext);
        top->eval();
        out[3 * c] = top->uo_out;
        out[3 * c + 1] = top->uio_out;
        out[3 * c + 2] = top->uio_oe;
        top->clk = 1;
        top->eval();
        top->clk = 0;
        top->eval();
    }
    FILE *fo = fopen(argv[2], "wb");
    if (!fo) { perror(argv[2]); return 2; }
    fwrite(out.data(), 1, out.size(), fo);
    fclose(fo);
    top->final();
#if VM_COVERAGE
    // coverage build (qa_coverage's fuzz job): points to $QA_COV_DAT
    if (const char *p = getenv("QA_COV_DAT")) ctx->coveragep()->write(p);
#endif
    delete top;
    delete ctx;
    return 0;
}
