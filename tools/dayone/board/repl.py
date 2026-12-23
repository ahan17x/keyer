# The board side of tools/dayone/run.py: what `mpremote resume exec ...`
# gives tools/keyerhost.py on the demo board, one interpreter session that
# runs the commands it is sent and keeps its state between them.
#
#   micropython tools/dayone/board/repl.py UP_FIFO DOWN_FIFO
#
# This directory comes first on sys.path, so `machine`, `time` and
# `ttboard` are the stand-ins here (wired to the chip model), then tools/
# for keyerhost.py itself. Each line on stdin is the repr() of a piece of
# Python source; it runs with exec() in one namespace (the REPL's), its
# output goes to stdout, then a line "\x00done STATUS" (STATUS 0, or 1 after
# an exception, whose traceback is printed first) and OP_DONE on the link.
#
# SPDX-License-Identifier: Apache-2.0

import sys

_here = sys.argv[0].rsplit("/", 1)[0] if "/" in sys.argv[0] else "."
_tools = _here + "/../.."
sys.path.insert(0, _tools)
sys.path.insert(0, _here)

import _link  # noqa: E402

_link.open_link(sys.argv[1], sys.argv[2])
_env = {"__name__": "__main__"}


def _print_exc(e):
    if hasattr(sys, "print_exception"):
        sys.print_exception(e)
    else:
        import traceback
        traceback.print_exception(type(e), e, e.__traceback__)


while True:
    line = sys.stdin.readline()
    if not line:
        break
    status = 0
    try:
        exec(eval(line), _env)
    except Exception as e:        # report it like the REPL does, and carry on
        _print_exc(e)
        status = 1
    print("\x00done %d" % status)
    try:
        sys.stdout.flush()
    except AttributeError:
        pass
    _link.send(bytes([_link.OP_DONE, status]))
    _link.flush()
