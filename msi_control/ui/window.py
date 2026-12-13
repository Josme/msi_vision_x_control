"""主控制窗口：灯光 + 副屏设置。"""

from __future__ import annotations

import logging
import time

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from ..config import Config  # noqa: E402
from ..display import PanelError, PanelPower  # noqa: E402
from ..lighting.effects import EFFECTS  # noqa: E402
from ..lighting.service import LightingService, LightingState  # noqa: E402
from ..stats import StatsCollector  # noqa: E402
from .dashboard import DashboardWindow  # noqa: E402
from .widgets import (  # noqa: E402
    Card,
    PreviewStrip,
    color_button,
    label,
    row,
    separator,
    switch,
)

log = logging.getLogger(__name__)


def list_monitors() -> list[Gdk.Monitor]:
    display = Gdk.Display.get_default()
    if display is None:
        return []
    model = display.get_monitors()
    return [model.get_item(i) for i in range(model.get_n_items())]


def monitor_label(monitor: Gdk.Monitor, index: int) -> str:
    geom = monitor.get_geometry()
    try:
        name = monitor.get_connector() or monitor.get_model() or f"显示器 {index + 1}"
    except Exception:
        name = f"显示器 {index + 1}"
    text = f"{geom.width}×{geom.height} · {name}"
    if geom.height > geom.width:
        text += " · 竖屏"
    return text


def pick_monitor(cfg: Config) -> Gdk.Monitor | None:
    monitors = list_monitors()
    if not monitors:
        return None
    if cfg.dashboard_monitor:
        for monitor in monitors:
            try:
                if cfg.dashboard_monitor in (monitor.get_connector(), monitor.get_model()):
                    return monitor
            except Exception:
                continue
    portraits = [m for m in monitors if m.get_geometry().height > m.get_geometry().width]
    if len(portraits) == 1:
        return portraits[0]
    # GDK 一般把主屏排在前面，副屏优先取第二个
    return monitors[1] if len(monitors) > 1 else monitors[0]


class ControlWindow(Gtk.ApplicationWindow):
    def __init__(
        self,
        app: Gtk.Application,
        cfg: Config,
        service: LightingService,
        collector: StatsCollector,
        backlight,
    ):
        super().__init__(application=app)
        self.cfg = cfg
        self.service = service
        self.collector = collector
        self.backlight = backlight
        self.panel = PanelPower()
        self._panel_next_check = 0.0

        self._syncing = False
        self._timers: dict[str, int] = {}
        self._dashboard: DashboardWindow | None = None
        self._last_state: LightingState | None = None
        self._zone_signature: tuple | None = None
        self._devices_signature: tuple | None = None
        self._monitors: list[Gdk.Monitor] = []

        self.set_default_size(cfg.window_width, cfg.window_height)
        self.add_css_class("msi-root")
        self.set_title("MSI Control")

        self._build_header()

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.add_css_class("msi-root")
        self._stack.add_titled(self._build_lighting_page(), "lighting", "灯光")
        self._stack.add_titled(self._build_display_page(), "display", "副屏")
        self.set_child(self._stack)
        self._pending_switcher.set_stack(self._stack)

        self.connect("close-request", self._on_close_request)
        self._poll_id = GLib.timeout_add(400, self._on_tick)
        self._on_tick()

    # ------------------------------------------------------------ 顶栏
    def _build_header(self) -> None:
        header = Gtk.HeaderBar()
        switcher = Gtk.StackSwitcher()
        header.set_title_widget(switcher)
        self.set_titlebar(header)

        open_dash = Gtk.Button(label="打开副屏")
        open_dash.add_css_class("accent-button")
        open_dash.connect("clicked", lambda _b: self.open_dashboard())
        header.pack_start(open_dash)

        reconnect = Gtk.Button(label="重新连接")
        reconnect.connect("clicked", lambda _b: self.service.connect())
        header.pack_end(reconnect)

        # StackSwitcher 必须在 stack 创建后绑定
        self._pending_switcher = switcher

    # ------------------------------------------------------------ 灯光页
    def _build_lighting_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        box.append(self._build_status_card())
        box.append(self._build_preview_card())
        box.append(self._build_effect_card())
        box.append(self._build_zone_card())
        box.append(self._build_mode_card())

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(box)
        scroller.set_vexpand(True)
        return scroller

    def _build_status_card(self) -> Gtk.Widget:
        card = Card("连接")

        self._status_dot = label("●", "err")
        self._status_label = label("未连接", "value")
        self._status_label.set_hexpand(True)
        self._simulate_switch = switch(self.cfg.simulate)
        self._simulate_switch.connect("notify::active", self._on_simulate_toggled)

        card.add(
            row(
                self._status_dot,
                self._status_label,
                label("模拟设备", "muted"),
                self._simulate_switch,
            )
        )

        self._autostart_switch = switch(self.cfg.auto_start_server)
        self._autostart_switch.connect("notify::active", self._on_autostart_toggled)
        card.add(
            row(
                label("连不上时自动启动 OpenRGB 服务", "muted"),
                Gtk.Box(hexpand=True),
                self._autostart_switch,
            )
        )

        self._error_label = label("", "err")
        self._error_label.set_wrap(True)
        self._error_label.set_visible(False)
        card.add(self._error_label)

        # 多设备时选择要控制的对象（例如键盘 + 主板）
        self._device_dropdown = Gtk.DropDown.new_from_strings(["（未检测到设备）"])
        self._device_dropdown.set_hexpand(True)
        self._device_dropdown.set_sensitive(False)
        self._device_dropdown.connect("notify::selected", self._on_device_changed)
        card.add(row(label("控制设备", "muted"), self._device_dropdown))

        card.add(separator())

        self._host_entry = Gtk.Entry()
        self._host_entry.set_text(self.cfg.host)
        self._host_entry.set_width_chars(12)
        self._port_spin = Gtk.SpinButton.new_with_range(1, 65535, 1)
        self._port_spin.set_value(self.cfg.port)
        connect_btn = Gtk.Button(label="连接")
        connect_btn.add_css_class("accent-button")
        connect_btn.connect("clicked", self._on_connect_clicked)
        card.add(
            row(
                label("服务器", "muted"),
                self._host_entry,
                label(":", "muted"),
                self._port_spin,
                connect_btn,
            )
        )
        return card

    def _build_preview_card(self) -> Gtk.Widget:
        card = Card("灯珠预览")
        self._preview = PreviewStrip(min_height=44)
        card.add(self._preview)
        self._preview_hint = label("颜色来自当前灯效实时计算", "muted")
        card.add(self._preview_hint)
        return card

    def _build_effect_card(self) -> Gtk.Widget:
        card = Card("灯效")

        self._effect_keys = list(EFFECTS.keys())
        self._effect_dropdown = Gtk.DropDown.new_from_strings(
            [EFFECTS[key] for key in self._effect_keys]
        )
        self._effect_dropdown.set_hexpand(True)
        self._effect_dropdown.connect("notify::selected", self._on_effect_changed)

        self._color_button = color_button(
            self.cfg.color, self._on_primary_color, "选择主色"
        )
        self._color2_button = color_button(
            self.cfg.color2, self._on_secondary_color, "选择副色"
        )

        card.add(row(label("效果", "muted"), self._effect_dropdown))
        card.add(
            row(
                label("主色", "muted"),
                self._color_button,
                label("副色", "muted"),
                self._color2_button,
                Gtk.Box(hexpand=True),
            )
        )

        self._brightness_scale, self._brightness_value, brightness_row = self._slider_row(
            "亮度", self.cfg.brightness, 0, 100
        )
        self._brightness_scale.connect("value-changed", self._on_brightness_changed)
        card.add(brightness_row)

        self._speed_scale, self._speed_value, speed_row = self._slider_row(
            "速度",
            int(self.cfg.effect_speed * 100),
            20,
            300,
            step=10,
            fmt=lambda v: f"{v / 100:.1f}×",
        )
        self._speed_scale.connect("value-changed", self._on_speed_changed)
        card.add(speed_row)

        apply_btn = Gtk.Button(label="应用灯效")
        apply_btn.add_css_class("accent-button")
        apply_btn.connect("clicked", lambda _b: self.service.apply_effect())
        off_btn = Gtk.Button(label="关闭灯光")
        off_btn.add_css_class("danger-button")
        off_btn.connect("clicked", lambda _b: self._set_effect("off"))
        card.add(row(apply_btn, off_btn, Gtk.Box(hexpand=True)))
        return card

    def _build_zone_card(self) -> Gtk.Widget:
        card = Card("分区颜色")
        self._zone_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add(self._zone_box)
        self._zone_empty = label("连接设备后显示分区", "muted")
        self._zone_box.append(self._zone_empty)
        card.add(separator())
        card.add(
            label(
                "点击色块按区域改色；运行动态灯效时会覆盖分区颜色。",
                "muted",
            )
        )
        return card

    def _build_mode_card(self) -> Gtk.Widget:
        card = Card("设备内置模式（由固件执行，关闭本程序后仍生效）")

        self._mode_dropdown = Gtk.DropDown.new_from_strings(["（未连接）"])
        self._mode_dropdown.set_hexpand(True)
        self._mode_dropdown.connect("notify::selected", self._on_mode_changed)

        self._hw_bright_scale, self._hw_bright_value, hw_bright_row = self._slider_row(
            "亮度", 100, 0, 100
        )
        self._hw_speed_scale, self._hw_speed_value, hw_speed_row = self._slider_row(
            "速度", self.cfg.speed, 0, 100
        )

        apply_btn = Gtk.Button(label="应用内置模式")
        apply_btn.connect("clicked", self._on_apply_hardware_mode)
        save_btn = Gtk.Button(label="保存到设备")
        save_btn.connect("clicked", lambda _b: self.service.save_to_device())

        card.add(row(label("模式", "muted"), self._mode_dropdown))
        card.add(hw_bright_row)
        card.add(hw_speed_row)
        card.add(row(apply_btn, save_btn, Gtk.Box(hexpand=True)))
        return card

    def _slider_row(
        self,
        title: str,
        value: int,
        lower: int,
        upper: int,
        step: float = 1,
        fmt=None,
    ) -> tuple[Gtk.Scale, Gtk.Label, Gtk.Widget]:
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lower, upper, step)
        scale.set_draw_value(False)
        scale.set_value(value)
        scale.set_hexpand(True)
        text = fmt(value) if fmt else str(int(value))
        value_label = label(text, "chip")
        value_label.set_width_chars(5)

        def on_change(slider, _pspec=None):
            current = slider.get_value()
            value_label.set_text(fmt(current) if fmt else str(int(current)))

        scale.connect("value-changed", on_change)
        return scale, value_label, row(label(title, "muted"), scale, value_label)

    # ------------------------------------------------------------ 副屏页
    def _build_display_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        card = Card("副屏显示器")
        self._monitors = list_monitors()
        labels = ["自动（优先竖屏副屏）"]
        labels += [monitor_label(m, i) for i, m in enumerate(self._monitors)]
        self._monitor_dropdown = Gtk.DropDown.new_from_strings(labels)
        self._monitor_dropdown.set_hexpand(True)
        self._monitor_dropdown.connect("notify::selected", self._on_monitor_changed)
        self._select_current_monitor()
        card.add(row(label("目标显示器", "muted"), self._monitor_dropdown))
        card.add(
            label(
                "提示：Wayland 下由合成器决定输出，若全屏出现在主屏，请先在"
                "「设置 → 显示器」中确认副屏已连接并处于扩展模式。",
                "muted",
            )
        )
        box.append(card)

        card2 = Card("仪表盘")
        self._auto_dashboard_switch = switch(self.cfg.auto_start_dashboard)
        self._auto_dashboard_switch.connect(
            "notify::active", self._on_auto_dashboard_toggled
        )
        card2.add(row(label("启动程序时自动打开副屏", "muted"), Gtk.Box(hexpand=True), self._auto_dashboard_switch))

        interval = Gtk.SpinButton.new_with_range(0.25, 10.0, 0.25)
        interval.set_value(self.cfg.dashboard_interval)
        interval.connect("value-changed", self._on_interval_changed)
        card2.add(row(label("刷新间隔（秒）", "muted"), Gtk.Box(hexpand=True), interval))

        accent_btn = color_button(self.cfg.accent, self._on_accent_changed, "主题色")
        card2.add(row(label("主题色", "muted"), accent_btn, Gtk.Box(hexpand=True)))

        start_btn = Gtk.Button(label="打开副屏")
        start_btn.add_css_class("accent-button")
        start_btn.connect("clicked", lambda _b: self.open_dashboard())
        close_btn = Gtk.Button(label="关闭副屏")
        close_btn.add_css_class("danger-button")
        close_btn.connect("clicked", lambda _b: self.close_dashboard())
        card2.add(row(start_btn, close_btn, Gtk.Box(hexpand=True)))
        box.append(card2)

        card_b = Card("显示器亮度（DDC/CI）")
        self._backlight_displays = []
        self._backlight_signature = None
        self._backlight_dropdown = Gtk.DropDown.new_from_strings(["正在检测…"])
        self._backlight_dropdown.set_hexpand(True)
        self._backlight_dropdown.connect(
            "notify::selected", self._on_backlight_display_changed
        )
        card_b.add(row(label("显示器", "muted"), self._backlight_dropdown))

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
        card_b.add(
            row(label("亮度", "muted"), self._backlight_scale, self._backlight_value)
        )
        self._backlight_status = label("正在检测…", "muted")
        card_b.add(self._backlight_status)
        card_b.add(
            label(
                "通过 DisplayPort DDC/CI（MCCS VCP 0x10）调光；"
                "前面板的 MSI Vision 小屏不支持该协议。",
                "muted",
            )
        )
        box.append(card_b)

        card_p = Card("前屏电源")
        self._panel_status = label("…", "muted")
        self._panel_button = Gtk.Button(label="关闭前屏显示")
        self._panel_button.connect("clicked", self._on_panel_toggle)
        card_p.add(row(self._panel_status, Gtk.Box(hexpand=True), self._panel_button))
        card_p.add(
            label(
                "关闭后画面消失（该面板背光不受此控制，仍会点亮）；"
                "退出程序时会自动恢复。仅适用于 GNOME/Wayland。",
                "muted",
            )
        )
        box.append(card_p)

        card3 = Card("触摸操作")
        card3.add(label("• 左右滑动切换「概览 / 趋势」页面", "muted"))
        card3.add(label("• 点击底部圆点也可切换页面", "muted"))
        card3.add(label("• 按 Esc 退出全屏", "muted"))
        self._display_status = label("副屏未打开", "muted")
        card3.add(separator())
        card3.add(self._display_status)
        box.append(card3)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(box)
        scroller.set_vexpand(True)
        return scroller

    # ------------------------------------------------------------ 状态同步
    def _on_tick(self) -> bool:
        state = self.service.state()
        self._apply_state(state)
        self._sync_backlight()
        self._sync_panel_power()
        return True

    def _sync_panel_power(self) -> None:
        now = time.monotonic()
        if now < self._panel_next_check:
            return
        self._panel_next_check = now + 2.0
        try:
            enabled = self.panel.is_enabled()
        except PanelError:
            self._panel_status.set_text("无法读取显示状态")
            self._panel_button.set_sensitive(False)
            return
        self._panel_button.set_sensitive(True)
        self._panel_status.set_text("前屏显示：已开启" if enabled else "前屏显示：已关闭")
        self._panel_button.set_label("关闭前屏显示" if enabled else "恢复前屏显示")

    def _on_panel_toggle(self, _button) -> None:
        try:
            if self.panel.is_enabled():
                self.close_dashboard()
                self.panel.disable()
            else:
                self.panel.enable()
        except PanelError as exc:
            self._panel_status.set_text(str(exc))
            return
        self._panel_next_check = 0.0
        self._sync_panel_power()

    def _sync_backlight(self) -> None:
        state = self.backlight.state()
        self._backlight_status.set_text(state.status)
        self._backlight_value.set_text(str(state.current) if state.available else "--")
        self._backlight_scale.set_sensitive(state.available)

        signature = tuple((display.bus, display.label) for display in state.displays)
        if signature != self._backlight_signature:
            self._backlight_signature = signature
            self._backlight_displays = list(state.displays)
            labels = [display.label for display in state.displays] or ["未检测到显示器"]
            self._backlight_dropdown.set_model(Gtk.StringList.new(labels))

        if state.displays:
            index = next(
                (
                    i
                    for i, display in enumerate(state.displays)
                    if display.bus == state.bus
                ),
                0,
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

    def _apply_state(self, state: LightingState) -> None:
        self._syncing = True
        try:
            self._status_label.set_text(state.status)
            if state.connected:
                self._status_dot.set_css_classes(["ok"])
            elif state.error:
                self._status_dot.set_css_classes(["err"])
            else:
                self._status_dot.set_css_classes(["warn"])

            message = state.error
            if not message and state.connected and state.protocol:
                message = f"OpenRGB SDK 协议 v{state.protocol}"
            self._error_label.set_text(message)
            self._error_label.set_visible(bool(message))

            if self._simulate_switch.get_active() != state.simulating:
                self._simulate_switch.set_active(state.simulating)

            signature = self._device_signature(state)
            if signature != self._zone_signature:
                self._zone_signature = signature
                self._rebuild_zones(state)
                self._rebuild_modes(state)

            self._sync_device_list(state)
            if state.preview and self._last_state is not None:
                if state.preview != self._last_state.preview:
                    self._preview.set_colors(state.preview)
            elif state.preview:
                self._preview.set_colors(state.preview)
            elif not state.connected:
                self._preview.set_colors([])

            if state.effect in EFFECTS:
                index = self._effect_keys.index(state.effect)
                if self._effect_dropdown.get_selected() != index:
                    self._effect_dropdown.set_selected(index)

            if state.effect_running:
                self._preview_hint.set_text(
                    "动态灯效运行中（由本程序驱动，约 20 FPS）"
                )
            else:
                self._preview_hint.set_text("颜色来自当前灯效实时计算")

            if self._brightness_scale.get_value() != self.cfg.brightness:
                self._brightness_scale.set_value(self.cfg.brightness)
        finally:
            self._syncing = False
            self._last_state = state

    def _device_signature(self, state: LightingState) -> tuple:
        device = state.device
        if device is None:
            return ()
        return (
            device.index,
            device.name,
            len(device.modes),
            device.active_mode,
            tuple((z.name, z.leds_count) for z in device.zones),
            state.simulating,
        )

    def _sync_device_list(self, state: LightingState) -> None:
        signature = tuple(
            (device.index, device.name, device.type_name) for device in state.devices
        )
        if signature != self._devices_signature:
            self._devices_signature = signature
            labels = [
                f"{device.name} · {device.type_name}" for device in state.devices
            ] or ["（未检测到设备）"]
            self._device_dropdown.set_model(Gtk.StringList.new(labels))
            self._device_dropdown.set_sensitive(bool(state.devices))
        if state.devices and self._device_dropdown.get_selected() != state.device_index:
            self._device_dropdown.set_selected(max(0, state.device_index))

    def _rebuild_zones(self, state: LightingState) -> None:
        while (child := self._zone_box.get_first_child()) is not None:
            self._zone_box.remove(child)

        device = state.device
        if device is None:
            self._zone_box.append(label("连接设备后显示分区", "muted"))
            return

        preview = list(state.preview)
        offset = 0
        for index, zone in enumerate(device.zones):
            current = "#FFFFFF"
            if preview and offset < len(preview):
                color = preview[offset]
                current = "#%02X%02X%02X" % color
            offset += zone.leds_count

            button = color_button(
                current,
                lambda hex_color, idx=index: self.service.set_zone_color(idx, hex_color),
                f"区域 {zone.name}",
            )
            line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            line.add_css_class("zone-row")
            line.append(button)
            line.append(label(zone.name, "value"))
            line.append(Gtk.Box(hexpand=True))
            line.append(label(f"{zone.leds_count} 灯珠", "chip"))
            self._zone_box.append(line)

    def _rebuild_modes(self, state: LightingState) -> None:
        device = state.device
        names = [mode.name for mode in device.modes] if device else ["（未连接）"]
        self._mode_dropdown.set_model(Gtk.StringList.new(names))
        if device and 0 <= device.active_mode < len(names):
            self._mode_dropdown.set_selected(device.active_mode)
        mode = device.active if device else None
        if mode is not None:
            self._hw_bright_scale.set_range(mode.brightness_min, max(1, mode.brightness_max))
            self._hw_bright_scale.set_value(
                mode.brightness if mode.has_brightness else mode.brightness_max
            )
            self._hw_speed_scale.set_range(mode.speed_min, max(1, mode.speed_max))
            self._hw_speed_scale.set_value(mode.speed)

    # ------------------------------------------------------------ 回调
    def _on_connect_clicked(self, _button) -> None:
        self.cfg.host = self._host_entry.get_text().strip() or "127.0.0.1"
        self.cfg.port = int(self._port_spin.get_value())
        self.cfg.save()
        self.service.connect()

    def _on_simulate_toggled(self, widget, _pspec) -> None:
        if self._syncing:
            return
        self.service.set_simulate(widget.get_active())

    def _on_autostart_toggled(self, widget, _pspec) -> None:
        if self._syncing:
            return
        self.service.set_auto_start_server(widget.get_active())

    def _on_effect_changed(self, widget, _pspec) -> None:
        if self._syncing:
            return
        index = widget.get_selected()
        if 0 <= index < len(self._effect_keys):
            self._set_effect(self._effect_keys[index])

    def _on_device_changed(self, widget, _pspec) -> None:
        if self._syncing:
            return
        index = widget.get_selected()
        if index >= 0:
            self.service.select_device(index)

    def _set_effect(self, key: str) -> None:
        self.service.apply_effect(key)

    def _on_primary_color(self, hex_color: str) -> None:
        self._debounce(
            "color1", 250, lambda: self.service.set_colors(color1=hex_color)
        )

    def _on_secondary_color(self, hex_color: str) -> None:
        self._debounce(
            "color2", 250, lambda: self.service.set_colors(color2=hex_color)
        )

    def _on_brightness_changed(self, slider) -> None:
        if self._syncing:
            return
        value = int(slider.get_value())
        self._debounce("brightness", 200, lambda: self.service.set_brightness(value))

    def _on_speed_changed(self, slider) -> None:
        if self._syncing:
            return
        speed = max(0.2, min(3.0, slider.get_value() / 100.0))
        self._debounce("speed", 200, lambda: self.service.set_effect_speed(speed))

    def _on_mode_changed(self, widget, _pspec) -> None:
        if self._syncing:
            return
        self._apply_hardware_mode()

    def _on_apply_hardware_mode(self, _button=None) -> None:
        self._apply_hardware_mode()

    def _apply_hardware_mode(self) -> None:
        index = self._mode_dropdown.get_selected()
        if index < 0:
            return
        brightness = int(self._hw_bright_scale.get_value())
        speed = int(self._hw_speed_scale.get_value())
        self.cfg.speed = speed
        self.cfg.save()
        self.service.apply_hardware_mode(index, brightness=brightness, speed=speed)

    def _on_monitor_changed(self, widget, _pspec) -> None:
        if self._syncing:
            return
        index = widget.get_selected()
        if index <= 0:
            self.cfg.dashboard_monitor = ""
        else:
            monitor = self._monitors[index - 1]
            try:
                self.cfg.dashboard_monitor = monitor.get_connector() or ""
            except Exception:
                self.cfg.dashboard_monitor = ""
        self.cfg.save()
        if self._dashboard is not None:
            self.close_dashboard()
            self.open_dashboard()

    def _select_current_monitor(self) -> None:
        target = pick_monitor(self.cfg)
        if target is None:
            return
        for index, monitor in enumerate(self._monitors):
            if monitor == target:
                self._syncing = True
                self._monitor_dropdown.set_selected(index + 1)
                self._syncing = False
                return

    def _selected_monitor(self) -> Gdk.Monitor | None:
        index = self._monitor_dropdown.get_selected()
        if index > 0 and index - 1 < len(self._monitors):
            return self._monitors[index - 1]
        return pick_monitor(self.cfg)

    def _on_auto_dashboard_toggled(self, widget, _pspec) -> None:
        if self._syncing:
            return
        self.cfg.auto_start_dashboard = widget.get_active()
        self.cfg.save()

    def _on_interval_changed(self, spin) -> None:
        value = float(spin.get_value())
        if abs(value - self.cfg.dashboard_interval) < 1e-6:
            return
        self.cfg.dashboard_interval = value
        self.cfg.save()
        if self._dashboard is not None:
            self._dashboard.apply_interval(value)

    def _on_accent_changed(self, hex_color: str) -> None:
        self.cfg.accent = hex_color
        self.cfg.save()

    def _on_backlight_changed(self, slider) -> None:
        if self._syncing:
            return
        value = int(slider.get_value())
        self._backlight_value.set_text(str(value))
        self._debounce("backlight", 250, lambda: self.backlight.set_brightness(value))

    def _on_backlight_display_changed(self, widget, _pspec) -> None:
        if self._syncing:
            return
        index = widget.get_selected()
        if 0 <= index < len(self._backlight_displays):
            self.backlight.select(self._backlight_displays[index].bus)

    # ------------------------------------------------------------ 副屏控制
    def open_dashboard(self) -> None:
        if self._dashboard is not None:
            self._dashboard.present()
            return
        self._dashboard = DashboardWindow(
            self.get_application(),
            self.collector,
            self.cfg,
            self._selected_monitor(),
            on_close=self._dashboard_closed,
        )
        self._display_status.set_text("副屏已打开 · 全屏显示中")

    def close_dashboard(self) -> None:
        if self._dashboard is None:
            return
        dashboard, self._dashboard = self._dashboard, None
        dashboard.stop()
        dashboard.destroy()
        self._display_status.set_text("副屏未打开")

    def _dashboard_closed(self) -> None:
        self._dashboard = None
        self._display_status.set_text("副屏未打开")

    # ------------------------------------------------------------ 工具
    def _debounce(self, key: str, delay_ms: int, callback) -> None:
        source = self._timers.pop(key, None)
        if source:
            GLib.source_remove(source)

        def run() -> bool:
            self._timers.pop(key, None)
            callback()
            return False

        self._timers[key] = GLib.timeout_add(delay_ms, run)

    def _on_close_request(self, *_args) -> bool:
        if self._poll_id:
            GLib.source_remove(self._poll_id)
            self._poll_id = 0
        for source in self._timers.values():
            GLib.source_remove(source)
        self._timers.clear()
        self.close_dashboard()
        try:
            if not self.panel.is_enabled():
                self.panel.enable()
        except PanelError:
            pass
        self.cfg.window_width = self.get_width()
        self.cfg.window_height = self.get_height()
        self.cfg.save()
        return False
