"""PixivInk Actions 共享的受限 API、Git 快照和 Python 原件核验。"""

from contextlib import contextmanager
import tarfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import PurePosixPath
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request


GITEA_API = "https://git.134333.xyz/api/v1"
GITEA_GIT = "https://git.134333.xyz/eezd/pixivink.git"
GITHUB_GIT = "https://github.com/eezd/pixivink.git"
REPO = "eezd/pixivink"
TAG_PATTERN = re.compile(r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
MAX_BYTES = 8 * 1024 * 1024
SHA = re.compile(r"[0-9a-f]{40}")
BUILD = "build.json"
COMPLETE = "release-complete.json"
SUMS = "SHA256SUMS"
# 这两版先在 PyPI 发布。固定对应的原始提交及发行件，不允许从后来的同版本提交重建。
HISTORY = {
    "v3.14.0": (
        "726d5f8925cc53f679257e87cefe579fd8872eb5",
        "4f0874852e3d6ebb64cda137001043f625edbf4d6bf0f50424448a5b4c25e354",
        "311aa8b71541d2f0979dd8e11b7e455e5b3ede28d51c33c28c9c5a0f00954069",
    ),
    "v3.15.0": (
        "89f81ee3bdc8719868ac90e34c2451fea211ce20",
        "6fc74a56ba5fd220d19a2326a1b90ad892f1e8d904488cba7a2398d0700badc1",
        "561035a9374b1156dfc12c38aabe8969549d6a375ef41c410999946a081b96e5",
    ),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def load_token(variable):
    token = os.environ.get(variable, "").strip()
    require(token, f"缺少非空 {variable} Actions Secret")
    return token


def ci_auth_directory(mode):
    require(
        os.environ.get("CONTROL_REF") == "refs/heads/main",
        "控制代码必须来自 refs/heads/main",
    )
    run_id = os.environ.get("CI_RUN_ID", "")
    attempt = os.environ.get("CI_RUN_ATTEMPT", "")
    require(
        re.fullmatch(r"[1-9][0-9]*", run_id) and re.fullmatch(r"[1-9][0-9]*", attempt),
        "CI run ID 和 attempt 必须为正整数",
    )
    runner_temp = os.environ.get("RUNNER_TEMP", "")
    value = os.environ.get("CI_AUTH_DIR", "")
    require(runner_temp and value, "缺少 RUNNER_TEMP 或 CI_AUTH_DIR")
    parent = Path(runner_temp).resolve()
    path = Path(value)
    # 只接受 run/attempt 专属的直接子目录；不复用既有目录或跟随符号链接。
    require(
        path.is_absolute()
        and path.resolve() == parent / f"pixivink-{mode}-{run_id}-{attempt}"
        and path.parent.resolve() == parent
        and not os.path.lexists(path),
        "CI_AUTH_DIR 不属于本次 run/attempt",
    )
    require(parent.is_dir(), "RUNNER_TEMP 必须为现有目录")
    return path


def encode(value):
    return urllib.parse.quote(value, safe="")


def authority(url):
    parsed = urllib.parse.urlsplit(url)
    require(
        parsed.scheme == "https"
        and parsed.hostname
        and parsed.username is None
        and parsed.password is None,
        "API 或下载地址必须是无凭据的 HTTPS 地址",
    )
    return parsed.netloc


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class API:
    def __init__(self, root, authorization, download_hosts=()):
        self.root = root
        self.host = authority(root)
        self.auth = authorization
        self.download_hosts = download_hosts
        self.opener = urllib.request.build_opener(NoRedirect)

    def open(
        self, url, phase, *, method="GET", data=None, headers=None, download=False
    ):
        headers = {
            "Authorization": self.auth,
            "User-Agent": "git-init-manual-sync",
            "Accept": "application/json",
            **(headers or {}),
        }
        require(
            authority(url) == self.host
            or (
                method == "POST"
                and self.host == "api.github.com"
                and authority(url) == "uploads.github.com"
            ),
            phase + "：拒绝向非预期站点发送凭据",
        )
        for _ in range(4):
            request = urllib.request.Request(
                url, data=data, headers=headers, method=method
            )
            try:
                return self.opener.open(request, timeout=60)
            except urllib.error.HTTPError as err:
                code, location = err.code, err.headers.get("Location")
                err.close()
                if download and code in (301, 302, 303, 307, 308) and location:
                    url = urllib.parse.urljoin(url, location)
                    require(
                        authority(url) in (self.host, *self.download_hosts),
                        phase + "：拒绝未批准的下载跳转",
                    )
                    headers.pop("Authorization", None)
                    continue
                raise RuntimeError(f"{phase}失败：HTTP {code}；未自动重试") from None
            except (OSError, urllib.error.URLError):
                raise RuntimeError(f"{phase}失败：网络或超时错误；未自动重试") from None
        raise RuntimeError(phase + "：下载跳转过多")

    def json(self, path, phase, *, method="GET", payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else None
        with self.open(
            self.root + path, phase, method=method, data=data, headers=headers
        ) as response:
            return json.load(response)

    def pages(self, path, phase, *, size_key):
        items = []
        ids = set()
        expected = None
        page = 1
        while True:
            url = f"{self.root}{path}?{size_key}=50&page={page}"
            with self.open(url, phase) as response:
                batch = json.load(response)
                link = response.headers.get("Link", "")
                total = response.headers.get("X-Total-Count")
            if total is not None:
                require(
                    total.isdecimal() and (expected is None or expected == int(total)),
                    phase + "：分页总数变化",
                )
                expected = int(total)
            require(isinstance(batch, list), phase + "：分页结果不是列表")
            if not batch:
                require(
                    'rel="next"' not in link
                    and (expected is None or len(items) == expected),
                    phase + "：分页结果不完整",
                )
                return items
            for item in batch:
                entry_id = item["id"]
                require(
                    type(entry_id) is int and entry_id > 0 and entry_id not in ids,
                    phase + "：分页 ID 无效或重复",
                )
                ids.add(entry_id)
                items.append(item)
            if expected is not None:
                require(
                    len(items) <= expected
                    and (len(items) < expected or 'rel="next"' not in link),
                    phase + "：分页结果与总数冲突",
                )
                if len(items) == expected:
                    return items
            page += 1

    def gitea_asset(self, asset, path):
        url = urllib.parse.urljoin(self.root + "/", asset["browser_download_url"])
        return self.download(url, path, "下载 Gitea 附件")

    def github_asset(self, asset, path):
        return self.download(
            f"{self.root}/releases/assets/{asset['id']}", path, "下载 GitHub 附件"
        )

    def download(self, url, path, phase):
        with self.open(
            url, phase, headers={"Accept": "application/octet-stream"}, download=True
        ) as response:
            content = response.read(MAX_BYTES + 1)
        require(len(content) <= MAX_BYTES, phase + "：超出附件大小上限")
        if path is not None:
            path.write_bytes(content)
        return sha256(content)

    def upload(self, release, name, path):
        url = release["upload_url"].removesuffix("{?name,label}")
        route = f"https://uploads.github.com{urllib.parse.urlsplit(self.root).path}/releases/{release['id']}/assets"
        require(url.lower() == route.lower(), "GitHub 附件上传地址不属于目标 Release")
        headers = {
            "Content-Type": "application/octet-stream",
            "Content-Length": str(path.stat().st_size),
        }
        with (
            path.open("rb") as content,
            self.open(
                url + "?name=" + encode(name),
                "上传 GitHub 附件",
                method="POST",
                data=content,
                headers=headers,
            ) as response,
        ):
            asset = json.load(response)
        require(
            asset.get("name") == name
            and asset.get("state") == "uploaded"
            and type(asset.get("id")) is int
            and asset["id"] > 0,
            "GitHub 附件上传响应不完整",
        )
        return asset


def index(items, key, phase):
    result = {}
    for item in items:
        value = item[key]
        require(
            isinstance(value, str) and value and value not in result,
            phase + "：名称无效或重复",
        )
        result[value] = item
    return result


class Runtime:
    def __init__(self, directory):
        self.directory = directory
        self.config = directory / "gitconfig"

    def run(self, args, phase, *, cwd=None, allowed=(0,), input=None):
        # 不继承宿主 HOME、Git 配置、credential helper、askpass 或 API Secret。
        environment = {
            "PATH": os.environ.get("PATH", os.defpath),
            "HOME": str(self.directory),
            "XDG_CONFIG_HOME": str(self.directory),
            "LC_ALL": "C",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_CONFIG_GLOBAL": str(self.config),
        }
        result = subprocess.run(
            args,
            cwd=cwd or self.directory,
            input=input,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment,
        )
        require(
            result.returncode in allowed, f"{phase}失败（退出码 {result.returncode}）"
        )
        return result

    def configure_git(self, credentials):
        config = [
            "[credential]",
            "\thelper =",
            "\tuseHttpPath = true",
            "[http]",
            "\tfollowRedirects = false",
            "[core]",
            "\thooksPath = /dev/null",
            "[init]",
            "\ttemplateDir =",
        ]
        for name, url, login, token in credentials:
            path = self.directory / (name + ".credentials")
            parsed = urllib.parse.urlsplit(url)
            credential = f"https://{encode(login)}:{encode(token)}@{parsed.netloc}{parsed.path}\n"
            self.write_private(path, credential)
            # Git 配置的双引号值接受此处 JSON 使用的转义形式。
            helper = "store --file=" + shlex.quote(str(path))
            config.extend([f'[credential "{url}"]', "\thelper = " + json.dumps(helper)])
        self.write_private(self.config, "\n".join(config) + "\n")

    @staticmethod
    def write_private(path, content):
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(content)


class Snapshot:
    def __init__(self, runtime, sync):
        self.runtime = runtime
        self.directory = runtime.directory / "snapshot.git"
        self.git("init", "--bare", str(self.directory))
        self.git("remote", "add", "source", GITEA_GIT)
        if sync:
            self.git("remote", "add", "destination", GITHUB_GIT)
        self.git(
            "fetch",
            "--no-tags",
            "source",
            "refs/heads/main:refs/heads/main",
            "refs/tags/*:refs/tags/*",
        )
        self.refs = self.parse(
            self.git(
                "for-each-ref",
                "--format=%(objectname)%09%(refname)",
                "refs/heads",
                "refs/tags",
            ).stdout
        )
        self.head = self.refs["refs/heads/main"]

    def git(self, *args, phase="读取 Git 快照", allowed=(0,)):
        # 不执行宿主全局钩子；所有 GitHub 写入均在显式同步阶段执行。
        cwd = self.directory if self.directory.exists() else self.directory.parent
        return self.runtime.run(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "push.followTags=false",
                "-c",
                "push.pushOption=",
                *args,
            ],
            phase,
            cwd=cwd,
            allowed=allowed,
        )

    @staticmethod
    def parse(output):
        refs = {}
        for line in output.decode().splitlines():
            sha, ref = line.split("\t", 1)
            require(
                SHA.fullmatch(sha)
                and ref.startswith(("refs/heads/", "refs/tags/"))
                and ref not in refs,
                "Git 返回无效或重复的引用",
            )
            refs[ref] = sha
        return refs

    def target(self):
        return self.parse(
            self.git(
                "ls-remote",
                "--refs",
                "--heads",
                "--tags",
                "destination",
                phase="读取 GitHub 引用",
            ).stdout
        )

    def commit(self, ref):
        result = self.git(
            "rev-parse", "--verify", "--quiet", ref + "^{commit}", allowed=(0, 1)
        )
        return result.stdout.decode().strip() if result.returncode == 0 else None

    def ancestor(self, older, newer):
        result = self.git("cat-file", "-t", older, allowed=(0, 128))
        if result.stdout != b"commit\n":
            return False
        return (
            self.git(
                "merge-base", "--is-ancestor", older, newer, allowed=(0, 1)
            ).returncode
            == 0
        )

    def changes(self, refs, target):
        changes = []
        for ref, sha in sorted(refs.items()):
            old = target.get(ref)
            if old == sha:
                continue
            require(
                old is None
                or (ref.startswith("refs/heads/") and self.ancestor(old, sha)),
                f"GitHub 分支分叉或 TAG 冲突：{ref}",
            )
            changes.append(f"{ref}:{ref}")
        return changes

    def version(self, sha):
        require(
            SHA.fullmatch(sha) and self.ancestor(sha, self.head),
            "发布来源不在 main 历史中",
        )
        return package_tag(self.git("show", sha + ":pyproject.toml").stdout)

    def verify_source(self, sha, paths):
        require(
            SHA.fullmatch(sha) and self.ancestor(sha, self.head),
            "来源提交不在 main 历史中",
        )
        tree = self.git(
            "ls-tree",
            "-r",
            "-z",
            sha,
            "--",
            "pixivink",
            "README.md",
            "pyproject.toml",
            "docs/api.md",
            "LICENSE",
        ).stdout
        actual = {}
        for entry in tree.rstrip(b"\0").split(b"\0"):
            meta, name = entry.split(b"\t", 1)
            require(
                meta.startswith(b"100644 blob "), "发布源中有非普通文件或可执行文件"
            )
            actual[name.decode()] = meta.split()[2].decode()
        require(actual.keys() == paths.keys(), "Git 文件清单与 PyPI 版本不同")
        for name, oid in actual.items():
            require(
                self.git("cat-file", "blob", oid).stdout == paths[name],
                "Git 文件与 PyPI 不同：" + name,
            )


@contextmanager
def session(mode):
    sync = mode == "sync"
    directory = ci_auth_directory(mode)
    sha = os.environ.get("CONTROL_SHA", "")
    require(SHA.fullmatch(sha), "控制提交 SHA 无效")
    token = load_token("GITEA_TOKEN" if sync else "GITEA_RELEASE_TOKEN")
    mirror = load_token("GITHUB_TOKEN") if sync else None
    source = API(f"{GITEA_API}/repos/{REPO}", "token " + token)
    settings = source.json("", "核对 Gitea 仓库")
    require(
        settings["full_name"] == REPO
        and settings["private"] is False
        and settings["permissions"]["push"] is True,
        "Gitea 仓库或权限不符",
    )
    login = API(GITEA_API, source.auth).json("/user", "核对 Gitea 身份")["login"]
    require(login == "eezd", "Gitea 身份不符")
    credentials = [("source", GITEA_GIT, login, token)]
    target = None
    if sync:
        target = API(
            "https://api.github.com/repos/" + REPO,
            "Bearer " + mirror,
            ("release-assets.githubusercontent.com", "objects.githubusercontent.com"),
        )
        owner = API("https://api.github.com", target.auth).json(
            "/user", "核对 GitHub 身份"
        )["login"]
        require(owner == "eezd", "GitHub 身份不符")
        credentials.append(("destination", GITHUB_GIT, owner, mirror))
    directory.mkdir(mode=0o700)
    try:
        runtime = Runtime(directory)
        head = (
            runtime.run(["git", "rev-parse", "HEAD"], "校验控制提交", cwd=Path.cwd())
            .stdout.decode()
            .strip()
        )
        require(head == sha, "控制提交与工作区不一致")
        runtime.configure_git(credentials)
        snapshot = Snapshot(runtime, sync)
        require(snapshot.ancestor(sha, snapshot.head), "控制提交已脱离 main")
        yield directory, source, target, snapshot
    finally:
        shutil.rmtree(directory)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def package_tag(data):
    project = tomllib.loads(data.decode())["tool"]["poetry"]
    tag = "v" + project["version"]
    require(
        project["name"] == "pixivink" and TAG_PATTERN.fullmatch(tag),
        "只接受 PixivInk 正式版本 x.y.z",
    )
    return tag


def filenames(tag):
    require(TAG_PATTERN.fullmatch(tag), "版本号无效")
    base = "pixivink-" + tag[1:]
    return base + "-py3-none-any.whl", base + ".tar.gz"


def historical_manifest(tag):
    sha, wheel, sdist = HISTORY[tag]
    return {
        "format": "pixivink-pypi-v1",
        "version": tag,
        "source_branch": "main",
        "source_sha": sha,
        "files": dict(zip(filenames(tag), (wheel, sdist))),
    }


def check_package(data, tag):
    info = BytesParser().parsebytes(data, headersonly=True)
    require(
        info["Name"] == "pixivink" and info["Version"] == tag[1:],
        "发行件名称或版本不符",
    )


def verify_originals(directory, snapshot, manifest):
    tag, sha = manifest["version"], manifest["source_sha"]
    require(snapshot.version(sha) == tag, "Git 版本号不匹配")
    wheel, sdist = filenames(tag)
    for name in (wheel, sdist):
        path = directory / name
        require(
            path.stat().st_size <= MAX_BYTES
            and sha256(path.read_bytes()) == manifest["files"][name],
            "原件摘要不符：" + name,
        )
    # 不解压到磁盘，只接受本项目约定的模块、元数据和源码路径。
    modules, files = {}, {}
    prefix = "pixivink-" + tag[1:]
    total = 0
    with zipfile.ZipFile(directory / wheel) as bundle:
        seen = set()
        for entry in bundle.infolist():
            name = entry.filename
            total += entry.file_size
            require(
                total <= MAX_BYTES * 4
                and name not in seen
                and ".." not in PurePosixPath(name).parts
                and name.startswith(("pixivink/", prefix + ".dist-info/"))
                and (entry.external_attr >> 16) & 0o170000 in (0, 0o100000),
                "wheel 成员异常",
            )
            seen.add(name)
            if name.startswith("pixivink/"):
                modules[name] = bundle.read(entry)
        check_package(bundle.read(prefix + ".dist-info/METADATA"), tag)
    with tarfile.open(directory / sdist, "r:gz") as bundle:
        for item in bundle:
            total += item.size
            name = item.name.removeprefix(prefix + "/")
            require(
                item.isfile()
                and name != item.name
                and name not in files
                and total <= MAX_BYTES * 8,
                "源码包成员异常",
            )
            files[name] = bundle.extractfile(item).read()
    check_package(files.pop("PKG-INFO"), tag)
    require(
        modules
        and modules
        == {n: data for n, data in files.items() if n.startswith("pixivink/")},
        "wheel 与源码包不匹配",
    )
    snapshot.verify_source(sha, files)


def metadata(manifest):
    tag, sha = manifest["version"], manifest["source_sha"]

    def encoded(data):
        return (json.dumps(data, sort_keys=True) + "\n").encode()

    build = encoded(manifest)
    return {
        SUMS: "".join(
            f"{digest}  {name}\n" for name, digest in sorted(manifest["files"].items())
        ).encode(),
        BUILD: build,
        COMPLETE: encoded(
            {"version": tag, "source_sha": sha, "build_sha256": sha256(build)}
        ),
    }


def notes(manifest):
    url = GITEA_GIT.removesuffix(".git")
    tag, sha = manifest["version"], manifest["source_sha"]
    if tag == "v3.14.0":
        return (
            f"PixivInk 3.14.0 improves API compatibility, downloads and notebook examples.\n\n"
            f"[Source commit]({url}/commit/{sha}) · [PyPI](https://pypi.org/project/pixivink/3.14.0/)\n\n"
            "The wheel and source archive are the original PyPI distributions."
        )
    if tag != "v3.15.0":
        previous = manifest["previous_tag"]
        changes = (
            f" · [Changes since {previous}]({url}/compare/{previous}...{sha})"
            if previous
            else ""
        )
        return (
            f"PixivInk {tag[1:]} · Python SDK\n\n[Source commit]({url}/commit/{sha}){changes} · "
            f"[API reference]({url}/src/commit/{sha}/docs/api.md)\n\n"
            f"Install the wheel with `python -m pip install {filenames(tag)[0]}`."
        )
    return (
        "PixivInk 3.15.0 adds advanced search, automatic pagination, an asyncio client, "
        "batch downloads and local novel parsing.\n\n"
        "**Compatibility:** The obsolete `showcase_article()` endpoint has been removed. "
        "`spotlight_articles()` still returns the article list.\n\n"
        f"[Source commit]({url}/commit/{sha}) · "
        f"[Changes since 3.14.0]({url}/compare/726d5f8925cc53f679257e87cefe579fd8872eb5...{sha}) · "
        f"[API reference]({url}/src/commit/{sha}/docs/api.md) · "
        "[PyPI](https://pypi.org/project/pixivink/3.15.0/)\n\n"
        "The wheel and source archive are the original PyPI distributions."
    )


def releases(api):
    return index(
        api.pages("/releases", "读取 Gitea 发布记录", size_key="limit"),
        "tag_name",
        "Gitea 版本",
    )


def validate_release(release, manifest):
    tag = manifest["version"]
    require(
        release["tag_name"] == tag
        and release["target_commitish"] == manifest["source_sha"]
        and release["name"] == "PixivInk " + tag[1:]
        and release["body"].replace("\r\n", "\n") == notes(manifest)
        and release["prerelease"] is False
        and type(release["draft"]) is bool
        and type(release["id"]) is int
        and release["id"] > 0,
        "Gitea 同名版本身份、来源或正文冲突",
    )
    return index(release["assets"] or [], "name", "Gitea 附件")
