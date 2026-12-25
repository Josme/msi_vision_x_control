"""MSI Center 风格的自绘控件与小组件。

绘制一律使用 GTK4 原生 ``Gsk`` 快照 API（Gsk.Path / append_fill / append_stroke），
不依赖 python3-gi-cairo；因此 Ubuntu 24.04 只装 `python3-gi` 也能正常渲染。
"""

from __future__ import annotations

import math
import time
from typing import Callable, Sequence

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Graphene, Gsk, Gtk  # noqa: E402

from ..fan import FanChannel, FanCurve  # noqa: E402
from ..i18n import format_date, localize_name, t  # noqa: E402
from ..lighting.protocol import hex_to_rgb  # noqa: E402
from ..stats import Snapshot  # noqa: E402

MSI_RED = "#eb2c43"
MSI_PURPLE = "#3940dd"
GRADIENT = ("#d42f57", "#3940dd")


# ---------------------------------------------------------------- 颜色工具
def make_rgba(hex_color: str, alpha: float = 1.0) -> Gdk.RGBA:
    r, g, b = hex_to_rgb(hex_color)
    color = Gdk.RGBA()
    color.red = r / 255.0
    color.green = g / 255.0
    color.blue = b / 255.0
    color.alpha = max(0.0, min(1.0, alpha))
    return color


def rgba_from_rgb(color: tuple[int, int, int], alpha: float = 1.0) -> Gdk.RGBA:
    value = Gdk.RGBA()
    value.red = color[0] / 255.0
    value.green = color[1] / 255.0
    value.blue = color[2] / 255.0
    value.alpha = max(0.0, min(1.0, alpha))
    return value


def rgba_to_hex(color: Gdk.RGBA) -> str:
    return "#%02X%02X%02X" % (
        round(color.red * 255),
        round(color.green * 255),
        round(color.blue * 255),
    )


def blend_hex(color_a: str, color_b: str, ratio: float) -> str:
    ratio = max(0.0, min(1.0, float(ratio)))
    a = hex_to_rgb(color_a)
    b = hex_to_rgb(color_b)
    return "#%02X%02X%02X" % (
        round(a[0] + (b[0] - a[0]) * ratio),
        round(a[1] + (b[1] - a[1]) * ratio),
        round(a[2] + (b[2] - a[2]) * ratio),
    )


def gradient_at(ratio: float, colors: Sequence[str] = GRADIENT) -> str:
    if not colors:
        return MSI_RED
    ratio = max(0.0, min(1.0, float(ratio)))
    if len(colors) == 1:
        return colors[0]
    scaled = ratio * (len(colors) - 1)
    index = min(len(colors) - 2, int(scaled))
    return blend_hex(colors[index], colors[index + 1], scaled - index)


def set_button_color(button: Gtk.ColorDialogButton, hex_color: str) -> None:
    color = Gdk.RGBA()
    color.parse(hex_color if hex_color.startswith("#") else f"#{hex_color}")
    button.set_rgba(color)


def color_button(
    initial_hex: str, on_changed=None, title: str | None = None
) -> Gtk.ColorDialogButton:
    dialog = Gtk.ColorDialog(title=title or t("选择颜色"), with_alpha=False)
    try:
        button = Gtk.ColorDialogButton(dialog=dialog)
    except TypeError:  # 兼容旧版 PyGObject
        button = Gtk.ColorDialogButton()
        button.set_dialog(dialog)
    set_button_color(button, initial_hex)
    if on_changed is not None:
        button.connect(
            "notify::rgba", lambda btn, _p: on_changed(rgba_to_hex(btn.get_rgba()))
        )
    return button


# ---------------------------------------------------------------- 绘图基类
def stroke_of(width: float, cap=Gsk.LineCap.ROUND) -> Gsk.Stroke:
    try:
        stroke = Gsk.Stroke.new(width)
    except (TypeError, AttributeError):
        stroke = Gsk.Stroke(width)
    stroke.set_line_cap(cap)
    try:
        stroke.set_line_join(Gsk.LineJoin.ROUND)
    except Exception:
        pass
    return stroke


def rounded_path(x: float, y: float, w: float, h: float, r: float) -> Gsk.Path:
    """圆角矩形路径；圆角用折线逼近 90° 圆弧，避免依赖 arc_to 的可变签名。"""
    radius = max(0.0, min(r, w / 2.0, h / 2.0))
    points: list[tuple[float, float]] = []

    def corner(cx: float, cy: float, start: float, end: float, steps: int = 6) -> None:
        for index in range(steps + 1):
            angle = start + (end - start) * index / steps
            points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))

    corner(x + radius, y + radius, math.pi, 1.5 * math.pi)
    corner(x + w - radius, y + radius, 1.5 * math.pi, 2.0 * math.pi)
    corner(x + w - radius, y + h - radius, 0.0, 0.5 * math.pi)
    corner(x + radius, y + h - radius, 0.5 * math.pi, math.pi)

    builder = Gsk.PathBuilder()
    builder.move_to(*points[0])
    for point in points[1:]:
        builder.line_to(*point)
    builder.close()
    return builder.to_path()


def arc_path(
    cx: float, cy: float, radius: float, start: float, end: float, steps: int = 96
) -> Gsk.Path:
    builder = Gsk.PathBuilder()
    for index in range(steps + 1):
        angle = start + (end - start) * index / steps
        x = cx + radius * math.cos(angle)
        y = cy + radius * math.sin(angle)
        if index == 0:
            builder.move_to(x, y)
        else:
            builder.line_to(x, y)
    return builder.to_path()


def polyline_path(points: list[tuple[float, float]]) -> Gsk.Path:
    builder = Gsk.PathBuilder()
    if not points:
        return builder.to_path()
    builder.move_to(*points[0])
    for point in points[1:]:
        builder.line_to(*point)
    return builder.to_path()


class Canvas(Gtk.Widget):
    """轻量自绘控件基类：子类实现 ``draw(snapshot, width, height)``。"""

    __gtype_name__ = "MsiCanvas"

    def __init__(self, min_width: int = 0, min_height: int = 0):
        super().__init__()
        self._min_width = min_width
        self._min_height = min_height
        self.set_hexpand(True)

    def do_measure(self, orientation, _for_size):
        size = (
            self._min_width
            if orientation == Gtk.Orientation.HORIZONTAL
            else self._min_height
        )
        return (size, size, -1, -1)

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        width = float(self.get_width())
        height = float(self.get_height())
        if width <= 0 or height <= 0:
            return
        self.draw(snapshot, width, height)

    def draw(self, snapshot: Gtk.Snapshot, width: float, height: float) -> None:
        """子类实现。"""

    def redraw(self) -> None:
        self.queue_draw()


# ---------------------------------------------------------------- 基础容器
class Panel(Gtk.Box):
    """带可选标题的卡片容器。"""

    def __init__(self, title: str | None = None, spacing: int = 12):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
        self.add_css_class("panel")
        self._title: Gtk.Label | None = None
        if title is not None:
            self._title = Gtk.Label(label=title, xalign=0.0)
            self._title.add_css_class("card-title")
            self.append(self._title)

    def add(self, widget: Gtk.Widget) -> Gtk.Widget:
        self.append(widget)
        return widget

    def set_title(self, text: str) -> None:
        if self._title is not None:
            self._title.set_text(text)


class Card(Panel):
    """兼容旧接口的别名。"""


def row(*widgets: Gtk.Widget, spacing: int = 10) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)
    box.set_valign(Gtk.Align.CENTER)
    for widget in widgets:
        box.append(widget)
    return box


def vbox(*widgets: Gtk.Widget, spacing: int = 10) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    for widget in widgets:
        box.append(widget)
    return box


def label(text: str = "", css: str | None = None, xalign: float = 0.0) -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=xalign)
    if css:
        widget.add_css_class(css)
    return widget


def wrap_label(text: str = "", css: str | None = None) -> Gtk.Label:
    widget = label(text, css)
    widget.set_wrap(True)
    widget.set_max_width_chars(60)
    return widget


def icon(name: str, size: int = 20, css: str | None = None) -> Gtk.Image:
    widget = Gtk.Image.new_from_icon_name(name)
    widget.set_pixel_size(size)
    if css:
        widget.add_css_class(css)
    return widget


def separator() -> Gtk.Separator:
    sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
    sep.set_margin_top(4)
    sep.set_margin_bottom(4)
    return sep


def switch(active: bool = False) -> Gtk.Switch:
    widget = Gtk.Switch()
    widget.set_active(active)
    widget.set_valign(Gtk.Align.CENTER)
    return widget


def spacer(expand: bool = True) -> Gtk.Box:
    box = Gtk.Box()
    box.set_hexpand(expand)
    return box


def clear(box: Gtk.Box) -> None:
    while (child := box.get_first_child()) is not None:
        box.remove(child)


def scroll(widget: Gtk.Widget) -> Gtk.ScrolledWindow:
    scroller = Gtk.ScrolledWindow()
    scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroller.set_child(widget)
    scroller.set_vexpand(True)
    return scroller


def page_root() -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    box.add_css_class("page")
    return box


def page_header(
    title: str, subtitle: str = "", *actions: Gtk.Widget
) -> Gtk.Box:
    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    title_label = label(title, "page-title")
    text.append(title_label)
    if subtitle:
        text.append(label(subtitle, "page-subtitle"))
    header.append(text)
    header.append(spacer())
    for action in actions:
        header.append(action)
    return header


def icon_button(
    icon_name: str, tooltip: str, on_click: Callable[[], None] | None = None
) -> Gtk.Button:
    button = Gtk.Button()
    button.add_css_class("icon-button")
    button.set_child(icon(icon_name, 16))
    button.set_tooltip_text(tooltip)
    if on_click is not None:
        button.connect("clicked", lambda _b: on_click())
    return button


def gradient_button(
    text: str, on_click: Callable[[], None] | None = None
) -> Gtk.Box:
    button = Gtk.Button(label=text)
    if on_click is not None:
        button.connect("clicked", lambda _b: on_click())
    frame = Gtk.Box()
    frame.add_css_class("gradient-frame")
    frame.append(button)
    return frame


def banner(text: str, kind: str = "warn") -> Gtk.Label:
    widget = label(text, "warn-banner" if kind == "warn" else "ok-banner")
    widget.set_wrap(True)
    widget.set_xalign(0.0)
    return widget


# ---------------------------------------------------------------- 环型仪表
class _RingCanvas(Canvas):
    __gtype_name__ = "MsiRingCanvas"

    def __init__(self, min_height: int = 180):
        super().__init__(min_height=min_height)
        self.fraction = 0.0
        self.colors: tuple[str, ...] = (MSI_RED, MSI_PURPLE)
        self.track_alpha = 0.055

    def draw(self, snapshot, width, height):
        cx, cy = width / 2.0, height / 2.0
        radius = min(width, height) / 2.0 - 10
        if radius <= 6:
            return
        track = max(5.0, radius * 0.095)

        snapshot.append_stroke(
            arc_path(cx, cy, radius, 0, math.tau, 120),
            stroke_of(track),
            make_rgba("#ffffff", self.track_alpha),
        )
        snapshot.append_stroke(
            arc_path(cx, cy, radius - track * 0.92, 0, math.tau, 120),
            stroke_of(max(1.0, track * 0.12)),
            make_rgba("#ffffff", 0.045),
        )

        fraction = max(0.0, min(1.0, self.fraction))
        if fraction <= 0.001:
            return
        start = -math.pi / 2.0
        span = math.tau * fraction
        segments = max(6, int(72 * fraction))
        # 发光底
        for index in range(segments):
            a0 = start + span * index / segments
            a1 = start + span * (index + 1) / segments + 0.002
            color = gradient_at((index + 0.5) / segments, self.colors)
            snapshot.append_stroke(
                arc_path(cx, cy, radius, a0, a1, 3),
                stroke_of(track * 2.1, Gsk.LineCap.BUTT),
                make_rgba(color, 0.10),
            )
        # 主弧
        for index in range(segments):
            a0 = start + span * index / segments
            a1 = start + span * (index + 1) / segments + 0.002
            color = gradient_at((index + 0.5) / segments, self.colors)
            snapshot.append_stroke(
                arc_path(cx, cy, radius, a0, a1, 3),
                stroke_of(track, Gsk.LineCap.BUTT),
                make_rgba(color, 1.0),
            )


class RingGauge(Gtk.Overlay):
    """圆环仪表：圆环自绘，中心文字用 GTK 标签叠加。"""

    __gtype_name__ = "MsiRingGauge"

    def __init__(
        self,
        caption: str = "",
        size: str = "md",
        color: str = MSI_RED,
        unit: str = "",
        min_height: int = 180,
        gradient: bool = True,
    ):
        super().__init__()
        self._canvas = _RingCanvas(min_height=min_height)
        self._gradient = gradient
        self._base_color = color
        if gradient:
            self._canvas.colors = (color, blend_hex(color, MSI_PURPLE, 0.75))
        else:
            self._canvas.colors = (color,)
        self.set_child(self._canvas)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)

        value_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
        value_row.set_halign(Gtk.Align.CENTER)
        self._value_label = Gtk.Label(label="--")
        self._value_label.add_css_class("ring-value")
        self._unit_label = Gtk.Label(label=unit)
        self._unit_label.add_css_class("ring-unit")
        self._unit_label.set_valign(Gtk.Align.END)
        self._unit_label.set_margin_bottom(6)
        value_row.append(self._value_label)
        value_row.append(self._unit_label)

        self._caption_label = Gtk.Label(label=caption)
        self._caption_label.add_css_class("ring-caption")

        box.append(value_row)
        box.append(self._caption_label)
        self.add_overlay(box)
        self.add_css_class(f"ring-{size}")

    def set_value(
        self,
        text: str,
        fraction: float,
        *,
        color: str | None = None,
        unit: str | None = None,
        caption: str | None = None,
    ) -> None:
        self._value_label.set_text(text)
        if unit is not None:
            self._unit_label.set_text(unit)
        if caption is not None:
            self._caption_label.set_text(caption)
        self._canvas.fraction = max(0.0, min(1.0, float(fraction)))
        if color is not None:
            self._base_color = color
            if self._gradient:
                self._canvas.colors = (color, blend_hex(color, MSI_PURPLE, 0.75))
            else:
                self._canvas.colors = (color,)
        self._canvas.redraw()


# ---------------------------------------------------------------- 条形进度
class Bar(Canvas):
    __gtype_name__ = "MsiBar"

    def __init__(self, color: str = "#4f7cff", min_height: int = 8):
        super().__init__(min_height=min_height)
        self.fraction = 0.0
        self.color = color

    def set_fraction(self, fraction: float, color: str | None = None) -> None:
        self.fraction = max(0.0, min(1.0, float(fraction)))
        if color:
            self.color = color
        self.redraw()

    def draw(self, snapshot, width, height):
        radius = height / 2.0
        snapshot.append_fill(
            rounded_path(0, 0, width, height, radius),
            Gsk.FillRule.WINDING,
            make_rgba("#ffffff", 0.07),
        )
        filled = self.fraction * width
        if filled > 0.5:
            snapshot.append_fill(
                rounded_path(0, 0, max(filled, height), height, radius),
                Gsk.FillRule.WINDING,
                make_rgba(self.color, 1.0),
            )


# ---------------------------------------------------------------- 灯珠预览
class PreviewStrip(Canvas):
    __gtype_name__ = "MsiPreviewStrip"

    def __init__(self, min_height: int = 42):
        super().__init__(min_height=min_height)
        self.colors: list[tuple[int, int, int]] = []

    def set_colors(self, colors) -> None:
        self.colors = list(colors or [])
        self.redraw()

    def draw(self, snapshot, width, height):
        colors = self.colors
        if not colors:
            snapshot.append_fill(
                rounded_path(0, 0, width, height, 6),
                Gsk.FillRule.WINDING,
                make_rgba("#ffffff", 0.05),
            )
            return
        count = len(colors)
        gap = 3.0 if count < 48 else 1.5
        seg = max(1.5, (width - gap * (count - 1)) / count)
        radius = min(seg, height) / 3.0
        for index, color in enumerate(colors):
            x = index * (seg + gap)
            if x >= width:
                break
            snapshot.append_fill(
                rounded_path(x, 0, min(seg, width - x), height, radius),
                Gsk.FillRule.WINDING,
                rgba_from_rgb(color),
            )


class ColorSwatch(Canvas):
    """颜色预设的小圆块。"""

    __gtype_name__ = "MsiColorSwatch"

    def __init__(self, color: str, size: int = 26):
        super().__init__(min_width=size, min_height=size)
        self.color = color
        self.selected = False
        self._size = size
        self.set_size_request(size, size)
        self.set_hexpand(False)

    def set_color(self, color: str) -> None:
        self.color = color
        self.redraw()

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self.redraw()

    def draw(self, snapshot, width, height):
        radius = min(width, height) / 2.0
        snapshot.append_fill(
            rounded_path(0, 0, width, height, radius),
            Gsk.FillRule.WINDING,
            make_rgba(self.color, 1.0),
        )
        snapshot.append_stroke(
            rounded_path(1, 1, width - 2, height - 2, radius - 1),
            stroke_of(1.0),
            make_rgba("#000000", 0.35),
        )
        if self.selected:
            snapshot.append_stroke(
                rounded_path(0.5, 0.5, width - 1, height - 1, radius),
                stroke_of(2.0),
                make_rgba("#ffffff", 0.95),
            )


# ---------------------------------------------------------------- 折线图
class Sparkline(Canvas):
    __gtype_name__ = "MsiSparkline"

    def __init__(self, color: str = "#39D0FF", min_height: int = 120):
        super().__init__(min_height=min_height)
        self.values: list[float] = []
        self.color = color
        self.max_value: float | None = None

    def set_values(
        self, values, max_value: float | None = None, color: str | None = None
    ) -> None:
        self.values = [float(v) for v in (values or [])]
        self.max_value = max_value
        if color:
            self.color = color
        self.redraw()

    def draw(self, snapshot, width, height):
        values = self.values
        if len(values) < 2:
            snapshot.append_fill(
                rounded_path(0, 0, width, height, 6),
                Gsk.FillRule.WINDING,
                make_rgba("#ffffff", 0.05),
            )
            return
        pad = 4.0
        vmax = max(self.max_value or 0.0, max(values), 1e-6)
        step_x = (width - pad * 2) / (len(values) - 1)
        points = [
            (
                pad + i * step_x,
                height - pad - (min(v, vmax) / vmax) * (height - pad * 2),
            )
            for i, v in enumerate(values)
        ]
        area = points + [(points[-1][0], height - pad), (points[0][0], height - pad)]
        snapshot.append_fill(
            polyline_path(area + [area[0]]),
            Gsk.FillRule.WINDING,
            make_rgba(self.color, 0.16),
        )
        snapshot.append_stroke(
            polyline_path(points), stroke_of(2.2), make_rgba(self.color, 1.0)
        )
        builder = Gsk.PathBuilder()
        builder.add_circle(
            Graphene.Point().init(points[-1][0], points[-1][1]), 3.5
        )
        snapshot.append_fill(
            builder.to_path(), Gsk.FillRule.WINDING, make_rgba(self.color, 1.0)
        )


# ---------------------------------------------------------------- 数据瓷砖
class StatTile(Gtk.Box):
    """标题 + 主数值 + 副说明 + 可选进度条（副屏用）。"""

    __gtype_name__ = "MsiStatTile"

    def __init__(
        self,
        title: str,
        unit: str = "",
        accent: str = "#39D0FF",
        with_bar: bool = False,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add_css_class("dash-tile")
        self._accent = accent
        self._title = Gtk.Label(label=title, xalign=0.0)
        self._title.add_css_class("dash-section")
        value_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._value = Gtk.Label(label="--", xalign=0.0)
        self._value.add_css_class("dash-value")
        self._unit = Gtk.Label(label=unit, xalign=0.0)
        self._unit.add_css_class("dash-unit")
        self._unit.set_valign(Gtk.Align.END)
        self._unit.set_margin_bottom(4)
        value_row.append(self._value)
        value_row.append(self._unit)
        self._sub = Gtk.Label(label="", xalign=0.0)
        self._sub.add_css_class("dash-caption")
        self.append(self._title)
        self.append(value_row)
        self.append(self._sub)
        self._bar: Bar | None = None
        if with_bar:
            self._bar = Bar(color=accent, min_height=10)
            self.append(self._bar)

    def set_value(
        self,
        value: str,
        unit: str | None = None,
        sub: str | None = None,
        fraction: float | None = None,
        accent: str | None = None,
    ) -> None:
        self._value.set_text(value)
        if unit is not None:
            self._unit.set_text(unit)
        if sub is not None:
            self._sub.set_text(sub)
        if self._bar is not None and fraction is not None:
            self._bar.set_fraction(fraction, accent or self._accent)


class Kpi(Gtk.Box):
    """性能概览右上角的「标题 + 大数字」。"""

    def __init__(self, title: str, unit: str = ""):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._title = label(title, "kpi-title")
        value_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
        self._value = label("--", "kpi-value")
        self._unit = label(unit, "kpi-unit")
        self._unit.set_valign(Gtk.Align.END)
        self._unit.set_margin_bottom(7)
        value_row.append(self._value)
        value_row.append(self._unit)
        self._sub = label("", "kpi-sub")
        self.append(self._title)
        self.append(value_row)
        self.append(self._sub)

    def set(self, value: str, unit: str | None = None, sub: str | None = None):
        self._value.set_text(value)
        if unit is not None:
            self._unit.set_text(unit)
        if sub is not None:
            self._sub.set_text(sub)


class InfoRow(Gtk.Box):
    """一行「名称 ... 值」，用于性能概览/设置页。"""

    def __init__(self, name: str, value: str = "--"):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.add_css_class("info-row")
        self._name = label(name, "info-name")
        self._value = label(value, "info-value", xalign=1.0)
        self.append(self._name)
        self.append(spacer())
        self.append(self._value)

    def set_value(self, value: str) -> None:
        self._value.set_text(value)


class StatusChip(Gtk.Box):
    def __init__(self, text: str, css: str = "chip"):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._dot = label("●", "status-dot")
        self._label = label(text, "muted")
        self.append(self._dot)
        self.append(self._label)
        self._dot.set_css_classes(["status-dot", css])

    def set(self, text: str, css: str = "ok") -> None:
        self._label.set_text(text)
        self._dot.set_css_classes(["status-dot", css])


# ---------------------------------------------------------------- 灯效图标
class EffectGlyph(Canvas):
    """按灯效画一个简单的线条图标（不依赖图标主题）。"""

    __gtype_name__ = "MsiEffectGlyph"

    def __init__(self, effect: str, color: str = "#9aa3b4", min_height: int = 44):
        super().__init__(min_width=44, min_height=min_height)
        self.effect = effect
        self.color = color

    def set_color(self, color: str) -> None:
        self.color = color
        self.redraw()

    def draw(self, snapshot, width, height):
        cx, cy = width / 2.0, height / 2.0
        scale = min(width, height) / 44.0
        stroke = stroke_of(max(1.4, 1.8 * scale))
        fg = make_rgba(self.color, 0.95)
        effect = self.effect

        def line(points, color=None, width_scale=1.0):
            snapshot.append_stroke(
                polyline_path([(cx + x * scale, cy + y * scale) for x, y in points]),
                stroke_of(max(1.2, 1.8 * scale * width_scale)),
                color or fg,
            )

        if effect in ("off", "关闭"):
            snapshot.append_stroke(
                arc_path(cx, cy, 13 * scale, 0, math.tau, 48),
                stroke,
                fg,
            )
            line([(-9, -9), (9, 9)])
            return

        if effect == "static":
            line([(-14, 0), (14, 0)])
            for x in (-14, -7, 0, 7, 14):
                line([(x, -3), (x, 3)], width_scale=0.7)
            return

        if effect == "breathing":
            points = [
                (x, 9 * math.sin((x + 14) / 28 * math.tau))
                for x in range(-14, 15, 2)
            ]
            line(points)
            return

        if effect == "rainbow":
            for index, radius in enumerate((13, 10, 7)):
                color = ("#eb2c43", "#ffd166", "#4cc9ff")[index]
                snapshot.append_stroke(
                    arc_path(cx, cy, radius * scale, math.pi, math.tau, 24),
                    stroke_of(max(1.2, 1.8 * scale)),
                    make_rgba(color, 0.95),
                )
            return

        if effect == "wave":
            for offset in (-6, 0, 6):
                points = [
                    (x, offset + 5 * math.sin((x + 14) / 28 * math.tau))
                    for x in range(-14, 15, 2)
                ]
                line(points)
            return

        if effect == "gradient":
            snapshot.append_fill(
                rounded_path(cx - 14 * scale, cy - 7 * scale, 28 * scale, 14 * scale, 3 * scale),
                Gsk.FillRule.WINDING,
                make_rgba("#eb2c43", 0.85),
            )
            snapshot.append_fill(
                rounded_path(cx - 7 * scale, cy - 7 * scale, 21 * scale, 14 * scale, 3 * scale),
                Gsk.FillRule.WINDING,
                make_rgba("#3940dd", 0.55),
            )
            return

        if effect == "temp":
            line([(0, -13), (0, 5)])
            snapshot.append_stroke(
                arc_path(cx, cy + 9 * scale, 5 * scale, 0, math.tau, 32),
                stroke_of(max(1.4, 2.0 * scale)),
                fg,
            )
            line([(-9, -5), (-6, -5)], width_scale=0.7)
            line([(-9, 0), (-6, 0)], width_scale=0.7)
            line([(-9, 5), (-6, 5)], width_scale=0.7)
            return

        line([(-12, 0), (12, 0)])


class EffectCard(Gtk.Box):
    __gtype_name__ = "MsiEffectCard"

    def __init__(
        self,
        effect: str,
        title: str,
        on_click: Callable[[str], None],
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("effect-frame")
        self.effect = effect
        button = Gtk.Button()
        button.set_hexpand(True)
        button.set_vexpand(True)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.set_halign(Gtk.Align.CENTER)
        content.set_valign(Gtk.Align.CENTER)
        self._glyph = EffectGlyph(effect)
        self._glyph.set_hexpand(False)
        self._glyph.set_size_request(46, 46)
        self._label = label(title, "effect-label")
        content.append(self._glyph)
        content.append(self._label)
        button.set_child(content)
        button.connect("clicked", lambda _b: on_click(self.effect))
        self.append(button)
        self._button = button

    def set_selected(self, selected: bool) -> None:
        if selected:
            self.add_css_class("selected")
            self._glyph.set_color("#ffffff")
        else:
            self.remove_css_class("selected")
            self._glyph.set_color("#9aa3b4")


class FanCard(Gtk.Box):
    __gtype_name__ = "MsiFanCard"

    def __init__(self, on_click: Callable[[int], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("fan-frame")
        self.channel = 0
        button = Gtk.Button()
        button.set_hexpand(True)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._name = label(t("风扇"), "fan-name")
        self._duty = label("--", "fan-unit", xalign=1.0)
        top.append(self._name)
        top.append(spacer())
        top.append(self._duty)
        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._rpm = label("--", "fan-rpm")
        self._unit = label("RPM", "fan-unit")
        self._unit.set_valign(Gtk.Align.END)
        self._unit.set_margin_bottom(3)
        bottom.append(self._rpm)
        bottom.append(self._unit)
        bottom.append(spacer())
        self._bar = Bar(color=MSI_RED, min_height=4)
        self._bar.set_size_request(90, 4)
        self._bar.set_valign(Gtk.Align.CENTER)
        bottom.append(self._bar)
        content.append(top)
        content.append(bottom)
        button.set_child(content)
        button.connect("clicked", lambda _b: on_click(self.channel))
        self.append(button)

    def set_data(self, fan: FanChannel, duty: int | None, selected: bool) -> None:
        self.channel = fan.channel
        self._name.set_text(localize_name(fan.label))
        self._rpm.set_text(str(fan.rpm) if fan.rpm else "--")
        percent = duty if duty is not None else fan.percent
        if fan.pump_mode_writable:
            self._duty.set_text(f"{percent}%" if percent is not None else "--")
        elif not fan.writable:
            self._duty.set_text(t("只读"))
        else:
            self._duty.set_text(
                f"{percent}%" if percent is not None else t("自动")
            )
        self._bar.set_fraction((percent or 0) / 100.0)
        if selected:
            self.add_css_class("selected")
        else:
            self.remove_css_class("selected")


class FeatureCard(Gtk.Button):
    __gtype_name__ = "MsiFeatureCard"

    def __init__(
        self,
        title: str,
        subtitle: str,
        description: str,
        icon_name: str,
        on_click: Callable[[], None],
    ):
        super().__init__()
        self.add_css_class("feature-card")
        self.set_hexpand(True)
        self.set_vexpand(True)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        head.append(icon(icon_name, 30, "feature-icon"))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        text.append(label(title, "feature-title"))
        text.append(label(subtitle, "feature-version"))
        head.append(text)
        content.append(head)
        desc = wrap_label(description, "feature-desc")
        desc.set_vexpand(True)
        content.append(desc)
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        open_label = label(t("打开"), "feature-open")
        footer.append(open_label)
        footer.append(icon("go-next-symbolic", 14, "muted"))
        footer.append(spacer())
        content.append(footer)
        self.set_child(content)
        self.connect("clicked", lambda _b: on_click())


# ---------------------------------------------------------------- 导航/页签
class NavTab(Gtk.Box):
    __gtype_name__ = "MsiNavTab"

    def __init__(self, title: str, icon_name: str, on_click: Callable[[], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._button = Gtk.Button()
        self._button.add_css_class("nav-tab")
        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        content.set_halign(Gtk.Align.CENTER)
        self._image = icon(icon_name, 22, "nav-icon")
        self._label = label(title)
        content.append(self._image)
        content.append(self._label)
        self._button.set_child(content)
        self._button.connect("clicked", lambda _b: on_click())
        self._bar = Gtk.Box()
        self._bar.add_css_class("nav-underline")
        self._bar.set_visible(False)
        self.append(self._button)
        self.append(self._bar)

    def set_active(self, active: bool) -> None:
        if active:
            self._button.add_css_class("nav-tab-active")
        else:
            self._button.remove_css_class("nav-tab-active")
        self._bar.set_visible(active)


class ProfileTabs(Gtk.Box):
    __gtype_name__ = "MsiProfileTabs"

    def __init__(
        self,
        names: Sequence[str],
        on_select: Callable[[int], None],
        *,
        checked: bool = True,
    ):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self._on_select = on_select
        self._checked = checked
        self._buttons: list[Gtk.Button] = []
        self._bars: list[Gtk.Box] = []
        self._labels: list[str] = list(names)
        for index, name in enumerate(names):
            wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            wrapper.set_hexpand(True)
            bar = Gtk.Box()
            bar.add_css_class("profile-bar-idle")
            button = Gtk.Button(label=name)
            button.add_css_class("profile-tab")
            button.set_hexpand(True)
            button.connect(
                "clicked", lambda _b, i=index: self._on_select(i)
            )
            wrapper.append(bar)
            wrapper.append(button)
            self.append(wrapper)
            self._buttons.append(button)
            self._bars.append(bar)

    def set_active(self, index: int) -> None:
        for i, (button, bar) in enumerate(zip(self._buttons, self._bars)):
            active = i == index
            if active:
                button.add_css_class("profile-tab-active")
                text = self._labels[i]
                button.set_label(f"✓  {text}" if self._checked else text)
                bar.set_css_classes(["profile-bar"])
            else:
                button.remove_css_class("profile-tab-active")
                button.set_label(self._labels[i])
                bar.set_css_classes(["profile-bar-idle"])


class ModeButton(Gtk.Button):
    __gtype_name__ = "MsiModeButton"

    def __init__(self, text: str, on_click: Callable[[], None]):
        super().__init__(label=text)
        self.add_css_class("mode-button")
        self.connect("clicked", lambda _b: on_click())

    def set_active(self, active: bool) -> None:
        if active:
            self.add_css_class("mode-button-active")
        else:
            self.remove_css_class("mode-button-active")


# ---------------------------------------------------------------- 风扇曲线
def _smooth_curve(points: list[tuple[float, float]], steps: int = 14):
    """Catmull-Rom 插值，让曲线像 MSI Center 一样圆滑。"""
    if len(points) < 2:
        return points
    padded = [points[0]] + points + [points[-1]]
    result: list[tuple[float, float]] = []
    for index in range(1, len(padded) - 2):
        p0, p1, p2, p3 = padded[index - 1 : index + 3]
        for step in range(steps):
            t = step / steps
            t2, t3 = t * t, t * t * t
            x = 0.5 * (
                (2 * p1[0])
                + (-p0[0] + p2[0]) * t
                + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3
            )
            y = 0.5 * (
                (2 * p1[1])
                + (-p0[1] + p2[1]) * t
                + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3
            )
            result.append((x, y))
    result.append(points[-1])
    return result


class CurveCanvas(Canvas):
    __gtype_name__ = "MsiCurveCanvas"

    def __init__(self, min_height: int = 230):
        super().__init__(min_height=min_height)
        self.points: list[tuple[float, int]] = list(FanCurve.normalize(
            ((25, 28), (40, 36), (55, 50), (68, 68), (80, 88), (88, 100))
        ).points)
        self.on_change: Callable[[list[tuple[float, int]]], None] | None = None
        self.on_commit: Callable[[list[tuple[float, int]]], None] | None = None
        self._drag_index: int | None = None
        self._drag_start: tuple[float, float] | None = None

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)

        click = Gtk.GestureClick()
        click.set_button(0)
        click.connect("pressed", self._on_pressed)
        self.add_controller(click)

    # ------------------------------------------------------------ 坐标
    @staticmethod
    def _pad() -> float:
        return 14.0

    def _to_xy(self, temp: float, duty: float, width: float, height: float):
        pad = self._pad()
        x = pad + (width - pad * 2) * max(0.0, min(100.0, temp)) / 100.0
        y = height - pad - (height - pad * 2) * max(0.0, min(100.0, duty)) / 100.0
        return x, y

    def _from_xy(self, x: float, y: float, width: float, height: float):
        pad = self._pad()
        temp = (x - pad) / max(1.0, width - pad * 2) * 100.0
        duty = (height - pad - y) / max(1.0, height - pad * 2) * 100.0
        return max(0.0, min(100.0, temp)), max(0.0, min(100.0, duty))

    # ------------------------------------------------------------ 绘制
    def draw(self, snapshot, width, height):
        pad = self._pad()
        snapshot.append_fill(
            rounded_path(0, 0, width, height, 4),
            Gsk.FillRule.WINDING,
            make_rgba("#1d2028", 1.0),
        )
        # 网格
        for value in (0, 25, 50, 75, 100):
            x, y = self._to_xy(value, value, width, height)
            snapshot.append_stroke(
                polyline_path([(pad, y), (width - pad, y)]),
                stroke_of(1.0),
                make_rgba("#ffffff", 0.06),
            )
            snapshot.append_stroke(
                polyline_path([(x, pad), (x, height - pad)]),
                stroke_of(1.0),
                make_rgba("#ffffff", 0.06),
            )

        points = list(self.points)
        if len(points) < 2:
            return
        pixels = [self._to_xy(temp, duty, width, height) for temp, duty in points]
        smooth = _smooth_curve(pixels)

        # 填充
        area = smooth + [(smooth[-1][0], height - pad), (smooth[0][0], height - pad)]
        snapshot.append_fill(
            polyline_path(area + [area[0]]),
            Gsk.FillRule.WINDING,
            make_rgba(MSI_RED, 0.10),
        )
        # 渐变曲线
        segments = max(6, len(smooth) - 1)
        for index in range(segments):
            ratio = index / max(1, segments - 1)
            snapshot.append_stroke(
                polyline_path([smooth[index], smooth[index + 1]]),
                stroke_of(2.6),
                make_rgba(gradient_at(ratio), 1.0),
            )

        # 节点
        for temp, duty in points:
            x, y = self._to_xy(temp, duty, width, height)
            builder = Gsk.PathBuilder()
            builder.add_circle(Graphene.Point().init(x, y), 5.0)
            snapshot.append_fill(
                builder.to_path(), Gsk.FillRule.WINDING, make_rgba("#f4f7fd", 1.0)
            )
            builder2 = Gsk.PathBuilder()
            builder2.add_circle(Graphene.Point().init(x, y), 3.0)
            snapshot.append_fill(
                builder2.to_path(), Gsk.FillRule.WINDING, make_rgba(MSI_RED, 1.0)
            )

    # ------------------------------------------------------------ 交互
    def _nearest(self, x: float, y: float, width: float, height: float) -> int | None:
        best_index = None
        best_distance = 20.0
        for index, (temp, duty) in enumerate(self.points):
            px, py = self._to_xy(temp, duty, width, height)
            distance = ((px - x) ** 2 + (py - y) ** 2) ** 0.5
            if distance < best_distance:
                best_distance = distance
                best_index = index
        return best_index

    def _on_drag_begin(self, _gesture, start_x, start_y):
        width = float(self.get_width())
        height = float(self.get_height())
        index = self._nearest(start_x, start_y, width, height)
        if index is None:
            self._drag_index = None
            return
        self._drag_index = index
        self._drag_start = (self.points[index][0], float(self.points[index][1]))

    def _on_drag_update(self, _gesture, offset_x, offset_y):
        index = self._drag_index
        if index is None or self._drag_start is None:
            return
        width = float(self.get_width())
        height = float(self.get_height())
        start_x, start_y = self._to_xy(
            self._drag_start[0], self._drag_start[1], width, height
        )
        temp, duty = self._from_xy(
            start_x + offset_x, start_y + offset_y, width, height
        )
        low = 0.0 if index == 0 else self.points[index - 1][0] + 2.0
        high = 100.0 if index == len(self.points) - 1 else self.points[index + 1][0] - 2.0
        temp = max(low, min(high, temp))
        self.points[index] = (round(temp, 1), int(round(duty)))
        self.redraw()
        if self.on_change is not None:
            self.on_change(list(self.points))

    def _on_drag_end(self, _gesture, _offset_x, _offset_y):
        index, self._drag_index = self._drag_index, None
        self._drag_start = None
        if index is not None and self.on_commit is not None:
            self.on_commit(list(self.points))

    def _on_pressed(self, gesture, n_press, x, y):
        width = float(self.get_width())
        height = float(self.get_height())
        button = 1
        try:
            button = gesture.get_current_button()
        except Exception:
            pass
        if button == 3:
            index = self._nearest(x, y, width, height)
            if index is not None and len(self.points) > 2:
                del self.points[index]
                self.redraw()
                if self.on_commit is not None:
                    self.on_commit(list(self.points))
            return
        if n_press == 2:
            temp, duty = self._from_xy(x, y, width, height)
            if len(self.points) < 12:
                self.points.append((round(temp, 1), int(round(duty))))
                self.points.sort()
                self.redraw()
                if self.on_commit is not None:
                    self.on_commit(list(self.points))

    def set_points(self, points) -> None:
        self.points = list(FanCurve.normalize(points).points)
        self.redraw()


class CurveEditor(Gtk.Box):
    """带坐标标签的曲线编辑器。"""

    __gtype_name__ = "MsiCurveEditor"

    def __init__(self, min_height: int = 230):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.canvas = CurveCanvas(min_height=min_height)
        self.canvas.set_vexpand(True)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        y_axis = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        y_axis.set_size_request(32, -1)
        y_axis.set_margin_top(14)
        y_axis.set_margin_bottom(14)
        y_axis.set_homogeneous(True)
        for text in ("100", "75", "50", "25", "0"):
            item = label(text, "axis-label", xalign=1.0)
            item.set_hexpand(True)
            y_axis.append(item)
        body.append(y_axis)
        body.append(self.canvas)
        self.append(body)

        x_axis = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        x_axis.set_margin_start(40)
        x_axis.set_homogeneous(True)
        for text in ("0°C", "25°C", "50°C", "75°C", "100°C"):
            x_axis.append(label(text, "axis-label", xalign=0.5))
        self.append(x_axis)

    def set_points(self, points) -> None:
        self.canvas.set_points(points)

    def get_points(self) -> list[tuple[float, int]]:
        return list(self.canvas.points)

    def set_callbacks(self, on_change=None, on_commit=None) -> None:
        self.canvas.on_change = on_change
        self.canvas.on_commit = on_commit


# ---------------------------------------------------------------- 副屏预览
class DashboardPreview(Gtk.Box):
    """1080×1920 副屏的按比例缩略图，设置页实时刷新。"""

    __gtype_name__ = "MsiDashboardPreview"

    def __init__(self, accent: str = "#39D0FF"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add_css_class("preview-screen")
        self.set_size_request(246, 430)
        self.set_halign(Gtk.Align.CENTER)
        self._accent = accent

        self._time = label("--:--", "preview-time")
        self._date = label("", "preview-date")
        clock = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        clock.append(self._time)
        clock.append(self._date)
        self.append(clock)

        self._ring = RingGauge(
            caption=t("CPU 温度"),
            size="preview",
            color=accent,
            unit="°C",
            min_height=120,
        )
        self._ring.set_size_request(140, 140)
        self._ring.set_halign(Gtk.Align.CENTER)
        self.append(self._ring)

        tiles = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        tiles.set_homogeneous(True)
        self._cpu_tile = self._preview_tile(tiles, t("CPU 负载"))
        self._ram_tile = self._preview_tile(tiles, t("内存"))
        self.append(tiles)

        tiles2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        tiles2.set_homogeneous(True)
        self._net_tile = self._preview_tile(tiles2, t("网络"))
        self._fan_tile = self._preview_tile(tiles2, t("风扇"))
        self.append(tiles2)
        flex = Gtk.Box()
        flex.set_vexpand(True)
        self.append(flex)
        dots = label("●   ○   ○", "preview-label", xalign=0.5)
        dots.set_hexpand(True)
        self.append(dots)

    def _preview_tile(self, parent: Gtk.Box, title: str) -> Gtk.Label:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.add_css_class("preview-tile")
        box.append(label(title, "preview-label"))
        value = label("--", "preview-value")
        box.append(value)
        parent.append(box)
        return value

    def update(self, snapshot: Snapshot | None, now=None) -> None:
        moment = now or time.localtime()
        self._time.set_text(time.strftime("%H:%M", moment))
        self._date.set_text(
            format_date(moment.tm_mon, moment.tm_mday, moment.tm_wday)
        )
        if snapshot is None:
            return
        temp = snapshot.cpu_temp
        self._ring.set_value(
            f"{temp:.0f}" if temp is not None else "--",
            (temp or 0.0) / 100.0,
            caption=t("CPU 温度"),
        )
        self._cpu_tile.set_text(f"{snapshot.cpu_util:.0f}%")
        self._ram_tile.set_text(f"{snapshot.ram_percent:.0f}%")
        self._net_tile.set_text(f"{snapshot.net_down:.1f} MB/s")
        fans = snapshot.fans
        if fans:
            self._fan_tile.set_text(f"{max(fans, key=lambda item: item[1])[1]} RPM")
        elif snapshot.gpu and snapshot.gpu.fan is not None:
            self._fan_tile.set_text(f"{snapshot.gpu.fan:.0f}%")
        else:
            self._fan_tile.set_text("--")
