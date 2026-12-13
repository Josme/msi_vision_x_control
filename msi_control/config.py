"""配置读写：保存在 ~/.config/msi-control/config.json。"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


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

    # --- 副屏 ---
    dashboard_monitor: str = ""     # 空 = 自动挑选（优先竖屏）
    backlight_bus: int = -1          # 副屏背光的 DDC 总线；-1 = 自动探测
    dashboard_interval: float = 1.0  # 仪表盘刷新秒数
    dashboard_pages: list[str] = field(default_factory=lambda: ["overview", "trends"])
    auto_start_dashboard: bool = False
    accent: str = "#39D0FF"

    # --- 窗口 ---
    window_width: int = 1020
    window_height: int = 900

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
            if key in known and value is not None:
                setattr(cfg, key, value)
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
