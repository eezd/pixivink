# PixivInk 与 Pydantic 2.x 兼容性检查

在新的虚拟环境中，从项目根目录运行以下命令。

```sh
python -m pip install . -r tests/check_pydantic2/requirements.txt
python tests/check_pydantic2/check.py
```

脚本检查 Pydantic 主版本并创建 `AppPixivAPI` 实例。该检查无需登录 Pixiv。
