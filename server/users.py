"""Local accounts, password verification and account recovery."""

import base64
import hashlib
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from threading import BoundedSemaphore

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pyotp import TOTP, random_base32

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
PASSWORD_MIN_LENGTH = 12


class LoginRateLimit(ValueError):
    """The login attempt budget has been exhausted."""


class UserStore:
    def __init__(self, data_path, secret_key, require_totp=False):
        self.path = Path(data_path) / ".flatnotes-users.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.require_totp = require_totp
        self.hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1)
        self._password_checks = BoundedSemaphore(2)
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                   info=b"flatnotes account TOTP v1").derive(secret_key.encode())
        self.cipher = Fernet(base64.urlsafe_b64encode(key))
        self.dummy_hash = self.hasher.hash(secrets.token_urlsafe(32))
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin', 'user')),
                    enabled INTEGER NOT NULL DEFAULT 1,
                    must_change_password INTEGER NOT NULL DEFAULT 0,
                    temporary_password_expires_at REAL,
                    token_version INTEGER NOT NULL DEFAULT 0,
                    passkey_version INTEGER NOT NULL DEFAULT 0,
                    auth_changed_at REAL NOT NULL DEFAULT 0,
                    totp_secret TEXT,
                    totp_pending_secret TEXT,
                    totp_pending_expires_at REAL,
                    totp_required INTEGER NOT NULL DEFAULT 0,
                    last_totp_step INTEGER,
                    created_at REAL NOT NULL,
                    last_login_at REAL
                );
                CREATE TABLE IF NOT EXISTS account_rate_limits (
                    scope TEXT PRIMARY KEY,
                    window INTEGER NOT NULL,
                    count INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS account_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
            """)
        self.path.chmod(0o600)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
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

    @staticmethod
    def normalize_username(username):
        username = username.strip().lower()
        if not USERNAME_PATTERN.fullmatch(username):
            raise ValueError("Use 1 to 64 letters, digits, dots, underscores or hyphens")
        return username

    @staticmethod
    def validate_password(password):
        if not isinstance(password, str) or not PASSWORD_MIN_LENGTH <= len(password) <= 4096:
            raise ValueError("Password must contain between 12 and 4096 characters")

    def _user(self, row):
        if row is None:
            return None
        user = dict(row)
        for key in ("enabled", "must_change_password", "totp_required"):
            user[key] = bool(user[key])
        user["totp_enabled"] = bool(user["totp_secret"])
        user["totp_required"] = bool(self.require_totp or user["totp_required"])
        return user

    def get(self, user_id, db=None):
        if db is None:
            with self.connection() as connection:
                return self.get(user_id, connection)
        return self._user(db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())

    def get_by_username(self, username, db=None):
        if db is None:
            with self.connection() as connection:
                return self.get_by_username(username, connection)
        return self._user(db.execute(
            "SELECT * FROM users WHERE username=? COLLATE NOCASE", (username.strip(),)
        ).fetchone())

    def list_users(self):
        with self.connection() as db:
            return [self._user(row) for row in db.execute("SELECT * FROM users ORDER BY username")]

    @staticmethod
    def setup_required(user):
        return bool(user["must_change_password"] or (
            user["totp_required"] and not user["totp_enabled"]
        ))

    def public(self, user):
        return {
            "id": user["id"], "username": user["username"], "role": user["role"],
            "enabled": user["enabled"], "mustChangePassword": user["must_change_password"],
            "tokenVersion": user["token_version"], "totpEnabled": user["totp_enabled"],
            "totpRequired": user["totp_required"], "setupRequired": self.setup_required(user),
            "createdAt": user["created_at"], "lastLoginAt": user["last_login_at"],
        }

    def bootstrap(self, username=None, password=None, totp_seed=None):
        with self.connection(write=True) as db:
            saved = db.execute("SELECT value FROM account_metadata WHERE key='bootstrap_user_id'").fetchone()
            if saved:
                return self.get(saved["value"], db)
            existing = db.execute("SELECT id FROM users ORDER BY created_at LIMIT 1").fetchone()
            if existing:
                user_id = existing["id"]
            else:
                if not username or not password:
                    raise ValueError("FLATNOTES_USERNAME and FLATNOTES_PASSWORD are required for initial setup")
                # Existing deployments can have usernames outside the new-account policy.
                username = username.strip().lower()
                if not username or len(username) > 255 or len(password) > 4096:
                    raise ValueError("Invalid bootstrap account credentials")
                user_id = uuid.uuid4().hex
                db.execute(
                    """INSERT INTO users(id,username,password_hash,role,totp_secret,created_at)
                       VALUES(?,?,?,'admin',?,?)""",
                    (user_id, username, self.hasher.hash(password),
                     self.encrypt_secret(totp_seed) if totp_seed else None, time.time()),
                )
            db.execute("INSERT INTO account_metadata VALUES('bootstrap_user_id',?)", (user_id,))
            return self.get(user_id, db)

    def create(self, username, role="user"):
        username = self.normalize_username(username)
        if role not in ("admin", "user"):
            raise ValueError("Invalid role")
        password = secrets.token_urlsafe(24)
        user_id = uuid.uuid4().hex
        password_hash = self.hasher.hash(password)
        try:
            with self.connection(write=True) as db:
                db.execute(
                    """INSERT INTO users(id,username,password_hash,role,must_change_password,
                       temporary_password_expires_at,created_at) VALUES(?,?,?,?,1,?,?)""",
                    (user_id, username, password_hash, role, time.time() + 86400, time.time()),
                )
                user = self.get(user_id, db)
        except sqlite3.IntegrityError as error:
            raise ValueError("Username already exists") from error
        return user, password

    def update(self, user_id, role=None, enabled=None):
        if role is not None and role not in ("admin", "user"):
            raise ValueError("Invalid role")
        with self.connection(write=True) as db:
            user = self.get(user_id, db)
            if not user:
                raise KeyError(user_id)
            new_role = role if role is not None else user["role"]
            new_enabled = bool(enabled) if enabled is not None else user["enabled"]
            if user["role"] == "admin" and user["enabled"] and (new_role != "admin" or not new_enabled):
                count = db.execute("SELECT count(*) FROM users WHERE role='admin' AND enabled=1").fetchone()[0]
                if count <= 1:
                    raise ValueError("The last enabled administrator cannot be disabled or demoted")
            if (new_role, new_enabled) != (user["role"], user["enabled"]):
                db.execute(
                    """UPDATE users SET role=?,enabled=?,token_version=token_version+1,
                       auth_changed_at=? WHERE id=?""",
                    (new_role, int(new_enabled), time.time(), user_id),
                )
            return self.get(user_id, db)

    def rate_limit(self, scope, limit=20):
        window = int(time.time()) // 60
        scope = hashlib.sha256(scope.encode()).hexdigest()
        with self.connection(write=True) as db:
            db.execute("DELETE FROM account_rate_limits WHERE window<>?", (window,))
            row = db.execute("SELECT count FROM account_rate_limits WHERE scope=?", (scope,)).fetchone()
            if row and row[0] >= limit:
                raise LoginRateLimit("Too many authentication attempts")
            db.execute(
                """INSERT INTO account_rate_limits VALUES(?,?,1)
                   ON CONFLICT(scope) DO UPDATE SET count=count+1""", (scope, window),
            )

    def encrypt_secret(self, secret):
        if isinstance(secret, bytes):
            secret = secret.decode("ascii")
        return self.cipher.encrypt(secret.encode("ascii")).decode("ascii")

    def decrypt_secret(self, secret):
        return self.cipher.decrypt(secret.encode("ascii")).decode("ascii")

    def verify(self, username, password, code=None, count_attempt=True):
        if count_attempt:
            self.rate_limit("account:" + username.strip().lower())
        user = self.get_by_username(username)
        encoded = user["password_hash"] if user else self.dummy_hash
        if user and user["totp_enabled"] and code is None:
            password, code = password[:-6], password[-6:]
        if not self._password_checks.acquire(blocking=False):
            raise LoginRateLimit("Authentication is busy; try again shortly")
        try:
            try:
                valid = self.hasher.verify(encoded, password)
            except (VerificationError, InvalidHashError, TypeError):
                valid = False
        finally:
            self._password_checks.release()
        now = time.time()
        if not valid or not user or not user["enabled"] or (
            user["temporary_password_expires_at"] is not None
            and user["temporary_password_expires_at"] <= now
        ):
            raise ValueError("Incorrect login credentials")
        with self.connection(write=True) as db:
            current = self.get(user["id"], db)
            if not current["enabled"] or current["token_version"] != user["token_version"]:
                raise ValueError("Incorrect login credentials")
            if current["totp_enabled"]:
                if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
                    raise ValueError("Incorrect login credentials")
                totp = TOTP(self.decrypt_secret(current["totp_secret"]))
                step = int(now) // totp.interval
                if not totp.verify(code, for_time=now) or (
                    current["last_totp_step"] is not None and current["last_totp_step"] >= step
                ):
                    raise ValueError("Incorrect login credentials")
                db.execute("UPDATE users SET last_totp_step=? WHERE id=?", (step, user["id"]))
            db.execute("UPDATE users SET last_login_at=? WHERE id=?", (now, user["id"]))
            return self.get(user["id"], db)

    def change_password(self, user_id, password, expected_version):
        self.validate_password(password)
        current = self.get(user_id)
        if not current or current["token_version"] != expected_version:
            raise ValueError("Account credentials changed; sign in again")
        try:
            unchanged = self.hasher.verify(current["password_hash"], password)
        except VerificationError:
            unchanged = False
        if unchanged:
            raise ValueError("Choose a password different from the current password")
        password_hash = self.hasher.hash(password)
        with self.connection(write=True) as db:
            changed = db.execute(
                """UPDATE users SET password_hash=?,must_change_password=0,
                   temporary_password_expires_at=NULL,token_version=token_version+1,
                   auth_changed_at=? WHERE id=? AND enabled=1 AND token_version=?""",
                (password_hash, time.time(), user_id, expected_version),
            )
            if changed.rowcount != 1:
                raise ValueError("Account credentials changed; sign in again")
            return self.get(user_id, db)

    def reset_password(self, user_id, recover=False):
        password = secrets.token_urlsafe(24)
        password_hash = self.hasher.hash(password)
        with self.connection(write=True) as db:
            if not self.get(user_id, db):
                raise KeyError(user_id)
            db.execute(
                """UPDATE users SET password_hash=?,must_change_password=1,
                   temporary_password_expires_at=?,token_version=token_version+1,
                   auth_changed_at=? WHERE id=?""",
                (password_hash, time.time() + 86400, time.time(), user_id),
            )
            if recover:
                db.execute(
                    """UPDATE users SET totp_secret=NULL,totp_pending_secret=NULL,
                       totp_pending_expires_at=NULL,last_totp_step=NULL,
                       passkey_version=passkey_version+1 WHERE id=?""", (user_id,),
                )
            return self.get(user_id, db), password

    def start_totp(self, user_id, expected_version):
        secret = random_base32()
        with self.connection(write=True) as db:
            user = self.get(user_id, db)
            if not user or not user["enabled"] or user["token_version"] != expected_version:
                raise ValueError("Account credentials changed; sign in again")
            db.execute(
                "UPDATE users SET totp_pending_secret=?,totp_pending_expires_at=? WHERE id=?",
                (self.encrypt_secret(secret), time.time() + 600, user_id),
            )
        return secret

    def confirm_totp(self, user_id, code, expected_version):
        with self.connection(write=True) as db:
            user = self.get(user_id, db)
            if (not user or not user["enabled"] or user["token_version"] != expected_version
                    or not user["totp_pending_secret"] or user["totp_pending_expires_at"] <= time.time()):
                raise ValueError("TOTP setup expired; start again")
            totp = TOTP(self.decrypt_secret(user["totp_pending_secret"]))
            if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code) or not totp.verify(code):
                raise ValueError("Invalid TOTP code")
            db.execute(
                """UPDATE users SET totp_secret=totp_pending_secret,totp_pending_secret=NULL,
                   totp_pending_expires_at=NULL,last_totp_step=?,token_version=token_version+1,
                   auth_changed_at=? WHERE id=?""",
                (int(time.time()) // totp.interval, time.time(), user_id),
            )
            return self.get(user_id, db)

    def disable_totp(self, user_id, expected_version):
        with self.connection(write=True) as db:
            user = self.get(user_id, db)
            if not user or not user["enabled"] or user["token_version"] != expected_version:
                raise ValueError("Account credentials changed; sign in again")
            if user["totp_required"]:
                raise ValueError("TOTP is required for this account")
            db.execute(
                """UPDATE users SET totp_secret=NULL,last_totp_step=NULL,
                   totp_pending_secret=NULL,totp_pending_expires_at=NULL,
                   token_version=token_version+1,auth_changed_at=? WHERE id=?""",
                (time.time(), user_id),
            )
            return self.get(user_id, db)
