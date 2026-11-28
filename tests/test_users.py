"""Account provisioning, isolation, recovery and setup security tests."""

import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from unittest.mock import patch

from fastapi import HTTPException
from jose import jwt
from pyotp import TOTP
from starlette.requests import Request

from flatnotes.auth.local import LocalAuth
from flatnotes.auth.local import local as auth_module
from flatnotes.auth.models import Login
from flatnotes.global_config import AuthType
from flatnotes.users import LoginRateLimit, UserStore


class UserTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.environment = {
            "FLATNOTES_PATH": self.directory.name,
            "FLATNOTES_USERNAME": "owner",
            "FLATNOTES_PASSWORD": "original-password",
            "FLATNOTES_SECRET_KEY": "account-test-key",
        }
        with patch.dict(os.environ, self.environment, clear=True), patch.object(
            auth_module.global_config, "auth_type", AuthType.PASSWORD
        ):
            self.auth = LocalAuth()
        self.users = self.auth.users
        self.owner = self.users.get(self.auth.bootstrap_user_id)

    @staticmethod
    def request(method="GET", headers=None):
        return Request({"type": "http", "method": method, "path": "/api/me",
                        "scheme": "https", "server": ("notes.example.com", 443),
                        "headers": [(key.lower().encode(), value.encode()) for key, value in (headers or {}).items()]})

    def new_user(self, username="alice", role="user"):
        user, temporary = self.users.create(username, role)
        user = self.users.change_password(user["id"], "new-user-password", user["token_version"])
        return user

    def test_bootstrap_is_idempotent_and_environment_does_not_reset_password(self):
        with patch.dict(os.environ, {**self.environment, "FLATNOTES_PASSWORD": "replacement-password"}, clear=True):
            auth = LocalAuth()
        self.assertEqual(auth.bootstrap_user_id, self.owner["id"])
        auth.verify_login(Login(username="owner", password="original-password"))
        with self.assertRaises(ValueError):
            auth.verify_login(Login(username="owner", password="replacement-password"))
        self.assertTrue(self.owner["password_hash"].startswith("$argon2id$"))
        self.assertNotIn("original-password", self.users.path.read_bytes().decode(errors="ignore"))

    def test_account_names_are_unique_case_insensitively(self):
        self.users.create("Alice")
        with self.assertRaises(ValueError):
            self.users.create("ALICE")
        for username in ("../alice", "alice/bob", "", "a" * 65):
            with self.subTest(username=username), self.assertRaises(ValueError):
                self.users.create(username)

    def test_new_account_is_restricted_until_password_change(self):
        user, password = self.users.create("alice")
        token = self.auth.login(Login(username="alice", password=password)).access_token
        self.assertEqual(self.auth.authenticate_setup(self.request(), token)["id"], user["id"])
        with self.assertRaises(HTTPException) as error:
            self.auth.authenticate(self.request(), token)
        self.assertEqual(error.exception.status_code, 403)
        with self.assertRaises(ValueError):
            self.users.change_password(user["id"], password, user["token_version"])
        changed = self.users.change_password(user["id"], "changed-user-password", user["token_version"])
        with self.assertRaises(ValueError):
            self.auth._validate_token(token)
        token = self.auth.issue_token(changed).access_token
        self.assertEqual(self.auth.authenticate(self.request(), token)["id"], user["id"])

    def test_temporary_password_and_its_session_expire(self):
        user, password = self.users.create("alice")
        token = self.auth.login(Login(username="alice", password=password)).access_token
        with self.users.connection(write=True) as db:
            db.execute("UPDATE users SET temporary_password_expires_at=1 WHERE id=?", (user["id"],))
        with self.assertRaises(ValueError):
            self.auth.verify_login(Login(username="alice", password=password))
        with self.assertRaises(ValueError):
            self.auth._validate_token(token)

    def test_disabling_resetting_and_role_changes_revoke_sessions(self):
        user = self.new_user()
        token = self.auth.issue_token(user).access_token
        self.users.update(user["id"], enabled=False)
        with self.assertRaises(ValueError):
            self.auth._validate_token(token)
        user = self.users.update(user["id"], enabled=True)
        with self.assertRaises(ValueError):
            self.auth._validate_token(token)
        token = self.auth.issue_token(user).access_token
        user = self.users.update(user["id"], role="admin")
        with self.assertRaises(ValueError):
            self.auth._validate_token(token)
        token = self.auth.issue_token(user).access_token
        self.users.reset_password(user["id"])
        with self.assertRaises(ValueError):
            self.auth._validate_token(token)

    def test_last_admin_is_protected_under_concurrent_updates(self):
        other = self.new_user("other-admin", "admin")
        def disable(user_id):
            try:
                self.users.update(user_id, enabled=False)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(disable, [self.owner["id"], other["id"]]))
        self.assertEqual(results.count(True), 1)
        admins = [u for u in self.users.list_users() if u["enabled"] and u["role"] == "admin"]
        self.assertEqual(len(admins), 1)
        with self.assertRaises(ValueError):
            self.users.update(admins[0]["id"], role="user")

    def test_totp_secret_encrypted_and_replay_survives_restart(self):
        user = self.new_user()
        secret = self.users.start_totp(user["id"], user["token_version"])
        user = self.users.confirm_totp(user["id"], TOTP(secret).now(), user["token_version"])
        self.assertNotIn(secret, self.users.path.read_bytes().decode(errors="ignore"))
        reopened = UserStore(self.directory.name, "account-test-key")
        with self.assertRaises(ValueError):
            reopened.verify("alice", "new-user-password", TOTP(secret).now())
        later = time.time() + 31
        with patch("flatnotes.users.time.time", return_value=later):
            verified = reopened.verify("alice", "new-user-password", TOTP(secret).at(later))
        self.assertEqual(verified["id"], user["id"])
        public = self.users.public(user)
        self.assertTrue(public["totpEnabled"])
        self.assertNotIn("totp_secret", public)
        self.assertNotIn("password_hash", public)

    def test_totp_rotation_preserves_old_factor_until_confirmation(self):
        user = self.new_user()
        original = self.users.start_totp(user["id"], user["token_version"])
        user = self.users.confirm_totp(user["id"], TOTP(original).now(), user["token_version"])
        replacement = self.users.start_totp(user["id"], user["token_version"])
        current = self.users.get(user["id"])
        self.assertEqual(self.users.decrypt_secret(current["totp_secret"]), original)
        with self.users.connection(write=True) as db:
            db.execute("UPDATE users SET totp_pending_expires_at=1 WHERE id=?", (user["id"],))
        with self.assertRaises(ValueError):
            self.users.confirm_totp(user["id"], TOTP(replacement).now(), user["token_version"])
        self.assertEqual(self.users.decrypt_secret(self.users.get(user["id"])["totp_secret"]), original)
        replacement = self.users.start_totp(user["id"], user["token_version"])
        updated = self.users.confirm_totp(user["id"], TOTP(replacement).now(), user["token_version"])
        self.assertEqual(self.users.decrypt_secret(updated["totp_secret"]), replacement)
        self.assertGreater(updated["token_version"], user["token_version"])
        later = time.time() + 31
        while TOTP(original).at(later) == TOTP(replacement).at(later):
            later += 30
        with patch("flatnotes.users.time.time", return_value=later):
            with self.assertRaises(ValueError):
                self.users.verify("alice", "new-user-password", TOTP(original).at(later))
            self.assertEqual(self.users.verify("alice", "new-user-password", TOTP(replacement).at(later))["id"], user["id"])

    def test_reset_preserves_mfa_and_recovery_revokes_it(self):
        user = self.new_user()
        secret = self.users.start_totp(user["id"], user["token_version"])
        user = self.users.confirm_totp(user["id"], TOTP(secret).now(), user["token_version"])
        reset, _ = self.users.reset_password(user["id"])
        self.assertTrue(reset["totp_enabled"])
        self.assertEqual(reset["passkey_version"], user["passkey_version"])
        recovered, _ = self.users.reset_password(user["id"], recover=True)
        self.assertFalse(recovered["totp_enabled"])
        self.assertEqual(recovered["passkey_version"], user["passkey_version"] + 1)

    def test_required_totp_is_enforced_by_backend(self):
        user = self.new_user()
        self.users.require_totp = True
        token = self.auth.issue_token(user).access_token
        with self.assertRaises(HTTPException) as error:
            self.auth.authenticate(self.request(), token)
        self.assertEqual(error.exception.status_code, 403)
        secret = self.users.start_totp(user["id"], user["token_version"])
        updated = self.users.confirm_totp(user["id"], TOTP(secret).now(), user["token_version"])
        token = self.auth.issue_token(updated).access_token
        self.assertEqual(self.auth.authenticate(self.request(), token)["id"], user["id"])
        with self.assertRaises(ValueError):
            self.users.disable_totp(user["id"], updated["token_version"])

    def test_cookie_mutation_requires_same_origin_bearer_does_not(self):
        token = self.auth.issue_token(self.owner).access_token
        for headers in ({"cookie": "token=" + token}, {"cookie": "token=" + token, "origin": "https://evil.example.com"}):
            with self.assertRaises(HTTPException) as error:
                self.auth.authenticate_setup(self.request("POST", headers), None)
            self.assertEqual(error.exception.status_code, 403)
        headers = {"cookie": "token=" + token, "origin": "https://notes.example.com"}
        self.assertEqual(self.auth.authenticate_setup(self.request("POST", headers), None)["id"], self.owner["id"])
        self.assertEqual(self.auth.authenticate_setup(self.request("POST"), token)["id"], self.owner["id"])

    def test_login_throttle_persists_across_instances(self):
        self.users.rate_limit("test", limit=2)
        self.users.rate_limit("test", limit=2)
        another = UserStore(self.directory.name, "account-test-key")
        with self.assertRaises(LoginRateLimit):
            another.rate_limit("test", limit=2)

    def test_password_hash_work_is_bounded_under_concurrent_logins(self):
        started, release = Event(), Event()
        lock = Lock()
        checks = 0

        def verify_hash(*args):
            nonlocal checks
            with lock:
                checks += 1
                if checks == 2:
                    started.set()
            release.wait(5)
            return True

        with patch.object(self.users, "hasher") as hasher, ThreadPoolExecutor(max_workers=2) as pool:
            hasher.verify.side_effect = verify_hash
            futures = [pool.submit(self.users.verify, "owner", "original-password") for _ in range(2)]
            try:
                self.assertTrue(started.wait(5))
                with self.assertRaises(LoginRateLimit):
                    self.users.verify("owner", "original-password")
            finally:
                release.set()
            self.assertEqual([future.result()["id"] for future in futures], [self.owner["id"]] * 2)
            self.assertEqual(checks, 2)

    def test_current_identity_token_still_requires_an_expiry(self):
        token = jwt.encode({"sub": self.owner["id"], "ver": self.owner["token_version"]},
                           self.auth.secret_key, algorithm="HS256")
        from jose import JWTError
        with self.assertRaises(JWTError):
            self.auth._validate_token(token)

    def test_legacy_subject_cannot_authenticate(self):
        token = jwt.encode({"sub": "owner", "exp": time.time() + 600}, self.auth.secret_key, algorithm="HS256")
        with self.assertRaises(ValueError):
            self.auth._validate_token(token)


class AccountApiTests(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        UserTests.setUp(self)
        with patch.dict(os.environ, self.environment, clear=True):
            from flatnotes import api_accounts
        self.account_auth = patch.object(api_accounts, "auth", self.auth)
        self.account_auth.start()
        self.addCleanup(self.account_auth.stop)
        app = FastAPI()
        app.include_router(api_accounts.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.admin_headers = {"Authorization": "Bearer " + self.auth.issue_token(self.owner).access_token}

    def test_admin_provisions_and_user_completes_setup(self):
        response = self.client.post("/api/admin/users", json={"username": "alice"}, headers=self.admin_headers)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        data = response.json()
        self.assertNotIn("password_hash", data["user"])
        token = self.auth.login(Login(username="alice", password=data["temporaryPassword"])).access_token
        headers = {"Authorization": "Bearer " + token}
        self.assertTrue(self.client.get("/api/me", headers=headers).json()["setupRequired"])
        self.assertEqual(self.client.get("/api/share-recipients", headers=headers).status_code, 403)
        changed = self.client.post("/api/me/password", headers=headers, json={
            "currentPassword": data["temporaryPassword"], "newPassword": "alice-new-password"})
        self.assertEqual(changed.status_code, 200, changed.text)
        headers = {"Authorization": "Bearer " + changed.json()["access_token"]}
        self.assertFalse(self.client.get("/api/me", headers=headers).json()["setupRequired"])
        self.assertEqual(self.client.get("/api/admin/users", headers=headers).status_code, 403)
        self.assertEqual(self.client.post("/api/admin/users", headers=headers, json={"username": "intruder"}).status_code, 403)
        directory = self.client.get("/api/share-recipients", headers=headers).json()
        self.assertEqual(set(directory[0]), {"id", "username"})

    def test_anonymous_provisioning_and_cross_origin_mutation_are_rejected(self):
        self.assertEqual(self.client.post("/api/admin/users", json={"username": "intruder"}).status_code, 401)
        self.client.cookies.set("token", self.auth.issue_token(self.owner).access_token)
        response = self.client.post("/api/admin/users", json={"username": "intruder"},
                                    headers={"Origin": "https://evil.example"})
        self.assertEqual(response.status_code, 403)
        response = self.client.post("/api/admin/users", json={"username": "legitimate"},
                                    headers={"Origin": "http://testserver"})
        self.assertEqual(response.status_code, 201, response.text)

    def test_totp_setup_and_confirmation_replace_session(self):
        response = self.client.post("/api/me/totp/setup", json={"password": "original-password"}, headers=self.admin_headers)
        self.assertEqual(response.status_code, 200, response.text)
        secret = response.json()["secret"]
        response = self.client.post("/api/me/totp/confirm", json={"code": TOTP(secret).now()}, headers=self.admin_headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["user"]["totpEnabled"])
        self.assertEqual(self.client.get("/api/me", headers=self.admin_headers).status_code, 401)
        headers = {"Authorization": "Bearer " + response.json()["access_token"]}
        self.assertTrue(self.client.get("/api/me", headers=headers).json()["totpEnabled"])

    def test_admin_reset_invalidates_existing_session(self):
        user, _ = self.users.create("alice")
        user = self.users.change_password(user["id"], "alice-password", user["token_version"])
        headers = {"Authorization": "Bearer " + self.auth.issue_token(user).access_token}
        response = self.client.post(f"/api/admin/users/{user['id']}/reset-password", headers=self.admin_headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["user"]["mustChangePassword"])
        self.assertEqual(self.client.get("/api/me", headers=headers).status_code, 401)
        for change in ({"enabled": False}, {"role": "user"}):
            response = self.client.patch(f"/api/admin/users/{self.owner['id']}", json=change, headers=self.admin_headers)
            self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
