"""The far side of Keyer's TDM audio line: a TDM receiver, written from the
sources in facts.md (K4.1 to K4.6, K4.12), not from sigrok's decoder.

It behaves like a TDM slave input port set up the way TASK.md asks (the
TAS2562's defaults apart from the frame start polarity): FSYNC and DATA are
captured on the rising edge of BCLK (K4.4); a frame starts at a rising edge
where FSYNC is 1 after it was 0 at the previous rising edge (low to high,
K4.5); slot 0 starts one BCLK after that edge (offset 1, K4.2); the slots
follow in order, most significant bit first (K4.1, K4.12).

    rx = receive(bclk_edges, fsync_edges, data_edges, slots=4, bits=16)
    rx.frames    # [(start_cycle, (s0, s1, s2, s3)), ...] complete frames
    rx.errors    # ["...", ...] frames cut short, or a frame period other than `ratio`
    rx.partial   # the bits of a frame the recording ended inside
    rx.rises     # the cycles of the rising edges of BCLK

Edge lists are proto_judge's: [(cycle, level), ...], the level from the
first entry on. A level is read as it was just before the rising edge
(changes at the same cycle do not count), the way a receiver with a setup time sees it.
"""

import bisect
import collections

Reception = collections.namedtuple("Reception", "frames errors partial rises")


def rising_edges(edges):
    """Cycles of the 0 -> 1 changes of an edge list."""
    return [c for (c, v), (_, p) in zip(edges[1:], edges) if v == 1 and p == 0]


def receive(bclk, fsync, data, slots=4, bits=16, offset=1, ratio=None):
    """Receive a recording. `offset` (0 or 1) is the number of BCLK cycles
    from the rising edge that sees FSYNC rise to the one that carries slot
    0's MSB; `ratio` the BCLK cycles from one frame start to the next
    (slots * bits by default: no idle bit clocks)."""
    if offset not in (0, 1):
        raise ValueError("offset 0 or 1")
    ratio = ratio or slots * bits
    rises = rising_edges(bclk)
    fs_cs = [c for c, _ in fsync]
    d_cs = [c for c, _ in data]

    def lv(edges, cs, c):
        i = bisect.bisect_left(cs, c) - 1
        return edges[max(i, 0)][1]

    n = slots * bits
    frames, errors = [], []
    cur = None            # bits of the frame being received, None before the first FSYNC
    skip = 0              # rising edges still to skip before slot 0
    start = None          # cycle of the rising edge that started the frame
    since = 0             # rising edges since that one
    last_fs = 0
    for c in rises:
        f = lv(fsync, fs_cs, c)
        d = lv(data, d_cs, c)
        since += 1
        if cur is not None:
            if skip:
                skip -= 1
            elif len(cur) < n:
                cur.append(d)
                if len(cur) == n:
                    v = []
                    for s in range(slots):
                        w = 0
                        for b in cur[s * bits:(s + 1) * bits]:
                            w = (w << 1) | b
                        v.append(w)
                    frames.append((start, tuple(v)))
        if f == 1 and last_fs == 0:
            if cur is not None:
                if len(cur) < n:
                    errors.append("frame at cycle %d cut short after %d of %d bits by FSYNC at %d"
                                  % (start, len(cur), n, c))
                elif since != ratio:
                    errors.append("frame at cycle %d: next FSYNC %d bit clocks later, not %d"
                                  % (start, since, ratio))
            start, since, skip = c, 0, max(offset - 1, 0)
            cur = [d] if offset == 0 else []
        last_fs = f
    partial = cur if (cur is not None and len(cur) < n) else []
    return Reception(frames, errors, partial, rises)
