"""OpenRGB SDK 客户端（同步、线程安全）。"""

from __future__ import annotations

import socket
import struct
import threading
import time
from dataclasses import replace
from typing import Iterable

from ..i18n import t
from .protocol import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    MAGIC,
    MAX_PACKET_SIZE,
    MAX_PROTOCOL,
    PKT_CONTROLLER_COUNT,
    PKT_CONTROLLER_DATA,
    PKT_DEVICE_LIST_UPDATED,
    PKT_PROTOCOL_VERSION,
    PKT_SAVE_MODE,
    PKT_SET_CLIENT_NAME,
    PKT_SET_CUSTOM_MODE,
    PKT_UPDATE_LEDS,
    PKT_UPDATE_MODE,
    PKT_UPDATE_SINGLE_LED,
    PKT_UPDATE_ZONE_LEDS,
    Color,
    Device,
    Mode,
    make_header,
    parse_device,
    payload_update_leds,
    payload_update_mode,
    payload_update_single_led,
    payload_update_zone_leds,
    led_count_of,
)


class OpenRGBError(RuntimeError):
    """与 OpenRGB 服务器交互失败。"""


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        chunk = sock.recv(size - len(chunks))
        if not chunk:
            raise OpenRGBError(t("OpenRGB 服务器关闭了连接"))
        chunks += chunk
    return bytes(chunks)


class OpenRGBClient:
    """最小可用的 OpenRGB SDK 客户端。

    所有公开方法都在同一把可重入锁下执行，可被灯光效果线程与界面线程共用。
    """

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        client_name: str = "MSI Control",
        timeout: float = 5.0,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.client_name = client_name
        self.timeout = timeout

        self.protocol = 0          # 协商后的协议版本
        self.server_protocol = 0   # 服务器支持的最高版本
        self.devices: list[Device] = []
        self.device_list_dirty = False

        self._sock: socket.socket | None = None
        self._lock = threading.RLock()

    # ------------------------------------------------------------ 连接
    @property
    def connected(self) -> bool:
        return self._sock is not None

    def connect(self) -> "OpenRGBClient":
        with self._lock:
            self.close()
            try:
                sock = socket.create_connection(
                    (self.host, self.port), timeout=self.timeout
                )
            except OSError as exc:
                raise OpenRGBError(
                    t(
                        "无法连接 OpenRGB SDK {host}:{port}（{error}）。"
                        "请确认已运行 `openrgb --server`。",
                        host=self.host,
                        port=self.port,
                        error=exc,
                    )
                ) from exc
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(self.timeout)
            self._sock = sock
            try:
                self._negotiate()
                self.refresh()
            except Exception:
                self.close()
                raise
            return self

    def close(self) -> None:
        with self._lock:
            sock, self._sock = self._sock, None
            self.devices = []
            self.protocol = 0
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass

    def __enter__(self) -> "OpenRGBClient":
        return self.connect()

    def __exit__(self, *_exc) -> None:
        self.close()

    # ------------------------------------------------------------ 底层收发
    def _send(self, packet_id: int, payload: bytes = b"", device_id: int = 0) -> None:
        if self._sock is None:
            raise OpenRGBError(t("尚未连接 OpenRGB 服务器"))
        self._sock.sendall(make_header(device_id, packet_id, len(payload)) + payload)

    def _read_packet(self, deadline: float) -> tuple[int, int, bytes]:
        if self._sock is None:
            raise OpenRGBError(t("尚未连接 OpenRGB 服务器"))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise socket.timeout()
        self._sock.settimeout(remaining)

        magic = _recv_exact(self._sock, 4)
        if magic != MAGIC:
            raise OpenRGBError(
                t("收到非法数据（magic 不是 ORGB），连接可能已损坏")
            )
        device_id, packet_id, size = struct.unpack("<III", _recv_exact(self._sock, 12))
        if size > MAX_PACKET_SIZE:
            raise OpenRGBError(t("数据包过大：{size} 字节", size=size))
        data = _recv_exact(self._sock, size) if size else b""
        return device_id, packet_id, data

    def _request(
        self,
        packet_id: int,
        payload: bytes = b"",
        device_id: int = 0,
        expect: int | None = None,
        timeout: float | None = None,
    ) -> bytes:
        expect = packet_id if expect is None else expect
        deadline = time.monotonic() + (timeout if timeout is not None else self.timeout)
        with self._lock:
            self._send(packet_id, payload, device_id)
            while True:
                dev_id, pkt_id, data = self._read_packet(deadline)
                if pkt_id == PKT_DEVICE_LIST_UPDATED:
                    self.device_list_dirty = True
                    continue
                if pkt_id == expect and (expect != PKT_CONTROLLER_DATA or dev_id == device_id):
                    return data
                # 其它主动推送 / 无关应答直接丢弃

    def _negotiate(self) -> None:
        self._send(PKT_SET_CLIENT_NAME, self.client_name.encode("utf-8") + b"\x00")
        try:
            data = self._request(
                PKT_PROTOCOL_VERSION,
                struct.pack("<I", MAX_PROTOCOL),
                expect=PKT_PROTOCOL_VERSION,
                timeout=1.5,
            )
            self.server_protocol = struct.unpack("<I", data[:4])[0] if len(data) >= 4 else 0
        except (socket.timeout, TimeoutError):
            # 协议 0 的服务器不会回应版本请求
            self.server_protocol = 0
        self.protocol = min(MAX_PROTOCOL, self.server_protocol) if self.server_protocol else 0

    # ------------------------------------------------------------ 设备信息
    def refresh(self) -> list[Device]:
        with self._lock:
            data = self._request(PKT_CONTROLLER_COUNT, b"", 0)
            if len(data) < 4:
                raise OpenRGBError(t("控制器数量应答异常"))
            count = struct.unpack("<I", data[:4])[0]
            devices: list[Device] = []
            for index in range(count):
                payload = struct.pack("<I", self.protocol) if self.protocol >= 1 else b""
                blob = self._request(PKT_CONTROLLER_DATA, payload, index)
                devices.append(parse_device(index, blob, self.protocol))
            self.devices = devices
            self.device_list_dirty = False
            return devices

    def device(self, index: int) -> Device:
        for dev in self.devices:
            if dev.index == index:
                return dev
        raise OpenRGBError(t("设备 {index} 不存在", index=index))

    # ------------------------------------------------------------ 常规写入
    # 注意：写操作在协议 0~5 下服务器不回应答（协议 6+ 才发 ACK），
    # 因此这里只发不收，避免阻塞到超时。
    def update_leds(self, device: Device, colors: list[Color]) -> None:
        self._send(PKT_UPDATE_LEDS, payload_update_leds(colors), device.index)

    def update_zone_leds(
        self, device: Device, zone_index: int, colors: list[Color]
    ) -> None:
        self._send(
            PKT_UPDATE_ZONE_LEDS,
            payload_update_zone_leds(zone_index, colors),
            device.index,
        )

    def update_single_led(self, device: Device, led_index: int, color: Color) -> None:
        self._send(
            PKT_UPDATE_SINGLE_LED,
            payload_update_single_led(led_index, color),
            device.index,
        )

    def set_custom_mode(self, device: Device) -> None:
        self._send(PKT_SET_CUSTOM_MODE, b"", device.index)

    def apply_mode(
        self,
        device: Device,
        mode_index: int,
        *,
        brightness: int | None = None,
        speed: int | None = None,
        colors: Iterable[Color] | None = None,
        save: bool = False,
    ) -> Mode:
        """切换/更新模式。``UPDATEMODE`` 需要回传完整的 Mode 描述。"""
        with self._lock:
            if not (0 <= mode_index < len(device.modes)):
                raise OpenRGBError(
                    t("模式下标越界：{index}", index=mode_index)
                )
            mode = replace(device.modes[mode_index])
            if brightness is not None:
                mode.brightness = max(
                    mode.brightness_min,
                    min(mode.brightness_max or mode.brightness, int(brightness)),
                )
            if speed is not None and mode.has_speed:
                mode.speed = max(
                    mode.speed_min, min(mode.speed_max, int(speed))
                )
            if colors is not None:
                new_colors = list(colors)
                if new_colors:
                    mode.colors = new_colors

            payload = payload_update_mode(mode_index, mode, self.protocol)
            packet = PKT_SAVE_MODE if save else PKT_UPDATE_MODE
            self._send(packet, payload, device.index)

            device.modes[mode_index] = mode
            device.active_mode = mode_index
            return mode

    # ------------------------------------------------------------ 便捷操作
    def fill_all(self, device: Device, color: Color) -> None:
        """把所有灯珠刷成同一颜色（需设备处于 Direct 模式）。"""
        count = led_count_of(device)
        if count <= 0:
            raise OpenRGBError(t("设备没有可控制的灯珠"))
        self.update_leds(device, [color] * count)

    def set_zone_color(self, device: Device, zone_index: int, color: Color) -> None:
        zone = device.zones[zone_index]
        self.update_zone_leds(device, zone_index, [color] * max(1, zone.leds_count))
