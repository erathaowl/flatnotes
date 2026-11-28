"""Private workspaces, stable note identities and explicit sharing grants."""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from uuid import UUID, uuid4

from flatnotes.attachments.file_system import FileSystemAttachments
from flatnotes.encrypted_storage import EncryptedNoteStore, NOTE_ID
from flatnotes.logger import logger
from flatnotes.notes.file_system import FileSystemNotes
from flatnotes.notes.models import NoteCreate, NoteUpdate
from flatnotes.publications import content_revision, referenced_attachments


class RevisionConflict(ValueError):
    """The caller edited a revision which is no longer current."""


@dataclass
class Workspace:
    owner_id: str
    notes: FileSystemNotes
    attachments: FileSystemAttachments
    encrypted: EncryptedNoteStore


class WorkspaceManager:
    def __init__(self, root, users):
        self.root = Path(root)
        self.users = users
        self._workspaces = {}
        self._lock = RLock()
        directory = self.root / "users"
        if directory.is_symlink():
            raise ValueError("The users directory cannot be a symbolic link")
        directory.mkdir(exist_ok=True)
        with users.connection(write=True) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS notes (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL REFERENCES users(id),
                    kind TEXT NOT NULL CHECK(kind IN ('plain','encrypted')),
                    storage_key TEXT NOT NULL,
                    UNIQUE(owner_id, kind, storage_key)
                );
                CREATE TABLE IF NOT EXISTS note_shares (
                    note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    recipient_id TEXT NOT NULL REFERENCES users(id),
                    permission TEXT NOT NULL CHECK(permission IN ('read','edit')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(note_id, recipient_id)
                );
                CREATE INDEX IF NOT EXISTS note_shares_recipient ON note_shares(recipient_id);
                CREATE TABLE IF NOT EXISTS note_attachments (
                    note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    filename TEXT NOT NULL,
                    PRIMARY KEY(note_id, filename)
                );
            """)

    def get(self, owner_id):
        try:
            UUID(owner_id)
        except (ValueError, TypeError, AttributeError) as error:
            raise FileNotFoundError("Account not found") from error
        if self.users.get(owner_id) is None:
            raise FileNotFoundError("Account not found")
        with self._lock:
            if owner_id not in self._workspaces:
                directory = self.root / "users" / owner_id
                if directory.is_symlink():
                    raise ValueError("The workspace cannot be a symbolic link")
                directory.mkdir(exist_ok=True)
                for name in ("attachments", ".flatnotes"):
                    if (directory / name).is_symlink():
                        raise ValueError("Workspace directories cannot be symbolic links")
                self._workspaces[owner_id] = Workspace(
                    owner_id, FileSystemNotes(directory),
                    FileSystemAttachments(directory), EncryptedNoteStore(directory),
                )
            return self._workspaces[owner_id]

    def _path(self, note):
        workspace = self.get(note["owner_id"])
        if note["kind"] == "plain":
            path = Path(workspace.notes._path_from_title(note["storage_key"]))
        else:
            path = workspace.encrypted.path(note["storage_key"])
        if path.is_symlink():
            raise ValueError("Symbolic links cannot be used as notes")
        return path

    def lookup(self, note_id, db=None):
        if db is None:
            with self.users.connection() as connection:
                return self.lookup(note_id, connection)
        row = db.execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()
        return dict(row) if row else None

    def by_key(self, owner_id, kind, key, db=None):
        if db is None:
            with self.users.connection() as connection:
                return self.by_key(owner_id, kind, key, connection)
        row = db.execute(
            "SELECT * FROM notes WHERE owner_id=? AND kind=? AND storage_key=?",
            (owner_id, kind, key),
        ).fetchone()
        return dict(row) if row else None

    def register(self, owner_id, kind, key, db=None):
        if kind not in ("plain", "encrypted"):
            raise ValueError("Invalid note kind")
        if db is None:
            with self.users.connection(write=True) as connection:
                return self.register(owner_id, kind, key, connection)
        current = self.by_key(owner_id, kind, key, db)
        if current:
            return current
        note = {"id": uuid4().hex, "owner_id": owner_id, "kind": kind, "storage_key": key}
        path = self._path(note)
        if not path.is_file():
            raise FileNotFoundError("Note not found")
        db.execute(
            "INSERT INTO notes (id,owner_id,kind,storage_key) VALUES (?,?,?,?)",
            (note["id"], owner_id, kind, key),
        )
        if kind == "plain":
            self.sync_attachments(note["id"], path.read_text(encoding="utf-8"), db)
        return note

    def reconcile(self, owner_id):
        """Index imports; missing files revoke their old identity and grants."""
        workspace = self.get(owner_id)
        directory = Path(workspace.notes.storage_path)
        with self.users.connection(write=True) as db:
            for row in db.execute("SELECT * FROM notes WHERE owner_id=?", (owner_id,)).fetchall():
                try:
                    exists = self._path(row).is_file()
                except ValueError:
                    exists = False
                if not exists:
                    db.execute("DELETE FROM notes WHERE id=?", (row["id"],))
            for path in directory.glob("*.md"):
                if path.is_file() and not path.is_symlink():
                    self.register(owner_id, "plain", path.name[:-3], db)
            for path in directory.glob("*.md.enc"):
                key = path.name[:-7]
                if path.is_file() and not path.is_symlink() and NOTE_ID.fullmatch(key):
                    self.register(owner_id, "encrypted", key, db)

    def access(self, user, note_id, write=False, db=None):
        if db is None:
            with self.users.connection() as connection:
                return self.access(user, note_id, write, connection)
        if not user:
            raise FileNotFoundError("Note not found")
        viewer = db.execute("SELECT enabled FROM users WHERE id=?", (user["id"],)).fetchone()
        note = self.lookup(note_id, db)
        if not viewer or not viewer["enabled"] or not note:
            raise FileNotFoundError("Note not found")
        owner = db.execute("SELECT enabled FROM users WHERE id=?", (note["owner_id"],)).fetchone()
        if not owner or not owner["enabled"]:
            raise FileNotFoundError("Note not found")
        if note["owner_id"] == user["id"]:
            permission = "owner"
        else:
            grant = db.execute(
                "SELECT permission FROM note_shares WHERE note_id=? AND recipient_id=?",
                (note_id, user["id"]),
            ).fetchone()
            if not grant:
                raise FileNotFoundError("Note not found")
            permission = grant["permission"]
        if not self._path(note).is_file():
            raise FileNotFoundError("Note not found")
        if write and (permission == "read" or (note["kind"] == "encrypted" and permission != "owner")):
            raise PermissionError("This note is read-only")
        return {**note, "permission": permission}

    def describe(self, note_id, user=None, include_content=True):
        note = self.access(user, note_id) if user else self.lookup(note_id)
        if note is None:
            raise FileNotFoundError("Note not found")
        path = self._path(note)
        owner = self.users.get(note["owner_id"])
        with path.open("rb") as stream:
            data = stream.read()
            modified = os.fstat(stream.fileno()).st_mtime
        result = {
            "id": note["id"], "kind": note["kind"],
            "title": note["storage_key"] if note["kind"] == "plain" else "Encrypted note",
            "ownerId": note["owner_id"], "ownerUsername": owner["username"],
            "permission": note.get("permission", "owner"),
            "lastModified": modified,
            "revision": hashlib.sha256(data).hexdigest(),
        }
        if note["kind"] == "plain" and include_content:
            result["content"] = data.decode("utf-8")
        return result

    def create_note(self, user, data: NoteCreate):
        with self.users.connection(write=True) as db:
            current = db.execute("SELECT enabled FROM users WHERE id=?", (user["id"],)).fetchone()
            if not current or not current["enabled"]:
                raise PermissionError("Account unavailable")
            workspace = self.get(user["id"])
            previous = self.by_key(user["id"], "plain", data.title, db)
            if previous and not self._path(previous).exists():
                self.remove(previous["id"], db=db)
            workspace.notes.create(data)
            note = self.register(user["id"], "plain", data.title, db)
        return self.describe(note["id"], user)

    def update_note(self, note_id, new_content, expected_revision, new_title=None, actor=None):
        """Serialize revision checks and file writes across all application writers."""
        with self.users.connection(write=True) as db:
            note = self.access(actor, note_id, write=True, db=db) if actor else self.lookup(note_id, db)
            if not note or note["kind"] != "plain":
                raise FileNotFoundError("Note not found")
            owner = db.execute("SELECT enabled FROM users WHERE id=?", (note["owner_id"],)).fetchone()
            if not owner or not owner["enabled"]:
                raise FileNotFoundError("Note not found")
            is_owner = actor is not None and actor["id"] == note["owner_id"]
            if new_title is not None and not is_owner:
                raise PermissionError("Only the owner can rename a note")
            workspace = self.get(note["owner_id"])
            current = workspace.notes.get(note["storage_key"])
            if not expected_revision or content_revision(current.content or "") != expected_revision:
                raise RevisionConflict("The note changed. Reload it before saving your draft.")
            updated = workspace.notes.update(
                note["storage_key"], NoteUpdate(new_content=new_content, new_title=new_title),
            )
            if new_title is not None:
                db.execute("UPDATE notes SET storage_key=? WHERE id=?", (updated.title, note_id))
            if is_owner and new_content is not None:
                self.sync_attachments(note_id, updated.content or "", db)
        return self.describe(note_id, actor)

    def rename(self, note_id, new_key, db=None):
        """Update a catalog entry after a caller has moved its underlying file."""
        if db is None:
            with self.users.connection(write=True) as connection:
                return self.rename(note_id, new_key, connection)
        note = self.lookup(note_id, db)
        if not note:
            raise FileNotFoundError("Note not found")
        self._path({**note, "storage_key": new_key})
        db.execute("UPDATE notes SET storage_key=? WHERE id=?", (new_key, note_id))

    def remove(self, note_id, delete_file=False, db=None):
        if db is None:
            with self.users.connection(write=True) as connection:
                return self.remove(note_id, delete_file, connection)
        note = self.lookup(note_id, db)
        if note and delete_file:
            self._path(note).unlink(missing_ok=True)
        db.execute("DELETE FROM notes WHERE id=?", (note_id,))

    def replace_kind(self, note_id, kind, key, db=None):
        """Preserve sharing identity when the owner changes note protection."""
        if kind not in ("plain", "encrypted"):
            raise ValueError("Invalid note kind")
        if db is None:
            with self.users.connection(write=True) as connection:
                return self.replace_kind(note_id, kind, key, connection)
        note = self.lookup(note_id, db)
        if not note:
            raise FileNotFoundError("Note not found")
        if not self._path({**note, "kind": kind, "storage_key": key}).is_file():
            raise FileNotFoundError("Note not found")
        db.execute("UPDATE notes SET kind=?, storage_key=? WHERE id=?", (kind, key, note_id))
        db.execute("DELETE FROM note_attachments WHERE note_id=?", (note_id,))
        if kind == "encrypted":
            db.execute("UPDATE note_shares SET permission='read' WHERE note_id=?", (note_id,))

    def list_shares(self, user, note_id, db=None):
        if db is None:
            with self.users.connection() as connection:
                return self.list_shares(user, note_id, connection)
        note = self.access(user, note_id, db=db)
        if note["owner_id"] != user["id"]:
            raise PermissionError("Only the owner can manage sharing")
        return [
            {"userId": row["recipient_id"], "username": row["username"],
             "permission": row["permission"], "enabled": bool(row["enabled"])}
            for row in db.execute(
                """SELECT s.recipient_id,s.permission,u.username,u.enabled
                   FROM note_shares s JOIN users u ON u.id=s.recipient_id
                   WHERE s.note_id=? ORDER BY u.username""", (note_id,),
            )
        ]

    def set_shares(self, user, note_id, recipients):
        if len(recipients) > 1000:
            raise ValueError("Too many recipients")
        with self.users.connection(write=True) as db:
            existing = self.list_shares(user, note_id, db)
            retained = {item["userId"] for item in existing}
            note = self.lookup(note_id, db)
            selected = {}
            for recipient in recipients:
                recipient_id = recipient.get("userId", recipient.get("user_id"))
                permission = recipient.get("permission", "read")
                if recipient_id == user["id"] or recipient_id in selected:
                    raise ValueError("Invalid or duplicate recipient")
                row = db.execute("SELECT enabled FROM users WHERE id=?", (recipient_id,)).fetchone()
                if not row or (not row["enabled"] and recipient_id not in retained):
                    raise ValueError("Recipient account is unavailable")
                if permission not in ("read", "edit") or (note["kind"] == "encrypted" and permission != "read"):
                    raise ValueError("Invalid sharing permission")
                selected[recipient_id] = permission
            db.execute("DELETE FROM note_shares WHERE note_id=?", (note_id,))
            db.executemany(
                "INSERT INTO note_shares (note_id,recipient_id,permission) VALUES (?,?,?)",
                [(note_id, key, value) for key, value in selected.items()],
            )
            result = self.list_shares(user, note_id, db)
        logger.info(
            "Internal sharing updated actor=%s note=%s recipients=%s",
            user["id"], note_id, sorted(selected.items()),
        )
        return result

    def shared_with(self, user):
        result = []
        with self.users.connection() as db:
            ids = [row[0] for row in db.execute(
                """SELECT s.note_id FROM note_shares s
                   JOIN notes n ON n.id=s.note_id JOIN users u ON u.id=n.owner_id
                   WHERE s.recipient_id=? AND u.enabled=1""", (user["id"],),
            )]
        for note_id in ids:
            try:
                result.append(self.describe(note_id, user, include_content=False))
            except (FileNotFoundError, ValueError):
                continue
        return sorted(result, key=lambda item: item["lastModified"], reverse=True)

    def sync_attachments(self, note_id, content, db=None):
        """Only owner-controlled saves may authorize existing workspace files."""
        if db is None:
            with self.users.connection(write=True) as connection:
                return self.sync_attachments(note_id, content, connection)
        note = self.lookup(note_id, db)
        if not note:
            raise FileNotFoundError("Note not found")
        attachments = self.get(note["owner_id"]).attachments
        names = []
        for filename in referenced_attachments(content):
            try:
                if Path(attachments.path(filename)).is_file():
                    names.append((note_id, filename))
            except ValueError:
                continue
        db.execute("DELETE FROM note_attachments WHERE note_id=?", (note_id,))
        db.executemany("INSERT INTO note_attachments (note_id,filename) VALUES (?,?)", names)

    def attachment(self, user, note_id, filename, viewer):
        if viewer != user["id"]:
            raise PermissionError("The active account changed. Reload this page.")
        with self.users.connection() as db:
            note = self.access(user, note_id, db=db)
            if note["kind"] != "plain":
                raise FileNotFoundError("Attachment not found")
            allowed = db.execute(
                "SELECT 1 FROM note_attachments WHERE note_id=? AND filename=?", (note_id, filename),
            ).fetchone()
            if note["permission"] != "owner" and not allowed:
                raise FileNotFoundError("Attachment not found")
            return self.get(note["owner_id"]).attachments.get(filename)

    def upload_attachment(self, user, note_id, file):
        with self.users.connection(write=True) as db:
            note = self.access(user, note_id, write=True, db=db)
            if note["kind"] != "plain":
                raise PermissionError("Encrypted attachments are stored inside the encrypted note")
            saved = self.get(note["owner_id"]).attachments.create(file)
            db.execute("INSERT OR IGNORE INTO note_attachments VALUES (?,?)", (note_id, saved.filename))
            return saved
