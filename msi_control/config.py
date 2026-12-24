"""配置读写：保存在 ~/.config/msi-control/config.json。"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .i18n import normalize_language

DASHBOARD_PAGES = {"overview": "性能概览", "trends": "实时趋势", "clock": "时钟"}


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / "msi-control"


def config_path() -> Path:
    return config_dir() / "config.json"


@dataclass
class Config:
    # --- 灯光 ---
    host: str = "127.0.0.1"
    port: int = 6742
    auto_connect: bool = True
    auto_start_server: bool = True   # 连不上 6742 时尝试拉起 openrgb --server
    use_direct_msi: bool = True      # 直接通过 hidraw 控制 1462:921b（不经 OpenRGB）
    msi_zone_leds: list[int] = field(default_factory=lambda: [60, 60, 60, 8])
    simulate: bool = False          # 无硬件时用内置虚拟设备
    color: str = "#FF3B6B"          # 主色
    color2: str = "#00E5FF"         # 副色
    brightness: int = 70            # 0-100
    speed: int = 60                 # 0-100
    effect: str = "static"          # static/breathing/rainbow/wave/temp/off
    effect_speed: float = 1.0       # 0.2 - 3.0
    lighting_profile: str = "1"     # 灯光配置文件 1/2/3
    lighting_profiles: dict[str, dict] = field(default_factory=dict)

    # --- 副屏 ---
    dashboard_monitor: str = ""     # 空 = 自动挑选（优先竖屏）
    backlight_bus: int = -1          # 副屏背光的 DDC 总线；-1 = 自动探测
    dashboard_interval: float = 1.0  # 仪表盘刷新秒数
    dashboard_pages: list[str] = field(default_factory=lambda: list(DASHBOARD_PAGES))
    dashboard_start: str = "overview"
    dashboard_rotation: int = 0  # 秒，0 表示手动切换
    auto_start_dashboard: bool = False
    accent: str = "#39D0FF"
    panel_brightness: int = 75       # 最近一次非零亮度
    panel_restore_raw: int = 0       # 休眠前的 EC 原值，0 表示尚无记录

    # --- 风扇 ---
    # 默认不接管风扇：首次启动只读，用户点「MSI Center 模式」后才写 pwm。
    fan_control_enabled: bool = False
    fan_restore_on_exit: bool = True
    fan_preset: str = "balanced"
    fan_profile: str = "1"
    fan_profiles: dict[str, dict] = field(default_factory=dict)
    fan_curves: dict[str, list[list[float]]] = field(default_factory=dict)
    fan_curve_enabled: dict[str, bool] = field(default_factory=dict)
    fan_sources: dict[str, str] = field(default_factory=dict)
    fan_min_percent: int = 18
    fan_hysteresis: int = 2

    # --- 界面 ---
    language: str = "zh"  # zh / en，界面语言
    window_width: int = 1280
    window_height: int = 840

    # ------------------------------------------------------------------
    @classmethod
    def load(cls) -> "Config":
        path = config_path()
        cfg = cls()
        if not path.exists():
            return cfg
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cfg
        known = {f.name for f in fields(cls)}
        for key, value in (raw or {}).items():
            if key not in known or value is None:
                continue
            default = getattr(cfg, key)
            try:
                if isinstance(default, bool):
                    setattr(cfg, key, bool(value))
                elif isinstance(default, int):
                    setattr(cfg, key, int(value))
                elif isinstance(default, float):
                    setattr(cfg, key, float(value))
                elif isinstance(default, str):
                    setattr(cfg, key, str(value))
                elif isinstance(default, list) and isinstance(value, list):
                    setattr(cfg, key, value)
                elif isinstance(default, dict) and isinstance(value, dict):
                    setattr(cfg, key, value)
            except (TypeError, ValueError):
                # 单个字段损坏不应让整份配置失效
                continue
        # 兼容旧配置缺字段/类型不对
        order = [p for p in cfg.dashboard_pages if isinstance(p, str) and p in DASHBOARD_PAGES]
        cfg.dashboard_pages = list(dict.fromkeys([*order, *DASHBOARD_PAGES]))
        if cfg.dashboard_start not in DASHBOARD_PAGES:
            cfg.dashboard_start = cfg.dashboard_pages[0]
        cfg.dashboard_interval = min(10.0, max(0.25, cfg.dashboard_interval))
        if cfg.dashboard_rotation:
            cfg.dashboard_rotation = min(600, max(5, cfg.dashboard_rotation))
        leds = cfg.msi_zone_leds
        if not isinstance(leds, list) or len(leds) != 4:
            cfg.msi_zone_leds = [60, 60, 60, 8]
        else:
            try:
                cfg.msi_zone_leds = [max(0, int(item)) for item in leds]
            except (TypeError, ValueError):
                cfg.msi_zone_leds = [60, 60, 60, 8]
        cfg.brightness = max(0, min(100, int(cfg.brightness)))
        cfg.speed = max(0, min(100, int(cfg.speed)))
        cfg.fan_min_percent = max(0, min(100, int(cfg.fan_min_percent)))
        cfg.fan_hysteresis = max(1, min(20, int(cfg.fan_hysteresis)))
        cfg.panel_brightness = max(0, min(100, int(cfg.panel_brightness)))
        if not 0 <= cfg.panel_restore_raw <= 255:
            cfg.panel_restore_raw = 0
        cfg.language = normalize_language(cfg.language)
        cfg.window_width = max(900, min(4000, int(cfg.window_width)))
        cfg.window_height = max(600, min(3000, int(cfg.window_height)))
        return cfg

    def save(self) -> None:
        path = config_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(asdict(self), indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            tmp.replace(path)
        except OSError:
            # 配置写失败不应影响主流程
            pass
