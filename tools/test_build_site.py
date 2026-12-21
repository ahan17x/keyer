"""tools/build_site.py: the page builds from the repo, and every link on it points
to a file of the repo and a line that exists (docs/FACTORY.md, F-012 7).

SPDX-License-Identifier: Apache-2.0
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import build_site as ks  # noqa: E402

ROOT = os.path.dirname(HERE)

BASE = "https://example.invalid/blob/HEAD/"


def test_every_link_points_to_a_line_that_exists():
    page = ks.build(BASE)
    links = re.findall(r'href="([^"]+)"', page)
    assert len(links) > 20
    for href in links:
        assert href.startswith(BASE), href
        rel, _, frag = href[len(BASE):].partition("#")
        path = os.path.join(ROOT, rel)
        assert os.path.isfile(path), rel
        if frag:
            n = int(frag[1:])
            with open(path) as f:
                assert 1 <= n <= len(f.read().split("\n")), href


def test_no_script_and_nothing_loaded_from_elsewhere():
    page = ks.build(BASE)
    assert "<script" not in page and "src=" not in page and "@import" not in page
