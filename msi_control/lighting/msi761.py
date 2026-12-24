"""MSI MB800 / 761 字节协议直连后端（1462:921b，Nuvoton MCU）。

本模块让程序绕过 OpenRGB，直接通过 ``/dev/hidrawN`` 的 HID feature report
控制机箱灯光（仅 HID，不涉及 SMBus/PCI 写入）：

    配置包  report 0x50，290 字节（18 行 × 16 字节 + 结尾 0x00）
    灯效包  report 0x51，727 字节 = 7 字节头 + 240 颗灯珠 × RGB
      JARGB1 hdr0=0x04 hdr1=0x00
      JARGB2 hdr0=0x04 hdr1=0x01
      JARGB3 hdr0=0x04 hdr1=0x02
      JAF    hdr0=0x08 hdr1=0x00
      hdr2 = 240（固定槽位数）

对上层暴露与 :class:`OpenRGBClient` 相同的最小接口（devices / apply_mode /
update_leds / update_zone_leds），因此现有的灯效引擎与界面无需改动。
"""

from __future__ import annotations

import fcntl
import glob
import os
import re
import threading
import time

from ..i18n import t
from .client import OpenRGBError
from .protocol import Color, Device, LED, Mode, Zone

VID = 0x1462
PID = 0x921B

MAX_LEDS = 240
PACKET_SIZE = 7 + MAX_LEDS * 3  # 727
MIN_FLUSH_INTERVAL = 0.04       # 约 25 帧/秒，避免刷爆 MCU

ZONE_ORDER = ("jargb1", "jargb2", "jargb3", "jaf")
ZONE_TITLES = {
    "jargb1": "JARGB 1",
    "jargb2": "JARGB 2",
    "jargb3": "JARGB 3",
    "jaf": "JAF（风扇）",
}
ZONE_HEADER = {
    "jargb1": (0x04, 0x00),
    "jargb2": (0x04, 0x01),
    "jargb3": (0x04, 0x02),
    "jaf": (0x08, 0x00),
}

# 配置包内容来自 OpenRGB 的 MSIMysticLight761 / SignalRGB 逆向结果
SETUP_PACKET = bytes.fromhex(
    "5009ff000000ff000000ffffffff03157809ff000000ff000000ffffffff0315"
    "7809ff000000ff000000ffffffff03157809ff000000ff000000ffffffff0315"
    "7809ff000000ff000000ffffffff03951e090000000000000000000000000094"
    "1e09ff000000ff000000ffffffff03951e090000000000000000000000000094"
    "1e0900000000000000000000000000941e09ff000000ff000000ffffffff0395"
    "1e0900000000000000000000000000941e090000000000000000000000000094"
    "1e0900000000000000000000000000941e090000000000000000000000000094"
    "1e0900000000000000000000000000941e090000000000000000000000000094"
    "1e0900000000000000000000000000941e09ff000000ff000000ffffffff0395"
    "1e00"
)


def hidraw_path() -> str | None:
    """按 HID_ID 找到 1462:921B 对应的 /dev/hidrawN。"""
    for uevent in glob.glob("/sys/class/hidraw/hidraw*/device/uevent"):
        try:
            text = open(uevent, "r", encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        match = re.search(r"HID_ID=0003:([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8})", text)
        if not match:
            continue
        if int(match.group(1), 16) == VID and int(match.group(2), 16) == PID:
            return "/dev/" + uevent.split("/")[4]
    return None


def hidioctl_set_feature(length: int) -> int:
    return (3 << 30) | (length << 16) | (ord("H") << 8) | 0x06


def hidioctl_get_feature(length: int) -> int:
    return (3 << 30) | (length << 16) | (ord("H") << 8) | 0x07


def build_zone_packet(
    zone: str, colors: list[Color], brightness: int = 100
) -> bytes:
    """构造 727 字节灯效包（未点亮的槽位保持黑色）。"""
    hdr0, hdr1 = ZONE_HEADER[zone]
    packet = bytearray(PACKET_SIZE)
    packet[0] = 0x51
    packet[1] = 0x09
    packet[2] = hdr0
    packet[3] = hdr1
    packet[4] = 0x00
    packet[5] = 0x00
    packet[6] = MAX_LEDS
    factor = max(0, min(100, int(brightness))) / 100.0
    for index, color in enumerate(colors[:MAX_LEDS]):
        offset = 7 + index * 3
        packet[offset] = int(color[0] * factor)
        packet[offset + 1] = int(color[1] * factor)
        packet[offset + 2] = int(color[2] * factor)
    return bytes(packet)


class Msi761Controller:
    """直连 Nuvoton MCU 的主板灯控。

    灯珠数量按通道配置（默认 JARGB 60/60/60、JAF 8），仅影响渐变类效果的
    有效灯珠数；未配置的槽位始终发黑色。
    """

    protocol = 0

    def __init__(
        self,
        zone_leds: tuple[int, int, int, int] = (60, 60, 60, 8),
        name: str = "MSI MB800（Nuvoton MCU）",
    ) -> None:
        counts = [max(1, min(MAX_LEDS, int(count))) for count in zone_leds]
        counts = counts[: len(ZONE_ORDER)]
        counts.extend([1] * (len(ZONE_ORDER) - len(counts)))
        self.zone_leds = counts
        self.name = name
        self._fd: int | None = None
        self._path = ""
        self._brightness = 100
        self._active = 0
        self._zone_colors: list[list[Color]] = [
            [(0, 0, 0)] * count for count in self.zone_leds
        ]
        self._device: Device | None = None
        self._last_flush = 0.0
        self._lock = threading.RLock()

    # ------------------------------------------------------------ 生命周期
    @staticmethod
    def available() -> bool:
        return hidraw_path() is not None

    @property
    def connected(self) -> bool:
        return self._fd is not None

    @property
    def devices(self) -> list[Device]:
        return [self._device] if self._device is not None else []

    def connect(self) -> "Msi761Controller":
        with self._lock:
            self.close()
            path = hidraw_path()
            if not path:
                raise OpenRGBError(
                    t("未找到 1462:921b 的 hidraw 节点（确认 USB 设备存在）")
                )
            try:
                fd = os.open(path, os.O_RDWR)
            except PermissionError as exc:
                raise OpenRGBError(
                    t(
                        "没有权限访问 {path}：请安装 udev 规则（./install.sh）"
                        "或重新插拔 USB 设备",
                        path=path,
                    )
                ) from exc
            except OSError as exc:
                raise OpenRGBError(
                    t("打开 {path} 失败：{error}", path=path, error=exc)
                ) from exc

            self._fd = fd
            self._path = path
            try:
                self._send(SETUP_PACKET)
                self._build_device()
                self._flush(force=True)
            except Exception:
                self.close()
                raise
            return self

    def close(self) -> None:
        with self._lock:
            fd, self._fd = self._fd, None
            self._device = None
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def refresh(self) -> list[Device]:
        return self.devices

    # ------------------------------------------------------------ 协议收发
    def _send(self, payload: bytes) -> None:
        if self._fd is None:
            raise OpenRGBError(t("MSI 灯控未连接"))
        try:
            fcntl.ioctl(self._fd, hidioctl_set_feature(len(payload)), payload)
        except OSError as exc:
            raise OpenRGBError(
                t("发送 HID 数据失败：{error}", error=exc)
            ) from exc

    def read_feature(self, length: int = PACKET_SIZE) -> bytes:
        if self._fd is None:
            raise OpenRGBError(t("MSI 灯控未连接"))
        buf = bytearray(length)
        buf[0] = 0x51
        try:
            fcntl.ioctl(self._fd, hidioctl_get_feature(length), buf, True)
        except OSError as exc:
            raise OpenRGBError(
                t("读取 HID 数据失败：{error}", error=exc)
            ) from exc
        return bytes(buf)

    def _flush(self, force: bool = False) -> None:
        if self._fd is None:
            return
        now = time.monotonic()
        # 静态颜色和关灯只发一次，工作线程等待下一帧，不能丢弃最终状态。
        remaining = MIN_FLUSH_INTERVAL - (now - self._last_flush)
        if not force and remaining > 0:
            time.sleep(remaining)
        self._last_flush = time.monotonic()
        for zone, colors in zip(ZONE_ORDER, self._zone_colors):
            self._send(build_zone_packet(zone, colors, self._brightness))

    # ------------------------------------------------------------ 设备模型
    def _build_device(self) -> None:
        zones: list[Zone] = []
        leds: list[LED] = []
        for zone, count in zip(ZONE_ORDER, self.zone_leds):
            title = ZONE_TITLES[zone]
            zones.append(
                Zone(
                    name=title,
                    type=1,
                    leds_min=1,
                    leds_max=MAX_LEDS,
                    leds_count=count,
                )
            )
            leds.extend(LED(name=f"{title} {i + 1}") for i in range(count))

        self._device = Device(
            index=0,
            type=0,  # motherboard
            name=self.name,
            vendor="Micro-Star International",
            description="Nuvoton MCU · 761-byte protocol",
            version="",
            serial="",
            location=self._path,
            modes=[
                Mode(
                    name="Direct",
                    brightness_min=0,
                    brightness_max=100,
                    brightness=self._brightness,
                    colors_min=0,
                    colors_max=0,
                ),
                Mode(name="Off", brightness_min=0, brightness_max=0),
            ],
            active_mode=self._active,
            zones=zones,
            leds=leds,
        )

    # ------------------------------------------------------------ 写灯效
    def set_custom_mode(self, device: Device) -> None:
        return

    def apply_mode(
        self,
        device: Device,
        mode_index: int,
        *,
        brightness: int | None = None,
        speed: int | None = None,
        colors=None,
        save: bool = False,
    ) -> Mode:
        with self._lock:
            if not (0 <= mode_index < len(device.modes)):
                raise OpenRGBError(
                    t("模式下标越界：{index}", index=mode_index)
                )
            mode = device.modes[mode_index]
            if brightness is not None:
                self._brightness = max(0, min(100, int(brightness)))
            if mode.name.lower() == "off":
                self._zone_colors = [
                    [(0, 0, 0)] * count for count in self.zone_leds
                ]
            device.active_mode = mode_index
            self._active = mode_index
            self._flush(force=True)
            return mode

    def update_zone_leds(
        self, device: Device, zone_index: int, colors: list[Color]
    ) -> None:
        with self._lock:
            if not (0 <= zone_index < len(self.zone_leds)):
                raise OpenRGBError(
                    t("区域下标越界：{index}", index=zone_index)
                )
            count = self.zone_leds[zone_index]
            padded = list(colors)[:count]
            padded.extend([(0, 0, 0)] * (count - len(padded)))
            self._zone_colors[zone_index] = padded
            self._flush()

    def update_leds(self, device: Device, colors: list[Color]) -> None:
        with self._lock:
            values = list(colors)
            offset = 0
            for index, count in enumerate(self.zone_leds):
                chunk = values[offset : offset + count]
                chunk.extend([(0, 0, 0)] * (count - len(chunk)))
                self._zone_colors[index] = chunk
                offset += count
            self._flush()

    def update_single_led(self, device: Device, led_index: int, color: Color) -> None:
        offset = 0
        for index, count in enumerate(self.zone_leds):
            if led_index < offset + count:
                local = led_index - offset
                colors = list(self._zone_colors[index])
                colors[local] = color
                self.update_zone_leds(device, index, colors)
                return
            offset += count
        raise OpenRGBError(t("灯珠下标越界：{index}", index=led_index))

    def set_zone_color(self, device: Device, zone_index: int, color: Color) -> None:
        count = self.zone_leds[zone_index]
        self.update_zone_leds(device, zone_index, [color] * count)
