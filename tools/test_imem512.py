"""SEMANTICS 0.7 (DECISIONS D-072): the 512-word program memory and every
9-bit register, on the golden model (keyersim.Machine), the tile host
interface (keyersim_n.TileHost, at the pin level), the assembler and
keyerhost. Each test names the rule it checks; expected values are worked
out from the SEMANTICS text in the comments.
"""

import io
import os
import sys
from contextlib import redirect_stderr

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyer_isa as isa  # noqa: E402
import keyerasm  # noqa: E402
import keyerhost as kh  # noqa: E402
from keyersim import IMEM_WORDS, Machine  # noqa: E402
from keyersim_n import KeyerN, ModelTransport  # noqa: E402

E = isa.encode


def asm(src):
    words, syms, _ = keyerasm.assemble(src)
    return keyerasm.to_list(words), syms


def boot(image, cycles, pc0=0, trace=True):
    m = Machine(trace=trace)
    m.load(image)
    m.host_set_pc(0, pc0)
    m.host_run(0, True)
    m.run(cycles)
    return m


def image_of(placed):
    """A 512-word image from {address: word}."""
    img = [0] * IMEM_WORDS
    for a, w in placed.items():
        img[a] = w
    return img


def pcs(m, tid=0):
    return [r.pc for r in m.trace if r.tid == tid and r.done]


def test_ids_and_sizes():
    # 2.4: 512 words; 10.4: ID byte 1 is the ISA version (5 from 0.13, 4 before)
    assert isa.ISA_VERSION == 5
    assert IMEM_WORDS == 512 and len(Machine().imem) == 512


# ---------------------------------------------------------------- 2.4: PC, branches, JMP, CALL, JMPR, RET, RDLR

def test_program_runs_across_word_255_into_256_and_beyond():
    # next PC = PC + 1 mod 512 (2.1): 255 -> 256 -> 257, no wrap to 0
    img, _ = asm("""
        ldi r0, 0
        jmp 253
    .org 253
        inc r0          ; 253
        inc r0          ; 254
        inc r0          ; 255
        inc r0          ; 256
        inc r0          ; 257
        halt            ; 258
    """)
    m = boot(img, 40)
    t = m.threads[0]
    assert pcs(m) == [0, 1, 253, 254, 255, 256, 257, 258]
    assert t.regs[0] == 5 and t.halted and t.pc == 259


def test_fall_through_from_511_wraps_to_0():
    # PC + 1 mod 512: 511 -> 0
    img = image_of({0: E("HALT"), 510: E("NOP"), 511: E("NOP")})
    m = boot(img, 10, pc0=510)
    assert pcs(m) == [510, 511, 0] and m.threads[0].pc == 1


def test_jmp_and_call_beyond_255_ignore_bits_10_9():
    # JMP/CALL use the low 9 bits of the 11-bit field (2.4); CALL: LR <= PC + 1
    img = image_of({
        0x000: E("JMP", addr=0x723),        # field 0x723 -> 0x123
        0x123: E("CALL", addr=0x5C8),       # field 0x5C8 -> 0x1C8, LR <= 0x124
        0x124: E("HALT"),
        0x1C8: E("RDLR", rd=1),
        0x1C9: E("RET"),
    })
    m = boot(img, 40)
    t = m.threads[0]
    assert pcs(m) == [0x000, 0x123, 0x1C8, 0x1C9, 0x124]
    assert t.lr == 0x124 and t.regs[1] == 0x124 and t.halted


def test_assembled_jmp_and_call_reach_words_256_to_511():
    img, syms = asm("""
        jmp far
    .org 300
    back: halt
    .org 0x1F0
    far: call sub
         jmp back
    .org 511
    sub: ret
    """)
    assert img[0] == E("JMP", addr=0x1F0) and img[0x1F0] == E("CALL", addr=511)
    m = boot(img, 40)
    assert pcs(m) == [0, 0x1F0, 511, 0x1F1, 300] and m.threads[0].halted


@pytest.mark.parametrize("value, target", [(0xFF40, 0x140), (0xFE40, 0x040), (0x0140, 0x140), (0x01FF, 0x1FF)])
def test_jmpr_takes_rs_8_0(value, target):
    # JMPR: PC <= rs[8:0] (12), bits 15:9 ignored
    img = image_of({0: E("LDI", rd=2, imm=value & 0xFF), 1: E("LDIH", rd=2, imm=value >> 8),
                    2: E("JMPR", rs=2), target: E("HALT")})
    m = boot(img, 20)
    assert pcs(m) == [0, 1, 2, target] and m.threads[0].halted


def test_call_at_300_and_ret_and_rdlr_zero_extended():
    # CALL at 300: LR <= 301 (9 bits); RDLR: rd <= {7'b0, LR}; RET: PC <= LR
    img, syms = asm("""
        ldw r1, 0xFFFF
        jmp c300
    .org 300
    c300: call sub
          halt
    .org 400
    sub:  rdlr r1
          ret
    """)
    m = boot(img, 40)
    t = m.threads[0]
    assert pcs(m) == [0, 1, 2, 300, 400, 401, 301]
    assert t.lr == 301 and t.regs[1] == 301 and t.halted


def test_call_at_255_sets_lr_to_256():
    # LR <= PC + 1 = 256 (mod 512), and RET returns there
    img = image_of({0: E("JMP", addr=255), 255: E("CALL", addr=0x40), 256: E("HALT"),
                    0x40: E("RDLR", rd=3), 0x41: E("RET")})
    m = boot(img, 30)
    t = m.threads[0]
    assert pcs(m) == [0, 255, 0x40, 0x41, 256] and t.lr == 256 and t.regs[3] == 256


def test_branch_wraps_at_511_to_0_and_backwards_from_2_to_510():
    # branch target PC + 1 + offset mod 512 (2.4)
    img = image_of({
        511: E("BRA", off=1),       # 511 + 1 + 1 = 513 -> 1
        1: E("NOP"),
        2: E("BRA", off=-5),        # 2 + 1 - 5 = -2 -> 510
        510: E("HALT"),
    })
    m = boot(img, 20, pc0=511)
    assert pcs(m) == [511, 1, 2, 510] and m.threads[0].pc == 511


def test_branch_across_the_256_boundary_both_ways():
    img, _ = asm("""
        jmp a
    .org 250
    a:  bra b           ; forward across 255/256
    .org 300
    b:  bra c           ; backward across 256/255
    .org 200
    c:  halt
    """)
    m = boot(img, 20)
    assert pcs(m) == [0, 250, 300, 200]


# ---------------------------------------------------------------- 10.3, 10.4 on the model's host methods

def test_host_pc_bytes_on_the_model():
    # PC0/PC1 byte 0: PC <= {0, byte}; byte 1: PC[8] <= bit 0; further bytes ignored;
    # each only while the thread is not running
    m = Machine()
    t = m.threads[1]
    assert m.host_pc_byte(1, 0, 0x34) and t.pc == 0x034
    assert m.host_pc_byte(1, 1, 0x01) and t.pc == 0x134
    assert m.host_pc_byte(1, 1, 0xFE) and t.pc == 0x034      # bits 7:1 ignored, bit 0 = 0
    assert m.host_pc_byte(1, 1, 0x03) and t.pc == 0x134
    assert m.host_pc_byte(1, 0, 0x56) and t.pc == 0x056      # byte 0 clears bit 8
    assert not m.host_pc_byte(1, 2, 0x01) and t.pc == 0x056  # byte 2 ignored
    assert m.host_set_pc(1, 0x3FF) and t.pc == 0x1FF        # a whole PC: 9 bits
    m.host_run(1, True)
    m.step()
    assert not m.host_pc_byte(1, 0, 0x10) and not m.host_pc_byte(1, 1, 0x00)


def test_host_buf_words_and_bytes_on_the_model():
    # CAP_BUF / REP_BUF: byte 0 base <= {0, byte}, byte 1 len <= {0, byte},
    # byte 2 base[8] <= bit 0, len[8] <= bit 1; reads base[7:0], len[7:0], {len[8], base[8]}, 0
    m = Machine()
    cr = m.cr
    m.host_cap_buf(0x030201)                     # three bytes, little-endian
    assert (cr.cap_base, cr.cap_len) == (0x101, 0x102)
    assert [cr.cap_buf_byte(k) for k in range(8)] == [0x01, 0x02, 0x03, 0x00] * 2
    m.host_cap_buf(0x0201)                       # bytes 0 and 1: both bit 8s cleared
    assert (cr.cap_base, cr.cap_len) == (0x001, 0x002)
    for k, b in enumerate([0x10, 0x20, 0x03]):
        m.host_cap_buf_byte(k, b)
    assert (cr.cap_base, cr.cap_len) == (0x110, 0x120)
    m.host_cap_buf_byte(0, 0x11)                 # clears base[8] only
    assert (cr.cap_base, cr.cap_len) == (0x011, 0x120)
    m.host_cap_buf_byte(1, 0x22)                 # clears len[8] only
    assert (cr.cap_base, cr.cap_len) == (0x011, 0x022)
    m.host_cap_buf_byte(2, 0xFE)                 # bits 7:2 ignored
    assert (cr.cap_base, cr.cap_len) == (0x011, 0x122)
    m.host_cap_buf_byte(3, 0xFF)                 # byte 3 ignored
    assert (cr.cap_base, cr.cap_len) == (0x011, 0x122)
    m.host_rep_buf(0x01FF80)
    assert (cr.rep_base, cr.rep_len) == (0x180, 0x0FF)
    m.host_rep_buf_byte(2, 0x02)
    assert (cr.rep_base, cr.rep_len) == (0x080, 0x1FF)
    assert [cr.rep_buf_byte(k) for k in range(6)] == [0x80, 0xFF, 0x02, 0x00, 0x80, 0xFF]
    cr.cap_w, cr.rep_k = 0x1A5, 0x10F
    assert [cr.count_byte(k) for k in range(8)] == [0xA5, 0x0F, 0x03, 0x00] * 2


# ---------------------------------------------------------------- 14: a capture of 400 entries, replay with rep_len 0

def test_capture_400_entries_wrapping_at_511_and_replay_with_length_0():
    m = Machine()
    m.ext_uio = 0x00
    m.step()
    m.step()
    # group 0, watch uio0, trigger at once; base 0x150, length 400 = 0x190:
    # bytes 0x50, 0x90, byte 2 = base[8] | len[8] << 1 = 3. Words 0x150..0x1FF,
    # then 0x000..0x0DF (mod 512, 14.4)
    m.host_cap_cfg(0x0010)
    m.host_cap_buf(0x50 | 0x90 << 8 | 0x03 << 16)
    assert (m.cr.cap_base, m.cr.cap_len) == (0x150, 400)
    m.host_cr_ctrl(1)                            # ARM
    level = 0
    for i in range(1300):
        if i % 3 == 0:
            level ^= 1
            m.ext_uio = level
        m.step()
    cr = m.cr
    assert cr.cap_n == 400 and cr.cap_w == 400 and cr.cap_done and not cr.cap_ovf and not cr.cap_armed
    entries = [m.imem[(0x150 + k) % 512] for k in range(400)]
    assert entries[0] >> 4 == 0                  # the trigger entry
    assert all(e >> 4 == 3 for e in entries[2:])
    assert all((a ^ b) & 1 for a, b in zip(entries, entries[1:]))     # the pin alternates
    assert m.imem[0x0DF] == entries[399] and m.imem[0x0E0] == 0       # the last word, mod 512
    assert [cr.count_byte(k) for k in range(4)] == [0x90, 0x00, 0x01, 0x00]
    assert [cr.cap_buf_byte(k) for k in range(4)] == [0x50, 0x90, 0x03, 0x00]
    # replay on uio4 (group 1, drive mask 1), base 0x150, rep_len 0: n_rep = cap_w = 400 (14.5)
    m.ext_uio = 0
    m.host_rep_cfg(0x11)
    m.host_rep_buf(0x50 | 0x00 << 8 | 0x01 << 16)
    assert (cr.rep_base, cr.rep_len) == (0x150, 0)
    start = m.cycle
    m.host_cr_ctrl(4)                            # START
    m.run(1400)
    assert cr.rep_n == 400 and cr.rep_k == 400 and cr.rep_f == 400
    assert cr.rep_done and not cr.rep_active and not cr.rep_under
    assert [cr.count_byte(k) for k in range(4)] == [0x90, 0x90, 0x03, 0x00]
    ev = [c for c, out, oe, uo in m.pin_events if c > start]
    vals = [out >> 4 & 1 for c, out, oe, uo in m.pin_events if c > start]
    want = [e & 1 for e in entries]
    assert vals == (want if want[0] else want[1:])            # entry 0 may leave the pin as it is
    gaps = [b - a for a, b in zip(ev, ev[1:])]
    assert gaps[-397:] == [3] * 397                           # entry k exactly delta_k after k - 1 (14.7)


# ---------------------------------------------------------------- 10.3, 10.4 at the pin level (TileHost)

def tile():
    chip = KeyerN(1)
    return chip, kh.KeyerHost(ModelTransport(chip)), chip.tiles[0], chip.hosts[0]


def run(coro):
    return kh.run_sync(coro)


def test_spi_pc_byte_0_clears_bit_8_and_byte_1_sets_it():
    chip, h, m, th = tile()
    run(h.write(kh.R_PC0, [0x34, 0x01]))
    assert m.threads[0].pc == 0x134 and run(h.read(kh.R_PC0, 2)) == [0x34, 0x01]
    run(h.write(kh.R_PC0, [0x56]))                           # byte 0 alone: bit 8 cleared
    assert m.threads[0].pc == 0x056 and run(h.read(kh.R_PC0, 2)) == [0x56, 0x00]
    run(h.write(kh.R_PC1, [0x9A, 0xFF, 0x00]))               # byte 1 bit 0 = 1; byte 2 ignored
    assert m.threads[1].pc == 0x19A
    run(h.write(kh.R_PC1, [0x9A, 0xFE]))                     # bits 7:1 ignored
    assert m.threads[1].pc == 0x09A
    run(h.write(kh.R_PC1, [0xEF, 0x01]))
    assert run(h.read(kh.R_PC1, 5)) == [0xEF, 0x01, 0xEF, 0x01, 0xEF]   # past the bytes: period 2
    m.imem[0x1EF] = E("BRA", off=-1)                        # a loop on itself
    run(h.write(kh.R_CTRL, [0x02]))                          # thread 1 runs: PC writes ignored
    run(h.write(kh.R_PC1, [0x00, 0x00]))
    run(h.write(kh.R_CTRL, [0x00]))
    assert m.threads[1].pc == 0x1EF and run(h.read(kh.R_PC1, 2)) == [0xEF, 0x01]


def test_spi_imem_addr_byte_0_clears_bit_8_and_byte_1_sets_it():
    chip, h, m, th = tile()
    run(h.write(kh.R_IMEM_ADDR, [0x10, 0x01]))
    assert th.addr == 0x110 and run(h.read(kh.R_IMEM_ADDR, 5)) == [0x10, 0x01, 0x10, 0x01, 0x10]
    run(h.write(kh.R_IMEM_ADDR, [0x20]))
    assert th.addr == 0x020 and run(h.read(kh.R_IMEM_ADDR, 2)) == [0x20, 0x00]
    run(h.write(kh.R_IMEM_ADDR, [0x20, 0xFF]))
    assert th.addr == 0x120
    run(h.write(kh.R_IMEM_ADDR, [0x20, 0xFE]))
    assert th.addr == 0x020
    run(h.write(kh.R_IMEM_ADDR, [0x30, 0x01, 0x00]))         # byte 2 ignored
    assert th.addr == 0x130


def test_spi_imem_data_streams_across_255_to_256_and_511_to_0():
    chip, h, m, th = tile()
    run(h.write(kh.R_IMEM_ADDR, [0xFE, 0x00]))               # 254
    run(h.write(kh.R_IMEM_DATA, [0x01, 0xA0, 0x02, 0xA0, 0x03, 0xA0, 0x04, 0xA0]))
    assert m.imem[254:258] == [0xA001, 0xA002, 0xA003, 0xA004]
    assert m.imem[0] == 0 and run(h.read(kh.R_IMEM_ADDR, 2)) == [0x02, 0x01]     # 258
    run(h.write(kh.R_IMEM_ADDR, [0xFE, 0x01]))               # 510
    run(h.write(kh.R_IMEM_DATA, [0x05, 0xB0, 0x06, 0xB0, 0x07, 0xB0, 0x08, 0xB0]))
    assert m.imem[510:512] == [0xB005, 0xB006] and m.imem[0:2] == [0xB007, 0xB008]
    assert run(h.read(kh.R_IMEM_ADDR, 2)) == [0x02, 0x00]
    # read back across both boundaries; the address advances mod 512 (10.4)
    run(h.write(kh.R_IMEM_ADDR, [0xFE, 0x00]))
    assert run(h.read(kh.R_IMEM_DATA, 8)) == [0x01, 0xA0, 0x02, 0xA0, 0x03, 0xA0, 0x04, 0xA0]
    run(h.write(kh.R_IMEM_ADDR, [0xFE, 0x01]))
    assert run(h.read(kh.R_IMEM_DATA, 8)) == [0x05, 0xB0, 0x06, 0xB0, 0x07, 0xB0, 0x08, 0xB0]
    assert th.addr == 0x002


def test_spi_cap_buf_and_rep_buf_byte_2():
    chip, h, m, th = tile()
    cr = m.cr
    run(h.write(kh.R_CAP_BUF, [0x10, 0x20, 0x03]))
    assert (cr.cap_base, cr.cap_len) == (0x110, 0x120)
    assert run(h.read(kh.R_CAP_BUF, 8)) == [0x10, 0x20, 0x03, 0x00] * 2        # period 4
    run(h.write(kh.R_CAP_BUF, [0x11]))
    assert (cr.cap_base, cr.cap_len) == (0x011, 0x120)
    assert run(h.read(kh.R_CAP_BUF, 3)) == [0x11, 0x20, 0x02]
    run(h.write(kh.R_CAP_BUF, [0x11, 0x22, 0xFE, 0xFF]))     # bits 7:2 and byte 3 ignored
    assert (cr.cap_base, cr.cap_len) == (0x011, 0x122)
    run(h.write(kh.R_REP_BUF, [0x80, 0xFF, 0x01]))
    assert (cr.rep_base, cr.rep_len) == (0x180, 0x0FF)
    assert run(h.read(kh.R_REP_BUF, 6)) == [0x80, 0xFF, 0x01, 0x00, 0x80, 0xFF]
    run(h.write(kh.R_REP_BUF, [0x80, 0xFF]))                 # bytes 0 and 1 clear both bit 8s
    assert (cr.rep_base, cr.rep_len) == (0x080, 0x0FF)


def test_spi_cr_count_third_byte_and_reads_past_it():
    chip, h, m, th = tile()
    m.cr.cap_w, m.cr.rep_k = 0x1A5, 0x10F
    assert run(h.read(kh.R_CR_COUNT, 8)) == [0xA5, 0x0F, 0x03, 0x00] * 2
    m.cr.cap_w, m.cr.rep_k = 0x0FF, 0x100
    assert run(h.read(kh.R_CR_COUNT, 3)) == [0xFF, 0x00, 0x02]
    assert run(h.cr_counts()) == (0x0FF, 0x100)
    assert run(h.read(kh.R_ID, 4)) == [0x4B, 5, 0x4B, 5]


# ---------------------------------------------------------------- the assembler

def test_assembler_images_are_512_words():
    words, _, _ = keyerasm.assemble("nop\nhalt")
    assert len(keyerasm.to_list(words)) == 512
    assert keyerasm.to_hex(words).count("\n") == 512
    assert len(keyerasm.to_list(words, size=4)) == 4


def test_assembler_accepts_0_to_511_and_refuses_beyond():
    words, syms, _ = keyerasm.assemble("jmp a\ncall b\n.org 510\na: nop\nb: jmp 511")
    assert syms == {"a": 510, "b": 511} and sorted(words) == [0, 1, 510, 511]
    assert words[0] == E("JMP", addr=510) and words[1] == E("CALL", addr=511)
    with pytest.raises(keyerasm.AsmError, match="beyond the 512-word"):
        keyerasm.assemble(".org 511\nnop\nnop")                   # a word at 512
    with pytest.raises(keyerasm.AsmError, match="label end at address 0x200"):
        keyerasm.assemble(".org 511\nnop\nend:")                  # a label at 512
    with pytest.raises(keyerasm.AsmError, match="out of range 0..511"):
        keyerasm.assemble("jmp 512")
    with pytest.raises(keyerasm.AsmError, match="out of range 0..511"):
        keyerasm.assemble("call 0x7FF")
    with pytest.raises(keyerasm.AsmError, match="out of range 0..511"):
        keyerasm.assemble("jmp -1")
    words, _, _ = keyerasm.assemble("jmp 511\ncall 256\n.org 300\nnop")
    assert words[0] == E("JMP", addr=511) and words[1] == E("CALL", addr=256) and words[300] == E("NOP")


def test_assembler_reports_the_share_of_512_words(tmp_path):
    src = tmp_path / "p.s"
    src.write_text("nop\n" * 128)
    err = io.StringIO()
    with redirect_stderr(err):
        assert keyerasm.main([str(src), "-o", str(tmp_path / "p.hex")]) == 0
    assert err.getvalue() == "128 words (25% of 512)\n"
    assert (tmp_path / "p.hex").read_text().count("\n") == 512


# ---------------------------------------------------------------- keyerhost

class Recorder:
    """A transport that records every transaction and passes it on."""

    def __init__(self, inner):
        self.inner, self.log = inner, []

    async def xfer(self, cmd, data):
        self.log.append((cmd, list(data)))
        return await self.inner.xfer(cmd, data)

    async def idle(self, cycles):
        await self.inner.idle(cycles)

    async def reset(self):
        await self.inner.reset()


def test_keyerhost_traffic_below_256_words_is_unchanged():
    # no ID read, IMEM_ADDR and PC byte 1 = 0, CAP_BUF and REP_BUF two bytes:
    # what keyerhost sent before 0.7
    chip = KeyerN(1)
    rec = Recorder(ModelTransport(chip))
    h = kh.KeyerHost(rec)
    words = list(range(0x100, 0x100 + 200))
    run(h.load_program(words, base=0x30))
    run(h.set_pc(1, 0xF7))
    run(h.capture_config(4, 0xC, base=0x80, length=64))
    run(h.replay_config(4, 0xC, base=0x40, length=0))
    data = [b for w in words for b in (w & 0xFF, w >> 8)]
    assert rec.log == [(0x80 | kh.R_IMEM_ADDR, [0x30, 0]), (0x80 | kh.R_IMEM_DATA, data),
                       (0x80 | kh.R_PC1, [0xF7, 0]),
                       (0x80 | kh.R_CAP_CFG, [0xC4, 0x00]), (0x80 | kh.R_CAP_BUF, [0x80, 64]),
                       (0x80 | kh.R_REP_CFG, [0xC4]), (0x80 | kh.R_REP_BUF, [0x40, 0])]
    assert h.isa is None and chip.tiles[0].imem[0x30:0x30 + 200] == words


def test_keyerhost_9_bit_addresses_on_a_512_word_chip():
    chip = KeyerN(1)
    rec = Recorder(ModelTransport(chip))
    h = kh.KeyerHost(rec)
    m = chip.tiles[0]
    words = [(i * 0x2F1 + 7) & 0xFFFF for i in range(512)]
    run(h.load_program(words))
    assert m.imem == words and run(h.read_program(0, 512)) == words
    assert run(h.read_program(500, 20)) == words[500:] + words[:8]       # wraps at 512
    assert h.isa == 5 and rec.log[0] == (kh.R_ID, [0, 0])                # one ID read, then remembered
    run(h.set_pc(0, 0x1A5))
    assert m.threads[0].pc == 0x1A5 and run(h.get_pc(0)) == 0x1A5
    assert (0x80 | kh.R_PC0, [0xA5, 0x01]) in rec.log
    run(h.load_program([0xBEEF], base=0x123))
    assert (0x80 | kh.R_IMEM_ADDR, [0x23, 0x01]) in rec.log and m.imem[0x123] == 0xBEEF
    run(h.capture_config(0, 1, base=0x150, length=400))
    assert rec.log[-1] == (0x80 | kh.R_CAP_BUF, [0x50, 0x90, 0x03])
    assert run(h.capture_settings())[4:] == (0x150, 400)
    assert sum(1 for c, _ in rec.log if c == kh.R_ID) == 1


def test_keyerhost_refuses_9_bit_values_on_a_256_word_chip():
    # a chip whose ID says version 3 or less would drop bit 8
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from test_keyerhost import make
    chip, h = make()                     # the fake chip of test_keyerhost.py, ID version 2
    with pytest.raises(kh.KeyerError, match="needs a 512-word chip"):
        run(h.set_pc(0, 0x100))
    with pytest.raises(kh.KeyerError, match="needs a 512-word chip"):
        run(h.load_program([0] * 257))
    with pytest.raises(kh.KeyerError, match="needs a 512-word chip"):
        run(h.capture_config(0, 1, base=0x10, length=300))
    with pytest.raises(kh.KeyerError, match="out of range"):
        run(h.set_pc(0, 512))
    run(h.load_program([1] * 256))       # 256 words still load
    assert chip.mem == [1] * 256 and h.isa == 2
    assert run(h.cr_counts()) == (0, 0)  # two bytes from an old chip


def test_keyerhost_capture_of_300_entries_round_trip():
    # replay 300 entries (words 0..299) on uo2/uo3 and capture them (base 300,
    # length 300: words 300..511 then 0..87, mod 512), read back with capture_read
    chip = KeyerN(1)
    h = kh.KeyerHost(ModelTransport(chip))
    pins = [0xC, 0x8, 0x0, 0x4]
    wave = [(0, 0x4)] + [(3, pins[i % 4]) for i in range(299)]
    run(h.stop())
    run(h.replay_load(wave, base=0))
    run(h.replay_config(group=4, mask=0xC, base=0, length=len(wave)))
    run(h.capture_config(group=4, mask=0xC, trigger_pattern=0x4, trigger_mask=0xC, base=300, length=300))
    run(h.capture_arm())
    run(h.replay_start())
    run(h.wait_replay_done())
    run(h.wait_capture_done())
    st = run(h.cr_status())
    assert not st["overflow"] and not st["underrun"]
    assert run(h.cr_counts()) == (300, 300)
    assert run(h.capture_read()) == wave
