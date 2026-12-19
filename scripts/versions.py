"""正式 Python 发行版的来源、附件和完成证明。"""

import json
from pathlib import Path
import re
import uuid
from delivery import (
    BUILD,
    COMPLETE,
    HISTORY,
    SHA,
    TAG_PATTERN,
    filenames,
    historical_manifest,
    index,
    metadata,
    require,
    sha256,
    validate_release,
    verify_originals,
)


CHECKS = [
    "ruff",
    "mypy",
    "delivery",
    "build",
    "twine",
    "python3.8-pydantic1",
    "python3.14-pydantic2",
    "notebooks",
]


def version_number(tag):
    require(TAG_PATTERN.fullmatch(tag), "仅接受正式版本标签")
    return tuple(map(int, tag[1:].split(".")))


def verify_context(info, snapshot):
    sha = info["source_sha"]
    head = info["source_branch_head"]
    inputs = info["release_inputs"]
    require(
        type(info["schema"]) is int
        and info["schema"] == 1
        and info["source_branch"] == "main"
        and SHA.fullmatch(sha)
        and SHA.fullmatch(head)
        and SHA.fullmatch(info["control_sha"])
        and all(
            type(info[key]) is int and info[key] > 0
            for key in ("release_run_id", "release_run_attempt")
        )
        and str(uuid.UUID(info["release_request_id"])) == info["release_request_id"]
        and inputs == {"source_branch": "main", "source_sha": inputs["source_sha"]}
        and isinstance(inputs["source_sha"], str)
        and (inputs["source_sha"] or head) == sha
        and snapshot.ancestor(info["control_sha"], snapshot.head)
        and snapshot.ancestor(sha, head)
        and snapshot.ancestor(head, snapshot.head)
        and snapshot.version(sha) == info["version"],
        "发布来源或身份不一致",
    )


def validate_manifest(manifest, tag, snapshot):
    sha = manifest["source_sha"]
    require(
        manifest["version"] == tag
        and SHA.fullmatch(sha)
        and snapshot.version(sha) == tag,
        "发行清单与来源不一致",
    )
    if tag in HISTORY:
        require(manifest == historical_manifest(tag), "历史发行清单不符")
    else:
        require(
            manifest["format"] == "pixivink-sdk-v2" and manifest["checks"] == CHECKS,
            "不支持的发行记录或缺少验收信息",
        )
        verify_context(manifest, snapshot)
        previous = manifest["previous_tag"]
        if previous is not None:
            require(version_number(previous) < version_number(tag), "版本顺序错误")
            parent = snapshot.commit("refs/tags/" + previous)
            require(parent and snapshot.ancestor(parent, sha), "历史版本不在来源分支中")
        require(
            manifest["files"].keys() == set(filenames(tag))
            and all(
                re.fullmatch("[0-9a-f]{64}", h) for h in manifest["files"].values()
            ),
            "发行件清单不符",
        )


def read_manifest(source, release, snapshot, directory):
    tag = release["tag_name"]
    require(TAG_PATTERN.fullmatch(tag), "不支持的正式标签")
    assets = index(release["assets"] or [], "name", "Gitea 附件")
    require(BUILD in assets, "正式版本缺少发行清单")
    path = Path(directory) / BUILD
    source.gitea_asset(assets[BUILD], path)
    manifest = json.loads(path.read_bytes())
    validate_manifest(manifest, tag, snapshot)
    require(
        snapshot.commit("refs/tags/" + tag) == manifest["source_sha"],
        "版本标签与来源不符",
    )
    validate_release(release, manifest)
    require(path.read_bytes() == metadata(manifest)[BUILD], "发行清单编码或内容异常")
    return manifest


def hashes(manifest):
    return {
        **manifest["files"],
        **{name: sha256(data) for name, data in metadata(manifest).items()},
    }


def verified_files(
    source, release, snapshot, directory, manifest, *, allow_missing_proof=False
):
    assets = validate_release(release, manifest)
    expected = hashes(manifest)
    if allow_missing_proof:
        expected.pop(COMPLETE)
    require(
        not release["draft"] and assets.keys() == expected.keys(),
        "正式版本缺少原件或验收记录",
    )
    for name, digest in expected.items():
        require(
            source.gitea_asset(assets[name], directory / name) == digest,
            "Gitea 附件摘要不符：" + name,
        )
    verify_originals(directory, snapshot, manifest)
    return expected
