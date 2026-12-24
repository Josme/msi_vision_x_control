"""设置页：灯光连接、风扇安全、权限与关于。"""

from __future__ import annotations

import platform
from typing import TYPE_CHECKING

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GObject, Gtk  # noqa: E402

from .. import APP_NAME, __version__  # noqa: E402
from ..config import config_path  # noqa: E402
from ..fan import permission_hint  # noqa: E402
from ..i18n import (  # noqa: E402
    LANGUAGE_NAMES,
    SUPPORTED_LANGUAGES,
    normalize_language,
    t,
)
from .widgets import (  # noqa: E402
    InfoRow,
    Panel,
    label,
    page_header,
    page_root,
    scroll,
    spacer,
    switch,
)

if TYPE_CHECKING:  # pragma: no cover
    from .window import ControlWindow


class SettingsPage(Gtk.Box):
    def __init__(self, host: "ControlWindow"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.host = host
        self._syncing = False
        self._cfg = host.cfg
        self._language_codes = list(SUPPORTED_LANGUAGES)

        root = page_root()
        root.append(page_header(t("设置"), t("连接、安全与关于")))

        root.append(self._build_language())
        root.append(self._build_lighting())
        root.append(self._build_fan())
        root.append(self._build_about())
        self.append(scroll(root))

    # ------------------------------------------------------------ 语言
    def _build_language(self) -> Gtk.Widget:
        panel = Panel(t("语言"))
        self._language_dropdown = Gtk.DropDown.new_from_strings(
            [LANGUAGE_NAMES[code] for code in self._language_codes]
        )
        code = normalize_language(self._cfg.language)
        if code in self._language_codes:
            self._language_dropdown.set_selected(self._language_codes.index(code))
        self._language_dropdown.connect(
            "notify::selected", self._on_language_changed
        )
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label(t("界面语言"), "muted"))
        row.append(spacer())
        row.append(self._language_dropdown)
        panel.append(row)
        panel.append(label(t("选择界面语言，更改后立即生效。"), "muted"))
        return panel

    # ------------------------------------------------------------ 灯光
    def _build_lighting(self) -> Gtk.Widget:
        panel = Panel(t("灯光连接"))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._host_entry = Gtk.Entry()
        self._host_entry.set_text(self._cfg.host)
        self._host_entry.set_width_chars(14)
        self._port_spin = Gtk.SpinButton.new_with_range(1, 65535, 1)
        self._port_spin.set_value(self._cfg.port)
        connect_btn = Gtk.Button(label=t("连接"))
        connect_btn.add_css_class("accent-button")
        connect_btn.connect("clicked", self._on_connect)
        row.append(label(t("OpenRGB 服务器"), "muted"))
        row.append(self._host_entry)
        row.append(label(":", "muted"))
        row.append(self._port_spin)
        row.append(connect_btn)
        row.append(spacer())
        self._light_status = label("", "muted")
        row.append(self._light_status)
        panel.append(row)

        self._autostart_switch = switch(self._cfg.auto_start_server)
        self._autostart_switch.connect("notify::active", self._on_autostart)
        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row2.append(label(t("连不上时自动启动 OpenRGB 服务"), "muted"))
        row2.append(spacer())
        row2.append(self._autostart_switch)
        panel.append(row2)

        self._direct_switch = switch(self._cfg.use_direct_msi)
        self._direct_switch.connect("notify::active", self._on_direct)
        row3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row3.append(label(t("优先使用 MSI HID 直连（1462:921b）"), "muted"))
        row3.append(spacer())
        row3.append(self._direct_switch)
        panel.append(row3)

        self._simulate_switch = switch(self._cfg.simulate)
        self._simulate_switch.connect("notify::active", self._on_simulate)
        row4 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row4.append(label(t("模拟设备（无硬件时预览界面）"), "muted"))
        row4.append(spacer())
        row4.append(self._simulate_switch)
        panel.append(row4)
        return panel

    # ------------------------------------------------------------ 风扇
    def _build_fan(self) -> Gtk.Widget:
        panel = Panel(t("风扇安全"))
        self._fan_status = label(t("正在检测…"), "muted")
        self._fan_status.set_wrap(True)
        panel.append(self._fan_status)

        self._restore_switch = switch(self._cfg.fan_restore_on_exit)
        self._restore_switch.connect("notify::active", self._on_restore)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(label(t("退出程序时恢复 BIOS 自动模式"), "muted"))
        row.append(spacer())
        row.append(self._restore_switch)
        panel.append(row)

        min_spin = Gtk.SpinButton.new_with_range(0, 100, 1)
        min_spin.set_value(self._cfg.fan_min_percent)
        min_spin.connect("value-changed", self._on_min_percent)
        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row2.append(label(t("最低占空比（防止风扇停转）"), "muted"))
        row2.append(spacer())
        row2.append(min_spin)
        row2.append(label("%", "tiny"))
        panel.append(row2)

        hysteresis = Gtk.SpinButton.new_with_range(1, 20, 1)
        hysteresis.set_value(self._cfg.fan_hysteresis)
        hysteresis.connect("value-changed", self._on_hysteresis)
        row3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row3.append(label(t("曲线回差（避免频繁写入）"), "muted"))
        row3.append(spacer())
        row3.append(hysteresis)
        row3.append(label("%", "tiny"))
        panel.append(row3)

        self._fan_path = label("", "muted")
        panel.append(self._fan_path)
        self._fan_hint = label("", "warn-banner")
        self._fan_hint.set_visible(False)
        self._fan_hint.set_wrap(True)
        panel.append(self._fan_hint)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        restore_btn = Gtk.Button(label=t("恢复 BIOS 自动"))
        restore_btn.add_css_class("ghost-button")
        restore_btn.connect("clicked", lambda _b: self.host.fans.restore_auto())
        copy_btn = Gtk.Button(label=t("复制权限命令"))
        copy_btn.add_css_class("ghost-button")
        copy_btn.connect("clicked", self._copy_permission_command)
        buttons.append(restore_btn)
        buttons.append(copy_btn)
        buttons.append(spacer())
        panel.append(buttons)
        panel.append(
            label(
                t(
                    "安装权限规则：在仓库目录执行 ./install.sh。"
                    "脚本会创建 msi-fan 组并写入 hwmon 权限。"
                ),
                "muted",
            )
        )
        return panel

    # ------------------------------------------------------------ 关于
    def _build_about(self) -> Gtk.Widget:
        panel = Panel(t("关于"))
        panel.append(InfoRow(t("程序"), f"{APP_NAME} {__version__}"))
        panel.append(
            InfoRow(t("系统"), f"{platform.system()} {platform.release()}")
        )
        panel.append(InfoRow(t("配置文件"), str(config_path())))
        panel.append(
            label(
                t(
                    "本项目与 MSI 官方无关，界面布局参考 MSI Center 2.0，"
                    "用于 Linux 上的 Mystic Light、风扇与副屏控制。"
                ),
                "muted",
            )
        )
        return panel

    # ------------------------------------------------------------ 刷新
    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        code = normalize_language(self._cfg.language)
        if code in self._language_codes:
            index = self._language_codes.index(code)
            if self._language_dropdown.get_selected() != index:
                self._syncing = True
                try:
                    self._language_dropdown.set_selected(index)
                finally:
                    self._syncing = False
        state = self.host.service.state()
        self._light_status.set_text(state.status)
        fan_state = self.host.fans.state()
        self._fan_status.set_text(fan_state.status)
        self._fan_path.set_text(
            t(
                "控制器：{chip} · {path}",
                chip=fan_state.chip or t("未检测到"),
                path=fan_state.path or "-",
            )
        )
        hint = fan_state.error or permission_hint(fan_state)
        self._fan_hint.set_visible(bool(hint))
        self._fan_hint.set_text(hint)

    # ------------------------------------------------------------ 回调
    def _on_language_changed(self, widget, _pspec) -> None:
        if self._syncing:
            return
        index = widget.get_selected()
        if not (0 <= index < len(self._language_codes)):
            return
        code = self._language_codes[index]
        if normalize_language(self._cfg.language) != code:
            self.host.change_language(code)
    def _on_connect(self, _button) -> None:
        self._cfg.host = self._host_entry.get_text().strip() or "127.0.0.1"
        self._cfg.port = int(self._port_spin.get_value())
        self._cfg.save()
        self.host.service.connect()

    def _on_autostart(self, widget, _pspec) -> None:
        if self._syncing:
            return
        self.host.service.set_auto_start_server(widget.get_active())

    def _on_direct(self, widget, _pspec) -> None:
        if self._syncing:
            return
        self._cfg.use_direct_msi = widget.get_active()
        self._cfg.save()
        self.host.service.connect()

    def _on_simulate(self, widget, _pspec) -> None:
        if self._syncing:
            return
        self.host.service.set_simulate(widget.get_active())
        self.host.fans.set_simulate(widget.get_active())
        self.host.set_panel_simulation(widget.get_active())

    def _on_restore(self, widget, _pspec) -> None:
        self._cfg.fan_restore_on_exit = widget.get_active()
        self._cfg.save()

    def _on_min_percent(self, spin) -> None:
        self._cfg.fan_min_percent = int(spin.get_value())
        self._cfg.save()

    def _on_hysteresis(self, spin) -> None:
        self._cfg.fan_hysteresis = int(spin.get_value())
        self._cfg.save()

    def _copy_permission_command(self, _button) -> None:
        text = "sudo sh ./packaging/msi-fan-permissions"
        display = Gdk.Display.get_default()
        if display is not None:
            clipboard = display.get_clipboard()
            try:
                clipboard.set(text)
            except TypeError:
                value = GObject.Value()
                value.init(str)
                value.set_string(text)
                clipboard.set(value)
            self.host.show_toast(t("已复制权限命令到剪贴板"))
