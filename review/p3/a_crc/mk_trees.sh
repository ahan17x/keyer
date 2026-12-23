#!/bin/bash
# review/p3/a_crc/mk_trees.sh T
# Builds, under directory T (created), from git objects only:
#   T/s5/src    src/ at keyer-s5 (the frozen chip)
#   T/mb/src    src/ at the merge base of keyer-s5 and origin/s3a (= keyer-s4)
#   T/s3a/src   src/ at origin/s3a (stage 3a as it was pushed)
#   T/reb/src   keyer-s5 with s3a's src/ diff applied (git apply, no fuzz
#               allowed beyond line offsets) and keyer_crc.v replaced by
#               review/p3/a_crc/rtl/keyer_crc.v: "s3a with the fix, rebased"
# and prints what the apply reported. Also lists the files a full merge of
# origin/s3a into keyer-s5 would conflict in (git merge-tree, in memory:
# no ref, index or working-tree change).
set -eu
cd "$(dirname "$0")/../../.."
T=$1; mkdir -p "$T"
MB=$(git merge-base keyer-s5 origin/s3a)
echo "merge base $MB ($(git describe --tags --exact-match "$MB" 2>/dev/null || echo untagged));" \
     "keyer-s5 is $(git rev-list --count "$MB"..keyer-s5) commits ahead of it, origin/s3a $(git rev-list --count "$MB"..origin/s3a)"
for t in s5:keyer-s5 mb:$MB s3a:origin/s3a reb:keyer-s5; do
  d=${t%%:*}; r=${t#*:}
  rm -rf "$T/$d"; mkdir -p "$T/$d"; git archive "$r" src | tar -x -C "$T/$d"
done
git diff "$MB" origin/s3a -- src > "$T/s3a_src.patch"
echo "== git apply of s3a's src/ diff on keyer-s5:"
(cd "$T/reb" && git apply -v "$T/s3a_src.patch" 2>&1)
cp review/p3/a_crc/rtl/keyer_crc.v "$T/reb/src/keyer_crc.v"
echo "== src/ changes on the keyer-s5 side since the merge base:"
git diff --stat "$MB" keyer-s5 -- src | cat
echo "== files a merge of origin/s3a into keyer-s5 conflicts in (git merge-tree):"
git merge-tree --write-tree --name-only keyer-s5 origin/s3a | sed -n '2,/^$/p' | sed '/^$/d' || true
