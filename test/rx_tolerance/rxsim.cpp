// Receive-tolerance harness for the serializer engine (docs/RX_TOLERANCE.md).
//
// Source: written by the design review, docs/REVIEW.md part 3b on branch
// `review` (review/p3/b_clock_recovery/tb/rxsim.cpp, commit db6833f). Brought
// into test/rx_tolerance/ unchanged except for two things, both so that the
// same seed gives the same frames with any C++ library and CPU:
//   - the uniform and Gaussian draws are written out here (canon(), Gauss)
//     instead of std::uniform_real_distribution / std::normal_distribution,
//     whose algorithms the C++ standard leaves to the library. canon() is
//     the formula of both libc++ and libstdc++ (GCC 13) generate_canonical
//     for mt19937; Gauss is libc++'s Marsaglia polar method, in its order;
//   - build.sh compiles with -ffp-contract=off (no fused multiply-add).
// tools/test_rx_tolerance.py checks the review's boundary figures with it.
//
// The line is modelled in real time (double, nanoseconds): a transmitter with
// its own bit clock (offset in ppm from the chip's clock), a random start
// phase, and displaced edges (jitter models below). The chip's clock samples
// that waveform once a cycle; the sampled level goes to the pads of rx_dut.v,
// i.e. through the chip's real two-flop synchroniser into the engine. A
// sampled system sees nothing else of an asynchronous input, so this is exact
// up to metastability (which resolves to one of the two neighbouring cases).
//
// One "frame" = SERCFG, idle, one frame or packet, idle. A frame passes iff
// the bytes SERRX would return equal the bytes sent, exactly one frame end is
// reported, and the status word has the right CRC verdict and no error flag.
//
// Jitter models (all in ns, summed; "rising" is a rising edge of the data
// line: the comparator output R for 10BASE-T, D+ for low-speed USB):
//   --uni A    each edge displaced by an independent uniform value in [-A, +A]
//   --bin A    each edge displaced by +A or -A, independent, equal odds
//   --gauss S  each edge displaced by an independent Gaussian, sigma S
//   --dcd D    rising edges displaced by +D/2, falling by -D/2 (D may be < 0)
//   --alt A    edges displaced alternately +A, -A (consecutive-transition jitter
//              of 2A with no paired-transition jitter); the sign of the first is random
//   --pair A   edges displaced in pairs: +A, +A, -A, -A, ... (paired-transition
//              jitter of 2A)
// Offset: --ppm X makes the transmitter's bit rate (1 + X e-6) times nominal,
// nominal being exactly T chip cycles a symbol.
//
// SPDX-License-Identifier: Apache-2.0
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <string>
#include <vector>

#include "Vrx_dut.h"
#include "verilated.h"

// A double in [0, 1) from two 32-bit draws, the first the low half:
// generate_canonical<double, 53> for mt19937 in libc++ and libstdc++ 13.
static double canon(std::mt19937& g) {
    const double lo = (double)g();
    const double hi = (double)g();
    return (lo + hi * 4294967296.0) / 18446744073709551616.0;
}
// Standard normal draws: Marsaglia's polar method as libc++ orders it (the
// first value of a pair returned, the second kept for the next call).
struct Gauss {
    bool hot = false;
    double keep = 0;
    double operator()(std::mt19937& g) {
        if (hot) { hot = false; return keep; }
        double u, v, s;
        do {
            u = 2.0 * canon(g) - 1.0;
            v = 2.0 * canon(g) - 1.0;
            const double uu = u * u, vv = v * v;
            s = uu + vv;
        } while (s > 1 || s == 0);
        const double f = std::sqrt(-2 * std::log(s) / s);
        keep = v * f; hot = true;
        return u * f;
    }
};

struct Lv { unsigned char p, n, r; };
struct Ev { double t; Lv lv; };

static uint32_t crc32_ieee(const std::vector<int>& d) {
    uint32_t r = 0xFFFFFFFFu;
    for (int b : d) {
        r ^= (uint32_t)b;
        for (int i = 0; i < 8; i++) r = (r >> 1) ^ ((r & 1) ? 0xEDB88320u : 0);
    }
    return ~r;
}
static uint16_t crc16_usb(const std::vector<int>& d) {
    uint16_t r = 0xFFFF;
    for (int b : d) {
        r ^= (uint16_t)b;
        for (int i = 0; i < 8; i++) r = (uint16_t)((r >> 1) ^ ((r & 1) ? 0xA001 : 0));
    }
    return (uint16_t)~r;
}
static int crc5_usb(int v11) {            // 11 bits, least significant first
    int r = 0x1F;
    for (int i = 0; i < 11; i++) {
        int fb = (r ^ (v11 >> i)) & 1;
        r >>= 1;
        if (fb) r ^= 0x14;
    }
    return (~r) & 0x1F;
}

struct Opt {
    std::string mode = "eth", kind = "data", dump, log;
    int frames = 100, len = 64, T = -1, cfg = -1, verbose = 0, ones = 0;
    unsigned seed = 1;
    double ppm = 0, uni = 0, bin = 0, gauss = 0, dcd = 0, alt = 0, pair = 0, clk = 60.0, phase = -1;
};

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    Opt o;
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        auto nx = [&]() -> const char* { if (i + 1 >= argc) { fprintf(stderr, "missing value for %s\n", a.c_str()); exit(2); } return argv[++i]; };
        if (a == "--mode") o.mode = nx();
        else if (a == "--kind") o.kind = nx();
        else if (a == "--frames") o.frames = atoi(nx());
        else if (a == "--len") o.len = atoi(nx());
        else if (a == "--T") o.T = atoi(nx());
        else if (a == "--cfg") o.cfg = (int)strtol(nx(), nullptr, 0);
        else if (a == "--seed") o.seed = (unsigned)strtoul(nx(), nullptr, 0);
        else if (a == "--ppm") o.ppm = atof(nx());
        else if (a == "--uni") o.uni = atof(nx());
        else if (a == "--bin") o.bin = atof(nx());
        else if (a == "--gauss") o.gauss = atof(nx());
        else if (a == "--dcd") o.dcd = atof(nx());
        else if (a == "--alt") o.alt = atof(nx());
        else if (a == "--pair") o.pair = atof(nx());
        else if (a == "--clk") o.clk = atof(nx());
        else if (a == "--phase") o.phase = atof(nx());
        else if (a == "--ones") o.ones = 1;
        else if (a == "--dump") o.dump = nx();
        else if (a == "--log") o.log = nx();
        else if (a == "-v") o.verbose++;
        else { fprintf(stderr, "unknown option %s\n", a.c_str()); return 2; }
    }
    const bool eth = (o.mode == "eth");
    if (o.T < 0) o.T = eth ? 3 : 40;
    if (o.cfg < 0) o.cfg = eth ? 0x1A : 0x35;     // fw/eth_10bt_echo.s ECHOCFG; fw/usb_ls_device.s
    const double Tc = 1e3 / o.clk;                 // ns
    const double U = o.T * Tc / (1.0 + o.ppm * 1e-6);   // the transmitter's symbol time

    FILE* fdump = o.dump.empty() ? nullptr : fopen(o.dump.c_str(), "w");
    FILE* flog = o.log.empty() ? nullptr : fopen(o.log.c_str(), "w");

    Vrx_dut* top = new Vrx_dut;
    long cyc = 0;
    int ack = 0;
    std::vector<int> got;
    std::vector<int> ends;
    auto step = [&](Lv lv, int cfg_we) {
        top->pad_p = lv.p; top->pad_n = lv.n; top->pad_r = lv.r;
        top->cfg_we = cfg_we; top->cfg_val = o.cfg; top->t_period = o.T;
        top->rx_ack = ack;
        top->clk = 0; top->eval();
        if (fdump) fprintf(fdump, "%x\n", (cfg_we << 3) | (lv.r << 2) | (lv.n << 1) | lv.p);
        // what a SERRX completing in this cycle reads
        if (ack) {
            if (top->rx_valid) { got.push_back(top->rd_rx & 0xFF); if (flog) fprintf(flog, "%ld B %02x\n", cyc, top->rd_rx & 0xFF); }
            else if (top->rx_end) { ends.push_back(top->rd_rx); if (flog) fprintf(flog, "%ld E %04x\n", cyc, top->rd_rx); }
        }
        top->clk = 1; top->eval();
        ack = (top->rx_valid || top->rx_end) ? 1 : 0;
        cyc++;
    };

    const Lv idle = eth ? Lv{0, 0, 0} : Lv{0, 1, 0};     // 10BASE-T: comparator low; USB low speed: J
    top->rst_n = 0;
    for (int i = 0; i < 4; i++) step(idle, 0);
    top->rst_n = 1;
    for (int i = 0; i < 4; i++) step(idle, 0);

    int fail = 0, first_fail = -1;
    std::string first_why;
    for (int f = 0; f < o.frames; f++) {
        std::mt19937 rng(o.seed * 1000003u + (unsigned)f);
        auto u01 = [](std::mt19937& g) { return canon(g); };
        Gauss nd;
        // ---- the bytes and the symbols ----
        std::vector<int> expect;
        std::vector<Lv> sym;
        int want_mask = 0, want_val = 0;       // status bits that must match
        if (eth) {
            std::vector<int> body;
            for (int i = 0; i < o.len - 4; i++) body.push_back(o.ones ? 0xFF : (int)(rng() & 0xFF));
            uint32_t c = crc32_ieee(body);
            for (int i = 0; i < 4; i++) body.push_back((c >> (8 * i)) & 0xFF);
            expect = body;
            std::vector<int> all(7, 0x55);
            all.push_back(0xD5);
            all.insert(all.end(), body.begin(), body.end());
            for (int b : all)
                for (int i = 0; i < 8; i++) {
                    int bit = (b >> i) & 1;                 // a 1 is low then high (FACTS E2)
                    // the same level on R (pin 11, tile 0: 15.9 a) and on P (uio0, which
                    // the Manchester receiver of tiles 1 and 2 reads)
                    unsigned char h0 = bit ? 0 : 1, h1 = bit ? 1 : 0;
                    sym.push_back(Lv{h0, 0, h0});
                    sym.push_back(Lv{h1, 0, h1});
                }
            for (int i = 0; i < 6; i++) sym.push_back(Lv{1, 0, 1});   // start of idle: 3 bit times positive
            want_mask = 0x3C0; want_val = 0x040;            // rx_cok, no overrun / stuffing / framing error
        } else {
            std::vector<int> pkt;
            if (o.kind == "data") {
                pkt.push_back((rng() & 1) ? 0xC3 : 0x4B);   // DATA0 / DATA1
                std::vector<int> d;
                for (int i = 0; i < o.len; i++) d.push_back(o.ones ? 0xFF : (int)(rng() & 0xFF));
                uint16_t c = crc16_usb(d);
                pkt.insert(pkt.end(), d.begin(), d.end());
                pkt.push_back(c & 0xFF); pkt.push_back(c >> 8);
                want_mask = 0x3C0; want_val = 0x040;        // CRC-16 good
            } else if (o.kind == "token") {
                static const int pids[3] = {0x2D, 0x69, 0xE1};   // SETUP, IN, OUT
                pkt.push_back(pids[rng() % 3]);
                int v = o.ones ? 0x7FF : (int)(rng() & 0x7FF);
                int w = v | (crc5_usb(v) << 11);
                pkt.push_back(w & 0xFF); pkt.push_back(w >> 8);
                want_mask = 0x3A0; want_val = 0x020;        // CRC-5 good
            } else {                                        // handshake
                static const int pids[3] = {0xD2, 0x5A, 0x1E};   // ACK, NAK, STALL
                pkt.push_back(pids[rng() % 3]);
                want_mask = 0x380; want_val = 0x000;
            }
            expect = pkt;
            std::vector<int> bits = {0, 0, 0, 0, 0, 0, 0, 1};    // SYNC, KJKJKJKK
            for (int b : pkt) for (int i = 0; i < 8; i++) bits.push_back((b >> i) & 1);
            int ones = 0, k = 0;                              // k: 0 = J, 1 = K
            for (int b : bits) {
                if (!b) k ^= 1;
                sym.push_back(Lv{(unsigned char)k, (unsigned char)(k ^ 1), 0});
                ones = b ? ones + 1 : 0;
                if (ones == 6) {                             // stuffed zero (FACTS U5)
                    k ^= 1;
                    sym.push_back(Lv{(unsigned char)k, (unsigned char)(k ^ 1), 0});
                    ones = 0;
                }
            }
            sym.push_back(Lv{0, 0, 0}); sym.push_back(Lv{0, 0, 0});   // EOP: SE0 for two bit times (FACTS U6)
            sym.push_back(Lv{0, 1, 0});                               // then J
        }
        // ---- the edges, displaced ----
        const int lead = eth ? 30 : 3 * o.T;
        const double ph = (o.phase >= 0) ? o.phase : u01(rng);
        const double t0 = (lead + ph) * Tc;
        std::vector<Ev> ev;
        Lv prev = idle;
        double tprev = -1e9;
        int nedge = 0;
        const int altsign = (rng() & 1) ? 1 : -1;
        for (size_t k = 0; k <= sym.size(); k++) {
            Lv cur = (k < sym.size()) ? sym[k] : idle;
            if (cur.p == prev.p && cur.n == prev.n && cur.r == prev.r) continue;
            int dnew = cur.p, dold = prev.p;
            bool rising = (dnew != dold) ? (dnew > dold) : (cur.n > prev.n);
            double d = 0;
            if (o.uni != 0) d += o.uni * (2.0 * u01(rng) - 1.0);
            if (o.bin != 0) d += (rng() & 1) ? o.bin : -o.bin;
            if (o.gauss != 0) d += o.gauss * nd(rng);
            if (o.dcd != 0) d += rising ? o.dcd / 2 : -o.dcd / 2;
            if (o.alt != 0) d += ((nedge & 1) ? -1 : 1) * altsign * o.alt;
            if (o.pair != 0) d += ((nedge & 2) ? -1 : 1) * altsign * o.pair;
            double t = t0 + k * U + d;
            if (t < tprev + 0.01) t = tprev + 0.01;          // edges never cross
            ev.push_back(Ev{t, cur});
            prev = cur; tprev = t; nedge++;
        }
        // ---- run ----
        got.clear(); ends.clear();
        long c0 = cyc;
        step(idle, 1);                                       // SERCFG
        c0 = cyc;
        const long ncyc = (long)std::ceil(tprev / Tc) + (eth ? 60 : 12 * o.T);
        size_t ei = 0;
        Lv lv = idle;
        for (long c = 0; c < ncyc; c++) {
            double t = c * Tc;
            while (ei < ev.size() && ev[ei].t <= t) lv = ev[ei++].lv;
            step(lv, 0);
        }
        (void)c0;
        // ---- verdict ----
        std::string why;
        if (got != expect) {
            char b[96];
            size_t i = 0;
            while (i < got.size() && i < expect.size() && got[i] == expect[i]) i++;
            snprintf(b, sizeof b, "bytes differ at %zu (got %zu of %zu)", i, got.size(), expect.size());
            why = b;
        } else if (ends.size() != 1) {
            why = "frame ends: " + std::to_string(ends.size());
        } else if ((ends[0] & want_mask) != want_val) {
            char b[64];
            snprintf(b, sizeof b, "status %04x", ends[0]);
            why = b;
        }
        if (!why.empty()) {
            fail++;
            if (first_fail < 0) { first_fail = f; first_why = why; }
            if (o.verbose > 1) printf("  frame %d: %s\n", f, why.c_str());
        }
    }
    printf("frames=%d fail=%d", o.frames, fail);
    if (fail && o.verbose) printf(" first=%d (%s)", first_fail, first_why.c_str());
    printf("\n");
    if (fdump) fclose(fdump);
    if (flog) fclose(flog);
    top->final();
    delete top;
    return 0;
}
