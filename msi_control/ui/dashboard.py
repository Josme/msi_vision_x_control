"""副屏全屏仪表盘。

布局按 1080×1920 竖屏设计，但所有尺寸都相对于窗口分配，横屏/其它分辨率也能
自适应。触摸：左右滑动切换页面，点击底部圆点也可切换。
"""

from __future__ import annotations

import datetime
import math
from collections.abc import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Graphene, Gtk  # noqa: E402

from ..config import Config  # noqa: E402
from ..i18n import format_date, format_uptime, t  # noqa: E402
from ..panel import PanelBacklight  # noqa: E402
from ..stats import Snapshot, StatsCollector  # noqa: E402
from .widgets import RingGauge, Sparkline, StatTile  # noqa: E402


def temp_color(temp: float | None, accent: str) -> str:
    if temp is None:
        return "#5b6b80"
    if temp >= 85:
        return "#ff4d5e"
    if temp >= 70:
        return "#ffb020"
    if temp >= 55:
        return "#ffd166"
    return accent


def format_rate(value: float) -> str:
    if value >= 100:
        return f"{value:.0f}"
    if value >= 10:
        return f"{value:.1f}"
    return f"{value:.2f}"


class _SleepScreen(Gtk.Widget):
    """整屏触摸区。悬停、按下和键盘聚焦时都保持纯黑。"""

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        black = Gdk.RGBA()
        black.parse("black")
        bounds = Graphene.Rect().init(0, 0, self.get_width(), self.get_height())
        snapshot.append_color(black, bounds)


class DashboardWindow(Gtk.Window):
    def __init__(
        self,
        app: Gtk.Application | None,
        collector: StatsCollector,
        cfg: Config,
        monitor: Gdk.Monitor | None = None,
        on_close=None,
        fullscreen: bool = True,
        panel_backlight: PanelBacklight | None = None,
    ):
        super().__init__(application=app)
        self._collector = collector
        self._cfg = cfg
        self._on_close = on_close
        self._backlight = panel_backlight
        self._accent = cfg.accent
        self._timeout_id = 0
        self._rotation_id = 0
        self._monitor = monitor if fullscreen else None
        if self._monitor is not None:
            self._monitor_handler = monitor.connect("invalidate", lambda *_: self.close())

        self.set_decorated(not fullscreen)
        self.set_title(t("MSI Center 副屏"))
        self.add_css_class("dashboard")
        width, height = (1080, 1920) if fullscreen else (640, 900)
        self.set_default_size(width, height)
        if monitor is not None and fullscreen:
            height = monitor.get_geometry().height
        self._ring_size = "lg" if height >= 1300 else "md"

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self._stack.set_transition_duration(240)
        self._stack.set_vexpand(True)

        self._build_overview()
        self._build_trends()
        clock = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        clock.set_valign(Gtk.Align.CENTER)
        self._clock_time = Gtk.Label()
        self._clock_time.add_css_class("dash-clock")
        self._clock_date = Gtk.Label()
        self._clock_date.add_css_class("dash-date")
        clock.append(self._clock_time)
        clock.append(self._clock_date)
        self._stack.add_named(clock, "clock")

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        root.add_css_class("dashboard-root")
        root.set_margin_top(44)
        root.set_margin_bottom(30)
        root.set_margin_start(44)
        root.set_margin_end(44)
        root.append(self._stack)
        root.append(self._build_footer())
        self._on_wake: Callable[[], None] | None = None
        mask = _SleepScreen()
        mask.set_cursor_from_name("none")
        self._wake_click = Gtk.GestureClick()
        self._wake_click.connect("released", self._request_wake)
        mask.add_controller(self._wake_click)
        self._screen = Gtk.Stack()
        self._screen.add_named(root, "dashboard")
        self._screen.add_named(mask, "sleep")
        self.set_child(self._screen)
        self.show_page(cfg.dashboard_start)
        self.sync_sleep()

        swipe = Gtk.GestureSwipe()
        swipe.connect("swipe", self._on_swipe)
        root.add_controller(swipe)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

        self.connect("close-request", self._on_close_request)

        self._tick()
        self._timeout_id = GLib.timeout_add(self._interval_ms(), self._tick)

        self.present()
        if not fullscreen:
            return
        if monitor is not None:
            self.fullscreen_on_monitor(monitor)
        else:
            self.fullscreen()

    # ------------------------------------------------------------ 构建
    def _interval_ms(self) -> int:
        return max(250, int(float(self._cfg.dashboard_interval) * 1000))

    def _build_overview(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)

        # 时间 / 日期
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._time_label = Gtk.Label(label="--:--", xalign=0.0)
        self._time_label.add_css_class("dash-time")
        self._date_label = Gtk.Label(label="", xalign=0.0)
        self._date_label.add_css_class("dash-date")
        header.append(self._time_label)
        header.append(self._date_label)
        page.append(header)

        # 大环：CPU 温度
        self._cpu_ring = RingGauge(
            caption=t("CPU 温度"), size=self._ring_size, color=self._accent, unit="°C"
        )
        self._cpu_ring.set_vexpand(True)
        self._cpu_ring.set_hexpand(True)
        page.append(self._cpu_ring)

        # 两大瓷砖
        self._cpu_tile = StatTile(
            t("CPU 负载"), unit="%", accent=self._accent, with_bar=True
        )
        self._ram_tile = StatTile(
            t("内存"), unit="%", accent="#a78bfa", with_bar=True
        )
        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        row1.set_homogeneous(True)
        row1.append(self._cpu_tile)
        row1.append(self._ram_tile)
        page.append(row1)

        # GPU
        self._gpu_temp_tile = StatTile(
            t("显卡温度"), unit="°C", accent="#4ade80", with_bar=True
        )
        self._gpu_load_tile = StatTile(
            t("显卡负载"), unit="%", accent="#4ade80", with_bar=True
        )
        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        row2.set_homogeneous(True)
        row2.append(self._gpu_temp_tile)
        row2.append(self._gpu_load_tile)
        page.append(row2)

        # 网络 / 风扇
        self._net_tile = StatTile(t("网络"), unit="MB/s", accent="#38bdf8")
        self._sys_tile = StatTile(t("风扇 / 功耗"), unit="RPM", accent="#f472b6")
        row3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        row3.set_homogeneous(True)
        row3.append(self._net_tile)
        row3.append(self._sys_tile)
        page.append(row3)

        self._stack.add_titled(page, "overview", t("概览"))

    def _build_trends(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)

        title = Gtk.Label(label=t("趋势 · 最近 3 分钟"), xalign=0.0)
        title.add_css_class("dash-caption")
        page.append(title)

        self._trend_cpu = self._trend_card(page, t("CPU 温度"), "°C", "#ff8f6b")
        self._trend_gpu = self._trend_card(page, t("显卡负载"), "%", "#4ade80")
        self._trend_net = self._trend_card(page, t("网络下行"), "MB/s", "#38bdf8")

        footer_tile = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=26)
        footer_tile.add_css_class("dash-tile")
        self._uptime_label = Gtk.Label(label=t("运行 --"), xalign=0.0)
        self._uptime_label.add_css_class("dash-caption")
        self._proc_label = Gtk.Label(label=t("进程 --"), xalign=0.0)
        self._proc_label.add_css_class("dash-caption")
        self._load_label = Gtk.Label(label=t("负载 --"), xalign=0.0)
        self._load_label.add_css_class("dash-caption")
        footer_tile.append(self._uptime_label)
        footer_tile.append(self._proc_label)
        footer_tile.append(self._load_label)
        page.append(footer_tile)

        self._stack.add_titled(page, "trends", t("趋势"))

    def _trend_card(self, page: Gtk.Box, title: str, unit: str, color: str) -> Sparkline:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("dash-tile")
        box.set_vexpand(True)
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name = Gtk.Label(label=title, xalign=0.0)
        name.add_css_class("dash-section")
        name.set_hexpand(True)
        unit_label = Gtk.Label(label=unit, xalign=1.0)
        unit_label.add_css_class("dash-unit")
        head.append(name)
        head.append(unit_label)
        chart = Sparkline(color=color, min_height=150)
        chart.set_vexpand(True)
        box.append(head)
        box.append(chart)
        page.append(box)
        return chart

    def _build_footer(self) -> Gtk.Widget:
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        footer.set_halign(Gtk.Align.CENTER)
        self._dots = {}
        for name in self._cfg.dashboard_pages:
            button = Gtk.Button(label="●")
            button.set_size_request(60, 56)
            button.connect("clicked", lambda _, page=name: self.show_page(page))
            self._dots[name] = button
            footer.append(button)
        self._sleep_button = Gtk.Button(label=t("休眠"))
        self._sleep_button.set_size_request(100, 56)
        self._sleep_button.add_css_class("ghost-button")
        self._sleep_button.connect("clicked", self._sleep)
        self._sleep_button.set_visible(False)
        footer.append(self._sleep_button)
        return footer

    # ------------------------------------------------------------ 交互
    @property
    def sleeping(self) -> bool:
        return self._screen.get_visible_child_name() == "sleep"

    def _sleep(self, _button) -> None:
        if self._backlight:
            self._backlight.sleep()
            self.sync_sleep()

    def _wake(self) -> None:
        if self._backlight and self._backlight.wake():
            self.set_sleeping(False)

    def sync_sleep(self) -> None:
        if self._backlight:
            state = self._backlight.state
            self._sleep_button.set_visible(state.available)
            self.set_sleeping(state.available and state.raw == 0, self._wake)

    def set_sleeping(self, sleeping: bool, on_wake: Callable[[], None] | None = None) -> None:
        """由主窗口确认背光状态后切换画面，触摸时请求恢复亮度。"""
        self._on_wake = on_wake if sleeping else None
        if sleeping == self.sleeping:
            return
        self._screen.set_visible_child_name("sleep" if sleeping else "dashboard")
        self.reset_rotation()

    def _request_wake(self, *_args) -> None:
        if self._on_wake is not None:
            self._on_wake()
        else:
            self.set_sleeping(False)

    def _on_swipe(self, _gesture, vx: float, _vy: float) -> None:
        if abs(vx) < max(120, abs(_vy)):
            return
        self._cycle_page(1 if vx < 0 else -1)

    @property
    def current_page(self) -> str:
        return self._stack.get_visible_child_name()

    def _cycle_page(self, step: int) -> None:
        names = self._cfg.dashboard_pages
        self.show_page(names[(names.index(self.current_page) + step) % len(names)])

    def show_page(self, name: str) -> None:
        if self.sleeping:
            return
        self._stack.set_visible_child_name(name)
        for page, button in self._dots.items():
            button.set_css_classes(["flat", "dash-dot-active" if page == name else "dash-dot"])
        self.reset_rotation()

    def reset_rotation(self) -> None:
        if self._rotation_id:
            GLib.source_remove(self._rotation_id)
            self._rotation_id = 0
        if not self.sleeping and self._cfg.dashboard_rotation:
            self._rotation_id = GLib.timeout_add(self._cfg.dashboard_rotation * 1000, self._rotate)

    def _rotate(self) -> bool:
        self._rotation_id = 0
        self._cycle_page(1)
        return False

    def _on_key(self, _controller, keyval, _keycode, _state) -> bool:
        if self.sleeping:
            self._request_wake()
            return True
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
            self._cycle_page(1 if keyval == Gdk.KEY_Right else -1)
            return True
        return False

    def _on_close_request(self, *_args) -> bool:
        self.stop()
        if self._on_close is not None:
            self._on_close()
        return False

    # ------------------------------------------------------------ 刷新
    def _tick(self) -> bool:
        if self._backlight:
            self._backlight.refresh()
            self.sync_sleep()
            if self.sleeping:
                return True
        self._accent = self._cfg.accent
        now = datetime.datetime.now()
        self._time_label.set_text(now.strftime("%H:%M"))
        self._date_label.set_text(
            format_date(now.month, now.day, now.weekday())
        )

        self._clock_time.set_text(self._time_label.get_text())
        self._clock_date.set_text(self._date_label.get_text())
        snapshot = self._collector.latest()
        if snapshot is not None:
            self._update_snapshot(snapshot)
            self._update_trends(snapshot)
        return True

    def _update_snapshot(self, snap: Snapshot) -> None:
        accent = self._accent
        temp = snap.cpu_temp
        self._cpu_ring.set_value(
            f"{temp:.0f}" if temp is not None else "--",
            (temp or 0.0) / 100.0,
            color=temp_color(temp, accent),
            unit="°C",
            caption=t("CPU 温度"),
        )

        self._cpu_tile.set_value(
            f"{snap.cpu_util:.0f}",
            "%",
            sub=(
                t(
                    "{freq:.1f} GHz · 负载 {load:.1f}",
                    freq=snap.cpu_freq / 1000,
                    load=snap.load1,
                )
                if snap.cpu_freq
                else ""
            ),
            fraction=snap.cpu_util / 100.0,
            accent=accent,
        )
        self._ram_tile.set_value(
            f"{snap.ram_percent:.0f}",
            "%",
            sub=f"{snap.ram_used:.1f} / {snap.ram_total:.1f} GB",
            fraction=snap.ram_percent / 100.0,
            accent="#a78bfa",
        )

        gpu = snap.gpu
        if gpu is not None:
            gtemp = gpu.temp
            self._gpu_temp_tile.set_value(
                f"{gtemp:.0f}" if gtemp is not None else "--",
                "°C",
                sub=gpu.name[:26] if gpu.name else "NVIDIA GPU",
                fraction=(gtemp or 0.0) / 100.0,
                accent=temp_color(gtemp, "#4ade80"),
            )
            self._gpu_load_tile.set_value(
                f"{gpu.util:.0f}" if gpu.util is not None else "--",
                "%",
                sub=(
                    t(
                        "显存 {used:.1f} / {total:.1f} GB",
                        used=gpu.mem_used / 1024,
                        total=gpu.mem_total / 1024,
                    )
                    if gpu.mem_total
                    else ""
                ),
                fraction=(gpu.util or 0.0) / 100.0,
                accent="#4ade80",
            )
        else:
            self._gpu_temp_tile.set_value(
                "--", "°C", sub=t("未检测到 NVIDIA 显卡"), fraction=0.0
            )
            self._gpu_load_tile.set_value("--", "%", sub="", fraction=0.0)

        self._net_tile.set_value(
            format_rate(snap.net_down),
            "MB/s",
            sub=f"↑ {format_rate(snap.net_up)}  ·  ↓ {format_rate(snap.net_down)}",
        )

        fans = snap.fans
        if fans:
            name, rpm = max(fans, key=lambda item: item[1])
            fan_value, fan_unit, fan_sub = (
                f"{rpm}",
                "RPM",
                t("{name} 转速", name=name[:14]),
            )
        elif gpu is not None and gpu.fan is not None:
            fan_value, fan_unit, fan_sub = (
                f"{gpu.fan:.0f}",
                "%",
                t("GPU 风扇占空比"),
            )
        else:
            fan_value, fan_unit = "--", ""
            fan_sub = t("未检测到风扇（可加载 nct6775 模块）")
        power = f" · {gpu.power:.0f} W" if gpu and gpu.power is not None else ""
        self._sys_tile.set_value(fan_value, fan_unit, sub=fan_sub + power)

    def _update_trends(self, snap: Snapshot) -> None:
        history = self._collector.history()
        self._trend_cpu.set_values(history.get("cpu_temp", []), max_value=100.0)
        self._trend_gpu.set_values(history.get("gpu_util", []), max_value=100.0)
        net = history.get("net_down", [])
        peak = max(net) if net else 0.0
        self._trend_net.set_values(net, max_value=max(1.0, math.ceil(peak * 1.2)))
        self._uptime_label.set_text(
            t("运行 {time}", time=format_uptime(snap.uptime))
        )
        self._proc_label.set_text(
            t("进程 {count}", count=snap.process_count)
        )
        self._load_label.set_text(
            t(
                "负载 {a:.1f} / {b:.1f} / {c:.1f}",
                a=snap.load1,
                b=snap.load5,
                c=snap.load15,
            )
        )

    # ------------------------------------------------------------ 关闭
    def apply_interval(self, seconds: float) -> None:
        """运行中调整刷新间隔。"""
        self._cfg.dashboard_interval = max(0.25, float(seconds))
        if self._timeout_id:
            GLib.source_remove(self._timeout_id)
            self._timeout_id = 0
        self._timeout_id = GLib.timeout_add(self._interval_ms(), self._tick)

    def stop(self) -> None:
        self._on_wake = None
        if self._monitor is not None:
            self._monitor.disconnect(self._monitor_handler)
            self._monitor = None
        if self._rotation_id:
            GLib.source_remove(self._rotation_id)
            self._rotation_id = 0
        if self._timeout_id:
            GLib.source_remove(self._timeout_id)
            self._timeout_id = 0
