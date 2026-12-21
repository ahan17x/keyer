"""Draw an AD3 recording (a WaveForms CSV or a VCD) as an SVG timing
diagram, for the screen beside the terminal in a filmed run (docs/VIDEO.md).
No plotting library: the SVG is written by hand.

    python3 tools/trace_svg.py CAPTURE -o OUT.svg --ch 6=uo5 --ch 3=clean --ch 5=flipped
        [--from-edge 3] [--at-us T] [--span-us W] [--diff 3,5]

--from-edge CH: times count from the first edge on channel CH (default:
the first channel). --at-us T and --span-us W: the window, W wide and
centred T microseconds after that edge (default: the whole recording).
--diff A,B: shades in red where channels A and B differ (the flipped bit
of docs/BENCH.md 8.5). Then, for example, `open OUT.svg`.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ad3_capture  # noqa: E402

ROW_H, ROW_GAP, LEFT, RIGHT, TOP, WIDTH = 46, 22, 150, 30, 50, 1600


def level_at(edges, t):
    v = edges[0][1]
    for c, x in edges:
        if c > t:
            break
        v = x
    return v


def clip(edges, t0, t1):
    """The edges inside [t0, t1] with the level at t0 first."""
    out = [(t0, level_at(edges, t0))]
    out += [(t, v) for t, v in edges if t0 < t < t1]
    return out


def diff_spans(a, b, t0, t1):
    ts = sorted({t0} | {t for t, _ in a + b if t0 < t < t1})
    spans, start = [], None
    for t in ts:
        d = level_at(a, t) != level_at(b, t)
        if d and start is None:
            start = t
        elif not d and start is not None:
            spans.append((start, t))
            start = None
    if start is not None:
        spans.append((start, t1))
    return spans


def svg(rows, t0, t1, spans, title):
    plot_w = WIDTH - LEFT - RIGHT
    h = TOP + len(rows) * (ROW_H + ROW_GAP) + 40
    x = lambda t: LEFT + (t - t0) / (t1 - t0) * plot_w  # noqa: E731
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'font-family="Helvetica, Arial, sans-serif">' % (WIDTH, h, WIDTH, h),
           '<rect width="100%" height="100%" fill="#111"/>',
           '<text x="%d" y="30" fill="#ddd" font-size="20">%s</text>' % (LEFT, title)]
    for s0, s1 in spans:
        out.append('<rect x="%.1f" y="%d" width="%.1f" height="%d" fill="#d33" fill-opacity="0.35"/>'
                   % (x(s0), TOP - 8, max(1.5, x(s1) - x(s0)), len(rows) * (ROW_H + ROW_GAP)))
    for i, (label, edges) in enumerate(rows):
        y_hi = TOP + i * (ROW_H + ROW_GAP)
        y_lo = y_hi + ROW_H
        out.append('<text x="%d" y="%d" fill="#ddd" font-size="18" text-anchor="end">%s</text>'
                   % (LEFT - 14, y_hi + ROW_H // 2 + 6, label))
        pts, y_prev = [], None
        for t, v in clip(edges, t0, t1):
            y = y_hi if v else y_lo
            if y_prev is not None:
                pts.append("%.1f,%d" % (x(t), y_prev))
            pts.append("%.1f,%d" % (x(t), y))
            y_prev = y
        pts.append("%.1f,%d" % (x(t1), y_prev))
        out.append('<polyline points="%s" fill="none" stroke="#4cf" stroke-width="2"/>' % " ".join(pts))
    us = (t1 - t0) / 1e3
    out.append('<text x="%d" y="%d" fill="#999" font-size="15">%.1f us across</text>' % (LEFT, h - 14, us))
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("capture")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--ch", action="append", required=True, help="CH=label, in drawing order")
    ap.add_argument("--from-edge")
    ap.add_argument("--at-us", type=float)
    ap.add_argument("--span-us", type=float)
    ap.add_argument("--diff")
    ap.add_argument("--title", default="")
    a = ap.parse_args(argv)
    t_end, sigs = ad3_capture.read_capture(a.capture)
    chans = [c.split("=", 1) if "=" in c else (c, "DIO " + c) for c in a.ch]
    edges = {ch: ad3_capture.signal(sigs, ch) for ch, _ in chans}
    ref = a.from_edge or chans[0][0]
    e = edges.get(ref) or ad3_capture.signal(sigs, ref)
    t_ref = e[1][0] if len(e) > 1 else e[0][0]
    if a.at_us is not None and a.span_us:
        t0 = t_ref + (a.at_us - a.span_us / 2) * 1e3
        t1 = t0 + a.span_us * 1e3
    else:
        t0, t1 = 0.0, float(t_end)
    spans = []
    if a.diff:
        p, q = a.diff.split(",")
        spans = diff_spans(edges.get(p) or ad3_capture.signal(sigs, p),
                           edges.get(q) or ad3_capture.signal(sigs, q), t0, t1)
    with open(a.output, "w") as f:
        f.write(svg([(lab, edges[ch]) for ch, lab in chans], t0, t1, spans,
                    a.title or os.path.basename(a.capture)))
    print("wrote %s: %.1f us, %d differing span(s)%s" % (
        a.output, (t1 - t0) / 1e3, len(spans),
        "".join(" at %.1f us for %.1f us" % ((s0 - t_ref) / 1e3, (s1 - s0) / 1e3) for s0, s1 in spans[:3])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
