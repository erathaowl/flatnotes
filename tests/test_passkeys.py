"""Real WebAuthn verification, persistence and challenge security tests."""
import hashlib
import json
import os
import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers import bytes_to_base64url

from flatnotes.auth.passkeys import (
    InvalidPasskey, PasskeyConflict, PasskeyRateLimit, PasskeyStore,
)
from flatnotes.global_config import GlobalConfig


class PasskeyConfigTests(unittest.TestCase):
    def test_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(GlobalConfig().passkey_enabled)

    def test_enabled_and_invalid_configurations(self):
        settings = {
            "FLATNOTES_AUTH_TYPE": "password",
            "FLATNOTES_PASSKEY_ENABLED": "true",
            "FLATNOTES_PASSKEY_RP_ID": "notes.example.com",
            "FLATNOTES_PASSKEY_ORIGIN": "https://notes.example.com",
        }
        with patch.dict(os.environ, settings, clear=True):
            self.assertTrue(GlobalConfig().passkey_enabled)
        for override in (
            {"FLATNOTES_AUTH_TYPE": "none"},
            {"FLATNOTES_AUTH_TYPE": "read_only"},
            {"FLATNOTES_PASSKEY_RP_ID": "other.example.com"},
            {"FLATNOTES_PASSKEY_ORIGIN": "http://notes.example.com"},
            {"FLATNOTES_PASSKEY_ORIGIN": "https://notes.example.com/path"},
            {"FLATNOTES_PASSKEY_ORIGIN": "https://notes.example.com:443"},
        ):
            with self.subTest(override=override), patch.dict(
                os.environ, {**settings, **override}, clear=True
            ):
                with self.assertRaises(SystemExit):
                    GlobalConfig()
        with patch.dict(os.environ, {
            **settings, "FLATNOTES_PASSKEY_RP_ID": "localhost",
            "FLATNOTES_PASSKEY_ORIGIN": "http://localhost:8080",
        }, clear=True):
            self.assertTrue(GlobalConfig().passkey_enabled)


class PasskeyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = self.build_store()
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = secrets.token_bytes(32)

    def build_store(self, username="owner", rp_id="notes.example.com",
                    origin="https://notes.example.com"):
        return PasskeyStore(self.directory.name, username, rp_id, origin, "flatnotes")

    def client_data(self, ceremony, options, origin=None, cross_origin=False):
        return json.dumps({
            "type": ceremony,
            "challenge": options["challenge"],
            "origin": origin or self.store.origin,
            "crossOrigin": cross_origin,
        }).encode()

    def registration(self, options, origin=None, rp_id=None, flags=0x45):
        client_data = self.client_data("webauthn.create", options, origin)
        public_key = self.key.public_key().public_numbers()
        cose_key = cbor2.dumps({
            1: 2, 3: -7, -1: 1,
            -2: public_key.x.to_bytes(32, "big"),
            -3: public_key.y.to_bytes(32, "big"),
        })
        auth_data = (
            hashlib.sha256((rp_id or self.store.rp_id).encode()).digest()
            + bytes([flags]) + bytes(4) + bytes(16)
            + len(self.credential_id).to_bytes(2, "big")
            + self.credential_id + cose_key
        )
        attestation = cbor2.dumps({
            "fmt": "none", "attStmt": {}, "authData": auth_data,
        })
        return {
            "id": bytes_to_base64url(self.credential_id),
            "rawId": bytes_to_base64url(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": bytes_to_base64url(client_data),
                "attestationObject": bytes_to_base64url(attestation),
                "transports": ["internal"],
            },
        }

    def assertion(self, options, count=1, origin=None, rp_id=None,
                  flags=0x05, user_handle=None, cross_origin=False, key=None):
        client_data = self.client_data("webauthn.get", options, origin, cross_origin)
        auth_data = (
            hashlib.sha256((rp_id or self.store.rp_id).encode()).digest()
            + bytes([flags]) + count.to_bytes(4, "big")
        )
        signature = (key or self.key).sign(
            auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256())
        )
        return {
            "id": bytes_to_base64url(self.credential_id),
            "rawId": bytes_to_base64url(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": bytes_to_base64url(client_data),
                "authenticatorData": bytes_to_base64url(auth_data),
                "signature": bytes_to_base64url(signature),
                "userHandle": bytes_to_base64url(
                    self.store.user_handle if user_handle is None else user_handle
                ),
            },
        }

    def enroll(self):
        data = self.store.registration_options("session")
        options = data["options"]
        self.assertEqual(options["authenticatorSelection"]["residentKey"], "required")
        self.assertEqual(options["authenticatorSelection"]["userVerification"], "required")
        return self.store.register(
            data["challengeId"], "session", "Test passkey", self.registration(options)
        )

    def authenticate(self, **kwargs):
        data = self.store.authentication_options()
        self.assertEqual(data["options"]["allowCredentials"], [])
        self.store.authenticate(data["challengeId"], self.assertion(data["options"], **kwargs))

    def test_real_registration_authentication_and_restart(self):
        metadata = self.enroll()
        self.assertEqual(metadata["name"], "Test passkey")
        self.assertNotIn("publicKey", metadata)
        self.assertIsNone(metadata["lastUsedAt"])
        self.assertEqual(self.build_store().user_handle, self.store.user_handle)
        self.store = self.build_store()
        self.authenticate(count=1)
        self.assertIsNotNone(self.store.list_credentials()[0]["lastUsedAt"])
        self.authenticate(count=2)
        with self.assertRaises(InvalidPasskey):
            self.authenticate(count=2)
        self.assertTrue(self.store.delete(self.credential_id))
        self.assertFalse(self.store.delete(self.credential_id))
        with self.assertRaises(InvalidPasskey):
            self.authenticate(count=3)

    def test_duplicate_registration(self):
        self.enroll()
        with self.assertRaises(PasskeyConflict):
            self.enroll()
        self.assertEqual(len(self.store.list_credentials()), 1)

    def test_zero_counter_and_synced_credentials(self):
        data = self.store.registration_options("session")
        self.store.register(data["challengeId"], "session", "Synced",
                            self.registration(data["options"], flags=0x4D))
        self.authenticate(count=0, flags=0x1D)
        self.authenticate(count=0, flags=0x1D)
        self.assertTrue(self.store.list_credentials()[0]["backedUp"])

    def test_wrong_registration_origin_rp_or_missing_verification(self):
        for kwargs in (
            {"origin": "https://other.example.com"},
            {"rp_id": "other.example.com"},
            {"flags": 0x41},
        ):
            with self.subTest(kwargs=kwargs):
                data = self.store.registration_options("session")
                with self.assertRaises(InvalidPasskey):
                    self.store.register(data["challengeId"], "session", "Invalid",
                                        self.registration(data["options"], **kwargs))
        self.assertEqual(self.store.list_credentials(), [])

    def test_wrong_authentication_origin_signature_handle_or_verification(self):
        self.enroll()
        for kwargs in (
            {"origin": "https://other.example.com"},
            {"rp_id": "other.example.com"},
            {"flags": 0x01},
            {"user_handle": secrets.token_bytes(32)},
            {"cross_origin": True},
            {"key": ec.generate_private_key(ec.SECP256R1())},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(InvalidPasskey):
                    self.authenticate(**kwargs)
        self.authenticate()

    def test_replay_and_challenge_binding(self):
        data = self.store.registration_options("session")
        response = self.registration(data["options"])
        with self.assertRaises(InvalidPasskey):
            self.store.register(data["challengeId"], "other", "Wrong session", response)
        with self.assertRaises(InvalidPasskey):
            self.store.consume_challenge(data["challengeId"], "authentication")
        self.store.register(data["challengeId"], "session", "Valid", response)
        with self.assertRaises(InvalidPasskey):
            self.store.register(data["challengeId"], "session", "Replay", response)
        data = self.store.authentication_options()
        response = self.assertion(data["options"])
        self.store.authenticate(data["challengeId"], response)
        with self.assertRaises(InvalidPasskey):
            self.store.authenticate(data["challengeId"], response)

    def test_failed_verification_consumes_challenge(self):
        self.enroll()
        data = self.store.authentication_options()
        with self.assertRaises(InvalidPasskey):
            self.store.authenticate(data["challengeId"], {})
        with self.assertRaises(InvalidPasskey):
            self.store.authenticate(data["challengeId"], self.assertion(data["options"]))

    def test_expired_challenge(self):
        with patch("flatnotes.auth.passkeys.time.time", return_value=1000):
            challenge_id, _ = self.store.new_challenge("authentication")
        with patch("flatnotes.auth.passkeys.time.time", return_value=1120):
            with self.assertRaises(InvalidPasskey):
                self.store.consume_challenge(challenge_id, "authentication")

    def test_concurrent_challenge_consumption(self):
        challenge_id, _ = self.store.new_challenge("authentication")

        def consume():
            try:
                self.store.consume_challenge(challenge_id, "authentication")
                return True
            except InvalidPasskey:
                return False

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(lambda _: consume(), range(8)))
        self.assertEqual(results.count(True), 1)

    def test_account_rp_and_origin_scope(self):
        self.enroll()
        data = self.store.authentication_options()
        for store in (
            self.build_store(username="other"),
            self.build_store(rp_id="other.example.com", origin="https://other.example.com"),
        ):
            self.assertEqual(store.list_credentials(), [])
            with self.assertRaises(InvalidPasskey):
                store.consume_challenge(data["challengeId"], "authentication")
        alternate_origin = self.build_store(origin="https://notes.example.com:8443")
        with self.assertRaises(InvalidPasskey):
            alternate_origin.consume_challenge(data["challengeId"], "authentication")

    def test_multiuser_owner_resolution_and_recovery(self):
        from flatnotes.users import UserStore

        users = UserStore(self.directory.name, "passkey-user-test-key")
        owner = users.bootstrap("owner", "account-password")
        other, _ = users.create("other")
        other = users.change_password(other["id"], "other-password", other["token_version"])
        original_handle = self.store.user_handle
        self.enroll()
        self.store = PasskeyStore(self.directory.name, "owner", self.store.rp_id,
                                  self.store.origin, "flatnotes", users=users)
        self.assertEqual(self.store.user_handle, original_handle)
        self.assertEqual(len(self.store.list_credentials(owner)), 1)
        self.assertEqual(self.store.list_credentials(other), [])
        options = self.store.authentication_options()
        result = self.store.authenticate(options["challengeId"], self.assertion(options["options"]))
        self.assertEqual(result["id"], owner["id"])
        self.assertFalse(self.store.delete(self.credential_id, other))
        pending = self.store.authentication_options()
        users.reset_password(owner["id"])
        with self.assertRaises(InvalidPasskey):
            self.store.authenticate(pending["challengeId"], self.assertion(pending["options"], count=2))
        options = self.store.authentication_options()
        result = self.store.authenticate(options["challengeId"], self.assertion(options["options"], count=2))
        self.assertTrue(result["must_change_password"])
        users.reset_password(owner["id"], recover=True)
        options = self.store.authentication_options()
        with self.assertRaises(InvalidPasskey):
            self.store.authenticate(options["challengeId"], self.assertion(options["options"], count=3))

    def test_multiuser_registration_is_bound_to_account_and_session_version(self):
        from flatnotes.users import UserStore

        users = UserStore(self.directory.name, "passkey-user-test-key")
        owner = users.bootstrap("owner", "account-password")
        other, _ = users.create("other")
        self.store = PasskeyStore(self.directory.name, "owner", self.store.rp_id,
                                  self.store.origin, "flatnotes", users=users)
        registration = self.store.registration_options("session", other)
        response = self.registration(registration["options"])
        with self.assertRaises(InvalidPasskey):
            self.store.register(registration["challengeId"], "session", "Wrong owner", response, owner)
        self.store.register(registration["challengeId"], "session", "Other passkey", response, other)
        self.assertEqual(self.store.list_credentials(owner), [])
        self.assertEqual(len(self.store.list_credentials(other)), 1)
        options = self.store.authentication_options()
        result = self.store.authenticate(options["challengeId"], self.assertion(
            options["options"], user_handle=self.store._identity(other)))
        self.assertEqual(result["id"], other["id"])
        pending_auth = self.store.authentication_options()
        users.update(other["id"], enabled=False)
        with self.assertRaises(InvalidPasskey):
            self.store.authenticate(pending_auth["challengeId"], self.assertion(
                pending_auth["options"], count=2, user_handle=self.store._identity(other)))
        pending_auth = self.store.authentication_options()
        other = users.update(other["id"], enabled=True)
        with self.assertRaises(InvalidPasskey):
            self.store.authenticate(pending_auth["challengeId"], self.assertion(
                pending_auth["options"], count=2, user_handle=self.store._identity(other)))
        pending = self.store.registration_options("session", other)
        users.reset_password(other["id"])
        with self.assertRaises(InvalidPasskey):
            self.store.register(pending["challengeId"], "session", "Old session",
                                self.registration(pending["options"]), other)

    def test_shared_rate_limit(self):
        self.store.CLIENT_LIMIT = 2
        with patch("flatnotes.auth.passkeys.time.time", return_value=1000):
            self.store.rate_limit("client")
            self.store.rate_limit("client")
            another = self.build_store()
            another.CLIENT_LIMIT = 2
            with self.assertRaises(PasskeyRateLimit):
                another.rate_limit("client")
            another.rate_limit("different-client")
        with patch("flatnotes.auth.passkeys.time.time", return_value=1060):
            self.store.rate_limit("client")


if __name__ == "__main__":
    unittest.main()
