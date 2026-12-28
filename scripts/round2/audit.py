"""What a blind agent touched, from its transcript (docs/ROUND2.md section 6):
  python3 scripts/round2/audit.py TRANSCRIPT.jsonl ALLOWED_DIR [ALLOWED_DIR ...]
Prints the number of tool calls by tool, and every call that names an
absolute or ~ path outside the allowed folders and the system's own (/usr,
/bin, /dev, /tmp/, /opt/homebrew), that climbs with `..`, or that uses a
network or agent tool. Exit 1 if there is one: a person then reads it."""
import collections
import json
import re
import sys

SYSTEM = ("/usr", "/bin", "/dev/", "/opt/homebrew", "/tmp/", "/private/tmp/")
PATH = re.compile(r"(?<![\w.:/])(~?/[A-Za-z][\w.\-+@]*(?:/[\w.\-+@]*)*)")
NET = re.compile(r"\b(curl|wget|sigrok-cli|gh|git|ssh)\b")


def calls(path):
    with open(path) as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            c = (e.get("message") or {}).get("content")
            for b in c if isinstance(c, list) else []:
                if b.get("type") == "tool_use":
                    yield b.get("name", ""), b.get("input") or {}


def suspicious(name, inp, allowed):
    out = []
    if name in ("WebSearch", "WebFetch", "Agent", "Task", "Skill") or name.startswith("mcp__"):
        out.append("tool " + name)
    # paths: every field but a written file's text; for a shell command, all of it
    text = " ".join(str(v) for k, v in inp.items() if k not in ("content", "new_string", "old_string", "description"))
    for p in PATH.findall(text):
        if p.count("/") < 2 and p not in ("/", "~/"):
            continue                          # a division or a flag, not a path
        if not (p.startswith(tuple(allowed)) or p.startswith(SYSTEM)):
            out.append("path " + p)
    if "../" in text:
        out.append("climbs with ../")
    if name == "Bash":
        out += ["command " + w for w in sorted(set(NET.findall(inp.get("command", ""))))]
    return out


def main(argv):
    allowed = [a.rstrip("/") for a in argv[1:]]
    n, bad = collections.Counter(), []
    for name, inp in calls(argv[0]):
        n[name] += 1
        s = suspicious(name, inp, allowed)
        if s:
            bad.append((name, sorted(set(s)), str(inp.get("command") or inp.get("file_path") or inp)[:200]))
    print("tool calls: " + ", ".join("%s %d" % x for x in sorted(n.items())))
    print("outside the sandbox: %d" % len(bad))
    for b in bad[:20]:
        print("  %s %s: %s" % b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
