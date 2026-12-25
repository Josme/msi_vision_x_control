"""风扇控制后端：Linux hwmon（nct6775 / nct6683 / IT87 等）。

MSI Center 在 Windows 上通过 MSI 服务读写主板 Super I/O。Linux 上对应的
通道是内核的 hwmon 接口：

    /sys/class/hwmon/hwmonX/name          nct6799 / nct6687 / it8688 ...
    /sys/class/hwmon/hwmonX/fanN_input    转速（RPM）
    /sys/class/hwmon/hwmonX/tempN_input   温度（毫摄氏度）
    /sys/class/hwmon/hwmonX/pwmN          占空比（0~255）
    /sys/class/hwmon/hwmonX/pwmN_enable   0=全速, 1=手动, 2~5=固件自动

本模块只做三件事：

1. 自动找到主板的风扇控制器，读出风扇/温度/当前占空比；
2. 手动模式下写 ``pwmN``（先切 ``pwmN_enable=1``）；
3. 退出或切回 BIOS 模式时恢复原来的自动模式。

风扇曲线由 :class:`FanService` 在后台线程里按温度计算，界面只读状态快照，
和灯光服务采用同一套模式，保证界面不会被 sysfs 读写阻塞。
"""

from __future__ import annotations

import os
import queue
import re
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Iterable, Sequence

from .config import Config
from .i18n import t

_PWM_RE = re.compile(r"^pwm(\d+)$")
_FAN_RE = re.compile(r"^fan(\d+)_input$")
_TEMP_RE = re.compile(r"^temp(\d+)_input$")

# 优先识别的主板 Super I/O。name 可能是 nct6799 / nct6799d / nct6687d。
KNOWN_CHIP_PREFIXES = (
    "nct6775",
    "nct6776",
    "nct6779",
    "nct6781",
    "nct6782",
    "nct6785",
    "nct6786",
    "nct6787",
    "nct6791",
    "nct6792",
    "nct6793",
    "nct6795",
    "nct6796",
    "nct6798",
    "nct6799",
    "nct6683",
    "nct6686",
    "nct6687",
    "it8686",
    "it8688",
    "it8689",
    "it8696",
    "it8792",
    "it8728",
)

# 这些 hwmon 的 pwm 属于 GPU/CPU/硬盘，不能当作机箱风扇写。
EXCLUDED_CHIPS = (
    "amdgpu",
    "nouveau",
    "nvidia",
    "i915",
    "xe",
    "radeon",
    "nvme",
    "coretemp",
    "k10temp",
    "zenpower",
    "acpitz",
    "iwlwifi",
    "mt7921",
    "mt7922",
)

DEFAULT_FAN_LABELS = {
    1: "CPU 风扇 1",
    2: "水泵风扇 1",
    3: "系统风扇 1",
    4: "系统风扇 2",
    5: "系统风扇 3",
    6: "系统风扇 4",
    7: "系统风扇 5",
    8: "系统风扇 6",
}

TEMP_LABEL_MAP = {
    "cputin": "CPU 脚座温度",
    "cpucore": "CPU 核心温度",
    "peci agent 0": "CPU 核心温度",
    "peci agent 1": "CPU 核心温度",
    "systin": "系统温度",
    "auxin0": "MOS 温度",
    "auxin1": "PCH 温度",
    "pch": "PCH 温度",
    "t_sensor": "T_Sensor",
    "temperature 1": "主板温度 1",
}

CPU_TEMP_HINTS = ("cpu", "peci", "tctl", "tccd", "package", "cputin", "core")

PWM_FULL = 255


class FanError(RuntimeError):
    """风扇读写失败（权限、设备消失、通道不存在）。"""


# ---------------------------------------------------------------- 数据结构
@dataclass(frozen=True)
class FanCurve:
    """温度 -> 占空比曲线，温度/占空比均为 0~100。"""

    points: tuple[tuple[float, int], ...]

    @classmethod
    def normalize(
        cls, points: Iterable[Sequence[float]] | None, fallback: "FanCurve | None" = None
    ) -> "FanCurve":
        cleaned: list[tuple[float, int]] = []
        for item in points or ():
            try:
                temp = float(item[0])
                duty = float(item[1])
            except (TypeError, ValueError, IndexError):
                continue
            cleaned.append(
                (
                    max(0.0, min(100.0, temp)),
                    max(0, min(100, int(round(duty)))),
                )
            )
        cleaned.sort()
        # 同一温度只保留最后一点
        deduped: list[tuple[float, int]] = []
        for temp, duty in cleaned:
            if deduped and abs(deduped[-1][0] - temp) < 1e-6:
                deduped[-1] = (temp, duty)
            else:
                deduped.append((temp, duty))
        if not deduped:
            return fallback or PRESETS["balanced"]
        if len(deduped) == 1:
            temp, duty = deduped[0]
            deduped = [(max(0.0, temp - 20.0), duty), (min(100.0, temp + 20.0), duty)]
        return cls(tuple(deduped))

    @classmethod
    def from_config(
        cls, raw: object, fallback: "FanCurve | None" = None
    ) -> "FanCurve":
        if isinstance(raw, FanCurve):
            return raw
        if isinstance(raw, dict):
            raw = raw.get("points")
        if isinstance(raw, (list, tuple)):
            return cls.normalize(raw, fallback)
        return fallback or PRESETS["balanced"]

    def duty(self, temperature: float) -> int:
        """按分段线性插值计算占空比。"""
        points = self.points
        if not points:
            return 0
        if temperature <= points[0][0]:
            return points[0][1]
        if temperature >= points[-1][0]:
            return points[-1][1]
        for (t0, d0), (t1, d1) in zip(points, points[1:]):
            if t0 <= temperature <= t1:
                if t1 <= t0:
                    return d1
                ratio = (temperature - t0) / (t1 - t0)
                return int(round(d0 + (d1 - d0) * ratio))
        return points[-1][1]

    def to_list(self) -> list[list[float]]:
        return [[float(temp), int(duty)] for temp, duty in self.points]


PRESET_LABELS = {
    "silent": "静音",
    "balanced": "平衡",
    "performance": "性能",
    "full": "全速",
    "custom": "自定义",
}

PRESETS: dict[str, FanCurve] = {
    # 低温低转，高温逐步拉满；比 MSI 默认略保守，避免噪音。
    "silent": FanCurve(((25.0, 20), (40.0, 28), (55.0, 38), (70.0, 55), (82.0, 80), (90.0, 100))),
    "balanced": FanCurve(((25.0, 28), (40.0, 36), (55.0, 50), (68.0, 68), (80.0, 88), (88.0, 100))),
    "performance": FanCurve(((25.0, 40), (40.0, 55), (55.0, 75), (68.0, 90), (78.0, 100))),
    "full": FanCurve(((20.0, 100),)),
}

PUMP_CURVE = FanCurve(((25.0, 55), (40.0, 68), (55.0, 82), (70.0, 95), (80.0, 100)))


def preset_curve(name: str, *, pump: bool = False) -> FanCurve:
    if pump:
        return PUMP_CURVE
    return PRESETS.get(name, PRESETS["balanced"])


def is_pump_label(label: str) -> bool:
    lowered = (label or "").lower()
    return any(word in lowered for word in ("pump", "水泵", "aio"))


@dataclass(frozen=True)
class TempSensor:
    index: int
    key: str
    label: str
    value: float


@dataclass(frozen=True)
class FanChannel:
    channel: int
    label: str
    rpm: int | None = None
    pwm: int | None = None
    percent: int | None = None
    enable: int | None = None
    writable: bool = False
    pump_mode_writable: bool = False

    @property
    def pump_full_speed(self) -> bool:
        return (
            self.pwm == PWM_FULL and self.rpm is not None
            and 2500 <= self.rpm <= 4000
        )

    @property
    def mode(self) -> str:
        if self.enable == 1:
            return "manual"
        if self.enable == 0:
            return "full"
        if self.enable is None:
            return "unknown"
        return "auto"


@dataclass(frozen=True)
class FanSnapshot:
    chip: str = ""
    path: str = ""
    fans: tuple[FanChannel, ...] = ()
    temps: tuple[TempSensor, ...] = ()
    error: str = ""
    control_reason: str = ""

    @property
    def available(self) -> bool:
        return bool(self.path) and not self.error

    @property
    def controllable(self) -> tuple[FanChannel, ...]:
        return tuple(fan for fan in self.fans if fan.writable)

    @property
    def fan_map(self) -> dict[int, FanChannel]:
        return {fan.channel: fan for fan in self.fans}

    @property
    def temp_map(self) -> dict[str, TempSensor]:
        return {sensor.key: sensor for sensor in self.temps}


@dataclass(frozen=True)
class FanState:
    chip: str = ""
    path: str = ""
    fans: tuple[FanChannel, ...] = ()
    temps: tuple[TempSensor, ...] = ()
    duties: tuple[tuple[int, int], ...] = ()
    enabled: bool = False
    available: bool = False
    writable: bool = False
    status: str = field(default_factory=lambda: t("正在检测风扇…"))
    error: str = ""
    control_reason: str = ""
    profile: str = "1"

    @property
    def fan_map(self) -> dict[int, FanChannel]:
        return {fan.channel: fan for fan in self.fans}

    @property
    def duty_map(self) -> dict[int, int]:
        return dict(self.duties)

    @property
    def controllable(self) -> tuple[FanChannel, ...]:
        return tuple(fan for fan in self.fans if fan.writable)


# ---------------------------------------------------------------- hwmon
def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def _read_int(path: Path) -> int | None:
    text = _read_text(path)
    if text is None:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _pretty_temp_label(raw: str | None, index: int) -> str:
    if not raw:
        return f"温度 {index}"
    key = raw.strip().lower()
    if key in TEMP_LABEL_MAP:
        return TEMP_LABEL_MAP[key]
    if key.startswith("peci"):
        return "CPU 核心温度"
    return raw.strip()


def _looks_like_cpu_temp(label: str) -> bool:
    lowered = (label or "").lower()
    return any(hint in lowered for hint in CPU_TEMP_HINTS)


def _dmi_board_name() -> str:
    """尽量读出主板型号，用于给出更准确的驱动提示。"""
    try:
        return Path("/sys/class/dmi/id/product_name").read_text(
            encoding="utf-8", errors="replace"
        ).strip()
    except OSError:
        return ""


def _no_controller_hint() -> str:
    board = _dmi_board_name()
    if any(token in board.upper() for token in ("MS-B921", "Z890")):
        return t(
            "未找到风扇控制器。该 MSI Z890 平台使用 NCT6687D-R；"
            "Ubuntu 24.04 的 nct6683 可能不认识它，可先尝试"
            "`sudo modprobe nct6683 force=1` 做只读监控。"
            "写 PWM 需要带 MSI 风扇控制补丁的新内核。"
        )
    return t("未找到主板风扇控制器（请加载 nct6775 或 nct6683 模块）")


class HwmonBackend:
    """对 ``/sys/class/hwmon`` 的一层薄封装，可注入测试用根目录。"""

    def __init__(self, root: str | os.PathLike[str] = "/sys/class/hwmon") -> None:
        self.root = Path(root)
        self._path: Path | None = None
        self._chip: str = ""
        self._original_auto: dict[int, int] = {}
        self._last_duty: dict[int, int] = {}
        self._touched: set[int] = set()
        self._pump_owned = False

    # ------------------------------------------------------------ 发现
    @property
    def path(self) -> Path | None:
        return self._path

    @property
    def chip(self) -> str:
        return self._chip

    @property
    def _is_nct668x(self) -> bool:
        return self._chip.lower().startswith(("nct6683", "nct6686", "nct6687"))

    def _is_vision_pump(self, path: Path, channel: int) -> bool:
        params = path / "device/driver/module/parameters"
        return (
            channel == 2 and self._chip == "nct6687"
            and _read_int(params / "vision_customer_id") == 0x29E
        )

    @property
    def pump_owned(self) -> bool:
        return self._pump_owned

    def detect(self) -> FanSnapshot:
        self._path = None
        self._chip = ""
        try:
            candidates = sorted(self.root.glob("hwmon*"))
        except OSError as exc:
            return FanSnapshot(
                error=t("无法读取 {root}：{error}", root=self.root, error=exc)
            )

        best: Path | None = None
        best_chip = ""
        best_score = -1
        for candidate in candidates:
            try:
                if not candidate.is_dir():
                    continue
                entries = list(candidate.iterdir())
            except OSError:
                continue
            name = (_read_text(candidate / "name") or "").strip()
            if not name:
                continue
            lowered = name.lower()
            if any(excluded in lowered for excluded in EXCLUDED_CHIPS):
                continue
            pwms = [
                item
                for item in entries
                if _PWM_RE.match(item.name)
            ]
            fans = [
                item
                for item in entries
                if _FAN_RE.match(item.name)
            ]
            if not pwms and not fans:
                continue
            score = len(pwms) * 3 + len(fans)
            if lowered.startswith(KNOWN_CHIP_PREFIXES):
                score += 40
            if not pwms:
                score -= 8
            if score > best_score:
                best, best_chip, best_score = candidate, name, score

        if best is None:
            return FanSnapshot(error=_no_controller_hint())
        self._path = best
        self._chip = best_chip
        return self.snapshot()

    def _ensure(self) -> Path:
        if self._path is None:
            self.detect()
        if self._path is None:
            raise FanError(t("未找到主板风扇控制器"))
        return self._path

    # ------------------------------------------------------------ 读取
    def snapshot(self) -> FanSnapshot:
        try:
            path = self._ensure()
        except FanError as exc:
            return FanSnapshot(chip=self._chip, error=str(exc))

        temps: list[TempSensor] = []
        try:
            entries = sorted(path.iterdir())
        except OSError as exc:
            return FanSnapshot(chip=self._chip, path=str(path), error=str(exc))

        for item in entries:
            match = _TEMP_RE.match(item.name)
            if not match:
                continue
            index = int(match.group(1))
            raw = _read_int(item)
            if raw is None or raw <= 0 or raw > 150_000:
                continue
            label = _pretty_temp_label(
                _read_text(path / f"temp{index}_label"), index
            )
            temps.append(
                TempSensor(
                    index=index,
                    key=f"temp{index}",
                    label=label,
                    value=raw / 1000.0,
                )
            )
        temps.sort(key=lambda sensor: sensor.index)

        channels: set[int] = set()
        for item in entries:
            match = _FAN_RE.match(item.name) or _PWM_RE.match(item.name)
            if match:
                channels.add(int(match.group(1)))

        fans: list[FanChannel] = []
        for channel in sorted(channels):
            rpm = _read_int(path / f"fan{channel}_input")
            pwm = _read_int(path / f"pwm{channel}")
            enable = _read_int(path / f"pwm{channel}_enable")
            label = (
                _read_text(path / f"fan{channel}_label")
                or _read_text(path / f"pwm{channel}_label")
                or DEFAULT_FAN_LABELS.get(channel, f"风扇 {channel}")
            )
            pwm_path = path / f"pwm{channel}"
            enable_path = path / f"pwm{channel}_enable"
            writable = pwm_path.is_file() and os.access(pwm_path, os.W_OK)
            if self._is_nct668x and enable not in (1, 2):
                writable = False
            if enable_path.is_file():
                writable = writable and os.access(enable_path, os.W_OK)
            pump_mode_writable = False
            if self._is_vision_pump(path, channel):
                writable = False
                params = path / "device/driver/module/parameters"
                mask = _read_int(params / "vision_fan_mask")
                pump_mode_writable = (
                    _read_text(params / "vision_pump") == "Y"
                    and mask is not None and 0 < mask <= 0xFFFF
                    and bool(mask & 2)
                    and enable in (1, 2) and os.access(enable_path, os.W_OK)
                )
            percent = None
            if pwm is not None:
                percent = max(0, min(100, int(round(pwm * 100 / PWM_FULL))))
            fans.append(
                FanChannel(
                    channel=channel,
                    label=label.strip(),
                    rpm=rpm,
                    pwm=pwm,
                    percent=percent,
                    enable=enable,
                    writable=writable,
                    pump_mode_writable=pump_mode_writable,
                )
            )

        return FanSnapshot(
            chip=self._chip,
            path=str(path),
            fans=tuple(fans),
            temps=tuple(temps),
            control_reason=self._control_reason(path, fans),
        )

    def _control_reason(self, path: Path, fans: list[FanChannel]) -> str:
        """解释为什么不能写 PWM；驱动只读和权限不足要分开提示。"""
        if not fans:
            return t("没有发现 fan/pwm 通道。")
        if any(fan.writable for fan in fans):
            return ""
        if not any(fan.pwm is not None for fan in fans):
            return t("内核没有暴露 pwm 控制节点，只能监控转速。")

        has_enable = any(
            (path / f"pwm{fan.channel}_enable").is_file()
            for fan in fans
            if fan.pwm is not None
        )
        if self._is_nct668x:
            if not has_enable:
                params = path / "device/driver/module/parameters"
                if _read_int(params / "vision_customer_id") == 0x29E:
                    mask = _read_int(params / "vision_fan_mask")
                    if mask is None:
                        return t("MS-B921 只读监控：当前驱动仅支持背光，请安装风扇版扩展。")
                    if mask == 0:
                        return t("MS-B921 只读监控：没有通道通过固件曲线检查，保留 BIOS 控制。")
                return t(
                    "NCT6687D 在当前内核上是只读监控：驱动没有 pwmN_enable。"
                    "Ubuntu 24.04 的 nct6683 尚未包含 MSI 风扇控制补丁；"
                    "请继续使用 BIOS 风扇曲线，或换用带该补丁的新内核。"
                )
            return t(
                "pwmN 节点存在但只读：可能是内核驱动未开放手动模式，"
                "或当前用户没有 msi-fan 组权限。"
            )
        return t("pwmN 节点只读：请检查风扇权限规则或驱动是否支持手动调速。")

    # ------------------------------------------------------------ 写入
    def _write(self, path: Path, value: int) -> None:
        try:
            path.write_text(f"{int(value)}\n", encoding="ascii")
        except PermissionError as exc:
            raise FanError(
                t(
                    "没有风扇写权限：请运行 ./install.sh 安装风扇权限规则，"
                    "或把当前用户加入 msi-fan 组"
                )
            ) from exc
        except OSError as exc:
            raise FanError(
                t("写入 {name} 失败：{error}", name=path.name, error=exc)
            ) from exc

    def set_pump_full(self, manual: bool) -> None:
        path = self._ensure()
        pump = self.snapshot().fan_map.get(2)
        if not pump or not pump.pump_mode_writable:
            raise FanError(t("水泵模式不可写，请检查水泵版驱动和权限"))
        if not manual:
            if pump.enable != 2:
                self._write(path / "pwm2_enable", 2)
            if _read_int(path / "pwm2_enable") != 2:
                raise FanError(t("未确认水泵恢复 BIOS 自动模式，请检查并重启"))
            self._pump_owned = False
            return
        if pump.enable != 2 or not pump.pump_full_speed:
            raise FanError(t("水泵须处于 BIOS 自动、100% 且转速为 2500 至 4000 RPM"))
        self._pump_owned = True
        try:
            self._write(path / "pwm2_enable", 1)
            actual = self.snapshot().fan_map.get(2)
            if not actual or actual.enable != 1 or not actual.pump_full_speed:
                raise FanError(t("水泵满速接管回读异常"))
        except BaseException:
            self.set_pump_full(False)
            raise

    def set_percent(self, channel: int, percent: int) -> None:
        path = self._ensure()
        if self._is_vision_pump(path, channel):
            raise FanError(t("水泵仅支持满速接管或 BIOS 自动模式"))
        pwm_path = path / f"pwm{channel}"
        enable_path = path / f"pwm{channel}_enable"
        current = _read_int(enable_path)
        if not pwm_path.is_file() or (self._is_nct668x and current not in (1, 2)):
            raise FanError(
                t("风扇通道 {channel} 不支持手动调速", channel=channel)
            )

        duty = max(0, min(100, int(round(percent))))
        pwm = int(round(duty * PWM_FULL / 100))
        try:
            if enable_path.is_file():
                if current not in (None, 1):
                    self._original_auto[channel] = current
                self._touched.add(channel)
                if current != 1:
                    self._write(enable_path, 1)
            self._write(pwm_path, pwm)
        except FanError:
            # 写入失败时尽量把通道还给固件，避免卡在手动模式。
            try:
                self.set_auto(channel)
            except FanError:
                pass
            raise
        self._last_duty[channel] = duty
        self._touched.add(channel)

    def set_auto(self, channel: int) -> None:
        path = self._ensure()
        if self._is_vision_pump(path, channel):
            self.set_pump_full(False)
            return
        enable_path = path / f"pwm{channel}_enable"
        if not enable_path.is_file():
            if self._is_nct668x:
                raise FanError(t("风扇通道 {channel} 不支持手动调速", channel=channel))
            return
        auto = self._original_auto.get(channel, 2 if self._is_nct668x else 5)
        self._write(enable_path, auto)
        self._original_auto.pop(channel, None)
        self._last_duty.pop(channel, None)
        self._touched.discard(channel)

    def restore_all(self) -> None:
        errors = []
        if self._pump_owned:
            try:
                self.set_pump_full(False)
            except FanError as exc:
                errors.append(str(exc))
        for channel in sorted(self._touched):
            try:
                self.set_auto(channel)
            except FanError as exc:
                errors.append(str(exc))
        if errors:
            raise FanError("; ".join(errors))

    @property
    def touched(self) -> tuple[int, ...]:
        return tuple(sorted(self._touched))


class SimulatedFanBackend:
    """无硬件时用于预览「酷冷指南」界面的虚拟风扇。"""

    def __init__(self) -> None:
        self._percent = {1: 35, 2: 72, 3: 30, 4: 32, 5: 28}
        self._enable = {channel: 5 for channel in self._percent}

    def detect(self) -> FanSnapshot:
        return self.snapshot()

    def snapshot(self) -> FanSnapshot:
        fans = []
        for channel, percent in sorted(self._percent.items()):
            rpm = 0 if percent <= 0 else int(180 + percent * 18)
            fans.append(
                FanChannel(
                    channel=channel,
                    label=DEFAULT_FAN_LABELS.get(channel, f"风扇 {channel}"),
                    rpm=rpm,
                    pwm=int(round(percent * PWM_FULL / 100)),
                    percent=percent,
                    enable=self._enable[channel],
                    writable=True,
                )
            )
        temps = (
            TempSensor(1, "temp1", "CPU 脚座温度", 38.0),
            TempSensor(2, "temp2", "CPU 核心温度", 48.0),
            TempSensor(3, "temp3", "系统温度", 34.0),
            TempSensor(4, "temp4", "MOS 温度", 42.0),
            TempSensor(5, "temp5", "PCH 温度", 46.0),
        )
        return FanSnapshot(
            chip="Simulated NCT6799",
            path="simulated",
            fans=tuple(fans),
            temps=temps,
        )

    def set_percent(self, channel: int, percent: int) -> None:
        self._percent[channel] = max(0, min(100, int(percent)))
        self._enable[channel] = 1

    def set_auto(self, channel: int) -> None:
        self._enable[channel] = 5

    def restore_all(self) -> None:
        for channel in self._enable:
            self._enable[channel] = 5

    @property
    def touched(self) -> tuple[int, ...]:
        return tuple(sorted(self._enable))


def default_temp(snapshot: FanSnapshot) -> TempSensor | None:
    """优先 CPU 核心/脚座温度，其次最高温。"""
    if not snapshot.temps:
        return None
    cpu_like = [sensor for sensor in snapshot.temps if _looks_like_cpu_temp(sensor.label)]
    if cpu_like:
        # PECI/核心温度通常比脚座更贴近真实核心
        for sensor in cpu_like:
            if "核心" in sensor.label:
                return sensor
        return cpu_like[0]
    return max(snapshot.temps, key=lambda sensor: sensor.value)


def temp_by_key(snapshot: FanSnapshot, key: str | int | None) -> TempSensor | None:
    if key is None or key == "":
        return None
    if isinstance(key, int) or (isinstance(key, str) and key.isdigit()):
        index = int(key)
        for sensor in snapshot.temps:
            if sensor.index == index:
                return sensor
        return None
    for sensor in snapshot.temps:
        if sensor.key == str(key):
            return sensor
    return None


# ---------------------------------------------------------------- 服务
class FanService:
    """后台风扇服务：轮询 hwmon、执行曲线、恢复自动模式。"""

    def __init__(
        self,
        cfg: Config,
        *,
        temp_provider: Callable[[], float | None] | None = None,
        backend: HwmonBackend | SimulatedFanBackend | None = None,
        interval: float = 1.2,
    ) -> None:
        self.cfg = cfg
        self._temp_provider = temp_provider
        if backend is not None:
            self._backend = backend
        elif cfg.simulate:
            self._backend = SimulatedFanBackend()
        else:
            self._backend = HwmonBackend()
        self._interval = max(0.5, float(interval))
        self._state = FanState(profile=str(cfg.fan_profile))
        self._lock = threading.Lock()
        self._queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_duty: dict[int, int] = {}
        self._write_blocked = False
        self._pump_error = ""

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="fan-service", daemon=True
        )
        self._thread.start()
        self.refresh()

    def shutdown(self) -> None:
        self._stop.set()
        self._queue.put(lambda: None)
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=3.0)
        try:
            if self.cfg.fan_restore_on_exit:
                self._backend.restore_all()
            elif (isinstance(self._backend, HwmonBackend)
                and self._backend.pump_owned):
                self._backend.set_pump_full(False)
        except FanError as exc:
            self._update(error=str(exc))

    # ------------------------------------------------------------ 状态
    def state(self) -> FanState:
        with self._lock:
            return replace(self._state)

    def _update(self, **kwargs) -> None:
        with self._lock:
            self._state = replace(self._state, **kwargs)

    def submit(self, task: Callable[[], None]) -> None:
        self._queue.put(task)

    # ------------------------------------------------------------ 主循环
    def _run(self) -> None:
        next_tick = 0.0
        while not self._stop.is_set():
            try:
                task = self._queue.get(timeout=0.25)
            except queue.Empty:
                task = None
            if task is not None:
                try:
                    task()
                except FanError as exc:
                    self._update(error=str(exc), status=t("风扇操作失败"))
                except Exception as exc:  # 兜底，工作线程不能退出
                    self._update(
                        error=f"{type(exc).__name__}: {exc}",
                        status=t("风扇服务异常"),
                    )
                continue
            if time.monotonic() < next_tick:
                continue
            next_tick = time.monotonic() + self._interval
            try:
                self._do_tick()
            except Exception as exc:
                self._update(
                    error=f"{type(exc).__name__}: {exc}",
                    status=t("风扇服务异常"),
                )

    def _with_cpu_temp(self, snapshot: FanSnapshot) -> tuple[TempSensor, ...]:
        temps = list(snapshot.temps)
        if self._temp_provider is not None:
            try:
                value = self._temp_provider()
            except Exception:
                value = None
            if value is not None and value > 0:
                temps.insert(0, TempSensor(index=0, key="cpu", label="CPU 封装（coretemp）", value=float(value)))
        return tuple(temps)

    def _apply_curves(self, snapshot: FanSnapshot) -> None:
        active = {
            fan.channel for fan in snapshot.controllable
            if self.cfg.fan_curve_enabled.get(str(fan.channel), True)
        }
        for channel in set(self._backend.touched) - active:
            self._backend.set_auto(channel)
            self._last_duty.pop(channel, None)
        for channel in sorted(active):
            sensor = temp_by_key(snapshot, self.cfg.fan_sources.get(str(channel)))
            if sensor is None:
                sensor = default_temp(snapshot)
            if sensor is None:
                duty = 100
            else:
                duty = self.curve_for(channel, snapshot).duty(sensor.value)
            if duty > 0:
                duty = max(duty, int(self.cfg.fan_min_percent))
            duty = max(0, min(100, duty))
            previous = self._last_duty.get(channel)
            if previous is None or abs(previous - duty) >= max(
                1, int(self.cfg.fan_hysteresis)
            ):
                self._backend.set_percent(channel, duty)
                self._last_duty[channel] = duty

    def _do_tick(self) -> None:
        snapshot = self._backend.snapshot()
        if (isinstance(self._backend, HwmonBackend)
            and self._backend.pump_owned):
            pump = snapshot.fan_map.get(2)
            if (not pump or pump.enable != 1 or not pump.pump_full_speed
                or self._pump_error):
                try:
                    self._backend.set_pump_full(False)
                    self._pump_error = t("水泵满速回读异常，已恢复 BIOS 自动模式")
                except FanError as exc:
                    self._pump_error = str(exc)
                snapshot = self._backend.snapshot()
        temps = self._with_cpu_temp(snapshot)
        snapshot = replace(snapshot, temps=temps)
        error = snapshot.error or (self.state().error if self._write_blocked else "")
        duties: dict[int, int] = {}
        if self.cfg.fan_control_enabled and not self._write_blocked:
            try:
                self._apply_curves(snapshot)
                duties.update(self._last_duty)
            except FanError as exc:
                error = str(exc)
                self._write_blocked = True
                self._last_duty.clear()
        if self._write_blocked and self._backend.touched:
            try:
                self._backend.restore_all()
            except FanError as exc:
                if str(exc) not in error:
                    error = f"{error}; {exc}"
        if self.cfg.fan_control_enabled or self._write_blocked:
            snapshot = replace(self._backend.snapshot(), temps=temps)

        # 把当前实际占空比补进 duties，方便界面展示
        for fan in snapshot.fans:
            if fan.percent is not None:
                duties.setdefault(fan.channel, fan.percent)

        error = error or self._pump_error
        status = self._status_text(snapshot, error)
        self._update(
            chip=snapshot.chip,
            path=snapshot.path,
            fans=snapshot.fans,
            temps=snapshot.temps,
            duties=tuple(sorted(duties.items())),
            enabled=bool(
                self.cfg.fan_control_enabled and not self._write_blocked and snapshot.controllable
            ),
            available=snapshot.available,
            writable=bool(snapshot.controllable),
            status=status,
            error=error,
            control_reason=snapshot.control_reason,
            profile=str(self.cfg.fan_profile),
        )

    def _status_text(self, snapshot: FanSnapshot, error: str) -> str:
        if error:
            return error
        if not snapshot.available:
            return snapshot.error or t("未检测到主板风扇控制器")
        if not snapshot.controllable:
            if snapshot.control_reason:
                reason = snapshot.control_reason.casefold()
                if "只读" in snapshot.control_reason or "read-only" in reason:
                    return t("只读监控：当前内核不支持 MSI 风扇 PWM 写入")
                return t("只读监控：没有可写的风扇通道")
            return t("已检测到风扇，但没有手动调速通道（权限或驱动限制）")
        if self._write_blocked:
            return t("风扇写权限不足，已暂停手动控制")
        if self.cfg.fan_control_enabled:
            controlled = sum(
                fan.channel in self._last_duty and fan.enable in (None, 1)
                for fan in snapshot.controllable
            )
            return t(
                "已接管 {count} 个风扇 · {chip} · 每 {interval:.1f}s 更新",
                count=controlled,
                chip=snapshot.chip,
                interval=self._interval,
            )
        return t("BIOS 自动模式 · {chip}", chip=snapshot.chip)

    # ------------------------------------------------------------ 曲线
    def curve_for(self, channel: int, snapshot: FanSnapshot | None = None) -> FanCurve:
        state = self.state()
        fan = state.fan_map.get(channel)
        label = fan.label if fan else ""
        if snapshot is not None:
            matched = snapshot.fan_map.get(channel)
            if matched is not None:
                label = matched.label
        fallback = preset_curve(
            self.cfg.fan_preset if self.cfg.fan_preset in PRESETS else "balanced",
            pump=is_pump_label(label),
        )
        raw = self.cfg.fan_curves.get(str(channel))
        return FanCurve.from_config(raw, fallback)

    def curves(self) -> dict[int, FanCurve]:
        state = self.state()
        return {
            fan.channel: self.curve_for(fan.channel)
            for fan in state.fans
        }

    # ------------------------------------------------------------ 用户操作
    def set_pump_full(self, manual: bool) -> None:
        def task() -> None:
            if not isinstance(self._backend, HwmonBackend):
                return
            try:
                self._backend.set_pump_full(manual)
                self._pump_error = ""
            except FanError as exc:
                self._pump_error = str(exc)
            self._do_tick()

        self.submit(task)

    def refresh(self) -> None:
        self.submit(self._do_refresh)

    def set_simulate(self, enabled: bool) -> None:
        """切换虚拟/真实风扇后端（设置页的「模拟设备」开关）。"""
        enabled = bool(enabled)

        def task() -> None:
            try:
                self._backend.restore_all()
            except FanError as exc:
                self._write_blocked = True
                self._last_duty.clear()
                if (isinstance(self._backend, HwmonBackend)
                        and self._backend.pump_owned):
                    self._pump_error = str(exc)
                self._update(error=str(exc), enabled=False)
                return
            self.cfg.simulate = enabled
            self.cfg.save()
            self._pump_error = ""
            if enabled:
                self._backend = SimulatedFanBackend()
            else:
                self._backend = HwmonBackend()
            self._last_duty.clear()
            self._write_blocked = False
            self._do_tick()

        self.submit(task)

    def _do_refresh(self) -> None:
        if (isinstance(self._backend, HwmonBackend)
                and self._backend.pump_owned):
            self._backend.set_pump_full(False)
        self._pump_error = ""
        self._backend.detect()
        self._write_blocked = False
        self._do_tick()

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)

        def task() -> None:
            self.cfg.fan_control_enabled = enabled
            self.cfg.save()
            self._write_blocked = False
            self._last_duty.clear()
            if not enabled:
                self._backend.restore_all()
            self._do_tick()

        self.submit(task)

    def set_curve(self, channel: int, points: Sequence[Sequence[float]]) -> None:
        curve = FanCurve.normalize(points)

        def task() -> None:
            self.cfg.fan_curves[str(channel)] = curve.to_list()
            self.cfg.fan_preset = "custom"
            self.cfg.save()
            self._last_duty.pop(channel, None)
            self._do_tick()

        self.submit(task)

    def apply_preset(self, name: str) -> None:
        if name not in PRESETS:
            return

        def task() -> None:
            snapshot = self._backend.snapshot()
            for fan in snapshot.fans:
                if not fan.writable:
                    continue
                curve = preset_curve(name, pump=is_pump_label(fan.label))
                self.cfg.fan_curves[str(fan.channel)] = curve.to_list()
            self.cfg.fan_preset = name
            self.cfg.save()
            self._last_duty.clear()
            self._do_tick()

        self.submit(task)

    def set_source(self, channel: int, key: str) -> None:
        def task() -> None:
            self.cfg.fan_sources[str(channel)] = str(key)
            self.cfg.save()
            self._last_duty.pop(channel, None)
            self._do_tick()

        self.submit(task)

    def set_fan_curve_enabled(self, channel: int, enabled: bool) -> threading.Event:
        applied = threading.Event()

        def task() -> None:
            try:
                self.cfg.fan_curve_enabled[str(channel)] = bool(enabled)
                self.cfg.save()
                self._do_tick()
            finally:
                applied.set()

        self.submit(task)
        return applied

    def restore_auto(self) -> None:
        def task() -> None:
            self.cfg.fan_control_enabled = False
            self.cfg.save()
            self._backend.restore_all()
            self._last_duty.clear()
            self._write_blocked = False
            self._do_tick()

        self.submit(task)

    # ------------------------------------------------------------ 配置文件
    def switch_profile(self, slot: int | str) -> None:
        slot = str(slot)

        def task() -> None:
            current = str(self.cfg.fan_profile)
            self.cfg.fan_profiles[current] = {
                "curves": dict(self.cfg.fan_curves),
                "sources": dict(self.cfg.fan_sources),
                "enabled": dict(self.cfg.fan_curve_enabled),
                "preset": self.cfg.fan_preset,
            }
            target = self.cfg.fan_profiles.get(slot) or {}
            self.cfg.fan_profile = slot
            self.cfg.fan_curves = dict(target.get("curves") or {})
            self.cfg.fan_sources = dict(target.get("sources") or {})
            self.cfg.fan_curve_enabled = dict(target.get("enabled") or {})
            self.cfg.fan_preset = str(target.get("preset") or "balanced")
            self.cfg.save()
            self._backend.restore_all()
            self._last_duty.clear()
            self._do_tick()

        self.submit(task)


def permission_hint(state: FanState) -> str:
    hint = t(
        "运行 ./install.sh 安装风扇权限规则；或手动执行：\n"
        "  sudo sh ./packaging/msi-fan-permissions"
    )
    if state.control_reason:
        reason = state.control_reason.casefold()
        if (
            "权限" in state.control_reason
            or "msi-fan" in reason
            or "permission" in reason
        ):
            return f"{state.control_reason}\n{hint}"
        return state.control_reason
    if state.error:
        error = state.error.casefold()
        if "权限" in state.error or "permission" in error:
            return hint
    if state.available and not state.writable:
        return t("当前用户没有 pwm 写权限，只能查看转速。")
    return ""
