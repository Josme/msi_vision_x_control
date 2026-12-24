"""MSI 761 直连后端与混合后端的单元测试（不发真实 HID 数据）。"""

from __future__ import annotations

from msi_control.lighting import msi761 as module
from msi_control.lighting.hybrid import HybridClient
from msi_control.lighting.msi761 import (
    MAX_LEDS,
    PACKET_SIZE,
    SETUP_PACKET,
    Msi761Controller,
    build_zone_packet,
)
from msi_control.lighting.protocol import Device


def test_setup_packet():
    assert len(SETUP_PACKET) == 290
    assert SETUP_PACKET[0] == 0x50
    assert SETUP_PACKET[-1] == 0x00


def test_zone_packet_layout():
    packet = build_zone_packet("jargb2", [(255, 0, 0)] * 2)
    assert len(packet) == PACKET_SIZE == 727
    assert packet[:7] == bytes((0x51, 0x09, 0x04, 0x01, 0x00, 0x00, MAX_LEDS))
    assert packet[7:13] == bytes((255, 0, 0, 255, 0, 0))
    assert packet[13:16] == bytes((0, 0, 0))  # 未使用的槽位保持黑色

    jaf = build_zone_packet("jaf", [(1, 2, 3)])
    assert jaf[2:4] == bytes((0x08, 0x00))


def test_brightness_scaling():
    packet = build_zone_packet("jaf", [(200, 100, 50)], brightness=50)
    assert packet[7:10] == bytes((100, 50, 25))
    assert build_zone_packet("jaf", [(200, 100, 50)], brightness=0)[7:10] == b"\x00\x00\x00"


def test_controller_zone_and_global_updates():
    controller = Msi761Controller((4, 4, 4, 2))
    controller._fd = 1  # 假装已打开，实际不会写设备
    controller._build_device()
    device = controller.devices[0]

    assert [zone.name for zone in device.zones] == [
        "JARGB 1",
        "JARGB 2",
        "JARGB 3",
        "JAF（风扇）",
    ]
    assert sum(zone.leds_count for zone in device.zones) == 14

    sent: list[bytes] = []
    controller._send = sent.append  # type: ignore[method-assign]
    controller._flush(force=True)
    assert len(sent) == 4
    assert all(packet[7:10] == b"\x00\x00\x00" for packet in sent)

    sent.clear()
    controller._last_flush = 0.0
    controller.update_zone_leds(device, 1, [(1, 2, 3)] * 4)
    assert len(sent) == 4
    assert sent[1][:7] == bytes((0x51, 0x09, 0x04, 0x01, 0x00, 0x00, MAX_LEDS))
    assert sent[1][7:10] == bytes((1, 2, 3))
    assert sent[0][7:10] == b"\x00\x00\x00"

    # 整机下发按区域拆分：4+4+4+2
    sent.clear()
    controller._last_flush = 0.0
    controller.update_leds(device, [(9, 9, 9)] * 14)
    assert len(sent) == 4
    assert sent[0][7:19] == bytes((9, 9, 9)) * 4
    assert sent[3][7:13] == bytes((9, 9, 9)) * 2
    assert sent[3][13:16] == b"\x00\x00\x00"

    # 关闭模式：全部变黑
    sent.clear()
    controller.apply_mode(device, 1)
    assert len(sent) == 4
    assert all(packet[7:10] == b"\x00\x00\x00" for packet in sent)


def test_rapid_static_and_off_are_delivered(monkeypatch):
    controller = Msi761Controller((1, 1, 1, 1))
    controller._fd = 1
    controller._build_device()
    sent = []
    monkeypatch.setattr(controller, "_send", sent.append)
    controller._flush(force=True)
    for color in [(255, 0, 0), (0, 0, 0)]:
        sent.clear()
        controller.update_leds(controller.devices[0], [color] * 4)
        assert len(sent) == 4
        assert all(packet[7:10] == bytes(color) for packet in sent)


class _FakeRGB:
    protocol = 5

    def __init__(self) -> None:
        self.devices = [Device(index=0, name="Fake Keyboard", type=5)]
        self.calls: list[str] = []
        self.connected = True

    def connect(self):
        self.connected = True
        return self

    def close(self) -> None:
        self.connected = False

    def refresh(self):
        return self.devices

    def update_leds(self, device, colors):
        self.calls.append("rgb")

    def update_zone_leds(self, device, zone_index, colors):
        self.calls.append("rgb-zone")


class _FakeMSI:
    def __init__(self) -> None:
        self.devices = [Device(index=0, name="Fake MB800", type=0)]
        self.calls: list[str] = []

    def connect(self):
        return self

    def close(self) -> None:
        pass

    def refresh(self):
        return self.devices

    def update_leds(self, device, colors):
        self.calls.append("msi")

    def update_zone_leds(self, device, zone_index, colors):
        self.calls.append("msi-zone")


def test_hybrid_routes_by_device(monkeypatch):
    monkeypatch.setattr(module, "hidraw_path", lambda: "/dev/fake-hidraw")

    hybrid = HybridClient(zone_leds=(2, 2, 2, 2))
    hybrid.rgb = _FakeRGB()  # type: ignore[assignment]
    hybrid.msi = _FakeMSI()  # type: ignore[assignment]
    hybrid.connect()

    assert len(hybrid.devices) == 2
    msi_device, rgb_device = hybrid.devices
    assert msi_device.name == "Fake MB800"
    assert rgb_device.name == "Fake Keyboard"
    assert "MSI 直连" in hybrid.status_text and "OpenRGB ×1" in hybrid.status_text

    hybrid.update_leds(msi_device, [(1, 2, 3)] * 8)
    hybrid.update_leds(rgb_device, [(1, 2, 3)] * 8)
    assert hybrid.msi.calls == ["msi"]  # type: ignore[attr-defined]
    assert hybrid.rgb.calls == ["rgb"]  # type: ignore[attr-defined]
