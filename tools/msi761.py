#!/usr/bin/env python3
"""MSI MB800 / 761 字节协议诊断工具（1462:921b）。

直接对 /dev/hidrawN 发 HID feature report（不碰 SMBus），用于在 GUI 之外
快速验证通道映射：

    python3 tools/msi761.py info
    python3 tools/msi761.py fill --color FF0000
    python3 tools/msi761.py zone jargb2 --color 00FF00 --count 60
    python3 tools/msi761.py off

协议实现复用 :mod:`msi_control.lighting.msi761`，与 GUI 使用完全相同的代码。
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from msi_control.lighting.msi761 import (  # noqa: E402
    MAX_LEDS,
    PACKET_SIZE,
    SETUP_PACKET,
    ZONE_HEADER,
    ZONE_ORDER,
    build_zone_packet,
    hidioctl_get_feature,
    hidioctl_set_feature,
    hidraw_path,
)


def open_device(path: str | None, dry_run: bool) -> int | None:
    node = path or hidraw_path()
    if not node:
        print(
            "未找到 1462:921b 的 hidraw 节点。\n"
            "  * 确认设备存在：lsusb -d 1462:\n"
            "  * 确认节点权限：ls -l /dev/hidraw*（需要 uaccess 规则）",
            file=sys.stderr,
        )
        return None
    print(f"设备节点：{node}")
    if dry_run:
        print("（dry-run：不打开设备，仅打印将要发送的数据）")
        return None
    try:
        fd = os.open(node, os.O_RDWR)
    except PermissionError:
        print(
            f"没有权限打开 {node}。\n"
            "  1) 重新运行 ./install.sh 安装 udev 规则，然后执行：\n"
            "       sudo udevadm control --reload-rules && sudo udevadm trigger\n"
            "  2) 或者临时用 sudo 运行本脚本。",
            file=sys.stderr,
        )
        return None
    except OSError as exc:
        print(f"打开 {node} 失败：{exc}", file=sys.stderr)
        return None
    return fd


def send_feature(fd: int, payload: bytes) -> None:
    fcntl.ioctl(fd, hidioctl_set_feature(len(payload)), payload)


def read_feature(fd: int, length: int) -> bytes:
    buf = bytearray(length)
    buf[0] = 0x51
    fcntl.ioctl(fd, hidioctl_get_feature(length), buf, True)
    return bytes(buf)


def parse_color(text: str) -> tuple[int, int, int]:
    value = text.strip().lstrip("#")
    if len(value) != 6:
        raise argparse.ArgumentTypeError("颜色格式应为 RRGGBB")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="MSI MB800/761 灯控诊断工具（1462:921b）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例：\n"
        "  %(prog)s fill --color FF0000\n"
        "  %(prog)s zone jargb2 --color 00FF00 --count 60\n"
        "  %(prog)s off",
    )
    parser.add_argument("action", choices=["info", "setup", "fill", "zone", "off"])
    parser.add_argument("zone_name", nargs="?", choices=list(ZONE_ORDER))
    parser.add_argument("--color", type=parse_color, default=(255, 0, 0), help="RRGGBB")
    parser.add_argument("--count", type=int, default=MAX_LEDS, help="点亮灯珠数量（默认 240）")
    parser.add_argument("--path", help="手动指定 /dev/hidrawN")
    parser.add_argument("--no-setup", action="store_true", help="跳过配置包 0x50")
    parser.add_argument("--hold", type=float, default=0.0, help="发送后保持若干秒（便于观察）")
    parser.add_argument("--dry-run", action="store_true", help="只打印数据，不写设备")
    parser.add_argument("--hexdump", type=int, default=0, help="打印前 N 字节十六进制")
    args = parser.parse_args(argv)

    fd = open_device(args.path, args.dry_run)
    if fd is None and not args.dry_run:
        return 2

    def emit(payload: bytes, label: str) -> bool:
        head = payload[: args.hexdump] if args.hexdump else payload[:16]
        print(f"{label}: {len(payload)} 字节  {head.hex(' ')}")
        if args.dry_run:
            return True
        try:
            send_feature(fd, payload)
        except OSError as exc:
            print(f"发送 {label} 失败：{exc}", file=sys.stderr)
            if exc.errno == errno.EACCES:
                print("（权限不足：请安装 udev 规则或用 sudo 运行）", file=sys.stderr)
            return False
        return True

    if args.action == "info":
        if not args.dry_run:
            try:
                data = read_feature(fd, PACKET_SIZE)
                print(f"读取 feature report 0x51 成功：{len(data)} 字节")
                print("  头部：", data[:16].hex(" "))
            except OSError as exc:
                print(f"读取 feature report 失败：{exc}", file=sys.stderr)
                return 1
        return 0

    ok = True
    if args.action != "off" and not args.no_setup:
        ok = emit(SETUP_PACKET, "配置包 0x50") and ok

    if args.action == "setup":
        if ok:
            print("已发送配置包（此时灯珠应全灭）")
        return 0 if ok else 1

    if args.action == "off":
        colors = {zone: (0, 0, 0) for zone in ZONE_ORDER}
    elif args.action == "fill":
        colors = {zone: args.color for zone in ZONE_ORDER}
    elif args.action == "zone":
        if not args.zone_name:
            parser.error("zone 子命令需要区域名，例如：zone jargb2 --color 00FF00")
        colors = {zone: (0, 0, 0) for zone in ZONE_ORDER}
        colors[args.zone_name] = args.color
    else:  # pragma: no cover
        parser.error("未知动作")

    for zone in ZONE_ORDER:
        color = colors[zone]
        count = args.count if color != (0, 0, 0) else 0
        payload = build_zone_packet(zone, [color] * count)
        hdr0, hdr1 = ZONE_HEADER[zone]
        ok = emit(payload, f"灯效包 {zone} (hdr {hdr0:02x}/{hdr1:02x})") and ok
        if not args.dry_run:
            time.sleep(0.02)

    if ok:
        print("已下发。若灯不亮，请检查供电/接口，或尝试其它 zone。")
    if args.hold > 0:
        time.sleep(args.hold)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
