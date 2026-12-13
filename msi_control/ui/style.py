"""界面样式与 CSS 加载。"""

from __future__ import annotations

import logging

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

log = logging.getLogger(__name__)

APP_CSS = """
.msi-root {
    background-color: #11141a;
    color: #e7ecf5;
}
headerbar {
    background-color: #161a22;
    border-bottom: 1px solid #232936;
    box-shadow: none;
}
.card {
    background-color: #1a1f29;
    border-radius: 16px;
    border: 1px solid #232a37;
    padding: 18px;
}
.card-title {
    font-size: 15px;
    font-weight: 700;
    color: #dbe3f0;
}
.muted {
    color: #8b95a9;
    font-size: 12px;
}
.mono {
    font-family: "JetBrains Mono", "Ubuntu Mono", monospace;
}
.value {
    font-size: 18px;
    font-weight: 700;
}
.value-huge {
    font-size: 30px;
    font-weight: 800;
}
.chip {
    background-color: #232a37;
    border-radius: 9px;
    padding: 3px 10px;
    font-size: 12px;
    color: #b9c4d6;
}
.accent-button {
    background-image: none;
    background-color: #2f6df6;
    color: white;
    border-radius: 10px;
    padding: 7px 18px;
    font-weight: 600;
}
.accent-button:hover {
    background-color: #3d7dff;
}
.danger-button {
    background-image: none;
    background-color: #33202a;
    color: #ff8fa3;
    border-radius: 10px;
    padding: 7px 16px;
}
.ok {
    color: #4ade80;
}
.warn {
    color: #fbbf24;
}
.err {
    color: #fb7185;
}
zone-row {
    background-color: #151a22;
    border-radius: 12px;
    padding: 8px 12px;
}
separator {
    background-color: #232a37;
    min-height: 1px;
}
scale trough {
    min-height: 6px;
    border-radius: 3px;
    background-color: #262d3b;
}
scale highlight {
    background-color: #2f6df6;
    border-radius: 3px;
}
scale slider {
    background-color: #e7ecf5;
    border: none;
    min-width: 18px;
    min-height: 18px;
    border-radius: 9px;
}
"""

DASHBOARD_CSS = """
window.dashboard {
    background-color: #05070c;
}
.dashboard-root {
    background-image: linear-gradient(160deg, #0a0f18 0%, #05070c 55%, #0b0a14 100%);
}
.dash-time {
    font-size: 92px;
    font-weight: 800;
    color: #f2f6ff;
}
.dash-date {
    font-size: 26px;
    color: #8ea0bb;
}
.dash-host {
    font-size: 20px;
    color: #5f728c;
}
.dash-caption {
    font-size: 22px;
    color: #7d90ab;
    font-weight: 600;
}
.dash-value {
    font-size: 34px;
    font-weight: 700;
    color: #e8eefb;
}
.dash-unit {
    font-size: 18px;
    color: #7d90ab;
}
.dash-section {
    font-size: 18px;
    color: #66798f;
    font-weight: 700;
}
.dash-tile {
    background-color: rgba(255, 255, 255, 0.035);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 22px;
    padding: 16px 20px;
}
.dash-dot {
    font-size: 26px;
    color: #3c4a5e;
}
.dash-dot-active {
    font-size: 26px;
    color: #4cc9ff;
}
.ring-value {
    font-weight: 800;
    color: #f4f8ff;
}
.ring-unit {
    color: #7d90ab;
    font-weight: 600;
}
.ring-caption {
    color: #7286a0;
    font-weight: 700;
}
.ring-lg .ring-value { font-size: 132px; }
.ring-lg .ring-unit { font-size: 38px; }
.ring-lg .ring-caption { font-size: 26px; }
.ring-md .ring-value { font-size: 64px; }
.ring-md .ring-unit { font-size: 22px; }
.ring-md .ring-caption { font-size: 19px; }
.ring-sm .ring-value { font-size: 40px; }
.ring-sm .ring-unit { font-size: 16px; }
.ring-sm .ring-caption { font-size: 15px; }
"""


def load_css(css: str) -> Gtk.CssProvider | None:
    provider = Gtk.CssProvider()
    try:
        provider.load_from_data(css.encode("utf-8"))
    except Exception as exc:  # CSS 语法错误不应导致程序退出
        log.warning("CSS 解析失败：%s", exc)
        return None
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
    return provider
