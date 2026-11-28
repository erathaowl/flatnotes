# Operations, Upgrades and Backups

## Deployment options

The **Multiuser 7.0.0** release configuration uses Git tag `multiuser-v7.0.0`.
Obtain its artifacts from [Releases](https://github.com/erathaowl/flatnotes/releases) when published:

- GHCR images `ghcr.io/erathaowl/flatnotes-multiuser:v7.0.0` and `:latest`;
  `:edge` and `:multiuser` track tested commits on the Multiuser stable branch.
- An installable Python 3.13 wheel,
  `flatnotes-7.0.0-py3-none-any.whl`, including the FastAPI
  backend, compiled Vue frontend and `flatnotes` CLI.
- `flatnotes-7.0.0.tar.gz`, an application archive with Python
  backend sources and compiled frontend files.

A production deployment needs a writable data directory, application
authentication, controlled backups and HTTPS for mobile Web Crypto.

## Developer layout and tests

The FastAPI entry point is `server/main.py`; shared storage and authentication
live in `server/context.py`. Dedicated modules (`api_notes.py`,
`api_publications.py`, `api_encrypted.py`, `api_accounts.py`, `api_shared.py`
and `api_attachments.py`)
define routes without changing their public URLs. The one-time 6.3 expiration
migration is isolated in `expiration_migration.py`; multiuser content migration
lives in `migration.py`.

Run the existing JavaScript and cryptography checks with `npm test` after
`npm run build`. Backend tests use `python -m unittest discover -s tests -v`
inside the project environment. The CI pipeline also runs browser smoke
tests with Chromium, covering login, private notes, anonymous Markdown
sharing, and the encrypted-note unlock page. After the tests pass, the Docker
image is built on each branch. Stable and active alias images are retained;
only superseded images carrying a sole development marker become eligible for
cleanup after seven days. The default-branch scheduler manages both image packages.
See [Editions and Releases](Editions-and-Releases.md) for source and image policy.

## Parallel editions

Single-user and Multiuser installations use separate volumes, configuration and
backups. Use different hostnames to keep browser sessions distinct, and separate
virtual environments for wheel installations. Import legacy data from a coherent
copy; each edition then continues on its own archive. The migration below applies
to an intentional import or edition switch. It is not a required Single-user
update. See [Editions and Releases](Editions-and-Releases.md).

## Upgrading an authenticated 6.x installation to 7.0.0

Version 7.0.0 changes storage and authentication. Before the first start, stop
the previous service and make a full backup of its data volume and deployment
configuration. Save `FLATNOTES_SECRET_KEY` separately and retain the legacy TOTP
configuration. Test the upgrade against a copy when possible.

On first authenticated startup, the configured username/password initialize an
administrator in `.flatnotes-users.db`. Existing notes and attachments move into
`users/<administrator-id>/`. The migration preserves encrypted file IDs, existing
passkey handles, active public URLs and effective TOTP enrollment. Old sessions
must sign in again. Once initialized, changing `FLATNOTES_USERNAME`,
`FLATNOTES_PASSWORD` or `FLATNOTES_TOTP_KEY` does not reset that account.

Before moving content, startup creates `.flatnotes-backups/before-multiuser`
with the legacy Markdown/encrypted files, attachment directory and original
publication/passkey databases. SQLite backups use the database backup API.
The `.flatnotes-migration.json` journal records checksums and completed moves;
an interrupted migration resumes on the next start. Preserve both paths during
recovery. If validation reports an unexpected file conflict, stop and inspect
the journal and backups before changing either copy.

This automatic backup covers the migration inputs. The full pre-upgrade volume
and separately stored deployment secrets remain the rollback source. To
**downgrade**, stop 7.0.0 and restore that volume together with the older image or
wheel. Replacing only the image leaves incompatible storage and account schemas.
Avoid running two application versions against the same directory.

After startup, verify the administrator login, old TOTP/passkey login, known
notes and existing public links. Create additional users through **Manage users**.
`none` and `read_only` startup is rejected for an initialized multiuser volume;
those modes remain available for separate, fresh anonymous installations.

See [Multiuser and Internal Sharing](Multiuser-and-Internal-Sharing.md) for account
administration and recovery.

## Earlier upgrade: 6.5.0 to 6.6.0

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
  users/
    <immutable-user-id>/
      Meeting Notes.md             # Plaintext note
      a1b2...32-hex...ff.md.enc      # Protected ciphertext envelope
      attachments/                  # This owner's ordinary attachments
      .flatnotes/                   # Regenerable private search index
  .flatnotes-users.db               # Accounts, note catalog and internal grants
  .flatnotes-publications.db        # Public links and reserved slugs
  .flatnotes-passkeys.db            # Credential public keys when enabled
  .flatnotes-migration.json         # Upgrade journal
  .flatnotes-backups/before-multiuser/
```

An encrypted note can contain embedded encrypted attachments within
its `.md.enc` envelope. This does not create a second plaintext
attachment directory for that protected note.

The publication database contains public sharing state and permitted attachment
names. The account database contains password hashes and encrypted TOTP secrets,
alongside note ownership and internal grants. TOTP encryption derives its key
from `FLATNOTES_SECRET_KEY`; preserve the database and secret together. Protected
note passwords and decryption keys are absent from these databases.

Anonymous installations keep notes and attachments directly in `/data/`.
An old root `.flatnotes/` index can remain after migration; it is regenerable and
may contain historical plaintext. Handle old indexes and migration backups with
the same care as the original notes.

## Before upgrading

1. Record the currently deployed image digest or wheel version.
2. Stop the service and back up the entire persistent data directory, including
   all user workspaces and SQLite databases.
3. Preserve `FLATNOTES_SECRET_KEY` for sessions and encrypted TOTP secrets,
   any legacy pre-upgrade TOTP configuration, and the independent passwords
   needed to decrypt protected notes.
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

Use `ghcr.io/erathaowl/flatnotes-multiuser:v7.0.0` after that release is
published, or record the image digest for exact rollback. The `:edge` channel
tracks current tested `multiuser` commits and may include unreleased work.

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
network design. See [Docker and Releases](Docker-and-Releases.md).

## Python wheel update

Install the new wheel into the target virtual environment and
restart the service:

```bash
python3.13 -m venv .venv
. .venv/bin/activate
pip install --upgrade ./flatnotes-7.0.0-py3-none-any.whl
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

- The entire `users/` tree, including Markdown, `.md.enc` files and each owner's
  `attachments/` directory; include legacy root content where present.
- `.flatnotes-users.db`, `.flatnotes-publications.db` and `.flatnotes-passkeys.db`
  with a SQLite-consistent method.
- The migration journal and automatic backup until the upgrade is verified.
- The deployment configuration and **separately secured** secrets.

Each `.flatnotes/` contains a regenerable Whoosh index. You can omit these indexes
from a stopped-instance backup and let the application regenerate it.
Preserve the persistent SQLite databases. Restoring an older account database
can restore revoked grants, credentials or sessions; review access after restore.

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
revokes the old public link and updates the search index. Its stable catalog ID
survives and internal recipients retain read access. Choose new public settings
after conversion when publication is still wanted. Conversion does not securely erase historical plaintext
from browser drafts, backups or storage snapshots.

Test on a disposable note before migrating confidential material.

## Public-link expiration, migration and backup safety

Expiration is stored with individual publications in `.flatnotes-publications.db`. Public links are checked immediately on access, and a background cleanup pass runs at startup and approximately every 60 seconds. Expired or consumed links are revoked. The original note is removed only when its publication has `auto_delete_note=1`.

For ordinary Markdown, cleanup preserves attachments that remain referenced by
other notes in the same owner's workspace. For public single-view Markdown, it
waits for the short-lived attachment session to expire before deleting the note.
Encrypted attachments remain inside the encrypted file. Deletion checks the
stored catalog identity under the workspace write lock; an expired job cannot
delete a replacement note that reused the old title. Removing the original also
removes its internal grants.

### Upgrading from 6.3.0

Back up the entire data directory, especially `.flatnotes-publications.db`, `*.md`, `*.md.enc` and `attachments/`, before upgrading.

The startup transaction migrates active note-level rules for published notes to the corresponding publication records and retains their original deadlines and auto-deletion behavior. Active note-level rules on unpublished private notes are dropped, preserving those notes. Old consumed/expired records with pending deletion are finished by cleanup. After migration the obsolete note-level tables are removed. Restoring a pre-migration backup is required to downgrade to 6.3.0.

Manually unpublishing never triggers auto-deletion. Expiry and auto-deletion do not securely erase historic backups, cloud snapshots, or downloaded content.


## Monitoring and troubleshooting

Use `docker compose logs` for application startup diagnostics. Account and grant
audit events contain identifiers and permissions, without note content or
credentials. TOTP enrollment appears only in the authenticated account page.
Avoid recording request bodies for password and enrollment endpoints.

Relevant problems: [Troubleshooting](Troubleshooting.md).
Implementation boundaries: [Security and Cryptography](Security-and-Cryptography.md).

## Optional passkey database

When enabled, preserve `.flatnotes-passkeys.db` under `FLATNOTES_PATH` using a SQLite-consistent backup. Do not copy only the main file during active WAL writes. Restoring old backups can restore revoked credentials or older signature counters; review passkeys after a restore. See [Passkey Authentication](Passkey-Authentication.md).
