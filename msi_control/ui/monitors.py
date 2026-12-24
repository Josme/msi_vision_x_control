"""GDK 显示器枚举与目标副屏选择。"""

from __future__ import annotations

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk  # noqa: E402

from ..config import Config  # noqa: E402
from ..i18n import t  # noqa: E402


def list_monitors() -> list[Gdk.Monitor]:
    display = Gdk.Display.get_default()
    if display is None:
        return []
    model = display.get_monitors()
    monitors: list[Gdk.Monitor] = []
    for index in range(model.get_n_items()):
        monitor = model.get_item(index)
        if monitor is not None:
            monitors.append(monitor)
    return monitors


def monitor_label(monitor: Gdk.Monitor, index: int) -> str:
    geom = monitor.get_geometry()
    try:
        name = (
            monitor.get_connector()
            or monitor.get_model()
            or t("显示器 {n}", n=index + 1)
        )
    except Exception:
        name = t("显示器 {n}", n=index + 1)
    text = f"{geom.width}×{geom.height} · {name}"
    if geom.height > geom.width:
        text += t(" · 竖屏")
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
        return None
    vision = [m for m in monitors if (m.get_model() or "").strip().casefold() == "msi vision"]
    if len(vision) == 1:
        return vision[0]
    portraits = [
        monitor
        for monitor in monitors
        if monitor.get_geometry().height > monitor.get_geometry().width
    ]
    if len(portraits) == 1:
        return portraits[0]
    return monitors[1] if len(monitors) > 1 else None
