Tests for stage 3a (the CRC unit, SEMANTICS 0.13 15.10), which is on branch
`s3a` and not yet in `qa`'s RTL. They run on a checkout of a tree that has
the unit: copy `test/qa/Makefile` beside them, or move them up into
`test/qa/` when 3a merges (then `run_all.sh` picks them up).
`make -C test/qa MODULE=test_redteam_11` on s3a: 18 of 18 pass
(`redteam_11/run_all_2.log`).
