"""Expired shares must never delete a replacement or a concurrent editor's file."""

import io
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from pathlib import Path
from threading import Event
from unittest.mock import patch

from fastapi import UploadFile

from flatnotes.expiration import ExpirationStore
from flatnotes.notes.models import NoteCreate
from flatnotes.publications import PublicationStore
from test_workspaces import WorkspaceFixture


class MultiuserExpirationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = WorkspaceFixture()
        self.workspaces = self.fixture.manager
        self.publications = PublicationStore(self.fixture.directory.name, self.fixture.owner["id"])
        self.expiration = ExpirationStore(self.publications)

    def tearDown(self):
        self.fixture.close()

    def publish_expired(self, catalog_id=None, bound=True):
        note = self.fixture.note
        publication = self.publications.set(
            note["title"], "random", "read", None, note["content"], "1h", True,
            catalog_id=(catalog_id or note["id"]) if bound else None,
        )
        with self.publications.connection(write=True) as db:
            db.execute("UPDATE publications SET expires_at=? WHERE id=?", (int(time.time()) - 1, publication["id"]))
        return publication

    def test_cleanup_does_not_delete_an_unbound_note(self):
        publication = self.publish_expired(bound=False)
        self.expiration.cleanup(workspaces=self.workspaces)
        self.assertEqual(self.workspaces.describe(self.fixture.note["id"])["content"], "Initial content")
        self.assertIsNone(self.publications.get_by_slug(publication["slug"]))

    def test_cleanup_does_not_delete_a_replacement_with_the_same_title(self):
        publication = self.publish_expired()
        self.workspaces.remove(self.fixture.note["id"], delete_file=True)
        replacement = self.workspaces.create_note(
            self.fixture.owner, NoteCreate(title="Same title", content="Replacement must survive"),
        )
        self.expiration.cleanup(workspaces=self.workspaces)
        self.assertEqual(self.workspaces.describe(replacement["id"])["content"], "Replacement must survive")
        self.assertIsNone(self.publications.get_by_slug(publication["slug"]))

    def test_catalog_owner_mismatch_never_selects_a_different_workspace(self):
        other = self.workspaces.create_note(self.fixture.reader, NoteCreate(title="Same title", content="Other owner"))
        publication = self.publish_expired(catalog_id=other["id"])
        self.expiration.cleanup(workspaces=self.workspaces)
        self.assertEqual(self.workspaces.describe(other["id"])["content"], "Other owner")
        self.assertEqual(self.workspaces.describe(self.fixture.note["id"])["content"], "Initial content")
        self.assertIsNone(self.publications.get_by_slug(publication["slug"]))

    def test_catalog_storage_key_mismatch_never_deletes_either_note(self):
        other = self.workspaces.create_note(self.fixture.owner, NoteCreate(title="Other title", content="Other note"))
        publication = self.publish_expired(catalog_id=other["id"])
        self.expiration.cleanup(workspaces=self.workspaces)
        self.assertIsNotNone(self.workspaces.lookup(self.fixture.note["id"]))
        self.assertEqual(self.workspaces.describe(other["id"])["content"], "Other note")
        self.assertIsNone(self.publications.get_by_slug(publication["slug"]))

    def test_cleanup_deletes_only_the_original_owner_note_and_attachments(self):
        owner = self.fixture.owner
        reader = self.fixture.reader
        other = self.workspaces.create_note(reader, NoteCreate(title="Same title", content="![x](attachments/same.png)"))
        for user, note in ((owner, self.fixture.note), (reader, other)):
            self.workspaces.upload_attachment(user, note["id"], UploadFile(filename="same.png", file=io.BytesIO(user["id"].encode())))
            self.workspaces.update_note(note["id"], "![x](attachments/same.png)", note["revision"], actor=user)
        publication = self.publish_expired()
        self.expiration.cleanup(workspaces=self.workspaces)
        self.assertIsNone(self.workspaces.lookup(self.fixture.note["id"]))
        self.assertEqual(self.workspaces.shared_with(self.fixture.editor), [])
        self.assertTrue(Path(self.workspaces.get(reader["id"]).attachments.path("same.png")).is_file())
        self.assertFalse(Path(self.workspaces.get(owner["id"]).attachments.path("same.png")).exists())
        self.assertEqual(self.workspaces.describe(other["id"])["content"], "![x](attachments/same.png)")
        self.assertIsNone(self.publications.get_by_slug(publication["slug"]))

    def test_stale_pending_delete_is_retired_without_touching_replacement(self):
        original = self.fixture.note
        with self.publications.connection(write=True) as db:
            db.execute(
                """INSERT INTO legacy_pending_deletions(owner_id,note_type,note_id,delete_after,catalog_id)
                   VALUES (?,'plain',?,0,?)""", (self.fixture.owner["id"], original["title"], original["id"]),
            )
        self.workspaces.remove(original["id"], delete_file=True)
        replacement = self.workspaces.create_note(self.fixture.owner, NoteCreate(title=original["title"], content="Keep"))
        self.expiration.cleanup(workspaces=self.workspaces)
        self.assertEqual(self.workspaces.describe(replacement["id"])["content"], "Keep")
        with self.publications.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM legacy_pending_deletions").fetchone()[0], 0)

    def test_editor_cannot_make_cleanup_delete_an_unshared_attachment(self):
        storage = self.workspaces.get(self.fixture.owner["id"]).attachments
        secret = Path(storage.path("private-upload.txt"))
        secret.write_bytes(b"Private file not approved for this note")
        self.workspaces.update_note(
            self.fixture.note["id"], "[injected](attachments/private-upload.txt)",
            self.fixture.note["revision"], actor=self.fixture.editor,
        )
        self.publish_expired()
        self.expiration.cleanup(workspaces=self.workspaces)
        self.assertTrue(secret.exists())
        self.assertIsNone(self.workspaces.lookup(self.fixture.note["id"]))

    def test_concurrent_editor_cannot_recreate_a_note_during_cleanup(self):
        self.publish_expired()
        deleting = Event()
        release = Event()
        editor_started = Event()
        delete_original = self.expiration._delete_expired_note

        def paused_delete(*args):
            deleting.set()
            if not release.wait(3):
                raise AssertionError("Cleanup test synchronization timed out")
            return delete_original(*args)

        def edit():
            editor_started.set()
            try:
                self.workspaces.update_note(
                    self.fixture.note["id"], "Late edit", self.fixture.note["revision"], actor=self.fixture.editor,
                )
            except FileNotFoundError:
                return "deleted"
            return "saved"

        with patch.object(self.expiration, "_delete_expired_note", side_effect=paused_delete):
            with ThreadPoolExecutor(max_workers=2) as pool:
                cleanup = pool.submit(self.expiration.cleanup, workspaces=self.workspaces)
                self.assertTrue(deleting.wait(2))
                editor = pool.submit(edit)
                try:
                    self.assertTrue(editor_started.wait(1))
                    with self.assertRaises(TimeoutError):
                        editor.result(timeout=0.05)
                finally:
                    release.set()
                cleanup.result(timeout=3)
                self.assertEqual(editor.result(timeout=3), "deleted")
        self.assertIsNone(self.workspaces.lookup(self.fixture.note["id"]))
        path = Path(self.workspaces.get(self.fixture.owner["id"]).notes.storage_path) / "Same title.md"
        self.assertFalse(path.exists())

    def test_cleanup_retries_after_file_delete_before_catalog_commit(self):
        publication = self.publish_expired()
        with patch.object(self.workspaces, "remove", side_effect=OSError("Simulated interrupted cleanup")):
            self.expiration.cleanup(workspaces=self.workspaces)
        self.assertIsNotNone(self.publications.get_by_slug(publication["slug"]))
        with self.assertRaises(FileNotFoundError):
            self.workspaces.describe(self.fixture.note["id"], self.fixture.reader)
        self.expiration.cleanup(workspaces=self.workspaces)
        self.assertIsNone(self.workspaces.lookup(self.fixture.note["id"]))
        self.assertIsNone(self.publications.get_by_slug(publication["slug"]))
