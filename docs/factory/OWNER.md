# Waiting for the owner

Items only the owner can do (secrets, DNS, money, account and repository settings). The factory adds an item with the exact steps, labels the issue `status:needs-owner`, and moves on. Tick the box when done.

## Actions

- [x] **O1 (#10, D40): make three checks required on `main`.** **Done 2026-12-04 (owner delegated, D124): applied as written; `gh api repos/Shashkist/factory/branches/main/protection --jq '.required_status_checks.contexts'` lists the three names, `enforce_admins` is false.** Run once, as the repository admin:
  ```bash
  gh api -X PUT repos/Shashkist/factory/branches/main/protection --input - <<'JSON'
  {"required_status_checks": {"strict": false, "contexts": ["Lint, types, unit tests", "exam-integrity / exam-integrity", "acceptance / gate"]},
   "enforce_admins": false, "required_pull_request_reviews": null, "restrictions": null}
  JSON
  ```
  `enforce_admins: false` keeps the direct `docs/factory/*` state pushes working. Check: `gh api repos/Shashkist/factory/branches/main/protection --jq '.required_status_checks.contexts'` lists the three names.
- [x] **O2 (#147, D59): a read token for private repositories. Do this only when you connect a private repository.** **Not needed now (owner delegated, D124): no private repository is connected (Shashkist/oc-trial-b is public). Untick this box when a private repository is connected.** Until it exists, a private repository's tab shows "n/a", and nothing else breaks.
  1. GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token. Set "Resource owner" to the private repository's owner. Under "Only select repositories", pick that repository (or those repositories). Set "Repository permissions" to Issues: Read-only and Pull requests: Read-only (Metadata: Read-only is added automatically). Choose an expiry and set a reminder to renew it.
  2. Store it as a secret of the repository that builds the dashboard (Learning Factory today). Run `gh secret set FACTORY_PRIVATE_READ_TOKEN -R Shashkist/Learning_factory` and paste the token at the prompt. Never put it in a file or on the command line.
  3. One token reads only one owner's repositories. A private repository of another owner keeps showing "n/a" unless the token's owner covers it.
  Check: after the next dashboard build, the private repository's tab shows numbers instead of "n/a".

- [x] **O3 (#140, D79): a second runner's live lane. Do this only when a second runner exists.** **Deferred (owner delegated, D124): no permanent second runner exists; the OpenCode trials run on throwaway machines or the laptop, and a server key for a throwaway runner is not added. Untick this box when a second runner is kept.** Until then the page shows `live.json` alone, and nothing else breaks (no `feeds.json` is a supported state).
  1. Make a new key pair on the second runner, used for nothing else. Never reuse the first runner's key.
  2. On the server, add the public half to the account that serves the page, as one line of its authorized keys file, restricted to one forced command that writes at most 256 KiB of standard input to a temporary file and renames it onto one file, the same shape as the first runner's key (same account):
     ```
     restrict,command="head -c 262144 > <web-root>/live-<name>.json.tmp && mv -f <web-root>/live-<name>.json.tmp <web-root>/live-<name>.json" <key-type> <public-key> <comment>
     ```
     `<name>` is lower case letters, digits and `-`, at most 24 characters (for example `vps`); `<web-root>` is the folder that already holds `live.json`. The first runner's line stays as it is.
  3. Beside `live.json`, write `feeds.json`, a plain list of the feed file names, at most 4:
     ```
     ["live-vps.json"]
     ```
  4. On the second runner, set `FACTORY_RUNNER_AGENT` and `FACTORY_RUNNER_HOST` (letters, digits, `.`, `_`, `-`, up to 32 characters; the lane is headed `<agent> @ <host>`), then run `factory-tools progress publish --host <account>@<server>` with that key (to label the lane's default-repository issues, put `FACTORY_RUNNER_REPO=<owner>/<name>` in front of that one command, not in the whole environment) (the account of step 2 and the server that serves the page). For a private repository, also set `LF_REPOS_FILE` on that machine to the file that lists the repositories, so private titles are redacted before they leave it.
  Check: the page shows a second lane headed with the agent and host, under the first lane.

## Questions

(none yet)
