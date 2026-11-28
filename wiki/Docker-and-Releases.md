# Docker and Releases

This page documents the **Multiuser** edition. Examples target 7.0.0; its
release tag is `multiuser-v7.0.0` and becomes available after explicit publication.
Before upgrading an existing authenticated installation, read the [migration and rollback procedure](Operations-and-Backup.md).
The first start changes the data layout and account schema.

## Python wheel

Download the `flatnotes-7.0.0-py3-none-any.whl` asset from
[GitHub Releases](https://github.com/erathaowl/flatnotes/releases) when published.
It includes the FastAPI backend and compiled Vue frontend. Installation requires
Python 3.13, but neither Node.js nor Docker:

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install flatnotes-7.0.0-py3-none-any.whl
export FLATNOTES_PATH="/var/lib/flatnotes"
export FLATNOTES_AUTH_TYPE="password"
export FLATNOTES_USERNAME="admin"
export FLATNOTES_PASSWORD="your-password"
export FLATNOTES_SECRET_KEY="your-secret"
flatnotes --host 0.0.0.0 --port 8080
```

The wheel can be installed and run outside the repository, with site data
persisted externally under `FLATNOTES_PATH`. The CLI supports
`--forwarded-allow-ips` for trusted reverse proxies. A smoke test in GitHub
Actions verifies the wheel installation and frontend files.

`FLATNOTES_USERNAME` and `FLATNOTES_PASSWORD` create the first administrator.
After initialization, use **Manage users** and **Account security** to manage
accounts. Changing bootstrap credentials in the environment does not reset a
user. Preserve `FLATNOTES_SECRET_KEY`; stored TOTP secrets depend on it.

## Optional browser encryption

Add these variables to the Docker Compose service:

```yaml
environment:
  FLATNOTES_ENCRYPTION_ENABLED: "true"
  FLATNOTES_SHARING_ENABLED: "true"
  FLATNOTES_ENCRYPTION_PASSWORD_MIN_LENGTH: "12"
  FLATNOTES_ENCRYPTION_PASSWORD_MIN_CLASSES: "0"
```

Authenticated workspaces store encrypted notes in
`/data/users/<user-id>/{id}.md.enc`, outside the Whoosh index.
Passwords never reach the encrypted-note APIs. The build includes a bundled
Argon2id WebAssembly module for in-browser key derivation.

See [Encrypted Notes](Encrypted-Notes.md).

## Container image and channels

The Multiuser image has its own GHCR package:

```text
ghcr.io/erathaowl/flatnotes-multiuser
```

| Tag | Purpose |
| --- | --- |
| `vX.Y.Z` | A tested, explicitly published Multiuser release |
| `latest` | Latest published release of this image only |
| `edge` | Current tested commit on the `multiuser` stable branch |
| `multiuser` | Alias for the current tested stable-branch build |
| `sha-<full-commit-sha>` | Build identified by its full source commit |
| `<branch-tag>` or `<custom-tag>` | Active development build |

An existing full-SHA image is reused by digest after checking its edition and
source-revision labels. Base image or dependency refreshes require a new commit.
Moving aliases update only after a fresh branch-HEAD check following the build.

Use a released version or image digest for production. `edge` can include work
awaiting a version release. Stable images have no automatic expiry.
The former `ghcr.io/erathaowl/flatnotes:multiuser` alias is retained as a legacy
build; current builds are published in `flatnotes-multiuser`.

### Development builds and retention

Topic branches inherit the edition marker and publish into that edition's image
namespace. Their alias is accompanied by
`dev-<branch-tag>-<full-commit-sha>`. Branch names incompatible with Docker tags
are normalized and receive a short hash suffix to prevent collisions.

**Build → Run workflow** accepts an optional `custom_tag`, such as `test-build`.
A custom build uses that alias and a development marker instead of stable branch
tags. Reserved stable and version names are rejected. Pull requests build Docker
without publishing images.

The daily cleanup on `master` covers both edition packages. It removes only
images at least seven days old whose sole remaining tag is a valid development
marker. Active branch/custom aliases, versioned releases, `latest`, `edge` and
SHA tags are retained. A candidate is checked again immediately before deletion.
Manual cleanup defaults to dry run. Package permissions must permit the requested
operation; permission failures are reported.

See [Editions and Releases](Editions-and-Releases.md) for the complete image
protection rules, branch targets, maintenance policy and separate data volumes.

## Validation before publication

Build runs JavaScript and Python tests, Chromium browser checks, clean wheel
installation and application-archive verification. The Docker job depends on
those checks. Edition checks prevent a branch or PR from selecting the other
edition's stable destination. A stale build cannot move a stable-branch alias.

## Docker Compose installation

```yaml
services:
  flatnotes:
    image: ghcr.io/erathaowl/flatnotes-multiuser:v7.0.0
    container_name: flatnotes
    ports:
      - "8080:8080"
    environment:
      PUID: "1000"
      PGID: "1000"
      FLATNOTES_AUTH_TYPE: "password"
      FLATNOTES_USERNAME: "admin"
      FLATNOTES_PASSWORD: "${FLATNOTES_PASSWORD}"
      FLATNOTES_SECRET_KEY: "${FLATNOTES_SECRET_KEY}"
      FLATNOTES_ENCRYPTION_ENABLED: "true"
      FLATNOTES_SHARING_ENABLED: "true"
      FLATNOTES_ENCRYPTION_PASSWORD_MIN_LENGTH: "12"
      FLATNOTES_ENCRYPTION_PASSWORD_MIN_CLASSES: "0"
    volumes:
      - ./data:/data
    restart: unless-stopped
```

Configure the two required secrets in a local `.env` file, then run `docker compose up -d`. Open `http://localhost:8080`.

The volume contains user workspaces with Markdown, encrypted `.md.enc` notes,
attachments and private indexes, plus account, publication and passkey databases.
Keep it mounted across upgrades. Add your password and JWT secret to
a local `.env` file (avoid committing it). Use HTTPS when opening
protected notes from phones or other remote devices.

## Docker run alternative

```bash
docker run -d --name flatnotes \
  -p 8080:8080 \
  -e PUID=1000 -e PGID=1000 \
  -e FLATNOTES_AUTH_TYPE=password \
  -e FLATNOTES_USERNAME=admin \
  -e FLATNOTES_PASSWORD="$FLATNOTES_PASSWORD" \
  -e FLATNOTES_SECRET_KEY="$FLATNOTES_SECRET_KEY" \
  -v "$(pwd)/data:/data" \
  --restart unless-stopped \
  ghcr.io/erathaowl/flatnotes-multiuser:v7.0.0
```

## CI/CD and explicit releases

| Workflow | Trigger | Output |
| --- | --- | --- |
| Build | Branch push, PR targeting `master` or `multiuser`, manual run | Tests, wheel/archive, and edition-specific Docker builds |
| Release | Explicit `vX.Y.Z` or `multiuser-vX.Y.Z` Git tag | Verified edition release and its dedicated image channel |
| Cleanup Development Images | Schedule on `master`, manual dry run | Remove only superseded sole-marker development versions |
| Publish Wiki | Current `master` with the `singleuser` marker | Single-user GitHub Wiki |
| Prepare npm lockfile | Manual run on a stable branch | Lockfile artifact for review; no bot commit |

A Multiuser release uses a strict tag such as `multiuser-v7.0.0`. The workflow
checks the tag prefix, edition marker, source-branch ancestry and version metadata.
After the tests, publication proceeds from the versioned image to a draft
GitHub release with its assets, then the public release. The image's `latest`
alias is promoted last, preserving version order. Existing published versions
remain unchanged. A failed final promotion may be rerun; inspect existing
artifacts before retrying. If version-publication guards block a retry, publish
a corrected new version.
Branch pushes and version edits alone do not create a release.

GitHub release titles identify the edition. Multiuser releases use
`--latest=false`, leaving GitHub's global Latest selection to Single-user.
Release notes live at `.github/release-notes/v<version>.md` on the selected line.

Each release contains `flatnotes-<version>-py3-none-any.whl` and
`flatnotes-<version>.tar.gz`. The application archive includes the compiled
frontend, Python sources, both READMEs, contribution guide, edition marker and
all Markdown documentation. The wheel already contains the frontend and is
installed into a dedicated Python environment.

See [GitHub Actions](https://github.com/erathaowl/flatnotes/actions),
[Multiuser images](https://github.com/erathaowl/flatnotes/pkgs/container/flatnotes-multiuser)
and [Releases](https://github.com/erathaowl/flatnotes/releases).

## Editor behavior

The application uses a shared toolbar for ordinary and encrypted notes.
Expiration and optional automatic deletion are configured inside the
**Share** modal, available before the first note save. The settings
are staged locally until the note exists. Protect can encrypt an
unsaved ordinary draft without intermediate plaintext storage.
See [Publishing Notes](Publishing-Notes.md).

Production deployments should pin the released Docker image
instead of using `:edge`. The wheel and application archive
are published after the release workflow's tests succeed.

## Updating

Stop the existing service and back up the full volume and deployment secrets
before the first 7.0.0 start. The automatic migration backup and resumable journal
supplement that backup. Rollback requires both the earlier volume and image;
switching only the image cannot reverse migration.

```bash
docker compose pull
docker compose up -d
```

Public note sharing is enabled by default and can be suspended by
setting `FLATNOTES_SHARING_ENABLED=false`; authenticated internal sharing remains
available. Encryption is disabled by
default and can be enabled with `FLATNOTES_ENCRYPTION_ENABLED=true`.
Publication state persists in `/data/.flatnotes-publications.db`,
including across feature-flag changes.

A consistent backup must include all user files and SQLite databases, with
`FLATNOTES_SECRET_KEY` preserved separately. Use
[Operations and Backup](Operations-and-Backup.md)
for a safe upgrade and restore checklist.

Related: [Environment Variables](Environment-Variables.md), [Publishing Notes](Publishing-Notes.md), and [Custom Branding](Custom-Branding.md).
