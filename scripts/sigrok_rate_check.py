#!/usr/bin/env python3
"""Does sigrok's CAN decoder still read a wire sampled as the AD3 samples it?

    KEYER_SIGROK_DIR=DIR make -C test COCOTB_TEST_MODULES=test_keyer_n \\
        COCOTB_TEST_FILTER=test_n_can_two_tiles_lockstep          # writes DIR/can_pair.vcd
    python3 scripts/sigrok_rate_check.py DIR/can_pair.vcd [RATE_HZ ...]

Takes the simulated CAN wire (1 ns resolution), moves every edge to the next
sample of a capture at RATE_HZ (four sampling phases each), writes the VCD the
bench writes (tools/ad3_capture.write_vcd) and decodes it with the arguments
of docs/BENCH.md 5.5. Prints, per rate and phase, the identifiers, data bytes,
ACKs and warnings; exits 1 unless every case decodes 0x244 01 02 03 and 0x245
AA, both ACKed, with no warning. BUGS 101: 2026-12-16 all of 4, 2, 1 and 0.5
MS/s pass; the bench records at 500 kS/s (half the Record-mode streaming
rate, FACTS M15)."""
import math, os, re, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import ad3_capture as ad3

ARGS = ["-P", "can:can_rx=dio0:nominal_bitrate=250000:sample_point=87.5", "-A", "can=id:data:ack-slot:warnings"]


def main(argv):
    src, rates = argv[0], [float(r) for r in argv[1:]] or [4e6, 2e6, 1e6, 500e3]
    edges, t = [], 0
    for line in open(src):
        line = line.strip()
        if line.startswith("#"):
            t = int(line[1:])
        elif len(line) == 2 and line[0] in "01":
            edges.append((t, int(line[0])))
    t_end = t + 100000
    ok = True
    with tempfile.TemporaryDirectory() as d:
        for rate in rates:
            per = 1e9 / rate
            for ph in (0, 0.25, 0.5, 0.75):
                q = []
                for tt, v in edges:
                    ts = int(round(ph * per + math.ceil((tt - ph * per) / per) * per))
                    if q and q[-1][0] == ts:
                        q[-1] = (ts, v)
                    else:
                        q.append((ts, v))
                vcd = os.path.join(d, "q.vcd")
                ad3.write_vcd(vcd, t_end, {0: q})
                o = subprocess.run(["sigrok-cli", "-i", vcd] + ARGS, capture_output=True, text=True).stdout
                ids = re.findall(r"Identifier: \d+ \(0x([0-9a-f]+)\)", o)
                data = re.findall(r"Data byte \d+: 0x([0-9a-f]+)", o)
                acks, warn = o.count("ACK slot: ACK"), sum("arning" in l for l in o.splitlines())
                good = ids == ["244", "245"] and data == ["01", "02", "03", "aa"] and acks == 2 and warn == 0
                ok &= good
                print("%5.2f MS/s phase %.2f: ids %s data %s acks %d warnings %d %s" % (
                    rate / 1e6, ph, ",".join(ids), ",".join(data), acks, warn, "ok" if good else "WRONG"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
