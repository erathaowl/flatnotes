# Troubleshooting

Use this checklist for flatnotes 7.0.0. Avoid sharing passwords,
authenticated tokens, or decrypted note contents when reporting bugs.

## Check the selected edition

Multiuser deployments use `ghcr.io/erathaowl/flatnotes-multiuser`; Single-user
uses `ghcr.io/erathaowl/flatnotes`. Include the full image name, tag or digest
when reporting a problem. A released Multiuser image does not update the
Single-user image's `latest` channel. The older `flatnotes:multiuser` alias is
retained as a legacy build. See [Editions and Releases](Editions-and-Releases.md).

## Refreshing `/encrypted` shows JSON 404

The application uses Vue history-mode routes and needs FastAPI (or
your reverse proxy) to serve the frontend shell for direct navigation.
Since 6.4.0 the backend registers `/encrypted` as a page URL.

If you still receive `{"detail":"Not Found"}`, verify that your
container really runs the updated image and that the reverse proxy
is forwarding the route to flatnotes, rather than to another app.
`flatnotes-multiuser:edge` and `flatnotes-multiuser:v7.0.0` are separate
image tags. The latter is available after release `multiuser-v7.0.0`.

## Share dialog controls are not reachable on a phone

Since v6.5.0, the Share dialog is bounded by the available browser viewport.
Its contents scroll within the dialog, while Save, Apply and Close remain
accessible near the bottom. If the old layout still appears on iPhone Safari,
verify the deployed image tag, pull and restart the container, then reload the
page to refresh its compiled frontend assets.

The browser smoke suite covers a short 390×600 touch viewport, but physical
iOS Safari can render its toolbar and safe areas differently. Include device
model, iOS/Safari version and screenshots when reporting a remaining issue.

## Encryption does not work from a phone

Web Crypto and its associated APIs require a secure browser
context. Open flatnotes via HTTPS on mobile or another remote
device. HTTP on a private LAN address is typically insufficient.
`http://localhost` is a browser exception only for the local
device itself.

Check that your reverse proxy serves the application and its
bundled JavaScript, Web Worker and WebAssembly assets from the
same origin. A restrictive external CSP might block those assets.

## “Incorrect password or damaged encrypted note”

The browser cannot unlock the wrapped data key or authenticate
the encrypted payload. Check the password, the correct note link
and the integrity of the backed-up `.md.enc` file.

The server does not possess a recovery key. If the password is
lost, its owner can still delete the opaque note
from `/encrypted`, but cannot recover its contents.

## Protected note cannot be saved

- Give the note a nonempty title. The *Title* placeholder appears
  above the toolbar, and a missing-title error appears under it.
- Check `FLATNOTES_ENCRYPTION_ENABLED=true` for new saves.
- Check that the total encrypted envelope is below 4 MiB and
  embedded attachments total at most 2 MiB.
- HTTP 409 means the ciphertext revision changed, or the new
  note ID already exists. Avoid overwriting edits from another tab.
- HTTP 401/403 indicates an authentication or write-permission issue.
- Update to a build that includes the fix for Vue reactive
  attachment proxies before troubleshooting missing network requests.

The encrypted editor never sends plaintext Markdown or the
protection password through its save API.

## Cannot protect an ordinary note

- Select **Protect** from the ordinary editor. It works with a new draft and with an existing note, including unsaved edits. A new draft is encrypted without first saving a plaintext `.md` file on the server.
- Ensure the feature flag allows encryption and you own the note.
- Remove or embed plaintext external attachments; conversion blocks
  the recognized external attachment patterns.
- The protection password must satisfy the browser's configured
  length and character-category requirements.
- For an existing note, HTTP 409 indicates the underlying Markdown file changed after it was opened. Reload before converting. For an unsaved draft, confirm that the title is present and the current editor content is available.

Old plaintext data may remain in backups or snapshots even after a
successful conversion.

## New note: Share or expiration settings do not appear immediately

For a new ordinary or encrypted note, the Share modal stages its access level, URL, expiration and auto-delete settings locally using **Apply**. Save the **note itself** to create the publication and start the timer. A publication failure leaves the note intact; reopen Share to retry.

Existing notes apply Share changes when you click Save. Internal **People**
sharing requires a saved note. The former standalone Expiration modal and
expired-notes page have been removed.


## Public sharing stopped working

Check `FLATNOTES_SHARING_ENABLED`, the note's Share settings
and its public slug. Revocation or slug changes invalidate the old
link. For protected notes, the recipient also needs the encryption
password delivered separately from the URL.
Check whether the owner is enabled. Retired public slugs remain reserved; create
a new URL to publish again after revocation or expiry. Internal sharing remains
available when the public-sharing flag is disabled.

A public editable Markdown link permits anonymous modification and should be
handled as a bearer capability. Avoid predictable custom slugs
for sensitive sharing.

## Changes to the password policy

The two policy variables affect the **creation** of new protection
passwords, including converting an ordinary note. They do not
change existing cryptographic envelopes, and unlocking a previously
encrypted note does not revalidate the password against new rules.

The minimum character-category value is 0–4, and the minimum
length is 0–1024. A value of 0 disables the corresponding policy
check, though the user still must enter a nonempty password.

## Public links and HTTP 410

HTTP 410 on a public link indicates its time limit expired or its single public view was consumed. Cleanup later removes the publication; the link may then return HTTP 404. The original note remains accessible privately unless **Automatically delete this note when the share expires** was selected.

Opening the private note does not consume its public link. The first public single-view Markdown response includes an attachment token valid for up to 180 seconds. Encrypted single-view links require successful browser decryption followed by a valid unlock proof.

No expiration-specific environment variables are required. Configure expiration from Share. A failed publication can be retried without deleting the saved note.

See [Publishing Notes](Publishing-Notes.md).


## TOTP login fails

Account TOTP is independent from protected-note passwords.
Check device time synchronization and enter a fresh six-digit code in the login
form's TOTP field. A consumed code cannot be reused immediately. Enrollment lives
in **Account security**; startup logs contain no enrollment secret or QR code.

An upgrade preserves the legacy seed. Changing `FLATNOTES_TOTP_KEY` after account
initialization does not reset it. Restore the matching `FLATNOTES_SECRET_KEY`
when restoring the account database, because TOTP seed encryption depends on it.
If factors are lost, ask an administrator to recover the account. A trusted
server operator can recover an existing administrator with:

```bash
flatnotes --recover-admin admin
```

Use the deployment's existing data path and signing secret. Recovery issues a
24-hour temporary password, revokes prior sessions and factors, and requires a
password change plus any required TOTP enrollment.

## Environment password changes have no effect

`FLATNOTES_USERNAME` and `FLATNOTES_PASSWORD` are bootstrap-only settings in 7.0.0.
Use **Account security** to change your password, or **Manage users** to issue a
temporary password. Self-registration is unavailable. A temporary password must
be replaced within 24 hours; an administrator can issue another if it expires.

HTTP 403 during first login can indicate unfinished password change or required
TOTP enrollment. Complete **Account security** before opening notes. HTTP 401
after a reset or disable indicates the old session has been revoked.

## Shared note or attachment returns 404

Verify that the owner granted access to the current account and both accounts
are enabled. Only the owner can rename, delete or reshare. The internal shared
list uses **Menu → Shared with me**; the private `/n/{title}` URL always refers to
the current user's own workspace.

Private file URLs require the expected `viewer` ID. Reload the note after
switching accounts; one browser profile supports one active account per
application path. Recipients can retrieve only attachments approved for that
note. Adding another private filename to Markdown does not grant file access.

## Ordinary note save returns 409

Someone saved a newer revision after your editor loaded. Preserve the local text,
reload the note and apply your intended changes to the current version. API
clients must send the last returned `revision` on owner and internal-editor
PATCH requests. Omit `newContent` when only renaming a note.

## Startup refuses anonymous mode after upgrade

A multiuser volume cannot start with `FLATNOTES_AUTH_TYPE=none` or `read_only`.
Restore the authenticated mode. To downgrade, stop the service and restore the
coherent pre-upgrade volume together with the previous image. The migration
journal supports retry after an interruption; do not delete it to bypass a
reported file conflict. See [Operations and Backup](Operations-and-Backup.md).

## Finding documentation and reports

- [Environment Variables](Environment-Variables.md)
- [Notes and Editor](Notes-and-Editor.md)
- [Encrypted Notes](Encrypted-Notes.md)
- [API Reference](API-Reference.md)
- [Operations and Backup](Operations-and-Backup.md)

For reproducible bug reports, include the deployed version/tag,
browser platform, operation performed, and HTTP status codes.
Exclude secrets and note plaintext.

## Passkey login or registration fails

Check the feature flag, exact external origin and RP ID, HTTPS, discoverable credential support, and fresh account credentials for enrollment. Use the existing password/TOTP login if a passkey is unavailable. See [Passkey Authentication](Passkey-Authentication.md).
