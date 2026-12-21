# Judges written, protocol not yet judged

Each folder holds a finished judge writer's output (TASK.md, the hidden
judge, facts.md, report.md; the fetched sources in fetch/ are not kept)
for a tier 2 protocol whose blind writer has not handed in. A session
resuming copies a folder to `$FACTORY_WORK/<folder>/judge/`, builds the
sandbox from its TASK.md (docs/FACTORY.md, "Resuming", step 2) and
starts a fresh blind writer. The judge moves to `tools/judges/` only when
the protocol is committed; here pytest does not collect it, and no writer
sandbox contains this folder. Delete a folder once its protocol is
committed.
