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

- [ ] **O4 (#434, D136): register the read-only GitHub App that reads private repositories. Do this when you connect a private repository, or now.** Until it exists, a private repository's tab shows "n/a" (or uses the O2 token), and nothing else breaks.
  1. GitHub, Settings, Developer settings, GitHub Apps, New GitHub App. Name: any free name (for example "Factory Reader <your login>"). Homepage URL: `https://factory.shashkist.com`. Untick "Webhook: Active". Repository permissions: Issues, Pull requests and Checks set to Read-only (Metadata: Read-only is added automatically); nothing else, no account permissions. "Where can this GitHub App be installed?": Any account (guests install it on their own repositories; it reads nothing until someone installs it). Create the App.
  2. On the App's page note the App ID and the slug (the last part of its public link). Under "Private keys", generate a private key; the browser saves a `.pem` file.
  3. In a terminal, store them on the repository that builds the dashboard (Learning Factory today):
     ```
     gh variable set FACTORY_APP_ID -R Shashkist/Learning_factory --body <app id>
     gh variable set FACTORY_APP_SLUG -R Shashkist/Learning_factory --body <slug>
     gh secret set FACTORY_APP_PRIVATE_KEY -R Shashkist/Learning_factory < <path to the .pem file>
     ```
     Then delete the `.pem` file (or move it into your password manager). Never paste the key into a chat, a file in a repository, or a command line.
  4. Install the App (its public page, Install) on your own private repositories, choosing "Only select repositories".
  Check: after #434 and Learning Factory #829 ship, the next dashboard build shows the private repository's counts instead of "n/a", and the page shows an "Authorize repository" button.

- [ ] **O5 (#435, D136): the Hub's Supabase project. Do this when #437 starts; the code and its tests come first.** Until it exists, the Hub parts skip their live deploy with one line saying so.
  1. Create a Supabase project on your own account (free plan is enough to start; it pauses after a week without use), named `factory-hub`, in an EU region.
  2. Authentication, Providers: enable GitHub (create a GitHub OAuth App with the callback address the Supabase page shows) and Google (an OAuth client in Google Cloud with the same callback). Only the redirect address `https://factory.shashkist.com` is allowed.
  3. The project address and the public (publishable) key are public by design: `gh variable set SUPABASE_URL -R Shashkist/factory --body <address>` and `gh variable set SUPABASE_PUBLISHABLE_KEY -R Shashkist/factory --body <key>`.
  4. For CI deploys of migrations and functions: create a Supabase access token and run `gh secret set SUPABASE_ACCESS_TOKEN -R Shashkist/factory` (paste at the prompt), and `gh secret set SUPABASE_DB_PASSWORD -R Shashkist/factory` the same way. The service role key is never stored anywhere outside Supabase.
  Check: the deploy step of #437 reports the migrations applied; signing in on the page with GitHub works after #438.

## Questions

(none yet)
