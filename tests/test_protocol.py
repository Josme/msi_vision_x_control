"""协议与封包的端到端测试：真实 socket + 独立实现的模拟服务器。"""

from __future__ import annotations

import struct
import time

import pytest

from msi_control.config import Config
from msi_control.lighting.client import OpenRGBClient
from msi_control.lighting.effects import EffectSpec, compute_frame
from msi_control.lighting.protocol import Reader, hex_to_rgb
from msi_control.lighting.service import LightingService
from tests.mock_server import MockDevice, MockOpenRGBServer


@pytest.fixture()
def server():
    with MockOpenRGBServer([MockDevice()]) as mock:
        yield mock


@pytest.fixture()
def client(server):
    client = OpenRGBClient("127.0.0.1", server.port, timeout=3.0)
    client.connect()
    yield client
    client.close()


def test_connect_and_parse_device(client, server):
    assert client.protocol == 3
    assert len(client.devices) == 1

    device = client.devices[0]
    assert device.name == "MSI MYSTIC LIGHT"
    assert device.vendor == "Micro Star International"
    assert device.type_name == "主板"
    assert [zone.name for zone in device.zones] == ["JARGB_V2_1", "EZ Debug LED"]
    assert device.zones[0].leds_count == 8
    assert device.zones[1].leds_count == 3
    assert device.led_count == 11
    assert len(device.leds) == 11

    assert [mode.name for mode in device.modes] == [
        "Direct",
        "Breathing",
        "Rainbow Wave",
        "Off",
    ]
    assert device.modes[0].brightness_max == 100
    assert device.modes[1].colors == [(255, 0, 0)]
    assert device.modes[0].is_direct
    assert device.direct_mode_index() == 0
    # active_mode 必须位于 modes 之前解析；模拟设备故意设为 2
    assert device.active_mode == 2
    assert device.active.name == "Rainbow Wave"


def test_zone_leds_payload(client, server):
    device = client.devices[0]
    client.set_zone_color(device, 0, (10, 20, 30))

    dev_id, packet_id, data = server.last(1051)
    assert dev_id == 0
    size = struct.unpack("<I", data[:4])[0]
    assert size == len(data)
    assert struct.unpack("<I", data[4:8])[0] == 0        # zone index
    count = struct.unpack("<H", data[8:10])[0]
    assert count == 8
    assert data[10:14] == bytes((10, 20, 30, 0))
    assert len(data) == 4 + 4 + 2 + 4 * 8


def test_update_leds_payload(client, server):
    device = client.devices[0]
    client.fill_all(device, (1, 2, 3))

    _dev_id, _packet_id, data = server.last(1050)
    assert struct.unpack("<I", data[:4])[0] == len(data)
    count = struct.unpack("<H", data[4:6])[0]
    assert count == len(device.leds) == 11
    assert data[6:9] == bytes((1, 2, 3))


def test_update_mode_payload(client, server):
    device = client.devices[0]
    client.apply_mode(device, 1, brightness=55, speed=30)

    _dev_id, packet_id, data = server.last(1101)
    assert packet_id == 1101
    assert struct.unpack("<I", data[:4])[0] == len(data)
    assert struct.unpack("<i", data[4:8])[0] == 1

    reader = Reader(data[8:])
    assert reader.string() == "Breathing"
    assert reader.i32() == 0                 # mode value
    assert reader.u32() == 0                 # flags
    assert (reader.u32(), reader.u32()) == (0, 100)      # speed min/max
    assert (reader.u32(), reader.u32()) == (0, 100)      # brightness min/max
    assert (reader.u32(), reader.u32()) == (0, 1)        # colors min/max
    assert reader.u32() == 30                # speed
    assert reader.u32() == 55                # brightness
    assert (reader.u32(), reader.u32()) == (0, 0)        # direction, color mode
    assert reader.u16() == 1                 # colors count
    assert reader.color() == (255, 0, 0)
    assert reader.remaining == 0


def test_protocol_fallback_to_zero():
    """服务器是协议 0 时，请求设备数据不能带版本号。"""
    with MockOpenRGBServer([MockDevice()], protocol=0) as mock:
        client = OpenRGBClient("127.0.0.1", mock.port, timeout=2.0)
        try:
            client.connect()
            assert client.protocol == 0
            device = client.devices[0]
            assert device.name == "MSI MYSTIC LIGHT"
            assert device.vendor == ""      # 协议 0 没有 vendor 字段
            assert device.zones[0].leds_count == 8
            # 协议 0 的 REQUEST_CONTROLLER_DATA 必须是 0 字节
            data_requests = [
                pkt for pkt in mock.packets if pkt[1] == 1 and pkt[0] == 0
            ]
            assert data_requests[-1][2] == b""
        finally:
            client.close()


def test_effect_frames():
    spec = EffectSpec(kind="static", color1=(200, 100, 50), brightness=0.5)
    frame = compute_frame(spec, 0.0, 4)
    assert frame == [(100, 50, 25)] * 4

    rainbow = compute_frame(EffectSpec(kind="rainbow", brightness=1.0), 1.0, 10)
    assert len(rainbow) == 10
    assert len(set(rainbow)) > 1

    off = compute_frame(EffectSpec(kind="off"), 1.0, 3)
    assert off == [(0, 0, 0)] * 3

    cool = compute_frame(EffectSpec(kind="temp", brightness=1.0), 0.0, 2, 30.0)[0]
    hot = compute_frame(EffectSpec(kind="temp", brightness=1.0), 0.0, 2, 90.0)[0]
    assert hot[0] - hot[2] > cool[0] - cool[2]  # 温度越高越偏红


def test_hex_to_rgb():
    assert hex_to_rgb("#FF3B6B") == (255, 59, 107)
    assert hex_to_rgb("00e5ff") == (0, 229, 255)
    assert hex_to_rgb("bad") == (255, 255, 255)


def test_service_simulated_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    cfg = Config(simulate=True, auto_connect=True)
    service = LightingService(cfg)
    try:
        service.start()
        deadline = time.time() + 4.0
        while time.time() < deadline:
            state = service.state()
            if state.connected and state.preview:
                break
            time.sleep(0.05)
        state = service.state()
        assert state.connected and state.simulating
        assert state.devices and state.devices[0].zones
        assert state.preview
        assert len(set(state.preview)) == 1  # 默认常亮

        service.apply_effect("rainbow")
        deadline = time.time() + 3.0
        while time.time() < deadline:
            state = service.state()
            if state.effect_running and len(set(state.preview)) > 1:
                break
            time.sleep(0.05)
        assert service.state().effect_running
        assert len(set(service.state().preview)) > 1
    finally:
        service.shutdown()
