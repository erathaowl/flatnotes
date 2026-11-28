"""Validate edition boundaries and derive safe build and release destinations."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[1]
EDITIONS = {
    "singleuser": ("master", "", "v", "Single-user"),
    "multiuser": ("multiuser", "-multiuser", "multiuser-v", "Multiuser"),
}
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
SHA = re.compile(r"[0-9a-f]{40}")


def edition_info(edition, repository):
    if edition not in EDITIONS:
        raise ValueError("Unknown edition; expected singleuser or multiuser")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Invalid repository name")
    branch, suffix, prefix, title = EDITIONS[edition]
    return {
        "edition": edition,
        "stable_branch": branch,
        "image": "ghcr.io/" + repository.lower() + suffix,
        "tag_prefix": prefix,
        "title": title,
        "github_latest": "true" if edition == "singleuser" else "false",
    }


def validate_build(info, event, ref_type, ref_name, sha, base="", head="", custom=""):
    if not SHA.fullmatch(sha):
        raise ValueError("A full commit SHA is required")
    if event == "pull_request":
        if base != info["stable_branch"]:
            raise ValueError("Pull request edition does not match its target branch")
        if head in ("master", "multiuser") and head != base:
            raise ValueError("Merging the stable edition branches is forbidden")
        return {**info, "publish": "false", "tags": "type=raw,value=ci-" + sha,
                "permanent": "false", "immutable_tag": "ci-" + sha, "aliases": ""}
    if event not in ("push", "workflow_dispatch") or ref_type != "branch":
        raise ValueError("Build publication requires a branch push or branch dispatch")
    if ref_name in ("master", "multiuser") and ref_name != info["stable_branch"]:
        raise ValueError("Edition marker does not match the stable branch")
    if custom and event != "workflow_dispatch":
        raise ValueError("Custom tags require a manual build")
    if custom:
        tag = helper_tag("docker-custom-tag.sh", custom)
        immutable_tag, aliases = "dev-" + tag + "-" + sha, [tag]
    elif ref_name == info["stable_branch"]:
        immutable_tag, aliases = "sha-" + sha, ["edge", info["stable_branch"]]
    else:
        tag = helper_tag("docker-branch-tag.sh", ref_name)
        immutable_tag, aliases = "dev-" + tag + "-" + sha, [tag]
    return {**info, "publish": "true", "tags": "type=raw,value=" + immutable_tag,
            "permanent": str(not custom and ref_name == info["stable_branch"]).lower(),
            "immutable_tag": immutable_tag, "aliases": "\n".join(aliases)}


def helper_tag(script, value):
    return subprocess.check_output(["bash", str(ROOT / "scripts" / script), value], text=True).strip()


def release_info(info, tag, project_version):
    prefix = info["tag_prefix"]
    if not tag.startswith(prefix) or not VERSION.fullmatch(tag[len(prefix):]):
        raise ValueError("Release tag must match this edition's prefix and MAJOR.MINOR.PATCH")
    version = tag[len(prefix):]
    if version != project_version:
        raise ValueError("Release tag and project version differ")
    return {**info, "version": version, "tag": tag, "image_tag": "v" + version,
            "release_name": info["title"] + " " + version}


def validate_release_checkout(info, env):
    if env.get("GITHUB_REF_TYPE") != "tag":
        raise ValueError("Releases require an explicit edition version tag")
    with (ROOT / "pyproject.toml").open("rb") as source:
        version = tomllib.load(source)["project"]["version"]
    package = json.loads((ROOT / "package.json").read_text())
    lock = json.loads((ROOT / "package-lock.json").read_text())
    if any(value != version for value in (package["version"], lock["version"], lock["packages"][""]["version"])):
        raise ValueError("Project and npm versions differ")
    result = release_info(info, env.get("GITHUB_REF_NAME", ""), version)
    sha = env.get("GITHUB_SHA", "")
    if not SHA.fullmatch(sha) or git("rev-parse", "HEAD").strip() != sha:
        raise ValueError("Release checkout must match the tagged commit")
    branch = "origin/" + info["stable_branch"]
    if subprocess.run(["git", "merge-base", "--is-ancestor", sha, branch], cwd=ROOT).returncode:
        raise ValueError("Release commit is outside the edition's stable branch")
    if git("show", branch + ":.github/edition").strip() != info["edition"]:
        raise ValueError("Stable branch has a different edition marker")
    return result


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True)


def is_current_head(branch, sha):
    if not SHA.fullmatch(sha):
        raise ValueError("Invalid build SHA")
    rows = git("ls-remote", "--exit-code", "origin", "refs/heads/" + branch).splitlines()
    return len(rows) == 1 and rows[0].split()[0] == sha


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        previous, target = urlparse(request.full_url), urlparse(newurl)
        if previous.scheme == "https" and target.scheme != "https":
            raise ValueError("Refusing an insecure registry or API redirect")
        redirected = super().redirect_request(request, fp, code, msg, headers, newurl)
        if redirected and (previous.scheme, previous.netloc) != (target.scheme, target.netloc):
            redirected.remove_header("Authorization")
        return redirected


def get_json(url, headers, missing_ok=False, include_digest=False):
    request = Request(url, headers=headers)
    try:
        with build_opener(SafeRedirect()).open(request, timeout=30) as response:
            document = json.load(response)
            if include_digest:
                digest = response.headers.get("Docker-Content-Digest", "")
                if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                    raise ValueError("Registry response has no reliable image digest")
                return document, digest
            return document
    except HTTPError as error:
        if error.code == 404 and missing_ok:
            return None
        raise


def registry_auth(image, actor, token, push=False):
    path = image.removeprefix("ghcr.io/")
    credentials = base64.b64encode((actor + ":" + token).encode()).decode()
    query = urlencode({"service": "ghcr.io", "scope": "repository:" + path + (":pull,push" if push else ":pull")})
    result = get_json("https://ghcr.io/token?" + query, {"Authorization": "Basic " + credentials})
    return {"Authorization": "Bearer " + result["token"], "Accept": ", ".join((
        "application/vnd.oci.image.index.v1+json", "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json", "application/vnd.docker.distribution.manifest.v2+json",
    ))}


def manifest(image, reference, headers, include_digest=False):
    return get_json("https://ghcr.io/v2/" + image.removeprefix("ghcr.io/")
                    + "/manifests/" + quote(reference, safe=":"), headers,
                    missing_ok=True, include_digest=include_digest)


def existing_build(info, sha, headers):
    if not SHA.fullmatch(sha):
        raise ValueError("Invalid build SHA")
    found = manifest(info["image"], "sha-" + sha, headers, include_digest=True)
    if found is None:
        return {"exists": "false", "digest": ""}
    document, digest = found
    labels = image_labels(info["image"], document, headers)
    if labels["io.flatnotes.edition"] != info["edition"] or labels["org.opencontainers.image.revision"] != sha:
        raise ValueError("Existing commit image has different edition or revision labels")
    return {"exists": "true", "digest": digest}


def require_new_image(image, version, headers):
    if not VERSION.fullmatch(version):
        raise ValueError("Invalid image version")
    if manifest(image, "v" + version, headers) is not None:
        raise ValueError("Versioned image already exists and cannot be overwritten")


def image_labels(image, document, headers):
    if not isinstance(document, dict):
        raise ValueError("Registry returned an invalid image manifest")
    if "manifests" in document:
        images = [item for item in document["manifests"]
                  if item.get("platform", {}).get("os") != "unknown"]
        if not images:
            raise ValueError("Latest image has no runtime manifest")
        labels = [image_labels(image, manifest(image, item["digest"], headers), headers) for item in images]
        if any(item != labels[0] for item in labels):
            raise ValueError("Latest image platforms have inconsistent release labels")
        return labels[0]
    config = get_json("https://ghcr.io/v2/" + image.removeprefix("ghcr.io/")
                      + "/blobs/" + document["config"]["digest"], headers)
    labels = config.get("config", {}).get("Labels", {})
    return {key: labels.get(key) for key in (
        "org.opencontainers.image.version", "io.flatnotes.edition", "org.opencontainers.image.revision",
    )}


def current_release_version(info, headers):
    current = manifest(info["image"], "latest", headers)
    if current is None:
        return None
    labels = image_labels(info["image"], current, headers)
    edition = labels["io.flatnotes.edition"]
    if edition != info["edition"] and not (edition is None and info["edition"] == "singleuser"):
        raise ValueError("Latest image belongs to a different or unknown edition")
    previous = (labels["org.opencontainers.image.version"] or "").removeprefix("v")
    if not VERSION.fullmatch(previous):
        raise ValueError("Latest image has no reliable release version; refusing promotion")
    return previous


def promotion_state(info, version, headers):
    if not VERSION.fullmatch(version):
        raise ValueError("Invalid release version")
    previous = current_release_version(info, headers)
    promote = previous is None or tuple(map(int, version.split("."))) > tuple(map(int, previous.split(".")))
    return {"promote": str(promote).lower(), "current_version": previous or ""}


def should_promote(info, version, headers):
    return promotion_state(info, version, headers)["promote"] == "true"


def require_new_release(repository, tag, token):
    result = get_json("https://api.github.com/repos/" + repository + "/releases/tags/" + quote(tag, safe=""), {
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }, missing_ok=True)
    if result is not None:
        raise ValueError("GitHub release already exists and cannot be overwritten")


def emit(values):
    lines = []
    for key, value in values.items():
        value = str(value)
        if "\n" in value:
            lines.append(key + "<<EDITION_OUTPUT\n" + value + "\nEDITION_OUTPUT")
        else:
            lines.append(key + "=" + value)
    output = "\n".join(lines) + "\n"
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as target:
            target.write(output)
    print(output, end="")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("info", "build", "release", "check-head", "check-build-image", "check-new-image", "check-latest", "check-new-release"))
    command = parser.parse_args().command
    env = os.environ
    info = edition_info((ROOT / ".github/edition").read_text().strip(), env["GITHUB_REPOSITORY"])
    if command == "info":
        emit(info)
    elif command == "build":
        emit(validate_build(info, env["GITHUB_EVENT_NAME"], env["GITHUB_REF_TYPE"], env["GITHUB_REF_NAME"], env["GITHUB_SHA"],
                            env.get("GITHUB_BASE_REF", ""), env.get("GITHUB_HEAD_REF", ""), env.get("CUSTOM_TAG", "")))
    elif command == "release":
        emit(validate_release_checkout(info, env))
    elif command == "check-head":
        emit({"current": str(is_current_head(env["GITHUB_REF_NAME"], env["GITHUB_SHA"])).lower()})
    elif command == "check-new-release":
        require_new_release(env["GITHUB_REPOSITORY"], env["GITHUB_REF_NAME"], env["GH_TOKEN"])
    else:
        # Publication preflights need the same grant as a first push to a new package.
        headers = registry_auth(info["image"], env["GITHUB_ACTOR"], env["GH_TOKEN"],
                                push=command in ("check-build-image", "check-new-image"))
        if command == "check-new-image":
            require_new_image(info["image"], env["RELEASE_VERSION"], headers)
        elif command == "check-build-image":
            emit(existing_build(info, env["GITHUB_SHA"], headers))
        else:
            emit(promotion_state(info, env["RELEASE_VERSION"], headers))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        print("::error::" + str(error), file=sys.stderr)
        sys.exit(1)
