"""灯光后台服务。

把「网络/设备操作」全部收敛到一条工作线程里，界面只读取不可变的状态快照，
因此 UI 永远不会因为 OpenRGB 断开或 USB 卡顿而冻结。
"""

from __future__ import annotations

import queue
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Callable

from ..config import Config
from ..i18n import t
from .client import OpenRGBError
from .effects import DYNAMIC_EFFECTS, EFFECTS, EffectRunner, EffectSpec
from .hybrid import HybridClient
from .msi761 import Msi761Controller
from .protocol import (
    Color,
    Device,
    LED,
    Mode,
    Zone,
    hex_to_rgb,
    led_count_of,
    scale_color,
)


@dataclass
class LightingState:
    connected: bool = False
    simulating: bool = False
    protocol: int = 0
    devices: tuple[Device, ...] = ()
    device_index: int = -1
    status: str = field(default_factory=lambda: t("未连接"))
    error: str = ""
    effect: str = "static"
    effect_running: bool = False
    preview: tuple[Color, ...] = ()
    busy: bool = False

    @property
    def device(self) -> Device | None:
        if 0 <= self.device_index < len(self.devices):
            return self.devices[self.device_index]
        return self.devices[0] if self.devices else None


# ---------------------------------------------------------------- 模拟设备
def _build_leds(prefix: str, count: int) -> list[LED]:
    return [LED(name=f"{prefix} {i + 1}", value=0) for i in range(count)]


def _simulated_devices() -> list[Device]:
    """没有硬件时（或 --simulate）使用的虚拟 MSI 主板 + 内存。"""
    modes = [
        Mode(
            name="Direct",
            value=0,
            speed_min=0,
            speed_max=0,
            brightness_min=0,
            brightness_max=100,
            colors_min=0,
            colors_max=0,
            brightness=100,
        ),
        Mode(
            name="Breathing",
            value=1,
            speed_min=0,
            speed_max=100,
            brightness_min=0,
            brightness_max=100,
            colors_min=1,
            colors_max=1,
            speed=40,
            brightness=80,
            colors=[(255, 59, 107)],
        ),
        Mode(
            name="Rainbow Wave",
            value=2,
            speed_min=0,
            speed_max=100,
            brightness_min=0,
            brightness_max=100,
            colors_min=0,
            colors_max=0,
            speed=60,
            brightness=90,
        ),
        Mode(
            name="Off",
            value=3,
            brightness_min=0,
            brightness_max=0,
        ),
    ]
    zones = [
        Zone(name="JARGB_V2_1", type=1, leds_min=1, leds_max=240, leds_count=8),
        Zone(name="JARGB_V2_2", type=1, leds_min=1, leds_max=240, leds_count=8),
        Zone(name="EZ Debug LED", type=1, leds_min=1, leds_max=8, leds_count=3),
        Zone(name="Onboard LED", type=1, leds_min=1, leds_max=32, leds_count=6),
        Zone(name="PCH LED", type=1, leds_min=1, leds_max=16, leds_count=4),
    ]
    leds: list[LED] = []
    for zone in zones:
        leds.extend(_build_leds(zone.name, zone.leds_count))

    board = Device(
        index=0,
        type=0,
        name="MSI MYSTIC LIGHT",
        vendor="Micro Star International",
        description="MS-921 (MEG Z890 Vision X AI 2nd)",
        version="1.0",
        serial="SIM-0001",
        location="USB 003:005",
        modes=[replace(m) for m in modes],
        active_mode=0,
        zones=zones,
        leds=leds,
    )

    ram_zones = [
        Zone(name="DIMM 1", type=1, leds_min=1, leds_max=32, leds_count=8),
        Zone(name="DIMM 2", type=1, leds_min=1, leds_max=32, leds_count=8),
    ]
    ram = Device(
        index=1,
        type=1,
        name="MSI MPG Velox RGB",
        vendor="Micro Star International",
        description="DDR5 RGB",
        version="1.0",
        serial="SIM-0002",
        location="SMBus 0x67",
        modes=[replace(m) for m in modes],
        active_mode=0,
        zones=ram_zones,
        leds=[led for zone in ram_zones for led in _build_leds(zone.name, zone.leds_count)],
    )
    return [board, ram]


# ---------------------------------------------------------------- 服务
class LightingService:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._client = HybridClient(
            host=cfg.host,
            port=cfg.port,
            zone_leds=tuple(cfg.msi_zone_leds),
            use_direct_msi=cfg.use_direct_msi,
        )
        self._sim_devices: list[Device] = []
        self._state = LightingState()
        self._state_lock = threading.Lock()
        self._queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self._runner = EffectRunner(
            self._push_frame, fps=20, temp_provider=self._temperature
        )
        self._temp_provider: Callable[[], float | None] | None = None
        self._server_proc: subprocess.Popen | None = None

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        if self._worker is not None:
            return
        self._stop.clear()
        self._worker = threading.Thread(
            target=self._run, name="lighting-service", daemon=True
        )
        self._worker.start()
        if self.cfg.auto_connect or self.cfg.simulate:
            self.connect()

    def shutdown(self) -> None:
        self._stop.set()
        self._runner.stop()
        self._client.close()
        self._stop_own_server()
        worker, self._worker = self._worker, None
        if worker is not None and worker.is_alive():
            worker.join(timeout=2.0)

    def set_temp_provider(self, provider: Callable[[], float | None]) -> None:
        self._temp_provider = provider

    def _temperature(self) -> float | None:
        if self._temp_provider is None:
            return None
        try:
            return self._temp_provider()
        except Exception:
            return None

    # ------------------------------------------------------------ 状态
    def state(self) -> LightingState:
        with self._state_lock:
            return replace(self._state)

    def _update(self, **kwargs) -> None:
        with self._state_lock:
            self._state = replace(self._state, **kwargs)

    def submit(self, task: Callable[[], None]) -> None:
        self._queue.put(task)

    def _run(self) -> None:
        last_retry = 0.0
        while not self._stop.is_set():
            try:
                task = self._queue.get(timeout=0.4)
            except queue.Empty:
                state = self.state()
                if (
                    not state.connected
                    and self.cfg.auto_connect
                    and time.monotonic() - last_retry > 6.0
                ):
                    last_retry = time.monotonic()
                    try:
                        self._do_connect()
                    except Exception as exc:  # 解析/协议错误不能终结工作线程
                        self._update(
                            error=f"{type(exc).__name__}: {exc}",
                            status=t("连接失败"),
                            busy=False,
                        )
                continue
            try:
                task()
            except OpenRGBError as exc:
                self._update(error=str(exc), status=t("操作失败"))
            except Exception as exc:  # 兜底，避免工作线程退出
                self._update(
                    error=f"{type(exc).__name__}: {exc}",
                    status=t("操作失败"),
                )

    # ------------------------------------------------------------ 连接
    def connect(self) -> None:
        self.submit(self._do_connect)

    def set_simulate(self, enabled: bool) -> None:
        self.cfg.simulate = bool(enabled)
        self.cfg.save()
        self.submit(self._do_connect)

    def _do_connect(self) -> None:
        self._update(busy=True, status=t("正在连接…"), error="")
        self._runner.stop()

        if self.cfg.simulate:
            self._client.close()
            self._sim_devices = _simulated_devices()
            self._update(
                connected=True,
                simulating=True,
                protocol=3,
                devices=tuple(self._sim_devices),
                device_index=0,
                status=t("模拟设备"),
                error="",
                busy=False,
            )
            self._apply_effect_locked()
            return

        self._client.configure(
            host=self.cfg.host,
            port=int(self.cfg.port),
            zone_leds=tuple(self.cfg.msi_zone_leds),
            use_direct_msi=self.cfg.use_direct_msi,
        )
        spawned = False
        try:
            self._client.connect()
        except Exception as exc:
            last_error: Exception | None = exc
            if (
                self.cfg.auto_start_server
                and not Msi761Controller.available()
                and self._start_own_server()
            ):
                spawned = True
                try:
                    self._client.connect()
                except Exception as retry_exc:
                    last_error = retry_exc
                else:
                    last_error = None
            if last_error is not None:
                self._update(
                    connected=False,
                    simulating=False,
                    devices=(),
                    device_index=-1,
                    status=t("未连接"),
                    error=f"{type(last_error).__name__}: {last_error}",
                    busy=False,
                )
                return

        # 刚拉起的服务会先监听端口、后完成设备探测，需要等一会有设备再枚举
        if spawned and not self._client.devices:
            self._update(status=t("等待 OpenRGB 完成设备探测…"))
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                time.sleep(0.5)
                try:
                    if self._client.refresh():
                        break
                except Exception:
                    break

        devices = self._client.devices
        if not devices:
            hint = getattr(self._client, "msi_error", "") or getattr(
                self._client, "rgb_error", ""
            )
            self._update(
                connected=True,
                simulating=False,
                protocol=self._client.protocol,
                devices=(),
                device_index=-1,
                status=t("已连接，但没有检测到灯控设备"),
                error=hint,
                busy=False,
            )
            return

        status_text = getattr(self._client, "status_text", "") or t(
            "已连接 OpenRGB（协议 v{protocol}）",
            protocol=self._client.protocol,
        )
        self._update(
            connected=True,
            simulating=False,
            protocol=self._client.protocol,
            devices=tuple(devices),
            device_index=self._preferred_device(devices),
            status=status_text,
            busy=False,
        )
        self._apply_effect_locked()

    @staticmethod
    def _preferred_device(devices: list[Device]) -> int:
        """优先选主板灯控，避免默认拿到键盘。"""
        for index, device in enumerate(devices):
            if device.type == 0:  # DEVICE_TYPE_MOTHERBOARD
                return index
        return 0

    # ------------------------------------------------------------ 本地服务
    def set_auto_start_server(self, enabled: bool) -> None:
        self.cfg.auto_start_server = bool(enabled)
        self.cfg.save()

    def _start_own_server(self) -> bool:
        """连不上时在本地拉起 `openrgb --server`，并等端口就绪。"""
        if self.cfg.host not in ("127.0.0.1", "localhost", "::1"):
            return False
        if self._server_proc is not None and self._server_proc.poll() is None:
            return False
        binary = shutil.which("openrgb")
        if not binary:
            return False
        try:
            self._server_proc = subprocess.Popen(
                [binary, "--server", "--noautoconnect"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            self._server_proc = None
            return False
        self._update(status=t("正在启动 OpenRGB 服务…"))
        return self._wait_for_port(8.0)

    def _wait_for_port(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._server_proc is not None and self._server_proc.poll() is not None:
                return False
            try:
                with socket.create_connection(
                    (self.cfg.host, int(self.cfg.port)), timeout=0.4
                ):
                    return True
            except OSError:
                time.sleep(0.2)
        return False

    def _stop_own_server(self) -> None:
        proc, self._server_proc = self._server_proc, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()

    def refresh(self) -> None:
        self.submit(self._do_refresh)

    def _do_refresh(self) -> None:
        if not self._client.connected:
            self.connect()
            return
        devices = self._client.refresh()
        self._update(
            devices=tuple(devices),
            device_index=min(self._state.device_index, len(devices) - 1)
            if devices
            else -1,
            status=t("设备列表已刷新"),
        )

    def select_device(self, index: int) -> None:
        def task() -> None:
            state = self.state()
            if not (0 <= index < len(state.devices)):
                return
            self._update(device_index=index)
            self._apply_effect_locked()

        self.submit(task)

    # ------------------------------------------------------------ 设备访问
    def _device(self) -> Device | None:
        return self.state().device

    def _apply_effect_locked(self) -> None:
        """按当前状态重新下发一次灯效（工作线程内调用）。"""
        state = self.state()
        device = state.device
        if device is None:
            return
        spec = self._spec_from_config()
        kind = spec.kind
        count = led_count_of(device)

        if kind in DYNAMIC_EFFECTS:
            self._ensure_direct(device)
            self._runner.start(spec, count)
            self._update(effect=kind, effect_running=True)
            return

        self._runner.stop()
        self._ensure_direct(device)
        if kind == "off":
            self._write_all(device, [(0, 0, 0)] * count)
        else:
            self._write_all(device, [scale_color(spec.color1, spec.brightness)] * count)
        self._update(effect=kind, effect_running=False)

    def _ensure_direct(self, device: Device) -> None:
        """把设备切到逐灯珠模式（Direct）。"""
        if self.state().simulating:
            device.active_mode = 0
            return
        index = device.direct_mode_index()
        if index is None:
            raise OpenRGBError(
                t(
                    "设备「{name}」没有可用的 Direct 模式，无法逐个灯珠控制",
                    name=device.name,
                )
            )
        if index == device.active_mode:
            return
        mode = device.modes[index]
        brightness = mode.brightness_max if mode.has_brightness else None
        self._client.apply_mode(device, index, brightness=brightness)

    def _write_all(self, device: Device, colors: list[Color]) -> None:
        if not colors:
            return
        if self.state().simulating:
            self._update(preview=tuple(colors[:96]))
            return
        try:
            self._client.update_leds(device, colors)
        except OpenRGBError:
            # 有些设备不接受整机下发，退化为逐区域
            offset = 0
            wrote = 0
            for zone_index, zone in enumerate(device.zones):
                size = zone.leds_count
                if size:
                    chunk = colors[offset : offset + size]
                    if chunk:
                        self._client.update_zone_leds(device, zone_index, chunk)
                        wrote += len(chunk)
                offset += size
            if not wrote:
                raise
        self._update(preview=tuple(colors[:96]))

    def _push_frame(self, colors: list[Color]) -> None:
        """效果引擎帧回调（独立线程）。"""
        device = self._device()
        if device is None:
            raise OpenRGBError(t("没有可用设备"))
        self._write_all(device, colors)

    # ------------------------------------------------------------ 用户操作
    def _spec_from_config(self) -> EffectSpec:
        cfg = self.cfg
        return EffectSpec(
            kind=cfg.effect,
            color1=hex_to_rgb(cfg.color),
            color2=hex_to_rgb(cfg.color2),
            speed=max(0.2, min(3.0, float(cfg.effect_speed))),
            brightness=max(0.0, min(1.0, cfg.brightness / 100.0)),
        )

    def apply_effect(self, kind: str | None = None) -> None:
        def task() -> None:
            if kind is not None:
                self.cfg.effect = kind if kind in EFFECTS else "static"
            self.cfg.save()
            state = self.state()
            if not state.connected:
                self._update(error=t("尚未连接设备"), status=t("未连接"))
                return
            self._apply_effect_locked()
            self._update(
                status=t(
                    "已应用：{effect}",
                    effect=t(EFFECTS.get(self.cfg.effect, self.cfg.effect)),
                )
            )

        self.submit(task)

    def apply_settings(
        self,
        *,
        effect: str | None = None,
        color: str | None = None,
        color2: str | None = None,
        brightness: int | None = None,
        speed: float | None = None,
    ) -> None:
        """一次性应用一组灯效设置（界面「应用」按钮）。"""

        def task() -> None:
            if effect is not None:
                self.cfg.effect = effect if effect in EFFECTS else "static"
            if color is not None:
                self.cfg.color = color
            if color2 is not None:
                self.cfg.color2 = color2
            if brightness is not None:
                self.cfg.brightness = max(0, min(100, int(brightness)))
            if speed is not None:
                self.cfg.effect_speed = max(0.2, min(3.0, float(speed)))
            self.cfg.save()
            state = self.state()
            if not state.connected:
                self._update(error=t("尚未连接设备"), status=t("未连接"))
                return
            self._apply_effect_locked()
            self._update(
                status=t(
                    "已应用：{effect}",
                    effect=t(EFFECTS.get(self.cfg.effect, self.cfg.effect)),
                )
            )

        self.submit(task)

    def switch_lighting_profile(self, slot: int | str) -> None:
        """切换灯光配置文件：保存当前设置到旧槽位，载入新槽位。"""
        slot = str(slot)

        def task() -> None:
            current = str(self.cfg.lighting_profile or "1")
            self.cfg.lighting_profiles[current] = {
                "effect": self.cfg.effect,
                "color": self.cfg.color,
                "color2": self.cfg.color2,
                "brightness": int(self.cfg.brightness),
                "effect_speed": float(self.cfg.effect_speed),
            }
            target = self.cfg.lighting_profiles.get(slot) or {}
            self.cfg.lighting_profile = slot
            self.cfg.effect = str(target.get("effect") or "static")
            self.cfg.color = str(target.get("color") or self.cfg.color)
            self.cfg.color2 = str(target.get("color2") or self.cfg.color2)
            try:
                self.cfg.brightness = max(
                    0, min(100, int(target.get("brightness", self.cfg.brightness)))
                )
            except (TypeError, ValueError):
                pass
            try:
                self.cfg.effect_speed = max(
                    0.2,
                    min(3.0, float(target.get("effect_speed", self.cfg.effect_speed))),
                )
            except (TypeError, ValueError):
                pass
            self.cfg.save()
            if self.state().connected:
                self._apply_effect_locked()
            self._update(status=t("已切换灯光配置 {slot}", slot=slot))

        self.submit(task)

    def set_brightness(self, value: int) -> None:
        self.cfg.brightness = max(0, min(100, int(value)))
        self.cfg.save()
        self._runner.update(self._spec_from_config())
        if self.cfg.effect not in DYNAMIC_EFFECTS:
            self.apply_effect()

    def set_colors(self, color1: str | None = None, color2: str | None = None) -> None:
        if color1:
            self.cfg.color = color1
        if color2:
            self.cfg.color2 = color2
        self.cfg.save()
        self._runner.update(self._spec_from_config())
        if self.cfg.effect not in DYNAMIC_EFFECTS:
            self.apply_effect()

    def set_effect_speed(self, value: float) -> None:
        self.cfg.effect_speed = max(0.2, min(3.0, float(value)))
        self.cfg.save()
        self._runner.update(self._spec_from_config())

    def set_zone_color(self, zone_index: int, color_hex: str) -> None:
        def task() -> None:
            state = self.state()
            device = state.device
            if device is None or not state.connected:
                self._update(error=t("尚未连接设备"), status=t("未连接"))
                return
            self._runner.stop()
            self._update(effect_running=False)
            color = hex_to_rgb(color_hex)
            if state.simulating:
                self._paint_preview_zone(device, zone_index, color)
                return
            self._ensure_direct(device)
            self._client.set_zone_color(device, zone_index, color)
            self._update(
                status=t(
                    "已更新区域：{zone}",
                    zone=t(device.zones[zone_index].name),
                )
            )

        self.submit(task)

    def set_all_color(self, color_hex: str) -> None:
        def task() -> None:
            state = self.state()
            device = state.device
            if device is None or not state.connected:
                self._update(error=t("尚未连接设备"), status=t("未连接"))
                return
            self._runner.stop()
            color = hex_to_rgb(color_hex)
            self.cfg.effect = "static"
            self.cfg.color = color_hex
            self.cfg.save()
            self._ensure_direct(device)
            self._write_all(device, [color] * led_count_of(device))
            self._update(
                effect="static",
                effect_running=False,
                status=t("已应用新颜色"),
            )

        self.submit(task)

    def apply_hardware_mode(
        self, mode_index: int, brightness: int | None = None, speed: int | None = None
    ) -> None:
        """使用设备固件内置模式（呼吸/彩虹等，关闭程序后仍然生效）。"""

        def task() -> None:
            state = self.state()
            device = state.device
            if device is None or not state.connected:
                self._update(error=t("尚未连接设备"), status=t("未连接"))
                return
            self._runner.stop()
            if not (0 <= mode_index < len(device.modes)):
                return
            mode = device.modes[mode_index]
            if state.simulating:
                device.active_mode = mode_index
                self._update(
                    effect_running=False,
                    status=t(
                        "模拟：已切换硬件模式 {mode}", mode=mode.name
                    ),
                )
                return
            self._client.apply_mode(
                device, mode_index, brightness=brightness, speed=speed
            )
            self._update(
                effect_running=False,
                status=t("已切换硬件模式：{mode}", mode=mode.name),
            )

        self.submit(task)

    def save_to_device(self) -> None:
        def task() -> None:
            state = self.state()
            device = state.device
            if device is None or not state.connected or state.simulating:
                self._update(status=t("当前状态无需保存"))
                return
            mode_index = device.active_mode
            if not (0 <= mode_index < len(device.modes)):
                return
            self._client.apply_mode(device, mode_index, save=True)
            self._update(status=t("已写入设备（断电保持）"))

        self.submit(task)

    def _paint_preview_zone(self, device: Device, zone_index: int, color: Color) -> None:
        preview: list[Color] = list(self.state().preview)
        offset = sum(z.leds_count for z in device.zones[:zone_index])
        if not preview or len(preview) != led_count_of(device):
            preview = [(0, 0, 0)] * led_count_of(device)
        size = device.zones[zone_index].leds_count
        for i in range(offset, min(offset + size, len(preview))):
            preview[i] = color
        self._update(
            preview=tuple(preview), status=t("模拟：已更新区域颜色")
        )
