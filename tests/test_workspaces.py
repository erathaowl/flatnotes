"""Workspace identity, ownership and internal-sharing security tests."""

import io
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

from fastapi import UploadFile

from flatnotes.notes.models import NoteCreate
from flatnotes.workspaces import RevisionConflict, WorkspaceManager


class FixtureUsers:
    """Small account fixture; authentication itself is covered by account tests."""

    def __init__(self, directory):
        self.path = Path(directory) / ".flatnotes-users.db"
        with self.connection(write=True) as db:
            db.execute("CREATE TABLE users(id TEXT PRIMARY KEY,username TEXT,role TEXT,enabled INTEGER)")

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def add(self, username, role="user"):
        user = {"id": uuid4().hex, "username": username, "role": role, "enabled": 1}
        with self.connection(write=True) as db:
            db.execute("INSERT INTO users VALUES (?,?,?,?)", tuple(user.values()))
        return user

    def get(self, user_id):
        with self.connection() as db:
            row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
            return dict(row) if row else None

    def enable(self, user_id, enabled):
        with self.connection(write=True) as db:
            db.execute("UPDATE users SET enabled=? WHERE id=?", (int(enabled), user_id))


class WorkspaceFixture:
    def __init__(self):
        self.directory = tempfile.TemporaryDirectory()
        self.users = FixtureUsers(self.directory.name)
        self.owner = self.users.add("owner")
        self.reader = self.users.add("reader")
        self.editor = self.users.add("editor")
        self.outsider = self.users.add("administrator", "admin")
        self.manager = WorkspaceManager(self.directory.name, self.users)
        self.note = self.manager.create_note(self.owner, NoteCreate(title="Same title", content="Initial content"))
        self.manager.set_shares(self.owner, self.note["id"], [
            {"userId": self.reader["id"], "permission": "read"},
            {"userId": self.editor["id"], "permission": "edit"},
        ])

    def close(self):
        self.directory.cleanup()


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = WorkspaceFixture()
        self.store = self.fixture.manager
        self.owner = self.fixture.owner
        self.reader = self.fixture.reader
        self.editor = self.fixture.editor
        self.note = self.fixture.note

    def tearDown(self):
        self.fixture.close()

    def test_same_titles_and_searches_stay_in_owner_workspaces(self):
        other = self.store.create_note(self.reader, NoteCreate(title="Same title", content="Reader secret #private"))
        self.assertNotEqual(other["id"], self.note["id"])
        self.assertEqual(self.store.get(self.owner["id"]).notes.get("Same title").content, "Initial content")
        self.assertEqual(len(self.store.get(self.owner["id"]).notes.search("secret")), 0)
        self.assertEqual(len(self.store.get(self.reader["id"]).notes.search("secret")), 1)
        self.assertEqual(len(self.store.shared_with(self.reader)), 1)

    def test_admin_has_no_implicit_note_access(self):
        with self.assertRaises(FileNotFoundError):
            self.store.access(self.fixture.outsider, self.note["id"])

    def test_read_permission_and_grant_management_are_server_enforced(self):
        with self.assertRaises(PermissionError):
            self.store.update_note(self.note["id"], "Changed", self.note["revision"], actor=self.reader)
        with self.assertRaises(PermissionError):
            self.store.set_shares(self.editor, self.note["id"], [])
        with self.assertRaises(PermissionError):
            self.store.update_note(self.note["id"], "Changed", self.note["revision"], "Renamed", self.editor)

    def test_revocation_preserves_other_recipients(self):
        self.store.set_shares(self.owner, self.note["id"], [{"userId": self.editor["id"], "permission": "edit"}])
        with self.assertRaises(FileNotFoundError):
            self.store.access(self.reader, self.note["id"])
        self.assertEqual(self.store.access(self.editor, self.note["id"])["permission"], "edit")

    def test_disabled_owner_and_recipient_suspend_existing_grants(self):
        self.fixture.users.enable(self.reader["id"], False)
        with self.assertRaises(FileNotFoundError):
            self.store.access(self.reader, self.note["id"])
        self.fixture.users.enable(self.reader["id"], True)
        self.fixture.users.enable(self.owner["id"], False)
        with self.assertRaises(FileNotFoundError):
            self.store.access(self.reader, self.note["id"])
        self.fixture.users.enable(self.owner["id"], True)
        self.assertEqual(self.store.access(self.reader, self.note["id"])["permission"], "read")

    def test_app_rename_preserves_identity_and_external_rename_revokes_it(self):
        renamed = self.store.update_note(self.note["id"], None, self.note["revision"], "Renamed", self.owner)
        self.assertEqual(renamed["id"], self.note["id"])
        self.assertEqual(self.store.describe(renamed["id"], self.reader)["title"], "Renamed")
        directory = Path(self.store.get(self.owner["id"]).notes.storage_path)
        (directory / "Renamed.md").rename(directory / "External.md")
        self.store.reconcile(self.owner["id"])
        self.assertIsNone(self.store.lookup(renamed["id"]))
        imported = self.store.by_key(self.owner["id"], "plain", "External")
        self.assertNotEqual(imported["id"], renamed["id"])
        with self.assertRaises(FileNotFoundError):
            self.store.access(self.reader, imported["id"])

    def test_deleted_and_recreated_title_does_not_inherit_grants(self):
        self.store.remove(self.note["id"], delete_file=True)
        fresh = self.store.create_note(self.owner, NoteCreate(title="Same title", content="Private replacement"))
        self.assertNotEqual(fresh["id"], self.note["id"])
        with self.assertRaises(FileNotFoundError):
            self.store.access(self.reader, fresh["id"])

    def test_api_recreation_after_external_delete_does_not_reuse_grants(self):
        self.store.get(self.owner["id"]).notes.delete("Same title")
        fresh = self.store.create_note(self.owner, NoteCreate(title="Same title", content="Replacement"))
        self.assertNotEqual(fresh["id"], self.note["id"])
        self.assertIsNone(self.store.lookup(self.note["id"]))
        with self.assertRaises(FileNotFoundError):
            self.store.access(self.reader, fresh["id"])

    def test_failed_write_after_rename_restores_file_and_catalog(self):
        notes = self.store.get(self.owner["id"]).notes
        with patch.object(notes, "_write_file", side_effect=OSError("Simulated full disk")):
            with self.assertRaises(OSError):
                self.store.update_note(self.note["id"], "New content", self.note["revision"], "Renamed", self.owner)
        self.assertEqual(self.store.lookup(self.note["id"])["storage_key"], "Same title")
        self.assertEqual(notes.get("Same title").content, "Initial content")
        self.assertFalse((Path(notes.storage_path) / "Renamed.md").exists())

    def test_protection_change_preserves_catalog_identity_and_downgrades_editors(self):
        workspace = self.store.get(self.owner["id"])
        crypto_id = uuid4().hex
        with self.fixture.users.connection(write=True) as db:
            workspace.encrypted.save(crypto_id, b"protected ciphertext", "*")
            workspace.notes.delete("Same title")
            self.store.replace_kind(self.note["id"], "encrypted", crypto_id, db)
        shared = self.store.describe(self.note["id"], self.editor)
        self.assertEqual(shared["id"], self.note["id"])
        self.assertEqual(shared["kind"], "encrypted")
        self.assertEqual(shared["permission"], "read")
        self.assertEqual(shared["title"], "Encrypted note")

    def test_revision_check_serializes_concurrent_writers(self):
        def save(content):
            try:
                return self.store.update_note(self.note["id"], content, self.note["revision"], actor=self.editor)
            except RevisionConflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, ["First write", "Second write"]))
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertIn(self.store.describe(self.note["id"], self.reader)["content"], ("First write", "Second write"))
        with self.assertRaises(RevisionConflict):
            self.store.update_note(self.note["id"], "Owner overwrite", self.note["revision"], actor=self.owner)
        with self.assertRaises(RevisionConflict):
            self.store.update_note(self.note["id"], "Public overwrite", self.note["revision"])

    def test_editor_cannot_authorize_guessed_private_attachments(self):
        attachments = self.store.get(self.owner["id"]).attachments
        Path(attachments.path("private.png")).write_bytes(b"private attachment")
        updated = self.store.update_note(
            self.note["id"], "![secret](attachments/private.png)", self.note["revision"], actor=self.editor,
        )
        # Reads, catalog registration and imports must not expand the authorized set.
        self.store.register(self.owner["id"], "plain", "Same title")
        self.store.reconcile(self.owner["id"])
        with self.assertRaises(FileNotFoundError):
            self.store.attachment(self.reader, self.note["id"], "private.png", self.reader["id"])
        self.store.update_note(self.note["id"], updated["content"], updated["revision"], actor=self.owner)
        response = self.store.attachment(self.reader, self.note["id"], "private.png", self.reader["id"])
        self.assertEqual(Path(response.path).read_bytes(), b"private attachment")

    def test_owner_rename_does_not_authorize_editor_injected_attachments(self):
        attachments = self.store.get(self.owner["id"]).attachments
        Path(attachments.path("private.png")).write_bytes(b"private attachment")
        injected = self.store.update_note(
            self.note["id"], "![secret](attachments/private.png)", self.note["revision"], actor=self.editor,
        )
        self.store.update_note(self.note["id"], None, injected["revision"], "Renamed", self.owner)
        self.store.register(self.owner["id"], "plain", "Renamed")
        self.store.reconcile(self.owner["id"])
        with self.assertRaises(FileNotFoundError):
            self.store.attachment(self.reader, self.note["id"], "private.png", self.reader["id"])

    def test_grant_audit_records_ids_and_permissions_after_success(self):
        with patch("flatnotes.workspaces.logger.info") as log:
            self.store.set_shares(self.owner, self.note["id"], [{"userId": self.reader["id"], "permission": "read"}])
        log.assert_called_once_with(
            "Internal sharing updated actor=%s note=%s recipients=%s",
            self.owner["id"], self.note["id"], [(self.reader["id"], "read")],
        )
        with patch("flatnotes.workspaces.logger.info") as log:
            with self.assertRaises(ValueError):
                self.store.set_shares(self.owner, self.note["id"], [{"userId": "missing"}])
        log.assert_not_called()

    def test_shared_upload_is_authorized_and_viewer_bound(self):
        upload = UploadFile(filename="shared.png", file=io.BytesIO(b"shared image"))
        saved = self.store.upload_attachment(self.editor, self.note["id"], upload)
        self.assertEqual(saved.url, "attachments/shared.png")
        response = self.store.attachment(self.reader, self.note["id"], saved.filename, self.reader["id"])
        self.assertEqual(Path(response.path).read_bytes(), b"shared image")
        with self.assertRaises(PermissionError):
            self.store.attachment(self.reader, self.note["id"], saved.filename, self.editor["id"])
        with self.assertRaises(PermissionError):
            self.store.upload_attachment(self.reader, self.note["id"], UploadFile(filename="x.png", file=io.BytesIO(b"x")))

    def test_encrypted_shares_preserve_ciphertext_and_hide_title(self):
        crypto_id = uuid4().hex
        encrypted = self.store.get(self.owner["id"]).encrypted
        encrypted.save(crypto_id, b"opaque encrypted bytes", "*")
        note = self.store.register(self.owner["id"], "encrypted", crypto_id)
        self.store.set_shares(self.owner, note["id"], [{"userId": self.reader["id"], "permission": "read"}])
        metadata = self.store.describe(note["id"], self.reader)
        self.assertEqual(metadata["title"], "Encrypted note")
        self.assertNotIn("content", metadata)
        self.assertEqual(encrypted.read(crypto_id), b"opaque encrypted bytes")
        with self.assertRaises(ValueError):
            self.store.set_shares(self.owner, note["id"], [{"userId": self.editor["id"], "permission": "edit"}])

    def test_invalid_recipient_batch_does_not_change_existing_grants(self):
        before = self.store.list_shares(self.owner, self.note["id"])
        with self.assertRaises(ValueError):
            self.store.set_shares(self.owner, self.note["id"], [{"userId": "missing", "permission": "read"}])
        self.assertEqual(self.store.list_shares(self.owner, self.note["id"]), before)

    def test_path_traversal_and_symlinks_are_rejected(self):
        with self.assertRaises(ValueError):
            self.store.get(self.owner["id"]).notes.get("../other")
        attachments = self.store.get(self.owner["id"]).attachments
        outside = Path(self.fixture.directory.name) / "outside.txt"
        outside.write_text("secret")
        (Path(attachments.storage_path) / "link.txt").symlink_to(outside)
        with self.assertRaises(ValueError):
            attachments.get("link.txt")
        path = Path(self.store.get(self.owner["id"]).notes.storage_path) / "Symlink.md"
        path.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.store.register(self.owner["id"], "plain", "Symlink")


if __name__ == "__main__":
    unittest.main()
