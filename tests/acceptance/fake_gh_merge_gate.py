"""A fake `gh` for the merge gate exam: pull requests, commit files and issue comments.

Run as: python fake_gh_merge_gate.py <gh args>, with FAKE_GH_STATE pointing at a JSON state file:

    {"default": "owner/name", "calls": [], "writes": [],
     "repos": {"owner/name": {
         "prs": {"9": {<pull request fields>}},
         "commits": {"<oid>": ["path", ...]},
         "issues": {"5": [<comment objects>]}}}}

* `pr view <n> ... --json <fields>` (`<n>` may also be `#<n>` or a pull request URL) returns ONE
  object with every stored field plus `number`, whatever fields were asked for
  (the gate must not depend on --jq or on the field list).
* `api repos/<owner>/<repo>/commits/<oid>` returns {"files": [{"filename": ...}]}. Like the
  real `gh api` (which has no -R flag), a full path resolves to the repository named in the
  path (case-insensitive, with or without -R); an unknown repository fails. Only the
  `{owner}/{repo}` placeholder resolves to the -R repository or the default (gh fills it
  from the current checkout itself).
* The repository a `pr view` call resolved to is remembered (`resolved` in the state file).
  A later `api` call whose repository (named in the path, or the placeholder's default)
  differs from it is refused, as the real `gh` would read another repository's commits. So
  a gate that reads `repos/<other>/commits/...` for a PR in `<repo>`, or that uses the
  placeholder while `--repo` points elsewhere, fails.
* A commit entry is a path (served as {"filename": path}) or a full file object (served as is,
  e.g. {"status": "renamed", "filename": new, "previous_filename": old}).
* A commit answer carries `"parents": [{"sha": ...}, ...]` (on every page, as GitHub's does) when
  the repository entry `parents` (`{"<oid>": ["<sha>", ...]}`) has the commit (#294). An entry
  whose value is null leaves the key out of that commit's answer; a commit without an entry
  is served as before (no `parents` key), so older fixtures keep their meaning.
* `api repos/<o>/<r>/actions/runs/<id>` returns the run stored under `runs` for that repository
  (`{"runs": {"o/r": {"<id>": {...}}}}`; a missing one is a 404). `api repos/<o>/<r>/contents/
  <path>?ref=<sha>` returns the file stored under `contents` (`{"o/r": {"<path>@<sha>": text}}`):
  JSON with base64 `content` by default, the raw text when a `-H Accept: ...raw` header is
  given; the ref is required (percent-escapes in it are decoded); a missing file fails with
  `gh: Not Found (HTTP 404)` on stderr, as real gh does. A stored value that is a dict is served
  specially: {"__error__": text, "__code__": n} fails with that text (exit code n, default 1),
  {"__json__": obj} prints obj as is (a directory listing, bad base64 ...). The JSON of a text
  entry carries `"type": "file"` as GitHub's does (#190, D83).
  `api repos/<o>/<r>/compare/main...<sha>` returns {"status": ...}
  from `compare` (`{"o/r": {"<sha>": "behind"}}`; a base other than `main` or an unknown sha is a
  404). Actions runs and contents are only served for the repository the pull request is in; the
  workflows repository's compare is served for any known repository.
* `api repos/<o>/<r>/actions/jobs/<id>` returns the job stored under `jobs` for that repository
  (`{"jobs": {"o/r": {"<id>": {...}}}}`; a missing one is a 404; an entry `{"__error__": "<text>"}`
  fails with that text, as a server error would). Served like the runs (#86).
* CI runs of a branch (#214), stored per repository under `ci_runs` (a list of
  {"databaseId", "headSha", "headBranch", "workflowName", "status", "conclusion", "event"}),
  are served two ways, both filtered by the branch and workflow asked for (an unasked filter
  returns everything): `run list [--branch B] [--workflow W|-w W] [--json f,...] [--limit n]`
  prints the list with those keys; `api repos/<o>/<r>/actions/runs?branch=B` prints
  {"total_count", "workflow_runs": [...]} with the same runs as GitHub names them (`id`,
  `head_sha`, `head_branch`, `name`, `status`, `conclusion`, `event`). A repository entry
  `ci_runs_error` (text) makes both fail with that text. Without `ci_runs` they answer 404.
  A repository entry `ci_runs_raw` (text, #245) makes the `api` form answer exactly that text
  (an empty answer, say) instead of the listing; absent, nothing changes.
* `api repos/<o>/<r>/pulls/<n>` returns {"number": n, "commits": <count>} (#191): the number of
  commits the pull request really has, from the repository entry `pulls` (`{"9": {"commits":
  105}}`; without it, the number of commits `pr view` lists). Unlike `pr view --json commits`,
  which the real gh caps at 100, the count is not capped. The whole object is printed whatever
  --jq says. A repository entry `pulls_error` (text) makes the call fail with that text.
* `api` accepts `--paginate`. A commit's files are served in pages of `file_page` files (the
  repository entry key, default 300, GitHub's own page for a commit): with `--paginate` one JSON
  object per page, concatenated with no separator ({"files": [...page...]}),
  as the real gh prints them; without it only the first page. A repository entry `page_errors`
  (`{"<oid>": 2}`) makes reading that page of that commit fail (exit 1, `HTTP 502`) after the
  earlier pages were printed (#222). Short lists are one page, as before.
* `pr view --json commits` lists at most `pr_view_cap` commits (repository entry, default: no cap
  so older exams keep their meaning; the real gh caps at 100). `pulls/<n>`'s count (without a
  `pulls` entry) is the uncapped number. `api [--paginate] repos/<o>/<r>/pulls/<n>/commits`
  lists all of them (`[{"sha": oid}, ...]`, one array per page of 100 with --paginate).
* `issue view <n> --json comments` returns {"comments": [...]} (empty for an unknown issue).
* `pr list --state closed|open|all [--limit N] --json <fields>` (#427) lists the repository's pull
  requests of that state (closed = state CLOSED, merged ones are state MERGED), newest number
  first, at most `--limit` (default 30, as the real gh), each with the requested fields. Any other
  flag (for example `--search`) is refused. A repository entry `pr_list_error` makes it fail.
* Anything that writes (pr merge, comment, review, edit, close, api -X ...) is recorded in
  `writes` and refused: the gate is read-only.
Every call is recorded in `calls`, except compare calls (`workflow_calls`).
"""

import base64
import json
import os
import sys
from urllib.parse import unquote

STATE = os.environ["FAKE_GH_STATE"]
args = sys.argv[1:]
WRITES = {"merge", "comment", "review", "edit", "close", "reopen", "ready", "create"}

with open(STATE, encoding="utf-8") as f:
    s = json.load(f)
# A compare call reads the workflows repository, not the pull request's: it is recorded in
# `workflow_calls`, so `calls` keeps listing only reads of the pull request's own repository.
is_compare = len(args) > 1 and args[0] == "api" and any("/compare/" in a for a in args)
s.setdefault("workflow_calls", [])
s["calls" if not is_compare else "workflow_calls"].append(args)


def save() -> None:
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f)


def fail(msg: str, code: int = 1) -> None:
    save()
    sys.stderr.write("fake gh: " + msg + "\n")
    sys.exit(code)


scope = None
for flag in ("-R", "--repo"):
    if flag in args:
        scope = args[args.index(flag) + 1]
repo = scope or s["default"]
known = {k.lower(): v for k, v in s["repos"].items()}


def lookup(name: str) -> dict:
    found = known.get(name.lower())
    if found is None:
        fail("Could not resolve to a Repository with the name '" + name + "'")
    return found


group = args[0] if args else ""
second = args[1] if len(args) > 1 else ""
if (
    group in WRITES
    or second in WRITES
    or "-X" in args
    or "--method" in args
    or "-f" in args
    or "-F" in args
    or "--field" in args
    or group == "auth"
):
    s["writes"].append(args)
    fail("the merge gate is read-only: refused " + " ".join(args), 3)

if args[:2] == ["pr", "view"]:
    state = lookup(repo)
    # Like the real gh: `9`, `#9` and a pull request URL name the same pull request (#102).
    key = args[2].rstrip("/").rsplit("/", 1)[-1].lstrip("#")
    pr = state["prs"].get(key)
    if pr is None:
        fail("no pull request " + args[2])
    s["resolved"] = repo
    save()
    cap = state.get("pr_view_cap")
    if cap is not None and "commits" in pr:
        pr = {**pr, "commits": pr["commits"][:cap]}
    print(json.dumps({"number": int(key), **pr}))
elif args[:2] == ["pr", "list"]:
    # #427: `gh pr list --state closed --limit N --json <fields>`, newest number first, the
    # default limit 30 as the real gh. The real `--state closed` also returns merged pull
    # requests; this fake lists only the closed, not merged, ones, and the gate must filter on
    # `mergedAt`/`state` itself. Only --state, --limit and --json (and -R) are supported;
    # --search is not (it would be refused).
    state = lookup(repo)
    if "pr_list_error" in state:
        fail(state["pr_list_error"])
    rest = [a for a in args[2:] if a not in ("-R", "--repo")]
    known_flags = ("--state", "-s", "--limit", "-L", "--json")
    unsupported = [a for a in rest if a.startswith("-") and a not in known_flags]
    if unsupported:
        fail("unsupported pr list flag " + unsupported[0])

    def flag(names, default=None):
        return next((args[i + 1] for i, a in enumerate(args) if a in names), default)

    want = flag(("--state", "-s"), "open").lower()
    limit = int(flag(("--limit", "-L"), "30"))
    fields = [f for f in (flag(("--json",)) or "").split(",") if f]
    if not fields:
        fail("pr list needs --json fields here")
    rows = []
    for key, pr in state["prs"].items():
        st = str(pr.get("state") or "OPEN").upper()
        if want in ("all", st.lower()) or (want == "closed" and st == "CLOSED"):
            rows.append({"number": int(key), **pr})
    rows.sort(key=lambda r: -r["number"])
    save()
    print(json.dumps([{f: r.get(f) for f in fields} for r in rows[:limit]]))
elif args[:2] == ["run", "list"]:
    state = lookup(repo)
    if s.get("resolved") and repo.lower() != s["resolved"].lower():
        fail("run list in " + repo + " but the pull request is in " + s["resolved"])
    if "ci_runs_error" in state:
        fail(state["ci_runs_error"])
    if "ci_runs" not in state:
        fail("404 no runs")
    want_branch = next((args[i + 1] for i, a in enumerate(args) if a == "--branch"), None)
    want_wf = next((args[i + 1] for i, a in enumerate(args) if a in ("--workflow", "-w")), None)
    save()
    print(json.dumps([
        r for r in state["ci_runs"]
        if want_branch in (None, r.get("headBranch")) and want_wf in (None, r.get("workflowName"))
    ]))
elif group == "api":
    path = next((a for a in args[1:] if a.startswith("repos/")), None)
    if path is None:
        fail("unsupported api call: " + " ".join(args))
    if path.startswith("repos/{owner}/{repo}/"):
        path = "repos/" + repo + path[len("repos/{owner}/{repo}"):]
    parts = path.split("?")[0].split("/")
    target = "/".join(parts[1:3])
    kind = parts[3] if len(parts) > 3 else ""
    state = lookup(target)
    if kind not in ("commits", "actions", "contents", "compare", "pulls"):
        fail("unsupported api call: " + " ".join(args))
    # Only the workflows repository (compare) may differ from the pull request's repository.
    if kind != "compare" and s.get("resolved") and target.lower() != s["resolved"].lower():
        fail("api read " + target + " but the pull request is in " + s["resolved"])
    if kind == "pulls":
        if "pulls_error" in state:
            fail(state["pulls_error"])
        number = parts[4] if len(parts) >= 5 else ""
        listed = state["prs"].get(number)
        if listed is None:
            fail("404 no pull request " + number)
        if len(parts) == 6 and parts[5] == "commits":
            save()
            allc = [{"sha": c["oid"]} for c in listed["commits"]]
            pages = [allc[i : i + 100] for i in range(0, len(allc), 100)] or [[]]
            if "--paginate" not in args:
                pages = pages[:1]
            sys.stdout.write("".join(json.dumps(p) for p in pages))
            sys.exit(0)
        if len(parts) != 5:
            fail("unsupported api call: " + " ".join(args))
        count = state.get("pulls", {}).get(number, {}).get("commits", len(listed["commits"]))
        save()
        print(json.dumps({"number": int(number), "commits": count}))
    elif kind == "commits":
        oid = path.rsplit("/commits/", 1)[1].split("?")[0]
        if oid not in state["commits"]:
            fail("no commit " + oid)
        entries = [{"filename": f} if isinstance(f, str) else f for f in state["commits"][oid]]
        size = state.get("file_page", 300)
        pages = [entries[i : i + size] for i in range(0, len(entries), size)] or [[]]
        if "--paginate" not in args:
            pages = pages[:1]
        bad = state.get("page_errors", {}).get(oid)
        listed_parents = state.get("parents", {}).get(oid)
        for n, chunk in enumerate(pages, 1):
            if bad == n:
                save()
                sys.stdout.flush()
                fail("gh: HTTP 502 reading page " + str(n) + " of commit " + oid)
            answer = {"files": chunk}
            if listed_parents is not None:
                answer["parents"] = [{"sha": p} for p in listed_parents]
            sys.stdout.write(json.dumps(answer))
        save()
    elif kind == "compare":
        base, _, sha = "/".join(parts[4:]).partition("...")
        status = s.get("compare", {}).get(target.lower(), {}).get(sha)
        if base != "main" or status is None:
            fail("404 compare " + "/".join(parts[4:]))
        save()
        print(json.dumps({"status": status, "ahead_by": 0, "behind_by": 0}))
    elif kind == "actions":
        if len(parts) == 5 and parts[4] == "runs":
            if "ci_runs_error" in state:
                fail(state["ci_runs_error"])
            if "ci_runs" not in state:
                fail("404 no runs")
            if "ci_runs_raw" in state:
                save()
                sys.stdout.write(state["ci_runs_raw"])
                sys.exit(0)
            query = path.split("?", 1)[1] if "?" in path else ""
            want = next((q[7:] for q in query.split("&") if q.startswith("branch=")), None)
            save()
            listed = [
                {"id": r["databaseId"], "head_sha": r["headSha"], "head_branch": r["headBranch"],
                 "name": r["workflowName"], "status": r["status"],
                 "conclusion": r["conclusion"], "event": r["event"]}
                for r in state["ci_runs"] if want in (None, r["headBranch"])
            ]
            print(json.dumps({"total_count": len(listed), "workflow_runs": listed}))
            sys.exit(0)
        if len(parts) != 6 or parts[4] not in ("runs", "jobs"):
            fail("unsupported api call: " + " ".join(args))
        what = "workflow run" if parts[4] == "runs" else "job"
        found = s.get(parts[4], {}).get(target.lower(), {}).get(parts[5])
        if found is None:
            fail("404 no " + what + " " + parts[5])
        if "__error__" in found:
            fail(found["__error__"])
        save()
        print(json.dumps(found))
    else:
        file_path = "/".join(parts[4:])
        query = path.split("?", 1)[1] if "?" in path else ""
        ref = unquote(next((q[4:] for q in query.split("&") if q.startswith("ref=")), ""))
        text = s.get("contents", {}).get(target.lower(), {}).get(file_path + "@" + ref)
        if text is None:
            fail("gh: Not Found (HTTP 404): no file " + file_path + " at ref '" + ref + "'")
        if isinstance(text, dict) and "__error__" in text:
            fail(text["__error__"], text.get("__code__", 1))
        save()
        if isinstance(text, dict):
            print(json.dumps(text["__json__"]))
            sys.exit(0)
        headers = [args[i + 1] for i, a in enumerate(args) if a in ("-H", "--header")]
        if any("raw" in h for h in headers):
            sys.stdout.write(text)
        else:
            b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
            chunks = [b64[i : i + 60] for i in range(0, len(b64), 60)]
            wrapped = "\n".join(chunks) + "\n"
            print(json.dumps({"type": "file", "path": file_path, "encoding": "base64",
                              "content": wrapped}))
elif args[:2] == ["issue", "view"]:
    state = lookup(repo)
    save()
    print(json.dumps({"comments": state["issues"].get(args[2].lstrip("#"), [])}))
else:
    fail("unsupported " + " ".join(args), 2)
