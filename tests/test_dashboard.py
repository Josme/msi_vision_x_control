"""GTK 集成测试。无 GTK 或桌面会话时跳过。"""

from unittest.mock import Mock

import pytest

from msi_control.config import Config
from msi_control.panel import PanelBacklight

gi = pytest.importorskip("gi")
if "4.0" not in gi.Repository.get_default().enumerate_versions("Gtk"):
    pytest.skip("需要 GTK4", allow_module_level=True)

from msi_control.ui import monitors  # noqa: E402
from msi_control.ui.dashboard import DashboardWindow, Gdk, GLib  # noqa: E402


def test_target_selection(monkeypatch):
    main = Mock()
    main.get_model.return_value = "W3408SQK"
    main.get_geometry.return_value = Mock(width=1920, height=1080)
    main.get_connector.return_value = "DP-2"
    panel = Mock()
    panel.get_model.return_value = "MSI Vision"
    panel.get_geometry.return_value = Mock(width=1080, height=1920)
    outputs = [main]
    monkeypatch.setattr(monitors, "list_monitors", lambda: outputs)
    assert monitors.pick_monitor(Config()) is None
    assert monitors.pick_monitor(Config(dashboard_monitor="DP-2")) is main
    outputs.insert(0, panel)
    assert monitors.pick_monitor(Config()) is panel
    main.get_geometry.return_value = Mock(width=1440, height=3440)
    assert monitors.pick_monitor(Config()) is panel
    assert monitors.pick_monitor(Config(dashboard_monitor="missing")) is None


@pytest.mark.skipif(Gdk.Display.get_default() is None, reason="需要桌面会话")
def test_dashboard_navigation_and_cleanup():
    collector = Mock()
    collector.latest.return_value = None
    cfg = Config(dashboard_start="clock", dashboard_rotation=5)
    window = DashboardWindow(None, collector, cfg, fullscreen=False)
    try:
        assert window.current_page == "clock"
        window._on_swipe(None, -250, 0)
        assert window.current_page == "overview"
        window._on_key(None, Gdk.KEY_Left, 0, 0)
        assert window.current_page == "clock"
        window._dots["trends"].emit("clicked")
        assert window.current_page == "trends"
        context = GLib.MainContext.default()
        context.find_source_by_id(window._rotation_id).set_ready_time(0)
        for _ in range(100):
            context.iteration(False)
            if window.current_page == "clock":
                break
        assert window.current_page == "clock"
        timer = window._rotation_id
        assert timer
    finally:
        window.stop()
        window.destroy()
    assert context.find_source_by_id(timer) is None


@pytest.mark.skipif(Gdk.Display.get_default() is None, reason="需要桌面会话")
def test_dashboard_touch_sleep_and_wake():
    collector = Mock()
    collector.latest.return_value = None
    cfg = Config(dashboard_start="trends", dashboard_rotation=5)
    window = DashboardWindow(None, collector, cfg, fullscreen=False)
    try:
        wake = Mock()
        window.set_sleeping(True, wake)
        window._on_swipe(None, -250, 0)
        window._dots["clock"].emit("clicked")
        window.reset_rotation()
        assert window.sleeping and not window._rotation_id
        assert window.current_page == "trends"
        window._wake_click.emit("released", 1, 20.0, 20.0)
        wake.assert_called_once_with()
        assert window.sleeping  # 等待主窗口确认背光已恢复
        window.set_sleeping(False)
        assert not window.sleeping and window._rotation_id
        window.set_sleeping(True, lambda: window.set_sleeping(False))
        assert window._on_key(None, Gdk.KEY_Escape, 0, 0)
        assert not window.sleeping and window.current_page == "trends"
        assert window._rotation_id
    finally:
        window.stop()
        window.destroy()


@pytest.mark.skipif(Gdk.Display.get_default() is None, reason="需要桌面会话")
def test_dashboard_sleep_button_and_external_wake():
    cfg = Config(panel_brightness=47)
    bl = PanelBacklight(cfg, simulate=True)
    collector = Mock()
    collector.latest.return_value = None
    window = DashboardWindow(None, collector, cfg, fullscreen=False, panel_backlight=bl)
    try:
        window._sleep_button.emit("clicked")
        assert bl.state.raw == 0 and window.sleeping
        window._wake_click.emit("released", 1, 12.0, 22.0)
        assert bl.state.raw == 120 and not window.sleeping
        bl.sleep()
        window._tick()
        assert window.sleeping
        bl.set_brightness(87)
        window._tick()
        assert not window.sleeping
    finally:
        window.stop()
        window.destroy()
