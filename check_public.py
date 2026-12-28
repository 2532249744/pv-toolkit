"""Check the Git index before publishing. Never print matching private text."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parent
DEMO = {
    "docs/demo/compare.gif": "e93d6bf09346a42deb2b457d4c7a102e05b703acd54ac188fe2790805f17440a",
    "docs/demo/compare.mp4": "732a42735aacb76931637d42e64290e4e33365cae90f48b9c7257cc556e5e41f",
}
DATA = {
    "docs/demo/plan.json", "docs/demo/stats.csv", "剪辑工具/demo/plan.json",
    "动作工具/示例.json", "渲染器/FaceKit/示例.json", "渲染器/StudioKit/inspect.json",
    "PV导演工具/demo/plan.json", "PV导演工具/guides/运镜指导.json",
    "PV导演工具/guides/长镜头.json", "PV导演工具/guides/cards.json",
}
TEXT = {".py", ".md", ".txt", ".toml"}
ROOT_FILES = {"LICENSE", ".gitattributes", ".gitignore"}
PRIVATE = re.compile(
    r"(?i)(?:[a-z]:[\\/]+users[\\/]|/(?:home|Users)/[^/\s]{2,}/|"
    r"gh[pousr]_[a-z0-9]{30,}|github_pat_[a-z0-9_]{30,}|"
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|"
    r"data:[a-z]+/[a-z0-9.+-]+;base64,|[a-z0-9+/]{256,}={0,2})"
)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def inspect(name, blob):
    if name in DEMO:
        if hashlib.sha256(blob).hexdigest() != DEMO[name]:
            raise ValueError("演示媒体已变化，请重新核实来源和授权")
        return
    if name not in ROOT_FILES and name not in DATA and Path(name).suffix not in TEXT:
        raise ValueError("文件未列入发布范围")
    if Path(name).name.upper() == "AGENTS.MD":
        raise ValueError("本机协作指引不随包发布")
    s = blob.decode("utf-8-sig")
    if "\0" in s or PRIVATE.search(s) or PRIVATE.search(name):
        raise ValueError("疑似个人路径、密钥或内嵌数据")
    if name.endswith(".json"):
        json.loads(s)
    elif name.endswith(".py"):
        compile(s, name, "exec")


def main():
    failures = []
    entries = git("ls-files", "--stage", "-z").split(b"\0")
    for entry in filter(None, entries):
        meta, path = entry.split(b"\t", 1)
        mode, oid, stage = meta.decode("ascii").split()
        name = path.decode("utf-8")
        try:
            if stage != "0" or mode not in ("100644", "100755"):
                raise ValueError("不接受冲突、链接或子模块")
            inspect(name, git("cat-file", "blob", oid))
        except (ValueError, SyntaxError) as exc:
            failures.append((name, type(exc).__name__ if type(exc) is not ValueError else str(exc)))
    for name, message in failures:
        print(f"{name}  {message}")
    if failures:
        return 1
    print(f"已检查暂存区的 {len(entries)-1} 个文件。提交前仍需人工核对来源和授权。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
