"""The gate-level workflows fail when a command in them fails (red team 15
G1). GitHub runs a `run:` script without a `shell:` under bash -e with no
pipefail (gl_full run 51370192306's delays log: "shell: /usr/bin/bash -e
{0}"), so `cmd | tee` keeps only tee's status: test/sdf_delays.py's FAIL
left gl_full's delays step green. No script of these workflows may pipe."""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
WF = os.path.join(HERE, "..", ".github", "workflows")
FILES = ("gl_full.yaml", "gl_catalogue.yaml")


def run_scripts(path):
    """[(line number, script text)] of every run: in a workflow file."""
    lines = open(path).read().split("\n")
    out = []
    i = 0
    while i < len(lines):
        m = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", lines[i])
        if not m:
            i += 1
            continue
        indent, rest = len(m.group(1)), m.group(2)
        if rest.strip() not in ("|", ">"):
            out.append((i + 1, rest))
            i += 1
            continue
        body, j = [], i + 1
        while j < len(lines) and (not lines[j].strip() or len(lines[j]) - len(lines[j].lstrip()) > indent):
            body.append(lines[j])
            j += 1
        out.append((i + 1, "\n".join(body)))
        i = j
    return out


def pipes(script):
    """Lines of a shell script that pipe one command into another."""
    bad = []
    for ln in script.split("\n"):
        code = ln.split("#", 1)[0] if not ln.strip().startswith("#") else ""
        code = re.sub(r"\$\{\{.*?\}\}", "", code)            # GitHub expressions (their || is not a pipe)
        if re.search(r"(?<!\|)\|(?!\|)", code):
            bad.append(ln.strip())
    return bad


def test_the_checker_sees_the_old_delays_step():
    old = ("          python3 test/sdf_delays.py $nl $sdf \\\n"
           "            gl_timing/$name.v --pick $pick --cells $cells | tee -a gl_timing/paths.txt\n"
           "          python3 tools/gl_catalogue.py summary results || status=1")
    assert pipes(old) == ["gl_timing/$name.v --pick $pick --cells $cells | tee -a gl_timing/paths.txt"]


def test_no_gate_level_workflow_script_pipes():
    for f in FILES:
        scripts = run_scripts(os.path.join(WF, f))
        assert scripts, f
        for line, s in scripts:
            assert not pipes(s), "%s:%d: a pipe hides the status of its first command: %s" % (f, line, pipes(s))
