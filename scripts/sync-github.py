"""从 Gitea 的 main 快照同步已核验的 PixivInk Python 原件。"""

import re
import sys
from delivery import (
    ARTIFACTS,
    COMPLETE,
    GITEA_GIT,
    GITHUB_GIT,
    REPO,
    TAG,
    encode,
    index,
    metadata,
    release_by_tag,
    require,
    session,
    sha256,
    validate_release,
    verify_originals,
)


def github_release_body(body, tag):
    source = GITEA_GIT.removesuffix(".git")
    target = GITHUB_GIT.removesuffix(".git")
    # 按完整仓库地址替换，保留其他项目、第三方链接和原始换行。
    pattern = (
        re.escape(source) + r"""(?=$|[/#?\s<>"'`)\]])(/src/(?:commit|branch|tag)/)?"""
    )
    body = re.sub(pattern, lambda match: target + ("/blob/" if match[1] else ""), body)
    if len(body) <= 125_000:
        return body
    body = body.replace("\r\n", "\n")
    url = f"{target}/commits/{encode(tag)}"
    suffix = (
        "\n\n> These release notes exceed GitHub's 125,000-character limit. "
        f"Browse the [commit history on GitHub]({url}).\n"
    )
    limit = 124_000 - len(suffix)
    boundary = body.rfind("\n", 0, limit)
    return body[: boundary if boundary >= 0 else limit].rstrip() + suffix


class Version:
    def __init__(self, release, directory, source, target, snapshot, target_release):
        self.tag = TAG
        self.sha = snapshot.commit("refs/tags/" + TAG)
        require(
            self.sha and snapshot.ancestor(self.sha, snapshot.head),
            "版本标签不在 main 历史中",
        )
        assets = validate_release(release, self.sha)
        require(not release["draft"], "来源仍是草稿")
        self.title = release["name"]
        self.target_body = github_release_body(release["body"], TAG)
        self.path = directory / TAG
        self.path.mkdir()
        self.hashes = ARTIFACTS.copy()
        self.hashes.update({k: sha256(v) for k, v in metadata(self.sha).items()})
        require(assets.keys() == self.hashes.keys(), "Gitea 正式版本缺少原件或验收记录")
        for name, expected in self.hashes.items():
            require(
                source.gitea_asset(assets[name], self.path / name) == expected,
                "Gitea 附件摘要不符：" + name,
            )
        verify_originals(self.path, snapshot, self.sha)
        del self.hashes[COMPLETE]
        self.target = target_release
        self.asset_ids = {}
        if self.target is not None:
            self.check_release(self.target)
            self.target_path = "/releases/" + str(self.target["id"])
            self.asset_ids = self.read_assets(target, verify_bytes=True)
            require(
                self.target["draft"] or self.asset_ids.keys() == self.hashes.keys(),
                "目标正式版本附件不完整，停止写入",
            )

    def check_release(self, release):
        require(
            release.get("tag_name") == self.tag
            and release.get("name") == self.title
            and isinstance(release.get("body"), str)
            and release["body"].replace("\r\n", "\n")
            == self.target_body.replace("\r\n", "\n")
            and release.get("prerelease") is False
            and type(release.get("draft")) is bool,
            "GitHub 同名 Release 身份、标题或正文冲突",
        )

    def read_assets(self, target, *, verify_bytes):
        assets = index(
            target.pages(
                self.target_path + "/assets", "读取 GitHub 附件", size_key="per_page"
            ),
            "name",
            "GitHub 附件",
        )
        require(assets.keys() <= self.hashes.keys(), "GitHub Release 存在非预期附件")
        for name, asset in assets.items():
            require(
                asset.get("state") == "uploaded"
                and (
                    not verify_bytes
                    or target.github_asset(asset, None) == self.hashes[name]
                ),
                "GitHub 附件内容冲突：" + name,
            )
        return {name: asset["id"] for name, asset in assets.items()}

    def recheck(self, target, *, complete=False):
        release = target.json(self.target_path, "复查 GitHub Release")
        self.check_release(release)
        require(
            release["id"] == self.target["id"]
            and release["draft"] is self.target["draft"],
            "GitHub Release 身份或发布状态已变化：" + self.tag,
        )
        observed = self.read_assets(target, verify_bytes=complete)
        require(
            observed == self.asset_ids
            and (not complete or observed.keys() == self.hashes.keys()),
            "GitHub 附件集合或身份已变化：" + self.tag,
        )

    def sync(self, target):
        if self.target is None:
            current = target.pages(
                "/releases", "复查 GitHub 同名版本", size_key="per_page"
            )
            require(
                not any(item["tag_name"] == self.tag for item in current),
                "GitHub 同名 Release 已出现：" + self.tag,
            )
            self.target = target.json(
                "/releases",
                "创建 GitHub 草稿",
                method="POST",
                payload={
                    "tag_name": self.tag,
                    "target_commitish": self.sha,
                    "name": self.title,
                    "body": self.target_body,
                    "draft": True,
                    "prerelease": False,
                },
            )
            self.check_release(self.target)
            require(self.target["draft"] is True, "GitHub 未返回草稿状态")
            self.target_path = "/releases/" + str(self.target["id"])
        for name in sorted(self.hashes.keys() - self.asset_ids.keys()):
            self.recheck(target)
            asset = target.upload(self.target, name, self.path / name)
            require(
                target.github_asset(asset, None) == self.hashes[name],
                "GitHub 上传后 SHA256 不匹配：" + name,
            )
            self.asset_ids[name] = asset["id"]
            print(f"{self.tag}：已验证附件 {name}", flush=True)
        self.recheck(target)
        if self.target["draft"]:
            self.recheck(target, complete=True)
            published = target.json(
                self.target_path,
                "发布 GitHub 草稿",
                method="PATCH",
                payload={"draft": False, "make_latest": "false"},
            )
            self.check_release(published)
            require(
                published["draft"] is False and published["id"] == self.target["id"],
                "GitHub 未确认正式 Release",
            )
            self.target = published

    def verify_delivery(self, target):
        self.recheck(target, complete=True)
        print(f"{self.tag} GitHub Release 和原始附件均已验收")


def sync(directory, source, target, snapshot):
    settings = target.json("", "读取 GitHub 仓库")
    require(
        settings["full_name"] == REPO
        and settings["private"] is False
        and settings["archived"] is False
        and settings["permissions"]["push"] is True,
        "GitHub 目标、可见性或写权限不符",
    )
    require(
        target.json("/actions/permissions", "核对 GitHub Actions")["enabled"] is False,
        "GitHub Actions 尚未关闭，拒绝写入",
    )
    refs = {"refs/heads/main": snapshot.head}
    dest = snapshot.target()
    release = release_by_tag(source)
    version = None
    if release is not None and not release["draft"] and not release["prerelease"]:
        ref = "refs/tags/" + TAG
        require(ref in snapshot.refs, "Gitea 正式版本缺少标签")
        refs[ref] = snapshot.refs[ref]
        existing = index(
            target.pages("/releases", "读取 GitHub Release", size_key="per_page"),
            "tag_name",
            "GitHub 版本",
        ).get(TAG)
        require(
            existing is None or dest.get(ref) == refs[ref],
            "GitHub 同名版本缺少匹配标签",
        )
        version = Version(release, directory, source, target, snapshot, existing)
    changes = snapshot.changes(refs, dest)
    if changes:
        args = (
            "--atomic",
            "--no-force",
            "--no-mirror",
            "--no-prune",
            "destination",
            *changes,
        )
        snapshot.git("push", "--dry-run", *args, phase="预检 GitHub 推送")
        require(snapshot.target() == dest, "GitHub 引用已发生变化")
        snapshot.git("push", *args, phase="快进同步代码")

    def verify_refs():
        observed = snapshot.target()
        require(
            all(observed.get(ref) == sha for ref, sha in refs.items()),
            "GitHub 引用与冻结快照不符",
        )

    verify_refs()
    if version:
        version.sync(target)
        version.verify_delivery(target)
        verify_refs()
    print("GitHub main 同步完成", snapshot.head)


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 1, "仅允许 Actions 运行")
        with session("sync") as context:
            sync(*context)
    except RuntimeError as error:
        sys.exit(str(error))
    except Exception as error:
        sys.exit("同步中止，请核对已有引用和发布记录。错误类型 " + type(error).__name__)
