#!/usr/bin/env python3
"""前屏背光 HMI 协议探针（实验性，只改亮度，不碰显示拓扑）。

旧面板的候选 HMI 帧。MS-B921 通过 NCT6687D 控制背光，禁止对其使用本探针。

    6B 5A <cmd> 00 <arg32 LE> <data...>

其中 SetBackLight 使用 cmd=0x18、arg=4、data=亮度(0~100, LE32)。
候选 HID 通道：

* 222a:0001 的 output report 0x03（64 字节）
* 222a:0001 的 feature report 0x06（257 字节）
* 1462:922c / 0db0:* 的 output report 0x01（64 字节，B922/7G15 面板）

用法（需要 root 或 hidraw udev 权限）：

    sudo python3 tools/panel_hmi_probe.py list
    sudo python3 tools/panel_hmi_probe.py probe
    sudo python3 tools/panel_hmi_probe.py set 30 --vid 222a --pid 0001 \
        --transport output3

`probe` 会按 100% → 30% → 0% → 100% 依次发送；观察前屏是否变暗/熄灭。
如果某个通道有效，记下输出的 transport 名称。
"""

from __future__ import annotations

import argparse
import fcntl
import glob
import os
import re
import struct
import sys
import time
from pathlib import Path


def hidio_csfeature(size: int) -> int:
    return (3 << 30) | (size << 16) | (ord("H") << 8) | 0x06

CANDIDATES = (
    (0x222A, 0x0001, "ILITEK 触摸屏 / MSI Vision 前屏"),
    (0x1462, 0x922C, "MSI B922 前屏控制器"),
)

TRANSPORTS = {
    "output1": ("output", 0x01, 64),
    "output3": ("output", 0x03, 64),
    "feature6": ("feature", 0x06, 257),
}


def find_hidraw(vid: int, pid: int | None = None) -> list[str]:
    result = []
    for uevent in glob.glob("/sys/class/hidraw/hidraw*/device/uevent"):
        try:
            text = open(uevent, "r", encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        match = re.search(r"HID_ID=0003:([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8})", text)
        if not match:
            continue
        found_vid, found_pid = int(match.group(1), 16), int(match.group(2), 16)
        if found_vid == vid and (pid is None or found_pid == pid):
            result.append("/dev/" + uevent.split("/")[4])
    return result


def hidraw_entries() -> list[tuple[int, int, str]]:
    """返回 (vid, pid, /dev/hidrawN)。"""
    result: list[tuple[int, int, str]] = []
    for uevent in glob.glob("/sys/class/hidraw/hidraw*/device/uevent"):
        try:
            text = open(uevent, "r", encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        match = re.search(r"HID_ID=0003:([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8})", text)
        if not match:
            continue
        result.append(
            (
                int(match.group(1), 16),
                int(match.group(2), 16),
                "/dev/" + uevent.split("/")[4],
            )
        )
    return result


def hmi_frame(command: int, arg: int = 0, data: bytes = b"") -> bytes:
    """63 字节 HMI 帧（不含 HID report ID）。"""
    frame = bytearray(63)
    frame[0] = 0x6B
    frame[1] = 0x5A
    frame[2] = command & 0xFF
    frame[3] = 0
    struct.pack_into("<I", frame, 4, arg & 0xFFFFFFFF)
    frame[8 : 8 + len(data)] = data[: 63 - 8]
    return bytes(frame)


def set_backlight_payload(level: int) -> bytes:
    level = max(0, min(100, int(level)))
    return hmi_frame(0x18, 4, struct.pack("<I", level))


def send(transport: str, fd: int, frame: bytes) -> None:
    kind, report_id, size = TRANSPORTS[transport]
    if kind == "output":
        buf = bytearray(size)
        buf[0] = report_id
        buf[1 : 1 + len(frame)] = frame
        os.write(fd, bytes(buf))
    else:
        buf = bytearray(size)
        buf[0] = report_id
        buf[1 : 1 + len(frame)] = frame
        fcntl.ioctl(fd, hidio_csfeature(size), buf)


def open_and_send(transport: str, vid: int, pid: int | None, level: int) -> bool:
    nodes = find_hidraw(vid, pid)
    if not nodes:
        print(f"未找到 {vid:04x}:{pid if pid is not None else '????'} 的 hidraw")
        return False
    for node in nodes:
        try:
            fd = os.open(node, os.O_RDWR)
        except PermissionError:
            print(f"没有权限打开 {node}；请用 sudo 或安装 hidraw udev 规则")
            continue
        try:
            send(transport, fd, set_backlight_payload(level))
            print(f"{node} {transport} -> 亮度 {level}%")
        except OSError as exc:
            print(f"{node} {transport} 失败：{exc}")
            continue
        finally:
            os.close(fd)
        return True
    return False


def list_devices() -> None:
    entries = hidraw_entries()
    for vid, pid, label in CANDIDATES:
        nodes = [node for evid, epid, node in entries if evid == vid and epid == pid]
        print(f"{vid:04x}:{pid:04x} {label}: {', '.join(nodes) or '未找到'}")
    extra = [
        (vid, pid, node)
        for vid, pid, node in entries
        if vid not in {candidate[0] for candidate in CANDIDATES}
        and vid in (0x0DB0, 0x1462)
    ]
    for vid, pid, node in extra:
        print(f"{vid:04x}:{pid:04x} 其他 MSI 面板候选: {node}")


def probe() -> int:
    any_sent = False
    entries = hidraw_entries()
    targets = list(CANDIDATES)
    targets += [
        (vid, pid, f"MSI 面板 {vid:04x}:{pid:04x}")
        for vid, pid, node in entries
        if vid == 0x0DB0
    ]
    for vid, pid, label in targets:
        nodes = find_hidraw(vid, pid)
        if not nodes:
            continue
        transports = (
            ("output3", "feature6") if vid == 0x222A else ("output1",)
        )
        for transport in transports:
            print(f"\n=== {label} {transport} ===")
            for level in (100, 30, 0, 100):
                if open_and_send(transport, vid, pid, level):
                    any_sent = True
                time.sleep(1.0)
    if not any_sent:
        print("\n没有找到可用的候选通道；请把上面的 list 输出发回来。")
        return 1
    print("\n如果某个通道让前屏变暗/熄灭，请记录对应的 transport。")
    return 0


def parse_hex(value: str) -> int:
    return int(value, 16)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="MSI 前屏背光 HMI 协议探针")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="列出候选 hidraw")
    sub.add_parser("probe", help="依次尝试候选通道（100/30/0/100）")
    set_parser = sub.add_parser("set", help="设置亮度")
    set_parser.add_argument("level", type=int)
    set_parser.add_argument("--vid", type=parse_hex, default=0x222A)
    set_parser.add_argument("--pid", type=parse_hex, default=0x0001)
    set_parser.add_argument(
        "--transport", choices=tuple(TRANSPORTS), default="output3"
    )
    args = parser.parse_args(argv)

    if args.action == "list":
        list_devices()
        return 0
    if Path("/sys/class/dmi/id/board_name").read_text().strip() == "MS-B921":
        parser.error("MS-B921 使用 EC 背光，请改用 python3 -m msi_control.panel status")
    if args.action == "probe":
        return probe()
    ok = open_and_send(args.transport, args.vid, args.pid, args.level)
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
