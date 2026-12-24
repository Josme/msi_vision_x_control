"""Gtk.Application 入口。"""

from __future__ import annotations

import argparse
import logging
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from .. import APP_ID, APP_NAME, __version__  # noqa: E402
from ..backlight import BacklightService  # noqa: E402
from ..config import Config  # noqa: E402
from ..fan import FanService  # noqa: E402
from ..i18n import set_language, t  # noqa: E402
from ..lighting.service import LightingService  # noqa: E402
from ..panel import PanelBacklight  # noqa: E402
from ..stats import StatsCollector  # noqa: E402
from .dashboard import DashboardWindow  # noqa: E402
from .style import APP_CSS, DASHBOARD_CSS, load_css  # noqa: E402
from .tray import TrayIcon  # noqa: E402
from .window import ControlWindow  # noqa: E402

log = logging.getLogger(__name__)


class MsiControlApp(Gtk.Application):
    def __init__(
        self,
        cfg: Config,
        *,
        kiosk: bool = False,
        dashboard: bool = False,
        windowed: bool = False,
        page: str = "overview",
        tray: bool = False,
    ):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self.cfg = cfg
        set_language(cfg.language)
        self.kiosk = kiosk
        self.windowed = windowed
        self.open_dashboard_on_start = dashboard
        self.page = page
        self.start_in_tray = tray
        self.tray: TrayIcon | None = None
        self._first_activation = True
        self._auto_dashboard_requested = False
        self._quitting = False
        self._tray_fallback_id = 0
        self._tray_held = False

        self.collector = StatsCollector(interval=max(0.5, cfg.dashboard_interval))
        self.service = LightingService(cfg)
        self.fans = FanService(cfg, temp_provider=self.collector.cpu_temperature)
        self.backlight = BacklightService(cfg.backlight_bus, on_detect=self._save_backlight_bus)
        self.panel_backlight = PanelBacklight(cfg, simulate=cfg.simulate)
        self.window: ControlWindow | None = None
        self.dashboard_window: DashboardWindow | None = None
        self._screenshot_path: str | None = None

    # ------------------------------------------------------------ 生命周期
    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        GLib.set_prgname("msi-control")
        GLib.set_application_name(APP_NAME)
        load_css(APP_CSS)
        load_css(DASHBOARD_CSS)

        self.collector.start()
        self.service.set_temp_provider(self.collector.cpu_temperature)
        self.service.start()
        self.fans.start()
        self.backlight.start()
        if not self._screenshot_path:
            self._start_tray()

    def do_activate(self) -> None:
        first = self._first_activation
        self._first_activation = False

        if self.kiosk:
            if first:
                self._open_dashboard(None)
                if self._screenshot_path:
                    GLib.timeout_add(1500, self._take_screenshot)
                return
            self.activate_main_window()
            return

        if (
            first
            and self.start_in_tray
            and not self._screenshot_path
            and self.tray is not None
        ):
            # 开机自启：只驻留状态栏；等待托盘服务（登录时 GNOME Shell
            # 扩展可能稍晚就绪），长时间不可用再兜底打开主窗口
            self._tray_fallback_id = GLib.timeout_add(8000, self._tray_fallback)
            return

        self.activate_main_window()
        if self._screenshot_path:
            GLib.timeout_add(2500, self._take_screenshot)

    def activate_main_window(self) -> None:
        """显示主窗口；没有主窗口时创建（供托盘与二次启动调用）。"""
        if self._tray_fallback_id:
            GLib.source_remove(self._tray_fallback_id)
            self._tray_fallback_id = 0
        if self.tray is not None and not self.tray.registered and self._tray_held:
            # 没有托盘服务时不能靠 hold 保活，否则关掉窗口会留下不可见进程
            self._tray_held = False
            self.release()
        if self.window is None:
            self.window = ControlWindow(
                self,
                self.cfg,
                self.service,
                self.collector,
                self.backlight,
                self.fans,
                initial_page=self.page,
            )
            self.window.present()
            if (
                self.open_dashboard_on_start
                and not self.kiosk
                and not self._auto_dashboard_requested
            ):
                self._auto_dashboard_requested = True
                GLib.timeout_add(400, self._auto_open_dashboard)
        else:
            self.window.present()

    def should_hide_on_close(self) -> bool:
        """关闭主窗口时隐藏到状态栏，而不是退出程序。"""
        return (
            self.tray is not None
            and self.tray.registered
            and not self._quitting
        )

    def request_quit(self) -> None:
        """从状态栏菜单退出程序（执行主窗口清理并恢复风扇等状态）。"""
        if self._quitting:
            return
        self._quitting = True
        if self._tray_fallback_id:
            GLib.source_remove(self._tray_fallback_id)
            self._tray_fallback_id = 0
        if self.dashboard_window is not None:
            self.dashboard_window.close()
        if self.window is not None:
            self.window.close()
        self.quit()

    def _start_tray(self) -> None:
        try:
            self.tray = TrayIcon(
                on_open=self.activate_main_window,
                on_quit=self.request_quit,
                on_registered=self._on_tray_registered,
                on_unregistered=self._on_tray_unregistered,
            )
        except Exception as exc:
            log.warning("%s", t("无法创建状态栏图标：{error}", error=exc))
            self.tray = None
            return
        if self.start_in_tray:
            # 托盘注册是异步的；先临时保活，等注册完成或兜底打开主窗口
            self.hold()
            self._tray_held = True

    def _on_tray_registered(self) -> None:
        if self._quitting or self.tray is None:
            return
        if not self._tray_held:
            self.hold()
            self._tray_held = True

    def _on_tray_unregistered(self) -> None:
        if self._tray_held:
            self._tray_held = False
            self.release()
        # 托盘服务消失时把隐藏的主窗口重新显示出来，避免无入口不可见
        if self.window is not None and not self.window.get_visible():
            self.window.present()

    def _tray_fallback(self) -> bool:
        self._tray_fallback_id = 0
        if not (self.tray is not None and self.tray.registered):
            log.warning("%s", t("未找到状态栏托盘服务，已打开主窗口"))
            self.activate_main_window()
        return False

    def do_shutdown(self) -> None:
        if self.tray is not None:
            self.tray.close()
            self.tray = None
        self.fans.shutdown()
        self.service.shutdown()
        self.backlight.shutdown()
        self.collector.stop()
        Gtk.Application.do_shutdown(self)

    def _save_backlight_bus(self, bus: int) -> None:
        if self.cfg.backlight_bus != bus:
            self.cfg.backlight_bus = bus
            self.cfg.save()

    # ------------------------------------------------------------ 副屏
    def _auto_open_dashboard(self) -> bool:
        if self.window is not None:
            self.window.open_dashboard()
        return False

    def _open_dashboard(self, _unused) -> None:
        if self.dashboard_window is not None:
            self.dashboard_window.present()
            return
        from .monitors import pick_monitor

        monitor = pick_monitor(self.cfg)
        if monitor is None and not self.windowed:
            log.warning(t("未找到副屏，请先通过 --page display 指定显示器"))
            return
        self.dashboard_window = DashboardWindow(
            self,
            self.collector,
            self.cfg,
            monitor,
            on_close=self._dashboard_closed,
            fullscreen=not self.windowed,
            panel_backlight=self.panel_backlight,
        )

    def _dashboard_closed(self) -> None:
        self.dashboard_window = None
        tray_active = self.tray is not None and self.tray.registered
        if self.kiosk and self.window is None and not tray_active:
            self.quit()

    def rebuild_window(self, page: str = "settings") -> bool:
        """Recreate the main window so all labels use the new language."""
        old = self.window
        if old is None:
            return False
        had_dashboard = old.dashboard_open
        if had_dashboard:
            old.close_dashboard()
        new_window = ControlWindow(
            self,
            self.cfg,
            self.service,
            self.collector,
            self.backlight,
            self.fans,
            initial_page=page,
        )
        self.window = new_window
        new_window.present()
        old._skip_shutdown_cleanup = True
        old.close()
        if had_dashboard:
            new_window.open_dashboard()
        if self.tray is not None:
            self.tray.refresh()
        return False

    # ------------------------------------------------------------ 自检/截图
    def _take_screenshot(self) -> bool:
        """把界面渲染为 PNG（自检用，不依赖截图工具与 pycairo）。"""
        path = self._screenshot_path
        target = self.window or self.dashboard_window
        if not path or target is None:
            return False
        try:
            gi.require_version("Gsk", "4.0")
            gi.require_version("Graphene", "1.0")
            from gi.repository import Graphene

            widget = target.get_child()
            if widget is None:
                raise RuntimeError(t("窗口没有内容"))
            width = max(1, widget.get_width())
            height = max(1, widget.get_height())
            paintable = Gtk.WidgetPaintable.new(widget)
            snapshot = Gtk.Snapshot()
            paintable.snapshot(snapshot, width, height)
            node = snapshot.to_node()
            if node is None:
                raise RuntimeError(t("无法生成渲染节点"))

            renderer = target.get_renderer()
            if renderer is None:
                raise RuntimeError(t("窗口渲染器不可用"))
            region = Graphene.Rect().init(0, 0, width, height)
            texture = renderer.render_texture(node, region)
            texture.save_to_png(path)
            log.info(
                t(
                    "已保存界面截图：{path} ({width}x{height})",
                    path=path,
                    width=width,
                    height=height,
                )
            )
        except Exception as exc:
            log.warning("%s", t("截图失败：{error}", error=exc))
        GLib.timeout_add(300, self._quit_after_screenshot)
        return False

    def _quit_after_screenshot(self) -> bool:
        self.quit()
        return False


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="msi-control",
        description=t("MSI 机箱灯效 + 副屏仪表盘控制器"),
    )
    parser.add_argument(
        "--simulate", action="store_true", help=t("模拟灯控、风扇和前屏背光")
    )
    parser.add_argument(
        "--kiosk", action="store_true", help=t("仅全屏显示副屏仪表盘（适合开机自启）")
    )
    parser.add_argument(
        "--tray",
        action="store_true",
        help=t("启动时只驻留状态栏，不打开主窗口（适合开机自启）"),
    )
    parser.add_argument(
        "--dashboard", action="store_true", help=t("启动后立即打开副屏仪表盘")
    )
    parser.add_argument(
        "--windowed", action="store_true", help=t("仪表盘以窗口方式显示（调试用，不占满全屏）")
    )
    parser.add_argument(
        "--page",
        choices=("overview", "hub", "lighting", "fan", "display", "settings"),
        default="overview",
        help=t("启动时打开的功能页（默认性能概览）"),
    )
    parser.add_argument(
        "--screenshot",
        metavar="PATH",
        help=t("启动后把主界面保存为 PNG 并退出（自检用）"),
    )
    parser.add_argument("--debug", action="store_true", help=t("输出调试日志"))
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    cfg = Config.load()
    set_language(cfg.language)
    args = parse_args(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    if args.simulate:
        cfg.simulate = True

    app = MsiControlApp(
        cfg,
        kiosk=args.kiosk,
        dashboard=args.dashboard or cfg.auto_start_dashboard,
        windowed=args.windowed,
        page=args.page,
        tray=args.tray,
    )
    if args.screenshot:
        app._screenshot_path = args.screenshot

    # 只把程序名交给 GApplication，参数已由 argparse 处理
    return app.run([sys.argv[0]])
