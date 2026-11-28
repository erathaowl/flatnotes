# Security Model and Cryptography

This document describes account isolation and the security boundary for protected
notes in flatnotes 7.0.0. It is a technical design reference, not a formal
third-party security audit.

## Trust boundary

The browser receives encrypted note bytes over HTTPS and performs all
password-based key derivation, encryption and decryption within its own
Web Worker. FastAPI stores opaque bytes, note identifiers, revisions and
publication permissions; it has no routine that can decrypt an encrypted
note and never receives that note's decryption password.

## Accounts and internal authorization

Authenticated installations store each user's content under an immutable user
ID. A SQLite catalog records ownership and stable note IDs, with explicit
`read` or `edit` grants to selected accounts. Every private request checks the
live account and note authorization. Administrator status permits account
management; it does not automatically authorize another user's note content.
Server operators remain trusted because they can read plaintext files or reset
credentials.

Only an owner can rename, delete, protect or reshare a note. Internal editors can
update ordinary Markdown and upload attachments through that shared note.
Encrypted internal shares provide ciphertext read access; the note password must
be communicated separately. The shared list does not reveal the encrypted title.
Disabling either owner or recipient suspends access. Grant revocation cannot
erase previously downloaded content or invalidate a password already known.

Account passwords use Argon2id with 64 MiB memory, three iterations and one lane.
New personal passwords require at least 12 characters; temporary passwords expire
after 24 hours. A JWT contains the immutable account ID and token version, checked
against live database state. Password reset, recovery and account disable revoke
existing sessions. Cookie authenticated writes validate origin.

TOTP enrollment secrets are encrypted in `.flatnotes-users.db` using Fernet and
a purpose-specific key derived from `FLATNOTES_SECRET_KEY` through HKDF-SHA256.
This protects a database copy only when the deployment secret remains separate.
Losing or replacing that secret requires account-factor recovery. Enrollment
occurs in the authenticated account page, with no secret or QR code in startup
logs. Passkey private keys stay with their authenticators.

A protected note's **title, Markdown, tags and embedded attachments**
are encrypted. The server can still observe ciphertext length, note ID,
modification time, requests, client IP addresses and public sharing state.

**Critical limitation:** the application server delivers the JavaScript
that executes in the browser. A compromised server or malicious
application update can supply code that captures plaintext or passwords.
Client-side cryptography does not protect against untrusted client code
delivered by the server.

## Version 1 envelope

Protected notes are stored as UTF-8 serialized JSON, named
`{32-hex-character-id}.md.enc` under `FLATNOTES_PATH/users/<user-id>/`
for authenticated installations.
They are not binary-serialized files.

Illustrative envelope structure (placeholders are not valid ciphertext):

```json
{
  "version": 1,
  "noteId": "a1b2c3d4e5f60123456789abcdef0123",
  "kdf": {
    "name": "argon2id",
    "memorySize": 65536,
    "iterations": 3,
    "parallelism": 1,
    "salt": "<base64>"
  },
  "wrappedKey": {
    "nonce": "<base64>",
    "ciphertext": "<base64>"
  },
  "data": {
    "nonce": "<base64>",
    "ciphertext": "<base64>"
  }
}
```

The `data` ciphertext contains a JSON object with `title`, `content` and
`attachments`. These fields are never included in the unencrypted header.

### Key derivation and encryption

| Item | Implemented choice |
| --- | --- |
| Password KDF | Argon2id via bundled `hash-wasm` |
| Memory | 65,536 KiB (64 MiB) |
| Iterations / parallelism | 3 / 1 |
| Random salt | 16 bytes, per note |
| Derived wrapping key | 32 bytes (256 bits) |
| Data encryption key | Fresh random 32 bytes, per note |
| Data and key wrapping | AES-256-GCM using Web Crypto |
| Nonces | Random 12 bytes per AES-GCM encryption |
| Authentication | AES-GCM 128-bit tag |
| Randomness | `crypto.getRandomValues()` |
| Authenticated associated data | `flatnotes:key:v1:{id}` and `flatnotes:data:v1:{id}` |

Each content save creates a new data nonce and encrypts the updated
content. The data encryption key is wrapped with a key derived from the
note password. The worker imports the data key as nonextractable.
The implementation currently uses a fixed KDF profile for version 1.

`FLATNOTES_ENCRYPTION_PASSWORD_MIN_LENGTH` and
`FLATNOTES_ENCRYPTION_PASSWORD_MIN_CLASSES` govern **new passwords** at
the UI level. They do **not** change Argon2id parameters or prevent
offline dictionary attacks against a copied file. They are not validated
by the server because the server never receives the password.

## Password and session lifecycle

A protection password is entered only in a browser form, never in the
query string, URL fragment or encrypted-note API request. Unlocking
uses the salt and encrypted key stored in the envelope. Incorrect
passwords or corrupted authentication tags fail decryption.

The note remains unlocked for the life of the active worker. **Lock**
terminates that worker; leaving the page also terminates it.
JavaScript cannot guarantee that all copies of data are physically
overwritten in browser memory. The plaintext may appear in the browser
DOM, rendered editor, clipboard (when copied) or local downloaded
exports while the note is unlocked.

There is no password recovery, user-based key escrow or implemented
password-change operation.

Protecting a new unsaved ordinary draft encrypts its current editor
content without creating a plaintext note on the server. Protecting
an existing note removes its active plaintext file, but historical
backups, browser drafts and deleted storage blocks may retain
plaintext. This conversion does not guarantee secure erasure.

## Public sharing of encrypted notes

A private encrypted note uses `/e/{id}` and regular flatnotes
authentication. An explicitly published encrypted note uses `/p/{slug}`,
which delivers ciphertext anonymously; the visitor still needs the
note password to decrypt it locally. Public encrypted links are always
read-only; older edit permissions are converted to read-only at startup.
Only the owner's private authenticated endpoint can update ciphertext.

Publication metadata is **not** encrypted: the server knows the
public slug, opaque note ID and read-only permission. A random slug is
recommended; custom slugs can be guessed. Using the encrypted title as
a public slug is deliberately unsupported.

## Public-link expiration and single-view security

Expiration belongs to the **publication**, not the note. Private owner access and search cannot consume a link or change its deadline. Public reads enforce expiration server-side.

For a public encrypted single-view link, the browser downloads ciphertext, derives its Argon2id key, authenticates the AES-GCM payload, and sends an independent domain-separated HMAC proof. Only the proof's SHA-256 verifier is stored with the public-link metadata. SQLite serializes claims using `BEGIN IMMEDIATE`, so one claim succeeds.

The browser's private unlock path does not contact the public single-view endpoint. A recipient who downloaded ciphertext can retain a copy and later decrypt it offline if they know the password. A read-once public link therefore limits application-mediated access.

Automatic note deletion is opt-in within the Share modal, unchecked by default. It removes active files but cannot erase historic backups or snapshots. Manually unpublishing preserves the original.


## Browser and attachment isolation

Version 6.5.0 applies a Content Security Policy to private and public
application HTML, together with a no-referrer policy and disabled caching.
Private attachment responses use `X-Content-Type-Options: nosniff` and
`Content-Security-Policy: sandbox`. Non-raster attachment types are served as
downloads; supported raster images can remain inline. These headers reduce
the risk of executable uploads running with the application's origin.

Version 7.0.0 binds private attachment URLs to both the note and expected viewer.
A recipient receives only that note's approved files. Editing Markdown to mention
another owner's attachment does not expand this allowlist; an explicit owner
content save or a file upload through the shared editor can add allowed files.
Rename-only saves retain the existing set. Storage rejects symlink escapes and
invalid path components.

The frontend supports one active account per application path and browser
profile. Account changes invalidate other tabs, cancel pending requests and
discard responses from the old session. Draft keys include viewer and note IDs.
Private responses use `Cache-Control: no-store`.

Private API endpoints still require authentication in `password` or
`totp` mode. A public Markdown link with `edit` permission deliberately
permits anonymous content edits to that one note; encrypted public links
remain read-only.

**Deployment requirement:** terminate HTTPS at a trusted reverse proxy and
keep the backend inaccessible directly from outside that proxy. Flatnotes
does not enforce HTTPS or HSTS itself. Password and passkey endpoints apply
built-in request limits; configure redirect, HSTS and additional per-IP throttling
at the proxy, with a trusted forwarded-client-IP chain. The
browser session token remains JavaScript-accessible, so same-origin script
injection is a relevant threat even with CSP.

## Security boundaries and limitations

- **Public slug history:** active and retired public slugs are reserved in
  persistent storage. Expiry, manual revocation and account changes do not release
  those reservations. Slugs already deleted by releases before 7.0.0 cannot be
  reconstructed automatically; preserve historical metadata when that history
  matters. See [Publishing Notes](Publishing-Notes.md).
- **Instance read-only mode (SEC-03):** anonymous Markdown public PATCH
  returns HTTP 403, and public GET reports read-only access. Public encrypted
  links are read-only in every authentication mode.


- Normal `.md` notes and their published versions are plaintext on the
  server. Do not confuse normal account authentication with encryption.
- A file renamed outside the application receives a new private identity once
  discovered. Replacing content at the same existing path retains that note's
  identity and grants. Use the application to preserve identity during renames,
  and revoke access before reusing a shared file for different material.
- Share and Expiration settings chosen on an unsaved note are held
  locally until the first save. Neither setting requires sending a
  note's encryption password to the server.
- Converting a previously plaintext note removes its current file and
  publication record. Deleted blocks, backups, browser drafts, logs and
  filesystem snapshots may retain historic plaintext. Secure erasure is
  not guaranteed.
- External Markdown resources can initiate browser requests; do not
  embed third-party resources into confidential notes. Encrypted page
  responses use CSP restrictions, but extension scripts and malicious
  browser software remain outside the protection guarantee.
- All encrypted-note API updates use ciphertext and a revision
  checksum, detecting concurrent modifications, rather than
  automatically resolving them.
- Encrypted files are limited to 4 MiB by backend storage; embedded
  attachments are limited to 2 MiB total by the editor.
- The encryption password must be strong enough to resist offline
  guessing, even if an administrator reduces the UI minimum.
- Client-side encryption requires Web Crypto and WebAssembly in a secure
  browser context. Use HTTPS for mobile and remote hosts. The browser
  treats its own `localhost` specially, but an HTTP LAN IP is generally
  not a secure context.

See [Encrypted Notes](https://github.com/erathaowl/flatnotes/wiki/Encrypted-Notes), [Operations and Backup](https://github.com/erathaowl/flatnotes/wiki/Operations-and-Backup)
and [API Reference](https://github.com/erathaowl/flatnotes/wiki/API-Reference).

## Optional WebAuthn account authentication

Passkey authentication verifies the configured origin, RP ID, one-time challenge,
authenticator signature and mandatory user verification through py_webauthn.
Credential public keys are bound to the account and persisted separately from
encrypted notes. Registration and individual credential removal require fresh
account credentials. Removing one passkey blocks its future login but retains
existing sessions; account recovery revokes sessions and all enrolled factors.
Passkeys do not decrypt protected notes. See
[Passkey Authentication](Passkey-Authentication.md) for configuration.
