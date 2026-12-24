#!/usr/bin/env python3
"""Build an MS-B921 extension into a local copy of the distro nct6683 driver."""

import argparse
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import tarfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DRIVER = "drivers/hwmon/nct6683.c"
LINUX_70_URL = (
    "https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/"
    f"+/refs/tags/v7.0/{DRIVER}?format=TEXT"
)
LINUX_70_SHA256 = "7d7f50b9c8418697c7fb34154078ce65a9393cbe436f5c9149c31ad89b58ce78"


def fetch_source(version: str) -> str:
    if version != "7.0.0":
        raise ValueError("--fetch 仅支持 7.0.0，请用 --source 指定匹配的内核源码")
    with urlopen(LINUX_70_URL, timeout=20) as response:
        source = base64.b64decode(response.read(128 * 1024).strip(), validate=True)
    if hashlib.sha256(source).hexdigest() != LINUX_70_SHA256:
        raise ValueError("Linux v7.0 nct6683.c 校验失败，已停止构建")
    return source.decode()


def extend(source: str) -> str:
    # Refuse unknown layouts rather than risking an unterminated group list.
    probe = "static int nct6683_probe(struct platform_device *pdev)"
    customer = "data->customer_id = nct6683_read16(data, NCT6683_REG_CUSTOMER_ID);"
    other = "data->groups[groups++] = &nct6683_group_other;"
    edits = {
        "const struct attribute_group *groups[6];": "const struct attribute_group *groups[7];",
        probe: '#include "vision.h"\n\n' + probe,
        customer: customer + "\n\tbool vision_supported = vision_probe(data);",
        "if (!force)": "if (!force && !vision_supported)",
        other: other + "\n\tif (vision_supported)\n\t\tdata->groups[groups++] = &vision_group;",
    }
    if source.count("data->groups[groups++]") != 5 or "vision_supported" in source:
        raise ValueError("无法识别 nct6683 的属性组布局")
    for marker, replacement in edits.items():
        if source.count(marker) != 1:
            raise ValueError(f"不兼容的 nct6683 源码，无法定位 {marker}")
        source = source.replace(marker, replacement)
    return source


def read_source(path: Path) -> str:
    if path.is_dir():
        path = path / DRIVER
    if path.name.endswith(".c"):
        return path.read_text()
    with tarfile.open(path, "r|*") as archive:
        for entry in archive:
            if entry.isfile() and entry.name.endswith("/" + DRIVER):
                handle = archive.extractfile(entry)
                if handle is not None:
                    return handle.read().decode()
    raise ValueError(f"{path} 中找不到 {DRIVER}")


def main():
    release = os.uname().release
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headers", type=Path, default=Path("/lib/modules") / release / "build")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--source", type=Path, help="对应内核的源码目录、源码压缩包或 nct6683.c")
    inputs.add_argument("--fetch", action="store_true", help="下载并校验 Linux v7.0 的 nct6683.c")
    parser.add_argument("--output", type=Path, default=ROOT / "build" / release)
    args = parser.parse_args()
    if not (args.headers / "Makefile").exists():
        parser.error("缺少内核头文件，请安装 linux-headers-$(uname -r)")
    if (args.headers / ".config").is_file():
        config = (args.headers / ".config").read_text()
        if "CONFIG_SENSORS_NCT6683=y" in config:
            parser.error("nct6683 已编入内核，不能用外部模块替换")
    version = release.split("-")[0]
    try:
        if args.fetch:
            source = fetch_source(version)
        else:
            path = args.source
            if not path:
                path = Path("/usr/src") / f"linux-source-{version}.tar.bz2"
                if not path.exists():
                    path = path.parent / f"linux-source-{version}" / path.name
                if not path.exists():
                    hint = "，或用 --fetch 下载上游驱动" if version == "7.0.0" else ""
                    parser.error(f"请安装 linux-source-{version} 或用 --source 指定匹配的内核源码{hint}")
            source = read_source(path)
        code = extend(source)
    except (OSError, ValueError, tarfile.TarError) as exc:
        parser.error(str(exc))
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "nct6683.c").write_text(code)
    (out / "vision.h").write_bytes((ROOT / "kernel/vision.h").read_bytes())
    (out / "Kbuild").write_text("obj-m += nct6683.o\n")
    subprocess.run(["make", "-C", str(args.headers), f"M={out}", "modules"], check=True)
    print(out / "nct6683.ko")


if __name__ == "__main__":
    main()
