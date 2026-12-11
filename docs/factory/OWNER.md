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
  1. Open the prepared page `create-factory-app.html` (the laptop's session scratchpad; it holds only the App description, no secret) in a browser signed in to GitHub as Shashkist, press "Create on GitHub", and confirm on GitHub. It creates "Shashkist Factory Reader" (slug `shashkist-factory-reader`): read-only Metadata, Issues, Pull requests and Checks, webhook off, installable on any account. GitHub then opens `https://factory.shashkist.com/?code=<code>&state=factory-o4`; copy the code (one use, one hour).
  2. In the terminal, turn the code into the App and store its private key straight into the secret, without the key ever being shown or saved to a file:
     ```
     gh api -X POST app-manifests/<code>/conversions --jq .pem | gh secret set FACTORY_APP_PRIVATE_KEY -R Shashkist/Learning_factory
     ```
     The same response also holds a webhook secret and an OAuth client secret; neither is used, and they are not stored.
  3. The App ID and slug are not secret; the factory sets them: `gh variable set FACTORY_APP_ID -R Shashkist/Learning_factory --body <app id>` and `gh variable set FACTORY_APP_SLUG -R Shashkist/Learning_factory --body shashkist-factory-reader` (the ID is read from `gh api apps/shashkist-factory-reader --jq .id`).
  4. Install the App (its public page, Install) on your own private repositories, choosing "Only select repositories".
  Check: after #434 and Learning Factory #829 ship, the next dashboard build shows the private repository's counts instead of "n/a", and the page shows an "Authorize repository" button.

- [ ] **O5 (#435, D136 amendment 1): the Hub uses the Jewish soul app's Supabase project, with its own schema `factory`. Do this when #437 starts; the code and its tests come first.** Until it exists, the Hub parts skip their live deploy with one line saying so.
  1. In that Supabase project: API settings, Exposed schemas: add `factory`. Authentication, URL configuration: add `https://factory.shashkist.com` to the redirect addresses. Authentication, Providers: GitHub and Google enabled (they are shared with the Jewish soul app's sign-in).
  2. In the factory repository, an environment `hub` that only `main` may deploy from, so a job on an agent's branch can never read its secrets:
     ```
     gh api -X PUT repos/Shashkist/factory/environments/hub -F "deployment_branch_policy[protected_branches]=false" -F "deployment_branch_policy[custom_branch_policies]=true"
     gh api -X POST repos/Shashkist/factory/environments/hub/deployment-branch-policies -f name=main
     ```
  3. The values, in that environment only (paste each secret at the prompt; never on the command line):
     ```
     gh variable set SUPABASE_URL -R Shashkist/factory --env hub --body <project address>
     gh secret set SUPABASE_SERVICE_ROLE_KEY -R Shashkist/factory --env hub
     gh secret set SUPABASE_DB_URL -R Shashkist/factory --env hub
     ```
     `SUPABASE_DB_URL` is the database connection string the migrations need (the service role key cannot change tables). Use the project's **Session pooler** string (Connect, Session pooler, port 5432): GitHub's hosted runners have no IPv6 and the direct database address is IPv6 only. Then start the first deploy once: `gh workflow run hub.yml -R Shashkist/factory --ref main` (D150 amendment 1). The page itself uses only the public (publishable) key, which #438 reads from the project's settings.
  Check: the deploy job of #437 (environment `hub`, on main) reports the migrations applied to schema `factory`; signing in on the page with GitHub works after #438.
- [ ] **O6 (#438, D157): turn on sign-in on the dashboard, after O5 and once #438 is merged.** Two repository **variables** (not secrets; both values are public by design) on the repository that builds the dashboard (Learning Factory today):
  ```bash
  gh variable set FACTORY_HUB_URL -R Shashkist/Learning_factory --body https://<project ref>.supabase.co
  gh variable set FACTORY_HUB_PUBLISHABLE_KEY -R Shashkist/Learning_factory --body <the sb_publishable_... key>
  ```
  Never use the secret key here: the build refuses anything that is not an `sb_publishable_` key. In the Supabase project, enable the GitHub and Google providers and add the dashboard address to the redirect allow-list. Until both variables exist the page stays as it is today (no sign-in). The factory adds the two `env` lines to the dashboard build step of `factory-dashboard.yml`. Check: after the next dashboard build, the page shows "Sign in with GitHub".

## Questions

(none yet)
