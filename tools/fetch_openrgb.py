#!/usr/bin/env python3
"""从国内 Ubuntu 镜像解析并下载 OpenRGB 及其缺失依赖的 .deb。

用途：本机无法访问 gitlab.com / github.com / flathub 时，仍能装上 OpenRGB。

    python3 tools/fetch_openrgb.py ./openrgb-debs
    sudo apt-get install -y --no-install-recommends ./openrgb-debs/*.deb

依赖解析规则：
  * 读取镜像的 Packages.gz（universe/main），从新到旧尝试 suite；
  * 递归展开 openrgb 的 Depends，已安装且版本满足的包直接跳过；
  * 只下载确实缺失的包，避免动系统里已有的库。
"""

from __future__ import annotations

import gzip
import os
import subprocess
import sys
import urllib.request

MIRRORS = [
    "https://mirrors.tuna.tsinghua.edu.cn/ubuntu",
    "https://mirrors.ustc.edu.cn/ubuntu",
    "https://mirrors.aliyun.com/ubuntu",
    "https://mirrors.huaweicloud.com/ubuntu",
]

# 从新到旧；resolute(26.04 开发版) 的 git 快照最新
SUITES = ["resolute", "questing", "plucky", "oracular"]

COMPONENTS = ["universe", "main"]

# 这些包由基础系统提供，即使版本约束不满足也优先信任系统
ESSENTIAL = {"libc6", "libgcc-s1", "libstdc++6", "zlib1g", "libudev1"}

VERSION_RELATIONS = {">=": "ge", ">>": "gt", ">": "gt", "<=": "le", "<<": "lt", "<": "lt", "=": "eq"}


def log(message: str) -> None:
    print(f"   {message}", file=sys.stderr)


def http_get(url: str, timeout: float = 30.0) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "msi-control/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def installed_version(name: str) -> str | None:
    result = subprocess.run(
        ["dpkg-query", "-W", "-f=${Version}", name], capture_output=True, text=True
    )
    version = result.stdout.strip()
    return version if result.returncode == 0 and version else None


def available_in_apt(name: str) -> bool:
    """本机 apt 源里是否有该包（有的话交给 apt 装，避免跨版本替换系统库）。"""
    return (
        subprocess.run(
            ["apt-cache", "show", name],
            capture_output=True,
            text=True,
        ).returncode
        == 0
    )


def version_satisfies(installed: str | None, op: str, wanted: str) -> bool:
    if installed is None:
        return False
    relation = VERSION_RELATIONS.get(op)
    if relation is None or not wanted:
        return True
    return (
        subprocess.run(
            ["dpkg", "--compare-versions", installed, relation, wanted],
            capture_output=True,
        ).returncode
        == 0
    )


def parse_depends(text: str) -> list[list[tuple[str, str, str]]]:
    """Depends -> 或组列表，每组元素为 (包名, 关系, 版本)。"""
    groups: list[list[tuple[str, str, str]]] = []
    for clause in text.split(","):
        clause = clause.strip()
        if not clause:
            continue
        options: list[tuple[str, str, str]] = []
        for option in clause.split("|"):
            option = option.strip()
            name = option.split("(")[0].split("[")[0].split("<")[0].strip()
            name = name.split(":")[0]
            op = wanted = ""
            if "(" in option and ")" in option:
                inner = option[option.index("(") + 1 : option.index(")")].split()
                if len(inner) >= 2:
                    op, wanted = inner[0], inner[1]
            if name:
                options.append((name, op, wanted))
        if options:
            groups.append(options)
    return groups


def load_index(mirror: str):
    """返回 (mirror, suite, packages)；找不到 openrgb 时返回 None。"""
    for suite in SUITES:
        packages: dict[str, dict] = {}
        found = False
        for component in COMPONENTS:
            url = f"{mirror}/dists/{suite}/{component}/binary-amd64/Packages.gz"
            try:
                raw = http_get(url, timeout=60)
            except Exception:
                continue
            try:
                text = gzip.decompress(raw).decode("utf-8", "ignore")
            except Exception:
                continue
            for block in text.split("\n\n"):
                if "Package: " not in block:
                    continue
                fields: dict[str, str] = {}
                for line in block.splitlines():
                    if line.startswith(" ") or ": " not in line:
                        continue
                    key, value = line.split(": ", 1)
                    fields[key] = value
                name = fields.get("Package")
                arch = fields.get("Architecture")
                if not name or arch not in ("amd64", "all"):
                    continue
                packages[name] = {
                    "version": fields.get("Version", ""),
                    "filename": fields.get("Filename", ""),
                    "depends": fields.get("Depends", ""),
                }
                if name == "openrgb" and arch == "amd64":
                    found = True
        if found:
            log(f"使用镜像 {mirror} / {suite}")
            return mirror, suite, packages
    return None


def resolve(packages: dict[str, dict]) -> list[str]:
    needed: list[str] = []
    seen: set[str] = set()
    queue: list[tuple[str, str, str]] = [("openrgb", "", "")]

    while queue:
        name, op, wanted = queue.pop(0)
        if name in seen:
            continue
        seen.add(name)

        current = installed_version(name)
        if name in ESSENTIAL and current:
            continue
        if current and version_satisfies(current, op, wanted):
            continue
        if name != "openrgb" and available_in_apt(name):
            log(f"{name} 可由 apt 直接安装")
            continue
        if name not in packages:
            if current:
                log(f"保留系统已有的 {name}")
                continue
            raise RuntimeError(f"镜像中缺少依赖：{name}")

        needed.append(name)
        for group in parse_depends(packages[name]["depends"]):
            # 组内任一替代满足即可
            if any(
                (ver := installed_version(alt)) and version_satisfies(ver, alt_op, alt_want)
                for alt, alt_op, alt_want in group
            ):
                continue
            chosen = next(
                (alt for alt in group if alt[0] in packages), None
            )
            if chosen is None:
                if any(installed_version(alt[0]) for alt in group):
                    continue
                names = " / ".join(alt[0] for alt in group)
                raise RuntimeError(f"镜像中缺少依赖：{names}")
            queue.append(chosen)
    return needed


def main(argv: list[str]) -> int:
    target = os.path.abspath(argv[1] if len(argv) > 1 else "openrgb-debs")
    os.makedirs(target, exist_ok=True)

    if installed_version("openrgb"):
        log("系统已安装 openrgb，跳过下载")
        print("OK")
        return 0

    index = None
    for mirror in MIRRORS:
        try:
            index = load_index(mirror)
        except Exception as exc:  # 镜像不可达
            log(f"镜像 {mirror} 不可用：{exc}")
            index = None
        if index:
            break
    if index is None:
        print("所有镜像都无法访问，请检查网络或手动安装 OpenRGB", file=sys.stderr)
        return 2

    mirror, _suite, packages = index
    try:
        needed = resolve(packages)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 3

    log("需要下载：" + ", ".join(needed))
    for name in needed:
        entry = packages[name]
        path = os.path.join(target, os.path.basename(entry["filename"]))
        if os.path.exists(path) and os.path.getsize(path) > 0:
            continue
        log(f"下载 {name} {entry['version']}")
        try:
            data = http_get(f"{mirror}/{entry['filename']}", timeout=300)
        except Exception as exc:
            print(f"下载 {name} 失败：{exc}", file=sys.stderr)
            return 4
        with open(path, "wb") as handle:
            handle.write(data)

    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
