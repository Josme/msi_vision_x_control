"""MS-B921 前屏背光。仅访问 nct6683 扩展提供的专用 hwmon 属性。"""

from __future__ import annotations

import argparse
import os
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from .config import Config
from .i18n import set_language, t

HWMON_ROOT = Path("/sys/class/hwmon")
PANEL_DEVICE = Path("/sys/bus/platform/devices/nct6683.2592")
CUSTOMER_ID = Path("/sys/module/nct6683/parameters/vision_customer_id")
ATTRIBUTE = "msi_vision_brightness"


def to_raw(level: int) -> int:
    """与 CC_Engine 一致，正数恰好半格时向上取整。"""
    if not 0 <= level <= 100:
        raise ValueError(t("亮度必须在 0 到 100 之间"))
    return (level * 255 + 50) // 100


def to_percent(raw: int) -> int:
    if not 0 <= raw <= 255:
        raise ValueError(t("EC 回读超出 0 到 255 范围"))
    return (raw * 100 + 127) // 255


@dataclass(frozen=True)
class PanelState:
    available: bool = False
    node: str = ""
    raw: int | None = None
    status: str = field(default_factory=lambda: t("正在检测前屏背光…"))

    @property
    def brightness(self) -> int:
        return to_percent(self.raw) if self.raw is not None else 0


class PanelBacklight:
    def __init__(self, cfg: Config, *, simulate: bool = False):
        self.cfg = cfg
        self._state = PanelState()
        self._restore = 0
        self._virtual = to_raw(cfg.panel_brightness) if simulate else None

    @property
    def state(self) -> PanelState:
        return self._state

    def set_simulate(self, enabled: bool) -> None:
        self._restore = 0
        self._virtual = to_raw(self.cfg.panel_brightness) if enabled else None
        self.refresh()

    def refresh(self) -> PanelState:
        try:
            self._state = self._read()
        except (OSError, ValueError) as exc:
            self._state = PanelState(
                status=t("读取前屏背光失败，{error}", error=exc)
            )
        return self._state

    def _read(self) -> PanelState:
        if self._virtual is not None:
            return PanelState(
                True, "simulate", self._virtual, t("模拟前屏 · 不写硬件")
            )
        nodes = [
            p for p in HWMON_ROOT.glob(f"hwmon*/{ATTRIBUTE}")
            if (p.parent / "name").read_text().strip() == "nct6687"
        ]
        if not nodes:
            if CUSTOMER_ID.exists():
                customer = int(CUSTOMER_ID.read_text().strip())
                if customer >= 0:
                    return PanelState(
                        status=t(
                            "MS-B921 背光节点未注册，EC 客户 ID 0x{customer:04X}，请检查驱动日志",
                            customer=customer,
                        )
                    )
                return PanelState(
                    status=t("前屏扩展已加载，未匹配到 MS-B921 的 NCT6687 控制器")
                )
            if PANEL_DEVICE.exists() and not (PANEL_DEVICE / "driver").exists():
                return PanelState(
                    status=t(
                        "nct6683 未绑定前屏控制器，请安装 MS-B921 背光扩展并重启"
                    )
                )
            return PanelState(
                status=t("未找到 MS-B921 背光节点，请安装 nct6683 前屏扩展")
            )
        if len(nodes) != 1:
            return PanelState(status=t("检测到多个前屏节点，已停止写入"))
        node = nodes[0]
        raw = int(node.read_text().strip())
        to_percent(raw)
        writable = os.access(node, os.W_OK)
        status = t("NCT6687D · EC 0x0D06 · 回读 {raw}/255", raw=raw)
        if not writable:
            status += t(" · 只读，请检查 msi-panel 组权限")
        return PanelState(writable, str(node), raw, status)

    def _write(self, before: PanelState, raw: int) -> bool:
        if not before.available:
            return False
        try:
            if self._virtual is not None:
                self._virtual = raw
            else:
                # 内核在同一把锁内写入、等待 10 ms 并验证，用户态再读一次。
                Path(before.node).write_text(f"{raw}\n")
            actual = self._read()
            if actual.node != before.node or actual.raw != raw:
                raise ValueError(
                    t(
                        "期望 {expected}，回读 {actual}",
                        expected=raw,
                        actual=actual.raw,
                    )
                )
            self._state = actual
            return True
        except (OSError, ValueError) as exc:
            self._state = replace(
                self.refresh(),
                status=t("前屏亮度写入或回读失败，{error}", error=exc),
            )
            return False

    def _remember(self, raw: int) -> None:
        self._restore = raw
        if self._virtual is None:
            self.cfg.panel_restore_raw = raw
            self.cfg.panel_brightness = to_percent(raw)
            self.cfg.save()

    def set_brightness(self, level: int) -> bool:
        if level == 0:
            return self.sleep()
        raw = to_raw(level)
        if not self._write(self.refresh(), raw):
            return False
        self._remember(raw)
        return True

    def sleep(self) -> bool:
        state = self.refresh()
        if not state.available or state.raw is None:
            return False
        if state.raw == 0:
            return True
        self._remember(state.raw)
        return self._write(state, 0)

    def wake(self) -> bool:
        state = self.refresh()
        if not state.available:
            return False
        if state.raw:
            return True
        raw = self._restore or self.cfg.panel_restore_raw
        if self._virtual is None:
            raw = Config.load().panel_restore_raw or raw
        target = raw or to_raw(self.cfg.panel_brightness or 75)
        if not self._write(state, target):
            return False
        self._restore = target
        if self._virtual is None:
            self.cfg.panel_restore_raw = target
            self.cfg.panel_brightness = to_percent(target)
        return True

    def check(self) -> bool:
        """短暂调节约 5%，即便测试写入报错也尝试精确恢复。"""
        before = self.refresh()
        if not before.available or before.raw is None:
            return False
        target = before.raw + (13 if before.raw < 128 else -13)
        try:
            ok = self._write(before, target)
            print(
                t(
                    "测试 {before} → {target}，{status}",
                    before=before.raw,
                    target=target,
                    status=self.state.status,
                ),
                flush=True,
            )
            if ok:
                time.sleep(1)
        finally:
            restored = self._write(before, before.raw)
        return ok and restored


def main(argv: list[str] | None = None) -> int:
    cfg = Config.load()
    set_language(cfg.language)
    parser = argparse.ArgumentParser(
        description=t("MSI Vision 前屏背光 · MS-B921")
    )
    parser.add_argument(
        "action", choices=("status", "set", "off", "on", "test"),
        nargs="?", default="status",
    )
    parser.add_argument("level", type=int, nargs="?")
    args = parser.parse_args(argv)
    panel = PanelBacklight(cfg)
    if args.action == "set":
        if args.level is None or not 0 <= args.level <= 100:
            parser.error(t("set 需要 0 到 100 之间的整数"))
        ok = panel.set_brightness(args.level)
    elif args.level is not None:
        parser.error(t("仅 set 接受亮度参数"))
    elif args.action == "status":
        ok = panel.refresh().raw is not None
    else:
        actions = {"on": panel.wake, "off": panel.sleep, "test": panel.check}
        ok = actions[args.action]()
    state = panel.state
    level = f"{state.brightness}% · " if state.raw is not None else ""
    print(level + state.status)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
