# Repository protection definitions

These JSON files define GitHub repository rulesets. Committing the files does
not activate them. An administrator must import them in **Settings > Rules >
Rulesets**, or create them through the GitHub REST API, then verify the live
rules. Keep existing protections when adding these rulesets.

- `stable-branches.json` prevents deletion and force pushes of `master` and
  `multiuser`, and requires the `package` and `docker` checks from GitHub Actions.
- `release-tags.json` allows new edition release tags while preventing updates
  and deletion of existing `v*` and `multiuser-v*` tags.

Neither definition grants bypass permissions. The GitHub Actions integration
ID, `15368`, is the provider of this repository's existing build checks.

Activate the branch rules after the CI update has passed on both maintained
branches. Subsequent changes must be tested on a topic branch before the stable
ref can advance. A topic branch and any PR stay within their intended edition.

For an administrator using an authenticated GitHub CLI, import each definition
once after checking that an equivalent ruleset does not already exist:

```bash
gh api --method POST repos/erathaowl/flatnotes/rulesets \
  --input .github/rulesets/stable-branches.json
gh api --method POST repos/erathaowl/flatnotes/rulesets \
  --input .github/rulesets/release-tags.json
```

The API requires repository Administration write permission. A connector with
only content and pull-request access cannot activate these settings.

Registry retention and image-tag safeguards are implemented separately in the
build/release workflows and `scripts/cleanup_ghcr.py`. A Git ruleset does not
make container tags immutable at the registry. Limit package write/admin access
to trusted publishers and use image digests for reproducible deployments.
