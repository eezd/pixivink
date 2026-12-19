"""仅在 Gitea 发布已冻结的稳定版。历史版本复用 PyPI 原件。"""

import json
import os
from pathlib import Path
import sys
import urllib.request
import uuid

from build_sdk import build
from delivery import (
    BUILD,
    COMPLETE,
    HISTORY,
    MAX_BYTES,
    TAG_PATTERN,
    NoRedirect,
    encode,
    filenames,
    historical_manifest,
    metadata,
    notes,
    releases,
    require,
    session,
    sha256,
    validate_release,
    verify_originals,
)
from versions import (
    CHECKS,
    hashes,
    read_manifest,
    validate_manifest,
    verified_files,
    verify_context,
    version_number,
)


def fetch_originals(directory, manifest):
    opener = urllib.request.build_opener(NoRedirect)
    version = manifest["version"][1:]
    with opener.open(
        f"https://pypi.org/pypi/pixivink/{version}/json", timeout=30
    ) as response:
        files = json.load(response)["urls"]
    expected = manifest["files"]
    require(
        len(files) == len(expected)
        and {f["filename"] for f in files} == expected.keys(),
        "PyPI 原件清单有变化",
    )
    for item in files:
        name = item["filename"]
        require(
            item["digests"]["sha256"] == expected[name]
            and not item["yanked"]
            and item["url"].startswith("https://files.pythonhosted.org/packages/"),
            "PyPI 来源或摘要不符",
        )
        with opener.open(item["url"], timeout=30) as response:
            data = response.read(MAX_BYTES + 1)
        require(
            len(data) <= MAX_BYTES and sha256(data) == expected[name],
            "下载的 PyPI 附件不符",
        )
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


def confirm_tag(source, manifest):
    tag = manifest["version"]
    current = source.json("/tags/" + tag, "检查版本标签")
    require(
        current["name"] == tag and current["commit"]["sha"] == manifest["source_sha"],
        "标签指向不同提交",
    )


def previous_tag(source, snapshot, records, info, directory):
    candidates = []
    for tag, record in records.items():
        if record["draft"] or record["prerelease"] or tag == info["version"]:
            continue
        require(TAG_PATTERN.fullmatch(tag), "未知正式版本，停止选择基线")
        path = directory / tag
        path.mkdir()
        manifest = read_manifest(source, record, snapshot, path)
        verified_files(source, record, snapshot, path, manifest)
        require(
            snapshot.ancestor(manifest["source_sha"], info["source_sha"])
            and version_number(tag) < version_number(info["version"]),
            "来源或版本未在已发布基线上前进",
        )
        candidates.append(tag)
    return max(candidates, key=version_number, default=None)


def verify_recovery(source, manifest):
    # 历史原件由控制代码固定。新构建还必须得到旧运行中独立保存的原始输入证明。
    if manifest["version"] in HISTORY:
        return
    run = manifest["release_run_id"]
    attempt = manifest["release_run_attempt"]
    route = f"/actions/runs/{run}"
    prior = source.json(route, "核验原发布任务")
    require(
        prior["id"] == run
        and prior["event"] == "workflow_dispatch"
        and prior["path"] == "release.yml@refs/heads/main"
        and prior["head_sha"] == manifest["control_sha"]
        and prior["head_branch"] == "main"
        and (
            prior["run_attempt"] > attempt
            or (prior["run_attempt"] == attempt and prior["status"] == "completed")
        ),
        "原发布任务仍在执行或身份不符",
    )
    jobs = source.json(f"{route}/attempts/{attempt}/jobs", "核验原发布作业")["jobs"]
    require(
        len(jobs) == 1 and jobs[0]["status"] == "completed",
        "原作业未结束或无法唯一定位",
    )
    job = jobs[0]["id"]
    with source.open(
        source.root + f"/actions/jobs/{job}/logs", "核验原始输入"
    ) as response:
        lines = response.read(16 * 1024 * 1024 + 1)
    require(len(lines) <= 16 * 1024 * 1024, "原作业日志超限")
    marker = b"PIXIVINK_SOURCE_V2 "
    evidence = [
        json.loads(line.split(marker, 1)[1])
        for line in lines.splitlines()
        if marker in line
    ]
    original = {
        k: v
        for k, v in manifest.items()
        if k not in ("files", "format", "previous_tag", "checks")
    }
    require(evidence == [original], "原始解析记录与发行清单不一致")


def publish(source, snapshot, directory, manifest, record):
    tag, sha = manifest["version"], manifest["source_sha"]
    validate_manifest(manifest, tag, snapshot)
    verify_originals(directory, snapshot, manifest)
    expected = hashes(manifest)
    for name, data in metadata(manifest).items():
        (directory / name).write_bytes(data)
    ref = "refs/tags/" + tag
    title = "PixivInk " + tag[1:]
    if ref in snapshot.refs:
        require(snapshot.commit(ref) == sha, "现有标签对应其他提交")
    else:
        require(record is None, "已有同名版本但缺少标签")
        source.json(
            "/tags",
            "创建固定版本标签",
            method="POST",
            payload={"tag_name": tag, "target": sha, "message": title},
        )
    confirm_tag(source, manifest)
    if record is None:
        require(tag not in releases(source), "同名版本已出现")
        record = source.json(
            "/releases",
            "创建 Gitea 草稿",
            method="POST",
            payload={
                "tag_name": tag,
                "target_commitish": sha,
                "name": title,
                "body": notes(manifest),
                "draft": True,
                "prerelease": False,
            },
        )
        require(record["draft"] is True, "创建草稿失败")
    assets = validate_release(record, manifest)
    draft = record["draft"]
    release_id = record["id"]
    path = f"/releases/{release_id}"
    ids = {name: item["id"] for name, item in assets.items()}
    require(ids.keys() <= expected.keys(), "存在未知附件")
    if draft:
        require(COMPLETE not in ids, "草稿不应带有完成记录")
    else:
        require(
            ids.keys() == expected.keys() - {COMPLETE},
            "正式版本已有完成证明或原件不完整",
        )

    def recheck(verify=False):
        current = source.json(path, "核对 Gitea 发布记录")
        observed = validate_release(current, manifest)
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
        for name in [BUILD, *sorted(expected.keys() - {BUILD, COMPLETE})]:
            if name not in ids:
                recheck()
                ids[name] = upload(source, release_id, directory / name)
        recheck(True)
        confirm_tag(source, manifest)
        result = source.json(
            path, "发布已核验的草稿", method="PATCH", payload={"draft": False}
        )
        require(result["id"] == release_id and result["draft"] is False, "发布状态不明")
        draft = False
    confirm_tag(source, manifest)
    recheck(True)
    ids[COMPLETE] = upload(source, release_id, directory / COMPLETE)
    confirm_tag(source, manifest)
    return recheck(True)["html_url"]


def deliver(source, snapshot, directory, info):
    verify_context(info, snapshot)
    sha, tag = info["source_sha"], info["version"]
    records = releases(source)
    record = records.get(tag)
    if tag in HISTORY:
        require(HISTORY[tag][0] == sha, "历史版本必须指定原始提交 SHA")
    prior = None
    if record is not None:
        require(
            record["target_commitish"] == sha and not record["prerelease"],
            "同名版本的来源或发布类型冲突",
        )
        assets = {a["name"] for a in record["assets"] or []}
        if assets or not record["draft"]:
            prior = read_manifest(source, record, snapshot, directory)
            if not record["draft"]:
                verified_files(
                    source,
                    record,
                    snapshot,
                    directory,
                    prior,
                    allow_missing_proof=COMPLETE not in assets,
                )
                confirm_tag(source, prior)
                if COMPLETE in assets:
                    return record["html_url"]
            verify_recovery(source, prior)
            if not record["draft"]:
                return publish(source, snapshot, directory, prior, record)
    if tag in HISTORY:
        manifest = historical_manifest(tag)
        fetch_originals(directory, manifest)
    else:
        previous = previous_tag(source, snapshot, records, info, directory)
        build(snapshot, info, directory)
        files = {
            name: sha256((directory / name).read_bytes()) for name in filenames(tag)
        }
        manifest = prior or dict(
            info,
            format="pixivink-sdk-v2",
            previous_tag=previous,
            checks=CHECKS,
            files=files,
        )
        require(
            manifest["files"] == files and manifest["previous_tag"] == previous,
            "候选与草稿不符，保留现场",
        )
    return publish(source, snapshot, directory, manifest, record)


def main():
    with session("release") as (directory, source, _, snapshot):
        context = Path(os.environ["RELEASE_CONTEXT"])
        require(
            context == directory.with_suffix(".json") and not context.is_symlink(),
            "任务上下文路径不符",
        )
        info = json.loads(context.read_bytes())
        require(
            info["control_sha"] == os.environ["CONTROL_SHA"]
            and info["release_run_id"] == int(os.environ["CI_RUN_ID"])
            and info["release_run_attempt"] == int(os.environ["CI_RUN_ATTEMPT"]),
            "来源上下文不一致",
        )
        print(
            "Gitea 发布验收完成",
            info["version"],
            info["source_sha"],
            deliver(source, snapshot, directory, info),
        )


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
