"""自绘控件与小组件。

绘制一律使用 GTK4 原生的 ``Gsk`` 快照 API（Gsk.Path / append_fill / append_stroke），
不依赖 python3-gi-cairo，因此在任何标准 PyGObject 环境都能正常渲染。
"""

from __future__ import annotations

import math

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Graphene, Gsk, Gtk  # noqa: E402

from ..lighting.protocol import hex_to_rgb  # noqa: E402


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


def set_button_color(button: Gtk.ColorDialogButton, hex_color: str) -> None:
    color = Gdk.RGBA()
    color.parse(hex_color if hex_color.startswith("#") else f"#{hex_color}")
    button.set_rgba(color)


def color_button(
    initial_hex: str, on_changed=None, title: str = "选择颜色"
) -> Gtk.ColorDialogButton:
    dialog = Gtk.ColorDialog(title=title, with_alpha=False)
    try:
        button = Gtk.ColorDialogButton(dialog=dialog)
    except TypeError:  # 兼容旧版绑定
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
        stroke = Gsk.Stroke()
        stroke.set_line_width(width)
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

    corner(x + radius, y + radius, math.pi, 1.5 * math.pi)          # 左上
    corner(x + w - radius, y + radius, 1.5 * math.pi, 2.0 * math.pi)  # 右上
    corner(x + w - radius, y + h - radius, 0.0, 0.5 * math.pi)        # 右下
    corner(x + radius, y + h - radius, 0.5 * math.pi, math.pi)        # 左下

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
        size = self._min_width if orientation == Gtk.Orientation.HORIZONTAL else self._min_height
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
class Card(Gtk.Box):
    """带标题的卡片容器。"""

    def __init__(self, title: str | None = None, spacing: int = 12):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
        self.add_css_class("card")
        if title:
            label_widget = Gtk.Label(label=title, xalign=0.0)
            label_widget.add_css_class("card-title")
            self.append(label_widget)

    def add(self, widget: Gtk.Widget) -> Gtk.Widget:
        self.append(widget)
        return widget


def row(*widgets: Gtk.Widget, spacing: int = 10) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)
    for widget in widgets:
        box.append(widget)
    return box


def label(text: str = "", css: str | None = None, xalign: float = 0.0) -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=xalign)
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


# ---------------------------------------------------------------- 环型仪表
class _RingCanvas(Canvas):
    __gtype_name__ = "MsiRingCanvas"

    def __init__(self, min_height: int = 180):
        super().__init__(min_height=min_height)
        self.fraction = 0.0
        self.color = "#39D0FF"

    def draw(self, snapshot, width, height):
        cx, cy = width / 2.0, height / 2.0
        radius = min(width, height) / 2.0 - 12
        if radius <= 6:
            return
        track = max(6.0, radius * 0.10)

        snapshot.append_stroke(
            arc_path(cx, cy, radius, 0, math.tau, 140),
            stroke_of(track),
            make_rgba("#ffffff", 0.055),
        )
        snapshot.append_stroke(
            arc_path(cx, cy, radius - track * 0.95, 0, math.tau, 140),
            stroke_of(max(1.0, track * 0.13)),
            make_rgba("#ffffff", 0.045),
        )

        if self.fraction > 0.002:
            start = -math.pi / 2.0
            end = start + math.tau * self.fraction
            snapshot.append_stroke(
                arc_path(cx, cy, radius, start, end),
                stroke_of(track * 2.1),
                make_rgba(self.color, 0.10),
            )
            snapshot.append_stroke(
                arc_path(cx, cy, radius, start, end),
                stroke_of(track),
                make_rgba(self.color, 1.0),
            )


class RingGauge(Gtk.Overlay):
    """圆环仪表：圆环自绘，中心文字用 GTK 标签叠加（更清晰、可缩放）。"""

    __gtype_name__ = "MsiRingGauge"

    def __init__(self, caption: str = "", size: str = "md", color: str = "#39D0FF", unit: str = ""):
        super().__init__()
        self._canvas = _RingCanvas()
        self._canvas.color = color
        self.set_child(self._canvas)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)

        value_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        value_row.set_halign(Gtk.Align.CENTER)
        self._value_label = Gtk.Label(label="--")
        self._value_label.add_css_class("ring-value")
        self._unit_label = Gtk.Label(label=unit)
        self._unit_label.add_css_class("ring-unit")
        self._unit_label.set_valign(Gtk.Align.END)
        self._unit_label.set_margin_bottom(10)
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
            self._canvas.color = color
        self._canvas.redraw()


# ---------------------------------------------------------------- 条形进度
class Bar(Canvas):
    __gtype_name__ = "MsiBar"

    def __init__(self, color: str = "#39D0FF", min_height: int = 10):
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
                rounded_path(0, 0, width, height, 8),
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


# ---------------------------------------------------------------- 折线图
class Sparkline(Canvas):
    __gtype_name__ = "MsiSparkline"

    def __init__(self, color: str = "#39D0FF", min_height: int = 120):
        super().__init__(min_height=min_height)
        self.values: list[float] = []
        self.color = color
        self.max_value: float | None = None

    def set_values(self, values, max_value: float | None = None, color: str | None = None) -> None:
        self.values = [float(v) for v in (values or [])]
        self.max_value = max_value
        if color:
            self.color = color
        self.redraw()

    def draw(self, snapshot, width, height):
        values = self.values
        if len(values) < 2:
            snapshot.append_fill(
                rounded_path(0, 0, width, height, 10),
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
            polyline_path(points),
            stroke_of(2.5),
            make_rgba(self.color, 1.0),
        )

        builder = Gsk.PathBuilder()
        builder.add_circle(Graphene.Point().init(points[-1][0], points[-1][1]), 4.0)
        snapshot.append_fill(
            builder.to_path(), Gsk.FillRule.WINDING, make_rgba(self.color, 1.0)
        )


# ---------------------------------------------------------------- 数据瓷砖
class StatTile(Gtk.Box):
    """标题 + 主数值 + 副说明 + 可选进度条。"""

    __gtype_name__ = "MsiStatTile"

    def __init__(self, title: str, unit: str = "", accent: str = "#39D0FF", with_bar: bool = False):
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
