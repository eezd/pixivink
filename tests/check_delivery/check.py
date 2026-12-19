"""使用临时 Git 和内存中的发布平台检查 Actions，不连接外部服务。"""

from copy import deepcopy
import importlib
import json
from io import BytesIO
import os
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock
from zipfile import ZipFile

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
d = importlib.import_module("delivery")
release = importlib.import_module("release")
sync = importlib.import_module("sync-github")
resolve = importlib.import_module("resolve-release")
builder = importlib.import_module("build_sdk")
TAG = "v3.16.0"


class Platform:
    def __init__(self):
        self.release = None
        self.tag = None
        self.files = {}
        self.writes = []
        self.enabled = False

    def json(self, path, phase, *, method="GET", payload=None):
        if method != "GET":
            self.writes.append((path, deepcopy(payload)))
        if path == "":
            return dict(
                full_name=d.REPO,
                private=False,
                archived=False,
                permissions={"push": True},
            )
        if path == "/actions/runs/10":
            return dict(
                id=10,
                path="release.yml@refs/heads/main",
                event="workflow_dispatch",
                head_sha=self.sha,
                head_branch="main",
                run_attempt=1,
                status="completed",
            )
        if path == "/actions/runs/10/attempts/1/jobs":
            return {"jobs": [dict(id=18, status="completed")]}
        if path == "/actions/permissions":
            return {"enabled": self.enabled}
        if path == "/tags" and method == "POST":
            self.tag = {
                "name": payload["tag_name"],
                "commit": {"sha": payload["target"]},
            }
            return self.tag
        if path == "/tags/" + TAG:
            return self.tag
        if path == "/releases" and method == "POST":
            self.release = dict(
                payload, id=1, assets=[], html_url="https://example.org/release"
            )
        elif path == "/releases/1" and method == "PATCH":
            self.release.update(payload)
        elif path != "/releases/1" or method != "GET":
            raise AssertionError((method, path))
        return deepcopy(self.release)

    def pages(self, path, phase, *, size_key):
        if path == "/releases":
            return [deepcopy(self.release)] if self.release else []
        if path == "/releases/1/assets":
            return deepcopy(self.release["assets"])
        raise AssertionError(path)

    def upload(self, record, name, path):
        if name in self.files:
            raise AssertionError("duplicate upload")
        self.writes.append((name, self.release["draft"]))
        self.files[name] = path.read_bytes()
        item = dict(id=len(self.files), name=name, state="uploaded", download_count=0)
        self.release["assets"].append(item)
        return item

    def gitea_asset(self, item, path):
        data = self.files[item["name"]]
        if path:
            path.write_bytes(data)
        return d.sha256(data)

    github_asset = gitea_asset


class Delivery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = Platform()
        self.target = Platform()
        self.runtime = d.Runtime(self.root)
        self.runtime.configure_git([])
        origin = self.root / "origin"
        origin.mkdir()
        destination = self.root / "target.git"

        def git(*args):
            return self.runtime.run(["git", *args], "test setup", cwd=origin)

        git("init", "-b", "main")
        git("init", "--bare", str(destination))
        (origin / "pixivink").mkdir()
        name = "pixivink/example.py"
        content = b"# test\n"
        (origin / name).write_bytes(content)
        self.project = b'[tool.poetry]\nname="pixivink"\nversion="3.16.0"\n'
        (origin / "pyproject.toml").write_bytes(self.project)
        git("add", name, "pyproject.toml")
        git(
            "-c",
            "user.email=ci@example.invalid",
            "-c",
            "user.name=Test",
            "commit",
            "-m",
            "fixture",
        )
        with (
            patch.object(d, "GITEA_GIT", str(origin)),
            patch.object(d, "GITHUB_GIT", str(destination)),
        ):
            self.snapshot = d.Snapshot(self.runtime, True)
        self.sha = self.snapshot.head
        wheel, sdist = d.filenames(TAG)
        meta = b"Name: pixivink\nVersion: 3.16.0\n"
        with ZipFile(self.root / wheel, "w") as bundle:
            bundle.writestr(name, content)
            bundle.writestr("pixivink-3.16.0.dist-info/METADATA", meta)
        with tarfile.open(self.root / sdist, "w:gz") as bundle:
            for filename, data in [
                (name, content),
                ("pyproject.toml", self.project),
                ("PKG-INFO", meta),
            ]:
                item = tarfile.TarInfo("pixivink-3.16.0/" + filename)
                item.size = len(data)
                bundle.addfile(item, BytesIO(data))
        self.info = dict(
            schema=1,
            source_branch="main",
            source_sha=self.sha,
            source_branch_head=self.sha,
            control_sha=self.sha,
            release_inputs={"source_sha": "", "source_branch": "main"},
            version=TAG,
            release_run_id=10,
            release_run_attempt=1,
            release_request_id="11111111-2222-4333-8444-555555555555",
        )
        self.source.root = "https://example.org"
        self.source.open = lambda *a: BytesIO(
            b"2026-01-01 PIXIVINK_SOURCE_V2 " + json.dumps(self.info).encode() + b"\n"
        )
        self.source.sha = self.sha

    def publish(self):
        def upload(api, release_id, path):
            return api.upload(api.release, path.name, path)["id"]

        try:
            with (
                patch.object(release, "upload", upload),
                patch.object(release, "build"),
            ):
                release.deliver(self.source, self.snapshot, self.root, self.info)
        finally:
            # 下一次 Actions 会重新 fetch，失败之前创建的标签仍然存在。
            if self.source.tag and "refs/tags/" + TAG not in self.snapshot.refs:
                self.snapshot.git("tag", TAG, self.sha)
                self.snapshot.refs["refs/tags/" + TAG] = self.sha

    def mirror(self):
        with TemporaryDirectory(dir=self.root) as directory:
            sync.sync(Path(directory), self.source, self.target, self.snapshot)

    def test_publish_and_sync_twice(self):
        self.publish()
        self.assertEqual(self.source.writes[-1], (d.COMPLETE, False))
        self.source.release["assets"].reverse()
        self.source.release["assets"][0]["download_count"] += 1
        self.source.writes.clear()
        self.publish()
        self.mirror()
        draft = self.target.writes[0][1]
        self.assertTrue(draft["draft"])
        self.assertIn(
            f"https://github.com/{d.REPO}/blob/{self.sha}/docs/api.md", draft["body"]
        )
        self.assertNotIn("git.134333.xyz", draft["body"])
        self.assertIn("git.134333.xyz", self.source.release["body"])
        self.assertFalse(self.target.release["draft"])
        self.assertEqual(
            self.target.files,
            {n: b for n, b in self.source.files.items() if n != d.COMPLETE},
        )
        self.assertEqual(self.snapshot.target(), self.snapshot.refs)
        self.target.writes.clear()
        self.target.release["body"] = draft["body"].replace("\n", "\r\n")
        self.mirror()
        self.assertEqual(self.source.writes + self.target.writes, [])

    def test_conflicting_source(self):
        with self.assertRaisesRegex(RuntimeError, "Git 文件与 PyPI"):
            self.snapshot.verify_source(
                self.sha,
                {"pixivink/example.py": b"changed", "pyproject.toml": self.project},
            )
        self.info["version"] = "v3.17.0"
        with self.assertRaisesRegex(RuntimeError, "来源或身份"):
            self.publish()
        self.assertEqual(self.source.writes, [])

    def test_no_completion_after_bad_upload(self):
        with patch.object(self.source, "gitea_asset", return_value="invalid"):
            with self.assertRaisesRegex(RuntimeError, "附件内容"):
                self.publish()
        self.assertTrue(self.source.release["draft"])
        self.assertNotIn(d.COMPLETE, self.source.files)
        self.publish()
        self.assertFalse(self.source.release["draft"])
        self.source.release["assets"][0]["id"] += 100
        self.source.files[d.SUMS] = b"changed"
        self.source.writes.clear()
        with self.assertRaisesRegex(RuntimeError, "附件摘要"):
            self.publish()
        self.assertEqual(self.source.writes, [])

    def test_guard_sync_before_push(self):
        self.publish()
        self.target.enabled = True
        with self.assertRaisesRegex(RuntimeError, "Actions"):
            self.mirror()
        self.target.enabled = False
        self.source.files[d.COMPLETE] = b"invalid"
        with self.assertRaisesRegex(RuntimeError, "附件摘要"):
            self.mirror()
        self.assertEqual(self.snapshot.target(), {})
        self.assertEqual(self.target.writes, [])

    def test_conflicts_do_not_overwrite(self):
        self.publish()
        self.mirror()
        self.target.writes.clear()
        self.target.release["body"] = self.source.release["body"]
        with self.assertRaisesRegex(RuntimeError, "正文冲突"):
            self.mirror()
        self.target.release["body"] = sync.github_release_body(
            self.source.release["body"], TAG
        )
        self.target.files[d.BUILD] = b"invalid"
        with self.assertRaisesRegex(RuntimeError, "附件内容"):
            self.mirror()
        self.assertEqual(self.target.writes, [])

    def test_partial_github_draft(self):
        self.publish()
        with patch.object(self.target, "github_asset", return_value="invalid"):
            with self.assertRaisesRegex(RuntimeError, "SHA256"):
                self.mirror()
        self.assertTrue(self.target.release["draft"])
        self.mirror()
        self.assertFalse(self.target.release["draft"])

    def test_resume_missing_proof_requires_independent_evidence(self):
        self.publish()
        self.source.files.pop(d.COMPLETE)
        self.source.release["assets"].pop()
        self.source.writes.clear()
        with patch.object(self.source, "open", return_value=BytesIO(b"no evidence")):
            with self.assertRaisesRegex(RuntimeError, "原始解析记录"):
                self.publish()
        self.assertEqual(self.source.writes, [])
        self.publish()
        self.assertEqual(self.source.writes, [(d.COMPLETE, False)])

    def test_build_failure_creates_nothing(self):
        with patch.object(release, "build", side_effect=RuntimeError("failed")):
            with self.assertRaisesRegex(RuntimeError, "failed"):
                release.deliver(self.source, self.snapshot, self.root, self.info)
        self.assertFalse(self.source.writes)

    def test_branch_or_version_conflict_stops_before_build(self):
        for field, value in [
            ("source_sha", "f" * 40),
            ("source_branch_head", "0" * 40),
            ("control_sha", "0" * 40),
            ("version", "v3.17.0"),
        ]:
            with (
                patch.object(release, "build") as build,
                self.assertRaises(RuntimeError),
            ):
                release.deliver(
                    self.source, self.snapshot, self.root, {**self.info, field: value}
                )
            build.assert_not_called()
        self.assertFalse(self.source.writes)

    def test_multi_version_sync_preflights_every_tag(self):
        self.publish()
        versions = ["v3.14.0", "v3.15.0", TAG]
        records = {v: dict(self.source.release, tag_name=v) for v in reversed(versions)}
        records["v3.17.0"] = dict(self.source.release, draft=True)
        for v in versions[:-1]:
            self.snapshot.git("tag", v, self.sha)
            self.snapshot.refs["refs/tags/" + v] = self.sha
        with (
            patch.object(sync, "releases", return_value=records),
            patch.object(sync, "Version") as factory,
        ):
            entries = [Mock(sha=self.sha) for _ in versions]
            factory.side_effect = entries
            self.mirror()
            self.assertEqual(
                [call.args[0]["tag_name"] for call in factory.call_args_list], versions
            )
            for entry in entries:
                entry.sync.assert_called_once_with(
                    self.target, latest=entry is entries[-1]
                )
        self.assertEqual(self.snapshot.target(), self.snapshot.refs)

    def test_tag_conflict(self):
        self.publish()
        self.source.writes.clear()
        self.source.tag["commit"]["sha"] = "0" * 40
        with self.assertRaisesRegex(RuntimeError, "标签"):
            self.publish()
        with self.assertRaisesRegex(RuntimeError, "TAG"):
            self.snapshot.changes(self.snapshot.refs, {"refs/tags/" + TAG: "0" * 40})
        self.assertFalse(self.source.writes)


class Contracts(unittest.TestCase):
    def test_rewrite_only_the_source_repository(self):
        old = d.GITEA_GIT.removesuffix(".git")
        new = "https://github.com/other/renamed"
        for suffix in (
            "",
            "?a=1#top",
            "/commit/abc",
            "/compare/base...head",
            "/releases/download/v1/file.zip",
        ):
            body = f"[link]({old}{suffix}) {old}-other {old}2 https://example.org/file {new}/src/commit/a/b"
            with patch.object(sync, "GITHUB_GIT", new + ".git"):
                self.assertEqual(
                    sync.github_release_body(body, TAG), body.replace(old, new, 1)
                )
        long_body = sync.github_release_body(old + "\n" + "x" * 126000, "v1/test")
        self.assertLessEqual(len(long_body), 125000)
        self.assertIn("https://github.com/eezd/pixivink/commits/v1%2Ftest", long_body)
        self.assertNotIn(old, long_body)

    def test_candidate_rejects_links_unknown_and_oversized_members(self):
        for name, kind, size in [
            ("other", tarfile.REGTYPE, 1),
            (d.filenames(TAG)[0], tarfile.SYMTYPE, 0),
            (d.filenames(TAG)[0], tarfile.REGTYPE, 3),
        ]:
            data = BytesIO()
            with tarfile.open(fileobj=data, mode="w") as bundle:
                item = tarfile.TarInfo("dist/" + name)
                item.size, item.type = size, kind
                bundle.addfile(item, BytesIO(b"abc"))
            data.seek(0)
            with (
                TemporaryDirectory() as tmp,
                patch.object(builder, "MAX_BYTES", 2),
                self.assertRaisesRegex(RuntimeError, "构建产物"),
            ):
                builder.receive(data, Path(tmp), TAG)

    def test_frozen_version_from_pyproject(self):
        sha = "a" * 40
        values = {
            "CONTROL_REF": "refs/heads/main",
            "CONTROL_SHA": sha,
            "CI_RUN_ID": "12",
            "CI_RUN_ATTEMPT": "1",
            "SOURCE_BRANCH": "main",
            "GITEA_RELEASE_TOKEN": "test",
        }
        for value in ("", sha):
            with (
                patch.dict(os.environ, dict(values, SOURCE_SHA=value), clear=True),
                patch.object(
                    resolve,
                    "request",
                    side_effect=[
                        {"commit": {"id": sha}},
                        {"commit": {"committer": {"date": "2026-01-01T00:00:00Z"}}},
                    ],
                ),
                patch.object(
                    resolve,
                    "git",
                    return_value=Mock(
                        returncode=0,
                        stdout=b'[tool.poetry]\nname="pixivink"\nversion="3.16.0"\n',
                    ),
                ),
            ):
                self.assertEqual(resolve.resolve()["version"], TAG)

    def test_manual_workflows(self):
        for name in ("release", "sync-github", "promote-main"):
            text = (ROOT / ".gitea/workflows" / (name + ".yml")).read_text()
            workflow = yaml.load(text, Loader=yaml.BaseLoader)
            self.assertEqual(list(workflow["on"]), ["workflow_dispatch"])
            self.assertEqual(
                workflow["concurrency"],
                {"group": "pixivink-delivery", "cancel-in-progress": "false"},
            )
            (job,) = workflow["jobs"].values()
            self.assertIn("gitea.ref == 'refs/heads/main'", job["if"])
            self.assertEqual(job["runs-on"], "docker")
            self.assertEqual(
                job["steps"][0]["with"],
                {
                    "ref": "${{ gitea.sha }}",
                    "fetch-depth": "0",
                    "persist-credentials": "false",
                },
            )
            self.assertIn("secrets.RELEASE_TOKEN", text)
            self.assertEqual("secrets.MIRROR_TOKEN" in text, name == "sync-github")
            self.assertIn("always()", job["steps"][-1]["if"])

    def test_authentication_is_scoped_and_cleaned_on_failure(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "pixivink-sync-1-2"
            sha = "1" * 40
            env = dict(
                CONTROL_REF="refs/heads/main",
                CONTROL_SHA=sha,
                CI_RUN_ID="1",
                CI_RUN_ATTEMPT="2",
                RUNNER_TEMP=tmp,
                CI_AUTH_DIR=str(path),
                GITEA_TOKEN="source-fake",
                GITHUB_TOKEN="mirror-fake",
            )
            settings = dict(full_name=d.REPO, private=False, permissions={"push": True})
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(
                    d.API,
                    "json",
                    side_effect=[settings, {"login": "eezd"}, {"login": "eezd"}],
                ),
                patch.object(d, "Snapshot") as snapshot,
                patch.object(d.Runtime, "run") as command,
            ):
                command.return_value.stdout = sha.encode()
                snapshot.return_value.ancestor.return_value = True
                with (
                    self.assertRaisesRegex(RuntimeError, "interrupted"),
                    d.session("sync"),
                ):
                    self.assertEqual(path.stat().st_mode & 0o777, 0o700)
                    for item in path.iterdir():
                        self.assertEqual(item.stat().st_mode & 0o777, 0o600)
                    self.assertNotIn("fake", (path / "gitconfig").read_text())
                    raise RuntimeError("interrupted")
                self.assertFalse(path.exists())

    def test_git_credentials_match_only_configured_urls(self):
        with TemporaryDirectory() as tmp:
            runtime = d.Runtime(Path(tmp))
            runtime.configure_git(
                [
                    ("source", d.GITEA_GIT, "eezd", "sample-one"),
                    ("target", d.GITHUB_GIT, "eezd", "sample-two"),
                ]
            )
            for url, secret in (
                (d.GITEA_GIT, b"sample-one"),
                (d.GITHUB_GIT, b"sample-two"),
                (d.GITHUB_GIT + "-other", None),
            ):
                result = runtime.run(
                    ["git", "credential", "fill"],
                    "test",
                    input=f"url={url}\n\n".encode(),
                    allowed=(0, 128),
                )
                if secret:
                    self.assertIn(b"password=" + secret, result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn(b"password=", result.stdout)

    def test_secret_and_branch_guards(self):
        with TemporaryDirectory() as tmp:
            env = dict(
                CONTROL_REF="refs/heads/main",
                CONTROL_SHA="a" * 40,
                CI_RUN_ID="1",
                CI_RUN_ATTEMPT="1",
                RUNNER_TEMP=tmp,
                SOURCE_BRANCH="main",
            )
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(d.API, "json") as request,
            ):
                for mode, missing in [
                    ("release", "GITEA_RELEASE_TOKEN"),
                    ("sync", "GITHUB_TOKEN"),
                ]:
                    os.environ.update(
                        CI_AUTH_DIR=f"{tmp}/pixivink-{mode}-1-1", GITEA_TOKEN="fake"
                    )
                    with self.assertRaisesRegex(RuntimeError, missing), d.session(mode):
                        self.fail()
                request.assert_not_called()
                os.environ["SOURCE_BRANCH"] = "dev"
                with self.assertRaisesRegex(ValueError, "main"):
                    resolve.resolve()
                os.environ["SOURCE_BRANCH"] = "main"
                os.environ["SOURCE_SHA"] = "deadbeef"
                with self.assertRaisesRegex(ValueError, "SHA"):
                    resolve.resolve()


if __name__ == "__main__":
    unittest.main()
