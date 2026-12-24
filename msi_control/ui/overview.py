"""性能概览：仿 MSI Center 的左右分栏监控页。"""

from __future__ import annotations

import shutil
from types import SimpleNamespace
from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from ..i18n import localize_name, t  # noqa: E402
from .widgets import (  # noqa: E402
    Bar,
    InfoRow,
    Kpi,
    Panel,
    RingGauge,
    label,
    page_header,
    page_root,
    scroll,
    spacer,
    vbox,
)

if TYPE_CHECKING:  # pragma: no cover
    from .window import ControlWindow


def temp_color(temp: float | None) -> str:
    if temp is None:
        return "#5b6b80"
    if temp >= 85:
        return "#ff4d5e"
    if temp >= 70:
        return "#ffb020"
    if temp >= 55:
        return "#ffd166"
    return "#4cc9ff"


def _fmt_clock(value: float | None, unit: str = "MHz") -> str:
    if value is None:
        return "--"
    if value >= 1000:
        return f"{value / 1000:.2f} GHz"
    return f"{value:.0f} {unit}"


class OverviewPage(Gtk.Box):
    def __init__(self, host: "ControlWindow"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.host = host
        root = page_root()

        root.append(
            page_header(
                t("性能概览"),
                t("实时监控 CPU / GPU / 内存 / 存储与风扇"),
            )
        )

        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=28)
        content.set_vexpand(True)

        left = vbox(spacing=18)
        left.set_size_request(470, -1)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        self._cpu_ring = RingGauge(
            caption=t("CPU 温度"), size="lg", min_height=270
        )
        self._cpu_ring.set_size_request(300, 300)
        self._cpu_ring.set_halign(Gtk.Align.CENTER)
        top.append(self._cpu_ring)

        freq_panel = Panel()
        freq_panel.set_valign(Gtk.Align.CENTER)
        freq_panel.set_hexpand(True)
        freq_panel.append(label(t("CPU 频率"), "muted"))
        self._freq_value = label("--", "value-huge")
        freq_panel.append(self._freq_value)
        self._freq_bar = Bar(color="#4cc9ff", min_height=5)
        freq_panel.append(self._freq_bar)
        self._freq_hint = label("", "muted")
        freq_panel.append(self._freq_hint)
        top.append(freq_panel)
        left.append(top)

        rings = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        rings.set_homogeneous(True)
        self._cpu_load_ring = RingGauge(
            caption=t("CPU 负载"), size="md", min_height=170
        )
        self._gpu_load_ring = RingGauge(
            caption=t("GPU 负载"), size="md", min_height=170
        )
        rings.append(self._cpu_load_ring)
        rings.append(self._gpu_load_ring)
        left.append(rings)

        right = vbox(spacing=18)
        right.set_hexpand(True)
        kpis = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        kpis.set_homogeneous(True)
        self._kpi_gpu = Kpi(t("GPU 使用"), "%")
        self._kpi_core = Kpi(t("CPU 核心温度"), "°C")
        self._kpi_socket = Kpi(t("CPU 脚座温度"), "°C")
        for widget in (self._kpi_gpu, self._kpi_core, self._kpi_socket):
            kpis.append(widget)
        right.append(kpis)

        info_panel = Panel(t("硬件信息"))
        self._info_rows: dict[str, InfoRow] = {}
        for key, name in (
            ("gpu_name", t("GPU 名称")),
            ("gpu_mem", t("显存使用")),
            ("gpu_power", t("GPU 功耗")),
            ("gpu_clock", t("GPU 核心 / 显存频率")),
            ("ram", t("内存使用")),
            ("disk", t("系统盘")),
        ):
            row = InfoRow(name)
            self._info_rows[key] = row
            info_panel.append(row)
        right.append(info_panel)

        fan_panel = Panel(t("风扇转速"))
        self._fan_box = vbox(spacing=4)
        fan_panel.append(self._fan_box)
        self._fan_empty = label(
            t("未检测到风扇（可加载 nct6775 / nct6683 模块）"), "muted"
        )
        self._fan_box.append(self._fan_empty)
        right.append(fan_panel)

        content.append(left)
        content.append(right)
        root.append(content)
        self.append(scroll(root))
        self._fan_signature: tuple = ()

    # ------------------------------------------------------------ 刷新
    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        snapshot = self.host.collector.latest()
        fan_state = self.host.fans.state()

        socket_temp = None
        for sensor in fan_state.temps:
            if "脚座" in sensor.label:
                socket_temp = sensor.value
                break

        if snapshot is None:
            self._cpu_ring.set_value("--", 0.0, color="#5b6b80")
            self._cpu_load_ring.set_value("--", 0.0)
            self._gpu_load_ring.set_value("--", 0.0)
            self._freq_value.set_text("--")
            return

        temp = snapshot.cpu_temp
        self._cpu_ring.set_value(
            f"{temp:.0f}" if temp is not None else "--",
            (temp or 0.0) / 100.0,
            color=temp_color(temp),
            caption=t("CPU 温度"),
        )
        self._cpu_load_ring.set_value(
            f"{snapshot.cpu_util:.0f}",
            snapshot.cpu_util / 100.0,
            unit="%",
            caption=t("CPU 负载"),
        )

        gpu = snapshot.gpu
        gpu_util = gpu.util if gpu else None
        self._gpu_load_ring.set_value(
            f"{gpu_util:.0f}" if gpu_util is not None else "--",
            (gpu_util or 0.0) / 100.0,
            unit="%",
            caption=t("GPU 负载"),
        )

        if snapshot.cpu_freq:
            self._freq_value.set_text(f"{snapshot.cpu_freq / 1000:.2f} GHz")
            self._freq_bar.set_fraction(
                max(0.0, min(1.0, snapshot.cpu_freq / 6000.0))
            )
            self._freq_hint.set_text(
                t(
                    "负载 {load:.1f} · {count} 个进程",
                    load=snapshot.load1,
                    count=snapshot.process_count,
                )
            )
        else:
            self._freq_value.set_text("--")
            self._freq_hint.set_text(t("无法读取 CPU 频率"))

        self._kpi_gpu.set(
            f"{gpu_util:.0f}" if gpu_util is not None else "--",
            "%",
            sub=gpu.name[:22] if gpu and gpu.name else t("未检测到 NVIDIA GPU"),
        )
        self._kpi_core.set(
            f"{temp:.0f}" if temp is not None else "--",
            "°C",
            sub="coretemp / package",
        )
        self._kpi_socket.set(
            f"{socket_temp:.0f}" if socket_temp is not None else "--",
            "°C",
            sub="CPUTIN · nct6775",
        )

        if gpu is not None:
            self._info_rows["gpu_name"].set_value(gpu.name or "--")
            self._info_rows["gpu_mem"].set_value(
                f"{gpu.mem_used / 1024:.1f} / {gpu.mem_total / 1024:.1f} GB"
                if gpu.mem_total
                else "--"
            )
            self._info_rows["gpu_power"].set_value(
                f"{gpu.power:.0f} W" if gpu.power is not None else "--"
            )
            self._info_rows["gpu_clock"].set_value(
                f"{_fmt_clock(gpu.clock)} / {_fmt_clock(gpu.mem_clock)}"
            )
        else:
            for key in ("gpu_name", "gpu_mem", "gpu_power", "gpu_clock"):
                self._info_rows[key].set_value("--")

        self._info_rows["ram"].set_value(
            f"{snapshot.ram_used:.1f} / {snapshot.ram_total:.1f} GB"
            f" · {snapshot.ram_percent:.0f}%"
        )
        try:
            disk = shutil.disk_usage("/")
            self._info_rows["disk"].set_value(
                f"{disk.used / 1024**3:.0f} / {disk.total / 1024**3:.0f} GB"
                f" · {disk.used / disk.total * 100:.0f}%"
            )
        except OSError:
            self._info_rows["disk"].set_value("--")

        self._refresh_fans(snapshot, fan_state)

    def _refresh_fans(self, snapshot, fan_state) -> None:
        fans = fan_state.fans or tuple(
            SimpleNamespace(label=name, rpm=rpm) for name, rpm in snapshot.fans
        )
        signature = tuple((getattr(f, "label", ""), getattr(f, "rpm", 0)) for f in fans)
        if signature == self._fan_signature:
            return
        self._fan_signature = signature
        while (child := self._fan_box.get_first_child()) is not None:
            self._fan_box.remove(child)
        if not fans:
            self._fan_box.append(
                label(
                    t("未检测到风扇（可加载 nct6775 / nct6683 模块）"), "muted"
                )
            )
            return
        for fan in fans[:7]:
            name = localize_name(getattr(fan, "label", t("风扇")))
            rpm = getattr(fan, "rpm", None)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.add_css_class("info-row")
            row.append(label(name, "info-name"))
            row.append(spacer())
            row.append(label(f"{rpm}" if rpm else "--", "info-value"))
            row.append(label("RPM", "tiny"))
            self._fan_box.append(row)
