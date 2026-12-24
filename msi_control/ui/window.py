"""主窗口：MSI Center 风格顶部导航 + 功能页栈。"""

from __future__ import annotations

import logging

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .. import APP_NAME, __version__  # noqa: E402
from ..config import Config  # noqa: E402
from ..display import PanelError, PanelPower  # noqa: E402
from ..fan import FanService  # noqa: E402
from ..i18n import normalize_language, set_language, t  # noqa: E402
from ..lighting.service import LightingService  # noqa: E402
from ..stats import StatsCollector  # noqa: E402
from .dashboard import DashboardWindow  # noqa: E402
from .display_page import DisplayPage  # noqa: E402
from .fan_page import FanPage  # noqa: E402
from .hub import HubPage  # noqa: E402
from .lighting import LightingPage  # noqa: E402
from .monitors import pick_monitor  # noqa: E402
from .overview import OverviewPage  # noqa: E402
from .settings import SettingsPage  # noqa: E402
from .widgets import NavTab, icon, label  # noqa: E402

log = logging.getLogger(__name__)


class ControlWindow(Gtk.ApplicationWindow):
    def __init__(
        self,
        app: Gtk.Application,
        cfg: Config,
        service: LightingService,
        collector: StatsCollector,
        backlight,
        fans: FanService,
        *,
        initial_page: str = "overview",
    ):
        super().__init__(application=app)
        self.cfg = cfg
        self.service = service
        self.collector = collector
        self.backlight = backlight
        self.fans = fans
        self.panel = PanelPower(connector="")  # 按 MSI Vision 标识定位，避免误关主屏
        self.panel_backlight = app.panel_backlight

        self._dashboard: DashboardWindow | None = None
        self._current = ""
        self._timers: dict[str, int] = {}
        self._poll_id = 0
        self._panel_next_check = 0.0
        self._skip_shutdown_cleanup = False

        self.set_default_size(cfg.window_width, cfg.window_height)
        self.add_css_class("msi-root")
        self.set_title("MSI Center")
        self._build_header()
        self._build_layout()

        self._poll_id = GLib.timeout_add(700, self._on_tick)
        self.connect("close-request", self._on_close_request)
        self._add_shortcuts()
        self.navigate(initial_page if initial_page in self._pages else "overview")

    # ------------------------------------------------------------ 顶栏
    def _build_header(self) -> None:
        header = Gtk.HeaderBar()
        header.add_css_class("msi-titlebar")
        header.set_show_title_buttons(True)
        header.pack_start(label("MSI Center"))
        self.set_titlebar(header)

    def _build_layout(self) -> None:
        content_root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content_root.add_css_class("msi-root")

        nav = Gtk.CenterBox()
        nav.add_css_class("nav-bar")
        tabs = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self._overview_tab = NavTab(
            t("性能概览"),
            "utilities-system-monitor-symbolic",
            lambda: self.navigate("overview"),
        )
        self._features_tab = NavTab(
            t("功能"),
            "applications-graphics-symbolic",
            lambda: self.navigate("hub"),
        )
        self._settings_tab = NavTab(
            t("设置"),
            "emblem-system-symbolic",
            lambda: self.navigate("settings"),
        )
        tabs.append(self._overview_tab)
        tabs.append(self._features_tab)
        tabs.append(self._settings_tab)
        nav.set_center_widget(tabs)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        actions.set_margin_end(12)
        actions.append(
            self._top_icon(
                "view-grid-symbolic", t("功能集"), lambda: self.navigate("hub")
            )
        )
        actions.append(
            self._top_icon(
                "emblem-system-symbolic", t("设置"), lambda: self.navigate("settings")
            )
        )
        actions.append(
            self._top_icon("avatar-default-symbolic", t("关于"), self._show_about)
        )
        nav.set_end_widget(actions)
        content_root.append(nav)

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_transition_duration(140)
        self._stack.set_vexpand(True)

        self._pages: dict[str, Gtk.Widget] = {
            "overview": OverviewPage(self),
            "hub": HubPage(self),
            "lighting": LightingPage(self),
            "fan": FanPage(self),
            "display": DisplayPage(self),
            "settings": SettingsPage(self),
        }
        for name, page in self._pages.items():
            self._stack.add_named(page, name)
        content_root.append(self._stack)

        self._toast_label = label("", "toast")
        self._toast_revealer = Gtk.Revealer()
        self._toast_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self._toast_revealer.set_reveal_child(False)
        self._toast_revealer.set_halign(Gtk.Align.CENTER)
        self._toast_revealer.set_valign(Gtk.Align.END)
        self._toast_revealer.set_margin_bottom(24)
        self._toast_revealer.set_child(self._toast_label)
        self._toast_revealer.set_can_target(False)

        overlay = Gtk.Overlay()
        overlay.set_child(content_root)
        overlay.add_overlay(self._toast_revealer)
        self.set_child(overlay)

    def _top_icon(self, icon_name: str, tooltip: str, callback) -> Gtk.Button:
        button = Gtk.Button()
        button.add_css_class("top-icon")
        button.set_child(icon(icon_name, 20))
        button.set_tooltip_text(tooltip)
        button.connect("clicked", lambda _b: callback())
        return button

    def _add_shortcuts(self) -> None:
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

    def _on_key(self, _controller, keyval, _keycode, state) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if ctrl and keyval in (Gdk.KEY_1, Gdk.KEY_KP_1):
            self.navigate("overview")
            return True
        if ctrl and keyval in (Gdk.KEY_2, Gdk.KEY_KP_2):
            self.navigate("hub")
            return True
        if ctrl and keyval in (Gdk.KEY_3, Gdk.KEY_KP_3):
            self.navigate("settings")
            return True
        return False

    # ------------------------------------------------------------ 导航
    def navigate(self, name: str) -> None:
        page = self._pages.get(name)
        if page is None:
            return
        if name == self._current:
            return
        self._current = name
        self._stack.set_visible_child_name(name)
        feature_pages = {"hub", "lighting", "fan", "display"}
        self._overview_tab.set_active(name == "overview")
        self._features_tab.set_active(name in feature_pages)
        self._settings_tab.set_active(name == "settings")
        on_show = getattr(page, "on_show", None)
        if callable(on_show):
            on_show()

    # ------------------------------------------------------------ 状态
    def _on_tick(self) -> bool:
        page = self._pages.get(self._current)
        if page is not None:
            refresh = getattr(page, "refresh", None)
            if callable(refresh):
                try:
                    refresh()
                except Exception as exc:  # 页面刷新异常不应终止主循环
                    log.debug(
                        "%s", t("页面刷新失败：{error}", error=exc)
                    )
        return True

    def show_toast(self, message: str) -> None:
        self._toast_label.set_text(message)
        self._toast_revealer.set_reveal_child(True)
        source = self._timers.pop("toast", None)
        if source:
            GLib.source_remove(source)

        def hide() -> bool:
            self._timers.pop("toast", None)
            self._toast_revealer.set_reveal_child(False)
            return False

        self._timers["toast"] = GLib.timeout_add(2400, hide)

    def set_backlight_debounced(self, value: int) -> None:
        bus = self.backlight.state().bus

        def apply() -> None:
            if self.backlight.state().bus == bus:
                self.backlight.set_brightness(value)

        self._debounce("backlight", 220, apply)

    def set_panel_brightness_debounced(self, value: int) -> None:
        self._debounce(
            "panel_backlight",
            180,
            lambda: self._apply_panel_brightness(value),
        )

    def _apply_panel_brightness(self, value: int) -> None:
        if not self.panel_backlight.set_brightness(value):
            self.show_toast(self.panel_backlight.state.status)
        if self._dashboard:
            self._dashboard.sync_sleep()

    @property
    def brightness_pending(self) -> bool:
        return "panel_backlight" in self._timers

    def set_panel_simulation(self, enabled: bool) -> None:
        pending = self._timers.pop("panel_backlight", None)
        if pending:
            GLib.source_remove(pending)
        self.panel_backlight.set_simulate(enabled)
        if self._dashboard:
            self._dashboard.sync_sleep()

    def toggle_panel_sleep(self) -> None:
        pending = self._timers.pop("panel_backlight", None)
        if pending:
            GLib.source_remove(pending)
        panel = self.panel_backlight
        action = panel.wake if panel.refresh().raw == 0 else panel.sleep
        if not action():
            self.show_toast(panel.state.status)
        if self._dashboard:
            self._dashboard.sync_sleep()

    def _debounce(self, key: str, delay_ms: int, callback) -> None:
        source = self._timers.pop(key, None)
        if source:
            GLib.source_remove(source)

        def run() -> bool:
            self._timers.pop(key, None)
            callback()
            return False

        self._timers[key] = GLib.timeout_add(delay_ms, run)

    # ------------------------------------------------------------ 关于
    def _show_about(self) -> None:
        dialog = Gtk.AboutDialog()
        dialog.set_transient_for(self)
        dialog.set_modal(True)
        dialog.set_program_name(APP_NAME)
        dialog.set_version(__version__)
        dialog.set_comments(
            t(
                "MSI Center 风格的 Linux 控制器：\n"
                "Mystic Light 灯效、hwmon 风扇曲线、1080×1920 副屏仪表盘。"
            )
        )
        dialog.set_license_type(Gtk.License.MIT_X11)
        dialog.set_website("https://github.com/Josme/msi_vision_x_control")
        dialog.present()

    # ------------------------------------------------------------ 副屏
    @property
    def dashboard_open(self) -> bool:
        return self._dashboard is not None

    @property
    def dashboard(self) -> DashboardWindow | None:
        return self._dashboard

    def open_dashboard(self) -> None:
        if self._dashboard is not None:
            self._dashboard.present()
            return
        monitor = pick_monitor(self.cfg)
        windowed = self.get_application().windowed
        if monitor is None and not windowed:
            self.show_toast(t("未找到副屏，请连接设备或手动选择目标显示器"))
            return
        self._dashboard = DashboardWindow(
            self.get_application(),
            self.collector,
            self.cfg,
            monitor,
            fullscreen=not windowed,
            on_close=self._dashboard_closed,
            panel_backlight=self.panel_backlight,
        )

    def close_dashboard(self) -> None:
        if self._dashboard is None:
            return
        dashboard, self._dashboard = self._dashboard, None
        dashboard.stop()
        dashboard.destroy()

    def reopen_dashboard(self) -> None:
        if not self.dashboard_open:
            return
        self.close_dashboard()
        self.open_dashboard()

    def _dashboard_closed(self) -> None:
        self._dashboard = None

    def apply_dashboard_interval(self, seconds: float) -> None:
        if self._dashboard is not None:
            self._dashboard.apply_interval(seconds)

    def change_language(self, language: str) -> None:
        """Persist and apply a new UI language, then rebuild the window."""
        code = normalize_language(language)
        if code == self.cfg.language:
            return
        self.cfg.language = code
        set_language(code)
        self.cfg.save()
        self.fans.refresh()
        self.service.refresh()
        self.backlight.refresh()
        self.panel_backlight.refresh()
        app = self.get_application()
        rebuild = getattr(app, "rebuild_window", None)
        if callable(rebuild):
            GLib.idle_add(lambda: rebuild("settings"))

    # ------------------------------------------------------------ 关闭
    def _on_close_request(self, *_args) -> bool:
        app = self.get_application()
        hide = getattr(app, "should_hide_on_close", None)
        if not self._skip_shutdown_cleanup and callable(hide) and hide():
            # 有状态栏托盘时关闭主窗口只隐藏，托盘菜单里再退出。
            # 交给 Gtk.Window 原生 hide-on-close，避免 Wayland 上手动
            # set_visible(False) 后再 present 触发协议错误。
            self.set_hide_on_close(True)
            return False
        self.set_hide_on_close(False)
        if self._poll_id:
            GLib.source_remove(self._poll_id)
            self._poll_id = 0
        for source in self._timers.values():
            GLib.source_remove(source)
        self._timers.clear()
        self.close_dashboard()
        if not self._skip_shutdown_cleanup:
            try:
                if not self.panel.is_enabled():
                    self.panel.enable()
            except PanelError:
                pass
        self.cfg.window_width = self.get_width()
        self.cfg.window_height = self.get_height()
        self.cfg.save()
        return False
