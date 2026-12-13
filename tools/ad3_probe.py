"""Does the WaveForms SDK see the AD3 from this process? Prints the dwf
library it loaded, its version, the device count, each device, and the
SDK's last error message, plus enough about the process (Python, its
architecture, the parent) to compare two environments.

    python3 tools/ad3_probe.py

Quit WaveForms first: a device it holds is not opened here.

SPDX-License-Identifier: Apache-2.0
"""
import os
import platform
import sys
from ctypes import byref, c_int, cdll, create_string_buffer

PATHS = ["/Library/Frameworks/dwf.framework/dwf",
         "/Applications/WaveForms.app/Contents/Frameworks/dwf.framework/dwf"]


def main():
    print("python  %s (%s)" % (sys.executable, platform.machine()))
    print("ppid    %d, TERM_PROGRAM=%s" % (os.getppid(), os.environ.get("TERM_PROGRAM", "")))
    path = next((p for p in PATHS if os.path.exists(p)), None)
    if path is None:
        print("no dwf library in %s" % PATHS)
        return 1
    dwf = cdll.LoadLibrary(path)
    v = create_string_buffer(32)
    dwf.FDwfGetVersion(v)
    print("dwf     %s from %s" % (v.value.decode(), path))
    n = c_int()
    dwf.FDwfEnum(c_int(0), byref(n))
    print("devices %d" % n.value)
    for i in range(n.value):
        name, sn = create_string_buffer(64), create_string_buffer(32)
        dwf.FDwfEnumDeviceName(c_int(i), name)
        dwf.FDwfEnumSN(c_int(i), sn)
        print("  %d: %s %s" % (i, name.value.decode(), sn.value.decode()))
    e = create_string_buffer(512)
    dwf.FDwfGetLastErrorMsg(e)
    print("error   %r" % e.value.decode(errors="replace"))
    return 0 if n.value else 1


if __name__ == "__main__":
    sys.exit(main())
