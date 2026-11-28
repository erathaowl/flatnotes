"""HTTP authorization and payload tests for internal note sharing."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

import flatnotes
from test_workspaces import WorkspaceFixture


class InternalSharingApiTests(TestCase):
    def setUp(self):
        self.fixture = WorkspaceFixture()

        def current_user(request: Request):
            user = self.fixture.users.get(request.headers.get("X-Test-Viewer", ""))
            if not user or not user["enabled"]:
                raise HTTPException(401, "Authentication required")
            return user

        context = SimpleNamespace(workspaces=self.fixture.manager, get_current_user=current_user)
        source = Path(flatnotes.__file__).parent / "api_shared.py"
        spec = importlib.util.spec_from_file_location("shared_api_fixture", source)
        module = importlib.util.module_from_spec(spec)
        with patch.object(flatnotes, "context", context, create=True):
            spec.loader.exec_module(module)
        app = FastAPI()
        app.include_router(module.router)
        self.client = TestClient(app)
        self.note_id = self.fixture.note["id"]

    def tearDown(self):
        self.client.close()
        self.fixture.close()

    @staticmethod
    def headers(user):
        return {"X-Test-Viewer": user["id"]}

    def test_authentication_and_ownership_are_required(self):
        self.assertEqual(self.client.get("/api/shared-notes").status_code, 401)
        url = "/api/shared-notes/" + self.note_id
        self.assertEqual(self.client.get(url, headers=self.headers(self.fixture.reader)).status_code, 200)
        self.assertEqual(self.client.get(url, headers=self.headers(self.fixture.outsider)).status_code, 404)
        response = self.client.put(
            "/api/note-shares/" + self.note_id,
            json={"recipients": []}, headers=self.headers(self.fixture.editor),
        )
        self.assertEqual(response.status_code, 403)

    def test_multiple_recipients_and_selective_revocation(self):
        listing = self.client.get("/api/shared-notes", headers=self.headers(self.fixture.reader))
        self.assertEqual(listing.status_code, 200)
        item = listing.json()[0]
        self.assertEqual(item["id"], self.note_id)
        self.assertEqual(item["ownerId"], self.fixture.owner["id"])
        self.assertEqual(item["permission"], "read")
        self.assertNotIn("content", item)
        response = self.client.put(
            "/api/note-shares/" + self.note_id,
            json={"recipients": [{"userId": self.fixture.editor["id"], "permission": "edit"}]},
            headers=self.headers(self.fixture.owner),
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(self.client.get("/api/shared-notes", headers=self.headers(self.fixture.reader)).json(), [])
        self.assertEqual(len(self.client.get("/api/shared-notes", headers=self.headers(self.fixture.editor)).json()), 1)
        self.assertFalse((Path(self.fixture.directory.name) / ".flatnotes-publications.db").exists())

    def test_edit_permission_and_stale_revision(self):
        url = "/api/shared-notes/" + self.note_id
        data = {"newContent": "Edited", "revision": self.fixture.note["revision"]}
        self.assertEqual(self.client.patch(url, json=data, headers=self.headers(self.fixture.reader)).status_code, 403)
        saved = self.client.patch(url, json=data, headers=self.headers(self.fixture.editor))
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["content"], "Edited")
        self.assertEqual(self.client.patch(url, json=data, headers=self.headers(self.fixture.editor)).status_code, 409)

    def test_shared_upload_and_attachment_account_binding(self):
        uploaded = self.client.post(
            f"/api/shared-notes/{self.note_id}/attachments",
            files={"file": ("image.png", b"uploaded image", "image/png")},
            headers=self.headers(self.fixture.editor),
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        url = f"/api/note-files/{self.note_id}/image.png"
        read = self.client.get(url, params={"viewer": self.fixture.reader["id"]}, headers=self.headers(self.fixture.reader))
        self.assertEqual(read.status_code, 200, read.text)
        self.assertEqual(read.content, b"uploaded image")
        stale = self.client.get(url, params={"viewer": self.fixture.editor["id"]}, headers=self.headers(self.fixture.reader))
        self.assertEqual(stale.status_code, 403)
        unauthorized = self.client.get(url, params={"viewer": self.fixture.outsider["id"]}, headers=self.headers(self.fixture.outsider))
        self.assertEqual(unauthorized.status_code, 404)

    def test_encrypted_share_uses_catalog_and_crypto_ids(self):
        crypto_id = "12ab" * 8
        workspace = self.fixture.manager.get(self.fixture.owner["id"])
        workspace.encrypted.save(crypto_id, b"opaque ciphertext", "*")
        note = self.fixture.manager.register(self.fixture.owner["id"], "encrypted", crypto_id)
        self.fixture.manager.set_shares(self.fixture.owner, note["id"], [{"userId": self.fixture.reader["id"]}])
        base = "/api/shared-notes/" + note["id"]
        metadata = self.client.get(base, headers=self.headers(self.fixture.reader))
        self.assertEqual(metadata.status_code, 200)
        self.assertEqual(metadata.json()["kind"], "encrypted")
        self.assertNotIn("content", metadata.json())
        cipher = self.client.get(base + "/encrypted", headers=self.headers(self.fixture.reader))
        self.assertEqual(cipher.status_code, 200, cipher.text)
        self.assertEqual(cipher.content, b"opaque ciphertext")
        self.assertEqual(cipher.headers["X-Note-Id"], crypto_id)
        self.assertEqual(cipher.headers["X-Catalog-Id"], note["id"])
        self.assertEqual(self.client.get(base + "/encrypted", headers=self.headers(self.fixture.outsider)).status_code, 404)

    def test_ciphertext_endpoint_rejects_an_ordinary_note(self):
        response = self.client.get(
            f"/api/shared-notes/{self.note_id}/encrypted", headers=self.headers(self.fixture.reader),
        )
        self.assertEqual(response.status_code, 404)
