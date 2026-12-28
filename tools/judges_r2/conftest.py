"""Round 2's judges (docs/ROUND2.md) run in their own workflow (`round2`) and
by name; `pytest tools/` leaves them out, so the `check` job keeps its length.
KEYER_JUDGES=judges_r2 collects them."""
import os

import pytest

if os.environ.get("KEYER_JUDGES") != "judges_r2":
    collect_ignore_glob = ["test_judge_*.py"]


def pytest_collection_modifyitems(items):
    """A protocol that did not pass has no firmware in fw/round2/ (its last
    hand-in is in fw/round2/fail/): its judge keeps running the self-checks,
    and the other tests are skipped with that reason."""
    if os.environ.get("KEYER_FW_DIR"):
        return                                   # judging a hand-in: never skip
    fw = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "fw", "round2")
    for it in items:
        name = os.path.basename(str(it.fspath))
        pyid = name[len("test_judge_"):-3]
        if (name.startswith("test_judge_") and "selfcheck" not in it.name
                and os.path.exists(os.path.join(fw, "fail", pyid + ".s")) and not os.path.exists(os.path.join(fw, pyid + ".s"))):
            it.add_marker(pytest.mark.skip(reason="%s did not pass round 2; its last hand-in is fw/round2/fail/%s.s" % (pyid, pyid)))
