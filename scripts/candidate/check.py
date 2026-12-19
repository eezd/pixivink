"""仅在断网的候选容器中执行，源码和凭据分离。"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def run(*args, cwd=None):
    subprocess.run(args, check=True, cwd=cwd)


def check():
    root = Path.cwd()
    if os.getuid() == 0 or Path("/var/run/docker.sock").exists():
        raise RuntimeError("拒绝以 root 或使用 Docker 连接运行候选代码")
    run("ruff", "check", ".")
    run("ruff", "format", "--check", ".")
    run("mypy", "--strict", "pixivink")
    run("python", "-B", "tests/check_delivery/check.py")
    run("python", "-m", "build", "--no-isolation", "--outdir", "dist")
    (wheel,) = (root / "dist").glob("*.whl")
    run("twine", "check", "--strict", *sorted((root / "dist").iterdir()))
    with tempfile.TemporaryDirectory() as tmp:
        # 保留 fixtures 相对路径，让 pytest 只能从安装后的 wheel 导入 SDK。
        shutil.copytree(root / "tests", Path(tmp) / "tests")
        for env in ("minimum", "current"):
            python = f"/opt/{env}/bin/python"
            run(
                python,
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-deps",
                wheel,
                cwd=tmp,
            )
            run(python, "-m", "pip", "check", cwd=tmp)
            run(
                python,
                "-c",
                'import pixivink; assert "/site-packages/" in pixivink.__file__',
                cwd=tmp,
            )
            run(
                python,
                "-m",
                "pytest",
                "-q",
                "-o",
                "log_cli=false",
                "tests",
                cwd=tmp,
            )
        run("python", root / "tests/check_notebooks/check.py", cwd=tmp)


if __name__ == "__main__":
    check()
