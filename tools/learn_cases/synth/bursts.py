"""For the made-up carrier speakers whose runs of several messages do not
fit the capture memory: a judge that reads the wave as a receiver would
(bursts of a carrier and the pauses between them), so that a program with
the right frames and another pause between frames passes."""


def bursts(edges, period):
    """[(start cycle, carrier periods, cycles of quiet after it)] of a pin
    that idles low and sends trains of pulses one `period` apart."""
    rises = [t for (t, v), (_, w) in zip(edges[1:], edges) if v == 1 and w == 0]
    out = []
    for t in rises:
        if out and t - out[-1][1] <= period + period // 2:
            out[-1][1] = t
        else:
            out.append([t, t])
    res = []
    for k, (t0, last) in enumerate(out):
        nxt = out[k + 1][0] if k + 1 < len(out) else None
        res.append((t0, int(round((last - t0) / float(period))) + 1, None if nxt is None else (nxt - last) / float(period) - 1))
    return res


def frames(edges, period, pause):
    """The trains split into frames wherever the quiet is longer than
    `pause` carrier periods: lists of (periods, periods of quiet after)."""
    out = [[]]
    for _, n, q in bursts(edges, period):
        out[-1].append((n, q))
        if q is not None and q > pause:
            out[-1][-1] = (n, None)
            out.append([])
    return [f for f in out if f]


def near(x, want, slack=0.2):
    return x is not None and abs(x - want) <= slack * want + 1
