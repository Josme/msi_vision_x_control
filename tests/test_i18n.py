"""Internationalization and language-configuration tests."""

from __future__ import annotations

import json

import pytest

from msi_control import i18n
from msi_control.config import Config, config_path
from msi_control.fan import DEFAULT_FAN_LABELS, TEMP_LABEL_MAP


@pytest.fixture(autouse=True)
def reset_language():
    i18n.set_language("zh")
    yield
    i18n.set_language("zh")


def test_normalize_language_values():
    assert i18n.normalize_language("zh") == "zh"
    assert i18n.normalize_language("zh-CN") == "zh"
    assert i18n.normalize_language("en_US") == "en"
    assert i18n.normalize_language("en-GB") == "en"
    assert i18n.normalize_language("fr") == "zh"
    assert i18n.normalize_language("") == "zh"
    assert i18n.normalize_language(None) == "zh"
    assert i18n.SUPPORTED_LANGUAGES == ("zh", "en")
    assert i18n.LANGUAGE_NAMES["en"] == "English"


def test_translation_switching_and_formatting():
    assert i18n.get_language() == "zh"
    assert i18n.t("设置") == "设置"
    assert i18n.t("配置 {n}", n=2) == "配置 2"

    i18n.set_language("en")
    assert i18n.get_language() == "en"
    assert i18n.t("设置") == "Settings"
    assert i18n.t("性能概览") == "Performance Overview"
    assert i18n.t("配置 {n}", n=2) == "Profile 2"
    assert i18n.t(
        "已接管 {count} 个风扇 · {chip} · 每 {interval:.1f}s 更新",
        count=3,
        chip="NCT6799",
        interval=1.2,
    ) == "3 fans controlled · NCT6799 · updates every 1.2s"
    assert i18n.t("未知文本") == "未知文本"

    i18n.set_language("zh-CN")
    assert i18n.t("设置") == "设置"


def test_localize_backend_names():
    i18n.set_language("en")
    for label in DEFAULT_FAN_LABELS.values():
        assert i18n.localize_name(label) != label
    for label in TEMP_LABEL_MAP.values():
        if label == "T_Sensor":
            continue
        assert i18n.localize_name(label) != label
    assert i18n.localize_name("CPU 核心温度") == "CPU Core Temp"
    assert i18n.localize_name("风扇 9") == "Fan 9"
    assert i18n.localize_name("温度 3") == "Temperature 3"
    assert i18n.localize_name("CPUTIN") == "CPUTIN"

    i18n.set_language("zh")
    assert i18n.localize_name("CPU 风扇 1") == "CPU 风扇 1"


def test_date_and_uptime_formatting():
    assert i18n.format_date(12, 24, 3) == "12 月 24 日 · 周四"
    assert i18n.format_uptime(90061) == "1天 1小时"
    assert i18n.format_uptime(7380) == "2小时 3分"
    assert i18n.format_uptime(300) == "5 分钟"

    i18n.set_language("en")
    assert i18n.format_date(12, 24, 3) == "Dec 24 · Thu"
    assert i18n.format_uptime(90061) == "1d 1h"
    assert i18n.format_uptime(7380) == "2h 3m"
    assert i18n.format_uptime(300) == "5 min"


def _write_config(tmp_path, monkeypatch, payload: dict) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_config_language_roundtrip(tmp_path, monkeypatch):
    _write_config(tmp_path, monkeypatch, {"language": "en"})
    cfg = Config.load()
    assert cfg.language == "en"
    cfg.language = "zh"
    cfg.save()
    assert Config.load().language == "zh"


def test_config_language_defaults_and_invalid_values(tmp_path, monkeypatch):
    _write_config(tmp_path, monkeypatch, {})
    assert Config.load().language == "zh"
    _write_config(tmp_path, monkeypatch, {"language": "unsupported"})
    assert Config.load().language == "zh"
