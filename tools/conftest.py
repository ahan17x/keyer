"""Guards for the tools/ test suite (BUGS 98): a test that hangs or eats
memory fails fast instead of taking the machine down.

- Time. Each test's call phase has a limit (300 s; `@pytest.mark.timeout(S)`
  for one test, KEYER_TEST_TIMEOUT for all). At the limit SIGALRM raises in
  the test, which fails it with a normal report: that catches any loop in
  Python. A loop inside C code (Tk's event loop, BUGS 98) never returns to
  Python, so faulthandler's own thread also ends the whole run 60 s later,
  after printing every thread's stack.
- Memory. A thread watches the process's peak resident size and ends the
  run, with every stack printed, past 4 GB (KEYER_TEST_MEM_MB). macOS
  enforces no RLIMIT_AS, so a limit has to be watched. _tkinter and the
  C loops of numpy release the GIL, so the thread runs while they do.
  Child processes are not counted: every subprocess call in tools/ has its
  own timeout.

The peak size is printed at the end of the run.
"""
import faulthandler
import os
import resource
import signal
import sys
import threading
import time

import pytest

TEST_SECONDS = int(os.environ.get("KEYER_TEST_TIMEOUT", "300"))
HARD_GRACE = int(os.environ.get("KEYER_TEST_HARD_GRACE", "60"))
MEM_LIMIT_MB = int(os.environ.get("KEYER_TEST_MEM_MB", "4096"))


def _peak_mb():
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1 << 20) if sys.platform == "darwin" else rss / 1024    # bytes on macOS, KiB on Linux


_config = None


def _uncapture():
    """Hand stderr back to the terminal (pytest captures it, and os._exit
    would drop what it holds)."""
    capman = _config.pluginmanager.getplugin("capturemanager") if _config else None
    if capman is not None:
        try:
            capman.suspend_global_capture(in_=True)
        except Exception:
            pass


def _real_stderr():
    """The terminal's stderr, which pytest saved when it began capturing
    (faulthandler writes from C, past the capture); sys.stderr if that is
    not to be had."""
    capman = _config.pluginmanager.getplugin("capturemanager") if _config else None
    try:
        fd = capman._global_capturing.err.targetfd_save
        return os.fdopen(os.dup(fd), "w")
    except Exception:
        return sys.stderr


def _watch_memory():
    while True:
        if _peak_mb() > MEM_LIMIT_MB:
            _uncapture()
            sys.stderr.write("\nKEYER GUARD: the test process passed %d MB (KEYER_TEST_MEM_MB); "
                             "stacks follow, then the run ends (BUGS 98)\n" % MEM_LIMIT_MB)
            faulthandler.dump_traceback(all_threads=True)
            sys.stderr.flush()
            os._exit(3)
        time.sleep(0.25)


def pytest_configure(config):
    global _config
    _config = config
    config.addinivalue_line("markers", "timeout(seconds): this test's time limit (default %d s)" % TEST_SECONDS)
    threading.Thread(target=_watch_memory, name="keyer-memory-guard", daemon=True).start()


class KeyerTimeout(Exception):
    pass


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    m = item.get_closest_marker("timeout")
    secs = int(m.args[0]) if m else TEST_SECONDS

    def soft(signum, frame):
        raise KeyerTimeout("%s ran past its %d s limit (tools/conftest.py, BUGS 98)" % (item.nodeid, secs))

    old = signal.signal(signal.SIGALRM, soft)
    signal.alarm(secs)
    faulthandler.dump_traceback_later(secs + HARD_GRACE, exit=True, file=_real_stderr())
    try:
        yield
    finally:
        signal.alarm(0)
        faulthandler.cancel_dump_traceback_later()
        signal.signal(signal.SIGALRM, old)


def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_line("peak resident size of the test process: %.0f MB (limit %d MB)"
                                % (_peak_mb(), MEM_LIMIT_MB))
