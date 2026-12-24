#!/usr/bin/env python3
"""副屏背光私有通道探针（222a:0001 触摸屏的 256 字节厂商 feature report 0x06）。

背景：
  旧版候选协议，仅供历史对照。MS-B921 的背光由 NCT6687D 控制，
  Windows HMI 的本地服务消息不能直接写入触摸屏。

子命令：
    read          只读，打印 feature report 0x06 的头部（安全）
    write         按指定封装写入一次（谨慎）
    scan          依次尝试几种封装，每步 20% 亮度并恢复 100%，观察面板

权限：
    /dev/hidraw* 默认仅 root 可读写，实验阶段请用 sudo 运行，例如：
        sudo python3 tools/panel_backlight_probe.py read
"""

from __future__ import annotations

import argparse
import fcntl
import glob
import os
import re
import sys
import time
from pathlib import Path

VID = 0x222A
PID = 0x0001

FEATURE_ID = 0x06
FEATURE_SIZE = 256          # 描述符：feature id=0x06，2048 bits
OUTPUT_ID = 0x03
OUTPUT_SIZE = 63            # 描述符：output id=0x03，504 bits


def hidioctl_set_feature(length: int) -> int:
    return (3 << 30) | (length << 16) | (ord("H") << 8) | 0x06


def hidioctl_get_feature(length: int) -> int:
    return (3 << 30) | (length << 16) | (ord("H") << 8) | 0x07


def find_hidraw_for(vid: int, pid: int) -> str | None:
    for uevent in glob.glob("/sys/class/hidraw/hidraw*/device/uevent"):
        try:
            text = open(uevent, "r", encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        match = re.search(r"HID_ID=0003:([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8})", text)
        if not match:
            continue
        if int(match.group(1), 16) == vid and int(match.group(2), 16) == pid:
            return "/dev/" + uevent.split("/")[4]
    return None


def find_hidraw() -> str | None:
    return find_hidraw_for(VID, PID)


def open_device() -> int | None:
    node = find_hidraw()
    if not node:
        print("未找到 222a:0001 的 hidraw 节点", file=sys.stderr)
        return None
    print(f"设备节点：{node}")
    try:
        return os.open(node, os.O_RDWR)
    except PermissionError:
        print(
            f"没有权限打开 {node}。实验阶段请用 sudo 运行，或安装 udev 规则：\n"
            '  SUBSYSTEMS=="usb|hidraw", ATTRS{idVendor}=="222a", ATTRS{idProduct}=="0001", '
            'TAG+="uaccess", MODE="0660"',
            file=sys.stderr,
        )
        return None


def read_feature(fd: int, report_id: int = FEATURE_ID, size: int = FEATURE_SIZE) -> bytes:
    buf = bytearray(size + 1)
    buf[0] = report_id
    fcntl.ioctl(fd, hidioctl_get_feature(size + 1), buf, True)
    return bytes(buf)


def send_feature(fd: int, payload: bytes) -> None:
    fcntl.ioctl(fd, hidioctl_set_feature(len(payload)), payload)


def brightness_command(level: int) -> bytes:
    """Windows 侧 CMD_Set_Brightness：8 字节，末字节为亮度 0~100。"""
    return bytes((0x05, 0x03, 0x01, 0x08, 0x01, 0x00, 0x04, level & 0xFF))


def build_variants(level: int) -> list[tuple[str, str, bytes]]:
    """返回 (名称, 通道, 报文) 候选封装。"""
    cmd = brightness_command(level)
    feature_zero = bytes((FEATURE_ID,)) + cmd + bytes(FEATURE_SIZE - len(cmd))
    feature_skip1 = bytes((FEATURE_ID, 0x00)) + cmd + bytes(FEATURE_SIZE - 1 - len(cmd))
    feature_at9 = (
        bytes((FEATURE_ID,)) + bytes(9) + cmd + bytes(FEATURE_SIZE - 9 - len(cmd))
    )
    output = bytes((OUTPUT_ID,)) + cmd + bytes(OUTPUT_SIZE - len(cmd))
    return [
        ("feature-0x06@0", "feature", feature_zero),
        ("feature-0x06@1", "feature", feature_skip1),
        ("feature-0x06@9", "feature", feature_at9),
        ("output-0x03@0", "output", output),
    ]


def dump(data: bytes, limit: int = 64) -> str:
    head = data[:limit]
    text = " ".join(f"{b:02x}" for b in head)
    ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in head)
    return f"{text}\n  ascii: {ascii_part}"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="副屏背光私有 HID 通道探针",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("action", choices=["read", "dump", "write", "scan"])
    parser.add_argument("--variant", type=int, default=0, help="write 使用的候选编号（从 0 开始）")
    parser.add_argument("--level", type=int, default=20, help="亮度 0~100（默认 20）")
    parser.add_argument("--hold", type=float, default=2.5, help="每个候选保持秒数")
    parser.add_argument("--dry-run", action="store_true", help="只打印报文")
    args = parser.parse_args(argv)

    variants = build_variants(max(0, min(100, args.level)))
    for index, (name, _channel, payload) in enumerate(variants):
        print(f"  候选 {index}: {name}  {len(payload)} 字节  头部 {payload[:12].hex(' ')}")

    if args.dry_run:
        return 0
    if Path("/sys/class/dmi/id/board_name").read_text().strip() == "MS-B921":
        parser.error("MS-B921 使用 EC 背光，请改用 python3 -m msi_control.panel status")

    fd = open_device()
    if fd is None:
        return 2

    try:
        if args.action == "read":
            data = read_feature(fd)
            print(f"\n读取 feature report 0x06 成功：{len(data)} 字节")
            print(dump(data))
            return 0

        if args.action == "dump":
            # 只读：触摸屏 0x06，以及 MSI 921b 的 0xB0~0xB3（灯控 MCU）
            data = read_feature(fd)
            print(f"\ntouch 222a:0001 feature 0x06 ({len(data)}B):")
            print(dump(data))
            os.close(fd)
            fd = -1
            path = find_hidraw_for(0x1462, 0x921B)
            if not path:
                print("\n未找到 1462:921b")
                return 0
            print(f"\nMSI 921b: {path}")
            fd2 = os.open(path, os.O_RDWR)
            try:
                for report in (0xB0, 0xB1, 0xB2, 0xB3):
                    try:
                        blob = read_feature(fd2, report, 760)
                        print(f"  feature 0x{report:02X} ({len(blob)}B):")
                        print("   " + dump(blob, 32).replace("\n", "\n   "))
                    except OSError as exc:
                        print(f"  feature 0x{report:02X}: 读取失败 {exc}")
            finally:
                os.close(fd2)
            return 0

        if args.action == "write":
            if not (0 <= args.variant < len(variants)):
                print("候选编号越界", file=sys.stderr)
                return 2
            name, channel, payload = variants[args.variant]
            print(f"写入 {name} …")
            if channel == "feature":
                send_feature(fd, payload)
            else:
                os.write(fd, payload)
            print("已写入。观察面板变化；再次运行并换 --variant 可试其它封装。")
            return 0

        # scan：逐步尝试，每步后用同样的封装恢复到 100%
        input("\n按回车开始扫描（每步约 %.1f 秒，注意观察面板）…" % args.hold)
        for index, (name, channel, payload) in enumerate(variants):
            print(f"\n[{index}] {name} → 亮度 {args.level}")
            if not _send(fd, channel, payload):
                print("    发送失败，跳过该封装")
                continue
            time.sleep(args.hold)
            restore = build_variants(100)[index][2]
            _send(fd, channel, restore)
            time.sleep(0.8)
            print("    已恢复 100%")
        print("\n扫描结束。如果某一步让面板变暗/熄灭，记下编号并告诉我。")
        return 0
    finally:
        if fd is not None and fd >= 0:
            os.close(fd)


def _send(fd: int, channel: str, payload: bytes) -> bool:
    try:
        if channel == "feature":
            send_feature(fd, payload)
        else:
            os.write(fd, payload)
        return True
    except OSError as exc:
        print(f"    发送失败：{exc}")
        return False


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
