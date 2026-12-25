"""风扇曲线与 hwmon 后端测试（使用临时目录模拟 sysfs）。"""

from __future__ import annotations

import time
import stat
from pathlib import Path

import pytest

from msi_control.config import Config
from msi_control.fan import (
    FanCurve,
    FanError,
    FanService,
    HwmonBackend,
    PRESETS,
    default_temp,
    preset_curve,
    temp_by_key,
)


def _write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def make_hwmon(
    root: Path,
    name: str = "nct6799",
    *,
    pwm: bool = True,
    pwm_enable: bool = True,
    rpm: int = 670,
    enabled: int = 5,
) -> Path:
    device = root / "hwmon0"
    _write(device / "name", name)
    _write(device / "fan1_input", str(rpm))
    _write(device / "fan2_input", "3157")
    _write(device / "temp1_input", "34000")
    _write(device / "temp1_label", "CPUTIN")
    _write(device / "temp2_input", "41000")
    _write(device / "temp2_label", "SYSTIN")
    if pwm:
        _write(device / "pwm1", "128")
        _write(device / "pwm2", "255")
        if pwm_enable:
            _write(device / "pwm1_enable", str(enabled))
            _write(device / "pwm2_enable", str(enabled))
        else:
            # 模拟 Ubuntu 24.04 nct6683 对 MSI 板的只读 pwm 节点
            for name in ("pwm1", "pwm2"):
                (device / name).chmod(stat.S_IREAD)
    return device


def test_curve_interpolation_and_presets():
    curve = FanCurve(((30.0, 20), (50.0, 40), (70.0, 80)))
    assert curve.duty(20) == 20
    assert curve.duty(30) == 20
    assert curve.duty(40) == 30
    assert curve.duty(50) == 40
    assert curve.duty(60) == 60
    assert curve.duty(80) == 80

    assert PRESETS["full"].duty(25) == 100
    assert preset_curve("silent").duty(90) == 100
    assert preset_curve("balanced", pump=True).duty(80) == 100


def test_curve_normalize_rejects_garbage():
    curve = FanCurve.normalize(
        [[80, 120], [30, -5], ["bad", 10], [50, 55], [50, 60]]
    )
    assert curve.points == ((30.0, 0), (50.0, 60), (80.0, 100))
    fallback = FanCurve(((0.0, 40), (100.0, 80)))
    assert FanCurve.normalize([], fallback) == fallback


def test_backend_detects_and_reads(tmp_path):
    make_hwmon(tmp_path, "nct6799d")
    other = tmp_path / "hwmon1"
    _write(other / "name", "coretemp")
    _write(other / "temp1_input", "50000")

    backend = HwmonBackend(tmp_path)
    snapshot = backend.detect()
    assert snapshot.chip == "nct6799d"
    assert snapshot.path.endswith("hwmon0")
    assert len(snapshot.fans) == 2
    assert snapshot.fans[0].label == "CPU 风扇 1"
    assert snapshot.fans[0].rpm == 670
    assert snapshot.fans[0].percent == 50
    assert snapshot.fans[0].enable == 5
    assert snapshot.fans[0].writable is True
    assert snapshot.temps[0].label == "CPU 脚座温度"
    assert snapshot.temps[0].value == 34.0
    assert snapshot.available is True
    assert snapshot.controllable


def test_backend_manual_and_restore(tmp_path):
    device = make_hwmon(tmp_path, enabled=5)
    backend = HwmonBackend(tmp_path)
    backend.detect()

    backend.set_percent(1, 75)
    assert (device / "pwm1_enable").read_text().strip() == "1"
    assert 190 <= int((device / "pwm1").read_text().strip()) <= 192

    backend.set_percent(1, 30)
    assert 76 <= int((device / "pwm1").read_text().strip()) <= 77

    backend.set_auto(1)
    assert (device / "pwm1_enable").read_text().strip() == "5"

    # 第二个风扇也要恢复
    backend.set_percent(2, 40)
    backend.restore_all()
    assert (device / "pwm2_enable").read_text().strip() == "5"
    assert backend.touched == ()


def test_backend_without_pwm_is_read_only(tmp_path):
    make_hwmon(tmp_path, pwm=False)
    snapshot = HwmonBackend(tmp_path).detect()
    assert snapshot.fans
    assert all(not fan.writable for fan in snapshot.fans)
    assert snapshot.controllable == ()
    assert "pwm" in snapshot.control_reason


def test_msi_nct6687_driver_read_only_explained(tmp_path):
    make_hwmon(tmp_path, "nct6687", pwm=True, pwm_enable=False)
    snapshot = HwmonBackend(tmp_path).detect()
    assert snapshot.available
    assert snapshot.controllable == ()
    assert "只读" in snapshot.control_reason
    assert "NCT6687D" in snapshot.control_reason
    assert "Ubuntu 24.04" in snapshot.control_reason


def test_ms_b921_distinguishes_fan_extension_and_rejected_curves(tmp_path):
    device = make_hwmon(tmp_path, "nct6687", pwm_enable=False)
    params = device / "device/driver/module/parameters"
    _write(params / "vision_customer_id", "670")
    backend = HwmonBackend(tmp_path)
    assert "风扇版" in backend.detect().control_reason
    _write(params / "vision_fan_mask", "0")
    assert "曲线检查" in backend.snapshot().control_reason
    assert not backend.snapshot().controllable


def test_ms_b921_probe_reports_rejected_channels(tmp_path, capsys):
    from tools.fan_probe import show

    device = make_hwmon(tmp_path, "nct6687", pwm_enable=False)
    params = device / "device/driver/module/parameters"
    _write(params / "vision_customer_id", "670")
    _write(params / "vision_fan_mask", "0")
    backend = HwmonBackend(tmp_path)
    show(backend)
    assert "不提供逐通道诊断" in capsys.readouterr().out
    report = (
        "candidates=0xe001 enabled=0x0000 engine=0x60\n"
        "fan14 probe=format mode=0x20 points=30:300,40:500\n"
    )
    _write(device / "msi_vision_fan_diag", report)
    show(backend)
    output = capsys.readouterr().out
    assert "vision_fan_mask=0x0000" in output
    assert report in output
    assert not backend.touched
    assert (device / "pwm1").read_text() == "128"


@pytest.fixture
def vision_pump(tmp_path):
    device = make_hwmon(tmp_path, "nct6687", enabled=2)
    params = device / "device/driver/module/parameters"
    _write(params / "vision_customer_id", "670")
    _write(params / "vision_fan_mask", str(0xe003))
    _write(params / "vision_pump", "Y")
    return device, HwmonBackend(tmp_path)


def test_ms_b921_pump_probe_read_only(vision_pump, capsys):
    from tools.fan_probe import show

    device, backend = vision_pump
    show(backend)
    output = capsys.readouterr().out
    assert "vision_pump=Y" in output and "可切换满速/自动" in output
    assert "vision_fan_mask=0xe003" in output
    assert not backend.pump_owned
    assert (device / "pwm2_enable").read_text() == "2"


@pytest.mark.parametrize("outcome", ["ok", "interrupt", "lost-rpm", "low-duty"])
def test_ms_b921_pump_check(vision_pump, monkeypatch, outcome):
    from tools import fan_probe

    device, backend = vision_pump

    def sample(seconds):
        assert seconds == 3 and backend.pump_owned
        assert (device / "pwm2_enable").read_text().strip() == "1"
        assert (device / "pwm2").read_text() == "255"
        if outcome == "interrupt":
            raise KeyboardInterrupt
        if outcome == "lost-rpm":
            _write(device / "fan2_input", "0")
        if outcome == "low-duty":
            _write(device / "pwm2", "254")

    monkeypatch.setattr(fan_probe.time, "sleep", sample)
    if outcome == "ok":
        fan_probe.check_pump(backend)
    else:
        with pytest.raises(KeyboardInterrupt if outcome == "interrupt" else FanError):
            fan_probe.check_pump(backend)
    assert not backend.pump_owned
    assert (device / "pwm2_enable").read_text().strip() == "2"
    assert (device / "pwm1_enable").read_text() == "2"


@pytest.mark.parametrize("node,value", [
    ("fan2_input", "0"), ("fan2_input", "2499"), ("fan2_input", "4001"),
    ("pwm2", "254"), ("pwm2_enable", "1"),
    ("device/driver/module/parameters/vision_fan_mask", str(0xe001)),
    ("device/driver/module/parameters/vision_pump", "N"),
])
def test_ms_b921_pump_guards(vision_pump, node, value):
    device, backend = vision_pump
    _write(device / node, value)
    before = (device / "pwm2_enable").read_text()
    with pytest.raises(FanError):
        backend.set_pump_full(True)
    with pytest.raises(FanError):
        backend.set_percent(2, 55)
    assert not backend.pump_owned
    assert (device / "pwm2_enable").read_text() == before


def test_ms_b921_pump_independent_of_curves(vision_pump, monkeypatch):
    device, backend = vision_pump
    cfg = Config(fan_control_enabled=True, fan_restore_on_exit=False)
    cfg.fan_curves["2"] = [[30, 0], [50, 10]]
    service = FanService(cfg, backend=backend)
    monkeypatch.setattr(service, "submit", lambda task: task())
    monkeypatch.setattr(cfg, "save", lambda: None)
    service._do_tick()
    assert not service.state().fan_map[2].writable
    assert service.state().fan_map[2].pump_mode_writable
    assert (device / "pwm2_enable").read_text() == "2"
    service.set_pump_full(True)
    service.apply_preset("silent")
    assert (device / "pwm2_enable").read_text().strip() == "1"
    assert (device / "pwm2").read_text() == "255"
    _write(device / "fan2_input", "0")
    service._do_tick()
    assert not backend.pump_owned and service.state().error
    assert (device / "pwm2_enable").read_text().strip() == "2"
    _write(device / "fan2_input", "3183")
    service.set_pump_full(True)
    assert backend.pump_owned
    service.shutdown()
    assert (device / "pwm2_enable").read_text().strip() == "2"


def test_ms_b921_pump_restore_failure_keeps_backend(vision_pump, monkeypatch):
    device, backend = vision_pump
    service = FanService(Config(), backend=backend)
    monkeypatch.setattr(service, "submit", lambda task: task())
    monkeypatch.setattr(service.cfg, "save", lambda: None)
    service.set_pump_full(True)
    assert backend.pump_owned
    (device / "pwm2_enable").unlink()
    service.set_simulate(True)
    assert service.state().error and not service.cfg.simulate
    assert backend.pump_owned
    _write(device / "pwm2_enable", "1")
    service._do_tick()
    assert not backend.pump_owned
    assert (device / "pwm2_enable").read_text().strip() == "2"


@pytest.mark.parametrize("channel", [14, 15, 16])
@pytest.mark.parametrize("outcome", ["ok", "interrupt", "noise", "wrong-duty"])
def test_ms_b921_case_fan_check(tmp_path, monkeypatch, channel, outcome):
    from tools import fan_probe

    device = make_hwmon(tmp_path, "nct6687", enabled=2)
    params = device / "device/driver/module/parameters"
    _write(params / "vision_customer_id", "670")
    _write(params / "vision_fan_mask", str(0xe001))
    report = f"fan{channel} probe=ok mode=0xc0 now=ok\n"
    _write(device / "msi_vision_fan_diag", report)
    for number in (14, 15, 16):
        _write(device / f"fan{number}_input", "589")
        _write(device / f"pwm{number}", "51")
        _write(device / f"pwm{number}_enable", "2")
    backend = HwmonBackend(tmp_path)

    def sample(_seconds):
        assert backend.touched == (channel,)
        assert (device / f"pwm{channel}_enable").read_text().strip() == "1"
        assert (device / f"pwm{channel}").read_text().strip() == "89"
        if outcome == "interrupt":
            raise KeyboardInterrupt
        if outcome == "wrong-duty":
            _write(device / f"pwm{channel}", "51")
        rpm = "615" if outcome == "noise" else "830"
        _write(device / f"fan{channel}_input", rpm)

    monkeypatch.setattr(fan_probe.time, "sleep", sample)
    if outcome == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            fan_probe.check_case_fan(backend, channel)
    elif outcome != "ok":
        with pytest.raises(FanError, match="明显提速|占空比未达到"):
            fan_probe.check_case_fan(backend, channel)
    else:
        fan_probe.check_case_fan(backend, channel)
    for number in (14, 15, 16):
        assert (device / f"pwm{number}_enable").read_text().strip() == "2"
        if number != channel:
            assert (device / f"pwm{number}").read_text() == "51"
    assert not backend.touched
    assert (device / "pwm1").read_text() == "128"
    assert (device / "pwm2").read_text() == "255"


def test_ms_b921_case_fan_check_rejects_unsafe_targets(tmp_path):
    from tools.fan_probe import check_case_fan

    device = make_hwmon(tmp_path, "nct6687", enabled=2)
    params = device / "device/driver/module/parameters"
    _write(params / "vision_customer_id", "670")
    _write(params / "vision_fan_mask", "0")
    _write(device / "fan14_input", "589")
    _write(device / "pwm14", "51")
    _write(device / "pwm14_enable", "2")
    backend = HwmonBackend(tmp_path)
    for channel in (1, 2, 14):
        with pytest.raises(FanError):
            check_case_fan(backend, channel)
    _write(params / "vision_fan_mask", str(0xe001))
    with pytest.raises(FanError, match="无法确认风扇实时状态"):
        check_case_fan(backend, 14)
    for report in (
        "fan15 probe=ok now=ok",
        "fan14 probe=ok now=engine\nfan15 probe=ok now=ok",
        "fan14 probe=invalid now=ok",
    ):
        _write(device / "msi_vision_fan_diag", report)
        with pytest.raises(FanError, match="启动和实时检查"):
            check_case_fan(backend, 14)
    assert (device / "pwm14_enable").read_text() == "2"
    _write(device / "msi_vision_fan_diag", "fan14 probe=ok mode=0xc0 now=ok\n")
    _write(device / "pwm14_enable", "1")
    with pytest.raises(FanError):
        check_case_fan(backend, 14)
    assert (device / "pwm14_enable").read_text() == "1"
    assert (device / "pwm14").read_text() == "51"
    assert not backend.touched


@pytest.fixture
def make_fan_page(tmp_path, monkeypatch):
    from unittest.mock import Mock

    gi = pytest.importorskip("gi")
    if "4.0" not in gi.Repository.get_default().enumerate_versions("Gtk"):
        pytest.skip("需要 GTK4")
    from msi_control.ui.fan_page import FanPage

    Gdk = pytest.importorskip("gi.repository.Gdk")
    if Gdk.Display.get_default() is None:
        pytest.skip("需要桌面会话")

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))

    def create(service):
        service._do_tick()
        host = Mock(cfg=service.cfg, fans=service)
        host.collector.latest.return_value = None
        page = FanPage(host)
        page.refresh()
        return page

    return create


def test_curve_switch_during_refresh(make_fan_page, monkeypatch):
    cfg = Config(simulate=True, fan_curve_enabled={"1": False, "3": False})
    service = FanService(cfg)
    tasks = []
    monkeypatch.setattr(service, "submit", tasks.append)
    page = make_fan_page(service)
    toggle = page._curve_switch
    assert toggle.is_sensitive() and not toggle.get_active()
    toggle.set_active(True)
    page.refresh()
    assert toggle.get_active()
    page._select_fan(3)
    assert not toggle.get_active()
    page._select_fan(1)
    assert toggle.get_active() and len(tasks) == 1
    tasks.pop(0)()
    page.refresh()
    assert toggle.get_active() and Config.load().fan_curve_enabled["1"]
    toggle.set_active(False)
    page.refresh()
    assert not toggle.get_active() and len(tasks) == 1
    tasks.pop(0)()
    page.refresh()
    assert not toggle.get_active() and not tasks
    assert not Config.load().fan_curve_enabled["1"]

    toggle.set_active(True)
    toggle.set_active(False)
    page.refresh()
    assert not toggle.get_active() and len(tasks) == 2
    for _ in range(2):
        tasks.pop(0)()
        page.refresh()
        assert not toggle.get_active()
    assert not tasks and not Config.load().fan_curve_enabled["1"]


def test_curve_apply_keeps_pump_mode(make_fan_page, vision_pump, monkeypatch):
    device, backend = vision_pump
    _write(device / "fan3_input", "0")
    backend.set_pump_full(True)
    service = FanService(Config(), backend=backend)
    monkeypatch.setattr(service, "submit", lambda task: task())
    page = make_fan_page(service)
    for channel in (2, 3):
        page._select_fan(channel)
        assert not page._curve_switch.get_visible()
        assert not page._apply_button.is_sensitive()
        page._apply()
        assert not service.cfg.fan_curves
    page._select_fan(1)
    assert page._curve_switch.get_visible()
    assert page._curve_switch.is_sensitive()
    assert page._apply_button.is_sensitive()
    page._apply()
    assert set(service.cfg.fan_curves) == {"1"}
    assert backend.pump_owned
    assert (device / "pwm2_enable").read_text().strip() == "1"


def test_ms_b921_counts_only_controlled_fans(tmp_path):
    device = make_hwmon(tmp_path, "nct6687", enabled=2)
    (device / "pwm2_enable").unlink()
    for channel in (14, 15, 16):
        _write(device / f"fan{channel}_input", "627")
        _write(device / f"pwm{channel}", "53")
        _write(device / f"pwm{channel}_enable", "2")
    cfg = Config(
        fan_control_enabled=True,
        fan_curve_enabled={"1": False, "15": False, "16": False},
    )
    backend = HwmonBackend(tmp_path)
    service = FanService(cfg, backend=backend)
    service._do_tick()
    assert len(service.state().controllable) == 4
    assert backend.touched == (14,)
    assert "已接管 1 个风扇" in service.state().status
    cfg.fan_curve_enabled["14"] = False
    service._do_tick()
    assert not backend.touched
    assert (device / "pwm14_enable").read_text().strip() == "2"
    assert "已接管 0 个风扇" in service.state().status


def test_nct6687_requires_mode_for_each_pwm(tmp_path):
    device = make_hwmon(tmp_path, "nct6687", enabled=2)
    (device / "pwm1_enable").unlink()
    backend = HwmonBackend(tmp_path)
    snapshot = backend.detect()
    assert not snapshot.fans[0].writable
    assert snapshot.fans[1].writable
    with pytest.raises(FanError):
        backend.set_percent(1, 70)
    assert (device / "pwm1").read_text() == "128"


def test_nct6687_restores_firmware_from_manual(tmp_path):
    device = make_hwmon(tmp_path, "nct6687", enabled=1)
    backend = HwmonBackend(tmp_path)
    backend.set_percent(1, 70)
    backend.restore_all()
    assert (device / "pwm1_enable").read_text().strip() == "2"


def test_partial_fan_write_failure_restores_all(tmp_path, monkeypatch):
    device = make_hwmon(tmp_path, "nct6687", enabled=2)
    backend = HwmonBackend(tmp_path)
    service = FanService(Config(fan_control_enabled=True), backend=backend)
    original_write = backend._write

    def reject_second(path, value):
        if path.name == "pwm2":
            raise FanError("fan 2 rejected")
        original_write(path, value)

    monkeypatch.setattr(backend, "_write", reject_second)
    service._do_tick()
    assert service.state().error == "fan 2 rejected"
    assert not service.state().enabled
    assert not backend.touched
    for channel in (1, 2):
        assert (device / f"pwm{channel}_enable").read_text().strip() == "2"


def test_failed_restore_can_be_retried(tmp_path):
    device = make_hwmon(tmp_path, "nct6687", enabled=2)
    backend = HwmonBackend(tmp_path)
    service = FanService(Config(fan_control_enabled=True), backend=backend)
    service._do_tick()
    assert backend.touched == (1, 2)
    (device / "pwm1_enable").unlink()
    service._do_tick()
    assert service.state().error and not service.state().enabled
    assert backend.touched == (1,)
    assert (device / "pwm2_enable").read_text().strip() == "2"
    _write(device / "pwm1_enable", "1")
    service._do_tick()
    assert not backend.touched
    assert not service.state().enabled
    assert (device / "pwm1_enable").read_text().strip() == "2"


def test_backend_missing_chip(tmp_path):
    snapshot = HwmonBackend(tmp_path).detect()
    assert snapshot.error
    assert snapshot.available is False


def test_temp_selection(tmp_path):
    device = make_hwmon(tmp_path)
    _write(device / "temp3_input", "47000")
    _write(device / "temp3_label", "PECI Agent 0")
    snapshot = HwmonBackend(tmp_path).detect()

    chosen = default_temp(snapshot)
    assert chosen is not None
    assert chosen.label == "CPU 核心温度"
    assert temp_by_key(snapshot, "temp2").label == "系统温度"
    assert temp_by_key(snapshot, 3).value == 47.0
    assert temp_by_key(snapshot, "cpu") is None


def test_service_applies_curve_and_restores(tmp_path):
    device = make_hwmon(tmp_path, enabled=5)
    cfg = Config()
    cfg.save = lambda: None  # type: ignore[method-assign]
    cfg.fan_curves["1"] = [[30, 20], [50, 50], [80, 100]]
    cfg.fan_hysteresis = 1

    service = FanService(
        cfg,
        backend=HwmonBackend(tmp_path),
        temp_provider=lambda: 60.0,
        interval=0.5,
    )
    service.start()
    try:
        service.set_enabled(True)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if service.state().enabled and (device / "pwm1_enable").read_text().strip() == "1":
                break
            time.sleep(0.1)
        state = service.state()
        assert state.available
        assert state.enabled
        # 60℃ 在 50/80 间插值 => 66~67%
        pwm = int((device / "pwm1").read_text().strip())
        assert 168 <= pwm <= 172
        assert state.duty_map[1] >= 60

        service.restore_auto()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if (device / "pwm1_enable").read_text().strip() == "5":
                break
            time.sleep(0.1)
        assert (device / "pwm1_enable").read_text().strip() == "5"
    finally:
        service.shutdown()


def test_service_without_permission_is_read_only(tmp_path):
    make_hwmon(tmp_path)
    cfg = Config()
    cfg.save = lambda: None  # type: ignore[method-assign]
    service = FanService(cfg, backend=HwmonBackend(tmp_path), interval=0.5)
    service.start()
    try:
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not service.state().available:
            time.sleep(0.1)
        assert service.state().available
        assert service.state().enabled is False
    finally:
        service.shutdown()


def test_simulated_backend_for_ui_preview():
    cfg = Config()
    cfg.simulate = True
    cfg.save = lambda: None  # type: ignore[method-assign]
    service = FanService(cfg, interval=0.5)
    service.start()
    try:
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not service.state().available:
            time.sleep(0.1)
        state = service.state()
        assert state.available
        assert state.chip.startswith("Simulated")
        assert len(state.fans) == 5
        assert state.writable
        assert state.fans[0].rpm and state.fans[0].rpm > 0
    finally:
        service.shutdown()
