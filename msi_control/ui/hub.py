"""功能首页：MSI Center 风格的三张功能卡。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from ..i18n import t  # noqa: E402
from .widgets import (  # noqa: E402
    FeatureCard,
    StatusChip,
    label,
    page_header,
    page_root,
    scroll,
    spacer,
    vbox,
)

if TYPE_CHECKING:  # pragma: no cover
    from .window import ControlWindow


class HubPage(Gtk.Box):
    def __init__(self, host: "ControlWindow"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.host = host
        root = page_root()
        root.append(
            page_header(
                t("功能"),
                t("MSI Center · 灯光、散热与副屏控制"),
            )
        )

        hero_frame = Gtk.Box()
        hero_frame.add_css_class("gradient-frame")
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        hero.append(label("MEG Z890 VISION X AI 2nd", "section-title"))
        hero.append(
            label(
                t(
                    "Linux 原生控制中心 · 通过 HID / OpenRGB 控制灯效，"
                    "通过 hwmon 控制风扇，并在前置副屏显示实时仪表盘。"
                ),
                "muted",
            )
        )
        chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=26)
        self._light_chip = StatusChip(t("灯光：检测中"), "warn")
        self._fan_chip = StatusChip(t("风扇：检测中"), "warn")
        self._display_chip = StatusChip(t("副屏：未打开"), "warn")
        chips.append(self._light_chip)
        chips.append(self._fan_chip)
        chips.append(self._display_chip)
        chips.append(spacer())
        hero.append(chips)
        hero_frame.append(hero)
        root.append(hero_frame)

        section = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        section.append(label(t("已安装功能"), "section-title"))
        section.append(spacer())
        section.append(label(t("点击卡片进入设置"), "muted"))
        root.append(section)

        grid = Gtk.FlowBox()
        grid.set_selection_mode(Gtk.SelectionMode.NONE)
        grid.set_max_children_per_line(3)
        grid.set_min_children_per_line(1)
        grid.set_homogeneous(True)
        grid.set_row_spacing(18)
        grid.set_column_spacing(18)
        grid.set_hexpand(True)

        grid.append(
            FeatureCard(
                t("炫光灯效"),
                "Mystic Light",
                t("控制主板与内存的 RGB 灯效、分区颜色、亮度与动态效果。"),
                "applications-graphics-symbolic",
                lambda: self.host.navigate("lighting"),
            )
        )
        grid.append(
            FeatureCard(
                t("酷冷指南"),
                "Cooling Wizard",
                t("查看 CPU、水泵与系统风扇转速，在 BIOS 自动与自定义曲线之间切换。"),
                "weather-windy-symbolic",
                lambda: self.host.navigate("fan"),
            )
        )
        grid.append(
            FeatureCard(
                t("AI HMI 副屏"),
                "Vision X Display",
                t("管理 1080×1920 副屏仪表盘、显示器亮度与前屏电源。"),
                "video-display-symbolic",
                lambda: self.host.navigate("display"),
            )
        )
        root.append(grid)

        tip = vbox(spacing=4)
        tip.add_css_class("panel")
        tip.append(label(t("提示"), "card-title"))
        tip.append(
            label(
                t(
                    "灯光与风扇设置都会即时生效；风扇首次使用需要安装权限规则，"
                    "可在「设置 → 风扇安全」中查看状态。"
                ),
                "muted",
            )
        )
        root.append(tip)

        self.append(scroll(root))

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        state = self.host.service.state()
        if state.connected:
            devices = len(state.devices)
            mode = t("模拟设备") if state.simulating else t("已连接")
            self._light_chip.set(
                t("灯光：{mode} · {count} 台设备", mode=mode, count=devices),
                "ok",
            )
        else:
            self._light_chip.set(t("灯光：未连接"), "err")

        fan_state = self.host.fans.state()
        if fan_state.enabled:
            self._fan_chip.set(
                t(
                    "风扇：已接管 {count} 个通道",
                    count=len(fan_state.controllable),
                ),
                "ok",
            )
        elif fan_state.available and fan_state.writable:
            self._fan_chip.set(t("风扇：BIOS 自动模式"), "ok")
        elif fan_state.available:
            self._fan_chip.set(t("风扇：仅监控"), "warn")
        else:
            self._fan_chip.set(t("风扇：未检测到控制器"), "warn")

        if self.host.dashboard_open:
            self._display_chip.set(t("副屏：仪表盘运行中"), "ok")
        else:
            self._display_chip.set(t("副屏：未打开"), "warn")
