# API Reference

flatnotes exposes OpenAPI documentation at `/docs` and the schema at
`/openapi.json`. Prefixes follow `FLATNOTES_PATH_PREFIX` when configured.
This page explains the account, sharing, note and encrypted-byte routes used by
the 7.0.0 frontend. See the generated schema for exact response models.

## Authentication

In `password` and `totp` modes, authenticated endpoints require a JWT
in the `Authorization: Bearer ...` header or the supported authentication
cookie. The login endpoint is `POST /api/token`.

The JSON login body contains `username`, `password` and, when enrolled, `totp`.
Appending the current six-digit code to the password remains compatible with
legacy API clients. A token identifies an immutable user ID and token version.
Every authenticated request checks the live account, enabled state and version;
resetting credentials or disabling an account invalidates its prior sessions.
The protected note's encryption password is never sent to the API.

New accounts must replace their temporary password and complete required TOTP
enrollment. `/api/me` and setup routes remain available during this process;
normal note and sharing APIs return HTTP 403 until setup is complete. Cookie
authenticated mutations validate the request origin. Use a Bearer token for
non-browser clients.

`none` and `read_only` are instance-wide anonymous access modes; use
`password` or `totp` to keep unshared notes private. An initialized multiuser
volume cannot be started in either anonymous mode.

### Account management

| Method | Endpoint | Request / result |
| --- | --- | --- |
| GET | `/api/me` | Current user, role, enabled state and setup requirements |
| POST | `/api/me/password` | `{currentPassword,newPassword,totp?}` → replacement session and user |
| POST | `/api/me/totp/setup` | `{password,totp?}` → temporary enrollment `secret` and `uri` |
| POST | `/api/me/totp/confirm` | `{code}` → replacement session and user |
| DELETE | `/api/me/totp` | `{password,totp?}`; allowed when TOTP is optional |
| GET | `/api/admin/users` | Administrator-only user list |
| POST | `/api/admin/users` | `{username,role}` → `{user,temporaryPassword}` (201) |
| PATCH | `/api/admin/users/{id}` | `{role?,enabled?}` → updated user |
| POST | `/api/admin/users/{id}/reset-password` | New temporary password; existing factors retained |
| POST | `/api/admin/users/{id}/recover` | New temporary password; sessions, TOTP and passkeys revoked |
| GET | `/api/share-recipients?q=...` | Up to 100 enabled accounts other than the current user; IDs and usernames |

Roles are `admin` and `user`. Temporary passwords last 24 hours and must be
changed. New personal passwords contain 12 to 4096 characters. The last enabled
administrator cannot be disabled or demoted. There is no registration API and
administrator status does not grant access to another user's notes.

The user response includes `id`, `username`, `role`, `enabled`,
`mustChangePassword`, `tokenVersion`, `totpEnabled`, `totpRequired`,
`setupRequired`, `createdAt` and `lastLoginAt`. Treat enrollment secrets and
temporary passwords as credentials; never write them into request logs.

### Optional passkey API

These endpoints are registered only when `FLATNOTES_PASSKEY_ENABLED=true`.
Configuration exposes `passkeyEnabled`. POST and DELETE requests must include
the configured browser Origin header; management requests also require a JWT.

| Method | Endpoint | Request / result |
| --- | --- | --- |
| POST | `/api/passkeys/register/options` | Authenticated; password and optional TOTP → challengeId and options |
| POST | `/api/passkeys/register/verify` | Authenticated; challengeId, name, credential → metadata (201) |
| POST | `/api/passkeys/login/options` | Public; challengeId and options |
| POST | `/api/passkeys/login/verify` | Public; challengeId, credential → existing Token response |
| GET | `/api/passkeys` | Authenticated; list public credential metadata |
| DELETE | `/api/passkeys/{id}` | Authenticated; password and optional TOTP → 204 |

Credential IDs are Base64URL strings. Registration and deletion require fresh
account credentials. Challenges expire after 120 seconds and can be consumed
only once. Authentication failures are generic; excessive requests receive
HTTP 429. See [Passkey Authentication](Passkey-Authentication.md).

## General endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/config` | Public UI flags, branding, auth type and password-policy settings |
| GET | `/api/auth-check` | Check current authentication |
| GET | `/api/search` | Search the current user's ordinary Markdown notes |
| GET | `/api/tags` | Read the current user's ordinary-note tags |
| POST | `/api/notes` | Create ordinary note (authenticated write) |
| GET | `/api/notes/{title}` | Read ordinary note |
| PATCH | `/api/notes/{title}` | Update title and/or body |
| DELETE | `/api/notes/{title}` | Delete ordinary note |
| POST | `/api/attachments` | Upload ordinary-note attachment |
| GET | `/api/attachments/{filename}?viewer={userId}` | Read the current owner's attachment, including previews before the first note save |

The ordinary-note API operates on plaintext Markdown. Use the
encrypted-note API when plaintext must never reach the server.

In authenticated mode these routes operate on the current user's workspace.
The note response includes its stable catalog `id`, `revision`, `ownerId`,
`ownerUsername` and `permission`, alongside `title`, `content` and `lastModified`.

Owner `PATCH /api/notes/{title}` requires the previously read `revision` and
accepts `newTitle` and/or `newContent`:

```json
{
  "newContent": "Updated Markdown",
  "revision": "<revision from the last GET>"
}
```

A stale revision returns HTTP 409. Omit `newContent` for a rename-only update;
explicit owner content saves also approve the attachment references in that
content. This matters after a recipient has edited a shared note. Owner,
internal-editor and public-editor writes participate in the same revision check.
Fresh anonymous installations retain their existing ordinary-note API behavior.

## Internal sharing

All routes below require a fully initialized, enabled account. They do not create
public links and remain available when `FLATNOTES_SHARING_ENABLED=false`.

| Method | Endpoint | Request / result |
| --- | --- | --- |
| GET | `/api/note-shares/{noteId}` | Owner-only recipient list |
| PUT | `/api/note-shares/{noteId}` | Owner-only replacement of the complete recipient list |
| GET | `/api/shared-notes` | Notes granted to the current user, with owner and permission metadata |
| GET | `/api/shared-notes/{noteId}` | Plain note metadata and content, or encrypted-note metadata |
| PATCH | `/api/shared-notes/{noteId}` | Editor-only `{newContent,revision}` for an ordinary note |
| GET | `/api/shared-notes/{noteId}/encrypted` | Raw encrypted envelope; read access only |
| POST | `/api/shared-notes/{noteId}/attachments` | Editor-only multipart `file`; adds the uploaded file to this note's allowed attachments |
| GET | `/api/note-files/{noteId}/{filename}?viewer={userId}` | Note-authorized attachment for the expected authenticated viewer |

`noteId` is the stable catalog ID, including for encrypted notes. It differs from
an encrypted envelope's cryptographic ID. Grant replacement uses:

```json
{
  "recipients": [
    {"userId": "<recipient ID>", "permission": "read"},
    {"userId": "<another recipient ID>", "permission": "edit"}
  ]
}
```

GET and PUT grant responses are arrays of `{userId,username,permission,enabled}`.
An empty array revokes all internal recipients. Encrypted notes accept only
`read`; protecting a shared ordinary note retains its catalog ID and reduces
existing grants to `read`.

Shared metadata contains `id`, `kind`, `title`, `ownerId`, `ownerUsername`,
`permission`, `lastModified` and `revision`. Plain-note detail also includes
`content`. Encrypted metadata uses the generic title `Encrypted note`; the real
title stays encrypted. Ciphertext responses include `X-Note-Id`, `X-Catalog-Id`
and `X-Revision`, using the same envelope format as the owner API.

Recipients can edit ordinary content only when granted `edit`. Rename, delete,
protection changes and recipient/publication management remain owner-only.
Disabled owners suspend access for their recipients; disabled recipients cannot
use their grants. Missing authorization generally returns HTTP 404 to avoid
disclosing another user's note.

Attachment URLs must bind both the note and the expected viewer. The required
`viewer` query parameter must match the authenticated user. A recipient receives
only files associated with that note; adding a guessed owner's filename to
Markdown does not authorize it. Markdown itself retains relative
`attachments/...` references and the frontend rewrites them to protected routes.

## Public ordinary-note endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/notes/{title}/publication` | Read publication state |
| PUT | `/api/notes/{title}/publication` | Create or update publication |
| DELETE | `/api/notes/{title}/publication` | Revoke publication |
| GET | `/api/public/notes/{slug}` | Retrieve a published ordinary note |
| PATCH | `/api/public/notes/{slug}` | Edit it when permission is `edit` |
| GET | `/api/public/notes/{slug}/attachments/{filename}` | Read an allowlisted attachment |

Publication settings are expressed as:

```json
{
  "slugMode": "random",
  "permission": "read",
  "slug": null
}
```

Available `slugMode` values are `random`, `title` and `custom`.
Permissions for ordinary Markdown publications are `read` and `edit`. Under
`FLATNOTES_AUTH_TYPE=read_only`, public GET reports `read` and public PATCH
returns HTTP 403, even for previously editable links. Changing the slug revokes the
old URL. Anonymous edits use a returned `revision` value and
`newContent` in the PATCH payload.

## Authenticated encrypted-note API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/encrypted-notes` | List the owner's opaque note IDs, catalog IDs and modified times |
| GET | `/api/encrypted-notes/{id}` | Download raw encrypted envelope |
| PUT | `/api/encrypted-notes/{id}` | Create or replace encrypted envelope |
| DELETE | `/api/encrypted-notes/{id}` | Delete ciphertext and publication, no note password required |
| POST | `/api/encrypted-notes/protect/{title}/{id}` | Convert an existing plain note to ciphertext, including unsaved editor changes |
| GET | `/api/encrypted-notes/{id}/publication` | Read encrypted-note publication |
| PUT | `/api/encrypted-notes/{id}/publication` | Create/update encrypted-note publication |
| DELETE | `/api/encrypted-notes/{id}/publication` | Revoke encrypted-note publication |

The `id` is a 32-character lowercase hexadecimal identifier. The
`GET` response body is raw encrypted bytes with
`Content-Type: application/octet-stream`. It includes the headers
`X-Revision` (SHA-256 of ciphertext), `X-Note-Id` and `X-Catalog-Id` in
authenticated mode. List/save results also include `catalogId`; use that value
for internal-sharing endpoints.

`PUT` sends ciphertext as the body and `X-Revision` as a header.
Use `X-Revision: *` when creating a new note; subsequent updates
must provide the previously returned revision, or HTTP 409 is returned.

The conversion endpoint requires `X-Source-Modified` matching
the original `.md` file's last-modified timestamp. HTTP 409
prevents replacing a newer source. The browser can encrypt current
unsaved editor changes directly; the server writes ciphertext and
removes the old plaintext file and publication. The catalog ID survives the
conversion, with internal recipients reduced to read access.

**Protect for a new unsaved ordinary note** uses
`PUT /api/encrypted-notes/{id}` and `X-Revision: *`,
because the source `.md` file does not exist. The first
server-side copy is ciphertext; the UI can then publish it
using `PUT /api/encrypted-notes/{id}/publication` if requested.

## Public encrypted-note API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/public/encrypted-notes/{slug}` | Download ciphertext, without login |

`GET` includes `X-Edit-Permission: read`. Anonymous PUT to the same
endpoint returns HTTP 405. Encrypted publications accept only `permission: read`;
requests for `edit` return HTTP 422. Legacy editable encrypted publications
are automatically converted to read-only at startup without changing their URLs.
The private authenticated PUT route still supports owner edits with `X-Revision`.
No endpoint requests or accepts the note's encryption password.

Encrypted publications support **random** and **custom** slugs only.
The `title` slug mode is rejected to avoid disclosing the title.

## Sharing expiration API

Sharing expiration is configured through publication endpoints, using the same payload for ordinary and encrypted shares.

| Method | Path | Purpose |
| --- | --- | --- |
| GET/PUT | `/api/notes/{title}/publication` | Read/create/update Markdown share and expiration |
| DELETE | `/api/notes/{title}/publication` | Unpublish while preserving the original note |
| GET/PUT | `/api/encrypted-notes/{id}/publication` | Read/create/update encrypted share and expiration |
| DELETE | `/api/encrypted-notes/{id}/publication` | Unpublish while preserving the encrypted note |
| POST | `/api/public/encrypted-notes/{slug}/view` | Claim a public encrypted single view |

The PUT payload accepts `expiration`: `none` (default), `once`, positive `Nh` or `Nd`, and `autoDeleteNote` (default false). A single-view publication must be read-only. Auto-delete is valid only with a configured expiration.

```json
{
  "slugMode": "random",
  "permission": "read",
  "expiration": "7d",
  "autoDeleteNote": false
}
```

For an encrypted `once` share, an additional `viewVerifier` is required: the SHA-256 digest of the browser-generated unlock proof. The public claim submits `{"proof":"<64-hex>"}` after local decryption.

Publication responses include `expiration`, `expiresAt` (UTC Unix timestamp), `autoDeleteNote` and `expired`. A publication may return 410 immediately after expiry, then 404 when its metadata has been cleaned up.

The owner's authenticated `GET /api/notes/{title}` and `GET /api/encrypted-notes/{id}` do not consume or check the public-link expiration. Notes remain privately searchable and editable until explicitly deleted or auto-deleted.

The Share dialog stages new-note settings in the browser until the first successful note Save. The first note is created without an expiration policy; its publication is saved afterward. The former note-level expiration endpoints have been removed in 6.4.0.


## Feature flags and errors

`FLATNOTES_ENCRYPTION_ENABLED=false` disables new encryption and
encrypted writes. Existing ciphertext remains readable; deletion by
its owner remains available.

`FLATNOTES_SHARING_ENABLED=false` suspends encrypted-note publication
endpoints. Publication flags are exposed through `/api/config`.
The switch is enforced by both ordinary-note and encrypted-note
publication endpoints, including anonymous GET and write routes.
Existing publication settings remain in SQLite and are restored
when the switch is enabled again.
Internal-sharing endpoints remain available throughout.

Common responses: HTTP 401 for missing account authentication, 403
for disallowed writes, 404 for unavailable notes/publications, 409
for revision or slug collisions, 422 for invalid values, and 429 for rate limits.

## API cautions

A successful encrypted PUT confirms the server saved bytes. It does
not prove they are decryptable: the server cannot validate ciphertext
cryptographically. The browser must round-trip-test encryption,
passwords and files. Never send a note password in URL parameters,
request headers or request bodies.
