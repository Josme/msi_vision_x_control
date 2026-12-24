"""DDC/CI 背光协议单元测试（真实应答样本来自该面板）。"""

from __future__ import annotations

from msi_control.backlight import (
    VCP_BRIGHTNESS,
    DdcDisplay,
    encode_request,
    parse_edid,
    parse_get_vcp,
)


def test_encode_get_brightness():
    packet = encode_request([0x01, VCP_BRIGHTNESS])
    assert packet[:4] == bytes((0x51, 0x82, 0x01, 0x10))
    assert len(packet) == 5
    assert packet == bytes.fromhex("51 82 01 10 ac")


def test_encode_set_brightness():
    packet = encode_request([0x03, VCP_BRIGHTNESS, 0x00, 0x64])
    assert packet[:6] == bytes((0x51, 0x84, 0x03, 0x10, 0x00, 0x64))
    assert packet == bytes.fromhex("51 84 03 10 00 64 cc")


def test_no_ddc_fallback_to_main(monkeypatch):
    from msi_control import backlight

    main = DdcDisplay(16, "W3408SQK", "TGD", supports_brightness=True)
    panel = DdcDisplay(11, "MSI Vision", "MSI")
    screens = [main, panel]
    monkeypatch.setattr(backlight, "enumerate_displays", lambda: screens)
    service = backlight.BacklightService()
    service._do_detect()
    assert service.state().selected == panel
    assert not service.state().available
    screens.pop()
    service._do_detect()
    assert service.state().selected is None
    assert not service.state().available


def test_parse_real_reply():
    # 实测应答：最大 100，当前 80
    reply = bytes.fromhex("6e8802001000006400509000")
    assert parse_get_vcp(reply) == (80, 100)


def test_parse_rejects_garbage():
    assert parse_get_vcp(b"") is None
    assert parse_get_vcp(bytes.fromhex("0000000000000000000000")) is None
    # 错误码非 0
    bad = bytearray.fromhex("6e8802001000006400509000")
    bad[3] = 0x01
    assert parse_get_vcp(bytes(bad)) is None
    # 最大值为 0
    zero = bytearray.fromhex("6e8802001000006400509000")
    zero[6] = zero[7] = 0
    assert parse_get_vcp(bytes(zero)) is None


def _make_edid(name: str, width_cm: int = 80, height_cm: int = 34) -> bytes:
    edid = bytearray(128)
    edid[:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    packed = ((ord("M") - 64) << 10) | ((ord("S") - 64) << 5) | (ord("I") - 64)
    edid[8] = (packed >> 8) & 0xFF
    edid[9] = packed & 0xFF
    edid[10], edid[11] = 0x08, 0x34  # product 0x3408
    edid[21], edid[22] = width_cm, height_cm
    payload = name.encode("ascii")[:13].ljust(13, b" ")
    edid[54:59] = b"\x00\x00\x00\xfc\x00"
    edid[59:72] = payload
    return bytes(edid)


def test_parse_edid():
    info = parse_edid(_make_edid("W3408SQK"))
    assert info is not None
    assert info["vendor"] == "MSI"
    assert info["product"] == 0x3408
    assert info["name"] == "W3408SQK"
    assert (info["width_cm"], info["height_cm"]) == (80, 34)

    assert parse_edid(b"") is None
    assert parse_edid(b"\x00" * 128) is None
    # 名称缺失时回退到 vendor + 产品号
    blank = bytearray(_make_edid("X"))
    blank[54:72] = b"\x00" * 18
    info2 = parse_edid(bytes(blank))
    assert info2 is not None and "MSI" in info2["name"]


def test_display_label():
    supported = DdcDisplay(
        bus=16,
        name="W3408SQK",
        vendor="MSI",
        width_cm=80,
        height_cm=34,
        supports_brightness=True,
        current=80,
        maximum=100,
    )
    assert "W3408SQK" in supported.label
    assert "i2c-16" in supported.label
    assert "不支持" not in supported.label

    unsupported = DdcDisplay(
        bus=11, name="MSI Vision", vendor="MSI", supports_brightness=False
    )
    assert "不支持亮度" in unsupported.label
