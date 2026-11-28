"""Remove expired, superseded development images from both edition packages."""

import json
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

DEV_TAG = re.compile(r"^dev-([a-z0-9_][a-z0-9_.-]{0,79})-([0-9a-f]{40})$")
RETENTION_DAYS = 7


def is_expired_development_version(version, cutoff):
    if not isinstance(version, dict):
        return False
    metadata = version.get("metadata")
    if not isinstance(metadata, dict):
        return False
    container = metadata.get("container")
    if not isinstance(container, dict):
        return False
    tags = container.get("tags")
    # A moving alias still identifies a live build. Unknown tags also protect it.
    if (not isinstance(tags, list) or len(tags) != 1
            or not isinstance(tags[0], str) or not DEV_TAG.fullmatch(tags[0])):
        return False

    created_at = version.get("created_at", "")
    if not isinstance(created_at, str):
        return False
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False
    return created.tzinfo is not None and created <= cutoff


def request_api(url, token, method="GET"):
    request = Request(
        url,
        method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urlopen(request, timeout=30) as response:
        body = response.read()
        links = response.headers.get("Link", "")
    return json.loads(body) if body else None, links


def list_versions(package_url, token, missing_ok=False):
    first_url = package_url + "/versions?per_page=100"
    url = first_url
    while url:
        try:
            versions, links = request_api(url, token)
        except HTTPError as error:
            if missing_ok and url == first_url and error.code == 404:
                print(f"::notice::Package not found; skipping {package_url}", flush=True)
                return
            raise
        if not isinstance(versions, list):
            raise ValueError("Unexpected package versions response")
        yield from versions
        url = None
        for part in links.split(","):
            match = re.search(r'<([^>]+)>;\s*rel="next"', part)
            if match:
                if not match.group(1).startswith(package_url + "/versions?"):
                    raise ValueError("Unexpected package pagination URL")
                url = match.group(1)
                break


def main():
    token = os.environ["GH_TOKEN"]
    owner, repository = os.environ["GITHUB_REPOSITORY"].split("/", 1)
    owner_type = os.environ["GHCR_OWNER_TYPE"]
    if owner_type not in ("User", "Organization"):
        raise ValueError("Unknown GitHub package owner type")
    prefix = "users" if owner_type == "User" else "orgs"
    package_root = (
        "https://api.github.com/" + prefix + "/" + quote(owner, safe="")
        + "/packages/container/"
    )
    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    dry_run_value = os.getenv("DRY_RUN", "true").lower()
    if dry_run_value not in ("true", "false"):
        raise ValueError("DRY_RUN must be true or false")
    dry_run = dry_run_value == "true"

    removed = 0
    packages = (repository.lower(), repository.lower() + "-multiuser")
    for index, package in enumerate(packages):
        package_url = package_root + quote(package, safe="")
        for version in list_versions(package_url, token, missing_ok=index == 1):
            if not is_expired_development_version(version, cutoff):
                continue
            identifier = version.get("id")
            if type(identifier) is not int or identifier <= 0:
                raise ValueError("Unexpected package version ID")
            version_url = package_url + f"/versions/{identifier}"
            try:
                current, _ = request_api(version_url, token)
            except HTTPError as error:
                if error.code == 404:
                    continue
                raise
            if (not is_expired_development_version(current, cutoff)
                    or current.get("id") != identifier):
                continue
            tags = current["metadata"]["container"]["tags"]
            print(f"{'Would delete' if dry_run else 'Deleting'} {package} version {identifier}: {tags}", flush=True)
            if not dry_run:
                request_api(version_url, token, method="DELETE")
            removed += 1

    print(f"{removed} expired development image versions {'matched' if dry_run else 'deleted'}.")


if __name__ == "__main__":
    main()
