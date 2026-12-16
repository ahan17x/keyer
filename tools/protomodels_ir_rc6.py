"""An independent model of the far side of an RC-6 mode 0 link: the receiver.

Written from the sources in facts.md (K1.x), not from sigrok's decoder and
not from any firmware. Two parts:

- `receive(edges, clk_hz)`: an RC-6 mode 0 receiver on the demodulated
  envelope (active high: 1 = carrier on, a "mark"). It measures every mark
  and space in units of t (16 carrier periods, K1.3), expands them into
  half-bit cells and reads the header (leader 6t + 2t, start bit "1", mode
  bits, trailer bit of 2t + 2t carrying the toggle) and the 16 data bits
  (address then command, most significant bit first).
- `demodulate(edges, clk_hz)`: what an IR receiver module does with the
  modulated LED drive: a burst of carrier pulses becomes one mark. The
  result goes through `receive` like the envelope.

Times are in cycles of `clk_hz`; an edge list is [(cycle, level), ...] with
the level from the first entry on (proto_judge.Rig.edges).
"""

CARRIER_HZ = 36_000                     # K1.2
T_S = 16 / CARRIER_HZ                   # K1.3: 1t = 16 carrier periods = 444.4 us
SIGNAL_FREE_T = 6                       # K1.9


class RC6Error(Exception):
    pass


def t_cycles(clk_hz):
    return T_S * clk_hz


def runs(edges, t_end=None):
    """[(start, length, level)] of an edge list; the last run is dropped
    unless t_end is given."""
    out = []
    for (c0, v), (c1, _) in zip(edges, edges[1:]):
        if c1 > c0:
            out.append((c0, c1 - c0, v))
    if t_end is not None and edges and t_end > edges[-1][0]:
        out.append((edges[-1][0], t_end - edges[-1][0], edges[-1][1]))
    # merge runs of the same level (an edge list may repeat a level)
    merged = []
    for r in out:
        if merged and merged[-1][2] == r[2]:
            s, n, v = merged[-1]
            merged[-1] = (s, n + r[1], v)
        else:
            merged.append(r)
    return merged


def units(length, t, tol):
    """The whole number of t a run is, or None when it is more than tol
    (a fraction) away from every whole number."""
    n = int(round(length / t))
    if n < 1 or abs(length - n * t) > tol * n * t:
        return None
    return n


def receive(edges, clk_hz, t_end=None, tol=0.10):
    """Decode RC-6 mode 0 frames from an active-high envelope.

    Returns (frames, problems). A frame is a dict with keys mode, toggle,
    address, command, start (cycle of the leader's rising edge), end (cycle
    at which the last half-bit ends) and cells (the 44 half-unit levels after
    the leader). Problems are strings: a leader that is not followed by a
    valid frame, a width that is not a whole number of t, a bad start bit, a
    mode other than 0, a frame followed by less than the signal-free time.
    """
    t = t_cycles(clk_hz)
    rs = runs(edges, t_end)
    frames, problems = [], []
    i = 0
    while i < len(rs):
        s, n, v = rs[i]
        # a leader: a mark of 6t followed by a space of 2t
        if not (v == 1 and units(n, t, tol) == 6 and i + 1 < len(rs)
                and rs[i + 1][2] == 0 and units(rs[i + 1][1], t, tol) == 2):
            if v == 1:
                problems.append("mark of %.1f us at cycle %d is not part of a frame" % (n / clk_hz * 1e6, s))
            i += 1
            continue
        start = s
        cells = []
        j = i + 2
        bad = None
        while len(cells) < 44 and j < len(rs):
            c0, length, lv = rs[j]
            u = units(length, t, tol)
            if u is None:
                # the space after the frame is long; it only has to cover what is left
                if lv == 0 and length > (44 - len(cells)) * t:
                    u = 44 - len(cells)
                else:
                    bad = "run of %.1f us (level %d) at cycle %d is not a whole number of t" % (
                        length / clk_hz * 1e6, lv, c0)
                    break
            cells.extend([lv] * u)
            j += 1
        if bad is None and len(cells) < 44 and j >= len(rs) and edges[-1][1] == 0:
            # the recording ended in the space after the frame: it fills the frame
            cells.extend([0] * (44 - len(cells)))
        if bad:
            problems.append("frame at cycle %d: %s" % (start, bad))
            i = j if j > i else i + 1
            continue
        frame, why = cells_to_frame(cells[:44])
        if why:
            problems.append("frame at cycle %d: %s" % (start, why))
            i = j
            continue
        frame["start"] = start
        frame["end"] = int(round(start + (8 + 44) * t))
        frame["cells"] = cells[:44]
        frames.append(frame)
        # anything past the 44 cells that is still a mark means the frame ran on
        extra = cells[44:]
        if any(extra):
            problems.append("frame at cycle %d: a mark follows the last data bit" % start)
        i = j
    # the signal-free time between frames
    for a, b in zip(frames, frames[1:]):
        if b["start"] - a["end"] < SIGNAL_FREE_T * t * (1 - tol):
            problems.append("frame at cycle %d starts %.2ft after the previous frame (signal-free time %dt)"
                            % (b["start"], (b["start"] - a["end"]) / t, SIGNAL_FREE_T))
    return frames, problems


def cells_to_frame(c):
    """The 44 half-t cells after the leader -> (frame, problem)."""
    def bit(k):                         # normal bit k (0-based cell pair index into c)
        a, b = c[k], c[k + 1]
        if a == b:
            return None
        return 1 if a == 1 else 0       # K1.5: "1" = mark then space
    sb = bit(0)
    if sb != 1:
        return None, "start bit is not 1 (cells %s)" % c[0:2]
    mode_bits = [bit(2), bit(4), bit(6)]
    if None in mode_bits:
        return None, "mode bits are not bi-phase (cells %s)" % c[2:8]
    mode = mode_bits[0] << 2 | mode_bits[1] << 1 | mode_bits[2]
    tr = c[8:12]
    if tr not in ([1, 1, 0, 0], [0, 0, 1, 1]):
        return None, "trailer bit is not 2t + 2t (cells %s)" % tr
    toggle = 1 if tr[0] == 1 else 0
    data = []
    for k in range(16):
        b = bit(12 + 2 * k)
        if b is None:
            return None, "data bit %d is not bi-phase (cells %s)" % (k, c[12 + 2 * k:14 + 2 * k])
        data.append(b)
    if mode != 0:
        return None, "mode %d, not 0" % mode
    addr = sum(b << (7 - i) for i, b in enumerate(data[:8]))
    cmd = sum(b << (7 - i) for i, b in enumerate(data[8:]))
    return dict(mode=mode, toggle=toggle, address=addr, command=cmd), None


def demodulate(edges, clk_hz, t_end=None):
    """The envelope an IR receiver module would see in a modulated drive:
    rising edges closer than 1.5 carrier periods belong to one burst; a
    burst is a mark from its first rising edge to one carrier period after
    its last. Returns an active-high edge list."""
    period = clk_hz / CARRIER_HZ
    rises = [c for (c, v), (_, pv) in zip(edges[1:], edges) if v == 1 and pv == 0]
    if edges and edges[0][1] == 1:
        rises.insert(0, edges[0][0])
    out = [(0, 0)]
    k = 0
    while k < len(rises):
        j = k
        while j + 1 < len(rises) and rises[j + 1] - rises[j] < 1.5 * period:
            j += 1
        a, b = rises[k], int(round(rises[j] + period))
        if a <= out[-1][0]:
            a = out[-1][0] + 1
        out.append((a, 1))
        out.append((b, 0))
        k = j + 1
    return out
