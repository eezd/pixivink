"""在 Gitea 上补录已发布的 PixivInk 3.15.0，不构建或上传到 PyPI。"""

import json
import os
from pathlib import Path
import sys
import urllib.request
import uuid

from delivery import (
    ARTIFACTS,
    COMPLETE,
    NoRedirect,
    TAG,
    TITLE,
    encode,
    metadata,
    notes,
    release_by_tag,
    require,
    session,
    sha256,
    validate_release,
    verify_originals,
)


def fetch_originals(directory):
    opener = urllib.request.build_opener(NoRedirect)
    with opener.open(
        "https://pypi.org/pypi/pixivink/3.15.0/json", timeout=30
    ) as response:
        files = json.load(response)["urls"]
    require(
        len(files) == len(ARTIFACTS)
        and {f["filename"] for f in files} == ARTIFACTS.keys(),
        "PyPI 原件清单有变化",
    )
    for item in files:
        name = item["filename"]
        require(
            item["digests"]["sha256"] == ARTIFACTS[name]
            and not item["yanked"]
            and item["url"].startswith("https://files.pythonhosted.org/packages/"),
            "PyPI 来源或摘要不符",
        )
        with opener.open(item["url"], timeout=30) as response:
            data = response.read(2**20)
        require(sha256(data) == ARTIFACTS[name], "下载的 PyPI 附件不符")
        (directory / name).write_bytes(data)


def upload(source, release_id, path):
    boundary = uuid.uuid4().hex
    data = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="{path.name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
        + path.read_bytes()
        + f"\r\n--{boundary}--\r\n".encode()
    )
    url = f"{source.root}/releases/{release_id}/assets?name={encode(path.name)}"
    with source.open(
        url,
        "上传 Gitea 附件",
        method="POST",
        data=data,
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
    ) as response:
        asset = json.load(response)
    require(
        asset["name"] == path.name and asset["size"] == path.stat().st_size,
        "上传附件身份不符",
    )
    return asset["id"]


def confirm_tag(source, sha):
    tag = source.json("/tags/" + TAG, "检查版本标签")
    require(tag["name"] == TAG and tag["commit"]["sha"] == sha, "标签指向不同提交")


def publish(source, snapshot, directory, sha):
    verify_originals(directory, snapshot, sha)
    expected = ARTIFACTS.copy()
    for name, data in metadata(sha).items():
        (directory / name).write_bytes(data)
        expected[name] = sha256(data)
    release = release_by_tag(source)
    ref = "refs/tags/" + TAG
    if ref in snapshot.refs:
        require(snapshot.commit(ref) == sha, "现有标签对应其他提交")
    else:
        require(release is None, "已有同名版本但缺少标签")
        source.json(
            "/tags",
            "创建固定版本标签",
            method="POST",
            payload={"tag_name": TAG, "target": sha, "message": TITLE},
        )
    confirm_tag(source, sha)
    if release is None:
        require(release_by_tag(source) is None, "同名版本已出现")
        release = source.json(
            "/releases",
            "创建 Gitea 草稿",
            method="POST",
            payload={
                "tag_name": TAG,
                "target_commitish": sha,
                "name": TITLE,
                "body": notes(sha),
                "draft": True,
                "prerelease": False,
            },
        )
        require(release["draft"] is True, "创建草稿失败")
    assets = validate_release(release, sha)
    draft = release["draft"]
    release_id = release["id"]
    path = f"/releases/{release_id}"
    ids = {name: item["id"] for name, item in assets.items()}
    require(ids.keys() <= expected.keys(), "存在未知附件")
    if not draft:
        require(ids.keys() == expected.keys(), "已发布版本缺少验收证据，保留现场")
    else:
        require(COMPLETE not in ids, "草稿不应带有完成记录")

    def recheck(verify=False):
        current = source.json(path, "核对 Gitea 发布记录")
        observed = validate_release(current, sha)
        require(
            current["id"] == release_id
            and current["draft"] is draft
            and {k: v["id"] for k, v in observed.items()} == ids,
            "发布记录或附件发生并发变化",
        )
        if verify:
            for name, item in observed.items():
                require(
                    source.gitea_asset(item, None) == expected[name],
                    "Gitea 附件内容不符：" + name,
                )
        return current

    recheck(True)
    if draft:
        for name in sorted(expected.keys() - ids.keys() - {COMPLETE}):
            recheck()
            ids[name] = upload(source, release_id, directory / name)
        recheck(True)
        confirm_tag(source, sha)
        result = source.json(
            path, "发布已核验的草稿", method="PATCH", payload={"draft": False}
        )
        require(result["id"] == release_id and result["draft"] is False, "发布状态不明")
        draft = False
        recheck(True)
        ids[COMPLETE] = upload(source, release_id, directory / COMPLETE)
    confirm_tag(source, sha)
    return recheck(True)["html_url"]


def main():
    with session("release") as (directory, source, _, snapshot):
        context = Path(os.environ["RELEASE_CONTEXT"])
        require(
            context == directory.with_suffix(".json") and not context.is_symlink(),
            "任务上下文路径不符",
        )
        info = json.loads(context.read_bytes())
        sha = info["source_sha"]
        require(
            info["schema"] == 1
            and info["source_branch"] == "main"
            and info["version"] == TAG
            and info["control_sha"] == os.environ["CONTROL_SHA"]
            and info["release_run_id"] == int(os.environ["CI_RUN_ID"])
            and info["release_run_attempt"] == int(os.environ["CI_RUN_ATTEMPT"])
            and info["release_inputs"]["source_branch"] == "main"
            and (info["release_inputs"]["source_sha"] or info["source_branch_head"])
            == sha
            and snapshot.ancestor(sha, info["source_branch_head"])
            and snapshot.ancestor(info["source_branch_head"], snapshot.head),
            "来源上下文不一致",
        )
        fetch_originals(directory)
        print("Gitea 发布验收完成", TAG, sha, publish(source, snapshot, directory, sha))


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 1, "仅允许 Actions 运行")
        main()
    except RuntimeError as error:
        sys.exit(str(error))
    except Exception as error:
        sys.exit(
            "发布中止，请核对现有标签、草稿和附件。错误类型 " + type(error).__name__
        )
