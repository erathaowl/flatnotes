# Contributing to flatnotes

This repository maintains Single-user and Multiuser editions. Choose the edition
before changing code or reporting a problem. Include its branch or release tag,
the deployment method and a reproducible example. Keep passwords, session tokens
and private note contents out of reports.

## Choose the target

| Edition | Start from | Pull request target |
| --- | --- | --- |
| Single-user | `master` | `master` |
| Multiuser | `multiuser` | `multiuser` |

A topic branch inherits `.github/edition` from its stable branch. Preserve that
marker. Cross-edition PRs between the two stable branches fail the edition check.
Opening a PR or publishing a release remains a maintainer decision; preparing a
change does not authorize either action.

## Keep changes focused

Understand the existing execution path and reuse project conventions. Prefer
small fixes and existing dependencies. Add tests for authorization, data
migration, concurrency or release-policy behavior when a change affects them.
Avoid unrelated refactoring in a fix intended for both editions.

A shared fix is ported as a focused commit, with `git cherry-pick -x` when it
applies directly. Test the result independently on the destination edition.
Track the status of each affected edition, especially for security fixes.
Application histories stay separate; shared infrastructure changes can be
applied as targeted commits on both lines.

## Validation

The Build workflow validates frontend, backend, browser, wheel and application
archive behavior before Docker publication. Run the checks relevant to a change
locally and rely on the full CI gates for its final commit. Dependency changes
include both package metadata and lockfiles. **Prepare npm lockfile** supplies
an artifact for review and leaves the normal commit/CI process in place. Stable
SHA images are reused after edition and revision checks; refreshing their base
images requires a new commit.

Release tags, versioned images and published assets are preserved. New releases
follow the edition-specific tag and image policy in
[Editions and Releases](wiki/Editions-and-Releases.md). Keep documentation with
the corresponding edition and use relative links inside `wiki/`.

The [repository protection definitions](https://github.com/erathaowl/flatnotes/blob/master/.github/rulesets/README.md)
require activation by an authenticated administrator. Check the live settings
when reviewing repository access or release permissions.

## Project origin and license

This fork derives from [dullage/flatnotes](https://github.com/dullage/flatnotes).
Preserve the attribution and license notices in [LICENSE](LICENSE).
