"""显示器亮度控制：DisplayPort DDC/CI MCCS VCP 0x10。

本模块枚举 GPU 的 DDC i2c 总线，读出每块屏的 EDID（名称 / 尺寸），并探测
是否支持 MCCS 亮度：

    请求：51 82 01 10 <chk>              （Get VCP 0x10）
    应答：6e 88 02 00 10 00 00 64 00 50 90
          └ 最大 100，当前 80
    设置：51 84 03 10 00 64 <chk>        （Set VCP 0x10）

注意：前面的 MSI Vision 小屏（EDID 名 "MSI Vision"）对该协议不应答，
因此它的背光不能通过 DDC 调节；可控的是支持 MCCS 的外接/主显示器
（例如 34 寸的 W3408SQK，位于 /dev/i2c-16）。
"""

from __future__ import annotations

import fcntl
import glob
import os
import queue
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable

from .i18n import t

I2C_SLAVE = 0x0703
DDC_ADDRESS = 0x37
DDC_DEST = 0x6E
DDC_SRC = 0x51
EDID_ADDRESS = 0x50

VCP_BRIGHTNESS = 0x10

_EDID_HEADER = b"\x00\xff\xff\xff\xff\xff\xff\x00"


class DdcError(RuntimeError):
    pass


# ---------------------------------------------------------------- 报文
def _checksum(payload: bytes) -> int:
    value = DDC_DEST  # payload 已含源地址 0x51
    for byte in payload:
        value ^= byte
    return value


def encode_request(data: list[int], request: bool = True) -> bytes:
    """构造主机 -> 显示器的 DDC/CI 报文（不含 i2c 地址）。"""
    body = bytes(data)
    length = len(body) | (0x80 if request else 0)
    packet = bytes((DDC_SRC, length)) + body
    return packet + bytes((_checksum(packet),))


def parse_get_vcp(reply: bytes, code: int = VCP_BRIGHTNESS) -> tuple[int, int] | None:
    """解析 Get VCP 应答，返回 (current, maximum)。"""
    if len(reply) < 10 or reply[0] != DDC_DEST:
        return None
    if (reply[1] & 0x7F) != 0x08:  # 0x88 / 0xE8
        return None
    if reply[3] != 0x00 or reply[4] != code:
        return None
    maximum = (reply[6] << 8) | reply[7]
    current = (reply[8] << 8) | reply[9]
    if maximum <= 0:
        return None
    return max(0, min(current, maximum)), maximum


# ---------------------------------------------------------------- EDID
def read_edid(bus: int) -> bytes | None:
    try:
        fd = os.open(f"/dev/i2c-{bus}", os.O_RDWR)
    except OSError:
        return None
    try:
        fcntl.ioctl(fd, I2C_SLAVE, EDID_ADDRESS)
        os.write(fd, b"\x00")
        return os.read(fd, 128)
    except OSError:
        return None
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def parse_edid(data: bytes | None) -> dict | None:
    if not data or len(data) < 128 or data[:8] != _EDID_HEADER:
        return None
    packed = (data[8] << 8) | data[9]
    vendor = "".join(chr(((packed >> shift) & 0x1F) + 64) for shift in (10, 5, 0))
    product = data[10] | (data[11] << 8)
    name = ""
    for offset in range(54, 126, 18):
        if data[offset : offset + 3] == b"\x00\x00\x00" and data[offset + 3] == 0xFC:
            name = (
                data[offset + 5 : offset + 18]
                .split(b"\x0a")[0]
                .decode("ascii", "replace")
                .strip()
            )
            break
    return {
        "vendor": vendor.strip(),
        "product": product,
        "name": name or f"{vendor} 0x{product:04X}",
        "width_cm": data[21],
        "height_cm": data[22],
    }


@dataclass(frozen=True)
class DdcDisplay:
    bus: int
    name: str
    vendor: str
    width_cm: int = 0
    height_cm: int = 0
    supports_brightness: bool = False
    current: int = 0
    maximum: int = 100

    @property
    def label(self) -> str:
        size = f" · {self.width_cm}×{self.height_cm}cm" if self.width_cm else ""
        suffix = "" if self.supports_brightness else t(" · 不支持亮度")
        return f"{self.name} · i2c-{self.bus}{size}{suffix}"


# ---------------------------------------------------------------- 单总线
class DdcBacklight:
    """单条 DDC/CI 总线的亮度控制（线程内串行使用）。"""

    def __init__(self, bus: int = -1):
        self.bus = int(bus)
        self._fd: int | None = None

    # ------------------------------------------------------------ 探测
    @staticmethod
    def candidate_buses() -> list[int]:
        """优先 GPU 的 DDC 总线，跳过 SMBus/ISA 等非显示总线。"""
        primary: list[int] = []
        others: list[int] = []
        for path in glob.glob("/dev/i2c-*"):
            try:
                bus = int(path.rsplit("-", 1)[1])
            except ValueError:
                continue
            name = ""
            try:
                name = open(
                    f"/sys/class/i2c-dev/i2c-{bus}/name", "r", encoding="utf-8"
                ).read().strip()
            except OSError:
                pass
            lowered = name.lower()
            if "smbus" in lowered or "isa" in lowered:
                continue
            if "nvidia" in lowered or "ddc" in lowered:
                primary.append(bus)
            else:
                others.append(bus)
        return primary + others

    def _open(self, bus: int) -> int:
        fd = os.open(f"/dev/i2c-{bus}", os.O_RDWR)
        fcntl.ioctl(fd, I2C_SLAVE, DDC_ADDRESS)
        return fd

    def _exchange(self, data: list[int]) -> bytes:
        if self._fd is None:
            raise DdcError(t("DDC 总线未打开"))
        os.write(self._fd, encode_request(data))
        time.sleep(0.05)
        if data[0] == 0x03:  # Set VCP 不返回数据，随后由 Get VCP 单独回读
            return b""
        return os.read(self._fd, 12)

    def probe(self, bus: int) -> tuple[int, int] | None:
        try:
            fd = self._open(bus)
        except OSError:
            return None
        previous, self._fd = self._fd, fd
        try:
            reply = self._exchange([0x01, VCP_BRIGHTNESS])
            return parse_get_vcp(reply)
        except OSError:
            return None
        finally:
            self._fd = previous
            try:
                os.close(fd)
            except OSError:
                pass

    def open_bus(self, bus: int) -> tuple[int, int]:
        """打开指定总线并返回 (current, maximum)。"""
        self.close()
        self._fd = self._open(bus)
        self.bus = bus
        current, maximum = self.get()
        return current, maximum

    # ------------------------------------------------------------ 读写
    @property
    def is_open(self) -> bool:
        return self._fd is not None

    def get(self) -> tuple[int, int]:
        reply = self._exchange([0x01, VCP_BRIGHTNESS])
        parsed = parse_get_vcp(reply)
        if parsed is None:
            raise DdcError(
                t("无法解析亮度应答：{reply}", reply=reply.hex(" "))
            )
        return parsed

    def set(self, value: int, maximum: int = 100) -> int:
        target = max(0, min(int(value), maximum))
        self._exchange([0x03, VCP_BRIGHTNESS, (target >> 8) & 0xFF, target & 0xFF])
        current, _maximum = self.get()
        return current

    def close(self) -> None:
        fd, self._fd = self._fd, None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def enumerate_displays() -> list[DdcDisplay]:
    """枚举所有能读出 EDID 的显示输出，并标注是否支持亮度。"""
    displays: list[DdcDisplay] = []
    probe = DdcBacklight()
    for bus in DdcBacklight.candidate_buses():
        edid = read_edid(bus)
        info = parse_edid(edid)
        if info is None:
            continue
        result = probe.probe(bus)
        displays.append(
            DdcDisplay(
                bus=bus,
                name=info["name"],
                vendor=info["vendor"],
                width_cm=info["width_cm"],
                height_cm=info["height_cm"],
                supports_brightness=result is not None,
                current=result[0] if result else 0,
                maximum=result[1] if result else 100,
            )
        )
    displays.sort(key=lambda item: (not item.supports_brightness, item.bus))
    return displays


# ---------------------------------------------------------------- 后台服务
@dataclass
class BacklightState:
    displays: tuple[DdcDisplay, ...] = ()
    bus: int = -1
    current: int = 0
    maximum: int = 100
    available: bool = False
    error: str = ""
    busy: bool = False

    @property
    def selected(self) -> DdcDisplay | None:
        for display in self.displays:
            if display.bus == self.bus:
                return display
        return None

    @property
    def status(self) -> str:
        if self.error:
            return self.error
        display = self.selected
        if display is None:
            return self.error or t("未检测到显示器")
        if not display.supports_brightness:
            return t(
                "{name} · i2c-{bus} 不支持 DDC 亮度",
                name=display.name,
                bus=display.bus,
            )
        return f"{display.name} · {self.current} / {self.maximum} · i2c-{display.bus}"


class BacklightService:
    """DDC 读写较慢（几十毫秒），放到独立线程，避免界面卡顿。"""

    def __init__(
        self,
        bus: int = -1,
        on_detect: Callable[[int], None] | None = None,
    ):
        self._controller = DdcBacklight(bus)
        self._preferred = int(bus)
        self._state = BacklightState(bus=int(bus))
        self._state_lock = threading.Lock()
        self._queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self._on_detect = on_detect

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        if self._worker is not None:
            return
        self._stop.clear()
        self._worker = threading.Thread(
            target=self._run, name="backlight", daemon=True
        )
        self._worker.start()
        self.submit(self._do_detect)

    def shutdown(self) -> None:
        self._stop.set()
        self._queue.put(lambda: None)
        worker, self._worker = self._worker, None
        if worker is not None and worker.is_alive():
            worker.join(timeout=2.0)
        self._controller.close()

    # ------------------------------------------------------------ 状态
    def state(self) -> BacklightState:
        with self._state_lock:
            return replace(self._state)

    def _update(self, **kwargs) -> None:
        with self._state_lock:
            self._state = replace(self._state, **kwargs)

    def submit(self, task: Callable[[], None]) -> None:
        self._queue.put(task)

    def set_brightness(self, value: int) -> None:
        self.submit(lambda: self._do_set(value))

    def select(self, bus: int) -> None:
        self.submit(lambda: self._do_select(bus))

    def refresh(self) -> None:
        self.submit(self._do_refresh)

    # ------------------------------------------------------------ 任务
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                task = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                task()
            except DdcError as exc:
                self._update(error=str(exc), available=False, busy=False)
            except OSError as exc:
                self._update(
                    error=t("DDC 通信失败：{error}", error=exc), busy=False
                )
            except Exception as exc:  # 兜底
                self._update(error=f"{type(exc).__name__}: {exc}", busy=False)

    def _do_detect(self) -> None:
        self._update(busy=True, error="")
        self._controller.close()
        displays = enumerate_displays()
        if not displays:
            self._update(
                displays=(),
                available=False,
                busy=False,
                error=t("未检测到可读取 EDID 的显示器"),
            )
            return

        # 即使前屏不支持 DDC，也不能把用户选择悄悄换成主屏。
        target = next(
            (d for d in displays if d.bus == self._preferred),
            None,
        ) or next((d for d in displays if d.name.casefold() == "msi vision"), None)
        if target is None and self._preferred >= 0:
            self._update(
                displays=tuple(displays),
                bus=-1,
                available=False,
                busy=False,
                error=t("上次选择的显示器已断开，请重新选择"),
            )
            return
        target = target or displays[0]

        self._preferred = target.bus
        self._update(
            displays=tuple(displays),
            bus=target.bus,
            current=target.current,
            maximum=target.maximum,
            available=target.supports_brightness,
            error="" if target.supports_brightness else t("所选显示器不支持 DDC 亮度"),
            busy=False,
        )
        if target.supports_brightness:
            try:
                self._controller.open_bus(target.bus)
            except OSError as exc:
                self._update(
                    error=t(
                        "打开 i2c-{bus} 失败：{error}",
                        bus=target.bus,
                        error=exc,
                    ),
                    available=False,
                )
        self._notify(target.bus)

    def _do_select(self, bus: int) -> None:
        state = self.state()
        display = next((d for d in state.displays if d.bus == bus), None)
        if display is None:
            return
        self._preferred = bus
        if not display.supports_brightness:
            self._controller.close()
            self._update(
                bus=bus,
                available=False,
                current=0,
                maximum=100,
                error=t("该显示器不支持 DDC 亮度"),
            )
            self._notify(bus)
            return
        try:
            current, maximum = self._controller.open_bus(bus)
        except (DdcError, OSError) as exc:
            self._update(
                bus=bus,
                available=False,
                error=t("打开 DDC 失败：{error}", error=exc),
            )
            return
        self._update(
            bus=bus,
            available=True,
            current=current,
            maximum=maximum,
            error="",
        )
        self._notify(bus)

    def _do_refresh(self) -> None:
        if not self._controller.is_open:
            self._do_detect()
            return
        current, maximum = self._controller.get()
        self._update(available=True, current=current, maximum=maximum, error="")

    def _do_set(self, value: int) -> None:
        state = self.state()
        display = state.selected
        if display is None or not display.supports_brightness:
            self._update(error=t("当前显示器不支持 DDC 亮度"))
            return
        if not self._controller.is_open:
            self._controller.open_bus(display.bus)
        current = self._controller.set(value, state.maximum or 100)
        self._update(available=True, current=current, error="")

    def _notify(self, bus: int) -> None:
        if self._on_detect is not None:
            try:
                self._on_detect(bus)
            except Exception:
                pass
