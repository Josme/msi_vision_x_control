"""前屏（副屏）显示开关：通过 GNOME Mutter 关闭/恢复显示输出。

关闭输出后内核 connector 进入 ``DPMS=Off``、``enabled=disabled``，面板停止扫描、
画面消失（注意：该面板的背光不受此控制，仍会点亮）。

布局会备份到 ``~/.cache/msi-control/panel_layout.json``，恢复时按备份还原。
"""

from __future__ import annotations

import json
import os

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from .i18n import t  # noqa: E402

BUS = "org.gnome.Mutter.DisplayConfig"
OBJ = "/org/gnome/Mutter/DisplayConfig"

DEFAULT_CONNECTOR = "DP-1"
BACKUP = os.path.expanduser("~/.cache/msi-control/panel_layout.json")


class PanelError(RuntimeError):
    pass


class PanelPower:
    def __init__(self, connector: str = DEFAULT_CONNECTOR):
        self._auto = not connector
        self.connector = connector
        self._proxy = None

    # ------------------------------------------------------------ D-Bus
    @property
    def proxy(self):
        if self._proxy is None:
            try:
                self._proxy = Gio.DBusProxy.new_for_bus_sync(
                    Gio.BusType.SESSION,
                    Gio.DBusProxyFlags.NONE,
                    None,
                    BUS,
                    OBJ,
                    BUS,
                    None,
                )
            except Exception as exc:  # 非 GNOME / 无 DisplayConfig
                raise PanelError(
                    t("无法连接 GNOME DisplayConfig：{error}", error=exc)
                ) from exc
        return self._proxy

    def state(self):
        try:
            serial, monitors, lms, props = self.proxy.call_sync(
                "GetCurrentState", None, Gio.DBusCallFlags.NONE, 5000, None
            ).unpack()
        except GLib.Error as exc:
            raise PanelError(
                t("无法读取 GNOME 显示配置，请检查桌面会话")
            ) from exc
        if self._auto:
            matches = [
                spec[0] for spec, _, info in monitors
                if "msi vision" in f"{spec[2]} {info.get('display-name', '')}".casefold()
                or (spec[1].upper() == "MSI" and spec[2].lower() in ("b921", "0xb921"))
            ]
            if len(matches) != 1:
                raise PanelError(t("无法唯一识别 MSI Vision 前屏"))
            self.connector = matches[0]
        modes: dict[str, str] = {}
        for monitor in monitors:
            connector = monitor[0][0]
            for mode in monitor[1]:
                if mode[6].get("is-current"):
                    modes[connector] = mode[0]
            if connector not in modes:
                for mode in monitor[1]:
                    if mode[6].get("is-preferred"):
                        modes[connector] = mode[0]
                        break
        return serial, monitors, lms, props, modes

    @staticmethod
    def active(lms) -> set[str]:
        return {monitor[0] for lm in lms for monitor in lm[5]}

    def available(self) -> bool:
        try:
            _, monitors, _, _, _ = self.state()
        except Exception:
            return False
        return any(m[0][0] == self.connector for m in monitors)

    def is_enabled(self) -> bool:
        _, monitors, lms, _, _ = self.state()
        if self.connector not in {m[0][0] for m in monitors}:
            raise PanelError(
                t("未检测到输出 {connector}", connector=self.connector)
            )
        return self.connector in self.active(lms)

    def _apply(self, payload) -> None:
        serial = self.state()[0]
        params = GLib.Variant(
            "(uua(iiduba(ssa{sv}))a{sv})", (serial, 1, payload, {})
        )
        try:
            self.proxy.call_sync(
                "ApplyMonitorsConfig", params, Gio.DBusCallFlags.NONE, 8000, None
            )
        except Exception as exc:
            raise PanelError(
                t("应用显示配置失败：{error}", error=exc)
            ) from exc

    # ------------------------------------------------------------ 备份
    @staticmethod
    def load_backup() -> dict | None:
        try:
            with open(BACKUP, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return None

    @staticmethod
    def save_backup(data: dict) -> None:
        os.makedirs(os.path.dirname(BACKUP), exist_ok=True)
        with open(BACKUP, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)

    @staticmethod
    def clear_backup() -> None:
        try:
            os.remove(BACKUP)
        except OSError:
            pass

    # ------------------------------------------------------------ 操作
    def disable(self) -> None:
        _, monitors, lms, _, modes = self.state()
        if self.connector not in {m[0][0] for m in monitors}:
            raise PanelError(
                t("找不到输出 {connector}", connector=self.connector)
            )
        if self.connector not in self.active(lms):
            return

        if self.load_backup() is None:
            self.save_backup(
                {
                    "connector": self.connector,
                    "logical": [
                        {
                            "x": lm[0],
                            "y": lm[1],
                            "scale": lm[2],
                            "transform": lm[3],
                            "primary": lm[4],
                            "monitors": [monitor[0] for monitor in lm[5]],
                        }
                        for lm in lms
                    ],
                    "modes": modes,
                }
            )

        payload = []
        for (x, y, scale, transform, primary, monitors_lm, _props) in lms:
            kept = [
                (monitor[0], modes.get(monitor[0], ""), {})
                for monitor in monitors_lm
                if monitor[0] != self.connector
            ]
            if kept:
                payload.append((x, y, scale, transform, primary, kept))
        if not payload:
            raise PanelError(t("拒绝执行：会关闭所有显示器"))
        self._apply(payload)

    def enable(self) -> None:
        backup = self.load_backup()
        if backup is None:
            return
        _, monitors, lms, _, _ = self.state()
        if backup.get("connector") != self.connector:
            raise PanelError(t("备份与目标显示器不匹配"))
        present = {monitor[0][0] for monitor in monitors}
        if self.connector not in present:
            raise PanelError(
                t("未检测到输出 {connector}", connector=self.connector)
            )
        modes = backup.get("modes", {})

        payload = []
        for entry in backup.get("logical", []):
            kept = [
                (connector, modes.get(connector, ""), {})
                for connector in entry.get("monitors", [])
                if connector in present
            ]
            if kept:
                payload.append(
                    (
                        entry["x"],
                        entry["y"],
                        entry["scale"],
                        entry["transform"],
                        entry["primary"],
                        kept,
                    )
                )
        if not payload:
            raise PanelError(t("备份已失效（显示器不在了）"))
        self._apply(payload)
        self.clear_backup()

    def status_text(self) -> str:
        if not self.available():
            return t("未检测到 {connector}", connector=self.connector)
        return t("前屏显示：已开启") if self.is_enabled() else t("前屏显示：已关闭")

    def describe(self) -> str:
        try:
            _, monitors, lms, _props, modes = self.state()
        except Exception as exc:
            return t("无法读取显示状态：{error}", error=exc)
        active = self.active(lms)
        lines = []
        for monitor in monitors:
            connector = monitor[0][0]
            vendor, product = monitor[0][1], monitor[0][2]
            name = monitor[2].get("display-name", "")
            state = "on" if connector in active else "off"
            suffix = f" ({name})" if name else ""
            lines.append(
                f"  {connector:8s} {vendor} {product}{suffix}  [{state}] "
                f"mode={modes.get(connector, '-')}"
            )
        return "\n".join(lines) or t("（未检测到显示器）")
