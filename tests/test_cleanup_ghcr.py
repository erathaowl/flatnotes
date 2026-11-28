"""Safety checks for GitHub Container Registry development-image cleanup."""

import importlib.util
import io
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import call, patch
from urllib.error import HTTPError


script_path = Path(__file__).resolve().parents[1] / "scripts" / "cleanup_ghcr.py"
spec = importlib.util.spec_from_file_location("cleanup_ghcr", script_path)
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)


class DevelopmentImageCleanupTests(unittest.TestCase):
    cutoff = datetime(2026, 11, 14, tzinfo=timezone.utc)
    marker = "dev-refactor-" + "a" * 40
    package_url = "https://api.github.com/users/erathaowl/packages/container/flatnotes"
    multiuser_url = package_url + "-multiuser"
    environment = {
        "GH_TOKEN": "test-token",
        "GITHUB_REPOSITORY": "erathaowl/flatnotes",
        "GHCR_OWNER_TYPE": "User",
    }

    def version(self, tags, created_at="2000-01-01T00:00:00Z", identifier=123):
        return {
            "id": identifier,
            "created_at": created_at,
            "metadata": {"container": {"tags": tags}},
        }

    def test_only_an_expired_lone_development_marker_is_selected(self):
        self.assertTrue(cleanup.is_expired_development_version(
            self.version([self.marker]), self.cutoff
        ))
        self.assertTrue(cleanup.is_expired_development_version(
            self.version([self.marker], "2026-11-14T00:00:00Z"), self.cutoff
        ))
        self.assertFalse(cleanup.is_expired_development_version(
            self.version([self.marker], "2026-11-14T00:00:01Z"), self.cutoff
        ))

    def test_active_branch_and_custom_aliases_are_kept(self):
        for alias in ("refactor", "test-build", "multiuser"):
            marker = "dev-" + alias + "-" + "b" * 40
            with self.subTest(alias=alias):
                self.assertFalse(cleanup.is_expired_development_version(
                    self.version([alias, marker]), self.cutoff
                ))

    def test_stable_release_and_unknown_tags_protect_versions(self):
        for tag in ("master", "multiuser", "singleuser", "edge", "latest",
                    "sha-" + "b" * 40, "v6.6.0", "multiuser-v7.0.0", "keep-me"):
            with self.subTest(tag=tag):
                self.assertFalse(cleanup.is_expired_development_version(
                    self.version([self.marker, tag]), self.cutoff
                ))
                self.assertFalse(cleanup.is_expired_development_version(
                    self.version([tag]), self.cutoff
                ))

    def test_untagged_malformed_and_multiple_marker_versions_are_kept(self):
        for tags in ([], ["dev-refactor-short"], [self.marker, self.marker],
                     [self.marker, "dev-other-" + "b" * 40], [None],
                     [42], {"tag": self.marker}, None):
            with self.subTest(tags=tags):
                self.assertFalse(cleanup.is_expired_development_version(
                    self.version(tags), self.cutoff
                ))
        for version in (None, {}, {"metadata": None}, {"metadata": {"container": None}}):
            self.assertFalse(cleanup.is_expired_development_version(version, self.cutoff))

    def test_unknown_or_unreliable_age_is_kept(self):
        for created in ("invalid", "", "2026-11-10T00:00:00", None, 42):
            with self.subTest(created=created):
                self.assertFalse(cleanup.is_expired_development_version(
                    self.version([self.marker], created), self.cutoff,
                ))

    def test_dry_run_defaults_to_true_and_never_deletes(self):
        old = self.version([self.marker])
        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(cleanup, "list_versions", side_effect=[[old], []]) as listing,
            patch.object(cleanup, "request_api", return_value=(old, "")) as request,
            redirect_stdout(io.StringIO()),
        ):
            cleanup.main()
        listing.assert_has_calls([
            call(self.package_url, "test-token", missing_ok=False),
            call(self.multiuser_url, "test-token", missing_ok=True),
        ])
        request.assert_called_once_with(self.package_url + "/versions/123", "test-token")

    def test_only_superseded_versions_in_both_packages_are_deleted(self):
        old = self.version([self.marker])
        other = self.version(["dev-topic-" + "c" * 40], identifier=456)
        active = self.version(["refactor", self.marker], identifier=789)
        with (
            patch.dict(os.environ, {**self.environment, "DRY_RUN": "false"}, clear=True),
            patch.object(cleanup, "list_versions", side_effect=[[old, active], [other]]),
            patch.object(cleanup, "request_api", side_effect=[
                (old, ""), (None, ""), (other, ""), (None, ""),
            ]) as request,
            redirect_stdout(io.StringIO()),
        ):
            cleanup.main()
        self.assertEqual(request.call_args_list, [
            call(self.package_url + "/versions/123", "test-token"),
            call(self.package_url + "/versions/123", "test-token", method="DELETE"),
            call(self.multiuser_url + "/versions/456", "test-token"),
            call(self.multiuser_url + "/versions/456", "test-token", method="DELETE"),
        ])

    def test_a_retagged_version_is_kept_after_fresh_read(self):
        old = self.version([self.marker])
        protected = self.version([self.marker, "latest"])
        with (
            patch.dict(os.environ, {**self.environment, "DRY_RUN": "false"}, clear=True),
            patch.object(cleanup, "list_versions", side_effect=[[old], []]),
            patch.object(cleanup, "request_api", return_value=(protected, "")) as request,
            redirect_stdout(io.StringIO()),
        ):
            cleanup.main()
        request.assert_called_once_with(self.package_url + "/versions/123", "test-token")

    def test_a_changed_identity_or_age_is_kept_after_fresh_read(self):
        old = self.version([self.marker])
        for current in (self.version([self.marker], identifier=456),
                        self.version([self.marker], "2999-01-01T00:00:00Z"), None):
            with (
                self.subTest(current=current),
                patch.dict(os.environ, {**self.environment, "DRY_RUN": "false"}, clear=True),
                patch.object(cleanup, "list_versions", side_effect=[[old], []]),
                patch.object(cleanup, "request_api", return_value=(current, "")) as request,
                redirect_stdout(io.StringIO()),
            ):
                cleanup.main()
            self.assertEqual(request.call_count, 1)

    def test_a_disappeared_candidate_is_skipped(self):
        old = self.version([self.marker])
        error = HTTPError(self.package_url, 404, "Not found", {}, None)
        with (
            patch.dict(os.environ, {**self.environment, "DRY_RUN": "false"}, clear=True),
            patch.object(cleanup, "list_versions", side_effect=[[old], []]),
            patch.object(cleanup, "request_api", side_effect=error) as request,
            redirect_stdout(io.StringIO()),
        ):
            cleanup.main()
        self.assertEqual(request.call_count, 1)

    def test_invalid_version_id_stops_before_deletion(self):
        for identifier in ("123", -1, True, None):
            with (
                self.subTest(identifier=identifier),
                patch.dict(os.environ, {**self.environment, "DRY_RUN": "false"}, clear=True),
                patch.object(cleanup, "list_versions", return_value=[
                    self.version([self.marker], identifier=identifier),
                ]),
                patch.object(cleanup, "request_api") as request,
            ):
                with self.assertRaisesRegex(ValueError, "version ID"):
                    cleanup.main()
            request.assert_not_called()

    def test_permission_errors_are_not_hidden_during_fresh_read(self):
        error = HTTPError(self.package_url, 403, "Forbidden", {}, None)
        with (
            patch.dict(os.environ, {**self.environment, "DRY_RUN": "false"}, clear=True),
            patch.object(cleanup, "list_versions", return_value=[self.version([self.marker])]),
            patch.object(cleanup, "request_api", side_effect=error),
        ):
            with self.assertRaises(HTTPError):
                cleanup.main()

    def test_missing_multiuser_package_is_allowed_before_first_publish(self):
        missing = HTTPError(self.multiuser_url, 404, "Not found", {}, None)
        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(cleanup, "request_api", side_effect=[([], ""), missing]) as request,
            redirect_stdout(io.StringIO()) as output,
        ):
            cleanup.main()
        self.assertIn("Package not found", output.getvalue())
        self.assertEqual(request.call_args_list, [
            call(self.package_url + "/versions?per_page=100", "test-token"),
            call(self.multiuser_url + "/versions?per_page=100", "test-token"),
        ])

    def test_missing_primary_package_and_authorization_errors_fail(self):
        for code, missing_ok in ((404, False), (403, True), (401, True), (500, True)):
            with (
                self.subTest(code=code, missing_ok=missing_ok),
                patch.object(cleanup, "request_api", side_effect=HTTPError(
                    self.package_url, code, "Request failed", {}, None,
                )),
            ):
                with self.assertRaises(HTTPError):
                    list(cleanup.list_versions(self.package_url, "test-token", missing_ok))

    def test_pagination_stays_within_the_selected_package(self):
        first = self.version([self.marker])
        second = self.version([self.marker], identifier=456)
        next_url = self.package_url + "/versions?per_page=100&page=2"
        with patch.object(cleanup, "request_api", side_effect=[
            ([first], '<' + next_url + '>; rel="next"'), ([second], ""),
        ]) as request:
            self.assertEqual(list(cleanup.list_versions(self.package_url, "test-token")),
                             [first, second])
        request.assert_has_calls([
            call(self.package_url + "/versions?per_page=100", "test-token"),
            call(next_url, "test-token"),
        ])
        with patch.object(cleanup, "request_api", return_value=(
            [], '<https://other.example/versions?page=2>; rel="next"',
        )):
            with self.assertRaisesRegex(ValueError, "pagination"):
                list(cleanup.list_versions(self.package_url, "test-token"))

    def test_missing_later_page_is_not_treated_as_an_absent_package(self):
        next_url = self.multiuser_url + "/versions?per_page=100&page=2"
        with patch.object(cleanup, "request_api", side_effect=[
            ([], '<' + next_url + '>; rel="next"'),
            HTTPError(next_url, 404, "Not found", {}, None),
        ]):
            with self.assertRaises(HTTPError):
                list(cleanup.list_versions(self.multiuser_url, "test-token", missing_ok=True))

    def test_invalid_configuration_fails_closed(self):
        for setting in ({"DRY_RUN": "yes"}, {"GHCR_OWNER_TYPE": "Unknown"}):
            with (
                self.subTest(setting=setting),
                patch.dict(os.environ, {**self.environment, **setting}, clear=True),
                patch.object(cleanup, "request_api") as request,
            ):
                with self.assertRaises(ValueError):
                    cleanup.main()
            request.assert_not_called()

    def test_organization_scope_uses_the_same_two_packages(self):
        with (
            patch.dict(os.environ, {**self.environment, "GHCR_OWNER_TYPE": "Organization"}, clear=True),
            patch.object(cleanup, "list_versions", return_value=[]) as listing,
            redirect_stdout(io.StringIO()),
        ):
            cleanup.main()
        self.assertEqual(listing.call_args_list, [
            call(self.package_url.replace("/users/", "/orgs/"), "test-token", missing_ok=False),
            call(self.multiuser_url.replace("/users/", "/orgs/"), "test-token", missing_ok=True),
        ])


if __name__ == "__main__":
    unittest.main()
