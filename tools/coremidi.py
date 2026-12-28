"""macOS CoreMIDI through ctypes, with no package to install: list the MIDI
destinations and sources, send bytes to a destination (the IAC Driver's
bus, which GarageBand reads), and listen to a source with the time each
packet arrived. For the live run of docs/BENCH.md 8.7 (tools/bench_live.py).

    python3 tools/coremidi.py list
    python3 tools/coremidi.py test "IAC Driver Bus 1"     a C4 for 0.3 s, heard back on the bus

Only CoreMIDI's C functions are used (MIDIClientCreate, MIDIOutputPortCreate,
MIDIInputPortCreate, MIDISend, MIDIPortConnectSource, the endpoint and
property getters), with the 256-byte-packet MIDIPacketList layout of
CoreMIDI/MIDIServices.h. Times are the host clock (mach_absolute_time),
converted to seconds.

SPDX-License-Identifier: Apache-2.0
"""

import ctypes
import ctypes.util
import sys
import threading
import time

_cm = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreMIDI"))
_cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
_sys = ctypes.cdll.LoadLibrary(ctypes.util.find_library("System"))

UInt32, SInt32, UInt64 = ctypes.c_uint32, ctypes.c_int32, ctypes.c_uint64
MIDIRef = UInt32
kCFStringEncodingUTF8 = 0x08000100

_cf.CFStringCreateWithCString.restype = ctypes.c_void_p
_cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, UInt32]
_cf.CFStringGetCString.restype = ctypes.c_bool
_cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, UInt32]
_cf.CFRelease.argtypes = [ctypes.c_void_p]
_cm.kMIDIPropertyName = ctypes.c_void_p.in_dll(_cm, "kMIDIPropertyName")
_cm.MIDIGetNumberOfDestinations.restype = ctypes.c_ulong
_cm.MIDIGetNumberOfSources.restype = ctypes.c_ulong
_cm.MIDIGetDestination.restype = MIDIRef
_cm.MIDIGetDestination.argtypes = [ctypes.c_ulong]
_cm.MIDIGetSource.restype = MIDIRef
_cm.MIDIGetSource.argtypes = [ctypes.c_ulong]
_cm.MIDIObjectGetStringProperty.argtypes = [MIDIRef, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_cm.MIDIObjectGetStringProperty.restype = SInt32
_cm.MIDIClientCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(MIDIRef)]
_cm.MIDIClientCreate.restype = SInt32
_cm.MIDIOutputPortCreate.argtypes = [MIDIRef, ctypes.c_void_p, ctypes.POINTER(MIDIRef)]
_cm.MIDIOutputPortCreate.restype = SInt32
_cm.MIDIInputPortCreate.argtypes = [MIDIRef, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(MIDIRef)]
_cm.MIDIInputPortCreate.restype = SInt32
_cm.MIDIPortConnectSource.argtypes = [MIDIRef, MIDIRef, ctypes.c_void_p]
_cm.MIDIPortConnectSource.restype = SInt32
_cm.MIDISend.argtypes = [MIDIRef, MIDIRef, ctypes.c_void_p]
_cm.MIDISend.restype = SInt32
_sys.mach_absolute_time.restype = UInt64


class _Timebase(ctypes.Structure):
    _fields_ = [("numer", UInt32), ("denom", UInt32)]


_tb = _Timebase()
_sys.mach_timebase_info(ctypes.byref(_tb))


def host_seconds(t=None):
    """mach_absolute_time (or a packet's timestamp) in seconds."""
    if t is None:
        t = _sys.mach_absolute_time()
    return t * _tb.numer / _tb.denom / 1e9


def _cfstr(s):
    return _cf.CFStringCreateWithCString(None, s.encode(), kCFStringEncodingUTF8)


def _name(ref):
    out = ctypes.c_void_p()
    if _cm.MIDIObjectGetStringProperty(ref, _cm.kMIDIPropertyName, ctypes.byref(out)) or not out.value:
        return "?"
    buf = ctypes.create_string_buffer(256)
    _cf.CFStringGetCString(out, buf, 256, kCFStringEncodingUTF8)
    _cf.CFRelease(out)
    return buf.value.decode(errors="replace")


def destinations():
    return [(_name(_cm.MIDIGetDestination(i)), _cm.MIDIGetDestination(i))
            for i in range(_cm.MIDIGetNumberOfDestinations())]


def sources():
    return [(_name(_cm.MIDIGetSource(i)), _cm.MIDIGetSource(i)) for i in range(_cm.MIDIGetNumberOfSources())]


def _find(pairs, want):
    for name, ref in pairs:
        if name == want:
            return ref
    for name, ref in pairs:
        if want.lower() in name.lower():
            return ref
    return None


class _Packet(ctypes.Structure):
    _pack_ = 4
    _fields_ = [("timeStamp", UInt64), ("length", ctypes.c_uint16), ("data", ctypes.c_uint8 * 256)]


class _PacketList(ctypes.Structure):
    _pack_ = 4
    _fields_ = [("numPackets", UInt32), ("packet", _Packet)]


_READPROC = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


class Midi:
    """One CoreMIDI client: send(bytes) to the destination named `dest`;
    if `listen` names a source, every packet that arrives on it is kept as
    (arrival seconds, bytes) in self.heard."""

    def __init__(self, dest, listen=None, client="Keyer"):
        self.client, self.out, self.inp = MIDIRef(), MIDIRef(), MIDIRef()
        err = _cm.MIDIClientCreate(_cfstr(client), None, None, ctypes.byref(self.client))
        if err:
            raise OSError("MIDIClientCreate: %d" % err)
        _cm.MIDIOutputPortCreate(self.client, _cfstr(client + " out"), ctypes.byref(self.out))
        self.dest = _find(destinations(), dest)
        if self.dest is None:
            raise OSError("no MIDI destination %r (have %s): is the IAC Driver online?"
                          % (dest, [n for n, _ in destinations()]))
        self.dest_name = _name(self.dest)
        self.heard, self.lock = [], threading.Lock()
        if listen:
            src = _find(sources(), listen)
            if src is None:
                raise OSError("no MIDI source %r" % listen)
            self._proc = _READPROC(self._read)
            _cm.MIDIInputPortCreate(self.client, _cfstr(client + " in"), self._proc, None, ctypes.byref(self.inp))
            _cm.MIDIPortConnectSource(self.inp, src, None)

    def _read(self, plist, ref_con, src_con):
        now = host_seconds()
        pl = ctypes.cast(plist, ctypes.POINTER(UInt32))
        n = pl[0]
        addr = plist + 4
        got = []
        for _ in range(n):
            p = _Packet.from_address(addr)
            got.append((now, bytes(p.data[:p.length])))
            addr += (8 + 2 + p.length + 3) & ~3
        with self.lock:
            self.heard += got

    def send(self, data):
        """Send bytes now (timestamp 0). Returns the host time just before."""
        pl = _PacketList()
        pl.numPackets = 1
        pl.packet.timeStamp = 0
        pl.packet.length = len(data)
        for i, b in enumerate(data):
            pl.packet.data[i] = b
        t = host_seconds()
        err = _cm.MIDISend(self.out, self.dest, ctypes.byref(pl))
        if err:
            raise OSError("MIDISend: %d" % err)
        return t

    def all_notes_off(self, channels=range(16)):
        for ch in channels:
            self.send(bytes([0xB0 | ch, 123, 0]))      # All Notes Off
            self.send(bytes([0xB0 | ch, 64, 0]))       # sustain pedal up


def main(argv):
    if argv[:1] == ["list"]:
        print("destinations:", [n for n, _ in destinations()])
        print("sources:", [n for n, _ in sources()])
        return 0
    if argv[:1] == ["test"]:
        name = argv[1] if len(argv) > 1 else "IAC Driver Bus 1"
        m = Midi(name, listen=name)
        t0 = m.send(bytes([0x90, 60, 100]))
        time.sleep(0.3)
        m.send(bytes([0x80, 60, 0]))
        time.sleep(0.1)
        print("sent a C4 to %s; heard back %s" % (m.dest_name,
              [("%.2f ms" % ((t - t0) * 1e3), b.hex(" ")) for t, b in m.heard]))
        return 0 if m.heard else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
