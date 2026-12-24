"""界面样式：尽量贴合 Windows 版 MSI Center 2.0 的暗色主题。

配色来自 MSI Center 实际界面取样：

* 主背景 ``#21242c``，卡片 ``#252935``，描边 ``#363b45``
* 品牌红 ``#eb2c43``，激活页签渐变 ``#d42f57 -> #3940dd``
* 标题栏纯黑，正文 ``#f2f4f8``，次要文字 ``#8b93a3``
"""

from __future__ import annotations

import logging

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

log = logging.getLogger(__name__)

APP_CSS = """
window, .msi-root {
    background-color: #21242c;
    color: #f2f4f8;
    font-family: "Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei UI",
                 "Segoe UI", sans-serif;
}

headerbar.msi-titlebar {
    background-color: #000000;
    background-image: none;
    color: #d7dbe4;
    min-height: 40px;
    padding: 0 6px;
    border: none;
    box-shadow: none;
}
headerbar.msi-titlebar label {
    color: #d7dbe4;
    font-size: 12px;
    font-weight: 500;
}
headerbar.msi-titlebar button {
    background: transparent;
    border: none;
    box-shadow: none;
    color: #d7dbe4;
    min-width: 34px;
    min-height: 28px;
    padding: 2px 10px;
}
headerbar.msi-titlebar button:hover {
    background-color: #2a2a2a;
}

.nav-bar {
    background-color: #21242c;
    border-bottom: 1px solid #2a2e38;
}
.nav-tab {
    background: transparent;
    background-image: none;
    border: none;
    border-radius: 0;
    box-shadow: none;
    color: #8b93a3;
    min-height: 60px;
    padding: 0 38px;
    font-size: 15px;
    font-weight: 500;
}
.nav-tab:hover {
    background-color: #262a34;
    color: #dfe4ee;
}
.nav-tab-active {
    color: #f3f6fb;
    font-weight: 600;
}
.nav-underline {
    min-height: 2px;
    border-radius: 1px;
    background-image: linear-gradient(90deg, #d42f57, #3940dd);
}
.top-icon {
    background: transparent;
    background-image: none;
    border: none;
    border-radius: 4px;
    box-shadow: none;
    color: #8b93a3;
    padding: 7px;
    min-width: 32px;
    min-height: 32px;
}
.top-icon:hover {
    background-color: #2a2e38;
    color: #eef2f9;
}

.page {
    padding: 30px 44px 38px 44px;
}
.page-title {
    font-size: 27px;
    font-weight: 700;
    color: #f3f5fa;
}
.page-subtitle {
    font-size: 12px;
    color: #8b93a3;
}
.section-title {
    font-size: 15px;
    font-weight: 700;
    color: #eef2f9;
}
.section-hint {
    font-size: 12px;
    color: #8b93a3;
}

.panel {
    background-color: #252935;
    border: 1px solid #2d3240;
    border-radius: 4px;
    padding: 18px;
}
.panel-inset {
    background-color: #242832;
    border: 1px solid #363b45;
    border-radius: 4px;
    padding: 14px;
}
.panel-flat {
    background-color: #1d2028;
    border-radius: 4px;
    padding: 14px;
}
.card-title {
    font-size: 14px;
    font-weight: 700;
    color: #eef2f9;
}
.muted {
    color: #8b93a3;
    font-size: 12px;
}
.tiny {
    color: #7d8798;
    font-size: 10px;
}
.value {
    font-size: 18px;
    font-weight: 700;
    color: #f2f5fa;
}
.value-huge {
    font-size: 32px;
    font-weight: 700;
    color: #f5f8fd;
}
.value-small {
    font-size: 13px;
    font-weight: 600;
    color: #e9edf5;
}
.mono {
    font-family: "JetBrains Mono", "Ubuntu Mono", monospace;
}
.chip {
    background-color: #2d3240;
    border-radius: 3px;
    padding: 2px 8px;
    font-size: 11px;
    color: #b9c1d0;
}
.chip-accent {
    background-color: #3a2330;
    border-radius: 3px;
    padding: 2px 8px;
    font-size: 11px;
    color: #ff9bad;
}
.ok { color: #4ade80; }
.warn { color: #fbbf24; }
.err { color: #fb7185; }
.status-dot { font-size: 18px; }

.accent-button {
    background-image: none;
    background-color: #eb2c43;
    color: #ffffff;
    border: none;
    border-radius: 3px;
    padding: 8px 22px;
    font-weight: 600;
}
.accent-button:hover { background-color: #ff4058; }
.ghost-button {
    background-image: none;
    background-color: #2d3240;
    color: #e4e9f2;
    border: 1px solid #363b45;
    border-radius: 3px;
    padding: 8px 20px;
    font-weight: 500;
}
.ghost-button:hover { background-color: #353b4a; }
.danger-button {
    background-image: none;
    background-color: #33202a;
    color: #ff8fa3;
    border: none;
    border-radius: 3px;
    padding: 8px 18px;
}
.icon-button {
    background-image: none;
    background-color: #2d3240;
    color: #cbd2df;
    border: 1px solid #363b45;
    border-radius: 17px;
    min-width: 34px;
    min-height: 34px;
    padding: 4px;
}
.icon-button:hover { background-color: #3a4050; }

.gradient-frame {
    background-image: linear-gradient(90deg, #d42f57, #3940dd);
    border-radius: 4px;
    padding: 1px;
}
.gradient-frame > box {
    background-color: #252935;
    border-radius: 3px;
    padding: 20px;
}
.gradient-frame > button {
    background-image: none;
    background-color: #252935;
    border: none;
    border-radius: 3px;
    color: #f3f6fb;
    padding: 8px 26px;
    font-weight: 600;
}
.gradient-frame > button:hover {
    background-color: #2d3240;
}

.effect-frame {
    background-color: #363b45;
    border-radius: 4px;
    padding: 1px;
}
.effect-frame.selected {
    background-image: linear-gradient(135deg, #d42f57, #3940dd);
}
.effect-frame > button {
    background-image: none;
    background-color: #242832;
    border: none;
    border-radius: 3px;
    padding: 14px 8px;
    min-width: 116px;
    min-height: 116px;
}
.effect-frame > button:hover {
    background-color: #2a2f3b;
}
.effect-label {
    color: #9aa3b4;
    font-size: 12px;
    font-weight: 600;
}
.effect-frame.selected .effect-label {
    color: #ffffff;
}

.fan-frame {
    background-color: #2d3240;
    border-radius: 4px;
    padding: 1px;
}
.fan-frame.selected {
    background-image: linear-gradient(135deg, #d42f57, #3940dd);
}
.fan-frame > button {
    background-image: none;
    background-color: #242832;
    border: none;
    border-radius: 3px;
    padding: 14px 16px;
    min-height: 66px;
}
.fan-frame > button:hover {
    background-color: #2a2f3b;
}
.fan-name { color: #cbd3e0; font-size: 13px; }
.fan-rpm { color: #f5f8fd; font-size: 22px; font-weight: 700; }
.fan-unit { color: #7d8798; font-size: 11px; }

zone-row {
    background-color: #1d2028;
    border-radius: 4px;
    padding: 8px 12px;
}

.feature-card {
    background-image: none;
    background-color: #252935;
    border: 1px solid #2d3240;
    border-radius: 4px;
    padding: 20px;
    min-height: 248px;
    min-width: 250px;
}
.feature-card:hover {
    background-color: #292e3b;
    border-color: #3a4050;
}
.feature-title {
    color: #eb2c43;
    font-size: 16px;
    font-weight: 700;
}
.feature-version {
    color: #6f7888;
    font-size: 10px;
}
.feature-icon {
    color: #eb2c43;
}
.nav-icon {
    color: inherit;
}
.feature-desc {
    color: #c3cad7;
    font-size: 12px;
}
.feature-open {
    background-color: #2d3240;
    border-radius: 3px;
    padding: 6px 20px;
    color: #eef2f9;
    font-size: 12px;
}

.kpi-title { color: #c6cdda; font-size: 13px; }
.kpi-value { color: #f3f6fb; font-size: 34px; font-weight: 700; }
.kpi-unit { color: #9aa3b4; font-size: 15px; }
.kpi-sub { color: #7d8798; font-size: 10px; }

.info-row {
    background-color: #242832;
    border-radius: 3px;
    padding: 9px 14px;
}
.info-name { color: #c6cdda; font-size: 12px; }
.info-value { color: #eff3f9; font-size: 12px; font-weight: 600; }

.progress-track {
    background-color: #2d3240;
    border-radius: 3px;
    min-height: 6px;
}
.progress-fill {
    background-color: #4f7cff;
    border-radius: 3px;
    min-height: 6px;
}

.profile-tab {
    background: transparent;
    background-image: none;
    border: none;
    border-radius: 0;
    box-shadow: none;
    color: #7d8798;
    min-height: 52px;
    padding: 0 22px;
    font-size: 13px;
}
.profile-tab:hover {
    background-color: #262a34;
    color: #cfd6e2;
}
.profile-tab-active {
    background-color: #252935;
    color: #f2f5fa;
}
.profile-bar {
    min-height: 2px;
    background-image: linear-gradient(90deg, #d42f57, #3940dd);
}
.profile-bar-idle {
    min-height: 2px;
    background-color: transparent;
}

.mode-button {
    background-image: none;
    background-color: #242832;
    border: 1px solid #363b45;
    border-radius: 3px;
    color: #aeb7c6;
    padding: 10px 28px;
    font-size: 12px;
}
.mode-button:hover { background-color: #2c3140; }
.mode-button-active {
    background-image: linear-gradient(90deg, rgba(212,47,87,0.28), rgba(57,64,221,0.28));
    border-color: #8a3a78;
    color: #ffffff;
}

.curve-canvas {
    background-color: #1d2028;
    border-radius: 3px;
}
.axis-label {
    color: #6f7888;
    font-size: 10px;
}
.preset-button {
    background-image: none;
    background-color: #242832;
    border: 1px solid #363b45;
    border-radius: 3px;
    color: #aeb7c6;
    padding: 6px 16px;
    font-size: 12px;
}
.preset-button:hover { background-color: #2c3140; }
.preset-button-active {
    border-color: #8a3a78;
    color: #ffffff;
    background-image: linear-gradient(90deg, rgba(212,47,87,0.24), rgba(57,64,221,0.24));
}

.warn-banner {
    background-color: #2f2733;
    border: 1px solid #5a3446;
    border-radius: 4px;
    color: #ffb3c1;
    padding: 10px 14px;
    font-size: 12px;
}
.ok-banner {
    background-color: #1d2b26;
    border: 1px solid #2d5a47;
    border-radius: 4px;
    color: #9be7c4;
    padding: 10px 14px;
    font-size: 12px;
}
.toast {
    background-color: #101218;
    border: 1px solid #3a4050;
    border-radius: 4px;
    color: #eef2f9;
    padding: 8px 18px;
    font-size: 12px;
}

separator {
    background-color: #2d3240;
    min-height: 1px;
}

spinbutton, spinbutton text, spinbutton button {
    background: #202430;
    color: #e8eefb;
    border-color: #394050;
    box-shadow: none;
}
spinbutton:disabled, spinbutton:disabled text, spinbutton:disabled button {
    color: #8793aa;
}
switch {
    background-color: #3a4050;
    border-radius: 14px;
    min-width: 44px;
    min-height: 24px;
}
switch:checked {
    background-color: #eb2c43;
}
switch > slider {
    background-color: #ffffff;
    border-radius: 10px;
    min-width: 18px;
    min-height: 18px;
}

scale trough {
    min-height: 4px;
    border-radius: 2px;
    background-color: #3a4050;
}
scale highlight {
    background-image: linear-gradient(90deg, #d42f57, #3940dd);
    border-radius: 2px;
}
scale slider {
    margin: -6px;
    background-color: #f2f5fa;
    border: none;
    min-width: 16px;
    min-height: 16px;
    border-radius: 8px;
}

dropdown > button {
    background-image: none;
    background-color: #242832;
    border: 1px solid #363b45;
    border-radius: 3px;
    color: #e4e9f2;
    padding: 6px 12px;
}
dropdown > button:hover { background-color: #2c3140; }

entry {
    background-image: none;
    background-color: #242832;
    border: 1px solid #363b45;
    border-radius: 3px;
    color: #eef2f9;
    padding: 6px 10px;
}

expander > title {
    color: #cbd3e0;
    font-size: 13px;
    font-weight: 600;
}

tooltip {
    background-color: #101218;
    color: #e9edf5;
    border: 1px solid #363b45;
    border-radius: 3px;
}

/* 副屏预览（设置页中的手机比例缩略图） */
.preview-screen {
    background-image: linear-gradient(160deg, #0a0f18 0%, #05070c 55%, #0b0a14 100%);
    border: 1px solid #363b45;
    border-radius: 16px;
    padding: 14px;
}
.preview-time { font-size: 28px; font-weight: 800; color: #f2f6ff; }
.preview-date { font-size: 10px; color: #8ea0bb; }
.preview-label { font-size: 9px; color: #7d90ab; }
.preview-value { font-size: 13px; font-weight: 700; color: #e8eefb; }
.preview-tile {
    background-color: rgba(255, 255, 255, 0.045);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 8px;
    padding: 8px;
}
.ring-preview .ring-value { font-size: 24px; }
.ring-preview .ring-unit { font-size: 11px; }
.ring-preview .ring-caption { font-size: 10px; }
"""

DASHBOARD_CSS = """
window.dashboard {
    background-color: #05070c;
}
.dashboard-root {
    background-image: linear-gradient(160deg, #0a0f18 0%, #05070c 55%, #0b0a14 100%);
}
.dash-clock {
    font-size: 156px;
    font-weight: 800;
    color: #f2f6ff;
    font-feature-settings: "tnum";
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
