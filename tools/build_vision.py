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
LINUX_BASE = "https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/+"
LINUX_70_URL = f"{LINUX_BASE}/refs/tags/v7.0/{DRIVER}?format=TEXT"
LINUX_70_SHA256 = "7d7f50b9c8418697c7fb34154078ce65a9393cbe436f5c9149c31ad89b58ce78"
FAN_REVISION = "19ccdec18fd37b0d8444f1eccf231f2e344450a2"
FAN_SHA256 = "710d47307caf76f560aa949df082aa1890d7e5d34696e94833eda14c3c9d7bf9"


def fetch_source(version: str, *, fans: bool = False) -> str:
    if version != "7.0.0":
        raise ValueError("--fetch 仅支持 7.0.0，请用 --source 指定匹配的内核源码")
    url = LINUX_70_URL
    if fans:
        url = f"{LINUX_BASE}/{FAN_REVISION}/{DRIVER}?format=TEXT"
    with urlopen(url, timeout=20) as response:
        payload = response.read(128 * 1024).strip()
    source = base64.b64decode(payload, validate=True)
    if hashlib.sha256(source).hexdigest() != (FAN_SHA256 if fans else LINUX_70_SHA256):
        raise ValueError("nct6683.c 校验失败，已停止构建")
    return source.decode()


def backport_fans(source: str) -> str:
    edits = {
        "if (data->have_fan_ctrl & BIT(index)) {": (
            "if (vision_pump_channel(data, index))\n\t\treturn -EPERM;\n\n"
            "\tif (data->have_fan_ctrl & BIT(index)) {"
        ),
        "manual = val == 1;": (
            "manual = val == 1;\n"
            "\tif (vision_pump_channel(data, index)) {\n"
            "\t\terr = vision_pump_set_mode(data, manual);\n"
            "\t\treturn err ? err : count;\n\t}"
        ),
        "if (data->have_fan_ctrl & BIT(pwm))": (
            "if (vision_pump_channel(data, pwm) && !nr)\n\t\treturn 0444;\n\n"
            "\tif (data->have_fan_ctrl & BIT(pwm))"
        ),
        "nct6687dr_setup_src(data);": (
            "nct6687dr_setup_src(data);\n\tvision_setup_fans(data);"
        ),
        "devm_kzalloc_obj(dev, *group)": "devm_kzalloc(dev, sizeof(*group), GFP_KERNEL)",
        "devm_kzalloc_objs(dev, *attrs, repeat * count + 1)": (
            "devm_kcalloc(dev, repeat * count + 1, sizeof(*attrs), GFP_KERNEL)"
        ),
        "devm_kzalloc_obj(dev, struct nct6683_data)": (
            "devm_kzalloc(dev, sizeof(*data), GFP_KERNEL)"
        ),
    }
    for marker, replacement in edits.items():
        if source.count(marker) != 1:
            raise ValueError(f"不兼容的风扇驱动源码，无法定位 {marker}")
        source = source.replace(marker, replacement)
    return source


def extend(source: str) -> str:
    # Refuse unknown layouts rather than risking an unterminated group list.
    probe = "static int nct6683_probe(struct platform_device *pdev)"
    include_at = (
        "static int nct6683_set_pwm(" if "vision_pump_set_mode(" in source else probe
    )
    customer = "data->customer_id = nct6683_read16(data, NCT6683_REG_CUSTOMER_ID);"
    other = "data->groups[groups++] = &nct6683_group_other;"
    edits = {
        "const struct attribute_group *groups[6];": "const struct attribute_group *groups[7];",
        include_at: '#include "vision.h"\n\n' + include_at,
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
    inputs.add_argument("--fans", action="store_true", help="下载并校验支持风扇控制的上游驱动，适配 7.0.0")
    parser.add_argument(
        "--pump", action="store_true", help="配合 --fans 启用 MS-B921 水泵满速接管接口"
    )
    parser.add_argument("--output", type=Path, default=ROOT / "build" / release)
    args = parser.parse_args()
    if args.pump and not args.fans:
        parser.error("--pump 需要同时指定 --fans")
    if not (args.headers / "Makefile").exists():
        parser.error("缺少内核头文件，请安装 linux-headers-$(uname -r)")
    if (args.headers / ".config").is_file():
        config = (args.headers / ".config").read_text()
        if "CONFIG_SENSORS_NCT6683=y" in config:
            parser.error("nct6683 已编入内核，不能用外部模块替换")
    version = release.split("-")[0]
    try:
        if args.fans:
            source = backport_fans(fetch_source(version, fans=True))
        elif args.fetch:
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
    kbuild = "obj-m += nct6683.o\n"
    if args.fans:
        kbuild += "ccflags-y += -DMSI_VISION_FANS=1\n"
    if args.pump:
        kbuild += "ccflags-y += -DMSI_VISION_PUMP=1\n"
    (out / "Kbuild").write_text(kbuild)
    subprocess.run(["make", "-C", str(args.headers), f"M={out}", "modules"], check=True)
    print(out / "nct6683.ko")


if __name__ == "__main__":
    main()
