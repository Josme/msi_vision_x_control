#!/usr/bin/env python3
"""Build an MS-B921 extension into a local copy of the distro nct6683 driver."""

import argparse
import os
from pathlib import Path
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
DRIVER = "drivers/hwmon/nct6683.c"


def extend(source: str) -> str:
    # Refuse unknown layouts rather than risking an unterminated group list.
    probe = "static int nct6683_probe(struct platform_device *pdev)"
    other = "data->groups[groups++] = &nct6683_group_other;"
    edits = {
        "const struct attribute_group *groups[6];": "const struct attribute_group *groups[7];",
        probe: '#include "vision.h"\n\n' + probe,
        "if (!force)": "if (!force && !vision_supported(data))",
        other: other + "\n\tif (vision_supported(data))\n\t\tdata->groups[groups++] = &vision_group;",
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
                return archive.extractfile(entry).read().decode()
    raise ValueError(f"{path} 中找不到 {DRIVER}")


def main():
    release = os.uname().release
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headers", type=Path, default=Path("/lib/modules") / release / "build")
    parser.add_argument("--source", type=Path, help="对应内核的源码目录、源码压缩包或 nct6683.c")
    parser.add_argument("--output", type=Path, default=ROOT / "build" / release)
    args = parser.parse_args()
    if not (args.headers / "Makefile").exists():
        parser.error("缺少内核头文件，请安装 linux-headers-$(uname -r)")
    if (args.headers / ".config").is_file():
        config = (args.headers / ".config").read_text()
        if "CONFIG_SENSORS_NCT6683=y" in config:
            parser.error("nct6683 已编入内核，不能用外部模块替换")
    source = args.source
    if not source:
        version = release.split("-")[0]
        source = Path("/usr/src") / f"linux-source-{version}.tar.bz2"
        if not source.exists():
            source = source.parent / f"linux-source-{version}" / source.name
        if not source.exists():
            parser.error(f"请安装 linux-source-{version} 或用 --source 指定匹配的内核源码")
    try:
        code = extend(read_source(source))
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
