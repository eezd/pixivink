"""在独立、非特权、断网容器中构建并验收 Python SDK。"""

from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tempfile

from delivery import MAX_BYTES, filenames, require


def identity():
    parts = [os.environ[k] for k in ("CI_RUN_ID", "CI_RUN_ATTEMPT")]
    require(all(re.fullmatch("[1-9][0-9]*", p) for p in parts), "运行身份无效")
    return "pixivink-release-" + "-".join(parts)


def docker_environment():
    # 只保留连接本次任务 Docker daemon 所需的非业务环境。
    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "DOCKER_CONFIG",
            "DOCKER_HOST",
            "DOCKER_TLS_VERIFY",
            "DOCKER_CERT_PATH",
        )
        if k in os.environ
    }
    require(env.get("DOCKER_CONFIG"), "缺少独立 Docker 配置目录")
    return env


def docker(*args, **kwargs):
    return subprocess.run(
        ["docker", *args], check=True, env=docker_environment(), **kwargs
    )


def cleanup():
    name = identity()
    for kind, ref in [("container", name), ("image", name + ":tools")]:
        result = docker(
            kind,
            "ls",
            "-aq",
            "--filter",
            "label=xyz.134333.pixivink=" + name,
            "--filter",
            ("name=^/" + name + "$" if kind == "container" else "reference=" + ref),
            stdout=subprocess.PIPE,
        )
        if result.stdout.strip():
            docker(kind, "rm", *(["-fv"] if kind == "container" else []), ref)


def receive(stream, directory, tag):
    remaining = set(filenames(tag))
    with tarfile.open(fileobj=stream, mode="r|") as bundle:
        for member in bundle:
            if member.isdir() and member.name == "dist":
                continue
            path = PurePosixPath(member.name)
            require(
                member.isfile()
                and member.name == "dist/" + path.name
                and path.name in remaining
                and 0 < member.size <= MAX_BYTES,
                "拒绝意外、重复或超限的构建产物",
            )
            remaining.remove(path.name)
            with (directory / path.name).open("xb") as out:
                out.write(bundle.extractfile(member).read())
    require(not remaining, "候选产物不完整")


def build(snapshot, info, directory):
    name = identity()
    label = "xyz.134333.pixivink=" + name
    tag, sha = info["version"], info["source_sha"]
    source = snapshot.git("archive", "--format=tar", sha).stdout
    epoch = snapshot.git("show", "-s", "--format=%ct", sha).stdout.decode().strip()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for filename in ("Dockerfile", "current.txt", "minimum.txt", "check.py"):
            content = snapshot.git(
                "show", info["control_sha"] + ":scripts/candidate/" + filename
            ).stdout
            (root / filename).write_bytes(content)
        with tempfile.TemporaryFile() as archive:
            with (
                tarfile.open(fileobj=BytesIO(source)) as original,
                tarfile.open(fileobj=archive, mode="w") as target,
            ):
                for item in original:
                    path = PurePosixPath(item.name)
                    require(
                        not path.is_absolute()
                        and ".." not in path.parts
                        and (item.isfile() or item.isdir()),
                        "候选源码含链接或非常规文件",
                    )
                    item.uid = item.gid = 10001
                    item.uname = item.gname = ""
                    item.mode = 0o755 if item.isdir() or item.mode & 0o111 else 0o644
                    target.addfile(
                        item, original.extractfile(item) if item.isfile() else None
                    )
            archive.seek(0)
            try:
                docker("build", "--label", label, "-t", name + ":tools", str(root))
                docker(
                    "create",
                    "--name",
                    name,
                    "--label",
                    label,
                    "--network=none",
                    "--user",
                    "10001:10001",
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges",
                    "--env",
                    "SOURCE_DATE_EPOCH=" + epoch,
                    name + ":tools",
                )
                docker("cp", "-a", "-", name + ":/work", stdin=archive)
                docker("start", "-ai", name)
                with subprocess.Popen(
                    ["docker", "cp", name + ":/work/dist", "-"],
                    stdout=subprocess.PIPE,
                    env=docker_environment(),
                ) as transfer:
                    try:
                        receive(transfer.stdout, directory, tag)
                        transfer.stdout.read(10240)
                        require(transfer.wait(timeout=30) == 0, "候选产物传输失败")
                    finally:
                        if transfer.poll() is None:
                            transfer.terminate()
            finally:
                cleanup()


if __name__ == "__main__":
    require(sys.argv[1:] == ["--cleanup"], "仅支持清理当前运行")
    cleanup()
