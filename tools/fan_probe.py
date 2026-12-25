#!/usr/bin/env python3
"""风扇通道诊断工具（不依赖 GTK）。

用法：

    python3 tools/fan_probe.py                 # 列出主板风扇/温度/PWM
    python3 tools/fan_probe.py --test-pump     # MS-B921 水泵满速接管 3 秒后恢复 BIOS
    python3 tools/fan_probe.py --test 14       # MS-B921 机箱风扇短暂提速并恢复自动模式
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
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from msi_control.fan import FanError, HwmonBackend  # noqa: E402


def show_vision_diagnostics(device: Path) -> None:
    params = device / "device/driver/module/parameters"
    try:
        mask = int((params / "vision_fan_mask").read_text().strip())
        if int((params / "vision_customer_id").read_text().strip()) != 0x29E:
            return
    except FileNotFoundError:
        return
    except (OSError, ValueError) as exc:
        print(f"无法读取风扇扩展状态: {exc}")
        return

    print(f"\nMS-B921 风扇诊断（只读）: vision_fan_mask=0x{mask:04x}")
    try:
        pump = (params / "vision_pump").read_text().strip()
    except FileNotFoundError:
        pump = "未安装"
    except OSError as exc:
        pump = str(exc)
    print(f"水泵探测: vision_pump={pump}")
    try:
        report = (device / "msi_vision_fan_diag").read_text().strip()
    except FileNotFoundError:
        print("当前模块不提供逐通道诊断，需安装新版风扇扩展并重启。")
        return
    except OSError as exc:
        print(f"读取风扇诊断失败: {exc}")
        return
    print("probe 为启动检查结果；mode 和 points 为本次读取的曲线模式与原始数据。")
    print(report)


def check_case_fan(backend: HwmonBackend, channel: int) -> None:
    snapshot = backend.snapshot()
    fan = snapshot.fan_map.get(channel)
    if snapshot.chip != "nct6687" or channel not in (14, 15, 16):
        raise FanError("试转仅支持 MS-B921 的机箱风扇 14、15、16")
    params = Path(snapshot.path) / "device/driver/module/parameters"
    try:
        customer = int((params / "vision_customer_id").read_text())
        mask = int((params / "vision_fan_mask").read_text())
    except (OSError, ValueError) as exc:
        raise FanError("无法确认 MS-B921 风扇驱动状态") from exc
    if customer != 0x29E or not mask & (1 << (channel - 1)):
        raise FanError("固件或通道未通过 MS-B921 调速检查")
    try:
        report = (Path(snapshot.path) / "msi_vision_fan_diag").read_text()
    except OSError as exc:
        raise FanError("无法确认风扇实时状态，未切换模式") from exc
    matches = [line.split() for line in report.splitlines()
               if line.startswith(f"fan{channel} ")]
    if len(matches) != 1 or not {"probe=ok", "now=ok"}.issubset(matches[0]):
        raise FanError("通道未通过启动和实时检查，未切换模式")
    if not fan or not fan.writable or fan.enable != 2:
        raise FanError("需要可写且处于 BIOS 自动模式的通道")
    if (fan.rpm is None or fan.rpm <= 0 or fan.percent is None
            or not 0 < fan.percent <= 85):
        raise FanError("转速或占空比不适合试转，未切换模式")

    target = fan.percent + 15
    print(
        f"fan{channel}: {fan.rpm} RPM，{fan.percent}% → {target}%（3 秒）",
        flush=True,
    )
    try:
        backend.set_percent(channel, target)
        time.sleep(3)
        result = backend.snapshot().fan_map.get(channel)
        if (not result or result.enable != 1
            or result.rpm is None or result.rpm <= 0):
            raise FanError("手动模式或转速回读异常")
        print(f"fan{channel}: 回读 {result.rpm} RPM，{result.percent}%")
        if result.percent is None or abs(result.percent - target) > 2:
            raise FanError("占空比未达到测试目标，请保持 BIOS 自动模式")
        if result.rpm - fan.rpm < max(50, fan.rpm * 0.1):
            raise FanError("未观察到明显提速，请保持 BIOS 自动模式")
    finally:
        if channel in backend.touched:
            try:
                backend.set_auto(channel)
            except FanError as exc:
                raise FanError(f"fan{channel} 恢复自动模式失败，请重启：{exc}") from exc
        restored = backend.snapshot().fan_map.get(channel)
        if not restored or restored.enable != 2:
            raise FanError(f"无法确认 fan{channel} 已恢复 BIOS 自动模式，请检查并重启")
        print(f"fan{channel}: 已确认恢复 BIOS 自动模式")


def check_pump(backend: HwmonBackend) -> None:
    try:
        backend.set_pump_full(True)
        print("水泵：已进入手动满速模式，保持 100%（3 秒）", flush=True)
        time.sleep(3)
        pump = backend.snapshot().fan_map.get(2)
        if not pump or pump.enable != 1 or not pump.pump_full_speed:
            raise FanError("水泵手动模式、占空比或转速回读异常")
        print(f"水泵：回读 {pump.rpm} RPM，{pump.pwm}/255")
    finally:
        if backend.pump_owned:
            try:
                backend.set_pump_full(False)
            except FanError as exc:
                raise FanError(f"水泵恢复失败，请检查并重启：{exc}") from exc
            print("水泵：已确认恢复 BIOS 自动模式")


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
        if fan.pump_mode_writable:
            state = "可切换满速/自动"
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
    if snapshot.chip == "nct6687" and snapshot.path:
        show_vision_diagnostics(Path(snapshot.path))


def main() -> int:
    parser = argparse.ArgumentParser(description="MSI 主板 hwmon 风扇诊断")
    parser.add_argument("--root", default="/sys/class/hwmon", help="hwmon 根目录（测试用）")
    parser.add_argument("--set", nargs=2, metavar=("CHANNEL", "PERCENT"), type=int)
    parser.add_argument("--auto", type=int, metavar="CHANNEL")
    parser.add_argument("--all-auto", action="store_true")
    parser.add_argument("--test", type=int, choices=(14, 15, 16),
                        help="MS-B921 单路机箱风扇短暂提速后恢复自动模式")
    parser.add_argument("--test-pump", action="store_true",
                        help="水泵满速接管 3 秒，验证后恢复 BIOS 自动模式")
    args = parser.parse_args()
    if args.test_pump and args.test is not None:
        parser.error("一次只能试转一个通道")
    if (args.test_pump or args.test is not None) and (
        args.set or args.auto is not None or args.all_auto
    ):
        parser.error("试转不能与其他调速操作同时使用")

    backend = HwmonBackend(args.root)
    try:
        show(backend)
        if args.test_pump:
            check_pump(backend)
        if args.test is not None:
            check_case_fan(backend, args.test)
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
