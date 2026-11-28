"""Migration preserves bytes and identities and resumes after interrupted moves."""

import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flatnotes.encrypted_storage import EncryptedPublicationStore
from flatnotes.expiration import ExpirationStore
from flatnotes.migration import migrate_workspace
from flatnotes.publications import PublicationStore
from flatnotes.users import UserStore
from flatnotes.workspaces import WorkspaceManager


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.users = UserStore(self.root, "migration-test-secret")
        self.owner = self.users.bootstrap("owner", "existing-password")

    def test_preserves_files_public_links_and_backup(self):
        (self.root / "Original.md").write_bytes(b"Original\n![image](attachments/image.png)\n")
        (self.root / "attachments").mkdir()
        (self.root / "attachments/image.png").write_bytes(b"image bytes")
        encrypted_id = "ab" * 16
        (self.root / (encrypted_id + ".md.enc")).write_bytes(b"unchanged ciphertext")
        publications = PublicationStore(self.root)
        publications.set("Original", "custom", "read", "original-link", "![image](attachments/image.png)")
        EncryptedPublicationStore(publications).save(encrypted_id, "custom", "read", "encrypted-link")
        ExpirationStore(publications)
        with publications.connection(write=True) as db:
            db.execute("INSERT INTO legacy_pending_deletions(note_type,note_id) VALUES('plain','Original')")
        before = {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*")
                  if p.is_file() and p.suffix in (".md", ".png", ".enc")}
        result = migrate_workspace(self.root, self.owner["id"])
        self.assertTrue(result["complete"])
        workspace = self.root / "users" / self.owner["id"]
        backup = self.root / ".flatnotes-backups/before-multiuser"
        for name, content in before.items():
            self.assertEqual((workspace / name).read_bytes(), content)
            self.assertEqual((backup / name).read_bytes(), content)
        with sqlite3.connect(backup / ".flatnotes-publications.db") as db:
            self.assertEqual(db.execute("SELECT owner_id FROM publications").fetchone()[0], "")
        scoped = PublicationStore(self.root, self.owner["id"])
        self.assertEqual(scoped.get_by_slug("original-link")["owner_id"], self.owner["id"])
        self.assertEqual(EncryptedPublicationStore(scoped).get(slug="encrypted-link")["note_id"], encrypted_id)
        with scoped.connection() as db:
            self.assertEqual(db.execute("SELECT owner_id FROM legacy_pending_deletions").fetchone()[0], self.owner["id"])
        manager = WorkspaceManager(self.root, self.users)
        manager.reconcile(self.owner["id"])
        note_id = manager.by_key(self.owner["id"], "plain", "Original")["id"]
        self.assertEqual(migrate_workspace(self.root, self.owner["id"]), result)
        manager.reconcile(self.owner["id"])
        self.assertEqual(manager.by_key(self.owner["id"], "plain", "Original")["id"], note_id)

    def test_resumes_after_interrupted_attachment_backup(self):
        (self.root / "Original.md").write_bytes(b"original note")
        attachments = self.root / "attachments"
        attachments.mkdir()
        (attachments / "image.png").write_bytes(b"complete image bytes")
        backup = self.root / ".flatnotes-backups/before-multiuser"

        def interrupted_copy(source, destination):
            Path(destination).mkdir()
            (Path(destination) / "image.png").write_bytes(b"partial")
            raise OSError("Interrupted backup copy")

        with patch("flatnotes.migration.shutil.copytree", side_effect=interrupted_copy):
            with self.assertRaisesRegex(OSError, "Interrupted backup"):
                migrate_workspace(self.root, self.owner["id"])
        self.assertEqual((self.root / "Original.md").read_bytes(), b"original note")
        self.assertEqual((attachments / "image.png").read_bytes(), b"complete image bytes")
        self.assertFalse((self.root / ".flatnotes-migration.json").exists())
        self.assertFalse((backup / "attachments").exists())
        self.assertEqual((backup / "attachments.pending/image.png").read_bytes(), b"partial")

        self.assertTrue(migrate_workspace(self.root, self.owner["id"])["complete"])
        self.assertFalse((backup / "attachments.pending").exists())
        self.assertEqual((backup / "attachments/image.png").read_bytes(), b"complete image bytes")
        workspace = self.root / "users" / self.owner["id"]
        self.assertEqual((workspace / "Original.md").read_bytes(), b"original note")
        self.assertEqual((workspace / "attachments/image.png").read_bytes(), b"complete image bytes")

    def test_resumes_after_one_file_has_moved(self):
        for name in ("First.md", "Second.md"):
            (self.root / name).write_text(name, encoding="utf-8")
        replace = os.replace

        def interrupt(source, destination):
            if Path(source) == self.root / "Second.md":
                raise OSError("Simulated interruption")
            replace(source, destination)

        with patch("flatnotes.migration.os.replace", side_effect=interrupt):
            with self.assertRaisesRegex(OSError, "interruption"):
                migrate_workspace(self.root, self.owner["id"])
        self.assertFalse((self.root / "First.md").exists())
        self.assertTrue((self.root / "Second.md").exists())
        state = json.loads((self.root / ".flatnotes-migration.json").read_text())
        self.assertFalse(state["complete"])
        self.assertTrue(migrate_workspace(self.root, self.owner["id"])["complete"])
        for name in ("First.md", "Second.md"):
            self.assertEqual((self.root / "users" / self.owner["id"] / name).read_text(), name)

    def test_destination_collision_does_not_overwrite(self):
        (self.root / "Existing.md").write_text("source", encoding="utf-8")
        workspace = self.root / "users" / self.owner["id"]
        workspace.mkdir(parents=True)
        (workspace / "Existing.md").write_text("destination", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            migrate_workspace(self.root, self.owner["id"])
        self.assertEqual((self.root / "Existing.md").read_text(), "source")
        self.assertEqual((workspace / "Existing.md").read_text(), "destination")

    def test_rejects_symbolic_link_sources(self):
        (self.root / "Target.txt").write_text("outside note", encoding="utf-8")
        (self.root / "Linked.md").symlink_to(self.root / "Target.txt")
        with self.assertRaises(ValueError):
            migrate_workspace(self.root, self.owner["id"])
        self.assertTrue((self.root / "Linked.md").is_symlink())
