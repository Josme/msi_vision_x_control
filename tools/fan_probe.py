#!/usr/bin/env python3
"""风扇通道诊断工具（不依赖 GTK）。

用法：

    python3 tools/fan_probe.py                 # 列出主板风扇/温度/PWM
    python3 tools/fan_probe.py --set 1 60      # 通道 1 手动 60%
    python3 tools/fan_probe.py --auto 1        # 通道 1 还给 BIOS
    python3 tools/fan_probe.py --all-auto      # 所有本工具写过的通道恢复自动

写操作需要 pwm 权限；建议先运行 ./install.sh 或
sudo sh packaging/msi-fan-permissions。
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from msi_control.fan import FanError, HwmonBackend  # noqa: E402


def show(backend: HwmonBackend) -> None:
    snapshot = backend.snapshot()
    print(f"控制器: {snapshot.chip or '-'}  {snapshot.path or '-'}")
    if snapshot.error:
        print(f"错误: {snapshot.error}")
    if snapshot.control_reason:
        print(f"只读原因: {snapshot.control_reason}")
    print("\n温度:")
    for sensor in snapshot.temps:
        print(f"  temp{sensor.index:<2d} {sensor.label:<18s} {sensor.value:6.1f} °C")
    print("\n风扇:")
    for fan in snapshot.fans:
        state = "可手动" if fan.writable else "只读"
        mode = {0: "全速", 1: "手动", None: "未知"}.get(fan.enable, "自动")
        pwm = f"{fan.pwm:3d}/255" if fan.pwm is not None else "  -  "
        percent = f"{fan.percent}%" if fan.percent is not None else "-"
        source = "pwm" if fan.pwm is not None else "fan"
        print(
            f"  {source}{fan.channel:<2d} {fan.label:<18s} "
            f"{fan.rpm if fan.rpm is not None else 0:5d} RPM  "
            f"{percent:>4s}  "
            f"{pwm}  模式={mode}  {state}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="MSI 主板 hwmon 风扇诊断")
    parser.add_argument("--root", default="/sys/class/hwmon", help="hwmon 根目录（测试用）")
    parser.add_argument("--set", nargs=2, metavar=("CHANNEL", "PERCENT"), type=int)
    parser.add_argument("--auto", type=int, metavar="CHANNEL")
    parser.add_argument("--all-auto", action="store_true")
    args = parser.parse_args()

    backend = HwmonBackend(args.root)
    try:
        show(backend)
        if args.set:
            channel, percent = args.set
            backend.set_percent(channel, percent)
            print(f"\n已设置 pwm{channel} = {percent}%（手动模式）")
            show(backend)
        if args.auto is not None:
            backend.set_auto(args.auto)
            print(f"\n已把 pwm{args.auto} 还给 BIOS 自动模式")
        if args.all_auto:
            backend.restore_all()
            print("\n已恢复本工具写过的所有通道")
    except FanError as exc:
        print(f"\n[x] {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
