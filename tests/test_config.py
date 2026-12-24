"""配置兼容性测试：旧字段、坏字段与风扇配置。"""

from __future__ import annotations

import json

from msi_control.config import Config, config_path


def _write_config(tmp_path, monkeypatch, payload: dict) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_config_defaults_and_fan_roundtrip(tmp_path, monkeypatch):
    _write_config(
        tmp_path,
        monkeypatch,
        {
            "color": "#112233",
            "brightness": 55,
            "fan_control_enabled": True,
            "fan_curves": {"1": [[30, 20], [70, 80]]},
            "fan_sources": {"1": "cpu"},
            "fan_min_percent": 15,
        },
    )
    cfg = Config.load()
    assert cfg.color == "#112233"
    assert cfg.brightness == 55
    assert cfg.fan_control_enabled is True
    assert cfg.fan_curves["1"] == [[30, 20], [70, 80]]
    assert cfg.fan_sources["1"] == "cpu"
    assert cfg.fan_min_percent == 15

    cfg.fan_curves["2"] = [[40, 40], [80, 100]]
    cfg.save()
    again = Config.load()
    assert again.fan_curves["2"] == [[40, 40], [80, 100]]


def test_config_clamps_and_ignores_bad_values(tmp_path, monkeypatch):
    _write_config(
        tmp_path,
        monkeypatch,
        {
            "brightness": "not-a-number",
            "fan_hysteresis": 0,
            "fan_min_percent": 120,
            "msi_zone_leds": [1, 2],
            "window_width": 10,
            "window_height": 10,
        },
    )
    cfg = Config.load()
    assert cfg.brightness == 70  # 保留默认值
    assert cfg.fan_hysteresis == 1
    assert cfg.fan_min_percent == 100
    assert cfg.msi_zone_leds == [60, 60, 60, 8]
    assert cfg.window_width == 900
    assert cfg.window_height == 600


def test_dashboard_legacy_and_rotation(tmp_path, monkeypatch):
    _write_config(tmp_path, monkeypatch, {
        "dashboard_pages": ["overview", "trends", "trends", {}, "missing"],
        "dashboard_start": "missing",
        "dashboard_rotation": -1,
        "dashboard_interval": 0,
    })
    cfg = Config.load()
    assert cfg.dashboard_pages == ["overview", "trends", "clock"]
    assert cfg.dashboard_start == "overview"
    assert cfg.dashboard_interval == 0.25
    assert cfg.dashboard_rotation == 5
    cfg.dashboard_start = "clock"
    cfg.dashboard_rotation = 0
    cfg.save()
    assert Config.load().dashboard_start == "clock"
    assert Config.load().dashboard_rotation == 0
