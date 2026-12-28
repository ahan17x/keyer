"""Round 2's judges (docs/ROUND2.md) run in their own workflow (`round2`) and
by name; `pytest tools/` leaves them out, so the `check` job keeps its length.
KEYER_JUDGES=judges_r2 collects them."""
import os

if os.environ.get("KEYER_JUDGES") != "judges_r2":
    collect_ignore_glob = ["test_judge_*.py"]
