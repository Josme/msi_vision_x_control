"""MS-B921 专用背光属性。测试不访问实体硬件。"""

import pytest

from msi_control import panel
from msi_control.config import Config


@pytest.fixture
def node(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(panel, "HWMON_ROOT", tmp_path)
    monkeypatch.setattr(panel, "PANEL_DEVICE", tmp_path / "nct6683.2592")
    monkeypatch.setattr(panel, "CUSTOMER_ID", tmp_path / "vision_customer_id")
    hw = tmp_path / "hwmon9"
    hw.mkdir()
    (hw / "name").write_text("nct6687\n")
    path = hw / panel.ATTRIBUTE
    path.write_text("221\n")
    return path


def test_rounding():
    assert [panel.to_raw(p) for p in (0, 30, 50, 70, 87, 100)] == [0, 77, 128, 179, 222, 255]
    assert all(panel.to_percent(panel.to_raw(p)) == p for p in range(101))
    with pytest.raises(ValueError):
        panel.to_raw(101)


def test_only_dedicated_node(node):
    (node.parent / "name").write_text("nct6799")
    extra = node.parent.parent / "intel_backlight"
    extra.mkdir()
    (extra / "brightness").write_text("31")
    bl = panel.PanelBacklight(Config())
    assert not bl.refresh().available
    assert not bl.set_brightness(30)
    assert node.read_text().strip() == "221"
    assert (extra / "brightness").read_text() == "31"


def test_missing_extension_and_unbound_controller(node):
    node.unlink()
    control = panel.PanelBacklight(Config())
    assert "未找到" in control.refresh().status
    panel.PANEL_DEVICE.mkdir()
    assert "未绑定" in control.refresh().status
    panel.CUSTOMER_ID.write_text("-1\n")
    assert "未匹配" in control.refresh().status
    panel.CUSTOMER_ID.write_text("2053\n")
    assert not control.set_brightness(30)
    assert "0x0805" in control.state.status
    assert not node.exists()
    assert panel.CUSTOMER_ID.read_text() == "2053\n"


def test_read_write_control(node):
    bl = panel.PanelBacklight(Config())
    assert bl.refresh().brightness == 87
    assert bl.set_brightness(30)
    assert node.read_text() == "77\n"
    assert bl.state.raw == 77
    assert Config.load().panel_brightness == 30


def test_sleep_wake_exact_across_processes(node):
    assert panel.main(["off"]) == 0
    assert node.read_text() == "0\n"
    assert panel.main(["off"]) == 0
    assert Config.load().panel_restore_raw == 221
    assert panel.main(["on"]) == 0
    assert node.read_text() == "221\n"
    assert panel.main(["set", "0"]) == 0
    assert panel.main(["set", "47"]) == 0
    assert node.read_text() == "120\n"


def test_open_dashboard_wakes_at_latest_cli_brightness(node):
    dashboard = panel.PanelBacklight(Config.load())
    assert dashboard.set_brightness(80)
    assert panel.main(["set", "47"]) == 0
    assert panel.main(["off"]) == 0
    assert dashboard.wake()
    assert node.read_text() == "120\n"
    assert dashboard.cfg.panel_restore_raw == 120
    assert dashboard.cfg.panel_brightness == 47


def test_empty_or_invalid_readback(node):
    for bad in ("", "-1", "256", "error"):
        node.write_text(bad)
        assert panel.main(["set", "88"]) == 1
        assert node.read_text() == bad


def test_rejected_readback_and_denied_write(node, monkeypatch):
    bl = panel.PanelBacklight(Config())
    monkeypatch.setattr(type(node), "write_text", lambda *args: 3)
    assert not bl.set_brightness(55)
    assert "回读" in bl.state.status
    assert bl.state.raw == 221
    monkeypatch.setattr(panel.os, "access", lambda *_: False)
    assert not bl.sleep()
    assert bl.state.raw == 221
    assert "只读" in bl.state.status


def test_test_command_restores_after_interrupt(node, monkeypatch):
    def interrupt(_):
        assert node.read_text() == "208\n"
        raise KeyboardInterrupt

    monkeypatch.setattr(panel.time, "sleep", interrupt)
    with pytest.raises(KeyboardInterrupt):
        panel.main(["test"])
    assert node.read_text().strip() == "221"


def test_simulation_stays_local(node):
    bl = panel.PanelBacklight(Config(), simulate=True)
    assert bl.set_brightness(47)
    assert bl.sleep() and bl.state.raw == 0
    assert bl.wake() and bl.state.brightness == 47
    assert node.read_text().strip() == "221"
