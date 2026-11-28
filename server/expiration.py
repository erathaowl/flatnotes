"""Public-link expiration, one-view claims, cleanup, and 6.3 migration."""

import hashlib
import hmac
import logging
from pathlib import Path
import re
import secrets
import time

from flatnotes.expiration_migration import migrate_legacy

DURATION_PATTERN = re.compile(r"^([1-9][0-9]{0,5})([hd])$")
VERIFIER_PATTERN = re.compile(r"^[a-f0-9]{64}$")
MAX_SECONDS = 3650 * 86400
VIEW_SESSION_SECONDS = 180
logger = logging.getLogger(__name__)

TABLES = {"plain": ("publications", "note_title"), "encrypted": ("encrypted_publications", "note_id")}
COLUMNS = {
    "expiration_policy": "TEXT NOT NULL DEFAULT 'none'",
    "expires_at": "INTEGER",
    "consumed_at": "INTEGER",
    "auto_delete_note": "INTEGER NOT NULL DEFAULT 0",
    "view_verifier": "TEXT",
}


class ExpirationError(Exception):
    """The public link is expired or its single view was consumed."""


def parse_policy(policy):
    if policy in ("none", "once"):
        return policy, None
    match = DURATION_PATTERN.fullmatch(policy or "")
    if not match:
        raise ValueError("Use none, once, or a positive number followed by h or d")
    seconds = int(match.group(1)) * (3600 if match.group(2) == "h" else 86400)
    if seconds > MAX_SECONDS:
        raise ValueError("Expiration duration exceeds 3650 days")
    return "time", seconds


def ensure_columns(db):
    """Upgrade publication tables without dropping user data."""
    for table, _ in TABLES.values():
        existing = {item["name"] for item in db.execute(f"PRAGMA table_info({table})")}
        for name, definition in COLUMNS.items():
            if name not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def is_expired(publication):
    return bool(
        publication and (
            publication.get("consumed_at") is not None
            or (
                publication.get("expires_at") is not None
                and publication["expires_at"] <= int(time.time())
            )
        )
    )


def ensure_active(publication):
    if is_expired(publication):
        raise ExpirationError("Public link expired or already viewed")


def public_info(row):
    if row is None:
        return None
    data = dict(row)
    data["expiration"] = data.get("expiration_policy", "none")
    data["auto_delete_note"] = bool(data.get("auto_delete_note", False))
    data["expired"] = is_expired(data)
    return data


def configure(db, kind, note_id, policy="none", auto_delete=False, verifier=None, previous=None, owner_id=""):
    """Save link expiry in the same transaction as publication settings."""
    mode, seconds = parse_policy(policy)
    table, column = TABLES[kind]
    access = db.execute(
        f"SELECT permission FROM {table} WHERE {column}=? AND owner_id=?", (note_id, owner_id),
    ).fetchone()
    if not access:
        raise ValueError("Publication not found")
    if mode == "once" and access["permission"] != "read":
        raise ValueError("Single-view links must be read-only")
    if mode == "none" and auto_delete:
        raise ValueError("Auto-delete requires a configured expiration")
    if mode == "once" and kind == "encrypted":
        if verifier is None and previous and previous.get("expiration_policy") == "once":
            verifier = previous.get("view_verifier")
        if not verifier or not VERIFIER_PATTERN.fullmatch(verifier):
            raise ValueError("An encrypted single-view link needs an unlock verifier")
    else:
        verifier = None
    same = previous and previous.get("expiration_policy", "none") == policy
    # Changing only the access permission does not extend the deadline.
    deadline = previous["expires_at"] if same else int(time.time()) + seconds if seconds else None
    consumed = previous["consumed_at"] if same else None
    table, column = TABLES[kind]
    db.execute(
        f"""UPDATE {table} SET expiration_policy=?, expires_at=?,
            consumed_at=?, auto_delete_note=?, view_verifier=?
            WHERE {column}=? AND owner_id=?""",
        (policy, deadline, consumed, int(bool(auto_delete)), verifier, note_id, owner_id),
    )


class ExpirationStore:
    def __init__(self, publication_store):
        self.store = publication_store
        with self.store.connection(write=True) as db:
            ensure_columns(db)
            db.execute(
                """CREATE TABLE IF NOT EXISTS publication_view_sessions (
                    token_hash TEXT PRIMARY KEY,
                    slug TEXT NOT NULL,
                    expires_at INTEGER NOT NULL
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS legacy_pending_deletions (
                    owner_id TEXT NOT NULL DEFAULT '',
                    note_type TEXT NOT NULL,
                    note_id TEXT NOT NULL,
                    delete_after INTEGER NOT NULL DEFAULT 0,
                    catalog_id TEXT,
                    PRIMARY KEY(owner_id, note_type, note_id)
                )"""
            )
            columns = {row["name"] for row in db.execute("PRAGMA table_info(legacy_pending_deletions)")}
            if "owner_id" not in columns:
                db.execute("ALTER TABLE legacy_pending_deletions RENAME TO legacy_pending_deletions_old")
                db.execute("""CREATE TABLE legacy_pending_deletions (
                    owner_id TEXT NOT NULL DEFAULT '', note_type TEXT NOT NULL,
                    note_id TEXT NOT NULL, delete_after INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(owner_id, note_type, note_id))""")
                db.execute("""INSERT INTO legacy_pending_deletions (note_type,note_id,delete_after)
                    SELECT note_type,note_id,delete_after FROM legacy_pending_deletions_old""")
                db.execute("DROP TABLE legacy_pending_deletions_old")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(legacy_pending_deletions)")}
            if "catalog_id" not in columns:
                db.execute("ALTER TABLE legacy_pending_deletions ADD COLUMN catalog_id TEXT")
            migrate_legacy(db, TABLES)

    def consume(self, publication, proof=None, db=None, allow_session=False):
        if db is None:
            with self.store.connection(write=True) as connection:
                return self.consume(publication, proof, connection, allow_session)
        ensure_active(publication)
        if publication.get("expiration_policy") != "once":
            return None
        if publication.get("view_verifier"):
            if not isinstance(proof, str) or not VERIFIER_PATTERN.fullmatch(proof):
                raise PermissionError("Unlock proof required")
            try:
                digest = hashlib.sha256(bytes.fromhex(proof)).hexdigest()
            except ValueError as error:
                raise PermissionError("Invalid unlock proof") from error
            if not hmac.compare_digest(digest, publication["view_verifier"]):
                raise PermissionError("Invalid unlock proof")
        elif proof is not None:
            raise PermissionError("Unexpected unlock proof")
        table, column = TABLES["encrypted" if "note_id" in publication else "plain"]
        identifier = publication["note_id"] if "note_id" in publication else publication["note_title"]
        changed = db.execute(
            f"""UPDATE {table} SET consumed_at=?
               WHERE {column}=? AND owner_id=? AND consumed_at IS NULL
               AND (expires_at IS NULL OR expires_at>?)""",
            (int(time.time()), identifier, publication.get("owner_id", ""), int(time.time())),
        )
        if changed.rowcount != 1:
            raise ExpirationError("Public link already viewed")
        token = secrets.token_urlsafe(32) if allow_session else None
        if token:
            db.execute(
                "INSERT INTO publication_view_sessions (token_hash, slug, expires_at) VALUES (?, ?, ?)",
                (hashlib.sha256(token.encode()).hexdigest(), publication["slug"],
                 int(time.time()) + VIEW_SESSION_SECONDS),
            )
        return token

    def view_session_valid(self, slug, token):
        if not token or len(token) > 200:
            return False
        with self.store.connection() as db:
            return db.execute(
                """SELECT 1 FROM publication_view_sessions
                   WHERE token_hash=? AND slug=? AND expires_at>?""",
                (hashlib.sha256(token.encode()).hexdigest(), slug, int(time.time())),
            ).fetchone() is not None

    @staticmethod
    def delete_orphaned_attachments(ordinary, names):
        if not names:
            return
        from flatnotes.publications import referenced_attachments

        directory = Path(ordinary.storage_path)
        remaining = set()
        try:
            for path in directory.glob("*.md"):
                remaining.update(referenced_attachments(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeError):
            return
        for name in names - remaining:
            path = directory / "attachments" / name
            if path.parent == directory / "attachments":
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _delete_expired_note(self, kind, note_id, ordinary, encrypted, allowed_attachments=None):
        """Delete the original note and any unreferenced plain attachments."""
        if kind == "plain":
            from flatnotes.publications import referenced_attachments

            try:
                names = referenced_attachments(ordinary.get(note_id).content or "")
                if allowed_attachments is not None:
                    names &= allowed_attachments
                ordinary.delete(note_id)
            except FileNotFoundError:
                names = set()
            self.delete_orphaned_attachments(ordinary, names)
            return True
        try:
            encrypted.delete(note_id)
        except FileNotFoundError:
            pass
        return False

    def _delete_owned_note(self, kind, note_id, owner_id, catalog_id, workspaces):
        """Delete only the original catalog identity, serialized with every editor."""
        with workspaces.users.connection(write=True) as catalog_db:
            item = workspaces.lookup(catalog_id, catalog_db) if catalog_id else None
            if not item or (
                item["owner_id"] != owner_id
                or item["kind"] != kind
                or item["storage_key"] != note_id
            ):
                return None
            workspace = workspaces.get(owner_id)
            allowed = {row[0] for row in catalog_db.execute(
                "SELECT filename FROM note_attachments WHERE note_id=?", (catalog_id,),
            )}
            reindex = self._delete_expired_note(kind, note_id, workspace.notes, workspace.encrypted, allowed)
            workspaces.remove(item["id"], db=catalog_db)
            return workspace.notes if reindex else None

    def cleanup(self, ordinary=None, encrypted=None, workspaces=None):
        """Revoke expired shares; remove the note only with explicit opt-in."""
        reindex = False
        changed_workspaces = {}
        now = int(time.time())
        with self.store.connection(write=True) as db:
            db.execute("DELETE FROM publication_view_sessions WHERE expires_at<=?", (now,))
            for kind, (table, column) in TABLES.items():
                rows = db.execute(
                    f"""SELECT * FROM {table} WHERE consumed_at IS NOT NULL
                       OR (expires_at IS NOT NULL AND expires_at<=?)""", (now,),
                ).fetchall()
                for record in rows:
                    pub = dict(record)
                    slug = pub["slug"]
                    if db.execute(
                        "SELECT 1 FROM publication_view_sessions WHERE slug=?", (slug,),
                    ).fetchone():
                        continue
                    note_id = pub[column]
                    owner_id = pub["owner_id"]
                    if pub["auto_delete_note"]:
                        try:
                            if workspaces:
                                changed = self._delete_owned_note(
                                    kind, note_id, owner_id, pub.get("catalog_id"), workspaces,
                                )
                                if changed:
                                    changed_workspaces[owner_id] = changed
                            else:
                                reindex = self._delete_expired_note(
                                    kind, note_id, ordinary, encrypted
                                ) or reindex
                        except (OSError, ValueError):
                            logger.exception("Expiration cleanup will retry %s %s", kind, note_id)
                            continue
                    db.execute(f"DELETE FROM {table} WHERE {column}=? AND owner_id=?", (note_id, owner_id))
            for legacy in db.execute(
                "SELECT * FROM legacy_pending_deletions WHERE delete_after<=?", (now,),
            ).fetchall():
                kind, note_id = legacy["note_type"], legacy["note_id"]
                owner_id = legacy["owner_id"]
                try:
                    if workspaces:
                        changed = self._delete_owned_note(
                            kind, note_id, owner_id, legacy["catalog_id"], workspaces,
                        )
                        if changed:
                            changed_workspaces[owner_id] = changed
                    else:
                        reindex = self._delete_expired_note(
                            kind, note_id, ordinary, encrypted
                        ) or reindex
                    db.execute(
                        "DELETE FROM legacy_pending_deletions WHERE note_type=? AND note_id=? AND owner_id=?",
                        (kind, note_id, owner_id),
                    )
                except (OSError, ValueError):
                    logger.exception("Legacy expiration cleanup will retry %s %s", kind, note_id)
        if workspaces:
            for storage in changed_workspaces.values():
                storage._sync_index_with_retry()
        elif reindex:
            ordinary._sync_index_with_retry()
