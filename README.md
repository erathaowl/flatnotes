<p align="center">
  <img src="docs/logo.svg" alt="flatnotes" width="300">
</p>
<p align="center">
  <a href="https://github.com/erathaowl/flatnotes/pkgs/container/flatnotes-multiuser"><img alt="GHCR image" src="https://img.shields.io/badge/GHCR-flatnotes--multiuser-blue?style=for-the-badge&logo=github"></a>
</p>

# flatnotes Multiuser

A lightweight, self-hosted Markdown note-taking application with search, tags, configurable branding, and selective note sharing. Ordinary notes are portable `.md` files; protected notes are encrypted `.md.enc` envelopes whose encryption and decryption occur exclusively in the browser. Whoosh indexes each account's ordinary notes; SQLite stores accounts, stable note identities, internal grants and public-link metadata.

[Documentazione in italiano](readme-it.md) · [Full documentation](wiki/Home.md) · [Container images](https://github.com/erathaowl/flatnotes/pkgs/container/flatnotes-multiuser) · [Releases](https://github.com/erathaowl/flatnotes/releases)

## Maintained editions

This branch maintains the **Multiuser** edition. Its stable branch is `multiuser`,
with a dedicated image at `ghcr.io/erathaowl/flatnotes-multiuser`.
The [Single-user edition](https://github.com/erathaowl/flatnotes/tree/master)
continues on `master` with its existing image and release channel.

Use `flatnotes-multiuser:edge` for the latest tested branch build. Release
`multiuser-v7.0.0` and its `:v7.0.0` image become available only after an explicit
release. Existing single-user deployments remain on their chosen edition.
See [Editions and Releases](wiki/Editions-and-Releases.md) for branch targets,
image retention, maintenance and separate data volumes.

## Features

- Responsive Vue interface with Markdown and WYSIWYG editing, light/dark themes, and full-text search.
- Tags, wiki-style links (`[[Note Title]]`), image attachments, and configurable quick-access notes.
- Authentication modes: `none`, `read_only`, `password`, and `totp`, with optional WebAuthn passkeys in password and TOTP modes.
- Administrator-created accounts with private workspaces, revocable sessions and account-specific MFA.
- Internal sharing with one or more users, read/edit permissions for Markdown and read access for encrypted notes.
- **Per-note publication** with read-only links for protected notes and optional anonymous editing for ordinary Markdown notes. Ordinary notes support random, title-derived, or custom URLs; protected notes support random or custom URLs to keep their titles encrypted.
- Protected notes with Argon2id + AES-256-GCM, unlock in the browser, encrypted attachments and no decryption password sent to FastAPI.
- Configurable password length and character categories for newly protected notes; permanent deletion by an authenticated user even if the note password is lost.
- Per-feature environment flags to enable encryption and suspend sharing without erasing publication settings.
- Custom application title, logo, and favicon through environment variables.
- REST API, Docker image hosted on GHCR, automated builds and versioned releases.

## Quick navigation

| Need | Guide |
| --- | --- |
| Install Docker, GHCR or wheel | [Docker and Releases](wiki/Docker-and-Releases.md) |
| Configure all environment variables | [Environment Variables](wiki/Environment-Variables.md) |
| Create/edit ordinary and protected notes | [Notes and Editor](wiki/Notes-and-Editor.md) |
| Understand encryption and limitations | [Encrypted Notes](wiki/Encrypted-Notes.md) and [Security and Cryptography](wiki/Security-and-Cryptography.md) |
| Manage users and share internally | [Multiuser and Internal Sharing](wiki/Multiuser-and-Internal-Sharing.md) |
| Publish notes and revoke links | [Publishing Notes](wiki/Publishing-Notes.md) |
| Backup, migrate or troubleshoot | [Operations and Backup](wiki/Operations-and-Backup.md), [Troubleshooting](wiki/Troubleshooting.md) |
| Integrate through API | [API Reference](wiki/API-Reference.md) |

## Python wheel (without Docker)

Release assets include a standalone Python wheel containing the FastAPI backend,
the complete compiled Vue frontend, and the `flatnotes` command-line launcher.
The target machine needs **Python 3.13**, but **does not need Node.js**.

The installation examples target **7.0.0**. Obtain the matching
`flatnotes-7.0.0-py3-none-any.whl` from [Releases](https://github.com/erathaowl/flatnotes/releases)
when published, then run:

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install flatnotes-7.0.0-py3-none-any.whl

mkdir -p ./data
export FLATNOTES_PATH="$(pwd)/data"
export FLATNOTES_AUTH_TYPE=password
export FLATNOTES_USERNAME=admin
export FLATNOTES_PASSWORD="change-this-password"
export FLATNOTES_SECRET_KEY="replace-with-a-long-random-secret"

flatnotes --host 0.0.0.0 --port 8080
```

The wheel contains all static frontend files and works independently of the
current working directory. The CLI accepts `--host`, `--port`, and
`--forwarded-allow-ips`. Use your preferred service manager (for example,
systemd) for production deployments; configure an HTTPS reverse proxy for
Internet access. The `FLATNOTES_PATH` directory remains external to the
installed package so that notes, attachments and SQLite publication settings
survive application upgrades.

To build from source, run `npm ci && npm run build && npm test`,
`bash scripts/prepare-web-assets.sh`, then `uv build --wheel`. The wheel is
validated in CI by installing it into a clean virtual environment from outside
the repository, then exercising the CLI, health endpoint, HTML page, API and
compiled JavaScript assets.

## Quick start with Docker Compose

Create a `compose.yaml` file:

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

Set `FLATNOTES_PASSWORD` and `FLATNOTES_SECRET_KEY` in a local `.env` file, using strong independent values (for example, generate a secret with `openssl rand -hex 32`), then run:

```bash
docker compose up -d
```

Open `http://localhost:8080`. Data and publication settings persist in the `./data` directory. The example targets image tag `v7.0.0` from Git release `multiuser-v7.0.0`. Within the `flatnotes-multiuser` image, `:latest` follows its latest published release and `:edge` follows the latest tested `multiuser` branch commit. Pin a released version or digest for production.

See [Docker and Releases](wiki/Docker-and-Releases.md) and [Environment Variables](wiki/Environment-Variables.md) for a complete configuration reference.

## Accounts and internal sharing

In authenticated modes, the first start creates the administrator from the
configured username and password. Open **Menu → Manage users** to add accounts;
each receives a temporary password valid for 24 hours and completes setup in
**Account security**. Account passwords require at least 12 characters.
There is no self-registration. Changing bootstrap credentials in the environment
after initialization does not change database-backed accounts.

Save a note, open **Share**, and use **People** to grant read or edit access to
existing users. Recipients find it in **Shared with me**. Encrypted shares are
read-only and still require the note password, delivered separately by the owner.
The owner controls renaming, deletion and further sharing. Internal sharing works
when public links are disabled. Saving a stale ordinary-note revision returns a
conflict and preserves the editor's unsaved changes.

Disabling an account suspends its sessions and owned/received shares while
retaining data. Administrators can reset passwords or recover lost authentication
factors. The server-side recovery command is `flatnotes --recover-admin admin`.
Administrators do not automatically receive reading access to other users' notes.

See [Multiuser and Internal Sharing](wiki/Multiuser-and-Internal-Sharing.md) for
permissions, browser account switching, encrypted-note limits and recovery.

**Upgrade to 7.0.0:** stop the service and back up the complete data volume and
server secret. Startup migrates existing authenticated data to the initial
administrator, creates `.flatnotes-backups/before-multiuser`, and records progress
in `.flatnotes-migration.json`. Previous sessions must sign in again. Downgrading
requires the old volume backup and previous application version. Anonymous modes
refuse an already migrated multiuser volume.

## Protected notes (browser-only encryption)

Set `FLATNOTES_ENCRYPTION_ENABLED=true` to enable the **Protect** action for
normal notes and creation of protected notes. Protection uses **Argon2id**
(64 MiB, three iterations, one lane) to derive a wrapping key from your
password and **AES-256-GCM** to encrypt a random per-note data key and
the note content. Cryptographic operations execute in a browser Web Worker.
Passwords and decrypted note content are never sent to the server by
protected-note APIs.

Two optional environment variables configure password requirements **for new
protected notes and conversions only**:

| Variable | Default | Meaning |
| --- | --- | --- |
| `FLATNOTES_ENCRYPTION_PASSWORD_MIN_LENGTH` | `12` | Minimum password length (0 disables the length check) |
| `FLATNOTES_ENCRYPTION_PASSWORD_MIN_CLASSES` | `0` | Minimum number of character categories, from 0 (disabled) to 4: lowercase, uppercase, numbers, symbols |

Requirements are displayed and checked **in the browser**, without transmitting
the protection password to the server. Existing encrypted notes continue to
unlock with their original passwords even after these settings are changed.
A protected note can be deleted from the **Protected Notes** list without
knowing its password, after confirmation. This requires the owner's account access.

### How to use protected notes

1. Choose **New Protected** or open **Protected Notes** (`/encrypted`) and select **New protected note**.
2. Enter and confirm the new protection password. Password requirements appear beside the form.
3. Write the note, provide a title and select **Save**. The server receives only ciphertext.
4. Open the note later at `/e/{id}` and enter the password in the unlock form.
5. Use **Lock** when finished. **Share** creates an optional public ciphertext link at `/p/{slug}`.

To encrypt a note, choose **Protect** from the ordinary editor's toolbar. You can protect a **new unsaved note**, an already saved note, or the current **unsaved changes** while Edit is enabled. The browser encrypts the current title and Markdown without uploading a temporary plaintext copy. For an existing note, the conversion replaces the active `.md` file and revokes its former publication; for a new draft, only an encrypted `.md.enc` file is created. Remove or embed external attachment references before protecting a note. Existing plaintext sources may remain in backups or deleted disk blocks.

The **Protected Notes** list shows only opaque IDs. Its red delete icon lets the owner permanently remove a note even when its protection password is forgotten. Password recovery, password rotation and automatic removal of protection are not implemented.

The supported URL scheme is:

- `/n/{title}`: normal Markdown note, subject to the usual login.
- `/p/{slug}`: published note, optionally encrypted and unlocked in-browser.
- `/e/{id}`: protected note, addressed by a random opaque identifier.

In authenticated mode, protected files are stored as `/data/users/<user-id>/{id}.md.enc` and do not enter
the server-side search index. Their titles and tags are encrypted, so the
protected notes list shows opaque identifiers until the browser unlocks them.
Passwords are entered only in a browser form, **never in URL query strings
or fragments**. Losing a password means losing the ability to decrypt its note.

Protected images can be embedded directly into encrypted Markdown as data
URLs. Other files can be added as encrypted attachments inside the note
envelope, subject to a 2 MiB combined attachment limit. Existing plaintext attachments must be removed or embedded before a
note can be protected. A protected note can be exported as Markdown directly
from the browser. Converting that export into an ordinary server-stored Markdown
note would necessarily transmit plaintext, so automatic unprotection is
intentionally unsupported.

Set `FLATNOTES_SHARING_ENABLED=false` to disable publication controls
and all public publication APIs while retaining publication metadata.
Internal account sharing remains available. This flag defaults to `true`. Encryption defaults to `false`; existing
encrypted notes remain readable even when new encryption is disabled.

**Security considerations:** Use HTTPS, a trusted instance, strong unique
passphrases, and a current browser. Protecting an existing plaintext note
cannot erase historical plaintext backups, filesystem snapshots, or old
search index blocks. The server delivers the JavaScript used for encryption;
a compromised server able to replace that JavaScript could compromise the
browser's security boundary.

Read the [Encrypted Notes](wiki/Encrypted-Notes.md) guide for the file
format, threat model, permissions, and backup details.

## Share expiration and automatic deletion

Expiration is a **public-link setting** inside the **Share** modal. It never restricts the owner's private access to a note.

- **Never** (default): the public link remains active until revoked.
- **After N hours** or **After N days**: the public link expires after the chosen duration.
- **Single view**: only the first public opening succeeds, for read-only shares.

The checkbox **Automatically delete this note when the share expires** is unchecked by default. It appears when an expiration is configured. Selecting it permanently deletes the original note after expiration; leaving it unchecked revokes only the public link. **Unpublish** always retains the note.

There is no expiration master switch or default environment variable. New shares use `expiration: none` and `autoDeleteNote: false`. A private note is always accessible to its owner and remains searchable. Private access never consumes a public single-view link.

For encrypted one-view shares, successful browser-only decryption is followed by a distinct HMAC unlock proof; only the first server claim succeeds. Already downloaded ciphertext can still be retained and decrypted offline. Expired links are rejected immediately; the cleanup worker later removes the publication and optionally deletes the original. Editing the note does not restart the timer. Renewing an expired link requires a new URL. Active and retired slugs remain reserved, so previously distributed URLs cannot be assigned to another publication. Slugs removed before the upgrade cannot be reconstructed; see [Publishing Notes](wiki/Publishing-Notes.md).

**Upgrading from 6.3.0:** active expiration policies on published notes migrate to the corresponding links, retaining deadlines and legacy auto-deletion behavior. Active policies on private notes are removed while preserving the notes. Back up the SQLite publication database before upgrading.

See [Publishing Notes](wiki/Publishing-Notes.md).

### Unified note toolbar

Ordinary and protected notes use the same responsive title, **Edit** toggle and toolbar. **Share** is bright while a public link is active and muted when private or expired. **Delete** is red; protected notes also offer **Lock**.

On a new note, Share stages access, expiration and optional auto-delete until the first successful note Save. Publishing takes place after saving the note, and publication errors never remove the saved content. For saved notes, changing Share applies immediately. **Protect** encrypts unsaved ordinary drafts and edits directly in the browser.


## Publish a note

Open an existing note and click **Share**. Notes are private by default; choose **Public: read-only** or, for ordinary Markdown notes only, **Public: anyone with the link can edit**. Select a URL identifier:

- **Random** (default): a hard-to-guess identifier, such as `/p/82eace7f63bc824b35a44dfb2958cdb0`.
- **Note title**: a readable slug derived from the current title.
- **Custom**: your own suffix containing lowercase letters, numbers, or hyphens.

Click **Save** to apply the settings and close the Share dialog. You can reopen it to copy the resulting link or unpublish the note. Existing public links stop working after revocation or a URL change. Renaming a note inside flatnotes preserves its existing public URL.

Anonymous users can view only published notes and cannot access the private note list or search when using `password` or `totp`. Public editors can change note **content only**; they cannot rename, delete, upload attachments, or change sharing settings. Concurrent ordinary-note edits use a revision check and may return HTTP 409. Protected public links are always read-only, including previously created edit links. The owner can still edit via the private encrypted-note endpoint.

**Security:** A public editable link grants editing permission to anyone who knows it. Title-based and custom URLs are predictable. For selective publication, use `FLATNOTES_AUTH_TYPE=password` or `totp`; the `none` and `read_only` modes expose broader note access by design.

See [Publishing Notes](wiki/Publishing-Notes.md) for API details, attachment restrictions, and revocation behavior.

## Custom branding

Three optional environment variables change the application branding:

| Variable | Example | Behavior |
| --- | --- | --- |
| `FLATNOTES_SITE_TITLE` | `My Notes` | Browser title and displayed wordmark |
| `FLATNOTES_LOGO_PATH` | `/data/branding/logo.svg` | Replaces the complete default logo |
| `FLATNOTES_FAVICON_PATH` | `/data/branding/favicon.ico` | Replaces the browser favicon |

For Docker, place your assets in `./data/branding/` when using the volume shown above. File paths must be absolute **inside the container**. Omit any variable to keep the corresponding default. Supported logo formats: SVG, PNG, JPEG, WebP; supported favicon formats also include ICO.

See [Custom Branding](wiki/Custom-Branding.md).

## TOTP authentication

Set `FLATNOTES_AUTH_TYPE=totp` to require an authenticator app for password
sign-in. Complete enrollment in **Menu → Account security**, where the account
secret and authenticator-app link are shown after fresh authentication. Startup
logs contain no enrollment QR or secret. Existing `FLATNOTES_TOTP_KEY` enrollment
is preserved when upgrading; subsequent setup and recovery use account data.

The default JWT lifetime is 30 days, configurable with
`FLATNOTES_SESSION_EXPIRY_DAYS`. Password and role changes or account disabling
invalidate older sessions. See [Environment Variables](wiki/Environment-Variables.md#totp-setup).

## Data and backups

Authenticated installations store:

- `/data/users/<user-id>/*.md`: ordinary notes.
- `/data/users/<user-id>/*.md.enc`: protected ciphertext envelopes.
- `/data/users/<user-id>/attachments/`: that owner's ordinary attachments.
- `/data/users/<user-id>/.flatnotes/`: regenerable private Whoosh index.
- `/data/.flatnotes-users.db`: accounts, encrypted TOTP seeds, note catalog and internal grants.
- `/data/.flatnotes-publications.db`: public links, reserved slugs and public attachment permissions.
- `/data/.flatnotes-passkeys.db`: registered credential public keys and metadata when enabled.

Back up the whole data volume while stopped, plus `FLATNOTES_SECRET_KEY` in a
separately secured location. The server secret both signs sessions and derives
the key protecting stored TOTP seeds. Preserve individual note passwords as well.
Anonymous installations keep the original single-workspace layout. See
[Operations and Backup](wiki/Operations-and-Backup.md).

## Builds and releases

GitHub Actions build the frontend, run JavaScript and Python tests, exercise the
application in Chromium (including the mobile Share dialog), and verify the
installable wheel and application archive. The Docker job starts only after
these checks succeed. Pull requests build Docker without publishing to GHCR.

The `.github/edition` marker selects the image namespace and stable branch.
Successful `multiuser` builds publish `flatnotes-multiuser:edge`, `:multiuser`
and `:sha-<full-commit-sha>`. Reruns reuse an existing SHA image after verifying
its edition and source revision; refreshing base images or dependencies requires
a new commit. Moving aliases update only after a fresh branch-HEAD check.
Feature branches and custom manual builds publish development tags in the same
edition's image namespace. Cleanup keeps active aliases and all stable or
versioned images; only superseded images carrying a sole development marker
become eligible after seven days.

An explicit Git tag `multiuser-vX.Y.Z` releases this edition. The workflow checks
its edition, source branch and project version, refuses existing release/image
versions, and promotes this image's `:latest` after the GitHub release and its
assets are public, preserving version order.
The GitHub Releases page remains shared; Multiuser releases do not replace its
Single-user **Latest** selection. Ordinary branch pushes run validation and
builds without creating a version release.

See [Docker and Releases](wiki/Docker-and-Releases.md) and
[Editions and Releases](wiki/Editions-and-Releases.md).

## Documentation

The [Multiuser documentation](wiki/Home.md) is versioned with this branch and
included in application archives. Relative links follow the selected branch or
release tag. The published [GitHub Wiki](https://github.com/erathaowl/flatnotes/wiki)
serves the Single-user edition and is updated only from `master`.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md) and [LICENSE](LICENSE). This fork is based on [flatnotes](https://github.com/dullage/flatnotes). It uses [Whoosh](https://whoosh.readthedocs.io/) and [TOAST UI Editor](https://ui.toast.com/tui-editor).

## Optional passkey authentication

Enable `FLATNOTES_PASSKEY_ENABLED=true` with the exact external hostname in `FLATNOTES_PASSKEY_RP_ID` and HTTPS origin in `FLATNOTES_PASSKEY_ORIGIN`. Password and TOTP modes retain their existing login and recovery options. Register passkeys from Menu → Passkeys. See [Passkey Authentication](wiki/Passkey-Authentication.md).
