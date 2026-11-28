"""Edition separation and safe image publication policy tests."""

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request


script = Path(__file__).resolve().parents[1] / "scripts/edition_policy.py"
spec = importlib.util.spec_from_file_location("edition_policy", script)
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


class EditionPolicyTests(unittest.TestCase):
    sha = "a" * 40

    def info(self, edition="multiuser"):
        return policy.edition_info(edition, "erathaowl/flatnotes")

    def test_stable_editions_use_distinct_images_and_permanent_tags(self):
        for edition, branch, suffix in (("singleuser", "master", ""), ("multiuser", "multiuser", "-multiuser")):
            with self.subTest(edition=edition):
                result = policy.validate_build(self.info(edition), "push", "branch", branch, self.sha)
                self.assertEqual(result["image"], "ghcr.io/erathaowl/flatnotes" + suffix)
                self.assertEqual(result["publish"], "true")
                self.assertIn("type=raw,value=sha-" + self.sha, result["tags"])
                self.assertEqual(result["aliases"], "edge\n" + branch)
                self.assertEqual(result["permanent"], "true")
                self.assertNotIn("dev-", result["tags"])
                self.assertNotIn("latest", result["tags"])

    def test_feature_branches_keep_their_edition_and_use_development_markers(self):
        result = policy.validate_build(self.info(), "push", "branch", "feature/editor", self.sha)
        self.assertEqual(result["image"], "ghcr.io/erathaowl/flatnotes-multiuser")
        self.assertIn("type=raw,value=dev-feature-editor-", result["tags"])
        self.assertNotIn("type=raw,value=edge", result["tags"])

    def test_manual_custom_tag_is_temporary_even_on_a_stable_branch(self):
        result = policy.validate_build(self.info(), "workflow_dispatch", "branch", "multiuser", self.sha, custom="test-release")
        self.assertEqual(result["tags"], "type=raw,value=dev-test-release-" + self.sha)
        self.assertEqual(result["aliases"], "test-release")
        self.assertEqual(result["permanent"], "false")
        self.assertNotIn("type=raw,value=edge", result["tags"])

    def test_custom_tag_cannot_overwrite_protected_channels(self):
        for custom in ("latest", "edge", "master", "multiuser", "v7.0.0", "multiuser-v7.0.0", "sha-" + self.sha):
            with self.subTest(custom=custom), self.assertRaises(subprocess.CalledProcessError):
                policy.validate_build(self.info(), "workflow_dispatch", "branch", "multiuser", self.sha, custom=custom)

    def test_pull_requests_build_without_publication(self):
        result = policy.validate_build(self.info(), "pull_request", "branch", "5/merge", self.sha,
                                       base="multiuser", head="feature/sharing")
        self.assertEqual(result["publish"], "false")
        self.assertEqual(result["tags"], "type=raw,value=ci-" + self.sha)

    def test_wrong_edition_or_cross_stable_pull_request_is_rejected(self):
        cases = (("multiuser", "master", "feature/sharing"), ("singleuser", "multiuser", "feature/editor"),
                 ("singleuser", "master", "multiuser"), ("multiuser", "multiuser", "master"))
        for edition, base, head in cases:
            with self.subTest(edition=edition, base=base, head=head), self.assertRaises(ValueError):
                policy.validate_build(self.info(edition), "pull_request", "branch", "5/merge", self.sha, base, head)

    def test_wrong_stable_branch_and_tag_dispatch_are_rejected(self):
        for event, ref_type, ref_name in (("push", "branch", "master"), ("push", "tag", "multiuser-v7.0.0"),
                                          ("workflow_dispatch", "tag", "multiuser-v7.0.0")):
            with self.subTest(event=event, ref_type=ref_type), self.assertRaises(ValueError):
                policy.validate_build(self.info(), event, ref_type, ref_name, self.sha)

    def test_invalid_edition_repository_and_sha_are_rejected(self):
        for edition, repo in (("unknown", "owner/repo"), ("multiuser", "owner/repo/other"), ("multiuser", "owner/repo\nother")):
            with self.subTest(edition=edition, repo=repo), self.assertRaises(ValueError):
                policy.edition_info(edition, repo)
        with self.assertRaises(ValueError):
            policy.validate_build(self.info(), "push", "branch", "multiuser", "short")

    def test_release_prefix_and_version_belong_to_the_edition(self):
        single = policy.release_info(self.info("singleuser"), "v6.6.1", "6.6.1")
        multi = policy.release_info(self.info(), "multiuser-v7.0.0", "7.0.0")
        self.assertEqual(single["github_latest"], "true")
        self.assertEqual(multi["github_latest"], "false")
        self.assertEqual(multi["image_tag"], "v7.0.0")
        for tag, version in (("v7.0.0", "7.0.0"), ("multiuser-v7.0", "7.0.0"),
                             ("multiuser-v07.0.0", "07.0.0"), ("multiuser-v7.0.0", "7.0.1")):
            with self.subTest(tag=tag, version=version), self.assertRaises(ValueError):
                policy.release_info(self.info(), tag, version)

    def test_stale_build_head_does_not_publish(self):
        with patch.object(policy, "git", return_value=self.sha + "\trefs/heads/multiuser\n"):
            self.assertTrue(policy.is_current_head("multiuser", self.sha))
            self.assertFalse(policy.is_current_head("multiuser", "b" * 40))

    def test_registry_lookup_only_accepts_a_real_404_as_absence(self):
        opener = Mock()
        with patch.object(policy, "build_opener", return_value=opener):
            for code in (401, 403, 429, 500, 503):
                opener.open.side_effect = HTTPError("https://ghcr.io/test", code, "Failed", {}, None)
                with self.subTest(code=code), self.assertRaises(HTTPError):
                    policy.get_json("https://ghcr.io/test", {}, missing_ok=True)
            opener.open.side_effect = URLError("Network failure")
            with self.assertRaises(URLError):
                policy.get_json("https://ghcr.io/test", {}, missing_ok=True)
            opener.open.side_effect = HTTPError("https://ghcr.io/test", 404, "Missing", {}, None)
            self.assertIsNone(policy.get_json("https://ghcr.io/test", {}, missing_ok=True))

    def test_existing_versioned_image_and_release_cannot_be_overwritten(self):
        with patch.object(policy, "manifest", return_value={"schemaVersion": 2}), self.assertRaises(ValueError):
            policy.require_new_image(self.info()["image"], "7.0.0", {})
        with patch.object(policy, "get_json", return_value={"tag_name": "multiuser-v7.0.0"}), self.assertRaises(ValueError):
            policy.require_new_release("erathaowl/flatnotes", "multiuser-v7.0.0", "test-token")

    def test_existing_commit_image_is_reused_by_digest(self):
        digest = "sha256:" + "b" * 64
        labels = {"io.flatnotes.edition": "multiuser", "org.opencontainers.image.revision": self.sha}
        with patch.object(policy, "manifest", return_value=({"schemaVersion": 2}, digest)), patch.object(policy, "image_labels", return_value=labels):
            self.assertEqual(policy.existing_build(self.info(), self.sha, {}), {"exists": "true", "digest": digest})
        with patch.object(policy, "manifest", return_value=None):
            self.assertEqual(policy.existing_build(self.info(), self.sha, {}), {"exists": "false", "digest": ""})

    def test_existing_commit_image_with_wrong_labels_is_rejected(self):
        digest = "sha256:" + "b" * 64
        for edition, revision in (("singleuser", self.sha), ("multiuser", "c" * 40), (None, self.sha)):
            labels = {"io.flatnotes.edition": edition, "org.opencontainers.image.revision": revision}
            with self.subTest(edition=edition, revision=revision), patch.object(policy, "manifest", return_value=({}, digest)), patch.object(policy, "image_labels", return_value=labels), self.assertRaises(ValueError):
                policy.existing_build(self.info(), self.sha, {})

    def test_latest_moves_only_forward_with_numeric_version_ordering(self):
        with patch.object(policy, "manifest", return_value={"schemaVersion": 2}), patch.object(policy, "image_labels") as labels:
            labels.return_value = {"org.opencontainers.image.version": "7.9.0", "io.flatnotes.edition": "multiuser"}
            self.assertTrue(policy.should_promote(self.info(), "7.10.0", {}))
            self.assertFalse(policy.should_promote(self.info(), "7.9.0", {}))
            self.assertFalse(policy.should_promote(self.info(), "7.8.1", {}))

    def test_latest_refuses_wrong_edition_or_unreliable_version(self):
        with patch.object(policy, "manifest", return_value={"schemaVersion": 2}), patch.object(policy, "image_labels") as labels:
            for version, edition in (("7.0.0", "singleuser"), ("7.0.0", None), ("edge", "multiuser"), (None, "multiuser")):
                labels.return_value = {"org.opencontainers.image.version": version, "io.flatnotes.edition": edition}
                with self.subTest(version=version, edition=edition), self.assertRaises(ValueError):
                    policy.should_promote(self.info(), "7.0.1", {})

    def test_first_release_and_legacy_singleuser_latest_are_supported(self):
        with patch.object(policy, "manifest", return_value=None):
            self.assertTrue(policy.should_promote(self.info(), "7.0.0", {}))
        with patch.object(policy, "manifest", return_value={"schemaVersion": 2}), patch.object(policy, "image_labels", return_value={
                "org.opencontainers.image.version": "v6.6.0", "io.flatnotes.edition": None}):
            self.assertTrue(policy.should_promote(self.info("singleuser"), "6.6.1", {}))

    def test_attestations_do_not_hide_runtime_release_labels(self):
        document = {"manifests": [{"digest": "sha256:image", "platform": {"os": "linux"}},
                                  {"digest": "sha256:proof", "platform": {"os": "unknown"}}]}
        config = {"config": {"Labels": {"org.opencontainers.image.version": "7.0.0", "io.flatnotes.edition": "multiuser"}}}
        with patch.object(policy, "manifest", return_value={"config": {"digest": "sha256:config"}}) as read, patch.object(policy, "get_json", return_value=config):
            labels = policy.image_labels(self.info()["image"], document, {})
            self.assertEqual(labels["org.opencontainers.image.version"], "7.0.0")
            read.assert_called_once_with(self.info()["image"], "sha256:image", {})

    def test_registry_credentials_are_not_forwarded_to_blob_redirect_hosts(self):
        request = Request("https://ghcr.io/v2/image/blobs/sha256:example", headers={"Authorization": "Bearer secret"})
        redirect = policy.SafeRedirect().redirect_request(request, None, 302, "Found", {}, "https://storage.example/blob")
        self.assertFalse(redirect.has_header("Authorization"))

    def test_registry_redirect_cannot_downgrade_https_on_the_same_host(self):
        request = Request("https://ghcr.io/v2/image/blobs/sha256:example", headers={"Authorization": "Bearer secret"})
        with self.assertRaisesRegex(ValueError, "insecure"):
            policy.SafeRedirect().redirect_request(request, None, 302, "Found", {}, "http://ghcr.io/blob")

    def test_equal_latest_version_allows_retrying_github_latest_metadata(self):
        with patch.object(policy, "current_release_version", return_value="7.0.0"):
            self.assertEqual(policy.promotion_state(self.info(), "7.0.0", {}), {"promote": "false", "current_version": "7.0.0"})


class ReleaseAncestryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / ".github").mkdir()
        (self.root / ".github/edition").write_text("multiuser\n")
        (self.root / "pyproject.toml").write_text('[project]\nversion = "7.0.0"\n')
        (self.root / "package.json").write_text(json.dumps({"version": "7.0.0"}))
        (self.root / "package-lock.json").write_text(json.dumps({"version": "7.0.0", "packages": {"": {"version": "7.0.0"}}}))
        self.run_git("init", "--initial-branch=multiuser")
        self.run_git("config", "user.name", "Test")
        self.run_git("config", "user.email", "test@example.invalid")
        self.commit()
        self.run_git("update-ref", "refs/remotes/origin/multiuser", self.sha)
        self.root_patch = patch.object(policy, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

    def run_git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True, stderr=subprocess.DEVNULL).strip()

    def commit(self):
        self.run_git("add", ".")
        self.run_git("commit", "-m", "Test")
        self.sha = self.run_git("rev-parse", "HEAD")

    def validate(self):
        return policy.validate_release_checkout(policy.edition_info("multiuser", "erathaowl/flatnotes"), {
            "GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "multiuser-v7.0.0", "GITHUB_SHA": self.sha,
        })

    def test_commit_on_the_correct_stable_branch_can_be_released(self):
        self.assertEqual(self.validate()["version"], "7.0.0")

    def test_commit_not_yet_on_the_stable_branch_is_rejected(self):
        (self.root / "change").write_text("Unmerged feature\n")
        self.commit()
        with self.assertRaisesRegex(ValueError, "outside"):
            self.validate()

    def test_stable_branch_marker_must_match_the_edition(self):
        (self.root / ".github/edition").write_text("singleuser\n")
        self.commit()
        self.run_git("update-ref", "refs/remotes/origin/multiuser", self.sha)
        with self.assertRaisesRegex(ValueError, "different edition"):
            self.validate()


if __name__ == "__main__":
    unittest.main()
