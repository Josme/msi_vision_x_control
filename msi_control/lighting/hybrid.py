"""组合后端：MSI 761 直连 + OpenRGB 设备。

OpenRGB 目前不认识 1462:921b，所以机箱灯光走自研直连；同时保留 OpenRGB
以继续控制键盘/内存等它能识别的设备。上层（service / UI）看到的仍是一份
``Device`` 列表，通过对象身份把读写路由到对应后端。
"""

from __future__ import annotations

from ..i18n import get_language, t
from .client import OpenRGBClient, OpenRGBError
from .msi761 import Msi761Controller
from .protocol import Color, Device


class HybridClient:
    """对 service 暴露与 OpenRGBClient 相同的最小接口。"""

    protocol = 0

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 6742,
        zone_leds: tuple[int, int, int, int] = (60, 60, 60, 8),
        use_direct_msi: bool = True,
    ) -> None:
        self.rgb = OpenRGBClient(host=host, port=port)
        self.msi = Msi761Controller(zone_leds)
        self.use_direct_msi = bool(use_direct_msi)
        self.devices: list[Device] = []
        self.msi_error = ""
        self.rgb_error = ""
        self._owner: dict[int, str] = {}

    # ------------------------------------------------------------ 配置
    def configure(
        self,
        *,
        host: str,
        port: int,
        zone_leds: tuple[int, int, int, int],
        use_direct_msi: bool,
    ) -> None:
        self.rgb.host = host
        self.rgb.port = int(port)
        self.use_direct_msi = bool(use_direct_msi)
        if list(zone_leds) != self.msi.zone_leds:
            self.msi = Msi761Controller(zone_leds)

    # ------------------------------------------------------------ 生命周期
    @property
    def connected(self) -> bool:
        return bool(self.devices)

    @property
    def status_text(self) -> str:
        parts: list[str] = []
        if self.msi.devices:
            parts.append(t("MSI 直连（Nuvoton）"))
        if self.rgb.connected:
            parts.append(f"OpenRGB ×{len(self.rgb.devices)}")
        return (
            t("已连接 {parts}", parts=" + ".join(parts))
            if parts
            else t("未连接")
        )

    def connect(self) -> "HybridClient":
        self.close()
        errors: list[str] = []

        # 1) OpenRGB（可选，失败不影响机箱灯光）
        try:
            self.rgb.connect()
            self.rgb_error = ""
        except Exception as exc:
            self.rgb_error = str(exc)
            errors.append(self.rgb_error)

        # 2) MSI 直连
        if self.use_direct_msi and Msi761Controller.available():
            try:
                self.msi.connect()
                self.msi_error = ""
            except Exception as exc:
                self.msi_error = str(exc)
                errors.append(self.msi_error)

        self._rebuild()
        if not self.devices:
            if errors:
                sep = "; " if get_language() == "en" else "；"
                raise OpenRGBError(
                    t("未发现可控灯控设备：{errors}", errors=sep.join(errors))
                )
            raise OpenRGBError(t("未发现可控灯控设备"))
        self.protocol = self.rgb.protocol if self.rgb.connected else 0
        return self

    def close(self) -> None:
        self.rgb.close()
        self.msi.close()
        self.devices = []
        self._owner = {}

    def refresh(self) -> list[Device]:
        rgb_devices: list[Device] = []
        if self.rgb.connected:
            try:
                rgb_devices = self.rgb.refresh()
            except Exception as exc:
                self.rgb_error = str(exc)
        msi_devices = self.msi.refresh()
        self._rebuild(msi_devices + rgb_devices)
        return self.devices

    def _rebuild(self, devices: list[Device] | None = None) -> None:
        msi_devices = self.msi.devices
        rgb_devices = self.rgb.devices if self.rgb.connected else []
        if devices is None:
            devices = list(msi_devices) + list(rgb_devices)
        self.devices = devices
        self._owner = {id(device): "msi" for device in msi_devices}
        self._owner.update({id(device): "rgb" for device in rgb_devices})

    # ------------------------------------------------------------ 路由
    def _route(self, device: Device):
        owner = self._owner.get(id(device))
        if owner == "msi":
            return self.msi
        if owner == "rgb":
            return self.rgb
        # 兜底：按设备名/类型猜一次，避免 refresh 后对象变化导致误路由
        if any(device is item for item in self.msi.devices):
            return self.msi
        if self.rgb.connected:
            return self.rgb
        raise OpenRGBError(t("设备不属于任何已连接后端"))

    def set_custom_mode(self, device: Device) -> None:
        self._route(device).set_custom_mode(device)

    def apply_mode(
        self,
        device: Device,
        mode_index: int,
        *,
        brightness: int | None = None,
        speed: int | None = None,
        colors=None,
        save: bool = False,
    ):
        return self._route(device).apply_mode(
            device,
            mode_index,
            brightness=brightness,
            speed=speed,
            colors=colors,
            save=save,
        )

    def update_leds(self, device: Device, colors: list[Color]) -> None:
        self._route(device).update_leds(device, colors)

    def update_zone_leds(
        self, device: Device, zone_index: int, colors: list[Color]
    ) -> None:
        self._route(device).update_zone_leds(device, zone_index, colors)

    def update_single_led(self, device: Device, led_index: int, color: Color) -> None:
        self._route(device).update_single_led(device, led_index, color)

    def set_zone_color(self, device: Device, zone_index: int, color: Color) -> None:
        self._route(device).set_zone_color(device, zone_index, color)
