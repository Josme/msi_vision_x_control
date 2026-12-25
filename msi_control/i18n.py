"""Lightweight runtime internationalization (Chinese / English).

The source strings are written in Simplified Chinese.  ``t`` looks up an English
translation when the active language is ``en`` and otherwise returns the original
text (with optional ``str.format`` arguments applied).  Keeping the source text as
the lookup key avoids exposing localization identifiers throughout the codebase.
"""

from __future__ import annotations

import re

DEFAULT_LANGUAGE = "zh"
SUPPORTED_LANGUAGES = ("zh", "en")
LANGUAGE_NAMES = {"zh": "简体中文", "en": "English"}

_current = DEFAULT_LANGUAGE

_EN_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)
_EN_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_ZH_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def normalize_language(value: str | None) -> str:
    """Normalize a locale/config value to one of :data:`SUPPORTED_LANGUAGES`."""
    if not value:
        return DEFAULT_LANGUAGE
    code = str(value).strip().lower().replace("_", "-")
    if code.startswith("zh"):
        return "zh"
    if code.startswith("en"):
        return "en"
    return DEFAULT_LANGUAGE


def set_language(value: str | None) -> str:
    global _current
    _current = normalize_language(value)
    return _current


def get_language() -> str:
    return _current


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(normalize_language(code), code)


def t(text: str, **kwargs) -> str:
    """Translate ``text`` into the active language and apply format arguments."""
    if not text:
        return text
    value = _EN.get(text, text) if _current == "en" else text
    if kwargs:
        try:
            return value.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return value
    return value


def localize_name(text: str) -> str:
    """Translate a backend display name while keeping backend values canonical."""
    if not text:
        return text
    translated = t(text)
    if translated != text or _current != "en":
        return translated
    match = re.fullmatch(r"风扇 (\d+)", text)
    if match:
        return f"Fan {match.group(1)}"
    match = re.fullmatch(r"温度 (\d+)", text)
    if match:
        return f"Temperature {match.group(1)}"
    return text


def weekday_name(index: int) -> str:
    index = max(0, min(6, int(index)))
    return _EN_WEEKDAYS[index] if _current == "en" else _ZH_WEEKDAYS[index]


def format_date(month: int, day: int, weekday_index: int) -> str:
    if _current == "en":
        month_name = _EN_MONTHS[max(0, min(11, int(month) - 1))]
        return f"{month_name} {day} · {weekday_name(weekday_index)}"
    return f"{month} 月 {day} 日 · {weekday_name(weekday_index)}"


def format_uptime(seconds: float) -> str:
    total = int(seconds)
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if _current == "en":
        if days:
            return f"{days}d {hours}h"
        if hours:
            return f"{hours}h {minutes}m"
        return f"{minutes} min"
    if days:
        return f"{days}天 {hours}小时"
    if hours:
        return f"{hours}小时 {minutes}分"
    return f"{minutes} 分钟"


# Chinese source string -> English translation.  Placeholders use str.format syntax.
_EN: dict[str, str] = {
    # ---------------------------------------------------------------- general
    "设置": "Settings",
    "功能": "Features",
    "性能概览": "Performance Overview",
    "关于": "About",
    "功能集": "Feature Hub",
    "语言": "Language",
    "界面语言": "Interface Language",
    "选择界面语言，更改后立即生效。": "Select the interface language. Changes take effect immediately.",
    "连接、安全与关于": "Connection, safety, and about",
    "灯光连接": "Lighting Connection",
    "OpenRGB 服务器": "OpenRGB Server",
    "连接": "Connect",
    "连不上时自动启动 OpenRGB 服务": "Start OpenRGB server automatically if unreachable",
    "优先使用 MSI HID 直连（1462:921b）": "Prefer direct MSI HID connection (1462:921b)",
    "模拟设备（无硬件时预览界面）": "Simulated devices (preview UI without hardware)",
    "风扇安全": "Fan Safety",
    "正在检测…": "Detecting…",
    "退出程序时恢复 BIOS 自动模式": "Restore BIOS auto mode on exit",
    "最低占空比（防止风扇停转）": "Minimum duty cycle (prevent fan stop)",
    "曲线回差（避免频繁写入）": "Curve hysteresis (avoid frequent writes)",
    "恢复 BIOS 自动": "Restore BIOS Auto",
    "复制权限命令": "Copy Permission Command",
    "安装权限规则：在仓库目录执行 ./install.sh。脚本会创建 msi-fan 组并写入 hwmon 权限。": (
        "Install permission rules: run ./install.sh in the repository. "
        "The script creates the msi-fan group and writes hwmon permissions."
    ),
    "程序": "Application",
    "系统": "System",
    "配置文件": "Config File",
    "本项目与 MSI 官方无关，界面布局参考 MSI Center 2.0，用于 Linux 上的 Mystic Light、风扇与副屏控制。": (
        "This project is not affiliated with MSI. The layout is inspired by MSI Center 2.0 "
        "and provides Mystic Light, fan, and secondary display control on Linux."
    ),
    "控制器：{chip} · {path}": "Controller: {chip} · {path}",
    "未检测到": "Not detected",
    "已复制权限命令到剪贴板": "Permission command copied to clipboard",
    "页面刷新失败：{error}": "Page refresh failed: {error}",
    "MSI Center 风格的 Linux 控制器：\nMystic Light 灯效、hwmon 风扇曲线、1080×1920 副屏仪表盘。": (
        "MSI Center-style Linux controller:\n"
        "Mystic Light effects, hwmon fan curves, and a 1080×1920 secondary display dashboard."
    ),
    "未找到副屏，请连接设备或手动选择目标显示器": (
        "No secondary display found. Connect a display or select a target display manually."
    ),

    # ---------------------------------------------------------------- hub
    "MSI Center · 灯光、散热与副屏控制": "MSI Center · Lighting, Cooling, and Display Control",
    "Linux 原生控制中心 · 通过 HID / OpenRGB 控制灯效，通过 hwmon 控制风扇，并在前置副屏显示实时仪表盘。": (
        "Native Linux control center · Control lighting via HID / OpenRGB, fans via hwmon, "
        "and show a live dashboard on the front secondary display."
    ),
    "灯光：检测中": "Lighting: Detecting",
    "风扇：检测中": "Fans: Detecting",
    "副屏：未打开": "Display: Closed",
    "已安装功能": "Installed Features",
    "点击卡片进入设置": "Click a card to configure",
    "炫光灯效": "Mystic Light",
    "控制主板与内存的 RGB 灯效、分区颜色、亮度与动态效果。": (
        "Control RGB lighting, zone colors, brightness, and dynamic effects "
        "on the motherboard and memory."
    ),
    "酷冷指南": "Cooling Wizard",
    "查看 CPU、水泵与系统风扇转速，在 BIOS 自动与自定义曲线之间切换。": (
        "Monitor CPU, pump, and system fan speeds, and switch between BIOS auto and custom curves."
    ),
    "AI HMI 副屏": "AI HMI Display",
    "管理 1080×1920 副屏仪表盘、显示器亮度与前屏电源。": (
        "Manage the 1080×1920 secondary display dashboard, monitor brightness, and front-panel power."
    ),
    "提示": "Tip",
    "灯光与风扇设置都会即时生效；风扇首次使用需要安装权限规则，可在「设置 → 风扇安全」中查看状态。": (
        "Lighting and fan settings take effect immediately. Fan access requires installing "
        "permission rules first; check status in Settings → Fan Safety."
    ),
    "已连接": "Connected",
    "模拟设备": "Simulated devices",
    "灯光：{mode} · {count} 台设备": "Lighting: {mode} · {count} devices",
    "灯光：未连接": "Lighting: Not connected",
    "风扇：已接管 {count} 个通道": "Fans: {count} channels controlled",
    "风扇：BIOS 自动模式": "Fans: BIOS Auto Mode",
    "风扇：仅监控": "Fans: Monitor Only",
    "风扇：未检测到控制器": "Fans: No Controller Detected",
    "副屏：仪表盘运行中": "Display: Dashboard Running",

    # ---------------------------------------------------------------- overview
    "实时监控 CPU / GPU / 内存 / 存储与风扇": "Live CPU / GPU / memory / storage / fan monitoring",
    "CPU 温度": "CPU Temp",
    "CPU 频率": "CPU Frequency",
    "CPU 负载": "CPU Load",
    "GPU 负载": "GPU Load",
    "GPU 使用": "GPU Usage",
    "CPU 核心温度": "CPU Core Temp",
    "CPU 脚座温度": "CPU Socket Temp",
    "硬件信息": "Hardware Info",
    "GPU 名称": "GPU Name",
    "显存使用": "VRAM Usage",
    "GPU 功耗": "GPU Power",
    "GPU 核心 / 显存频率": "GPU Core / Memory Clock",
    "内存使用": "Memory Usage",
    "系统盘": "System Disk",
    "风扇转速": "Fan Speeds",
    "未检测到风扇（可加载 nct6775 / nct6683 模块）": (
        "No fans detected (load the nct6775 / nct6683 modules)"
    ),
    "风扇": "Fan",
    "负载 {load:.1f} · {count} 个进程": "Load {load:.1f} · {count} processes",
    "无法读取 CPU 频率": "Unable to read CPU frequency",
    "未检测到 NVIDIA GPU": "No NVIDIA GPU detected",

    # ---------------------------------------------------------------- lighting
    "关闭": "Off",
    "长亮": "Static",
    "呼吸": "Breathing",
    "彩虹": "Rainbow",
    "水波": "Wave",
    "双色渐变": "Dual-color Gradient",
    "CPU温度": "CPU Temperature",
    "Mystic Light · MSI HID 直连 / OpenRGB": "Mystic Light · Direct MSI HID / OpenRGB",
    "灯效总开关": "Lighting Master Switch",
    "配置 {n}": "Profile {n}",
    "控制设备": "Controlled Devices",
    "正在连接灯光设备…": "Connecting to lighting devices…",
    "灯效": "Effects",
    "选择灯效后可调整颜色、亮度与速度，点「应用」下发。": (
        "Choose an effect, then adjust color, brightness, and speed and click Apply."
    ),
    "实时预览": "Live Preview",
    "颜色来自当前灯效实时计算": "Colors are computed live from the current effect",
    "动态灯效运行中（由本程序驱动，约 20 FPS）": (
        "Dynamic effect running (driven by this app at ~20 FPS)"
    ),
    "分区颜色": "Zone Colors",
    "连接设备后显示分区": "Zones appear after connecting a device",
    "点击色块按区域改色；动态灯效运行时会覆盖分区颜色。": (
        "Click a swatch to recolor a zone; dynamic effects override zone colors while running."
    ),
    "颜色": "Colors",
    "主色": "Primary",
    "副色": "Secondary",
    "选择主色": "Choose primary color",
    "选择副色": "Choose secondary color",
    "亮度与速度": "Brightness & Speed",
    "亮度": "Brightness",
    "速度": "Speed",
    "设备内置模式（固件执行，关闭程序后仍生效）": (
        "Device Built-in Mode (firmware-driven, persists after exit)"
    ),
    "（未连接）": "(Not connected)",
    "模式": "Mode",
    "应用内置模式": "Apply Built-in Mode",
    "保存到设备": "Save to Device",
    "应用": "Apply",
    "取消": "Cancel",
    "未检测到灯控设备（可用 --simulate 预览界面）": (
        "No lighting devices detected (use --simulate to preview the UI)"
    ),
    "区域 {name}": "Zone {name}",
    "{count} 灯珠": "{count} LEDs",
    "待应用：{effect}": "Pending: {effect}",
    "正在应用灯效…": "Applying lighting effect…",
    "已取消未应用的修改": "Discarded unapplied changes",
    "常亮": "Static",
    "彩虹流转": "Rainbow Wave",
    "波浪": "Wave",
    "温度联动": "Temperature Sync",
    "关闭灯光": "Lighting Off",
    "已应用：{effect}": "Applied: {effect}",
    "尚未连接设备": "Device not connected",
    "未连接": "Not connected",
    "连接失败": "Connection failed",
    "操作失败": "Operation failed",
    "正在连接…": "Connecting…",
    "等待 OpenRGB 完成设备探测…": "Waiting for OpenRGB to finish device discovery…",
    "已连接，但没有检测到灯控设备": "Connected, but no lighting devices detected",
    "已连接 OpenRGB（协议 v{protocol}）": "Connected to OpenRGB (protocol v{protocol})",
    "已连接 {parts}": "Connected {parts}",
    "MSI 直连（Nuvoton）": "MSI Direct (Nuvoton)",
    "正在启动 OpenRGB 服务…": "Starting OpenRGB server…",
    "设备列表已刷新": "Device list refreshed",
    "设备「{name}」没有可用的 Direct 模式，无法逐个灯珠控制": (
        "Device \"{name}\" has no Direct mode available for per-LED control"
    ),
    "没有可用设备": "No device available",
    "已切换灯光配置 {slot}": "Switched to lighting profile {slot}",
    "已更新区域：{zone}": "Zone updated: {zone}",
    "已应用新颜色": "Applied new color",
    "模拟：已切换硬件模式 {mode}": "Simulated: switched to hardware mode {mode}",
    "已切换硬件模式：{mode}": "Switched to hardware mode: {mode}",
    "当前状态无需保存": "Nothing to save in current state",
    "已写入设备（断电保持）": "Saved to device (persists across power loss)",
    "模拟：已更新区域颜色": "Simulated: zone color updated",
    "MSI 灯控未连接": "MSI lighting controller is not connected",
    "没有权限访问 {path}：请安装 udev 规则（./install.sh）或重新插拔 USB 设备": (
        "No permission to access {path}: install the udev rules (./install.sh) "
        "or reconnect the USB device"
    ),
    "未找到 1462:921b 的 hidraw 节点（确认 USB 设备存在）": (
        "No hidraw node found for 1462:921b (verify the USB device is connected)"
    ),
    "打开 {path} 失败：{error}": "Failed to open {path}: {error}",
    "发送 HID 数据失败：{error}": "Failed to send HID data: {error}",
    "读取 HID 数据失败：{error}": "Failed to read HID data: {error}",
    "模式下标越界：{index}": "Mode index out of range: {index}",
    "区域下标越界：{index}": "Zone index out of range: {index}",
    "灯珠下标越界：{index}": "LED index out of range: {index}",
    "设备不属于任何已连接后端": "Device does not belong to any connected backend",
    "未发现可控灯控设备：{errors}": "No controllable lighting devices found: {errors}",
    "未发现可控灯控设备": "No controllable lighting devices found",
    "主板": "Motherboard",
    "内存": "Memory",
    "显卡": "Graphics Card",
    "散热器": "Cooler",
    "灯带": "LED Strip",
    "键盘": "Keyboard",
    "鼠标": "Mouse",
    "耳机": "Headset",
    "键盘/鼠标": "Keyboard/Mouse",
    "机箱": "Case",
    "水冷": "Liquid Cooler",
    "灯板": "LED Panel",
    "存储": "Storage",
    "机箱内设备": "Case Device",
    "设备": "Device",
    "JAF（风扇）": "JAF (Fan)",
    "数据不足：需要 {needed} 字节，仅剩 {remaining} 字节": (
        "Insufficient data: need {needed} bytes, only {remaining} remain"
    ),
    "控制器数据为空": "Controller data is empty",
    "OpenRGB 服务器关闭了连接": "OpenRGB server closed the connection",
    "无法连接 OpenRGB SDK {host}:{port}（{error}）。请确认已运行 `openrgb --server`。": (
        "Cannot connect to OpenRGB SDK {host}:{port} ({error}). "
        "Make sure `openrgb --server` is running."
    ),
    "尚未连接 OpenRGB 服务器": "Not connected to the OpenRGB server",
    "收到非法数据（magic 不是 ORGB），连接可能已损坏": (
        "Invalid data received (magic is not ORGB); the connection may be corrupted"
    ),
    "数据包过大：{size} 字节": "Packet too large: {size} bytes",
    "控制器数量应答异常": "Invalid controller count response",
    "设备 {index} 不存在": "Device {index} does not exist",
    "设备没有可控制的灯珠": "Device has no controllable LEDs",

    # ---------------------------------------------------------------- fans
    "静音": "Silent",
    "平衡": "Balanced",
    "性能": "Performance",
    "全速": "Full Speed",
    "自定义": "Custom",
    "水泵": "Pump",
    "水泵满速接管": "Full-speed pump control",
    "风扇由 BIOS 控制，水泵单独满速运行。": "BIOS controls the fans. The pump runs separately at full speed.",
    "开启保持 100%，关闭交还 BIOS": "On: hold 100%. Off: return to BIOS control.",
    "满速": "Full speed",
    "BIOS 自动": "BIOS auto",
    "水泵回读异常": "Unexpected pump reading",
    "水泵模式不可写，请检查水泵版驱动和权限": "Pump mode is read-only. Check the pump driver and permissions.",
    "未确认水泵恢复 BIOS 自动模式，请检查并重启": "Could not confirm automatic pump mode. Check the pump and reboot.",
    "水泵须处于 BIOS 自动、100% 且转速为 2500 至 4000 RPM": "Pump must be in BIOS auto mode at 100% and 2500 to 4000 RPM.",
    "水泵满速接管回读异常": "Could not verify full-speed pump control.",
    "水泵仅支持满速接管或 BIOS 自动模式": "The pump supports only full speed or BIOS auto mode.",
    "水泵满速回读异常，已恢复 BIOS 自动模式": "Unexpected pump reading. BIOS auto mode restored.",
    "CPU 风扇 1": "CPU Fan 1",
    "水泵风扇 1": "Pump Fan 1",
    "系统风扇 1": "System Fan 1",
    "系统风扇 2": "System Fan 2",
    "系统风扇 3": "System Fan 3",
    "系统风扇 4": "System Fan 4",
    "系统风扇 5": "System Fan 5",
    "系统风扇 6": "System Fan 6",
    "系统温度": "System Temp",
    "MOS 温度": "MOS Temp",
    "PCH 温度": "PCH Temp",
    "主板温度 1": "Motherboard Temp 1",
    "CPU 封装（coretemp）": "CPU Package (coretemp)",
    "正在检测风扇…": "Detecting fans…",
    "未找到风扇控制器。该 MSI Z890 平台使用 NCT6687D-R；Ubuntu 24.04 的 nct6683 可能不认识它，可先尝试`sudo modprobe nct6683 force=1` 做只读监控。写 PWM 需要带 MSI 风扇控制补丁的新内核。": (
        "Fan controller not found. This MSI Z890 platform uses the NCT6687D-R; "
        "Ubuntu 24.04's nct6683 may not recognize it. Try "
        "`sudo modprobe nct6683 force=1` for read-only monitoring. "
        "Writing PWM requires a newer kernel with MSI fan control patches."
    ),
    "未找到主板风扇控制器（请加载 nct6775 或 nct6683 模块）": (
        "Motherboard fan controller not found (load the nct6775 or nct6683 module)"
    ),
    "无法读取 {root}：{error}": "Cannot read {root}: {error}",
    "未找到主板风扇控制器": "Motherboard fan controller not found",
    "温度 {index}": "Temperature {index}",
    "风扇 {channel}": "Fan {channel}",
    "没有发现 fan/pwm 通道。": "No fan/pwm channels found.",
    "内核没有暴露 pwm 控制节点，只能监控转速。": (
        "The kernel does not expose pwm control nodes; monitoring only."
    ),
    "MS-B921 只读监控：当前驱动仅支持背光，请安装风扇版扩展。": (
        "MS-B921 is read-only: the current driver only supports backlight control. Install the fan extension."
    ),
    "MS-B921 只读监控：没有通道通过固件曲线检查，保留 BIOS 控制。": (
        "MS-B921 is read-only: no channel passed the firmware curve checks. Fans remain under BIOS control."
    ),
    "NCT6687D 在当前内核上是只读监控：驱动没有 pwmN_enable。Ubuntu 24.04 的 nct6683 尚未包含 MSI 风扇控制补丁；请继续使用 BIOS 风扇曲线，或换用带该补丁的新内核。": (
        "The NCT6687D is read-only on the current kernel: the driver has no pwmN_enable. "
        "Ubuntu 24.04's nct6683 does not yet include the MSI fan control patches; "
        "keep using BIOS fan curves or switch to a newer kernel with those patches."
    ),
    "pwmN 节点存在但只读：可能是内核驱动未开放手动模式，或当前用户没有 msi-fan 组权限。": (
        "pwmN exists but is read-only: the kernel driver may not expose manual mode, "
        "or the current user lacks msi-fan group permission."
    ),
    "pwmN 节点只读：请检查风扇权限规则或驱动是否支持手动调速。": (
        "pwmN is read-only: check the fan permission rules or whether the driver "
        "supports manual speed control."
    ),
    "没有风扇写权限：请运行 ./install.sh 安装风扇权限规则，或把当前用户加入 msi-fan 组": (
        "No fan write permission: run ./install.sh to install the fan permission rules, "
        "or add the current user to the msi-fan group"
    ),
    "写入 {name} 失败：{error}": "Failed to write {name}: {error}",
    "风扇通道 {channel} 不支持手动调速": "Fan channel {channel} does not support manual speed control",
    "风扇操作失败": "Fan operation failed",
    "风扇服务异常": "Fan service error",
    "只读监控：当前内核不支持 MSI 风扇 PWM 写入": (
        "Read-only monitoring: the current kernel does not support MSI fan PWM writes"
    ),
    "只读监控：没有可写的风扇通道": "Read-only monitoring: no writable fan channels",
    "已检测到风扇，但没有手动调速通道（权限或驱动限制）": (
        "Fans detected, but no manual speed-control channels (permission or driver limitation)"
    ),
    "风扇写权限不足，已暂停手动控制": "Insufficient fan write permission; manual control paused",
    "已接管 {count} 个风扇 · {chip} · 每 {interval:.1f}s 更新": (
        "{count} fans controlled · {chip} · updates every {interval:.1f}s"
    ),
    "BIOS 自动模式 · {chip}": "BIOS Auto Mode · {chip}",
    "只读": "Read-only",
    "自动": "Auto",
    "\n运行 ./install.sh 安装风扇权限规则；或手动执行：\n  sudo sh ./packaging/msi-fan-permissions": (
        "\nRun ./install.sh to install the fan permission rules, or run manually:\n"
        "  sudo sh ./packaging/msi-fan-permissions"
    ),
    "运行 ./install.sh 安装风扇权限规则；或手动执行：\n  sudo sh ./packaging/msi-fan-permissions": (
        "Run ./install.sh to install the fan permission rules, or run manually:\n"
        "  sudo sh ./packaging/msi-fan-permissions"
    ),
    "当前用户没有 pwm 写权限，只能查看转速。": (
        "The current user has no pwm write permission; read-only monitoring is available."
    ),
    "Cooling Wizard · hwmon 风扇控制": "Cooling Wizard · hwmon Fan Control",
    "配置文件 {n}": "Profile {n}",
    "重新检测风扇": "Rescan Fans",
    "恢复平衡曲线": "Restore Balanced Curve",
    "跟随 MSI Center 模式": "MSI Center Mode",
    "BIOS 模式": "BIOS Mode",
    "BIOS 自动模式：程序只读取转速，不会写 PWM。": (
        "BIOS auto mode: the app only reads fan speeds and does not write PWM."
    ),
    "未检测到主板风扇控制器。请确认已加载 nct6775 / nct6683 模块。": (
        "No motherboard fan controller detected. Make sure the nct6775 / nct6683 modules are loaded."
    ),
    "未检测到主板风扇控制器": "Motherboard fan controller not found",
    "风扇曲线": "Fan Curve",
    "温度来源": "Temperature Source",
    "自动选择": "Auto Select",
    "启用此风扇曲线": "Enable this fan curve",
    "拖动节点调整；双击空白处添加节点，右键节点删除。曲线在「跟随 MSI Center 模式」下实时生效。": (
        "Drag nodes to adjust; double-click empty space to add a node, "
        "right-click a node to delete it. The curve applies live in MSI Center Mode."
    ),
    "显卡风扇工具": "GPU Fan Tools",
    "零动空间停转技术": "Zero RPM Mode",
    "散热加速": "Cooling Boost",
    "开始": "Start",
    "Linux 下 NVIDIA 风扇控制需要启用 Coolbits，本程序只读取 GPU 风扇占空比；机箱风扇请使用上方曲线。": (
        "NVIDIA fan control on Linux requires Coolbits; this app only reads the GPU fan duty cycle. "
        "Use the curves above for case fans."
    ),
    "跟随 MSI Center 模式：已接管 PWM，退出程序时恢复 BIOS 自动。": (
        "MSI Center Mode: PWM is under app control; BIOS auto mode is restored on exit."
    ),
    "BIOS 自动模式：程序只读取转速；点上方按钮可交给本程序控制。": (
        "BIOS auto mode: the app only reads fan speeds; "
        "click the button above to hand control to the app."
    ),
    "当前没有可写的风扇通道，只能查看转速；请检查权限或驱动。": (
        "No writable fan channels are available; monitoring only. Check permissions or the driver."
    ),
    "GPU 风扇 {percent:.0f}%": "GPU fan {percent:.0f}%",
    "未检测到 GPU 风扇": "No GPU fan detected",
    "未选择风扇": "No fan selected",
    "没有可写的风扇通道。请先安装权限规则（设置 → 风扇安全）。": (
        "No writable fan channels. Install the permission rules first (Settings → Fan Safety)."
    ),
    "已应用风扇设置": "Fan settings applied",

    # ---------------------------------------------------------------- display page
    "打开仪表盘": "Open Dashboard",
    "关闭仪表盘": "Close Dashboard",
    "1080 × 1920 · 前置触摸屏仪表盘": "1080 × 1920 · Front Touch Display Dashboard",
    "显示器": "Display",
    "自动（优先 MSI Vision，其次竖屏）": "Auto (prefer MSI Vision, then portrait)",
    "目标显示器": "Target Display",
    "Wayland 下由合成器决定输出位置；若全屏出现在主屏，请先在「设置 → 显示器」中确认副屏处于扩展模式。": (
        "On Wayland, the compositor controls output placement. If full-screen opens on the main display, "
        "first make sure the secondary display is in Extend mode under Settings → Displays."
    ),
    "仪表盘": "Dashboard",
    "自动轮播（秒）": "Auto-Rotate (s)",
    "启动程序时自动打开副屏": "Open display automatically at startup",
    "刷新间隔（秒）": "Refresh Interval (s)",
    "仪表盘主题色": "Dashboard Accent Color",
    "主题色": "Accent Color",
    "点击页面设为启动页并切换当前画面。副屏支持左右滑动和点按底部圆点。": (
        "Click a page to set the startup page and switch the current view. "
        "The display supports swiping left/right and tapping bottom dots."
    ),
    "显示器亮度（DDC/CI）": "Monitor Brightness (DDC/CI)",
    "通过 DisplayPort DDC/CI（MCCS VCP 0x10）调光；前面板的 MSI Vision 小屏通常不支持该协议。": (
        "Dimming via DisplayPort DDC/CI (MCCS VCP 0x10); the front-panel MSI Vision display "
        "usually does not support this protocol."
    ),
    "前屏视频输出 · GNOME": "Front Display Video Output · GNOME",
    "关闭前屏显示": "Turn Off Front Display",
    "恢复前屏显示": "Restore Front Display",
    "关闭后画面消失（该面板背光仍会点亮），退出程序时自动恢复。仅适用于 GNOME / Wayland。": (
        "When turned off, the picture disappears (the panel backlight remains on) and is restored "
        "automatically on exit. GNOME / Wayland only."
    ),
    "前屏背光 · MSI Vision": "Front Backlight · MSI Vision",
    "休眠": "Sleep",
    "唤醒": "Wake",
    "休眠会将背光调至 0，保留视频输出。仪表盘开启时可触摸唤醒，恢复原亮度。": (
        "Sleep sets the backlight to 0 while keeping video output active. "
        "When the dashboard is open, touch to wake and restore the previous brightness."
    ),
    "显示中": "Running",
    "未打开 · 启动页": "Closed · Start Page",
    "休眠中": "Sleeping",
    "未连接 · {monitor}": "Disconnected · {monitor}",
    "未检测到显示器": "No display detected",
    "前屏显示：已开启": "Front Display: On",
    "前屏显示：已关闭": "Front Display: Off",
    "没有布局备份，请在系统显示设置中开启前屏": (
        "No layout backup; enable the front display in system display settings"
    ),
    "{status} · {page}": "{status} · {page}",

    # ---------------------------------------------------------------- dashboard / widgets
    "MSI Center 副屏": "MSI Center Secondary Display",
    "显卡温度": "GPU Temp",
    "显卡负载": "GPU Load",
    "网络": "Network",
    "风扇 / 功耗": "Fan / Power",
    "概览": "Overview",
    "趋势 · 最近 3 分钟": "Trends · Last 3 Minutes",
    "网络下行": "Network Download",
    "运行 --": "Uptime --",
    "进程 --": "Processes --",
    "负载 --": "Load --",
    "趋势": "Trends",
    "{freq:.1f} GHz · 负载 {load:.1f}": "{freq:.1f} GHz · load {load:.1f}",
    "显存 {used:.1f} / {total:.1f} GB": "VRAM {used:.1f} / {total:.1f} GB",
    "未检测到 NVIDIA 显卡": "No NVIDIA GPU detected",
    "{name} 转速": "{name} speed",
    "GPU 风扇占空比": "GPU fan duty",
    "未检测到风扇（可加载 nct6775 模块）": "No fans detected (load the nct6775 module)",
    "运行 {time}": "Uptime {time}",
    "进程 {count}": "Processes {count}",
    "负载 {a:.1f} / {b:.1f} / {c:.1f}": "Load {a:.1f} / {b:.1f} / {c:.1f}",
    "选择颜色": "Choose Color",
    "打开": "Open",
    "实时趋势": "Live Trends",
    "时钟": "Clock",
    "显示器 {n}": "Display {n}",
    " · 竖屏": " · Portrait",

    # ---------------------------------------------------------------- backlight / panel / display power
    " · 不支持亮度": " · brightness unsupported",
    "DDC 总线未打开": "DDC bus is not open",
    "无法解析亮度应答：{reply}": "Cannot parse brightness response: {reply}",
    " · 不支持 DDC 亮度": " · DDC brightness unsupported",
    "{name} · i2c-{bus} 不支持 DDC 亮度": "{name} · i2c-{bus} does not support DDC brightness",
    "DDC 通信失败：{error}": "DDC communication failed: {error}",
    "未检测到可读取 EDID 的显示器": "No display with readable EDID detected",
    "上次选择的显示器已断开，请重新选择": (
        "The previously selected display is disconnected; please select again"
    ),
    "所选显示器不支持 DDC 亮度": "The selected display does not support DDC brightness",
    "打开 i2c-{bus} 失败：{error}": "Failed to open i2c-{bus}: {error}",
    "打开 DDC 失败：{error}": "Failed to open DDC: {error}",
    "该显示器不支持 DDC 亮度": "This display does not support DDC brightness",
    "当前显示器不支持 DDC 亮度": "The current display does not support DDC brightness",
    "亮度必须在 0 到 100 之间": "Brightness must be between 0 and 100",
    "EC 回读超出 0 到 255 范围": "EC readback out of 0–255 range",
    "正在检测前屏背光…": "Detecting front-panel backlight…",
    "读取前屏背光失败，{error}": "Failed to read front-panel backlight: {error}",
    "模拟前屏 · 不写硬件": "Simulated front panel · hardware not written",
    "nct6683 未绑定前屏控制器，请检查内核日志和 MS-B921 背光扩展": (
        "nct6683 is not bound to the front-panel controller; "
        "check kernel logs and the MS-B921 backlight extension"
    ),
    "nct6683 未绑定前屏控制器，请安装 MS-B921 背光扩展并重启": (
        "nct6683 is not bound to the front-panel controller; "
        "install the MS-B921 backlight extension and reboot"
    ),
    "MS-B921 背光节点未注册，EC 客户 ID 0x{customer:04X}，请检查驱动日志": (
        "MS-B921 backlight node not registered (EC customer ID 0x{customer:04X}); "
        "check driver logs"
    ),
    "前屏扩展已加载，未匹配到 MS-B921 的 NCT6687 控制器": (
        "Front-panel extension is loaded, but no MS-B921 NCT6687 controller matched"
    ),
    "未找到 MS-B921 背光节点，请安装 nct6683 前屏扩展": (
        "MS-B921 backlight node not found; install the nct6683 front-panel extension"
    ),
    "检测到多个前屏节点，已停止写入": "Multiple front-panel nodes detected; writes stopped",
    "NCT6687D · EC 0x0D06 · 回读 {raw}/255": "NCT6687D · EC 0x0D06 · readback {raw}/255",
    " · 只读，请检查 msi-panel 组权限": " · read-only; check msi-panel group permissions",
    "期望 {expected}，回读 {actual}": "Expected {expected}, read back {actual}",
    "前屏亮度写入或回读失败，{error}": "Front-panel brightness write or readback failed: {error}",
    "测试 {before} → {target}，{status}": "Test {before} → {target}, {status}",
    "MSI Vision 前屏背光 · MS-B921": "MSI Vision Front Backlight · MS-B921",
    "set 需要 0 到 100 之间的整数": "set requires an integer between 0 and 100",
    "仅 set 接受亮度参数": "Only set accepts a brightness argument",
    "无法连接 GNOME DisplayConfig：{error}": "Cannot connect to GNOME DisplayConfig: {error}",
    "无法读取 GNOME 显示配置，请检查桌面会话": (
        "Cannot read GNOME display configuration; check the desktop session"
    ),
    "无法唯一识别 MSI Vision 前屏": "Cannot uniquely identify the MSI Vision front display",
    "未检测到输出 {connector}": "Output {connector} not detected",
    "应用显示配置失败：{error}": "Failed to apply display configuration: {error}",
    "找不到输出 {connector}": "Output {connector} not found",
    "拒绝执行：会关闭所有显示器": "Refusing to run: this would turn off all displays",
    "备份与目标显示器不匹配": "Backup does not match the target display",
    "备份已失效（显示器不在了）": "Backup is no longer valid (display is gone)",
    "未检测到 {connector}": "{connector} not detected",
    "无法读取显示状态：{error}": "Cannot read display status: {error}",
    "（未检测到显示器）": "(No displays detected)",

    # ---------------------------------------------------------------- CLI / logs
    "未找到副屏，请先通过 --page display 指定显示器": (
        "Secondary display not found; select one via --page display first"
    ),
    "窗口没有内容": "Window has no content",
    "无法生成渲染节点": "Unable to create render node",
    "窗口渲染器不可用": "Window renderer unavailable",
    "已保存界面截图：{path} ({width}x{height})": "Saved UI screenshot: {path} ({width}x{height})",
    "截图失败：{error}": "Screenshot failed: {error}",
    "MSI 机箱灯效 + 副屏仪表盘控制器": "MSI case lighting + secondary display dashboard controller",
    "模拟灯控、风扇和前屏背光": "Simulate lighting, fans, and front-panel backlight",
    "仅全屏显示副屏仪表盘（适合开机自启）": (
        "Show only the full-screen secondary display dashboard (for autostart)"
    ),
    "启动后立即打开副屏仪表盘": "Open the secondary display dashboard immediately after startup",
    "仪表盘以窗口方式显示（调试用，不占满全屏）": (
        "Show the dashboard in a window (debugging, not fullscreen)"
    ),
    "启动时打开的功能页（默认性能概览）": "Startup page (default: Performance Overview)",
    "启动后把主界面保存为 PNG 并退出（自检用）": (
        "Save the main window to PNG and exit (self-check)"
    ),
    "输出调试日志": "Enable debug logging",

    # ---------------------------------------------------------------- 托盘 / 自启
    "启动时只驻留状态栏，不打开主窗口（适合开机自启）": (
        "Start in the status bar without opening the main window (for autostart)"
    ),
    "打开主界面": "Open Main Window",
    "退出 MSI Control": "Quit MSI Control",
    "无法创建状态栏图标：{error}": "Unable to create status bar icon: {error}",
    "未找到状态栏托盘服务，已打开主窗口": (
        "Status bar tray service not found; opened the main window instead"
    ),
}
