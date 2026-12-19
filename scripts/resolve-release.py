"""Resolve manual Actions inputs once, without dispatching another workflow."""

import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid

from delivery import HISTORY, package_tag, sha256

API_URL = "https://git.134333.xyz/api/v1"
OWNER = "eezd"
REPO = "pixivink"
SHA = re.compile(r"[0-9a-f]{40}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def normalize_inputs(inputs):
    require(
        isinstance(inputs, dict) and set(inputs) <= {"source_branch", "source_sha"},
        "Unexpected release inputs",
    )
    branch, requested = inputs.get("source_branch", ""), inputs.get("source_sha", "")
    require(
        isinstance(branch, str) and isinstance(requested, str),
        "Release inputs must be strings",
    )
    branch, requested = branch.strip(), requested.strip()
    require(branch and not branch.startswith("-"), "Invalid source branch")
    valid = git("check-ref-format", "refs/heads/" + branch)
    require(valid.returncode == 0, "Invalid source branch")
    require(
        not requested or SHA.fullmatch(requested), "Expected optional full source SHA"
    )
    return {"source_branch": branch, "source_sha": requested}


def git(*args):
    # Use only the trusted checkout's objects. Never pass the Actions Secret to Git.
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    return subprocess.run(
        ["git", "--no-replace-objects", *args], capture_output=True, env=env
    )


def verify_ancestry(sha, head):
    if sha == head:
        return
    require(
        git("cat-file", "-t", sha).stdout == b"commit\n",
        "Source SHA must be a commit in the full control checkout",
    )
    result = git("merge-base", "--is-ancestor", sha, head)
    require(
        result.returncode != 1, "Source SHA is outside the frozen source branch history"
    )
    require(
        result.returncode == 0,
        "Cannot verify frozen history against the full control checkout",
    )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(path, token):
    parsed = urllib.parse.urlsplit(API_URL)
    require(
        parsed.scheme == "https"
        and parsed.hostname
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment,
        "Invalid Gitea API configuration",
    )
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(
        API_URL.rstrip("/") + path,
        headers={
            "Authorization": "token " + token,
            "Accept": "application/json",
            "User-Agent": "git-init-actions-resolver",
        },
    )
    try:
        with opener.open(req, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        code = error.code
        error.close()
        raise ValueError(f"Gitea source lookup failed: HTTP {code}") from None
    except (OSError, urllib.error.URLError):
        raise ValueError("Gitea source lookup failed: network error") from None


def resolve():
    require(
        os.environ.get("CONTROL_REF") == "refs/heads/main",
        "Control workflow must run from main",
    )
    control = os.environ.get("CONTROL_SHA", "")
    run_id = os.environ.get("CI_RUN_ID", "")
    attempt = os.environ.get("CI_RUN_ATTEMPT", "")
    require(
        SHA.fullmatch(control)
        and re.fullmatch("[1-9][0-9]*", run_id)
        and re.fullmatch("[1-9][0-9]*", attempt),
        "Invalid Actions identity",
    )
    inputs = normalize_inputs(
        {
            "source_branch": os.environ.get("SOURCE_BRANCH", ""),
            "source_sha": os.environ.get("SOURCE_SHA", ""),
        }
    )
    require(
        inputs["source_branch"] == "main",
        "Stable Python releases must come from main",
    )
    token = os.environ.get("GITEA_RELEASE_TOKEN")
    require(
        token and token.strip(),
        "Missing Actions Secret RELEASE_TOKEN / GITEA_RELEASE_TOKEN",
    )
    base = (
        "/repos/"
        + urllib.parse.quote(OWNER, safe="")
        + "/"
        + urllib.parse.quote(REPO, safe="")
    )
    branch = request(
        base + "/branches/" + urllib.parse.quote(inputs["source_branch"], safe=""),
        token,
    )
    head = branch["commit"]["id"]
    require(isinstance(head, str) and SHA.fullmatch(head), "Invalid source branch HEAD")
    sha = inputs["source_sha"] or head
    verify_ancestry(sha, head)
    project = git("show", sha + ":pyproject.toml")
    require(project.returncode == 0, "Cannot read pyproject.toml at frozen SHA")
    tag = package_tag(project.stdout)
    commit = request(base + "/git/commits/" + sha, token)
    date = datetime.datetime.fromisoformat(
        commit["commit"]["committer"]["date"].replace("Z", "+00:00")
    )
    require(date.tzinfo is not None, "Source commit date requires timezone")
    version = date.astimezone(datetime.timezone.utc).strftime("%Y%m%d") + "-" + sha[:8]
    tools = Path(__file__).resolve().parent / "candidate"
    pins = dict(
        line.split("==", 1)
        for line in (tools / "current.txt").read_text().splitlines()
        if line
    )
    return {
        "toolchain": {
            "versions": {
                name: pins[name]
                for name in ("poetry-core", "build", "twine", "ruff", "mypy")
            },
            "sha256": {
                name: sha256((tools / name).read_bytes())
                for name in ("Dockerfile", "current.txt", "minimum.txt", "check.py")
            },
        },
        "schema": 1,
        "source_branch": inputs["source_branch"],
        "source_sha": sha,
        "source_branch_head": head,
        "release_inputs": inputs,
        "build_id": version,
        "version": tag,
        "control_sha": control,
        "release_run_id": int(run_id),
        "release_run_attempt": int(attempt),
        "release_request_id": str(uuid.uuid4()),
    }


def main():
    destination = Path(os.environ["RELEASE_CONTEXT"])
    output = Path(os.environ["GITHUB_OUTPUT"])
    context = resolve()
    with destination.open("x") as stream:
        stream.write(json.dumps(context, indent=2) + "\n")
    with output.open("a") as stream:
        for key, value in (
            ("source_sha", context["source_sha"]),
            ("version", context["version"]),
            ("request_id", context["release_request_id"]),
            ("build_sdk", "false" if context["version"] in HISTORY else "true"),
        ):
            stream.write(key + "=" + value + "\n")
    print("PIXIVINK_SOURCE_V2 " + json.dumps(context, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
