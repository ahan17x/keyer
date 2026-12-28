#!/usr/bin/env python3
"""Fetch a page and every local file it references (src=, href=, fetch(...)),
as a browser opening it would; exit 1 if any fails. For tools/qa/clean_steps.sh
(Q-009 item 3): a fresh machine has no browser, so this stands in for "open
http://localhost:8000/playground/". External URLs (the Pyodide CDN) are listed,
not fetched. Owned by the QA session."""
import re
import sys
import urllib.request

base = sys.argv[1]
page = urllib.request.urlopen(base, timeout=30).read().decode()
print("page", len(page), "bytes")
refs = set(re.findall(r'(?:src|href)\s*=\s*["\']([^"\'#]+)["\']', page))
refs |= set(re.findall(r'fetch\(\s*["\']([^"\']+)["\']', page))
bad = 0
for r in sorted(refs):
    if r.startswith(("http:", "https:", "//", "mailto:", "data:")):
        print("external, not fetched:", r)
        continue
    u = urllib.request.urljoin(base, r)
    try:
        n = len(urllib.request.urlopen(u, timeout=30).read())
        print("ok", n, u)
    except Exception as e:  # noqa: BLE001
        bad += 1
        print("FAIL", u, e)
sys.exit(1 if bad else 0)
