"""A fake `gh` for the #417 exam: the #171/#286 fake plus the two workflow-file reads.

Run as: python fake_gh_flaky_files.py <gh args>, FAKE_GH_STATE pointing at the state file of
fake_gh_flaky.py. Beside it, `<state>.files.json` (written once by the exam, never changed):

    {"run_paths": {"<run id>": ".github/workflows/ci.yml"},
     "contents": {"<path>": "<file text>"}}

`gh api repos/<owner/name>/actions/runs/<id>` answers {"path": <run_paths[id]>} (as GitHub does,
the run's own workflow file); a run that is not listed fails (HTTP 404).
`gh api repos/<owner/name>/contents/<path>?ref=<sha>` answers {"content": <base64 of the text>}
for a path in `contents`, whatever the repository and the ref (the exam does not pin which
repository or SHA the called workflow is read from: the caller's SHA or the pin of its `uses:`);
any other path fails (HTTP 404), which is how the exam makes a file unreadable.
Every other call goes to fake_gh_flaky.py unchanged.
"""

import base64
import json
import os
import runpy
import sys
from pathlib import Path
from urllib.parse import unquote

args = sys.argv[1:]
HERE = Path(__file__).resolve().parent

if args[:1] == ["api"] and len(args) > 1:
    with open(os.environ["FAKE_GH_STATE"] + ".files.json", encoding="utf-8") as f:
        table = json.load(f)
    url = unquote(args[1])
    parts = url.split("?")[0].split("/")
    if len(parts) >= 6 and parts[0] == "repos" and parts[3:5] == ["actions", "runs"]:
        path = table["run_paths"].get(parts[5])
        if path is None:
            sys.stderr.write("fake gh: HTTP 404: run not found\n")
            sys.exit(1)
        print(json.dumps({"path": path}))
        sys.exit(0)
    if len(parts) >= 5 and parts[0] == "repos" and parts[3] == "contents":
        text = table["contents"].get("/".join(parts[4:]))
        if text is None:
            sys.stderr.write("fake gh: HTTP 404: Not Found\n")
            sys.exit(1)
        coded = base64.encodebytes(text.encode("utf-8")).decode("ascii")
        print(json.dumps({"content": coded, "encoding": "base64"}))
        sys.exit(0)
    sys.stderr.write("fake gh: unsupported api " + url + "\n")
    sys.exit(2)

sys.argv = [str(HERE / "fake_gh_flaky.py"), *args]
runpy.run_path(str(HERE / "fake_gh_flaky.py"), run_name="__main__")
