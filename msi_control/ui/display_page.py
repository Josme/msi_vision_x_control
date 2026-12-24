"""AI HMI 副屏页：显示器、仪表盘、亮度与前屏电源。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from ..config import DASHBOARD_PAGES  # noqa: E402
from ..display import PanelError  # noqa: E402
from ..i18n import t  # noqa: E402
from .monitors import list_monitors, monitor_label, pick_monitor  # noqa: E402
from .widgets import (  # noqa: E402
    DashboardPreview,
    Panel,
    color_button,
    label,
    page_header,
    page_root,
    scroll,
    spacer,
    switch,
    vbox,
    wrap_label,
)

if TYPE_CHECKING:  # pragma: no cover
    from .window import ControlWindow


class DisplayPage(Gtk.Box):
    def __init__(self, host: "ControlWindow"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.host = host
        self._syncing = False
        self._monitors: list = []
        self._monitors_signature: tuple[str, ...] | None = None
        self._panel_next_check = 0.0
        self._backlight_signature: tuple | None = None
        self._backlight_displays: list = []

        root = page_root()
        open_btn = Gtk.Button(label=t("打开仪表盘"))
        open_btn.add_css_class("accent-button")
        open_btn.connect("clicked", lambda _b: self.host.open_dashboard())
        close_btn = Gtk.Button(label=t("关闭仪表盘"))
        close_btn.add_css_class("ghost-button")
        close_btn.connect("clicked", lambda _b: self.host.close_dashboard())
        root.append(
            page_header(
                t("AI HMI 副屏"),
                t("1080 × 1920 · 前置触摸屏仪表盘"),
                spacer(),
                open_btn,
                close_btn,
            )
        )

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=22)
        body.set_vexpand(True)
        preview_panel = Panel(t("实时预览"))
        preview_panel.set_valign(Gtk.Align.START)
        self._preview = DashboardPreview(self.host.cfg.accent)
        self._mirror = Gtk.WidgetPaintable()
        picture = Gtk.Picture.new_for_paintable(self._mirror)
        frame = Gtk.Overlay()
        frame.set_size_request(300, 460)
        frame.set_child(Gtk.Box())
        frame.add_overlay(picture)
        self._screens = Gtk.Stack()
        self._screens.set_valign(Gtk.Align.START)
        self._screens.add_named(self._preview, "sample")
        self._screens.add_named(frame, "live")
        self._output_status = label("", "muted")
        preview_panel.append(self._output_status)
        preview_panel.append(self._screens)
        body.append(preview_panel)

        right = vbox(spacing=16)
        right.set_hexpand(True)
        right.append(self._build_panel_brightness())
        right.append(self._build_monitor_panel())
        right.append(self._build_dashboard_panel())
        right.append(self._build_backlight_panel())
        right.append(self._build_panel_power())
        body.append(right)

        root.append(body)
        self.append(scroll(root))

    # ------------------------------------------------------------ 构建
    def _build_monitor_panel(self) -> Gtk.Widget:
        panel = Panel(t("显示器"))
        self._monitor_dropdown = Gtk.DropDown.new_from_strings(
            [t("自动（优先 MSI Vision，其次竖屏）")]
        )
        self._monitor_dropdown.set_hexpand(True)
        self._monitor_dropdown.connect("notify::selected", self._on_monitor_changed)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label(t("目标显示器"), "muted"))
        row.append(self._monitor_dropdown)
        panel.append(row)
        panel.append(
            wrap_label(
                t(
                    "Wayland 下由合成器决定输出位置；若全屏出现在主屏，"
                    "请先在「设置 → 显示器」中确认副屏处于扩展模式。"
                ),
                "muted",
            )
        )
        return panel

    def _build_dashboard_panel(self) -> Gtk.Widget:
        panel = Panel(t("仪表盘"))
        self._page_buttons = {}
        pages = Gtk.Box(spacing=8, homogeneous=True)
        for name in self.host.cfg.dashboard_pages:
            button = Gtk.Button(label=t(DASHBOARD_PAGES[name]))
            button.connect("clicked", self._choose_page, name)
            pages.append(button)
            self._page_buttons[name] = button
        panel.append(pages)
        rotation = self.host.cfg.dashboard_rotation
        self._rotate = switch(bool(rotation))
        self._seconds = Gtk.SpinButton.new_with_range(5, 600, 5)
        self._seconds.set_value(rotation or 15)
        self._seconds.set_sensitive(bool(rotation))
        self._rotate.connect("notify::active", self._rotation_changed)
        self._seconds.connect("value-changed", self._rotation_changed)
        timer = Gtk.Box(spacing=10)
        timer.append(label(t("自动轮播（秒）"), "muted"))
        timer.append(spacer())
        timer.append(self._seconds)
        timer.append(self._rotate)
        panel.append(timer)
        self._auto_switch = switch(self.host.cfg.auto_start_dashboard)
        self._auto_switch.connect("notify::active", self._on_auto_toggled)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label(t("启动程序时自动打开副屏"), "muted"))
        row.append(spacer())
        row.append(self._auto_switch)
        panel.append(row)

        interval = Gtk.SpinButton.new_with_range(0.25, 10.0, 0.25)
        interval.set_value(self.host.cfg.dashboard_interval)
        interval.connect("value-changed", self._on_interval_changed)
        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row2.append(label(t("刷新间隔（秒）"), "muted"))
        row2.append(spacer())
        row2.append(interval)
        panel.append(row2)

        accent = color_button(
            self.host.cfg.accent, self._on_accent_changed, t("仪表盘主题色")
        )
        row3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row3.append(label(t("主题色"), "muted"))
        row3.append(spacer())
        row3.append(accent)
        panel.append(row3)
        panel.append(
            wrap_label(
                t("点击页面设为启动页并切换当前画面。副屏支持左右滑动和点按底部圆点。"),
                "muted",
            )
        )
        return panel

    def _build_backlight_panel(self) -> Gtk.Widget:
        panel = Panel(t("显示器亮度（DDC/CI）"))
        self._backlight_dropdown = Gtk.DropDown.new_from_strings([t("正在检测…")])
        self._backlight_dropdown.set_hexpand(True)
        self._backlight_dropdown.connect(
            "notify::selected", self._on_backlight_display_changed
        )
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label(t("显示器"), "muted"))
        row.append(self._backlight_dropdown)
        panel.append(row)

        self._backlight_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, 100, 1
        )
        self._backlight_scale.set_draw_value(False)
        self._backlight_scale.set_hexpand(True)
        self._backlight_scale.set_value(80)
        self._backlight_scale.set_sensitive(False)
        self._backlight_scale.connect("value-changed", self._on_backlight_changed)
        self._backlight_value = label("--", "chip")
        self._backlight_value.set_width_chars(5)
        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row2.append(label(t("亮度"), "muted"))
        row2.append(self._backlight_scale)
        row2.append(self._backlight_value)
        panel.append(row2)

        self._backlight_status = label(t("正在检测…"), "muted")
        panel.append(self._backlight_status)
        panel.append(
            wrap_label(
                t(
                    "通过 DisplayPort DDC/CI（MCCS VCP 0x10）调光；"
                    "前面板的 MSI Vision 小屏通常不支持该协议。"
                ),
                "muted",
            )
        )
        return panel

    def _build_panel_power(self) -> Gtk.Widget:
        panel = Panel(t("前屏视频输出 · GNOME"))
        self._panel_status = label("…", "muted")
        self._panel_button = Gtk.Button(label=t("关闭前屏显示"))
        self._panel_button.add_css_class("ghost-button")
        self._panel_button.connect("clicked", self._on_panel_toggle)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(self._panel_status)
        row.append(spacer())
        row.append(self._panel_button)
        panel.append(row)
        panel.append(
            wrap_label(
                t(
                    "关闭后画面消失（该面板背光仍会点亮），退出程序时自动恢复。"
                    "仅适用于 GNOME / Wayland。"
                ),
                "muted",
            )
        )
        return panel

    def _build_panel_brightness(self) -> Gtk.Widget:
        panel = Panel(t("前屏背光 · MSI Vision"))
        self._panel_brightness_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, 100, 1
        )
        self._panel_brightness_scale.set_draw_value(False)
        self._panel_brightness_scale.set_hexpand(True)
        self._panel_brightness_scale.set_value(self.host.cfg.panel_brightness)
        self._panel_brightness_scale.set_sensitive(False)
        self._panel_brightness_scale.connect(
            "value-changed", self._on_panel_brightness
        )
        self._panel_brightness_value = label(
            str(self.host.cfg.panel_brightness), "chip"
        )
        self._panel_brightness_value.set_width_chars(5)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label(t("亮度"), "muted"))
        row.append(self._panel_brightness_scale)
        row.append(self._panel_brightness_value)
        self._sleep_button = Gtk.Button(label=t("休眠"))
        self._sleep_button.add_css_class("ghost-button")
        self._sleep_button.set_sensitive(False)
        self._sleep_button.connect("clicked", self._toggle_sleep)
        row.append(self._sleep_button)
        panel.append(row)
        self._panel_brightness_status = label(t("正在检测…"), "muted")
        self._panel_brightness_status.set_wrap(True)
        panel.append(self._panel_brightness_status)
        panel.append(
            wrap_label(
                t("休眠会将背光调至 0，保留视频输出。仪表盘开启时可触摸唤醒，恢复原亮度。"),
                "muted",
            )
        )
        return panel

    # ------------------------------------------------------------ 刷新
    def on_show(self) -> None:
        self._monitors_signature = None
        self.refresh()

    def refresh(self) -> None:
        self._sync_preview()
        self._sync_monitors()
        self._sync_backlight()
        self._sync_panel_brightness()
        self._sync_panel_power()

    def _sync_preview(self) -> None:
        dashboard = self.host.dashboard
        target = dashboard.get_child() if dashboard else None
        if self._mirror.get_widget() != target:
            self._mirror.set_widget(target)
        self._screens.set_visible_child_name("live" if dashboard else "sample")
        if not dashboard:
            self._preview.update(self.host.collector.latest())
        first = self.host.cfg.dashboard_start
        current = dashboard.current_page if dashboard else first
        status = t("显示中") if dashboard else t("未打开 · 启动页")
        if dashboard and dashboard.sleeping:
            status = t("休眠中")
        self._output_status.set_text(
            t(
                "{status} · {page}",
                status=status,
                page=t(DASHBOARD_PAGES[current]),
            )
        )
        for name, button in self._page_buttons.items():
            button.set_css_classes(["accent-button" if name == current else "ghost-button"])

    def _choose_page(self, _button, name: str) -> None:
        self.host.cfg.dashboard_start = name
        self.host.cfg.save()
        if self.host.dashboard:
            self.host.dashboard.show_page(name)
        self._sync_preview()

    def _rotation_changed(self, *_args) -> None:
        enabled = self._rotate.get_active()
        self._seconds.set_sensitive(enabled)
        self.host.cfg.dashboard_rotation = self._seconds.get_value_as_int() if enabled else 0
        self.host.cfg.save()
        if self.host.dashboard:
            self.host.dashboard.reset_rotation()

    def _toggle_sleep(self, _button) -> None:
        self.host.toggle_panel_sleep()
        self._sync_panel_brightness()

    def _sync_panel_brightness(self) -> None:
        if self.host.brightness_pending:
            return
        state = self.host.panel_backlight.refresh()
        if self.host.dashboard:
            self.host.dashboard.sync_sleep()
        self._panel_brightness_status.set_text(state.status)
        self._panel_brightness_scale.set_sensitive(state.available)
        self._sleep_button.set_sensitive(state.available)
        self._sleep_button.set_label(t("唤醒") if state.raw == 0 else t("休眠"))
        value = f"{state.brightness}%" if state.raw is not None else "--"
        self._panel_brightness_value.set_text(value)
        if abs(self._panel_brightness_scale.get_value() - state.brightness) >= 1:
            self._syncing = True
            try:
                self._panel_brightness_scale.set_value(state.brightness)
            finally:
                self._syncing = False

    def _sync_monitors(self) -> None:
        monitors = list_monitors()
        signature = tuple(monitor_label(m, i) for i, m in enumerate(monitors))
        if signature != self._monitors_signature:
            self._monitors_signature = signature
            self._monitors = monitors
            labels = [t("自动（优先 MSI Vision，其次竖屏）")]
            labels += [monitor_label(m, i) for i, m in enumerate(monitors)]
            if self.host.cfg.dashboard_monitor and pick_monitor(self.host.cfg) is None:
                labels.append(
                    t(
                        "未连接 · {monitor}",
                        monitor=self.host.cfg.dashboard_monitor,
                    )
                )
            self._syncing = True
            try:
                self._monitor_dropdown.set_model(Gtk.StringList.new(labels))
                self._select_monitor()
            finally:
                self._syncing = False

    def _select_monitor(self) -> None:
        if not self.host.cfg.dashboard_monitor:
            self._monitor_dropdown.set_selected(0)
            return
        target = pick_monitor(self.host.cfg)
        if target is None:
            self._monitor_dropdown.set_selected(len(self._monitors) + 1)
            return
        for index, monitor in enumerate(self._monitors):
            if monitor == target:
                self._monitor_dropdown.set_selected(index + 1)
                return
        self._monitor_dropdown.set_selected(0)

    def _sync_backlight(self) -> None:
        state = self.host.backlight.state()
        self._backlight_status.set_text(state.status)
        self._backlight_value.set_text(str(state.current) if state.available else "--")
        self._backlight_scale.set_sensitive(state.available)
        signature = tuple((display.bus, display.label) for display in state.displays)
        if signature != self._backlight_signature:
            self._backlight_signature = signature
            self._backlight_displays = list(state.displays)
            labels = [display.label for display in state.displays] or [
                t("未检测到显示器")
            ]
            self._syncing = True
            try:
                self._backlight_dropdown.set_model(Gtk.StringList.new(labels))
            finally:
                self._syncing = False

        if state.displays:
            index = next(
                (
                    i
                    for i, display in enumerate(state.displays)
                    if display.bus == state.bus
                ),
                Gtk.INVALID_LIST_POSITION,
            )
            if self._backlight_dropdown.get_selected() != index:
                self._syncing = True
                try:
                    self._backlight_dropdown.set_selected(index)
                finally:
                    self._syncing = False

        if not state.available:
            return
        self._backlight_scale.set_range(0, max(1, state.maximum))
        if abs(self._backlight_scale.get_value() - state.current) >= 1:
            self._syncing = True
            try:
                self._backlight_scale.set_value(state.current)
            finally:
                self._syncing = False

    def _sync_panel_power(self) -> None:
        now = time.monotonic()
        if now < self._panel_next_check:
            return
        self._panel_next_check = now + 2.0
        try:
            enabled = self.host.panel.is_enabled()
        except PanelError as exc:
            self._panel_status.set_text(str(exc))
            self._panel_button.set_sensitive(False)
            return
        can_restore = bool(self.host.panel.load_backup()) if not enabled else False
        self._panel_button.set_sensitive(enabled or can_restore)
        self._panel_status.set_text(
            t("前屏显示：已开启") if enabled else t("前屏显示：已关闭")
        )
        self._panel_button.set_label(
            t("关闭前屏显示") if enabled else t("恢复前屏显示")
        )
        if not enabled and not can_restore:
            self._panel_status.set_text(
                t("没有布局备份，请在系统显示设置中开启前屏")
            )

    # ------------------------------------------------------------ 回调
    def _on_monitor_changed(self, widget, _pspec) -> None:
        if self._syncing:
            return
        index = widget.get_selected()
        if index > len(self._monitors):
            self._select_monitor()
            return
        if index <= 0:
            self.host.cfg.dashboard_monitor = ""
        else:
            try:
                self.host.cfg.dashboard_monitor = (
                    self._monitors[index - 1].get_connector()
                    or self._monitors[index - 1].get_model() or ""
                )
            except Exception:
                self.host.cfg.dashboard_monitor = ""
        self.host.cfg.save()
        self._monitors_signature = None
        if self.host.dashboard_open:
            self.host.reopen_dashboard()

    def _on_auto_toggled(self, widget, _pspec) -> None:
        if self._syncing:
            return
        self.host.cfg.auto_start_dashboard = widget.get_active()
        self.host.cfg.save()

    def _on_interval_changed(self, spin) -> None:
        value = float(spin.get_value())
        if abs(value - self.host.cfg.dashboard_interval) < 1e-6:
            return
        self.host.cfg.dashboard_interval = value
        self.host.cfg.save()
        self.host.apply_dashboard_interval(value)

    def _on_accent_changed(self, hex_color: str) -> None:
        self.host.cfg.accent = hex_color
        self.host.cfg.save()

    def _on_backlight_changed(self, slider) -> None:
        if self._syncing:
            return
        value = int(slider.get_value())
        self._backlight_value.set_text(str(value))
        self.host.set_backlight_debounced(value)

    def _on_panel_brightness(self, slider) -> None:
        if self._syncing:
            return
        value = int(slider.get_value())
        self._panel_brightness_value.set_text(f"{value}%")
        self.host.set_panel_brightness_debounced(value)

    def _on_backlight_display_changed(self, widget, _pspec) -> None:
        if self._syncing:
            return
        index = widget.get_selected()
        if 0 <= index < len(self._backlight_displays):
            self.host.backlight.select(self._backlight_displays[index].bus)

    def _on_panel_toggle(self, _button) -> None:
        try:
            if self.host.panel.is_enabled():
                self.host.close_dashboard()
                self.host.panel.disable()
            else:
                self.host.panel.enable()
        except PanelError as exc:
            self._panel_status.set_text(str(exc))
            return
        self._panel_next_check = 0.0
        self._sync_panel_power()
