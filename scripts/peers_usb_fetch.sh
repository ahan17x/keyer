#!/usr/bin/env bash
# Fetch the outside USB host used by test/test_peers_usb.py: two open-source
# projects this repository did not write, each a GitHub codeload tarball at
# a pinned commit, checked against its sha256, unpacked outside git
# (default test/peers_usb_ext/, which .gitignore must list).
#
#   usbhostslave 2.2  Steve Fielding's OpenCores USB 1.1 host and function
#                     core (Verilog), from the freecores GitHub mirror of
#                     OpenCores; LGPL-2.1-or-later (the file headers). Its
#                     host half (usbHost) is the packet layer: SYNC, NRZI,
#                     bit stuffing, CRC5/CRC16, EOP, handshakes, low speed.
#   TinyUSB 0.21.0    hathach/tinyusb at tag 0.21.0; MIT. Its host stack
#                     (src/host/usbh.c, src/class/hid/hid_host.c) does the
#                     enumeration and the HID class requests, and its
#                     example examples/host/cdc_msc_hid/src/hid_app.c is the
#                     application that asks for keyboard reports.
#
# Nothing here is vendored into the repository; nothing is modified after
# unpacking. The glue between the two (test/peers_usb/hcd_sim.c, the host
# controller driver TinyUSB calls, and test/test_peers_usb.py, which runs
# the transactions on usbHost's registers) is ours.
#
# usage: bash scripts/peers_usb_fetch.sh [DIR]     (default test/peers_usb_ext)
set -euo pipefail

UHS_REV=3508a22f1c3df7cd3c86fd2e6e6a12e025c90305   # freecores/usbhostslave master, 2011-03-18, version 2.2
UHS_SHA256=64937e6e8c0da7c4c0ec6ad7efc7bd9c37e246ef73d4a64f32116deb8972aa5a
TUSB_REV=dae3f9a366bfcddbf9dcf1b48d7500286a849539  # hathach/tinyusb tag 0.21.0
TUSB_SHA256=efcaf00d35fc8f0e2d1ffc3c052f4dcb3672038ee567070dc0bf1cad1b403824

ROOT=$(cd "$(dirname "$0")/.." && pwd)
DEST=${1:-$ROOT/test/peers_usb_ext}
mkdir -p "$DEST"

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

fetch() {   # name repo rev sha256
  local name=$1 repo=$2 rev=$3 want=$4
  local tgz="$DEST/$name-$rev.tar.gz"
  local dir="$DEST/$name-$rev"
  if [ -d "$dir" ] && [ -f "$dir/.peers_usb_ok" ]; then
    echo "$name at $rev already in $dir"
    return
  fi
  if [ ! -f "$tgz" ] || [ "$(sha256 "$tgz")" != "$want" ]; then
    curl -sSfL -o "$tgz.part" "https://codeload.github.com/$repo/tar.gz/$rev"
    mv "$tgz.part" "$tgz"
  fi
  local got
  got=$(sha256 "$tgz")
  if [ "$got" != "$want" ]; then
    echo "sha256 of $tgz is $got, expected $want" >&2
    exit 1
  fi
  rm -rf "$dir"
  mkdir -p "$dir"
  tar -xzf "$tgz" -C "$dir" --strip-components 1
  touch "$dir/.peers_usb_ok"
  echo "$name at $rev in $dir (sha256 $got)"
}

fetch usbhostslave freecores/usbhostslave "$UHS_REV" "$UHS_SHA256"
fetch tinyusb hathach/tinyusb "$TUSB_REV" "$TUSB_SHA256"
