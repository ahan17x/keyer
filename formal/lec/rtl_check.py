#!/usr/bin/env python3
"""Refuse RTL whose synthesis reading can differ from what the check reads
or from what simulation runs (the first step of run.sh).

    python3 -I formal/lec/rtl_check.py ROOT

ROOT is a checkout (info.yaml and src/). The equivalence proof compares
the netlist with gold, which is src/ as Yosys reads it with SYNTHESIS
defined and src/config.json's SYNTH_PARAMETERS. That says nothing about
code only a simulator runs, about reading the RTL differently from the
hardening flow, or about constructs that simulate differently from what
synthesis builds. This script rejects the classes of those it can see in
the text (QA's red team 14, docs/QA.md P2), each with its own message:

  config key       src/config.json has a key outside KNOWN_CONFIG_KEYS.
                   Only SYNTH_PARAMETERS is read into gold; every other key
                   present at the freeze was reviewed as not changing how
                   synthesis reads src/ (MACROS: the black boxes, matched by
                   instance name). A new key (VERILOG_DEFINES, say) must be
                   reviewed and either modelled in run.sh or added here.
  top module       info.yaml's top_module is not tt_um_ahan17x_keyer.
  SYNTHESIS        code that depends on the SYNTHESIS define other than
                   `ifndef SYNTHESIS regions holding only initial blocks and
                   integer declarations (simulation-only initial values):
                   any `ifdef SYNTHESIS or `elsif SYNTHESIS, an `else branch
                   of `ifndef SYNTHESIS, anything else in such a region,
                   and `define or `undef of SYNTHESIS.
  macro            a conditional (`ifdef, `ifndef, `elsif) on a macro other
                   than SYNTHESIS, those in KNOWN_MACROS (never defined by
                   synthesis or by the RTL tests) and those the sources
                   `define themselves.
  event list       an always block whose event control is not @*, @(*) or
                   a list of posedge/negedge terms: a level-sensitive list
                   simulates as written and synthesises as @*, so an
                   incomplete one is a simulation/synthesis mismatch.
  hot comment      a synopsys/synthesis/pragma comment or a translate_off,
                   translate_on, full_case or parallel_case comment, which
                   Yosys obeys and a simulator ignores; and the full_case and
                   parallel_case attributes.

Every file of info.yaml's source_files is read, and every file they
`include from src/. Exit 0 if none is found; 1 with every finding
("REJECTED (<class>): file:line: ...") otherwise; 2 on a setup error.
"""
import json
import os
import re
import sys

TOP = "tt_um_ahan17x_keyer"

# src/config.json keys reviewed at the freeze (gds run 51012864700, commit
# 384d9a0). SYNTH_PARAMETERS is read into gold by run.sh; MACROS names the
# SRAM macros, black boxes on both sides; every other key sets up the
# physical flow (floorplan, power grid, placement, repair, checks) and does
# not change how synthesis reads src/. "//" is the file's comment key.
KNOWN_CONFIG_KEYS = {
    "//", "PL_TARGET_DENSITY_PCT", "SYNTH_PARAMETERS", "CLOCK_PERIOD",
    "PL_RESIZER_HOLD_SLACK_MARGIN", "GRT_RESIZER_HOLD_SLACK_MARGIN", "RUN_LINTER",
    "LINTER_INCLUDE_PDK_MODELS", "CLOCK_PORT", "meta", "MACROS", "PDN_MACRO_CONNECTIONS",
    "PDN_CFG", "EXTEND_STRIPES_SRAM_ARRAY_EVERY_OTHER", "ERROR_ON_PDN_VIOLATIONS",
    "MAGIC_MACRO_STD_CELL_SOURCE", "ERROR_ON_MAGIC_DRC", "RUN_MAGIC_DRC",
    "ERROR_ON_ILLEGAL_OVERLAPS", "RUN_IRDROP_REPORT", "MAGIC_EXT_ABSTRACT_CELLS",
    "DESIGN_REPAIR_MAX_SLEW_PCT", "DESIGN_REPAIR_MAX_CAP_PCT", "RUN_POST_GRT_DESIGN_REPAIR",
    "GRT_DESIGN_REPAIR_MAX_SLEW_PCT", "GRT_DESIGN_REPAIR_MAX_CAP_PCT",
    "DESIGN_REPAIR_MAX_WIRE_LENGTH", "GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH",
    "EXTRA_EXCLUDED_CELLS", "PL_MAX_DISPLACEMENT_Y", "RUN_POST_GRT_RESIZER_TIMING",
    "PL_RESIZER_SETUP_SLACK_MARGIN", "GRT_RESIZER_SETUP_SLACK_MARGIN", "PL_TIMING_DRIVEN",
    "RUN_KLAYOUT_XOR", "RUN_KLAYOUT_DRC", "DESIGN_REPAIR_BUFFER_OUTPUT_PORTS",
    "TOP_MARGIN_MULT", "BOTTOM_MARGIN_MULT", "LEFT_MARGIN_MULT", "RIGHT_MARGIN_MULT",
    "FP_SIZING", "GRT_ALLOW_CONGESTION", "FP_IO_HLENGTH", "FP_IO_VLENGTH",
    "FP_PDN_VPITCH", "FP_PDN_VWIDTH", "FP_PDN_VSPACING", "FP_PDN_VOFFSET", "RUN_CTS",
    "FP_PDN_MULTILAYER", "MAGIC_DEF_LABELS", "MAGIC_WRITE_LEF_PINONLY",
}

# Macros src/ may test besides SYNTHESIS: defined neither by Yosys's read
# (run.sh, LibreLane) nor by the RTL tests (test/Makefile), so the chip's
# reading and the tests' reading take the same branch.
#   FORMAL               the SymbiYosys properties (formal/)
#   KEYER_IMEM_FLOPS,    the flop program memory instead of the SRAM macro
#   KEYER_S0_IMEM_FLOPS  (FPGA builds, tools/mutate.py)
KNOWN_MACROS = {"FORMAL", "KEYER_IMEM_FLOPS", "KEYER_S0_IMEM_FLOPS"}

HOT = re.compile(r"^\s*(synopsys|synthesis|pragma)\b|\b(translate_off|translate_on|"
                 r"full_case|parallel_case)\b")
EDGE = r"(?:posedge|negedge)\s+[\w.$]+(?:\s*\[[^\]]*\])?"
EVENT_OK = re.compile(r"\s*@\s*(?:\*|\(\s*\*\s*\)|\(\s*" + EDGE + r"(?:\s*(?:or|,)\s*" + EDGE +
                      r")*\s*\))")


def strip(text):
    """(code, comments): text with comments and strings blanked (newlines
    kept, so line numbers hold), and [(line, comment text)]."""
    out = []
    comments = []
    i, n = 0, len(text)
    line = 1
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            comments.append((line, text[i + 2:j]))
            out.append(" " * (j - i))
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            body = text[i:j]
            comments.append((line, body[2:-2]))
            out.append(re.sub(r"[^\n]", " ", body))
            line += body.count("\n")
            i = j
        elif c == '"':
            j = i + 1
            while j < n and text[j] != '"' and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
            out.append('"' + " " * (j - i - 2) + '"' if j - i >= 2 else text[i:j])
            i = j
        else:
            if c == "\n":
                line += 1
            out.append(c)
            i += 1
    return "".join(out), comments


def lineno(text, pos):
    return text.count("\n", 0, pos) + 1


def sim_only_ok(body):
    """True if body holds only initial blocks and integer declarations."""
    rest = re.sub(r"\binteger\b[^;]*;", " ", body)
    while True:
        m = re.search(r"\binitial\b", rest)
        if not m:
            break
        k = m.end()
        b = re.match(r"\s*begin\b", rest[k:])
        if b:
            depth = 0
            end = None
            for t in re.finditer(r"\b(begin|end)\b", rest[k:]):
                depth += 1 if t.group(1) == "begin" else -1
                if depth == 0:
                    end = k + t.end()
                    break
            if end is None:
                return False
        else:
            semi = rest.find(";", k)
            if semi < 0:
                return False
            end = semi + 1
        rest = rest[:m.start()] + " " + rest[end:]
    return not rest.strip()


DIRECTIVE = re.compile(r"`(ifdef|ifndef|elsif|else|endif|define|undef)\b[ \t]*(\w*)")


def check_text(name, text, defined):
    """Findings for one file's text; defined is the set of macros the
    sources `define (filled by the caller from every file first)."""
    found = []
    code, comments = strip(text)
    for ln, c in comments:
        if HOT.search(c):
            found.append(("hot comment", f"{name}:{ln}: comment '{c.strip()[:60]}' "
                                         "(Yosys obeys it, a simulator does not)"))
    for m in re.finditer(r"\(\*[^)]*\b(full_case|parallel_case)\b", code):
        found.append(("hot comment", f"{name}:{lineno(code, m.start())}: attribute "
                                     f"{m.group(1)} (synthesis and simulation differ)"))
    # conditionals: a stack of [macro, kind, branch, start of body]
    stack = []
    for m in DIRECTIVE.finditer(code):
        d, arg = m.group(1), m.group(2)
        ln = lineno(code, m.start())
        if d in ("define", "undef"):
            if arg == "SYNTHESIS":
                found.append(("SYNTHESIS", f"{name}:{ln}: `{d} SYNTHESIS"))
            continue
        if d in ("ifdef", "ifndef", "elsif"):
            if arg != "SYNTHESIS" and arg not in KNOWN_MACROS and arg not in defined:
                found.append(("macro", f"{name}:{ln}: `{d} {arg}: a macro the check does "
                                       "not model (neither SYNTHESIS nor a known one)"))
        if d == "ifdef" or d == "ifndef":
            stack.append([arg, d, 0, m.end()])
            if arg == "SYNTHESIS" and d == "ifdef":
                found.append(("SYNTHESIS", f"{name}:{ln}: `ifdef SYNTHESIS (code only "
                                           "synthesis reads)"))
            continue
        if not stack:
            found.append(("SYNTHESIS", f"{name}:{ln}: `{d} without `ifdef"))
            continue
        top = stack[-1]
        if top[0] == "SYNTHESIS" and top[1] == "ifndef" and top[2] == 0:
            body = code[top[3]:m.start()]
            if not sim_only_ok(body):
                found.append(("SYNTHESIS", f"{name}:{lineno(code, top[3])}: `ifndef SYNTHESIS "
                                           "region holds more than initial blocks and integer "
                                           "declarations (simulation-only logic)"))
        if d == "elsif":
            if arg == "SYNTHESIS" or top[0] == "SYNTHESIS":
                found.append(("SYNTHESIS", f"{name}:{ln}: `elsif in a SYNTHESIS conditional"))
            top[2] += 1
            top[3] = m.end()
        elif d == "else":
            if top[0] == "SYNTHESIS":
                found.append(("SYNTHESIS", f"{name}:{ln}: `else of `{top[1]} SYNTHESIS "
                                           "(code only one of synthesis and simulation reads)"))
            top[2] += 1
            top[3] = m.end()
        else:   # endif
            stack.pop()
    for m in re.finditer(r"\balways\b", code):
        if not EVENT_OK.match(code, m.end()):
            snippet = " ".join(code[m.start():m.start() + 60].split())
            found.append(("event list", f"{name}:{lineno(code, m.start())}: '{snippet}': not "
                                        "@*, @(*) or posedge/negedge terms (a level list "
                                        "simulates as written, synthesises as @*)"))
    return found


def source_files(root):
    text = open(os.path.join(root, "info.yaml"), encoding="utf-8").read()
    block = re.search(r"^  source_files:\n((?:    - .*\n)+)", text, re.M)
    if not block:
        raise SystemExit("rtl_check.py: no source_files in info.yaml")
    files = re.findall(r'- "?([^"\n]+?)"?\s*$', block.group(1), re.M)
    top = re.search(r'^  top_module:\s*"?([^"\n]+?)"?\s*$', text, re.M)
    return files, (top.group(1) if top else None)


def check_root(root):
    found = []
    src = os.path.join(root, "src")
    files, top = source_files(root)
    if top != TOP:
        found.append(("top module", f"info.yaml: top_module {top!r}, not {TOP}"))
    try:
        cfg = json.load(open(os.path.join(src, "config.json"), encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"rtl_check.py: src/config.json: {e}")
    for k in sorted(set(cfg) - KNOWN_CONFIG_KEYS):
        found.append(("config key", f"src/config.json: key {k} is not one the check models "
                                    "or has reviewed (it may change how synthesis reads src/)"))
    # every listed file and every file they `include from src/
    texts = {}
    todo = list(files)
    while todo:
        f = todo.pop(0)
        if f in texts:
            continue
        p = os.path.join(src, f)
        if not os.path.isfile(p):
            if f in files:
                raise SystemExit(f"rtl_check.py: no src/{f}")
            continue            # an `include not in src/ (under FORMAL): Yosys would fail
        texts[f] = open(p, encoding="utf-8", errors="replace").read()
        code, _ = strip(texts[f])
        todo += re.findall(r'`include\s+"([^"]+)"', code)
    defined = set()
    for t in texts.values():
        code, _ = strip(t)
        defined |= set(re.findall(r"`define\s+(\w+)", code))
    defined.discard("SYNTHESIS")
    for f, t in texts.items():
        found += check_text("src/" + f, t, defined)
    return found, len(texts)


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    found, n = check_root(argv[1])
    for cls, what in found:
        print(f"REJECTED ({cls}): {what}")
    if found:
        return 1
    print(f"rtl_check: {n} source files: no synthesis-only or simulation-only code, "
          "no level-sensitive event list, no hot comment, config.json keys known")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
