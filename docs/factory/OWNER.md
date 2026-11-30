# Waiting for the owner

Items only the owner can do (secrets, DNS, money, account and repository settings). The factory adds an item with the exact steps, labels the issue `status:needs-owner`, and moves on. Tick the box when done.

## Actions

- [ ] **O1 (#10, D40): make three checks required on `main`.** Run once, as the repository admin:
  ```bash
  gh api -X PUT repos/Shashkist/factory/branches/main/protection --input - <<'JSON'
  {"required_status_checks": {"strict": false, "contexts": ["Lint, types, unit tests", "exam-integrity / exam-integrity", "acceptance / gate"]},
   "enforce_admins": false, "required_pull_request_reviews": null, "restrictions": null}
  JSON
  ```
  `enforce_admins: false` keeps the direct `docs/factory/*` state pushes working. Check: `gh api repos/Shashkist/factory/branches/main/protection --jq '.required_status_checks.contexts'` lists the three names.
- [ ] **O2 (#147, D59): a read token for private repositories. Do this only when you connect a private repository.** Until it exists, a private repository's tab shows "n/a", and nothing else breaks.
  1. GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token. Set "Resource owner" to the private repository's owner. Under "Only select repositories", pick that repository (or those repositories). Set "Repository permissions" to Issues: Read-only and Pull requests: Read-only (Metadata: Read-only is added automatically). Choose an expiry and set a reminder to renew it.
  2. Store it as a secret of the repository that builds the dashboard (Learning Factory today). Run `gh secret set FACTORY_PRIVATE_READ_TOKEN -R Shashkist/Learning_factory` and paste the token at the prompt. Never put it in a file or on the command line.
  3. One token reads only one owner's repositories. A private repository of another owner keeps showing "n/a" unless the token's owner covers it.
  Check: after the next dashboard build, the private repository's tab shows numbers instead of "n/a".

## Questions

(none yet)
