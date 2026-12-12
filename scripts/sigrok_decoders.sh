#!/usr/bin/env bash
# Fetch libsigrokdecode's decoders/ at the commit verification layer 10 is
# written against, for `scripts/sigrok_check.py --decoders DIR`.
#
# Why not the packaged decoders: Ubuntu 24.04 and Homebrew ship
# libsigrokdecode 0.5.3 (2019-12-11), whose ps2 decoder takes the start bit
# of a frame that follows another at once as the end of the first, and loses
# step (fixed upstream on 2020-01-04, commit 4370348c4f; docs/BUGS.md). The
# decoders are Python run by the installed library, which puts
# SIGROKDECODE_DIR first on its search path; both use decoder API 3.
#
# The commit is fetched by its hash from the GitHub mirror of sigrok's
# repository (docs/FACTS.md, section 9), so the content is fixed.
#
# usage: bash scripts/sigrok_decoders.sh DIR      (DIR receives the decoders)
set -euo pipefail
REV=71f451443029322d57376214c330b518efd84f88     # master, 2024-10-01
URL=https://github.com/sigrokproject/libsigrokdecode.git
DEST=${1:?usage: sigrok_decoders.sh DIR}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git -C "$tmp" init -q
git -C "$tmp" fetch -q --depth 1 "$URL" "$REV"
test "$(git -C "$tmp" rev-parse FETCH_HEAD)" = "$REV"
if [ -e "$DEST" ] && [ -n "$(ls -A "$DEST")" ]; then
  echo "$DEST exists and is not empty" >&2
  exit 1
fi
mkdir -p "$DEST"
git -C "$tmp" archive FETCH_HEAD decoders | tar -x -C "$tmp"
cp -R "$tmp/decoders/." "$DEST/"
echo "libsigrokdecode decoders at $REV in $DEST ($(ls "$DEST" | wc -l | tr -d ' ') entries)"
