"""Persistent WebAuthn credentials and one-time challenges."""
import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    bytes_to_base64url,
    options_to_json_dict,
    parse_authentication_credential_json,
    parse_client_data_json,
    parse_registration_credential_json,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)


class InvalidPasskey(ValueError):
    pass


class PasskeyConflict(ValueError):
    pass


class PasskeyRateLimit(ValueError):
    pass


class PasskeyStore:
    CHALLENGE_TTL = 120
    MAX_CREDENTIALS = 32
    CLIENT_LIMIT = 30
    GLOBAL_LIMIT = 300

    def __init__(self, data_path, username, rp_id, origin, rp_name):
        self.path = Path(data_path) / ".flatnotes-passkeys.db"
        self.username = username
        self.rp_id = rp_id
        self.origin = origin
        self.rp_name = rp_name
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS passkey_identity (
                    username TEXT PRIMARY KEY,
                    user_handle BLOB NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS passkeys (
                    credential_id BLOB PRIMARY KEY NOT NULL,
                    public_key BLOB NOT NULL,
                    user_handle BLOB NOT NULL,
                    username TEXT NOT NULL,
                    rp_id TEXT NOT NULL,
                    sign_count INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    transports TEXT NOT NULL,
                    device_type TEXT NOT NULL,
                    backed_up INTEGER NOT NULL,
                    created_at INTEGER NOT NULL,
                    last_used_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS passkey_challenges (
                    id TEXT PRIMARY KEY,
                    challenge BLOB NOT NULL,
                    purpose TEXT NOT NULL CHECK (
                        purpose IN ('registration', 'authentication')
                    ),
                    context TEXT NOT NULL,
                    session_binding TEXT,
                    expires_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS challenge_expiry
                    ON passkey_challenges (expires_at);
                CREATE TABLE IF NOT EXISTS passkey_rate_limits (
                    scope TEXT PRIMARY KEY,
                    minute INTEGER NOT NULL,
                    count INTEGER NOT NULL
                );
            """)
        with self.connection(write=True) as db:
            db.execute(
                "INSERT OR IGNORE INTO passkey_identity VALUES (?, ?)",
                (self.username, secrets.token_bytes(32)),
            )
            self.user_handle = db.execute(
                "SELECT user_handle FROM passkey_identity WHERE username = ?",
                (self.username,),
            ).fetchone()[0]

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except Exception:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    def rate_limit(self, client):
        minute = int(time.time()) // 60
        client_key = "client:" + hashlib.sha256(client.encode()).hexdigest()
        with self.connection(write=True) as db:
            db.execute("DELETE FROM passkey_rate_limits WHERE minute != ?", (minute,))
            for key, limit in (("global", self.GLOBAL_LIMIT),
                               (client_key, self.CLIENT_LIMIT)):
                row = db.execute(
                    "SELECT count FROM passkey_rate_limits WHERE scope = ?", (key,)
                ).fetchone()
                if row and row[0] >= limit:
                    raise PasskeyRateLimit()
            for key in ("global", client_key):
                db.execute(
                    """INSERT INTO passkey_rate_limits VALUES (?, ?, 1)
                       ON CONFLICT(scope) DO UPDATE SET count = count + 1""",
                    (key, minute),
                )

    @property
    def context(self):
        return json.dumps([self.username, self.rp_id, self.origin])

    def new_challenge(self, purpose, binding=None):
        challenge_id = secrets.token_urlsafe(32)
        challenge = secrets.token_bytes(32)
        now = int(time.time())
        with self.connection(write=True) as db:
            db.execute("DELETE FROM passkey_challenges WHERE expires_at <= ?", (now,))
            if db.execute("SELECT COUNT(*) FROM passkey_challenges").fetchone()[0] >= 1000:
                raise PasskeyRateLimit()
            db.execute(
                "INSERT INTO passkey_challenges VALUES (?, ?, ?, ?, ?, ?)",
                (challenge_id, challenge, purpose, self.context, binding,
                 now + self.CHALLENGE_TTL),
            )
        return challenge_id, challenge

    def consume_challenge(self, challenge_id, purpose, binding=None):
        # Commit deletion before verification, including failed verification.
        with self.connection(write=True) as db:
            row = db.execute(
                """DELETE FROM passkey_challenges
                   WHERE id = ? AND purpose = ? AND context = ?
                     AND session_binding IS ? RETURNING challenge, expires_at""",
                (challenge_id, purpose, self.context, binding),
            ).fetchone()
        if not row or row["expires_at"] <= int(time.time()):
            raise InvalidPasskey()
        return row["challenge"]

    def credentials(self):
        with self.connection() as db:
            return db.execute(
                """SELECT * FROM passkeys WHERE username = ? AND rp_id = ?
                   AND user_handle = ? ORDER BY created_at, credential_id""",
                (self.username, self.rp_id, self.user_handle),
            ).fetchall()

    @staticmethod
    def metadata(row):
        def timestamp(value):
            if value is not None:
                return datetime.fromtimestamp(value, timezone.utc).isoformat()
            return None

        return {
            "id": bytes_to_base64url(row["credential_id"]),
            "name": row["name"],
            "deviceType": row["device_type"],
            "backedUp": bool(row["backed_up"]),
            "createdAt": timestamp(row["created_at"]),
            "lastUsedAt": timestamp(row["last_used_at"]),
        }

    def list_credentials(self):
        return [self.metadata(row) for row in self.credentials()]

    def registration_options(self, binding):
        credentials = self.credentials()
        if len(credentials) >= self.MAX_CREDENTIALS:
            raise PasskeyConflict()
        challenge_id, challenge = self.new_challenge("registration", binding)
        options = generate_registration_options(
            rp_id=self.rp_id, rp_name=self.rp_name,
            user_name=self.username, user_id=self.user_handle,
            challenge=challenge, timeout=self.CHALLENGE_TTL * 1000,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED,
                require_resident_key=True,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
            exclude_credentials=[
                PublicKeyCredentialDescriptor(id=row["credential_id"])
                for row in credentials
            ],
        )
        return {"challengeId": challenge_id, "options": options_to_json_dict(options)}

    @staticmethod
    def check_client_data(credential):
        if parse_client_data_json(credential.response.client_data_json).cross_origin:
            raise InvalidPasskey()

    def register(self, challenge_id, binding, name, response):
        challenge = self.consume_challenge(challenge_id, "registration", binding)
        try:
            credential = parse_registration_credential_json(response)
            self.check_client_data(credential)
            verified = verify_registration_response(
                credential=credential, expected_challenge=challenge,
                expected_rp_id=self.rp_id, expected_origin=self.origin,
                require_user_verification=True,
            )
        except (WebAuthnException, ValueError, TypeError, KeyError) as error:
            raise InvalidPasskey() from error

        transports = [transport.value for transport in (credential.response.transports or [])]
        with self.connection(write=True) as db:
            count = db.execute(
                "SELECT COUNT(*) FROM passkeys WHERE username = ? AND rp_id = ?",
                (self.username, self.rp_id),
            ).fetchone()[0]
            if count >= self.MAX_CREDENTIALS:
                raise PasskeyConflict()
            try:
                row = db.execute(
                    """INSERT INTO passkeys VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                       RETURNING *""",
                    (verified.credential_id, verified.credential_public_key,
                     self.user_handle, self.username, self.rp_id, verified.sign_count,
                     name, json.dumps(transports), verified.credential_device_type.value,
                     int(verified.credential_backed_up), int(time.time())),
                ).fetchone()
            except sqlite3.IntegrityError as error:
                raise PasskeyConflict() from error
        return self.metadata(row)

    def authentication_options(self):
        challenge_id, challenge = self.new_challenge("authentication")
        options = generate_authentication_options(
            rp_id=self.rp_id, challenge=challenge, timeout=self.CHALLENGE_TTL * 1000,
            allow_credentials=[], user_verification=UserVerificationRequirement.REQUIRED,
        )
        return {"challengeId": challenge_id, "options": options_to_json_dict(options)}

    def authenticate(self, challenge_id, response):
        challenge = self.consume_challenge(challenge_id, "authentication")
        try:
            credential = parse_authentication_credential_json(response)
            self.check_client_data(credential)
            if credential.response.user_handle != self.user_handle:
                raise InvalidPasskey()
            # Serialize verification, counter updates and revocation.
            with self.connection(write=True) as db:
                row = db.execute(
                    """SELECT * FROM passkeys WHERE credential_id = ? AND username = ?
                       AND rp_id = ? AND user_handle = ?""",
                    (credential.raw_id, self.username, self.rp_id, self.user_handle),
                ).fetchone()
                if not row:
                    raise InvalidPasskey()
                verified = verify_authentication_response(
                    credential=credential, expected_challenge=challenge,
                    expected_rp_id=self.rp_id, expected_origin=self.origin,
                    credential_public_key=row["public_key"],
                    credential_current_sign_count=row["sign_count"],
                    require_user_verification=True,
                )
                if verified.credential_device_type.value != row["device_type"]:
                    raise InvalidPasskey()
                db.execute(
                    """UPDATE passkeys SET sign_count = ?, backed_up = ?, last_used_at = ?
                       WHERE credential_id = ?""",
                    (verified.new_sign_count, int(verified.credential_backed_up),
                     int(time.time()), credential.raw_id),
                )
        except (WebAuthnException, ValueError, TypeError, KeyError) as error:
            raise InvalidPasskey() from error

    def delete(self, credential_id):
        with self.connection(write=True) as db:
            return bool(db.execute(
                """DELETE FROM passkeys WHERE credential_id = ? AND username = ?
                   AND rp_id = ? AND user_handle = ?""",
                (credential_id, self.username, self.rp_id, self.user_handle),
            ).rowcount)
