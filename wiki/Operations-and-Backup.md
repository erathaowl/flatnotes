# Operations, Upgrades and Backups

## Deployment options

The Single-user release flatnotes 6.6.0 provides these deployment artifacts:

- GHCR images `ghcr.io/erathaowl/flatnotes:v6.6.0` and `:latest`;
  `:edge` and `:master` track tested commits on the Single-user stable branch.
- An installable Python 3.13 wheel,
  `flatnotes-6.6.0-py3-none-any.whl`, including the FastAPI
  backend, compiled Vue frontend and `flatnotes` CLI.
- `flatnotes-6.6.0.tar.gz`, an application archive with Python
  backend sources and compiled frontend files.

A production deployment needs a writable data directory, application
authentication, controlled backups and HTTPS for mobile Web Crypto.

## Developer layout and tests

The FastAPI entry point is `server/main.py`; shared storage and authentication
live in `server/context.py`. Dedicated modules (`api_notes.py`,
`api_publications.py`, `api_encrypted.py`, and `api_attachments.py`)
define routes without changing their public URLs. The one-time 6.3 expiration
migration is isolated in `expiration_migration.py`.

Run the existing JavaScript and cryptography checks with `npm test` after
`npm run build`. Backend tests use `python -m unittest discover -s tests -v`
inside the project environment. The CI pipeline also runs browser smoke
tests with Chromium, covering login, private notes, anonymous Markdown
sharing, and the encrypted-note unlock page. After the tests pass, the Docker
image is built on each branch. Stable and active alias images are retained;
only superseded images carrying a sole development marker become eligible for
cleanup after seven days. The default-branch scheduler manages both image packages.
See [Editions and Releases](https://github.com/erathaowl/flatnotes/wiki/Editions-and-Releases)
for source and image policy.

## Parallel editions

Single-user and Multiuser installations use separate volumes, configuration and
backups. Use different hostnames for the applications and separate virtual
environments when installing wheels. The Single-user image keeps its existing
`ghcr.io/erathaowl/flatnotes` name and releases independently from Multiuser.

An intentional import into Multiuser starts from a coherent copy of the
Single-user volume and required configuration. Multiuser migrates that copy to
its own layout. Each edition then continues with its own archive; never connect
both applications to the same live data directory. See
[Editions and Releases](https://github.com/erathaowl/flatnotes/wiki/Editions-and-Releases)
and the [Multiuser migration guide](https://github.com/erathaowl/flatnotes/blob/multiuser/wiki/Operations-and-Backup.md).

## Upgrading from 6.5.0 to 6.6.0

Passkey authentication is optional and disabled by default. Existing notes, publication settings and password/TOTP authentication remain compatible. Enable WebAuthn only with a configured external origin and RP ID. Preserve the new passkey database when backing up an enabled instance. See [Passkey Authentication](Passkey-Authentication.md).

## Upgrading from 6.4.0 to 6.5.0

Version 6.5.0 reorganizes API routers and the expiration migration helper,
simplifies frontend code and improves the Share dialog layout on phones.
Existing note files (`*.md`, `*.md.enc`) and the publication SQLite database
retain their formats. Public editing of ordinary Markdown notes remains
available only when the owner enables it; encrypted public shares remain
read-only.

The private attachment endpoints now apply download isolation headers, and
application HTML responses include restrictive CSP and related headers.
Deploy behind an HTTPS reverse proxy with login rate limiting; the application
does not automatically redirect HTTP to HTTPS. The backend should be reachable
only from the trusted proxy or localhost.

Before deploying, back up the data directory and publication database. After
upgrading, verify login, normal and encrypted note editing, public sharing,
expiration and the Share dialog on mobile Safari.

## Persistent data layout

```text
/data/
  Meeting Notes.md            # Plaintext note, searchable by Whoosh
  a1b2...32-hex...ff.md.enc   # Protected note: ciphertext envelope
  attachments/                # Ordinary-note attachments
  .flatnotes/                 # Regenerable Whoosh search index
  .flatnotes-publications.db  # SQLite publication settings
```

An encrypted note can contain embedded encrypted attachments within
its `.md.enc` envelope. This does not create a second plaintext
attachment directory for that protected note.

The SQLite database is **not** an encryption-key store. It contains
public sharing state and permitted attachment names, including
encrypted-note publication slugs and permissions.

## Before upgrading

1. Record the currently deployed image digest or wheel version.
2. Back up the entire persistent data directory, especially `*.md`,
   `*.md.enc`, `attachments/` and `.flatnotes-publications.db`.
3. Preserve `FLATNOTES_SECRET_KEY` for account JWT compatibility,
   `FLATNOTES_TOTP_KEY` for TOTP enrollment and the independent
   passwords needed to decrypt protected notes.
4. Pull a specific versioned image, ideally testing against a copy
   of the data before upgrading the production instance.
5. Verify login, ordinary-note search, protected-note unlocking,
   note editing and active public links after updating.

The deployment preserves existing notes when updating the executable
or image. Avoid using the source repository as the data directory.

## Docker update

```bash
docker compose pull flatnotes
docker compose up -d flatnotes
docker compose logs --tail=100 flatnotes
```

Use a pinned tag such as `ghcr.io/erathaowl/flatnotes:v6.6.0` or record the
image digest for exact rollback. The `:edge` and `:master` channels track current
tested Single-user commits and may include unreleased work.

A reverse proxy can expose HTTPS and forward to the container
on port 8080. Bind the Docker port to `127.0.0.1` when the proxy
runs on the same host:

```yaml
ports:
  - "127.0.0.1:18080:8080"
```

The host-side Nginx can then use
`proxy_pass http://127.0.0.1:18080;`. Configure the proxy's
Host, forwarded-proto and forwarded-for headers according to your
network design. See [Docker and Releases](https://github.com/erathaowl/flatnotes/wiki/Docker-and-Releases).

## Python wheel update

Install the new wheel into the target virtual environment and
restart the service:

```bash
python3.13 -m venv .venv
. .venv/bin/activate
pip install --upgrade ./flatnotes-6.6.0-py3-none-any.whl
flatnotes --host 127.0.0.1 --port 8080
```

Provide `FLATNOTES_PATH` and the authentication environment variables
through your process supervisor (for example, systemd).

## Consistent backups

Stop the application for a simple, consistent filesystem copy,
particularly because SQLite can have transient journal/WAL files.
An online backup requires a SQLite-aware backup procedure or
filesystem snapshot with appropriate database consistency.

Back up:

- Ordinary Markdown files and all `.md.enc` encrypted notes.
- The full `attachments/` directory for ordinary notes.
- `.flatnotes-publications.db` with a SQLite-consistent method.
- The deployment configuration and **separately secured** secrets.

`.flatnotes/` contains a regenerable Whoosh index. You can omit it
from a stopped-instance backup and let the application regenerate it.
Never confuse it with the persistent `.flatnotes-publications.db`.

Restore into a writable `FLATNOTES_PATH` with permissions matching
`PUID`/`PGID`, start the application and verify both a known
ordinary note and a known encrypted note using its real password.
A copied encrypted file is useless if its password was lost.

## Migration to encryption

**Protect** is available in the ordinary editor during both editing
and viewing, even for a new unsaved note. A new draft is encrypted
locally and written directly to a `.md.enc` file; no plaintext
`.md` file is created on the server. A staged expiration policy
is applied and any staged publication is attempted after saving.

For an existing ordinary note, Protect can encrypt the current unsaved
editor changes. The server verifies the original file's modification
time, saves ciphertext, removes the existing plaintext file,
revokes the old public link and updates the search index.
An existing timed expiration is transferred without restarting its
deadline. Conversion does not securely erase historical plaintext
from browser drafts, backups or storage snapshots.

Test on a disposable note before migrating confidential material.

## Public-link expiration, migration and backup safety

Expiration is stored with individual publications in `.flatnotes-publications.db`. Public links are checked immediately on access, and a background cleanup pass runs at startup and approximately every 60 seconds. Expired or consumed links are revoked. The original note is removed only when its publication has `auto_delete_note=1`.

For ordinary Markdown, cleanup preserves attachments that remain referenced by other notes. For public single-view Markdown, it waits for the short-lived attachment session to expire before deleting the note. Encrypted attachments remain inside the encrypted file.

### Upgrading from 6.3.0

Back up the entire data directory, especially `.flatnotes-publications.db`, `*.md`, `*.md.enc` and `attachments/`, before upgrading.

The startup transaction migrates active note-level rules for published notes to the corresponding publication records and retains their original deadlines and auto-deletion behavior. Active note-level rules on unpublished private notes are dropped, preserving those notes. Old consumed/expired records with pending deletion are finished by cleanup. After migration the obsolete note-level tables are removed. Restoring a pre-migration backup is required to downgrade to 6.3.0.

Manually unpublishing never triggers auto-deletion. Expiry and auto-deletion do not securely erase historic backups, cloud snapshots, or downloaded content.


## Monitoring and troubleshooting

Use `docker compose logs` for application startup diagnostics.
Never post live credentials or TOTP enrollment secrets from logs.

Relevant problems: [Troubleshooting](https://github.com/erathaowl/flatnotes/wiki/Troubleshooting).
Implementation boundaries: [Security and Cryptography](https://github.com/erathaowl/flatnotes/wiki/Security-and-Cryptography).

## Optional passkey database

When enabled, preserve `.flatnotes-passkeys.db` under `FLATNOTES_PATH` using a SQLite-consistent backup. Do not copy only the main file during active WAL writes. Restoring old backups can restore revoked credentials or older signature counters; review passkeys after a restore. See [Passkey Authentication](Passkey-Authentication.md).
