"""A fake `gh` for the #218 exam: prints the text in the file named by FAKE_GH_RAW, exit 0.

Run as: python fake_gh_raw.py <gh args>. Every call is appended to FAKE_GH_CALLS (one JSON list
per line). It lets a case hand `retro due` a reply that is valid JSON but not a list.
"""

import json
import os
import sys

with open(os.environ["FAKE_GH_CALLS"], "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
with open(os.environ["FAKE_GH_RAW"], encoding="utf-8") as f:
    sys.stdout.write(f.read())
