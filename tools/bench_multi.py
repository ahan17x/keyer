"""Two bench runs on a Keyer-N chip (SEMANTICS 16): the song on one tile
while the other tiles work, every tile driven from one host process over
one transport (the board's bridge allows one process on the port).

    python3 tools/bench_multi.py n3 --serial PORT [--clock HZ] SONG.mid --plan-out PLAN.json [--seconds 30]
    python3 tools/bench_multi.py n2 --serial PORT [--clock HZ] SONG.mid --plan-out PLAN.json [--seconds 30]

--clock is the chip's clock (keyerhost.CLOCK_HZ, 60 MHz, by default; the
Tang Primer 25K build runs at 50 MHz: --clock 50e6). Every firmware is
built for it. --seconds plans only the first S seconds of the song
(song.first_seconds); the plan goes to --plan-out for `song.py check`.

n3 (three tiles): tile 0 first draws text on the OLED (fw/i2c_master.s);
then tiles 0 and 1 run fw/can.s on one CAN wire (uio0, the wired-AND of
both, as can_host.pair) and tile 2 plays the song (fw/song.s: MIDI uo3,
buzzer uo4, the stick uo2). All three start in one CTRL write. While the
song is fed, each CAN tile is given one frame a second (0x244 from tile
0, 0x245 from tile 1, the data a one-byte counter) and both tiles'
outboxes are read. Ends with `n3 OK` when the song raised no flag, every
frame was sent once (OUTBOX1 0x01; 0x02, a lost arbitration and a retry,
is allowed) and both tiles recorded every frame, each ok, in each
sender's order, none missing.

n2 (two tiles): tile 0 plays the song (MIDI uo3, buzzer uo4); tile 1 owns
the OLED (uio2, uio3) and the stick (uo2). During the song tile 1 first
draws text on the OLED, then is reloaded with fw/ws2812.s and changes the
stick's colour every 2 s until the song ends. Ends with `n2 OK` when the
song raised no flag, every OLED write was ACKed and every stick frame
went out whole (status 0x00).

How the other tiles' work shares the song's round trips. song.SongFeed
makes the song loop of song.play; each loop is one batch, one round trip
of the bridge (about 6 ms). The other tiles' ops ride at the end of that
batch, each group behind its own CORESEL write, and the batch ends with a
CORESEL write that selects the song's tile again, so the song's own ops,
at the front of the next batch, need none. The host here is a KeyerHost
with no core (keyerhost.CoreSelect would put its own CORESEL write before
every op). A batch never grows past song.BATCH_MAX request bytes (48, the
bridge's window and the size FEED_TX_MAX was measured with): extra work
waits for a loop with room. So the song loop makes exactly as many round
trips as the song alone would.

What the bridge allows. fw/ws2812.s takes the bytes of a frame from its
inbox at about one per 10 us, and the bridge delivers about one per 87 us
(115,200 baud), so a frame has to be in the inbox whole before the
thread reads it: the 16-byte inbox holds a frame of 14 bytes, the count
and 4 LEDs. So n2 lights LEDs 0 to 3 (the other four keep what they
showed), and each frame is written with thread 0 stopped (CTRL 0, the
frame, CTRL 1, in one batch).

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bench  # noqa: E402
import can_host  # noqa: E402
import keyerhost as kh  # noqa: E402
import song  # noqa: E402

CAN_IDS = (0x244, 0x245)            # tile 0, tile 1 (as can_host.main)
STICK_COLOURS = [(0, 8, 0), (8, 0, 0), (0, 0, 8), (6, 6, 0), (0, 6, 6), (6, 0, 6)]   # GRB, dim
STICK_LEDS = 4                      # 2 + 12 bytes: the frame fits the inbox whole (module docstring)
OLED_N3 = "KEYER X3\nCAN TILES 0 1\nSONG TILE 2"
OLED_N2 = "KEYER X2\nSONG TILE 0\nOLED LEDS TILE 1"
op_bytes = song.op_bytes


def sel(mask):
    return ("w", kh.R_CORESEL, [mask])


class CountingTransport:
    """A keyerhost transport that counts round trips: each xfer() and each
    xfer_batch() is one. It always offers xfer_batch (one after the other
    on a transport without one, such as the Keyer-N model's), so a
    KeyerHost.batch() through it is one round trip whatever is inside."""

    def __init__(self, inner):
        self.inner = inner
        self.round_trips = 0
        self.batches = 0
        self.clock_hz = getattr(inner, "clock_hz", kh.CLOCK_HZ)

    async def xfer(self, cmd, data):
        self.round_trips += 1
        return await self.inner.xfer(cmd, data)

    async def xfer_batch(self, ops):
        self.round_trips += 1
        self.batches += 1
        if hasattr(self.inner, "xfer_batch"):
            return await self.inner.xfer_batch(ops)
        return [await self.inner.xfer(c, d) for c, d in ops]

    async def idle(self, cycles):
        await self.inner.idle(cycles)

    async def reset(self):
        await self.inner.reset()


class Extras:
    """Work for other tiles, carried in the song loop's batches. A subclass
    gives groups(now, budget): [(ops, handler)], each group's ops starting
    with the CORESEL write of its tile, all of them together at most
    `budget` request bytes; handler(results) takes the group's results.
    ops() appends the CORESEL write back to the song's tile (`home`)."""

    def __init__(self, home):
        self.home = home
        self.pending = []
        self.used = 0                 # batches that carried some

    def groups(self, now, budget):
        return []

    def ops(self, room, now):
        self.pending = []
        out = []
        for ops, handler in self.groups(now, room - op_bytes([sel(self.home)])):
            out += ops
            self.pending.append((len(ops), handler))
        if out:
            out.append(sel(self.home))
            self.used += 1
            assert op_bytes(out) <= room, "extras past the room they were given"
        return out

    def take(self, res):
        i = 0
        for n, handler in self.pending:
            handler(res[i:i + n])
            i += n
        self.pending = []


class CanTraffic(Extras):
    """One frame a `period` to each CAN tile, the outboxes read at least
    every `poll` seconds (every poll / 4 while a frame is on its way).

    A frame is pushed only when every frame before it has been recorded
    by both tiles and read out, so the bus carries one frame at a time and
    the records are in push order (the first two, pushed before the start,
    arbitrate: 0x244 wins, which is also their push order), and an outbox
    never holds more than two records (16 bytes, its depth, with one data
    byte). A tile whose frame is due waits for the frame before it."""

    def __init__(self, home, tiles=(0, 1), period=1.0, poll=0.25):
        Extras.__init__(self, home)
        self.tiles, self.period, self.poll = tiles, period, poll
        self.active = True
        self.count = {k: 0 for k in tiles}
        self.pushed = {k: [] for k in tiles}       # data bytes, in push order
        self.order = []                            # (id, data) of every frame, in push order
        self.lv = {k: [0, 0, 0, 0] for k in tiles}
        self.rx = {k: [] for k in tiles}
        self.tx = {k: [] for k in tiles}
        self.due = {k: period for k in tiles}
        self.last_poll = {k: 0.0 for k in tiles}
        self.wait = 0.0                            # the longest a due push waited

    def frame(self, k):
        """The next frame of tile k (counted as pushed)."""
        self.count[k] += 1
        data = bytes([self.count[k] & 0xFF])
        ident = CAN_IDS[self.tiles.index(k)]
        self.pushed[k].append(data)
        self.order.append((ident, data))
        return can_host.pack_frame(ident, data)

    def recorded(self, k):
        return len(can_host.parse_records(self.rx[k])[0])

    def in_flight(self):
        return any(self.recorded(k) < len(self.order) for k in self.tiles)

    def _handler(self, k, ops):
        def take(res):
            for (op, reg, _), got in zip(ops, res):
                if op != "r":
                    continue
                if reg == kh.R_OUTBOX0:
                    self.rx[k] += got
                elif reg == kh.R_OUTBOX1:
                    self.tx[k] += got
                elif reg == kh.R_LEVELS:
                    self.lv[k] = list(got)
        return take

    def tile_ops(self, k, push, budget):
        """CORESEL, the push if any, as much of both outboxes as fits, the
        levels; None if that does not fit in budget."""
        lv = self.lv[k]
        ops = [sel(1 << k)] + ([("w", kh.R_INBOX1, push)] if push is not None else [])
        room = budget - op_bytes(ops) - op_bytes([("r", kh.R_LEVELS, 4)])
        for reg, n in ((kh.R_OUTBOX1, lv[3]), (kh.R_OUTBOX0, lv[1])):
            n = min(n, room - 4)
            if n > 0:
                ops.append(("r", reg, n))
                room -= 4 + n
        ops.append(("r", kh.R_LEVELS, 4))
        return ops if op_bytes(ops) <= budget else None

    def groups(self, now, budget):
        out = []
        flying = self.in_flight()
        may_push = self.active and not flying and not any(self.lv[j][1] for j in self.tiles)
        for k in sorted(self.tiles, key=lambda j: self.due[j]):     # the push due first goes first
            want = (may_push and now >= self.due[k]
                    and kh.FIFO_DEPTH - self.lv[k][2] >= can_host.FRAME_BYTES)
            busy = flying or self.lv[k][1] or self.lv[k][3]
            if not want and now - self.last_poll[k] < (self.poll / 4 if busy else self.poll):
                continue
            ops = self.tile_ops(k, [0] * can_host.FRAME_BYTES if want else None, budget)
            if ops is None and want:
                want = False
                ops = self.tile_ops(k, None, budget)
            if ops is None:
                continue
            if want:
                self.wait = max(self.wait, now - self.due[k])
                ops[1] = ("w", kh.R_INBOX1, self.frame(k))
                self.due[k] += self.period
                while self.due[k] <= now:          # a push that waited long does not bunch up
                    self.due[k] += self.period
                may_push = False
            budget -= op_bytes(ops)
            self.last_poll[k] = now
            out.append((ops, self._handler(k, ops)))
        return out

    def complete(self):
        """Every frame pushed has been sent, recorded by every tile and read out."""
        return (not self.in_flight()
                and all(self.tx[k].count(1) >= len(self.pushed[k]) for k in self.tiles))

    def verdict(self):
        """(ok, lines)."""
        ok, lines = True, []
        for i, k in enumerate(self.tiles):
            recs, rest = can_host.parse_records(self.rx[k])
            tx = self.tx[k]
            sent_once = tx.count(1) == len(self.pushed[k]) and all(b in (1, 2) for b in tx)
            lines.append("tile %d: %d frames of 0x%03X pushed, %d sent (OUTBOX1: %d x 01, %d x 02 = lost "
                         "arbitration, retried)%s"
                         % (k, len(self.pushed[k]), CAN_IDS[i], tx.count(1), tx.count(1), tx.count(2),
                            "" if sent_once else "  NOT ONCE EACH: %s" % " ".join("%02X" % b for b in tx)))
            lines.append("  %d records received:" % len(recs))
            for r in recs:
                lines.append("    id 0x%03X data %s %s" % (r["id"], r["data"].hex(" "), "ok" if r["ok"] else "ERROR"))
            if rest:
                lines.append("  %d bytes left over after the last record" % len(rest))
            got = [(r["id"], r["data"]) for r in recs]
            good = sent_once and not rest and all(r["ok"] for r in recs) and got == self.order
            if got != self.order:
                missing = [f for f in self.order if f not in got]
                lines.append("  tile %d: the records are not the %d frames in push order (missing %s)"
                             % (k, len(self.order), ["0x%03X %s" % (i_, d.hex()) for i_, d in missing]))
            ok &= good
        return ok, lines


class AuxTile(Extras):
    """n2's tile 1: the OLED stream (fw/i2c_master.s, already loaded and
    started), then a reload with fw/ws2812.s, then a stick frame every
    `period` seconds."""

    def __init__(self, home, k, stream, n_status, ws_words, ws_entry, period=2.0, poll=0.25,
                 colours=STICK_COLOURS, leds=STICK_LEDS):
        Extras.__init__(self, home)
        self.k, self.mask = k, 1 << k
        self.stream, self.n_status = list(stream), n_status
        self.sent = 0
        self.status = []
        self.lv = [0, 0, 0, 0]
        self.stat = 0
        self.phase = "oled"
        self.period, self.poll = period, poll
        self.colours, self.leds = colours, leds
        self.ws_data = []
        for w in ws_words:
            self.ws_data += [w & 0xFF, (w >> 8) & 0xFF]
        self.ws_entry = ws_entry
        self.reload_pos = None
        self.reload_loops = 0
        self.times = {}
        self.frames = []                    # (time, grb) pushed
        self.ws_status = []
        self.last_poll = 0.0
        self.due = None

    def prefill(self, n):
        """The first n bytes of the OLED stream, pushed before the start."""
        self.sent = min(n, len(self.stream))
        self.lv[0] = self.sent
        return self.stream[:self.sent]

    def stick_frame(self):
        g, r, b = self.colours[len(self.frames) % len(self.colours)]
        n = 3 * self.leds
        return [n & 0xFF, n >> 8] + [g, r, b] * self.leds, (g, r, b)

    def _take(self, ops):
        def take(res):
            for (op, reg, _), got in zip(ops, res):
                if op != "r":
                    continue
                if reg == kh.R_OUTBOX0:
                    (self.status if self.phase == "oled" else self.ws_status).extend(got)
                elif reg == kh.R_LEVELS:
                    self.lv = list(got)
                elif reg == kh.R_STAT:
                    self.stat = got[0]
            if (self.phase == "oled" and self.sent == len(self.stream) and len(self.status) >= self.n_status
                    and self.lv[0] == 0 and self.stat & 0x10):
                self.phase = "reload"         # all ACKed or not, the stream is done; the next loop reloads
        return take

    def groups(self, now, budget):
        ops = [sel(self.mask)]
        if self.phase == "oled":
            if self.lv[1]:
                ops.append(("r", kh.R_OUTBOX0, self.lv[1]))
            tail = [("r", kh.R_LEVELS, 4)]
            if self.sent == len(self.stream):    # all pushed: is the thread back waiting for a command?
                tail.insert(0, ("r", kh.R_STAT, 1))
            room = budget - op_bytes(ops + tail) - 4
            n = min(kh.FIFO_DEPTH - self.lv[0], len(self.stream) - self.sent, room)
            if n > 0:
                ops.append(("w", kh.R_INBOX0, self.stream[self.sent:self.sent + n]))
                self.sent += n
            ops += tail
            if op_bytes(ops) > budget:
                if n > 0:
                    self.sent -= n
                return []
            return [(ops, self._take(ops))]
        if self.phase == "reload":
            return self._reload(now, budget, ops)
        if self.phase == "start":             # the reload is done: the first frame starts the thread
            self.phase = "stick"
            self.times["reloaded"] = now
        if self.phase == "stick":
            return self._stick(now, budget, ops)
        return []

    def _reload(self, now, budget, ops):
        """Stop, the program in as many loops as it takes, soft reset and
        PC0, then the first frame and the start."""
        if self.reload_pos is None:
            first = [("w", kh.R_CTRL, [0]), ("w", kh.R_IMEM_ADDR, [0, 0])]
            if op_bytes(ops + first) + 6 > budget:
                return []
            ops += first
            self.reload_pos = 0
            self.times["reload"] = now
        while self.reload_pos < len(self.ws_data):
            room = budget - op_bytes(ops) - 4
            n = min(len(self.ws_data) - self.reload_pos, room - room % 2)
            if n < 2:
                break
            ops.append(("w", kh.R_IMEM_DATA, self.ws_data[self.reload_pos:self.reload_pos + n]))
            self.reload_pos += n
        if self.reload_pos >= len(self.ws_data):
            fin = [("w", kh.R_CTRL, [0x0C]), ("w", kh.R_PC0, [self.ws_entry, 0])]
            if op_bytes(ops + fin) <= budget:
                ops += fin
                self.phase = "start"
        if len(ops) == 1:
            return []
        self.reload_loops += 1
        return [(ops, self._take(ops))]

    def _stick(self, now, budget, ops):
        if self.due is None:                      # the first frame, right after the reload
            self.due = now
        idle = len(self.ws_status) == len(self.frames) and self.lv[0] == 0
        if now >= self.due and idle:
            data, grb = self.stick_frame()
            push = ([("w", kh.R_CTRL, [0])] if self.frames else []) + \
                [("w", kh.R_INBOX0, data), ("w", kh.R_CTRL, [1])]
            if op_bytes(ops + push) <= budget:
                if not self.frames:
                    self.times["stick"] = now
                self.frames.append((now, grb))
                self.lv[0] = len(data)            # until a levels read shows it taken
                self.due += self.period
                while self.due <= now:
                    self.due += self.period
                ops += push
                return [(ops, self._take(ops))]
        if now - self.last_poll >= self.poll or (self.frames and len(self.ws_status) < len(self.frames)
                                                  and now - self.last_poll >= self.poll / 4):
            if self.lv[1]:
                ops.append(("r", kh.R_OUTBOX0, self.lv[1]))
            ops.append(("r", kh.R_LEVELS, 4))
            if op_bytes(ops) <= budget:
                self.last_poll = now
                return [(ops, self._take(ops))]
        return []


async def _song_loop(feed, extras, clock):
    """The song loop, extras riding in its batches."""
    while not feed.finished():
        now = clock() - feed.t0
        res = await feed.step(lambda room: extras.ops(room, now))
        extras.take(res)
        if feed.gave_up():
            break


def _flags_line(flags):
    bad = {t: [hex(x) for x in fl if x] for t, fl in flags.items()}
    ok = not any(bad.values()) and all(0 in fl for fl in flags.values())
    return ok, "song flags: %s" % ("none (all on time)" if ok else
                                  bad if any(bad.values()) else "no end flag %s" % flags)


async def _check_mcid(host, n, log):
    got, ver = await host.mcid()
    if got != n:
        log("n%d: MCID says %d tiles (front end version %d), not %d: refused" % (n, got, ver, n))
        return False
    return True


async def run_n3(t, plan, oled=None, clock=time.time, log=print, can_period=1.0, poll=0.25,
                 drain_polls=200):
    """The N = 3 run on transport t (a CountingTransport for the round-trip
    figures). oled: (bytecode, status bytes) for fw/i2c_master.s, the
    OLED text by default. Returns a dict: ok, refused, flags, can (the
    CanTraffic), oled_status, lines, loops, loop_round_trips, extra_batches."""
    clk = plan["clock_hz"]
    host = kh.KeyerHost(t, poll_limit=200000)
    res = {"ok": False, "refused": False}
    if not await _check_mcid(host, 3, log):
        res["refused"] = True
        return res
    if oled is None:
        oled = bench.oled_stream(OLED_N3)
    # one chip reset (run_on_chip makes it), then tile 0 (selected after reset) draws the text
    res["oled_status"] = await bench.run_on_chip(host, "i2c_master.s", 0, oled[0], oled[1], clock_hz=clk)
    # pins: CAN to tiles 0 and 1, the stick, MIDI and the buzzer to tile 2, the rest tile 0's
    own = [0b001] * kh.OWN_BYTES
    own[0] = 0b011
    for i in (8, 9, 10):                   # uo2, uo3, uo4
        own[i] = 0b100
    await host.own(own)
    words, syms = bench._program("can.s", clk)
    await host.coresel(0b011)
    await host.stop()
    await host.write(kh.R_CTRL, [0x0C])    # tile 0 ran the I2C master: timer, flags, LR, FIFOs
    await host.load_program(words)
    await host.set_pc(0, syms["eng"])
    await host.set_pc(1, syms["feed"])
    await host.coresel(0b100)
    feed = song.SongFeed(host, plan, log, clock)
    await feed.load()
    can = CanTraffic(home=0b100, period=can_period, poll=poll)
    for k in (0, 1):                       # the first frame of each before the start
        await host.batch([sel(1 << k), ("w", kh.R_INBOX1, can.frame(k))])
        can.lv[k] = [0, 0, can_host.FRAME_BYTES, 0]
    await host.coresel(0b100)
    await feed.prefill()
    await host.batch([sel(0b111), ("w", kh.R_CTRL, [3]), sel(0b100)])   # all three in one cycle
    feed.started()
    rt0 = getattr(t, "round_trips", 0)
    await _song_loop(feed, can, clock)
    res["loop_round_trips"] = getattr(t, "round_trips", 0) - rt0
    res["loops"], res["extra_batches"] = feed.steps, can.used
    res["song_seconds"] = clock() - feed.t0
    can.active = False
    for _ in range(drain_polls):           # the last frames' records (the song is over: plain round trips)
        if can.complete():
            break
        await t.idle(clk // 1000)
        for k in (0, 1):
            can.last_poll[k] = -math.inf
        ops = can.ops(1 << 16, math.inf)
        can.take(await host.batch(ops))
    await host.batch([sel(0b111), ("w", kh.R_CTRL, [0])])
    res["flags"], res["can"] = feed.flags, can
    fok, line = _flags_line(feed.flags)
    cok, lines = can.verdict()
    st = res["oled_status"]
    res["lines"] = [line, "oled (tile 0, before the start): %d writes, status %s%s"
                    % (oled[1], " ".join("%02X" % b for b in st),
                       "" if st == [0] * oled[1] else "  (not all ACKed; not part of the verdict)")] + lines
    res["lines"].append("CAN: %d frames in all; a due push waited up to %.3f s"
                        % (len(can.order), can.wait))
    res["ok"] = fok and cok
    return res


async def run_n2(t, plan, oled=None, clock=time.time, log=print, stick_period=2.0, poll=0.25,
                 drain_polls=200):
    """The N = 2 run on transport t. Returns a dict: ok, refused, flags,
    aux (the AuxTile), lines, loops, loop_round_trips, extra_batches."""
    clk = plan["clock_hz"]
    host = kh.KeyerHost(t, poll_limit=200000)
    res = {"ok": False, "refused": False}
    if not await _check_mcid(host, 2, log):
        res["refused"] = True
        return res
    if oled is None:
        oled = bench.oled_stream(OLED_N2)
    await host.reset()
    own = [0b01] * kh.OWN_BYTES
    for i in (2, 3, 8):                    # uio2, uio3 (the OLED), uo2 (the stick)
        own[i] = 0b10
    await host.own(own)
    ws_words, ws_syms = bench._program("ws2812.s", clk)
    aux = AuxTile(0b01, 1, oled[0], oled[1], ws_words, ws_syms["ws_init"], period=stick_period, poll=poll)
    i2c, _ = bench._program("i2c_master.s", clk)
    await host.coresel(0b10)
    await host.stop()
    await host.load_program(i2c)
    await host.write(kh.R_INBOX0, aux.prefill(kh.FIFO_DEPTH))
    await host.coresel(0b01)
    feed = song.SongFeed(host, plan, log, clock)
    await feed.load()
    await feed.prefill()
    await host.batch([sel(0b10), ("w", kh.R_CTRL, [1]), sel(0b01), ("w", kh.R_CTRL, [3])])
    feed.started()
    rt0 = getattr(t, "round_trips", 0)
    await _song_loop(feed, aux, clock)
    res["loop_round_trips"] = getattr(t, "round_trips", 0) - rt0
    res["loops"], res["extra_batches"] = feed.steps, aux.used
    res["song_seconds"] = clock() - feed.t0
    for _ in range(drain_polls):           # the last stick status (the song is over)
        if aux.phase != "stick" or len(aux.ws_status) >= len(aux.frames):
            break
        await t.idle(clk // 1000)
        ops = [sel(0b10)] + ([("r", kh.R_OUTBOX0, aux.lv[1])] if aux.lv[1] else []) + [("r", kh.R_LEVELS, 4)]
        aux._take(ops)(await host.batch(ops))
    await host.batch([sel(0b11), ("w", kh.R_CTRL, [0])])
    res["flags"], res["aux"] = feed.flags, aux
    fok, line = _flags_line(feed.flags)
    lines = [line]
    oled_ok = len(aux.status) == aux.n_status and not any(aux.status)
    lines.append("oled (tile 1): %d writes, status %s%s" % (aux.n_status, " ".join("%02X" % s for s in aux.status),
                 "" if oled_ok else "  NOT ALL ACKed"))
    reloaded = "reloaded" in aux.times
    if reloaded:
        lines.append("tile 1 reloaded with ws2812.s from %.3f s to %.3f s: %d words in %d song loops "
                     "(no round trip of its own)"
                     % (aux.times["reload"], aux.times["reloaded"], len(aux.ws_data) // 2, aux.reload_loops))
    else:
        lines.append("tile 1 was not reloaded before the song ended (phase %s)" % aux.phase)
    stick_ok = reloaded and len(aux.frames) >= 1 and aux.ws_status == [0] * len(aux.frames)
    lines.append("stick (tile 1): %d frames of %d LEDs, colours %s, status %s%s"
                 % (len(aux.frames), aux.leds, " ".join("%d/%d/%d" % c for _, c in aux.frames),
                    " ".join("%02X" % s for s in aux.ws_status), "" if stick_ok else "  NOT OK"))
    res["lines"] = lines
    res["ok"] = fok and oled_ok and stick_ok
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("n3", "n2"):
        p = sub.add_parser(name)
        p.add_argument("song")
        p.add_argument("--serial", required=True, help="the Dock's serial port")
        p.add_argument("--clock", type=float, default=kh.CLOCK_HZ,
                       help="the chip's clock, Hz (default %(default)s; the Tang Primer build: 50e6)")
        p.add_argument("--plan-out", required=True)
        p.add_argument("--seconds", type=float, default=30.0, help="the first SECONDS of the song (default 30)")
        p.add_argument("--text", help="the OLED text (lines split at \\n)")
    a = ap.parse_args(argv)
    clk = int(a.clock)
    song.set_clock(clk)
    plan = song.plan_file(a.song, seconds=a.seconds)
    print(song.summary(plan))
    with open(a.plan_out, "w") as fh:
        json.dump(plan, fh)
    if plan["late"]:
        return 1
    text = (a.text.replace("\\n", "\n") if a.text else (OLED_N3 if a.cmd == "n3" else OLED_N2))
    t = CountingTransport(kh.SerialTransport(a.serial, clock_hz=clk))
    try:
        run = run_n3 if a.cmd == "n3" else run_n2
        res = kh.run_sync(run(t, plan, oled=bench.oled_stream(text)))
    finally:
        t.inner.close()
    if res["refused"]:
        return 2
    for line in report(a.cmd, res):
        print(line)
    return 0 if res["ok"] else 1


def report(cmd, res):
    """What main prints after a run, the verdict last."""
    return res["lines"] + [
        "song loop: %d loops in %.3f s, %d round trips; the other tiles' ops rode in %d of them"
        % (res["loops"], res["song_seconds"], res["loop_round_trips"], res["extra_batches"]),
        "%s %s" % (cmd, "OK" if res["ok"] else "NOT OK")]


if __name__ == "__main__":
    sys.exit(main())
