# Environment Variables

This is the configuration reference for [erathaowl/flatnotes](https://github.com/erathaowl/flatnotes). Most settings are optional. The Docker image sets `FLATNOTES_PATH=/data`, listens on port 8080, and defaults to user/group ID 1000.

## Storage and networking

| Variable | Default | Description |
| --- | --- | --- |
| `FLATNOTES_PATH` | `/data` in Docker | Persistent directory for workspaces, account databases and attachments; required outside Docker |
| `FLATNOTES_PATH_PREFIX` | empty | Serve the app at a subpath, e.g. `/flatnotes` (leading slash, no trailing slash) |
| `FLATNOTES_HOST` | `0.0.0.0` in Docker | Listening address inside the container |
| `FLATNOTES_PORT` | `8080` in Docker | Listening port inside the container |
| `PUID` / `PGID` | `1000` | UID/GID for file permissions when container starts as root |

The configured directory must be writable. Ordinary notes are plaintext
`.md` files, while protected notes use encrypted `.md.enc` envelopes.
In authenticated modes, each user's content, `attachments/` and regenerable
`.flatnotes/` Whoosh index live under `users/<user-id>/`. Fresh anonymous modes
retain the original flat layout. See [Operations and Backup](https://github.com/erathaowl/flatnotes/wiki/Operations-and-Backup).

The root directory holds `.flatnotes-users.db` for accounts and internal grants,
`.flatnotes-publications.db` for public links, and `.flatnotes-passkeys.db` when
passkeys are used. Preserve all of them when backing up or migrating.

## Authentication

| Variable | Default | Description |
| --- | --- | --- |
| `FLATNOTES_AUTH_TYPE` | `password` | `none`, `read_only`, `password`, or `totp` |
| `FLATNOTES_USERNAME` | required for first authenticated initialization | Bootstrap administrator username; ignored for account updates after initialization |
| `FLATNOTES_PASSWORD` | required for first authenticated initialization | Bootstrap administrator password; changing the environment does not reset existing accounts |
| `FLATNOTES_SECRET_KEY` | required for password/TOTP | Persistent JWT signing secret; also derives the encryption key for stored TOTP secrets |
| `FLATNOTES_SESSION_EXPIRY_DAYS` | `30` | JWT session lifetime in days |
| `FLATNOTES_TOTP_KEY` | unset | Optional legacy bootstrap TOTP seed; after initialization, enroll and recover each account through account management |
| `FLATNOTES_PASSKEY_ENABLED` | `false` | Enable WebAuthn sign-in with password or TOTP mode |
| `FLATNOTES_PASSKEY_RP_ID` | required when enabled | Exact external origin hostname |
| `FLATNOTES_PASSKEY_ORIGIN` | required when enabled | Exact external HTTPS origin without path or trailing slash |

See [Passkey Authentication](Passkey-Authentication.md) for setup.

### Authentication modes

- **`none`**: unrestricted anonymous reading and editing.
- **`read_only`**: anonymous reading of all notes, with changes disabled.
- **`password`**: administrator-managed accounts with private workspaces; each account can enable TOTP.
- **`totp`**: requires TOTP enrollment for accounts before normal access.

To expose *only individual published notes* without login, use `password` or `totp`, then enable public sharing on selected notes. The two anonymous global modes cannot enforce this isolation.

An initialized multiuser volume refuses startup in `none` or `read_only` mode.
There is no self-registration setting. Administrators create accounts through
**Manage users**; temporary passwords expire after 24 hours and must be replaced.
See [Multiuser and Internal Sharing](Multiuser-and-Internal-Sharing.md).

### Personal instance exposed through a reverse proxy

Use HTTPS and keep the application port accessible only to your reverse proxy.
Use a long, unique account password and a persistent random
`FLATNOTES_SECRET_KEY`. Enable `totp` if you want a second authentication
factor. A public Markdown share with `permission: edit` is intentionally
editable by anyone who knows its URL; prefer random share slugs.

For an Nginx reverse proxy, limit failed *and successful* requests to the login
endpoint with a small per-IP limit. For example, put the zone inside the
Nginx `http` context and the location inside the virtual host:

```nginx
limit_req_zone $binary_remote_addr zone=flatnotes_login:10m rate=5r/m;

location = /api/token {
    limit_req zone=flatnotes_login burst=3 nodelay;
    limit_req_status 429;
    proxy_pass http://127.0.0.1:18080;
}
```

If deployed under a path prefix, adjust the login location. Configure the
trusted client-IP chain before using forwarded headers for rate limiting.
This configuration is an example; an actual deployment must be checked
separately. The browser stores JWTs in JavaScript-accessible storage, so
protecting against same-origin script injection remains important.

### TOTP setup

To require TOTP enrollment, use a persistent signing secret and bootstrap
credentials for the first start:

```yaml
environment:
  FLATNOTES_AUTH_TYPE: "totp"
  FLATNOTES_USERNAME: "admin"
  FLATNOTES_PASSWORD: "${FLATNOTES_PASSWORD}"
  FLATNOTES_SECRET_KEY: "${FLATNOTES_SECRET_KEY}"
  FLATNOTES_SESSION_EXPIRY_DAYS: "1"
```

Generate a signing secret once (for example, `openssl rand -hex 32`), preserve it
securely, and start the service:

```bash
docker compose up -d
```

Sign in, open **Account security**, confirm the account password and start
authenticator setup. The page displays a manual secret and an authenticator-app
link. Confirm a fresh six-digit code to finish enrollment. Startup logs contain
no QR code or enrollment secret. Required setup blocks note access until finished.

Upgrading an installation with `FLATNOTES_TOTP_KEY` preserves the effective
legacy seed, so its existing authenticator continues to work. The optional
environment seed is used only during initial account creation. Changing it later
does not reset enrollment. The stored seed is encrypted with a key derived from
`FLATNOTES_SECRET_KEY`; changing that signing secret makes existing TOTP secrets
unreadable as well as invalidating sessions. Preserve the database and secret
together. Use administrator recovery or the trusted local recovery command when
an account loses access to its factors.

For direct API use, `/api/token` accepts separate `username`, `password` and
`totp` fields. Appending the six-digit code to the password remains supported for
legacy clients.

## Encryption and sharing feature switches

| Variable | Default | Behavior |
| --- | --- | --- |
| `FLATNOTES_ENCRYPTION_ENABLED` | `false` | Enable creation and protection of notes. Already encrypted notes remain readable when disabled. |
| `FLATNOTES_SHARING_ENABLED` | `true` | Enable public-link controls and endpoints. Disabling it preserves metadata and leaves internal sharing available. |

### Protected-note password policy

| Variable | Default | Description |
| --- | --- | --- |
| `FLATNOTES_ENCRYPTION_PASSWORD_MIN_LENGTH` | `12` | Minimum length for newly created passwords (0 to 1024; 0 disables minimum length) |
| `FLATNOTES_ENCRYPTION_PASSWORD_MIN_CLASSES` | `0` | Minimum number of distinct character categories (0 to 4; 0 disables complexity enforcement) |

The four categories are **lowercase**, **uppercase**, **numbers** and
**symbols**. For example, `MIN_CLASSES=3` requires any three different
categories, without requiring one specific combination. The `0` value
disables the corresponding complexity check, but the protection password
field still requires a nonempty value. Policies are enforced by the
browser during note creation/conversion, rather than by inspecting
passwords on the server.

Example:

```yaml
environment:
  FLATNOTES_ENCRYPTION_PASSWORD_MIN_LENGTH: "8"
  FLATNOTES_ENCRYPTION_PASSWORD_MIN_CLASSES: "3"
```

Both parameters are exposed by `/api/config` so the browser can enforce
them when creating a protected note or encrypting an existing Markdown
note. The protection password itself remains in the browser. Existing
encrypted notes can always be unlocked with their previous password.
The owner can delete an encrypted note without
unlocking it.

Normal notes are stored as `.md` files. Protected notes use opaque
filenames ending in `.md.enc`. Encryption keys, passwords, titles and
protected content are handled by the browser. The server stores ciphertext
and does not index encrypted notes.

See [Encrypted Notes](https://github.com/erathaowl/flatnotes/wiki/Encrypted-Notes).

## Sharing expiration configuration

Expiration is configured **per publication** inside the **Share** dialog. There are no expiration-specific environment variables or global defaults. A new share starts with no expiration and automatic note deletion unchecked.

The global control `FLATNOTES_SHARING_ENABLED` determines whether public
publication is available. Internal grants have no expiration setting and remain
independent of this flag. See [Publishing Notes](https://github.com/erathaowl/flatnotes/wiki/Publishing-Notes).


## Quick access on the home page

| Variable | Default | Description |
| --- | --- | --- |
| `FLATNOTES_QUICK_ACCESS_HIDE` | `false` | `true` hides quick-access notes |
| `FLATNOTES_QUICK_ACCESS_TITLE` | `RECENTLY MODIFIED` | Quick-access section heading |
| `FLATNOTES_QUICK_ACCESS_TERM` | `*` | Search expression, e.g. `#pinned` |
| `FLATNOTES_QUICK_ACCESS_SORT` | `lastModified` | One of `score`, `title`, `lastModified` |
| `FLATNOTES_QUICK_ACCESS_LIMIT` | `4` | Maximum number of quick-access notes |

The legacy `FLATNOTES_HIDE_RECENTLY_MODIFIED` variable is deprecated and supported for compatibility.

## Optional branding

| Variable | Default | Description |
| --- | --- | --- |
| `FLATNOTES_SITE_TITLE` | `flatnotes` | Application wordmark and browser tab title |
| `FLATNOTES_LOGO_PATH` | unset | Absolute path inside the container to a custom logo (SVG, PNG, JPEG, WebP) |
| `FLATNOTES_FAVICON_PATH` | unset | Absolute path inside the container to a custom favicon (ICO, SVG, PNG, JPEG, WebP) |

Example when `./data:/data` is mounted:

```yaml
environment:
  FLATNOTES_SITE_TITLE: "Team Notes"
  FLATNOTES_LOGO_PATH: "/data/branding/logo.svg"
  FLATNOTES_FAVICON_PATH: "/data/branding/favicon.ico"
```

Place the files on the host under `./data/branding/`. Files must exist at startup; unsupported extensions and invalid paths cause a startup error. Unset variables retain the original branding. A custom logo replaces both the default icon and wordmark. See [Custom Branding](https://github.com/erathaowl/flatnotes/wiki/Custom-Branding).

## Sharing settings

The global switch `FLATNOTES_SHARING_ENABLED` controls whether
publication is available (default `true`). Per-note **Share**
settings choose `private`, `read` or `edit`; public links are
read-only when first enabled. Disabling sharing suspends the
public ordinary-note and encrypted-note API endpoints with HTTP 404
and hides the public-link controls. The **People** section remains available.
Existing SQLite publication records
are preserved for later re-enabling.

Publication settings, link identifiers, and attachment permissions persist in `/data/.flatnotes-publications.db`. See [Publishing Notes](https://github.com/erathaowl/flatnotes/wiki/Publishing-Notes).

All environment variables are read at startup. Update your
Compose or service configuration and restart the process to apply
changes. Bootstrap account variables do not update initialized users. Account
passwords and roles are changed through the application or recovery command.
Feature flags cannot recover a forgotten encryption password.

## More information

- [Docker and Releases](https://github.com/erathaowl/flatnotes/wiki/Docker-and-Releases)
- [README](https://github.com/erathaowl/flatnotes/blob/master/README.md)
