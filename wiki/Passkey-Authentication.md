# Passkey Authentication

Passkeys are an optional WebAuthn login method for the existing single-user
flatnotes account. They work with discoverable credentials, including platform
authenticators, compatible hardware security keys and synchronized passkey
managers. Account authentication remains independent of protected-note encryption.

## Enable passkeys

For a deployment at https://notes.example.com, add the following environment
variables to the existing Docker Compose or wheel configuration:

```yaml
FLATNOTES_AUTH_TYPE: "password"
FLATNOTES_PASSKEY_ENABLED: "true"
FLATNOTES_PASSKEY_RP_ID: "notes.example.com"
FLATNOTES_PASSKEY_ORIGIN: "https://notes.example.com"
```

Keep your existing username, password and JWT secret. The `totp` mode also
supports passkeys; signing in uses either password plus TOTP or a verified
passkey. The feature is off by default and cannot be enabled in `none` or
`read_only` mode.

Use the exact browser-visible HTTPS origin (scheme, hostname and non-default
port, without a trailing slash or path). The RP ID is its hostname, without
a port. For development, `http://localhost:8080` with RP ID `localhost` is
also supported. A private IP over HTTP is not a suitable browser context.
When deploying below a path prefix, omit the path from the origin.

## Register and sign in

1. Sign in with your existing account credentials.
2. Open **Menu → Passkeys → Add passkey**.
3. Enter a recognizable name and confirm your account password. In TOTP mode,
   enter a fresh one-time code (a recently consumed code cannot be reused).
4. Confirm the browser/authenticator prompt.
5. On future visits, select **Sign in with a passkey** on the login screen.

Multiple passkeys can be registered (up to 32 per account/RP). The login
button appears only when the feature is enabled and the browser supports
WebAuthn. Remember Me and post-login redirects work as with password login.

## Remove or recover

Open the Passkeys page, select Remove beside the credential, and confirm the
account password and TOTP if configured. Removal blocks future passkey
authentication but does not revoke already issued JWT sessions. Remove
the credential from the authenticator separately if desired.

If a device is lost, use another registered passkey or your existing password
(and TOTP, if enabled) to sign in, then remove the lost credential. Passkeys
do not replace your recovery credentials. Changing the JWT secret invalidates
existing sessions. Changing the configured username or RP ID makes the old
credentials unusable under the new configuration; enroll again. Changing
the origin with the same RP ID may preserve compatible passkeys, but
outstanding challenges are invalidated.

## Persistence and security

The separate `.flatnotes-passkeys.db` SQLite database lives under
`FLATNOTES_PATH` and contains credential public keys, account identifiers,
metadata, expiring challenges and rate-limit counters. Private keys remain
with the authenticator. Protect the database against unauthorized modification
and use SQLite-consistent backups; restoring an older backup may restore
revoked credentials or outdated counters. Disabling the feature preserves
the database. Do not copy a live WAL database without its committed changes.

Registration and deletion require fresh account credentials in addition
to a valid JWT. Challenges expire in two minutes and are single-use.
The library verifies origin, RP ID, user verification and signatures.
Passkey endpoints use fixed per-client and global request limits. Deploy
behind a trusted HTTPS reverse proxy with rate limiting for the existing
password login endpoint; configure trusted proxy forwarding correctly.

Passkey login issues the existing JWT, with the configured session lifetime.
It does not unlock encrypted notes or change their passwords. WebAuthn
protects the login ceremony against phishing; existing session theft,
compromised application servers and the password fallback remain risks.

## Troubleshooting

- Missing passkey button: check the feature flag, authentication mode and secure
  browser context.
- Registration failure: verify the exact browser origin, RP ID, fresh
  credentials and discoverable credential support.
- Expired challenge: repeat the operation.
- Login fails after domain migration or revocation: use your password and
  register a new passkey.
- HTTP 429: wait a minute and retry; behind a proxy check client IP forwarding.

See [Environment Variables](Environment-Variables.md),
[API Reference](API-Reference.md) and [Operations and Backup](Operations-and-Backup.md).
