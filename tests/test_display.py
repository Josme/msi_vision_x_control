from unittest.mock import Mock

import pytest

pytest.importorskip("gi")
from msi_control import display  # noqa: E402


def test_vision_output_and_restore(tmp_path, monkeypatch):
    monkeypatch.setattr(display, "BACKUP", str(tmp_path / "layout.json"))
    panel = display.PanelPower(connector="")
    panel._proxy = Mock()
    monitors, logical = [], []
    for i, name in enumerate(["Main", "MSI Vision"]):
        spec = (f"DP-{i+1}", "MSI", name, "")
        monitors.append((spec, [("mode", 0, 0, 0, 0, [], {"is-current": True})], {}))
        logical.append((1920*i, 0, 1.0, 0, i == 0, [spec], {}))
    panel._proxy.call_sync.return_value.unpack.return_value = (1, monitors, logical, {})
    applied = []
    monkeypatch.setattr(panel, "_apply", applied.append)
    assert panel.is_enabled()
    panel.disable()
    assert [row[5][0][0] for row in applied[0]] == ["DP-1"]
    logical.pop()
    assert not panel.is_enabled()
    panel.enable()
    assert [row[5][0][0] for row in applied[1]] == ["DP-1", "DP-2"]
    monitors.pop()
    with pytest.raises(display.PanelError):
        panel.is_enabled()


def test_missing_mutter_is_not_off():
    panel = display.PanelPower()
    panel._proxy = Mock()
    panel._proxy.call_sync.side_effect = display.GLib.Error("ServiceUnknown")
    with pytest.raises(display.PanelError):
        panel.is_enabled()
