"""软件灯效引擎。

OpenRGB 的 Mystic Light 设备大多支持一个 "Direct" 模式：切进去之后由上位机
逐颗下发颜色。我们把常亮 / 呼吸 / 彩虹 / 波浪 / 温度联动等效果都算成
「整机灯珠颜色数组」，再按固定帧率推给客户端。

这样做的优点是不依赖各板卡固件里效果的名字和参数定义；缺点是效果运行时
灯效由本程序驱动（关闭程序后恢复设备自身模式）。
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .protocol import Color, blend, hsv_to_rgb, scale_color

EFFECTS: dict[str, str] = {
    "static": "常亮",
    "breathing": "呼吸",
    "rainbow": "彩虹流转",
    "wave": "波浪",
    "gradient": "双色渐变",
    "temp": "温度联动",
    "off": "关闭灯光",
}

DYNAMIC_EFFECTS = {"breathing", "rainbow", "wave", "gradient", "temp"}


@dataclass
class EffectSpec:
    kind: str = "static"
    color1: Color = (255, 59, 107)
    color2: Color = (0, 229, 255)
    speed: float = 1.0        # 0.2 ~ 3.0
    brightness: float = 0.7   # 0.0 ~ 1.0
    hot_color: Color = (255, 46, 46)
    cold_color: Color = (0, 170, 255)


def _temp_ratio(temp_c: float | None) -> float:
    """把 30~90℃ 映射到 0~1。"""
    if temp_c is None:
        return 0.35
    return max(0.0, min(1.0, (temp_c - 30.0) / 60.0))


def compute_frame(
    spec: EffectSpec,
    elapsed: float,
    count: int,
    temperature: float | None = None,
) -> list[Color]:
    """计算第 ``elapsed`` 秒时整机 ``count`` 颗灯珠的颜色。"""
    if count <= 0:
        return []
    speed = max(0.05, spec.speed)
    bright = max(0.0, min(1.0, spec.brightness))
    kind = spec.kind

    if kind == "off":
        return [(0, 0, 0)] * count

    if kind == "static":
        return [scale_color(spec.color1, bright)] * count

    if kind == "breathing":
        phase = 0.5 - 0.5 * math.cos(elapsed * 2.0 * math.pi * speed / 3.0)
        level = 0.06 + 0.94 * phase
        color = blend(spec.color1, spec.color2, 0.15 * phase)
        return [scale_color(color, bright * level)] * count

    if kind == "rainbow":
        return [
            scale_color(hsv_to_rgb((i / count) + elapsed * speed * 0.25, 1.0, 1.0), bright)
            for i in range(count)
        ]

    if kind == "wave":
        return [
            scale_color(
                hsv_to_rgb((i / count * 1.2 - elapsed * speed * 0.3) % 1.0, 1.0, 1.0),
                bright,
            )
            for i in range(count)
        ]

    if kind == "gradient":
        offset = (elapsed * speed * 0.2) % 1.0
        colors = []
        for i in range(count):
            t = (i / max(1, count - 1) + offset) % 1.0
            # 往返配色，避免首尾突变
            t = t * 2.0 if t <= 0.5 else (1.0 - t) * 2.0
            colors.append(scale_color(blend(spec.color1, spec.color2, t), bright))
        return colors

    if kind == "temp":
        ratio = _temp_ratio(temperature)
        color = blend(spec.cold_color, spec.hot_color, ratio)
        # 高温时轻微脉动，提示过温
        pulse = 1.0
        if ratio > 0.75:
            pulse = 0.75 + 0.25 * (0.5 + 0.5 * math.sin(elapsed * 6.0))
        return [scale_color(color, bright * pulse)] * count

    return [scale_color(spec.color1, bright)] * count


class EffectRunner:
    """按固定帧率驱动效果，帧回调需自行处理异常。"""

    def __init__(
        self,
        on_frame: Callable[[list[Color]], None],
        fps: int = 20,
        temp_provider: Callable[[], float | None] | None = None,
    ) -> None:
        self._on_frame = on_frame
        self._interval = 1.0 / max(1, fps)
        self._temp_provider = temp_provider
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._spec: EffectSpec | None = None
        self._count = 0

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def spec(self) -> EffectSpec | None:
        return self._spec

    def start(self, spec: EffectSpec, count: int) -> None:
        with self._lock:
            self._spec = spec
            self._count = count
            if self.running:
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop, name="lighting-effect", daemon=True
            )
            self._thread.start()

    def update(self, spec: EffectSpec, count: int | None = None) -> None:
        with self._lock:
            self._spec = spec
            if count is not None:
                self._count = count

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            thread = self._thread
            self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)

    def _loop(self) -> None:
        start = time.monotonic()
        while not self._stop.is_set():
            frame_start = time.monotonic()
            spec = self._spec
            count = self._count
            if spec is None or count <= 0:
                self._stop.wait(self._interval)
                continue
            temperature = None
            if spec.kind == "temp" and self._temp_provider is not None:
                try:
                    temperature = self._temp_provider()
                except Exception:
                    temperature = None
            colors = compute_frame(spec, frame_start - start, count, temperature)
            try:
                self._on_frame(colors)
            except Exception:
                # 设备掉线等错误：停止推送，等服务层重连
                break
            delay = self._interval - (time.monotonic() - frame_start)
            if delay > 0:
                self._stop.wait(delay)
