"""炫光灯效页：仿 MSI Center「炫光灯效」的灯效网格 + 右侧参数面板。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from ..i18n import t  # noqa: E402
from ..lighting.effects import EFFECTS  # noqa: E402
from ..lighting.service import LightingState  # noqa: E402
from .widgets import (  # noqa: E402
    ColorSwatch,
    EffectCard,
    Panel,
    PreviewStrip,
    ProfileTabs,
    color_button,
    gradient_button,
    label,
    page_header,
    page_root,
    scroll,
    separator,
    set_button_color,
    spacer,
    switch,
    vbox,
)

if TYPE_CHECKING:  # pragma: no cover
    from .window import ControlWindow

EFFECT_ORDER = ("off", "static", "breathing", "rainbow", "wave", "gradient", "temp")
EFFECT_TITLES = {
    "off": "关闭",
    "static": "长亮",
    "breathing": "呼吸",
    "rainbow": "彩虹",
    "wave": "水波",
    "gradient": "双色渐变",
    "temp": "CPU温度",
}

PRESET_COLORS = (
    "#eb2c43",
    "#ff7a18",
    "#ffd166",
    "#4ade80",
    "#39d0ff",
    "#3b82f6",
    "#a855f7",
    "#f4f7fd",
)


class LightingPage(Gtk.Box):
    def __init__(self, host: "ControlWindow"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.host = host
        self._syncing = False
        self._dirty = False
        self._cards: dict[str, EffectCard] = {}
        self._swatch_buttons: list[tuple[str, Gtk.Button, ColorSwatch]] = []
        self._zone_signature: tuple | None = None
        self._devices_signature: tuple | None = None
        self._mode_signature: tuple | None = None
        self._device_cards: list[tuple[int, Gtk.Box]] = []
        self._zone_rows: list[tuple[Gtk.ColorDialogButton, int]] = []
        self._zone_preview_signature: tuple | None = None
        self._pending = self._config_snapshot()

        root = page_root()
        self._master_switch = switch(self._pending["effect"] != "off")
        self._master_switch.connect("notify::active", self._on_master_toggled)
        root.append(
            page_header(
                t("炫光灯效"),
                t("Mystic Light · MSI HID 直连 / OpenRGB"),
                spacer(),
                label(t("灯效总开关"), "muted"),
                self._master_switch,
            )
        )

        self._profiles = ProfileTabs(
            [t("配置 {n}", n=index) for index in range(1, 4)],
            self._on_profile_selected,
        )
        self._profiles.set_active(self._profile_index())
        root.append(self._profiles)

        self._error_banner = label("", "warn-banner")
        self._error_banner.set_visible(False)
        root.append(self._error_banner)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        body.set_vexpand(True)
        left = vbox(spacing=16)
        left.set_hexpand(True)
        right = vbox(spacing=16)
        right.set_size_request(330, -1)

        left.append(self._build_devices())
        left.append(self._build_effects())
        left.append(self._build_preview())
        left.append(self._build_zones())
        right.append(self._build_colors())
        right.append(self._build_sliders())
        right.append(self._build_hardware())
        right.append(self._build_actions())
        body.append(left)
        body.append(right)
        root.append(body)
        self.append(scroll(root))

    # ------------------------------------------------------------ 配置
    def _config_snapshot(self) -> dict:
        cfg = self.host.cfg
        return {
            "effect": cfg.effect,
            "color": cfg.color,
            "color2": cfg.color2,
            "brightness": int(cfg.brightness),
            "speed": float(cfg.effect_speed),
        }

    def _profile_index(self) -> int:
        try:
            index = int(self.host.cfg.lighting_profile) - 1
        except (TypeError, ValueError):
            index = 0
        return max(0, min(2, index))

    # ------------------------------------------------------------ 构建
    def _build_devices(self) -> Gtk.Widget:
        panel = Panel(t("控制设备"))
        self._device_box = Gtk.FlowBox()
        self._device_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self._device_box.set_max_children_per_line(4)
        self._device_box.set_homogeneous(False)
        self._device_box.set_row_spacing(8)
        self._device_box.set_column_spacing(8)
        panel.append(self._device_box)
        self._device_empty = label(t("正在连接灯光设备…"), "muted")
        panel.append(self._device_empty)
        return panel

    def _build_effects(self) -> Gtk.Widget:
        panel = Panel(t("灯效"))
        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(4)
        flow.set_min_children_per_line(2)
        flow.set_homogeneous(True)
        flow.set_row_spacing(12)
        flow.set_column_spacing(12)
        for effect in EFFECT_ORDER:
            card = EffectCard(
                effect,
                t(EFFECT_TITLES.get(effect, EFFECTS.get(effect, effect))),
                self._on_effect_clicked,
            )
            card.set_selected(self._pending["effect"] == effect)
            self._cards[effect] = card
            flow.append(card)
        panel.append(flow)
        panel.append(
            label(
                t("选择灯效后可调整颜色、亮度与速度，点「应用」下发。"),
                "muted",
            )
        )
        return panel

    def _build_preview(self) -> Gtk.Widget:
        panel = Panel(t("实时预览"))
        self._preview = PreviewStrip(min_height=40)
        panel.append(self._preview)
        self._preview_hint = label(t("颜色来自当前灯效实时计算"), "muted")
        panel.append(self._preview_hint)
        return panel

    def _build_zones(self) -> Gtk.Widget:
        panel = Panel(t("分区颜色"))
        self._zone_box = vbox(spacing=6)
        panel.append(self._zone_box)
        self._zone_empty = label(t("连接设备后显示分区"), "muted")
        self._zone_box.append(self._zone_empty)
        panel.append(separator())
        panel.append(
            label(
                t("点击色块按区域改色；动态灯效运行时会覆盖分区颜色。"),
                "muted",
            )
        )
        return panel

    def _build_colors(self) -> Gtk.Widget:
        panel = Panel(t("颜色"))
        color_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        color_row.append(label(t("主色"), "muted"))
        self._color_button = color_button(
            self._pending["color"], self._on_primary_color, t("选择主色")
        )
        color_row.append(self._color_button)
        color_row.append(spacer())
        color_row.append(label(t("副色"), "muted"))
        self._color2_button = color_button(
            self._pending["color2"], self._on_secondary_color, t("选择副色")
        )
        color_row.append(self._color2_button)
        panel.append(color_row)

        swatches = Gtk.FlowBox()
        swatches.set_selection_mode(Gtk.SelectionMode.NONE)
        swatches.set_max_children_per_line(8)
        swatches.set_row_spacing(6)
        swatches.set_column_spacing(6)
        for color in PRESET_COLORS:
            button = Gtk.Button()
            button.add_css_class("top-icon")
            swatch = ColorSwatch(color)
            button.set_child(swatch)
            button.set_tooltip_text(color)
            button.connect("clicked", lambda _b, c=color: self._on_preset_color(c))
            swatches.append(button)
            self._swatch_buttons.append((color, button, swatch))
        panel.append(swatches)
        self._update_swatches(self._pending["color"])
        return panel

    def _build_sliders(self) -> Gtk.Widget:
        panel = Panel(t("亮度与速度"))
        self._brightness_scale, self._brightness_value = self._slider(
            t("亮度"), self._pending["brightness"], 0, 100
        )
        self._brightness_scale.connect("value-changed", self._on_brightness)
        panel.append(
            self._slider_row(
                t("亮度"), self._brightness_scale, self._brightness_value
            )
        )

        self._speed_scale, self._speed_value = self._slider(
            t("速度"), int(self._pending["speed"] * 100), 20, 300, step=10,
            fmt=lambda v: f"{v / 100:.1f}×",
        )
        self._speed_scale.connect("value-changed", self._on_speed)
        panel.append(
            self._slider_row(t("速度"), self._speed_scale, self._speed_value)
        )
        return panel

    def _build_hardware(self) -> Gtk.Widget:
        expander = Gtk.Expander(
            label=t("设备内置模式（固件执行，关闭程序后仍生效）")
        )
        panel = Panel()
        self._mode_dropdown = Gtk.DropDown.new_from_strings([t("（未连接）")])
        self._mode_dropdown.set_hexpand(True)
        self._mode_dropdown.connect("notify::selected", self._on_mode_changed)
        mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        mode_row.append(label(t("模式"), "muted"))
        mode_row.append(self._mode_dropdown)
        panel.append(mode_row)

        self._hw_bright_scale, self._hw_bright_value = self._slider(
            t("亮度"), 100, 0, 100
        )
        self._hw_speed_scale, self._hw_speed_value = self._slider(
            t("速度"), self.host.cfg.speed, 0, 100
        )
        panel.append(
            self._slider_row(t("亮度"), self._hw_bright_scale, self._hw_bright_value)
        )
        panel.append(
            self._slider_row(t("速度"), self._hw_speed_scale, self._hw_speed_value)
        )
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        apply_btn = Gtk.Button(label=t("应用内置模式"))
        apply_btn.add_css_class("ghost-button")
        apply_btn.connect("clicked", lambda _b: self._apply_hardware_mode())
        save_btn = Gtk.Button(label=t("保存到设备"))
        save_btn.add_css_class("ghost-button")
        save_btn.connect("clicked", lambda _b: self.host.service.save_to_device())
        buttons.append(apply_btn)
        buttons.append(save_btn)
        panel.append(buttons)
        expander.set_child(panel)
        expander.set_expanded(False)
        return expander

    def _build_actions(self) -> Gtk.Widget:
        box = vbox(spacing=8)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(gradient_button(t("应用"), self._apply))
        cancel = Gtk.Button(label=t("取消"))
        cancel.add_css_class("ghost-button")
        cancel.connect("clicked", lambda _b: self._cancel())
        row.append(cancel)
        row.append(spacer())
        box.append(row)
        self._status = label("", "muted")
        box.append(self._status)
        return box

    @staticmethod
    def _slider(title: str, value: int, low: int, high: int, step=1, fmt=None):
        scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, low, high, step
        )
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
        return scale, value_label

    @staticmethod
    def _slider_row(title: str, scale: Gtk.Scale, value_label: Gtk.Label):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label(title, "muted"))
        row.append(scale)
        row.append(value_label)
        return row

    # ------------------------------------------------------------ 刷新
    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        state = self.host.service.state()
        if not self._dirty:
            self._sync_pending_from_config()
        if not self._dirty:
            self._status.set_text(state.status)
        error = state.error
        self._error_banner.set_text(error)
        self._error_banner.set_visible(bool(error))

        self._syncing = True
        try:
            self._master_switch.set_active(self._pending["effect"] != "off")
        finally:
            self._syncing = False

        self._sync_devices(state)
        self._sync_modes(state)
        if state.preview:
            self._preview.set_colors(state.preview)
        elif not state.connected:
            self._preview.set_colors([])
        self._preview_hint.set_text(
            t("动态灯效运行中（由本程序驱动，约 20 FPS）")
            if state.effect_running
            else t("颜色来自当前灯效实时计算")
        )
        self._sync_zones(state)

        for effect, card in self._cards.items():
            card.set_selected(effect == self._pending["effect"])

        index = self._profile_index()
        self._profiles.set_active(index)

    def _sync_pending_from_config(self) -> None:
        snapshot = self._config_snapshot()
        if snapshot == self._pending:
            return
        self._pending = snapshot
        self._update_controls()

    def _update_controls(self) -> None:
        self._syncing = True
        try:
            set_button_color(self._color_button, self._pending["color"])
            set_button_color(self._color2_button, self._pending["color2"])
            self._brightness_scale.set_value(self._pending["brightness"])
            self._brightness_value.set_text(str(self._pending["brightness"]))
            speed_value = int(self._pending["speed"] * 100)
            self._speed_scale.set_value(speed_value)
            self._speed_value.set_text(f"{speed_value / 100:.1f}×")
            self._update_swatches(self._pending["color"])
            for effect, card in self._cards.items():
                card.set_selected(effect == self._pending["effect"])
        finally:
            self._syncing = False

    def _sync_devices(self, state: LightingState) -> None:
        signature = tuple(
            (device.index, device.name, device.type_name) for device in state.devices
        )
        if signature == self._devices_signature:
            self._update_device_selection(state)
            return
        self._devices_signature = signature
        while (child := self._device_box.get_first_child()) is not None:
            self._device_box.remove(child)
        self._device_cards.clear()
        if not state.devices:
            self._device_empty.set_text(
                t("未检测到灯控设备（可用 --simulate 预览界面）")
            )
            self._device_empty.set_visible(True)
            return
        self._device_empty.set_visible(False)
        for device in state.devices:
            frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            frame.add_css_class("fan-frame")
            button = Gtk.Button()
            content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            content.append(
                Gtk.Image.new_from_icon_name("computer-symbolic")
            )
            content.append(label(device.name, "fan-name"))
            content.append(spacer())
            content.append(label(t(device.type_name), "tiny"))
            button.set_child(content)
            button.connect(
                "clicked",
                lambda _b, index=device.index: self.host.service.select_device(index),
            )
            frame.append(button)
            self._device_box.append(frame)
            self._device_cards.append((device.index, frame))
        self._update_device_selection(state)

    def _update_device_selection(self, state: LightingState) -> None:
        for index, frame in self._device_cards:
            if index == state.device_index:
                frame.add_css_class("selected")
            else:
                frame.remove_css_class("selected")

    def _sync_modes(self, state: LightingState) -> None:
        device = state.device
        signature = (
            device.index,
            len(device.modes),
            device.active_mode,
            tuple((zone.name, zone.leds_count) for zone in device.zones),
        ) if device else ()
        if signature == self._mode_signature:
            return
        self._mode_signature = signature
        names = (
            [mode.name for mode in device.modes]
            if device
            else [t("（未连接）")]
        )
        self._syncing = True
        try:
            self._mode_dropdown.set_model(Gtk.StringList.new(names))
            if device and 0 <= device.active_mode < len(names):
                self._mode_dropdown.set_selected(device.active_mode)
        finally:
            self._syncing = False
        mode = device.active if device else None
        if mode is not None:
            self._hw_bright_scale.set_range(
                mode.brightness_min, max(1, mode.brightness_max)
            )
            self._hw_bright_scale.set_value(
                mode.brightness if mode.has_brightness else mode.brightness_max
            )
            self._hw_speed_scale.set_range(mode.speed_min, max(1, mode.speed_max))
            self._hw_speed_scale.set_value(mode.speed)

    def _sync_zones(self, state: LightingState) -> None:
        device = state.device
        signature = (
            tuple((zone.name, zone.leds_count) for zone in device.zones)
            if device
            else ()
        )
        if signature != self._zone_signature:
            self._zone_signature = signature
            self._zone_preview_signature = None
            while (child := self._zone_box.get_first_child()) is not None:
                self._zone_box.remove(child)
            self._zone_rows.clear()
            if device is None:
                self._zone_box.append(label(t("连接设备后显示分区"), "muted"))
            else:
                offset = 0
                for zone in device.zones:
                    zone_index = len(self._zone_rows)
                    button = color_button(
                        "#FFFFFF",
                        lambda hex_color, idx=zone_index: self._on_zone_color(
                            idx, hex_color
                        ),
                        t("区域 {name}", name=t(zone.name)),
                    )
                    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                    row.add_css_class("zone-row")
                    row.append(button)
                    row.append(label(t(zone.name), "info-name"))
                    row.append(spacer())
                    row.append(
                        label(t("{count} 灯珠", count=zone.leds_count), "chip")
                    )
                    self._zone_box.append(row)
                    self._zone_rows.append((button, offset))
                    offset += zone.leds_count
        if not state.preview:
            return
        colors = state.preview
        preview_signature = tuple(
            colors[offset] if offset < len(colors) else (255, 255, 255)
            for _button, offset in self._zone_rows
        )
        if preview_signature == self._zone_preview_signature:
            return
        self._zone_preview_signature = preview_signature
        previous = self._syncing
        self._syncing = True
        try:
            for (button, offset), color in zip(self._zone_rows, preview_signature):
                set_button_color(button, "#%02X%02X%02X" % color)
        finally:
            self._syncing = previous

    # ------------------------------------------------------------ 交互
    def _on_effect_clicked(self, effect: str) -> None:
        self._pending["effect"] = effect
        self._dirty = True
        for key, card in self._cards.items():
            card.set_selected(key == effect)
        self._syncing = True
        try:
            self._master_switch.set_active(effect != "off")
        finally:
            self._syncing = False
        effect_title = t(EFFECT_TITLES.get(effect, effect))
        self._status.set_text(t("待应用：{effect}", effect=effect_title))

    def _on_primary_color(self, hex_color: str) -> None:
        if self._syncing:
            return
        self._pending["color"] = hex_color
        self._dirty = True
        self._update_swatches(hex_color)

    def _on_secondary_color(self, hex_color: str) -> None:
        if self._syncing:
            return
        self._pending["color2"] = hex_color
        self._dirty = True

    def _on_preset_color(self, color: str) -> None:
        self._pending["color"] = color
        self._dirty = True
        self._syncing = True
        try:
            set_button_color(self._color_button, color)
        finally:
            self._syncing = False
        self._update_swatches(color)

    def _on_zone_color(self, zone_index: int, hex_color: str) -> None:
        if self._syncing:
            return
        self.host.service.set_zone_color(zone_index, hex_color)

    def _update_swatches(self, selected_color: str) -> None:
        for color, _button, swatch in self._swatch_buttons:
            swatch.set_selected(color.lower() == selected_color.lower())

    def _on_brightness(self, slider) -> None:
        if self._syncing:
            return
        value = int(slider.get_value())
        self._pending["brightness"] = value
        self._brightness_value.set_text(str(value))
        self._dirty = True

    def _on_speed(self, slider) -> None:
        if self._syncing:
            return
        value = slider.get_value() / 100.0
        self._pending["speed"] = value
        self._speed_value.set_text(f"{value:.1f}×")
        self._dirty = True

    def _apply(self) -> None:
        self.host.service.apply_settings(
            effect=self._pending["effect"],
            color=self._pending["color"],
            color2=self._pending["color2"],
            brightness=self._pending["brightness"],
            speed=self._pending["speed"],
        )
        self._dirty = False
        self._status.set_text(t("正在应用灯效…"))

    def _cancel(self) -> None:
        self._pending = self._config_snapshot()
        self._dirty = False
        self._update_controls()
        self._status.set_text(t("已取消未应用的修改"))

    def _on_master_toggled(self, widget, _pspec) -> None:
        if self._syncing:
            return
        if widget.get_active():
            if self._pending["effect"] == "off":
                self._pending["effect"] = "static"
            self.host.service.apply_settings(
                effect=self._pending["effect"],
                color=self._pending["color"],
                color2=self._pending["color2"],
                brightness=self._pending["brightness"],
                speed=self._pending["speed"],
            )
        else:
            self._pending["effect"] = "off"
            self.host.service.apply_effect("off")
        self._dirty = False
        for effect, card in self._cards.items():
            card.set_selected(effect == self._pending["effect"])

    def _on_profile_selected(self, index: int) -> None:
        self.host.service.switch_lighting_profile(index + 1)
        self._profiles.set_active(index)
        GLib.timeout_add(450, self._after_profile_switch)

    def _after_profile_switch(self) -> bool:
        self._pending = self._config_snapshot()
        self._dirty = False
        self._update_controls()
        return False

    def _on_mode_changed(self, widget, _pspec) -> None:
        if self._syncing:
            return
        self._apply_hardware_mode()

    def _apply_hardware_mode(self) -> None:
        index = self._mode_dropdown.get_selected()
        device = self.host.service.state().device
        if device is None or not (0 <= index < len(device.modes)):
            return
        brightness = int(self._hw_bright_scale.get_value())
        speed = int(self._hw_speed_scale.get_value())
        self.host.cfg.speed = speed
        self.host.cfg.save()
        self.host.service.apply_hardware_mode(
            index, brightness=brightness, speed=speed
        )
