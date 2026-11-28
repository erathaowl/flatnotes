# Maintained editions

This repository maintains two independent application editions:

- `master` is the single-user edition (`.github/edition`: `singleuser`).
- `multiuser` is the multiuser edition (`.github/edition`: `multiuser`).

Start feature branches from their intended edition and target that same stable
branch. Never merge the complete application history of one edition into the
other. Port shared fixes as small, reviewed commits and validate each edition.
Evaluate security fixes against both editions and record whether each applies.

# Distribution

Single-user images belong to `ghcr.io/erathaowl/flatnotes`; multiuser images
belong to `ghcr.io/erathaowl/flatnotes-multiuser`. Use the edition policy helper
for CI routing. Preserve published version tags, artifacts and active aliases.

Create release tags and publish releases only when the user requests a release.
Single-user Git tags use `vX.Y.Z`; multiuser tags use `multiuser-vX.Y.Z`.
Branch pushes run CI and publish development channels, independently of releases.

The public GitHub wiki belongs to the single-user edition. Multiuser
documentation is maintained in its branch and tagged source archives.
Installations use separate data volumes and environments.

# Validation

Keep package versions and lockfiles consistent. Commit dependency and lockfile
changes together; automatic lockfile preparation only produces an artifact.
Run focused policy/retention tests for CI changes, `npm test` for documentation,
and the relevant application suites when application behavior changes.

See `CONTRIBUTING.md` and `wiki/Editions-and-Releases.md` for the maintenance
and release procedures.
