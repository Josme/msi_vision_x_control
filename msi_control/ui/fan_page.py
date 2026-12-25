"""酷冷指南：仿 MSI Center 的风扇总览 + 自定义曲线。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from ..fan import (  # noqa: E402
    PRESET_LABELS,
    permission_hint,
)
from ..i18n import localize_name, t  # noqa: E402
from .widgets import (  # noqa: E402
    CurveEditor,
    FanCard,
    ModeButton,
    Panel,
    ProfileTabs,
    gradient_button,
    icon_button,
    label,
    page_header,
    page_root,
    scroll,
    spacer,
    switch,
)

if TYPE_CHECKING:  # pragma: no cover
    from threading import Event

    from .window import ControlWindow


class FanPage(Gtk.Box):
    def __init__(self, host: "ControlWindow"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.host = host
        self._syncing = False
        self._editing = False
        self._selected_channel: int | None = None
        self._curve_channel: int | None = None
        self._pending_curve_enabled: dict[int, tuple[bool, Event]] = {}
        self._cards: dict[int, FanCard] = {}
        self._fan_signature: tuple | None = None
        self._temp_signature: tuple | None = None
        self._preset = self.host.cfg.fan_preset

        root = page_root()
        root.append(
            page_header(
                t("酷冷指南"),
                t("Cooling Wizard · hwmon 风扇控制"),
            )
        )

        self._profiles = ProfileTabs(
            [t("配置文件 {n}", n=index) for index in range(1, 6)],
            self._on_profile_selected,
        )
        self._profiles.set_active(self._profile_index())
        root.append(self._profiles)

        self._banner = label("", "warn-banner")
        self._banner.set_visible(False)
        self._banner.set_wrap(True)
        root.append(self._banner)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._profile_title = label(t("配置文件 {n}", n=1), "section-title")
        toolbar.append(self._profile_title)
        self._status = label(t("正在检测风扇…"), "muted")
        toolbar.append(self._status)
        toolbar.append(spacer())
        toolbar.append(
            icon_button(
                "view-refresh-symbolic", t("重新检测风扇"), self.host.fans.refresh
            )
        )
        toolbar.append(
            icon_button(
                "edit-undo-symbolic",
                t("恢复平衡曲线"),
                lambda: self._apply_preset("balanced"),
            )
        )
        self._apply_button = gradient_button(t("应用"), self._apply)
        self._apply_button.set_sensitive(False)
        toolbar.append(self._apply_button)
        root.append(toolbar)

        root.append(self._build_board())
        root.append(self._build_curve())
        root.append(self._build_gpu_tools())
        self.append(scroll(root))

    # ------------------------------------------------------------ 构建
    def _build_board(self) -> Gtk.Widget:
        panel = Panel(t("主板"))
        modes = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._msi_mode = ModeButton(t("跟随 MSI Center 模式"), self._enable_control)
        self._bios_mode = ModeButton(t("BIOS 模式"), self._disable_control)
        modes.append(self._msi_mode)
        modes.append(self._bios_mode)
        panel.append(modes)
        self._mode_hint = label(
            t("BIOS 自动模式：程序只读取转速，不会写 PWM。"), "muted"
        )
        panel.append(self._mode_hint)

        self._pump_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._pump_row.append(label(t("水泵满速接管"), "info-name"))
        self._pump_row.append(spacer())
        self._pump_status = label("", "muted")
        self._pump_row.append(self._pump_status)
        self._pump_switch = switch(False)
        self._pump_switch.set_tooltip_text(t("开启保持 100%，关闭交还 BIOS"))
        self._pump_switch.connect("notify::active", self._on_pump_switch)
        self._pump_row.append(self._pump_switch)
        self._pump_row.set_visible(False)
        panel.append(self._pump_row)

        self._fan_box = Gtk.FlowBox()
        self._fan_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self._fan_box.set_max_children_per_line(4)
        self._fan_box.set_min_children_per_line(2)
        self._fan_box.set_homogeneous(True)
        self._fan_box.set_row_spacing(10)
        self._fan_box.set_column_spacing(10)
        panel.append(self._fan_box)
        self._fan_empty = label(
            t("未检测到主板风扇控制器。请确认已加载 nct6775 / nct6683 模块。"),
            "muted",
        )
        panel.append(self._fan_empty)
        return panel

    def _build_curve(self) -> Gtk.Widget:
        panel = Panel()
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head.append(label(t("风扇曲线"), "section-title"))
        self._curve_title = label(t("CPU 风扇 1"), "muted")
        head.append(self._curve_title)
        head.append(spacer())
        self._preset_buttons: dict[str, Gtk.Button] = {}
        for name in ("silent", "balanced", "performance", "full"):
            button = Gtk.Button(label=t(PRESET_LABELS[name]))
            button.add_css_class("preset-button")
            button.connect("clicked", lambda _b, n=name: self._apply_preset(n))
            head.append(button)
            self._preset_buttons[name] = button
        panel.append(head)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        controls.append(label(t("温度来源"), "muted"))
        self._source_dropdown = Gtk.DropDown.new_from_strings([t("自动选择")])
        self._source_dropdown.set_hexpand(False)
        self._source_dropdown.connect("notify::selected", self._on_source_changed)
        controls.append(self._source_dropdown)
        controls.append(spacer())
        self._curve_switch = switch(False)
        self._curve_switch.set_sensitive(False)
        self._curve_switch.connect("notify::active", self._on_curve_switch)
        self._curve_switch_label = label(t("启用此风扇曲线"), "muted")
        controls.append(self._curve_switch_label)
        controls.append(self._curve_switch)
        panel.append(controls)

        self._curve = CurveEditor(min_height=250)
        self._curve.set_callbacks(self._on_curve_change, self._on_curve_commit)
        panel.append(self._curve)
        panel.append(
            label(
                t(
                    "拖动节点调整；双击空白处添加节点，右键节点删除。"
                    "曲线在「跟随 MSI Center 模式」下实时生效。"
                ),
                "muted",
            )
        )
        return panel

    def _build_gpu_tools(self) -> Gtk.Widget:
        panel = Panel(t("显卡风扇工具"))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        row.append(label(t("零动空间停转技术"), "info-name"))
        toggle = switch(False)
        toggle.set_sensitive(False)
        row.append(toggle)
        row.append(label(t("散热加速"), "info-name"))
        boost = Gtk.Button(label=t("开始"))
        boost.add_css_class("ghost-button")
        boost.set_sensitive(False)
        row.append(boost)
        row.append(spacer())
        self._gpu_fan_label = label("--", "muted")
        row.append(self._gpu_fan_label)
        panel.append(row)
        panel.append(
            label(
                t(
                    "Linux 下 NVIDIA 风扇控制需要启用 Coolbits，本程序只读取 GPU 风扇占空比；"
                    "机箱风扇请使用上方曲线。"
                ),
                "muted",
            )
        )
        return panel

    # ------------------------------------------------------------ 状态
    def _profile_index(self) -> int:
        try:
            index = int(self.host.cfg.fan_profile) - 1
        except (TypeError, ValueError):
            index = 0
        return max(0, min(4, index))

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        state = self.host.fans.state()
        status_text = state.status
        if len(status_text) > 46:
            status_text = status_text[:44] + "…"
        self._status.set_text(status_text)
        self._profile_title.set_text(t("配置文件 {n}", n=state.profile))
        self._profiles.set_active(self._profile_index())
        hint = state.error or permission_hint(state)
        self._banner.set_visible(bool(hint))
        self._banner.set_text(hint)

        self._msi_mode.set_active(
            bool(state.enabled and self.host.cfg.fan_control_enabled)
        )
        self._msi_mode.set_sensitive(bool(state.writable))
        self._bios_mode.set_active(
            not bool(state.enabled and self.host.cfg.fan_control_enabled)
        )
        pump = state.fan_map.get(2)
        if state.enabled and self.host.cfg.fan_control_enabled:
            self._mode_hint.set_text(
                t("跟随 MSI Center 模式：已接管 PWM，退出程序时恢复 BIOS 自动。")
            )
        elif pump and pump.pump_mode_writable and pump.enable == 1:
            self._mode_hint.set_text(t("风扇由 BIOS 控制，水泵单独满速运行。"))
        elif state.control_reason:
            self._mode_hint.set_text(state.control_reason)
        elif state.writable:
            self._mode_hint.set_text(
                t("BIOS 自动模式：程序只读取转速；点上方按钮可交给本程序控制。")
            )
        else:
            self._mode_hint.set_text(
                t("当前没有可写的风扇通道，只能查看转速；请检查权限或驱动。")
            )

        self._sync_pump(state)
        self._sync_fans(state)
        self._sync_temps(state)
        self._sync_curve(state)

        snapshot = self.host.collector.latest()
        gpu = snapshot.gpu if snapshot else None
        if gpu is not None and gpu.fan is not None:
            self._gpu_fan_label.set_text(
                t("GPU 风扇 {percent:.0f}%", percent=gpu.fan)
            )
        else:
            self._gpu_fan_label.set_text(t("未检测到 GPU 风扇"))

    def _sync_pump(self, state) -> None:
        pump = state.fan_map.get(2)
        visible = bool(pump and pump.pump_mode_writable)
        self._pump_row.set_visible(visible)
        if not visible:
            return
        manual = pump.enable == 1
        self._syncing = True
        try:
            self._pump_switch.set_active(manual)
            self._pump_switch.set_sensitive(manual or pump.pump_full_speed)
        finally:
            self._syncing = False
        mode = t("满速") if manual else t("BIOS 自动")
        if not pump.pump_full_speed:
            mode = t("水泵回读异常")
        self._pump_status.set_text(f"{mode} · {pump.rpm or '--'} RPM")

    def _on_pump_switch(self, widget, _pspec) -> None:
        if self._syncing:
            return
        widget.set_sensitive(False)
        self.host.fans.set_pump_full(widget.get_active())

    def _sync_fans(self, state) -> None:
        signature = tuple(
            (fan.channel, fan.label, fan.writable) for fan in state.fans
        )
        if signature != self._fan_signature:
            self._fan_signature = signature
            while (child := self._fan_box.get_first_child()) is not None:
                self._fan_box.remove(child)
            self._cards.clear()
            for fan in state.fans:
                card = FanCard(self._select_fan)
                self._cards[fan.channel] = card
                self._fan_box.append(card)
            self._fan_empty.set_visible(not bool(state.fans))
            if self._selected_channel not in self._cards:
                writable = [fan.channel for fan in state.fans if fan.writable]
                self._selected_channel = writable[0] if writable else (
                    state.fans[0].channel if state.fans else None
                )
                self._curve_channel = None
        for fan in state.fans:
            existing = self._cards.get(fan.channel)
            if existing is not None:
                existing.set_data(
                    fan,
                    state.duty_map.get(fan.channel),
                    fan.channel == self._selected_channel,
                )

    def _sync_temps(self, state) -> None:
        signature = tuple((sensor.key, sensor.label) for sensor in state.temps)
        if signature == self._temp_signature:
            return
        self._temp_signature = signature
        labels = [t("自动选择")] + [
            localize_name(sensor.label) for sensor in state.temps
        ]
        self._syncing = True
        try:
            self._source_dropdown.set_model(Gtk.StringList.new(labels))
        finally:
            self._syncing = False

    def _sync_curve(self, state) -> None:
        channel = self._selected_channel
        fan = state.fan_map.get(channel)
        writable = bool(fan and fan.writable)
        self._apply_button.set_sensitive(writable)
        self._curve_switch.set_visible(writable)
        self._curve_switch.set_sensitive(writable)
        if writable:
            self._curve_switch_label.set_text(t("启用此风扇曲线"))
        elif fan and fan.pump_mode_writable:
            self._curve_switch_label.set_text(t("水泵仅支持满速接管或 BIOS 自动模式"))
        else:
            self._curve_switch_label.set_text(t("只读"))
        self._source_dropdown.set_sensitive(writable)
        self._curve.set_sensitive(writable)
        if channel is None:
            self._curve_title.set_text(t("未选择风扇"))
            return
        self._curve_title.set_text(
            localize_name(fan.label) if fan else t("风扇 {channel}", channel=channel)
        )
        if self._editing:
            return
        if channel != self._curve_channel:
            self._curve_channel = channel
            curve = self.host.fans.curve_for(channel)
            self._curve.set_points(curve.points)
            self._update_preset_buttons(self.host.cfg.fan_preset)
        # 温度来源选择
        source_key = self.host.cfg.fan_sources.get(str(channel), "")
        index = 0
        for position, sensor in enumerate(state.temps, start=1):
            if sensor.key == source_key:
                index = position
                break
        self._syncing = True
        try:
            if self._source_dropdown.get_selected() != index:
                self._source_dropdown.set_selected(index)
            pending = self._pending_curve_enabled.get(channel)
            if pending and not pending[1].is_set():
                enabled = pending[0]
            else:
                self._pending_curve_enabled.pop(channel, None)
                enabled = self.host.cfg.fan_curve_enabled.get(str(channel), True)
            enabled = writable and enabled
            if self._curve_switch.get_active() != enabled:
                self._curve_switch.set_active(enabled)
        finally:
            self._syncing = False

    def _update_preset_buttons(self, preset: str) -> None:
        self._preset = preset
        for name, button in self._preset_buttons.items():
            if name == preset:
                button.add_css_class("preset-button-active")
            else:
                button.remove_css_class("preset-button-active")

    # ------------------------------------------------------------ 交互
    def _select_fan(self, channel: int) -> None:
        self._selected_channel = channel
        self._curve_channel = None
        self._editing = False
        state = self.host.fans.state()
        for fan in state.fans:
            card = self._cards.get(fan.channel)
            if card is not None:
                card.set_data(
                    fan,
                    state.duty_map.get(fan.channel),
                    fan.channel == channel,
                )
        self._sync_curve(state)

    def _on_curve_change(self, _points) -> None:
        self._editing = True
        self._update_preset_buttons("custom")

    def _on_curve_commit(self, points) -> None:
        self._editing = False
        channel = self._selected_channel
        if channel is None:
            return
        self.host.fans.set_curve(channel, points)
        self._update_preset_buttons("custom")

    def _apply_preset(self, name: str) -> None:
        self.host.fans.apply_preset(name)
        self._update_preset_buttons(name)
        GLib.timeout_add(450, self._reload_curve)

    def _reload_curve(self) -> bool:
        self._curve_channel = None
        self._editing = False
        self.refresh()
        return False

    def _on_source_changed(self, widget, _pspec) -> None:
        if self._syncing or self._selected_channel is None:
            return
        index = widget.get_selected()
        state = self.host.fans.state()
        key = "" if index <= 0 or index - 1 >= len(state.temps) else state.temps[index - 1].key
        self.host.fans.set_source(self._selected_channel, key)

    def _on_curve_switch(self, widget, _pspec) -> None:
        channel = self._selected_channel
        if self._syncing or channel is None or not widget.is_sensitive():
            return
        enabled = widget.get_active()
        applied = self.host.fans.set_fan_curve_enabled(channel, enabled)
        self._pending_curve_enabled[channel] = (enabled, applied)

    def _enable_control(self) -> None:
        state = self.host.fans.state()
        if not state.writable:
            self._banner.set_visible(True)
            self._banner.set_text(
                state.control_reason
                or t("没有可写的风扇通道。请先安装权限规则（设置 → 风扇安全）。")
            )
            return
        self.host.fans.set_enabled(True)

    def _disable_control(self) -> None:
        self.host.fans.set_enabled(False)

    def _apply(self) -> None:
        channel = self._selected_channel
        if channel is None or not self._apply_button.get_sensitive():
            return
        self.host.fans.set_curve(channel, self._curve.get_points())
        self._status.set_text(t("已应用风扇设置"))

    def _on_profile_selected(self, index: int) -> None:
        self._pending_curve_enabled.clear()
        self.host.fans.switch_profile(index + 1)
        self._profiles.set_active(index)
        GLib.timeout_add(450, self._reload_curve)
