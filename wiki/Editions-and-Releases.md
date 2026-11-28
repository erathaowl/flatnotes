# Editions and Releases

This repository maintains two permanent editions. Each edition has its own
stable branch, image namespace and release sequence. Updating one edition keeps
existing installations of the other edition on their selected channel.

## Edition map

| Item | Single-user | Multiuser |
| --- | --- | --- |
| Stable branch | `master` | `multiuser` |
| `.github/edition` | `singleuser` | `multiuser` |
| Git release tag | `vX.Y.Z` | `multiuser-vX.Y.Z` |
| GHCR image | `ghcr.io/erathaowl/flatnotes` | `ghcr.io/erathaowl/flatnotes-multiuser` |
| Released image | `flatnotes:vX.Y.Z` | `flatnotes-multiuser:vX.Y.Z` |
| Released channel | `flatnotes:latest` | `flatnotes-multiuser:latest` |
| Tested branch channel | `flatnotes:edge` | `flatnotes-multiuser:edge` |
| Stable-branch alias | `flatnotes:master` | `flatnotes-multiuser:multiuser` |
| Commit image | `flatnotes:sha-<full-sha>` | `flatnotes-multiuser:sha-<full-sha>` |
| GitHub Latest selection | Eligible | Published with `--latest=false` |
| Documentation | [Single-user](https://github.com/erathaowl/flatnotes/blob/master/wiki/Home.md) | [Multiuser](https://github.com/erathaowl/flatnotes/blob/multiuser/wiki/Home.md) |

Version numbers remain ordinary `MAJOR.MINOR.PATCH` values in the Python and
JavaScript package metadata. Git tag prefixes identify the edition independently
of the version number. Existing release tags and published assets retain their
names and contents.

The former `ghcr.io/erathaowl/flatnotes:multiuser` image is a retained legacy
branch build. New Multiuser builds use the `flatnotes-multiuser` image namespace.
Choose a released version or a digest for production. `edge` changes after a
successful current stable-branch build and can include work awaiting release.

## Branches and changes

Create a topic branch from the edition being changed. Its `.github/edition`
marker stays with that edition, and its pull request targets the corresponding
stable branch. CI validates the marker against the PR target and checks stable
branch identities. Direct PRs between `master` and `multiuser` are rejected.

Keep fixes small enough to review independently. A shared correction is ported
as a focused commit or adapted for the other edition, then tested there. A
whole-edition merge can carry unrelated authentication, storage and migration
changes; use targeted ports for shared work.

For a shared fix, record the affected editions and the resulting commit on each
line. `git cherry-pick -x` records the source commit for a direct port. Security
fixes require an explicit assessment of both editions, including a reason when
one edition is unaffected. Release schedules remain independent.

Changing dependencies includes updating the relevant lockfile in the same
reviewed change. **Prepare npm lockfile** is a manual helper that produces a
lockfile artifact for review; it does not push a bot commit. The normal build
then validates the dependency files together.

## Build and publication rules

The Build workflow runs for branch pushes and PRs targeting either stable branch.
Frontend, backend, browser, wheel and archive checks precede Docker publication.
PRs build images without pushing them. A topic branch publishes to the image
namespace selected by its inherited edition marker.

Successful current stable-branch builds publish `edge`, their stable-branch
alias, and a full-SHA tag. When that SHA image already exists, CI verifies its
edition and source-revision labels and reuses the stored digest. Refreshing base
images or dependencies requires a new commit. Branch concurrency and a fresh
branch-HEAD check after the build guard updates to the moving aliases. Release
images use separate version tags; only a release can promote `latest`.

Topic branch images use a normalized branch alias and
`dev-<branch-tag>-<full-sha>`. A manual Build run can supply `custom_tag` and uses
that custom alias plus its development marker. Stable and release names are
reserved from custom builds. The last image carrying an active branch or custom
alias is retained until that alias moves or is deliberately removed.

These are workflow safeguards. Administrators with permission to edit workflow
code, move Git tags or alter registry packages remain trusted. The
[repository protection definitions](https://github.com/erathaowl/flatnotes/blob/master/.github/rulesets/README.md)
are prepared for import; activating them requires an authenticated administrator.
Verify the live GitHub rulesets and package access controls separately.

After first creating each GHCR package, verify its visibility and Actions access
in the [package settings](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility).
Committing repository rulesets leaves those settings unchanged. Pulls may require
authentication until the package visibility and access are configured.

## Explicit releases

Only an explicit version-tag push triggers Release. Editing a branch or changing
package versions does not create a release. The former release-request file is
retired. Tag formats require all three numeric version components.

The release workflow verifies:

- The tag prefix agrees with the checked-out edition marker.
- The commit belongs to the matching stable branch.
- Project and lockfile versions agree with the requested release.
- The GitHub release and versioned image have not already been published.
- Tests and package verification succeed before publication.

Release notes are read from `.github/release-notes/v<version>.md` on that
edition's branch. For example, `multiuser-v7.0.0` uses `v7.0.0.md`. Each GitHub
release contains its own application archive and Python wheel.

A maintainer prepares the version and release notes on the appropriate line,
waits for its checks, verifies the exact commit, and explicitly pushes the tag.
For example, a Multiuser release uses `multiuser-v7.0.0`; Single-user releases
continue using tags such as `v6.6.1`. Publishing a release is a separate decision
from merging ordinary development work.

Publication proceeds from the versioned image to a draft GitHub release with
its uploaded assets, then to the public release, and finally to the image's
`latest` alias. Promotion preserves version order within each image package.
GitHub's shared Latest selection is updated only for Single-user; Multiuser
always uses `--latest=false`.

Published version images and release assets are treated as immutable by the
workflow. After a partial publication, inspect the existing artifacts before
retrying. A failed final promotion may be rerun. If version-publication guards
block a retry, publish a corrected new version while preserving the existing
tag, images and assets. Use the image digest when recording a deployment or
rollback point; a digest identifies the exact container content.

## Image retention

The scheduled cleanup on `master` manages only these repository-owned packages:

- `flatnotes`
- `flatnotes-multiuser`

A version is eligible for automatic deletion only when it is at least seven
days old and has exactly one valid `dev-...-<full-sha>` tag, with no other tags.
The candidate is fetched again and checked immediately before deletion.

Cleanup retains active branch and custom aliases, `edge`, `master`, `multiuser`,
`latest`, version tags, SHA tags, untagged versions, unknown tags and ambiguous
multiple-marker versions. The old `flatnotes:multiuser` alias is protected by
the same conservative rule. Stable and released images have no automatic
expiry. Removing them requires a separate deliberate action.

The workflow's manual mode defaults to **dry run**. Review that output before
running a destructive manual cleanup. A missing Multiuser package can be skipped
before its first publication; permission and service errors are reported instead
of being interpreted as an empty registry. The workflow needs suitable package
permissions for each package. GitHub schedules run from the default branch, so
keeping a cleanup file only on `multiuser` does not install an independent timer.

## Documentation

The published GitHub Wiki remains the Single-user documentation and is synced
only from the current `master` branch with its `singleuser` marker. Multiuser
pages remain in `wiki/` on `multiuser` and in its release archives. Relative links
within those pages preserve the selected branch or tag.

For reproducible documentation, open `wiki/Home.md` at the Git tag used to deploy
the application. A stable branch documents the current maintained code, which
can be newer than the last published release. Both README files identify their
edition and link to this policy.

## Running both editions

Use separate containers or Python virtual environments and separate data volumes.
Both wheels currently install the `flatnotes` package and command, so each Python
installation needs its own environment. A single environment represents one
installed edition/version.

Prefer different hostnames for the two web applications. Keep their configuration,
session secrets, passkey origins and backup records with the relevant instance.
Preserve the existing server secret when restoring a Multiuser volume because
stored TOTP secrets depend on it.

The Multiuser edition migrates authenticated legacy storage into user workspaces.
To import an existing installation, stop it or take a coherent snapshot, copy its
volume and required configuration, and migrate the copy. Each edition then uses
its own archive. Never run both applications against the same live data directory
or synchronize their account/publication databases bidirectionally.

Before switching an installation, record its edition, Git release tag, image
digest and backup location. Rollback across the Multiuser migration restores the
matching pre-migration volume together with the earlier application. See the
[Multiuser operations guide](https://github.com/erathaowl/flatnotes/blob/multiuser/wiki/Operations-and-Backup.md)
for the migration details.
