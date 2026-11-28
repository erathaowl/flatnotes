# Multiuser and Internal Sharing

flatnotes 7.0.0 supports administrator-managed accounts with private workspaces.
An owner can share a note with several existing accounts using authenticated
access. Creating an internal share does not create a public link.

## Create accounts

On the first start in `password` or `totp` mode, `FLATNOTES_USERNAME` and
`FLATNOTES_PASSWORD` create the initial administrator. Upgrading an existing
authenticated installation assigns its data to that administrator.

After initialization, accounts are stored in `.flatnotes-users.db`. Changing
the bootstrap environment variables does not rename an account or reset its
password. `FLATNOTES_SECRET_KEY` remains required on every start.

1. Sign in as an administrator and open **Menu → Manage users**.
2. Enter a username and select **User** or **Administrator**.
3. Choose **Create account**, copy the displayed temporary password and deliver
   it privately to its intended user.
4. The user signs in and opens **Account security** to set a personal password.

Temporary passwords expire after **24 hours** and must be changed before
accessing notes or sharing APIs. New account passwords require **12 to 4096
characters**. The account password policy is separate from the browser policy
for protected-note passwords.

Self-registration is unavailable. Ordinary accounts cannot create accounts
through the API. Administrators can change roles and enable or disable users;
the final enabled administrator cannot be disabled or demoted.

## Account authentication and recovery

Use **Menu → Account security** to change a password or enroll an authenticator app.
Enrollment displays the secret and an authenticator-app link in the authenticated
page, followed by code confirmation. Startup logs do not contain enrollment
QR codes or secrets. `totp` mode requires enrollment before normal access;
`password` mode allows accounts to enable TOTP individually.

Optional passkeys belong to the individual account. Enable the feature and
register credentials through **Menu → Passkeys**. A passkey authenticates its
owner and never decrypts a protected note. See
[Passkey Authentication](Passkey-Authentication.md).

The administrator's **Reset password** action issues a new temporary password
and invalidates previous sessions while retaining enrolled authentication
factors. **Recover account** also revokes passkeys and TOTP enrollment so the
user can enroll again. Required TOTP setup still applies after recovery.

An operator with trusted local server access can recover an existing
administrator using the deployment's data path and signing secret:

```bash
flatnotes --recover-admin admin
```

This command enables that administrator, prints a temporary password and revokes
previous sessions and factors. Run it in a private terminal on the server;
there is no unauthenticated recovery endpoint. It does not recover protected-note
passwords.

TOTP secrets are encrypted in the account database with a purpose-specific key
derived from `FLATNOTES_SECRET_KEY`. Back up the database and that secret.
Changing the server secret invalidates sessions and prevents decryption of
existing TOTP secrets; do not rotate it without an account-factor recovery plan.
Upgrades preserve the effective seed derived from the legacy `FLATNOTES_TOTP_KEY`.

## Share a note with people

Save the note, open **Share → People**, and select one or more existing
accounts. Choose **Read** or **Edit** for each recipient and save the selection.
Recipients open **Menu → Shared with me** to find the original note and its owner.

| Action | Owner | Read recipient | Edit recipient |
| --- | --- | --- | --- |
| Read an ordinary note | Yes | Yes | Yes |
| Read its authorized attachments | Yes | Yes | Yes |
| Change ordinary-note content | Yes | No | Yes |
| Upload attachments through that note | Yes | No | Yes |
| Rename or delete the original | Yes | No | No |
| Change recipients or public links | Yes | No | No |
| Change note protection | Yes | No | No |
| Read an encrypted note with its password | Yes | Yes | Read only |

Only the owner can change the grant list. Removing one recipient preserves
the other recipients' access. Permission changes apply to subsequent requests;
an open editor must reload after a conflict or access change.

Concurrent ordinary-note writes use a content revision. A save based on an
older revision receives HTTP **409** and the editor retains its unsaved content
for recovery. Owner, internal-editor and public-editor writes use the same check.

The shared list supports filtering by title or owner. The normal full-text
search, tags and quick-access results remain scoped to the account's own notes.

## Protected notes

Encrypted notes can be shared internally in **Read** mode. The recipient signs
in, retrieves ciphertext and enters the note's existing protection password in
the browser. The owner communicates that password separately. The list shows
a generic **Encrypted note** label because the title remains encrypted.

Account access alone does not supply a decryption key. The server receives
neither the note password nor plaintext through encrypted-note APIs. Revocation
blocks future downloads but cannot remove copies already received or passwords
already known to a recipient.

Protecting an existing shared ordinary note preserves its catalog identity and
reduces every recipient to read access. The old public publication is revoked.
The owner must communicate the protection password to intended recipients.

## Attachment and browser isolation

Each owner has a separate attachment directory. A note grant authorizes only
the files associated with that note. An editor cannot expose another private
owner file by typing its filename into Markdown. New files uploaded through
the shared editor become associated with that note. A rename-only owner save
does not expand the attachment permissions.

The application supports **one active account per application path and browser
profile**. Switching accounts invalidates other open tabs and discards late
responses from the previous session. Drafts are scoped by viewer and note ID.
Use separate browser profiles if simultaneous independent accounts are needed.

Private attachment URLs include the expected viewer ID. The server checks it
against the authenticated user and then checks the note permissions. This
prevents a delayed image request from using another account's browser cookie.

## Identity and lifecycle

Content lives under `FLATNOTES_PATH/users/<user-id>/`; user IDs are immutable.
SQLite maps note IDs to their owner and current filename. Renaming through the
application preserves the note ID and sharing grants.

A filesystem rename discovered outside the application is treated as a new
private note. Once the old path is observed missing, its old identity and grants
are removed. Replacing a file's contents at the same path is treated as editing
that existing note; revoke access before repurposing a shared file.

Disabling an account suspends its sessions, received shares, owned internal
shares and owned public links. Data and grants remain stored. Re-enabling
restores access subject to the existing public-link expiry settings.

Deleting a note removes its internal grants. Reusing its title through the
application creates a new identity. Expiring an ordinary public link preserves
internal grants while the original note remains. Selecting public-share
auto-delete removes the original for all recipients.

`FLATNOTES_SHARING_ENABLED=false` suspends public publications only. Internal
sharing remains available between authenticated accounts.

Administrators manage access but have no automatic note-reading permission in
the application. An operator able to reset credentials or inspect server files
remains trusted. Group permissions, account deletion, ownership transfer and
live simultaneous editing are outside this version.

## Upgrade and backup

The first authenticated 7.0.0 start migrates existing content into the bootstrap
administrator's workspace. Existing passkey handles, encrypted IDs, active
public URLs and TOTP enrollment are preserved. Previous sessions must sign in
again. A migrated data directory refuses `none` and `read_only` startup.

Before upgrading, stop the service and take a full volume backup plus a separate
backup of deployment secrets. Startup also creates
`.flatnotes-backups/before-multiuser` containing legacy notes, attachments and
the original publication/passkey databases. `.flatnotes-migration.json` records
progress so an interrupted file migration can resume.

To downgrade, restore the coherent pre-upgrade volume and the earlier image or
wheel. Replacing only the executable leaves the new layout and schema in place.
See [Operations and Backup](Operations-and-Backup.md) and
[API Reference](API-Reference.md).
