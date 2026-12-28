"""Fast checks of the outside-USB-host harness (test/test_peers_usb.py,
test/peers_usb.mk, scripts/peers_usb_fetch.sh), with no chip and no
simulator:

  - the fetch script pins each outside project to a full commit hash and a
    sha256, and test/peers_usb.mk uses the same commits;
  - if the projects have been fetched (test/peers_usb_ext/), their tarballs
    still have the pinned sha256;
  - if they have been fetched and a C compiler is present, TinyUSB's host
    stack with our controller driver (test/peers_usb/hcd_sim.c) is built
    and enumerates a scripted device made of fixed bytes (no chip): TinyUSB
    must reset the port, address the device, read its descriptors, configure
    it, mount the HID interface and deliver a report. This checks the glue,
    not the firmware.

Every check that needs the fetched projects skips when they are absent
(CI's `check` job does not fetch them).
"""

import ctypes
import hashlib
import os
import re
import shutil
import subprocess
import tempfile

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FETCH = os.path.join(ROOT, "scripts", "peers_usb_fetch.sh")
MK = os.path.join(ROOT, "test", "peers_usb.mk")
EXT = os.path.join(ROOT, "test", "peers_usb_ext")
GLUE = os.path.join(ROOT, "test", "peers_usb")


def pins():
    s = open(FETCH).read()
    out = {}
    for name in ("UHS", "TUSB"):
        rev = re.search(r"^%s_REV=([0-9a-f]+)" % name, s, re.M).group(1)
        sha = re.search(r"^%s_SHA256=([0-9a-f]+)" % name, s, re.M).group(1)
        out[name] = (rev, sha)
    return out


def test_fetch_script_pins_commits_and_sha256():
    p = pins()
    for name, (rev, sha) in p.items():
        assert len(rev) == 40, "%s is not pinned to a full commit hash" % name
        assert len(sha) == 64, "%s has no sha256" % name
    s = open(FETCH).read()
    assert "codeload.github.com" in s and "sha256" in s


def test_makefile_uses_the_pinned_commits():
    mk = open(MK).read()
    for name, (rev, _) in pins().items():
        m = re.search(r"^%s_REV\s*=\s*([0-9a-f]+)" % name, mk, re.M)
        assert m and m.group(1) == rev, "test/peers_usb.mk %s_REV differs from the fetch script" % name


def _fetched():
    p = pins()
    dirs = {"UHS": "usbhostslave", "TUSB": "tinyusb"}
    out = {}
    for name, (rev, sha) in p.items():
        d = os.path.join(EXT, "%s-%s" % (dirs[name], rev))
        tgz = d + ".tar.gz"
        if not os.path.exists(os.path.join(d, ".peers_usb_ok")) or not os.path.exists(tgz):
            return None
        out[name] = (d, tgz, sha)
    return out


def test_fetched_tarballs_match_sha256():
    f = _fetched()
    if f is None:
        pytest.skip("the outside projects are not fetched (bash scripts/peers_usb_fetch.sh)")
    for name, (_, tgz, sha) in f.items():
        h = hashlib.sha256(open(tgz, "rb").read()).hexdigest()
        assert h == sha, "%s: %s != %s" % (tgz, h, sha)


def _build_lib(tusb, out):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if cc is None:
        pytest.skip("no C compiler")
    flags = ["-std=gnu11", "-O1", "-fPIC", "-w", "-I" + GLUE, "-I" + os.path.join(tusb, "src"),
             "-I" + os.path.join(tusb, "examples", "host", "cdc_msc_hid", "src")]
    app_o = os.path.join(out, "hid_app.o")
    subprocess.check_call([cc] + flags + [
        "-c", "-o", app_o, "-include", os.path.join(GLUE, "glue_stdio.h"),
        "-Dtuh_hid_mount_cb=app_hid_mount_cb", "-Dtuh_hid_umount_cb=app_hid_umount_cb",
        "-Dtuh_hid_report_received_cb=app_hid_report_received_cb",
        os.path.join(tusb, "examples", "host", "cdc_msc_hid", "src", "hid_app.c")])
    lib = os.path.join(out, "libpeers_tusb.so")
    srcs = [os.path.join(GLUE, "hcd_sim.c")] + [os.path.join(tusb, "src", p) for p in (
        "tusb.c", "common/tusb_fifo.c", "host/usbh.c", "host/hub.c", "class/hid/hid_host.c")]
    subprocess.check_call([cc] + flags + ["-shared", "-o", lib] + srcs + [app_o])
    return lib


# A scripted low-speed boot keyboard: fixed descriptors (ours, for this
# check only), answering standard and HID requests, STALL otherwise.
DEV = bytes([18, 1, 0x10, 0x01, 0, 0, 0, 8, 0x09, 0x12, 0x01, 0x00, 0x00, 0x01, 0, 0, 0, 1])
REPORT_DESC = bytes([0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00,
                     0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02, 0x95, 0x01, 0x75, 0x08, 0x81, 0x01,
                     0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x25, 0x65, 0x05, 0x07, 0x19, 0x00, 0x29, 0x65,
                     0x81, 0x00, 0xC0])
CFG = bytes([9, 2, 34, 0, 1, 1, 0, 0x80, 50,
             9, 4, 0, 0, 1, 3, 1, 1, 0,
             9, 0x21, 0x11, 0x01, 0, 1, 0x22, len(REPORT_DESC), 0,
             7, 5, 0x81, 3, 8, 0, 10])


def test_glue_enumerates_a_scripted_device():
    f = _fetched()
    if f is None:
        pytest.skip("the outside projects are not fetched (bash scripts/peers_usb_fetch.sh)")
    with tempfile.TemporaryDirectory() as tmp:
        L = ctypes.CDLL(_build_lib(f["TUSB"][0], tmp))
        L.glue_x_data.restype = ctypes.POINTER(ctypes.c_uint8)
        L.glue_buf.restype = ctypes.POINTER(ctypes.c_uint8)
        L.glue_done.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_uint8), ctypes.c_int]
        L.glue_advance_ms.argtypes = [ctypes.c_uint32]
        buf = ctypes.create_string_buffer(1 << 18)
        log = []
        L.glue_init()
        L.glue_set_port(1, 1)
        L.glue_attach()
        resets, setups = 0, []
        reply, pos, toggle_in = b"", 0, 1
        addr = 0
        pending_addr = None
        for _ in range(20000):
            L.glue_task()
            n = L.glue_log_read(buf, len(buf))
            log.append(buf.raw[:n].decode("utf-8", "replace"))
            if L.glue_get(2) >= 1:
                break
            op = L.glue_next()
            if op == 0:
                L.glue_advance_ms(1)
                continue
            if op in (1, 2):
                resets += op == 1
                continue
            kind, daddr, ep, tog, ln = (L.glue_x(i) for i in range(5))
            if daddr != addr:
                L.glue_done(3, 0, None, 0)          # nobody at that address: time-out
                continue
            if kind == 0:
                s = bytes(L.glue_x_data()[:8])
                setups.append(s)
                wv, wl = s[2] | s[3] << 8, s[6] | s[7] << 8
                if s[1] == 6 and s[3] == 1:
                    reply = DEV[:wl]
                elif s[1] == 6 and s[3] == 2:
                    reply = CFG[:wl]
                elif s[1] == 6 and s[3] == 0x22:
                    reply = REPORT_DESC[:wl]
                elif s[0] & 0x80:
                    reply = None                     # STALL
                else:
                    reply = b""
                    if s[1] == 5:
                        pending_addr = wv
                pos = 0
                L.glue_done(0, 0, None, 0)
            elif kind == 1 and ep == 0:
                if reply is None:
                    L.glue_done(2, 0, None, 0)
                    continue
                if not (setups[-1][0] & 0x80):      # status stage of an OUT request
                    L.glue_done(0, 0, None, 1)
                    if pending_addr is not None:
                        addr, pending_addr = pending_addr, None
                    continue
                chunk = reply[pos:pos + 8]
                pos += len(chunk)
                arr = (ctypes.c_uint8 * 64)(*chunk)
                L.glue_done(0, len(chunk), arr, tog)
            elif kind == 1:
                arr = (ctypes.c_uint8 * 64)(0, 0, 4, 0, 0, 0, 0, 0)
                L.glue_done(0, 8, arr, tog)
            else:
                L.glue_done(0, 0, None, 0)
        text = "".join(log)
        assert resets >= 1, text
        assert addr == 1, text
        assert L.glue_get(1) == 1, "HID interface not mounted:\n" + text
        assert list(L.glue_buf(3)[:8]) == [0, 0, 4, 0, 0, 0, 0, 0], text
        names = [(s[0], s[1]) for s in setups]
        assert (0x00, 5) in names and (0x00, 9) in names and (0x21, 10) in names, names
        assert "Device configured" in text and "a" in text
