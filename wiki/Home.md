# flatnotes Wiki

Complete documentation for
[erathaowl/flatnotes](https://github.com/erathaowl/flatnotes),
a self-hosted Markdown note-taking application with optional
browser-only encryption, administrator-managed accounts, internal sharing, publication, attachments,
full-text search and custom branding.

**Documentation version: 7.0.0.** This version adds private user workspaces,
administrator-managed accounts and authenticated sharing with selected people.
See the [7.0.0 release notes](https://github.com/erathaowl/flatnotes/blob/master/.github/release-notes/v7.0.0.md)
for changes and upgrade guidance. Published packages are listed under
[Releases](https://github.com/erathaowl/flatnotes/releases).
[English README](https://github.com/erathaowl/flatnotes/blob/master/README.md) ·
[README italiano](https://github.com/erathaowl/flatnotes/blob/master/readme-it.md) ·
[GitHub Actions](https://github.com/erathaowl/flatnotes/actions)

## Start here

1. [Docker and Releases](https://github.com/erathaowl/flatnotes/wiki/Docker-and-Releases):
   install with Docker Compose, wheel or an application archive.
2. [Environment Variables](https://github.com/erathaowl/flatnotes/wiki/Environment-Variables):
   authentication, optional encryption, password policies and sharing flags.
3. [Multiuser and Internal Sharing](https://github.com/erathaowl/flatnotes/wiki/Multiuser-and-Internal-Sharing):
   create accounts, share with named recipients and recover access.
4. [Notes and Editor](https://github.com/erathaowl/flatnotes/wiki/Notes-and-Editor):
   create, edit, search, protect and export notes.
5. [Encrypted Notes](https://github.com/erathaowl/flatnotes/wiki/Encrypted-Notes):
   protect an existing note, unlock, share, attach files and delete.
6. [Publishing Notes](https://github.com/erathaowl/flatnotes/wiki/Publishing-Notes):
   publish encrypted notes read-only and optionally editable Markdown links.
7. [Operations and Backup](https://github.com/erathaowl/flatnotes/wiki/Operations-and-Backup):
   upgrade safely and preserve persistent files.

Expiration is configured inside Share and only affects its public link.
An unchecked-by-default auto-delete option can also delete the original
note at expiration. See
[Publishing Notes](https://github.com/erathaowl/flatnotes/wiki/Publishing-Notes).

## Reference and advanced topics

| Page | Description |
| --- | --- |
| [Security and Cryptography](https://github.com/erathaowl/flatnotes/wiki/Security-and-Cryptography) | Threat model, key hierarchy, Argon2id, AES-GCM and encrypted envelope |
| [API Reference](https://github.com/erathaowl/flatnotes/wiki/API-Reference) | REST routes for ordinary, public and encrypted notes |
| [Image Support](https://github.com/erathaowl/flatnotes/wiki/Image-Support) | Ordinary attachments, encrypted embedded files and limits |
| [Advanced Searching](https://github.com/erathaowl/flatnotes/wiki/Advanced-Searching) | Whoosh query syntax and fields |
| [Tagging](https://github.com/erathaowl/flatnotes/wiki/Tagging) | Hashtags, filtering and encrypted-note limitations |
| [Keyboard Shortcuts](https://github.com/erathaowl/flatnotes/wiki/Keyboard-Shortcuts) | Navigation and editor key combinations |
| [Custom Branding](https://github.com/erathaowl/flatnotes/wiki/Custom-Branding) | Site title, logo and favicon |
| [Troubleshooting](https://github.com/erathaowl/flatnotes/wiki/Troubleshooting) | Direct URLs, browser crypto, passwords, sharing and saves |

## How the application stores notes

| Kind | Storage | Visibility to server | Search |
| --- | --- | --- | --- |
| Ordinary note | `FLATNOTES_PATH/users/<user-id>/{title}.md` | Title and plaintext content | Owner's Whoosh index |
| Protected note | `FLATNOTES_PATH/users/<user-id>/{random-id}.md.enc` | Opaque ID, ciphertext and timestamps | Excluded |
| Ordinary attachments | `FLATNOTES_PATH/users/<user-id>/attachments/` | Plaintext files | Not full-text indexed |
| Encrypted attachments | Embedded in the `.md.enc` envelope | Ciphertext only | Excluded |
| Public link metadata | `FLATNOTES_PATH/.flatnotes-publications.db` | Slug, note reference, access rules | Not the note content |
| Accounts and internal shares | `FLATNOTES_PATH/.flatnotes-users.db` | Password hashes, encrypted TOTP secrets, ownership, grants | Not the note content |
| Passkeys | `FLATNOTES_PATH/.flatnotes-passkeys.db` | Public credential keys and metadata | Not the note content |

Each workspace's `.flatnotes/` folder contains its regenerable Whoosh index.
Back up the whole data directory and `FLATNOTES_SECRET_KEY`; the latter also
protects stored TOTP secrets. Fresh anonymous `none` and `read_only` installations
retain the original flat layout and do not provide accounts or internal sharing.

## URLs and access

- `/n/{title}`: ordinary note.
- `/account`: account password and TOTP enrollment.
- `/admin/users`: account management for administrators.
- `/shared` and `/shared/{id}`: notes shared with the signed-in account.
- `/encrypted`: list and manage protected notes.
- `/e/{id}`: private protected note, unlocked with a separate password.
- `/p/{slug}`: publicly shared note, read-only for encrypted notes and optionally editable for Markdown.
- `/note/{title}`: legacy route, redirected in the client.

With `password` or `totp` authentication, only explicitly published
notes can be accessed anonymously. Publicly shared encrypted notes
still require a note password to decrypt locally.

## Frequently asked questions

**Can I recover a protected note's password?** No. flatnotes
does not know or store the note password. Its owner
can delete the ciphertext through `/encrypted` without unlocking it.

**Is a protected note searchable?** No. Its title, Markdown and tags
are encrypted. The list displays opaque identifiers.

**Can I change the protected-note password policy?** Yes. Set the
environment variables for minimum length and minimum number of
character categories; they govern new passwords in the browser.
Existing encrypted notes continue to unlock with their original
passwords. Account passwords have a separate minimum of 12 characters.

**Can I share protected notes?** Yes. Internal recipients sign in and enter
the separately communicated note password. Optional public links use `/p/{slug}`.
Both kinds of encrypted share are read-only.

**Does locking a note protect historical plaintext?** A note
originally stored as `.md` may still exist in old backups,
snapshots or deleted disk blocks. Existing encrypted files remain
encrypted while stored.

**Can I restore from backup?** Yes, if you preserve `.md`,
`.md.enc`, ordinary attachments, all SQLite databases, `FLATNOTES_SECRET_KEY`
and the note passwords needed for encrypted data. For rollback across the
7.0.0 migration, restore the pre-upgrade volume together with the earlier image.

## Documentation maintenance

The authoritative Markdown source for these pages lives in
[`wiki/` on master](https://github.com/erathaowl/flatnotes/tree/master/wiki).
The [Publish Wiki workflow](https://github.com/erathaowl/flatnotes/actions/workflows/publish-wiki.yml)
synchronizes the repository directory with this GitHub Wiki.

## Optional passkey sign-in

See [Passkey Authentication](Passkey-Authentication.md) for WebAuthn setup, enrollment, recovery and security.
