"""系统指标采集。

全部调用都在后台线程执行，界面只拿不可变快照，避免 ``nvidia-smi`` 之类的
子进程调用阻塞界面。温度/风扇优先走 psutil 的 hwmon 接口（coretemp / nvme /
nct6775），GPU 走 NVIDIA 的 ``nvidia-smi`` 查询。
"""

from __future__ import annotations

import collections
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass

import psutil

HISTORY_KEYS = (
    "cpu_temp",
    "gpu_temp",
    "cpu_util",
    "gpu_util",
    "ram",
    "net_down",
    "net_up",
)


@dataclass(frozen=True)
class GpuStats:
    name: str = ""
    temp: float | None = None
    util: float | None = None
    mem_used: int = 0      # MiB
    mem_total: int = 0     # MiB
    power: float | None = None
    fan: float | None = None
    clock: float | None = None       # MHz
    mem_clock: float | None = None   # MHz


@dataclass(frozen=True)
class Snapshot:
    timestamp: float = 0.0
    hostname: str = ""
    cpu_util: float = 0.0
    cpu_temp: float | None = None
    cpu_freq: float | None = None      # MHz
    ram_percent: float = 0.0
    ram_used: float = 0.0              # GiB
    ram_total: float = 0.0             # GiB
    swap_percent: float = 0.0
    gpu: GpuStats | None = None
    fans: tuple[tuple[str, int], ...] = ()
    net_up: float = 0.0                # MB/s
    net_down: float = 0.0              # MB/s
    disk_read: float = 0.0             # MB/s
    disk_write: float = 0.0            # MB/s
    load1: float = 0.0
    load5: float = 0.0
    load15: float = 0.0
    uptime: float = 0.0                # 秒
    process_count: int = 0


class StatsCollector:
    """周期性采集系统指标。"""

    def __init__(self, interval: float = 1.0, history_len: int = 180) -> None:
        self.interval = max(0.25, float(interval))
        self._history: dict[str, collections.deque[float]] = {
            key: collections.deque(maxlen=history_len) for key in HISTORY_KEYS
        }
        self._latest: Snapshot | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._has_nvidia = shutil.which("nvidia-smi") is not None
        self._last_gpu: GpuStats | None = None
        self._gpu_checked = 0.0
        self._fans: tuple[tuple[str, int], ...] = ()
        self._fans_checked = 0.0
        self._last_net = psutil.net_io_counters()
        self._last_disk = psutil.disk_io_counters()
        self._last_time = time.monotonic()

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        if self._thread is not None:
            return
        psutil.cpu_percent(interval=None)
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="stats-collector", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    # ------------------------------------------------------------ 数据访问
    def latest(self) -> Snapshot | None:
        with self._lock:
            return self._latest

    def history(self) -> dict[str, list[float]]:
        with self._lock:
            return {key: list(values) for key, values in self._history.items()}

    def cpu_temperature(self) -> float | None:
        snapshot = self.latest()
        return snapshot.cpu_temp if snapshot else None

    # ------------------------------------------------------------ 采集
    def _loop(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                snapshot = self._collect()
            except Exception:
                snapshot = None
            if snapshot is not None:
                with self._lock:
                    self._latest = snapshot
                    self._history["cpu_temp"].append(snapshot.cpu_temp or 0.0)
                    self._history["cpu_util"].append(snapshot.cpu_util)
                    self._history["ram"].append(snapshot.ram_percent)
                    self._history["net_down"].append(snapshot.net_down)
                    self._history["net_up"].append(snapshot.net_up)
                    gpu = snapshot.gpu
                    self._history["gpu_temp"].append((gpu.temp or 0.0) if gpu else 0.0)
                    self._history["gpu_util"].append((gpu.util or 0.0) if gpu else 0.0)
            elapsed = time.monotonic() - started
            self._stop.wait(max(0.05, self.interval - elapsed))

    def _collect(self) -> Snapshot:
        now = time.monotonic()
        dt = max(1e-3, now - self._last_time)
        self._last_time = now

        cpu_util = psutil.cpu_percent(interval=None)
        cpu_temp = self._read_cpu_temp()

        try:
            freq = psutil.cpu_freq()
            cpu_freq = freq.current if freq else None
        except (NotImplementedError, OSError):
            cpu_freq = None

        mem = psutil.virtual_memory()
        swap = psutil.swap_memory()

        net = psutil.net_io_counters()
        net_down = (net.bytes_recv - self._last_net.bytes_recv) / dt / 1_048_576
        net_up = (net.bytes_sent - self._last_net.bytes_sent) / dt / 1_048_576
        self._last_net = net

        try:
            disk = psutil.disk_io_counters()
        except (RuntimeError, OSError):
            disk = None
        if disk is not None and self._last_disk is not None:
            disk_read = (disk.read_bytes - self._last_disk.read_bytes) / dt / 1_048_576
            disk_write = (disk.write_bytes - self._last_disk.write_bytes) / dt / 1_048_576
            self._last_disk = disk
        else:
            disk_read = disk_write = 0.0
            self._last_disk = disk

        if now - self._gpu_checked > 2.0:
            self._last_gpu = self._read_gpu()
            self._gpu_checked = now
        if now - self._fans_checked > 3.0:
            self._fans = self._read_fans()
            self._fans_checked = now

        load = psutil.getloadavg()
        return Snapshot(
            timestamp=time.time(),
            hostname=socket.gethostname(),
            cpu_util=cpu_util,
            cpu_temp=cpu_temp,
            cpu_freq=cpu_freq,
            ram_percent=mem.percent,
            ram_used=mem.used / 1024**3,
            ram_total=mem.total / 1024**3,
            swap_percent=swap.percent,
            gpu=self._last_gpu,
            fans=self._fans,
            net_up=max(0.0, net_up),
            net_down=max(0.0, net_down),
            disk_read=max(0.0, disk_read),
            disk_write=max(0.0, disk_write),
            load1=load[0],
            load5=load[1],
            load15=load[2],
            uptime=max(0.0, time.time() - psutil.boot_time()),
            process_count=len(psutil.pids()),
        )

    # ------------------------------------------------------------ 单项读取
    @staticmethod
    def _read_cpu_temp() -> float | None:
        try:
            temps = psutil.sensors_temperatures()
        except (AttributeError, OSError, RuntimeError):
            return None
        if not temps:
            return None
        for key in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
            entries = temps.get(key)
            if not entries:
                continue
            for entry in entries:
                if "package" in (entry.label or "").lower():
                    return float(entry.current)
            values = [e.current for e in entries if e.current]
            if values:
                return float(max(values))
        # 兜底：所有传感器取最高温
        values = [e.current for entries in temps.values() for e in entries if e.current]
        return float(max(values)) if values else None

    def _read_gpu(self) -> GpuStats | None:
        if not self._has_nvidia:
            return None
        base = (
            "name,temperature.gpu,utilization.gpu,memory.used,memory.total,"
            "power.draw,fan.speed"
        )
        full = (
            "name,temperature.gpu,utilization.gpu,memory.used,memory.total,"
            "power.draw,fan.speed,clocks.current.graphics,clocks.current.memory"
        )
        fields: list[str] = []
        # 老驱动不认识 clocks.* 字段时退回基础查询，至少保留温度/占用。
        for query in (full, base):
            try:
                out = subprocess.run(
                    [
                        "nvidia-smi",
                        f"--query-gpu={query}",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=2.0,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                return None
            if out.returncode == 0 and out.stdout.strip():
                fields = [
                    part.strip() for part in out.stdout.splitlines()[0].split(",")
                ]
                break
        if len(fields) < 7:
            return None

        def num(text: str) -> float | None:
            try:
                return float(text)
            except ValueError:
                return None

        return GpuStats(
            name=fields[0],
            temp=num(fields[1]),
            util=num(fields[2]),
            mem_used=int(num(fields[3]) or 0),
            mem_total=int(num(fields[4]) or 0),
            power=num(fields[5]),
            fan=num(fields[6]),
            clock=num(fields[7]) if len(fields) > 7 else None,
            mem_clock=num(fields[8]) if len(fields) > 8 else None,
        )

    @staticmethod
    def _read_fans() -> tuple[tuple[str, int], ...]:
        try:
            fans = psutil.sensors_fans()
        except (AttributeError, OSError, RuntimeError):
            return ()
        result: list[tuple[str, int]] = []
        for name, entries in (fans or {}).items():
            for entry in entries:
                label = entry.label or name
                result.append((label, int(entry.current or 0)))
        return tuple(result)
