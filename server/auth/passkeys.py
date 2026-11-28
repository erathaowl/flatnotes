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
    generate_authentication_options, generate_registration_options,
    verify_authentication_response, verify_registration_response,
)
from webauthn.helpers import (
    bytes_to_base64url, options_to_json_dict, parse_authentication_credential_json,
    parse_client_data_json, parse_registration_credential_json,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
    ResidentKeyRequirement, UserVerificationRequirement,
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

    def __init__(self, data_path, username, rp_id, origin, rp_name, users=None):
        self.path = Path(data_path) / ".flatnotes-passkeys.db"
        self.username = username
        self.rp_id = rp_id
        self.origin = origin
        self.rp_name = rp_name
        self.users = users
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS passkey_identity (
                    username TEXT PRIMARY KEY,
                    user_handle BLOB NOT NULL UNIQUE,
                    user_id TEXT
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
                    last_used_at INTEGER,
                    user_id TEXT,
                    passkey_version INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS passkey_challenges (
                    id TEXT PRIMARY KEY,
                    challenge BLOB NOT NULL,
                    purpose TEXT NOT NULL CHECK (purpose IN ('registration', 'authentication')),
                    context TEXT NOT NULL,
                    session_binding TEXT,
                    expires_at INTEGER NOT NULL,
                    issued_at REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS challenge_expiry ON passkey_challenges (expires_at);
                CREATE TABLE IF NOT EXISTS passkey_rate_limits (
                    scope TEXT PRIMARY KEY,
                    minute INTEGER NOT NULL,
                    count INTEGER NOT NULL
                );
            """)
            for table, additions in {
                "passkey_identity": {"user_id": "TEXT"},
                "passkeys": {"user_id": "TEXT", "passkey_version": "INTEGER NOT NULL DEFAULT 0"},
                "passkey_challenges": {"issued_at": "REAL NOT NULL DEFAULT 0"},
            }.items():
                columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
                for name, definition in additions.items():
                    if name not in columns:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        if self.users:
            self.migrate_legacy()
        default = self.users.get_by_username(username) if self.users else None
        self.user_handle = self._identity(default)
        self.path.chmod(0o600)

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

    def migrate_legacy(self):
        """Attach old records to immutable IDs without replacing user handles."""
        if not self.users:
            return
        with self.connection(write=True) as db:
            for user in self.users.list_users():
                db.execute("UPDATE passkey_identity SET user_id=? WHERE username=? AND user_id IS NULL",
                           (user["id"], user["username"]))
                db.execute("UPDATE passkeys SET user_id=? WHERE username=? AND user_id IS NULL",
                           (user["id"], user["username"]))
            db.execute("DELETE FROM passkey_challenges WHERE issued_at=0")

    def _identity(self, user=None):
        username = user["username"] if user else self.username
        user_id = user["id"] if user else None
        with self.connection(write=True) as db:
            db.execute("INSERT OR IGNORE INTO passkey_identity(username,user_handle,user_id) VALUES(?,?,?)",
                       (username, secrets.token_bytes(32), user_id))
            row = db.execute("SELECT * FROM passkey_identity WHERE username=?", (username,)).fetchone()
            if user_id and row["user_id"] != user_id:
                raise InvalidPasskey()
            return row["user_handle"]

    def _current_user(self, user):
        if not self.users:
            return user
        if user is None:
            raise InvalidPasskey()
        current = self.users.get(user["id"])
        if not current or not current["enabled"] or current["token_version"] != user["token_version"]:
            raise InvalidPasskey()
        return current

    def rate_limit(self, client):
        minute = int(time.time()) // 60
        client_key = "client:" + hashlib.sha256(client.encode()).hexdigest()
        with self.connection(write=True) as db:
            db.execute("DELETE FROM passkey_rate_limits WHERE minute != ?", (minute,))
            for key, limit in (("global", self.GLOBAL_LIMIT), (client_key, self.CLIENT_LIMIT)):
                row = db.execute("SELECT count FROM passkey_rate_limits WHERE scope=?", (key,)).fetchone()
                if row and row[0] >= limit:
                    raise PasskeyRateLimit()
            for key in ("global", client_key):
                db.execute("""INSERT INTO passkey_rate_limits VALUES(?,?,1)
                    ON CONFLICT(scope) DO UPDATE SET count=count+1""", (key, minute))

    @property
    def context(self):
        return self._context()

    def _context(self, user=None):
        identity = user["id"] if user else (None if self.users else self.username)
        version = user["token_version"] if user else None
        return json.dumps([identity, self.rp_id, self.origin, version])

    def new_challenge(self, purpose, binding=None, user=None):
        challenge_id, challenge = secrets.token_urlsafe(32), secrets.token_bytes(32)
        now = time.time()
        with self.connection(write=True) as db:
            db.execute("DELETE FROM passkey_challenges WHERE expires_at<=?", (now,))
            if db.execute("SELECT count(*) FROM passkey_challenges").fetchone()[0] >= 1000:
                raise PasskeyRateLimit()
            db.execute("""INSERT INTO passkey_challenges
                (id,challenge,purpose,context,session_binding,expires_at,issued_at) VALUES(?,?,?,?,?,?,?)""",
                (challenge_id, challenge, purpose, self._context(user), binding, now + self.CHALLENGE_TTL, now))
        return challenge_id, challenge

    def _consume(self, challenge_id, purpose, binding=None, user=None):
        with self.connection(write=True) as db:
            row = db.execute("""DELETE FROM passkey_challenges WHERE id=? AND purpose=?
                AND context=? AND session_binding IS ? RETURNING challenge,expires_at,issued_at""",
                (challenge_id, purpose, self._context(user), binding)).fetchone()
        if not row or row["expires_at"] <= time.time():
            raise InvalidPasskey()
        return row

    def consume_challenge(self, challenge_id, purpose, binding=None, user=None):
        return self._consume(challenge_id, purpose, binding, user)["challenge"]

    def credentials(self, user=None):
        user = self._current_user(user)
        identity = self._identity(user)
        username = user["username"] if user else self.username
        with self.connection() as db:
            rows = db.execute("""SELECT * FROM passkeys WHERE username=? AND rp_id=?
                AND user_handle=? ORDER BY created_at,credential_id""", (username, self.rp_id, identity)).fetchall()
        return [row for row in rows if not self.users or (
            row["user_id"] == user["id"] and row["passkey_version"] == user["passkey_version"]
        )]

    @staticmethod
    def metadata(row):
        def timestamp(value):
            return datetime.fromtimestamp(value, timezone.utc).isoformat() if value is not None else None
        return {"id": bytes_to_base64url(row["credential_id"]), "name": row["name"],
                "deviceType": row["device_type"], "backedUp": bool(row["backed_up"]),
                "createdAt": timestamp(row["created_at"]), "lastUsedAt": timestamp(row["last_used_at"])}

    def list_credentials(self, user=None):
        return [self.metadata(row) for row in self.credentials(user)]

    def registration_options(self, binding, user=None):
        user = self._current_user(user)
        credentials = self.credentials(user)
        if len(credentials) >= self.MAX_CREDENTIALS:
            raise PasskeyConflict()
        challenge_id, challenge = self.new_challenge("registration", binding, user)
        options = generate_registration_options(
            rp_id=self.rp_id, rp_name=self.rp_name,
            user_name=user["username"] if user else self.username, user_id=self._identity(user),
            challenge=challenge, timeout=self.CHALLENGE_TTL * 1000,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED, require_resident_key=True,
                user_verification=UserVerificationRequirement.REQUIRED),
            exclude_credentials=[PublicKeyCredentialDescriptor(id=row["credential_id"]) for row in credentials],
        )
        return {"challengeId": challenge_id, "options": options_to_json_dict(options)}

    @staticmethod
    def check_client_data(credential):
        if parse_client_data_json(credential.response.client_data_json).cross_origin:
            raise InvalidPasskey()

    def register(self, challenge_id, binding, name, response, user=None):
        user = self._current_user(user)
        challenge = self.consume_challenge(challenge_id, "registration", binding, user)
        try:
            credential = parse_registration_credential_json(response)
            self.check_client_data(credential)
            verified = verify_registration_response(
                credential=credential, expected_challenge=challenge, expected_rp_id=self.rp_id,
                expected_origin=self.origin, require_user_verification=True)
        except (WebAuthnException, ValueError, TypeError, KeyError) as error:
            raise InvalidPasskey() from error
        identity = self._identity(user)
        username = user["username"] if user else self.username
        transports = [transport.value for transport in (credential.response.transports or [])]
        with self.connection(write=True) as db:
            user = self._current_user(user)
            count = db.execute("SELECT count(*) FROM passkeys WHERE username=? AND rp_id=? AND passkey_version=?",
                               (username, self.rp_id, user["passkey_version"] if user else 0)).fetchone()[0]
            if count >= self.MAX_CREDENTIALS:
                raise PasskeyConflict()
            try:
                row = db.execute("""INSERT INTO passkeys(credential_id,public_key,user_handle,username,
                    rp_id,sign_count,name,transports,device_type,backed_up,created_at,user_id,passkey_version)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING *""",
                    (verified.credential_id, verified.credential_public_key, identity, username,
                     self.rp_id, verified.sign_count, name, json.dumps(transports),
                     verified.credential_device_type.value, int(verified.credential_backed_up),
                     int(time.time()), user["id"] if user else None, user["passkey_version"] if user else 0)).fetchone()
            except sqlite3.IntegrityError as error:
                raise PasskeyConflict() from error
        return self.metadata(row)

    def authentication_options(self):
        challenge_id, challenge = self.new_challenge("authentication")
        options = generate_authentication_options(
            rp_id=self.rp_id, challenge=challenge, timeout=self.CHALLENGE_TTL * 1000,
            allow_credentials=[], user_verification=UserVerificationRequirement.REQUIRED)
        return {"challengeId": challenge_id, "options": options_to_json_dict(options)}

    def authenticate(self, challenge_id, response):
        challenge = self._consume(challenge_id, "authentication")
        try:
            credential = parse_authentication_credential_json(response)
            self.check_client_data(credential)
            with self.connection(write=True) as db:
                row = db.execute("SELECT * FROM passkeys WHERE credential_id=? AND rp_id=?",
                                 (credential.raw_id, self.rp_id)).fetchone()
                if not row or credential.response.user_handle != row["user_handle"]:
                    raise InvalidPasskey()
                if self.users:
                    user = self.users.get(row["user_id"])
                    if (not user or not user["enabled"] or row["passkey_version"] != user["passkey_version"]
                            or challenge["issued_at"] < user["auth_changed_at"]):
                        raise InvalidPasskey()
                else:
                    user = None
                    if row["username"] != self.username or row["user_handle"] != self.user_handle:
                        raise InvalidPasskey()
                verified = verify_authentication_response(
                    credential=credential, expected_challenge=challenge["challenge"],
                    expected_rp_id=self.rp_id, expected_origin=self.origin,
                    credential_public_key=row["public_key"], credential_current_sign_count=row["sign_count"],
                    require_user_verification=True)
                if verified.credential_device_type.value != row["device_type"]:
                    raise InvalidPasskey()
                if self.users:
                    user = self._current_user(user)
                db.execute("""UPDATE passkeys SET sign_count=?,backed_up=?,last_used_at=?
                    WHERE credential_id=?""", (verified.new_sign_count,
                    int(verified.credential_backed_up), int(time.time()), credential.raw_id))
        except (WebAuthnException, ValueError, TypeError, KeyError) as error:
            raise InvalidPasskey() from error
        return user

    def delete(self, credential_id, user=None):
        user = self._current_user(user)
        identity = self._identity(user)
        with self.connection(write=True) as db:
            return bool(db.execute("""DELETE FROM passkeys WHERE credential_id=? AND username=?
                AND rp_id=? AND user_handle=?""", (credential_id,
                user["username"] if user else self.username, self.rp_id, identity)).rowcount)

    def revoke_user(self, user_id):
        with self.connection(write=True) as db:
            db.execute("DELETE FROM passkeys WHERE user_id=?", (user_id,))
