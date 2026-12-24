"""一个最小可用的 OpenRGB SDK 模拟服务器（协议 3）。

用于在没有真实硬件时验证客户端的解析与封包是否正确。这里刻意不复用
``msi_control.lighting.protocol`` 的 Writer，而是用 struct 手工拼装，
避免「自己编码、自己解码」的自证循环。
"""

from __future__ import annotations

import socket
import struct
import threading
import time


def _string(text: str) -> bytes:
    data = text.encode("utf-8") + b"\x00"
    return struct.pack("<H", len(data)) + data


def _mode(
    name: str,
    protocol: int = 3,
    brightness_max: int = 100,
    colors: tuple = (),
) -> bytes:
    out = _string(name)
    out += struct.pack("<i", 0)          # mode_value（协议 <6）
    out += struct.pack("<I", 0)          # flags
    out += struct.pack("<II", 0, 100)    # speed min/max
    if protocol >= 3:
        out += struct.pack("<II", 0, brightness_max)  # brightness min/max
    out += struct.pack("<II", 0, len(colors))         # colors min/max
    out += struct.pack("<I", 40)         # speed
    if protocol >= 3:
        out += struct.pack("<I", 80)     # brightness
    out += struct.pack("<II", 0, 0)      # direction, color_mode
    out += struct.pack("<H", len(colors))
    for color in colors:
        out += bytes(color + (0,))
    return out


def _zone(name: str, leds: int) -> bytes:
    return (
        _string(name)
        + struct.pack("<i", 1)                 # type: linear
        + struct.pack("<III", 1, 240, leds)    # leds min/max/count（u32!）
        + struct.pack("<H", 0)                 # matrix map length
    )


def _led(name: str) -> bytes:
    return _string(name) + struct.pack("<I", 0)


class MockDevice:
    def __init__(
        self,
        name: str = "MSI MYSTIC LIGHT",
        vendor: str = "Micro Star International",
        zones: tuple[tuple[str, int], ...] = (("JARGB_V2_1", 8), ("EZ Debug LED", 3)),
        active_mode: int = 2,
    ):
        self.name = name
        self.vendor = vendor
        self.zones = zones
        self.active_mode = active_mode

    def payload(self, protocol: int = 3) -> bytes:
        modes = [
            _mode("Direct", protocol),
            _mode("Breathing", protocol, colors=((255, 0, 0),)),
            _mode("Rainbow Wave", protocol),
            _mode("Off", protocol, brightness_max=0),
        ]
        body = struct.pack("<i", 0)  # device type: motherboard
        body += _string(self.name)
        if protocol >= 1:
            body += _string(self.vendor)
        body += _string("mock controller")
        body += _string("1.0")
        body += _string("SN-0001")
        body += _string("mock://device")

        body += struct.pack("<H", len(modes)) + struct.pack("<i", self.active_mode)  # num_modes + active_mode
        body += b"".join(modes)

        body += struct.pack("<H", len(self.zones))
        body += b"".join(_zone(name, count) for name, count in self.zones)

        leds = [_led(f"{name} {i + 1}") for name, count in self.zones for i in range(count)]
        body += struct.pack("<H", len(leds)) + b"".join(leds)
        body += struct.pack("<H", 0)  # device colors

        return struct.pack("<I", len(body) + 4) + body


class MockOpenRGBServer:
    def __init__(self, devices: list[MockDevice] | None = None, protocol: int = 3):
        self.devices = devices or [MockDevice()]
        self.protocol = protocol
        self.packets: list[tuple[int, int, bytes]] = []
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(1)
        self._sock.settimeout(5.0)
        self.port = self._sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error: Exception | None = None

    # ------------------------------------------------------------ 生命周期
    def start(self) -> "MockOpenRGBServer":
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def __enter__(self) -> "MockOpenRGBServer":
        return self.start()

    def __exit__(self, *_exc) -> None:
        self.stop()

    # ------------------------------------------------------------ 服务线程
    @staticmethod
    def _recv_exact(conn: socket.socket, size: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < size:
            try:
                chunk = conn.recv(size - len(buf))
            except (socket.timeout, OSError):
                return None
            if not chunk:
                return None
            buf += chunk
        return bytes(buf)

    @staticmethod
    def _reply(conn: socket.socket, device_id: int, packet_id: int, payload: bytes) -> None:
        conn.sendall(b"ORGB" + struct.pack("<III", device_id, packet_id, len(payload)) + payload)

    def _serve(self) -> None:
        try:
            conn, _addr = self._sock.accept()
        except (socket.timeout, OSError):
            return
        conn.settimeout(0.5)
        with conn:
            while not self._stop.is_set():
                header = self._recv_exact(conn, 16)
                if header is None:
                    continue
                magic, device_id, packet_id, size = struct.unpack("<4sIII", header)
                if magic != b"ORGB":
                    break
                data = self._recv_exact(conn, size) if size else b""
                if data is None:
                    break
                self.packets.append((device_id, packet_id, data))

                if packet_id == 40:
                    self._reply(conn, 0, 40, struct.pack("<I", self.protocol))
                elif packet_id == 0:
                    self._reply(conn, 0, 0, struct.pack("<I", len(self.devices)))
                elif packet_id == 1:
                    protocol = (
                        struct.unpack("<I", data[:4])[0] if len(data) == 4 else 0
                    )
                    protocol = min(protocol, self.protocol)
                    self._reply(conn, device_id, 1, self.devices[device_id].payload(protocol))
                # 其余写操作：协议 <6 不应答（只有 ACK 在协议 6+ 出现）

    # ------------------------------------------------------------ 查询
    def packets_of(self, packet_id: int) -> list[tuple[int, int, bytes]]:
        return [item for item in self.packets if item[1] == packet_id]

    def wait_for(
        self, packet_id: int, timeout: float = 2.0
    ) -> tuple[int, int, bytes]:
        """写操作是异步发送的，这里等服务器线程真正收到再断言。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            matches = self.packets_of(packet_id)
            if matches:
                return matches[-1]
            time.sleep(0.01)
        raise AssertionError(f"未收到数据包 {packet_id}，已收到：{self.packets}")

    def last(self, packet_id: int) -> tuple[int, int, bytes]:
        return self.wait_for(packet_id)
