"""OpenRGB SDK 协议编解码。

只依赖标准库，按 OpenRGBSDK.md 实现协议版本 0~3 的子集（兼容到 v6 的服务器）：
服务器会按客户端在 ``REQUEST_CONTROLLER_DATA`` 中声明的版本返回对应格式的数据，
因此固定协商到协议 3，既能拿到 brightness 字段，又避免 v4+ 的 segments /
zone_flags / ACK 等额外结构，解析最稳。

参考：https://github.com/CalcProgrammer1/OpenRGB/blob/master/Documentation/OpenRGBSDK.md
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from ..i18n import t

MAGIC = b"ORGB"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 6742

#: 本客户端支持的最高协议版本
MAX_PROTOCOL = 3

MAX_PACKET_SIZE = 64 * 1024 * 1024

# ---------------------------------------------------------------- 数据包 ID
PKT_CONTROLLER_COUNT = 0
PKT_CONTROLLER_DATA = 1
PKT_PROTOCOL_VERSION = 40
PKT_SET_CLIENT_NAME = 50
PKT_DEVICE_LIST_UPDATED = 100

PKT_RESIZE_ZONE = 1000
PKT_UPDATE_LEDS = 1050
PKT_UPDATE_ZONE_LEDS = 1051
PKT_UPDATE_SINGLE_LED = 1052

PKT_SET_CUSTOM_MODE = 1100
PKT_UPDATE_MODE = 1101
PKT_SAVE_MODE = 1102

# ---------------------------------------------------------------- 设备类型
DEVICE_TYPE_MOTHERBOARD = 0
DEVICE_TYPE_DRAM = 1
DEVICE_TYPE_GPU = 2
DEVICE_TYPE_COOLER = 3
DEVICE_TYPE_LEDSTRIP = 4
DEVICE_TYPE_KEYBOARD = 5
DEVICE_TYPE_MOUSE = 6
DEVICE_TYPE_UNKNOWN = -1

DEVICE_TYPE_NAMES = {
    DEVICE_TYPE_MOTHERBOARD: "主板",
    DEVICE_TYPE_DRAM: "内存",
    DEVICE_TYPE_GPU: "显卡",
    DEVICE_TYPE_COOLER: "散热器",
    DEVICE_TYPE_LEDSTRIP: "灯带",
    5: "键盘",
    6: "鼠标",
    7: "耳机",
    8: "键盘/鼠标",
    9: "机箱",
    10: "水冷",
    11: "灯板",
    12: "存储",
    13: "机箱内设备",
}

Color = tuple[int, int, int]


class ProtocolError(RuntimeError):
    """协议数据异常（长度不足 / 格式不符）。"""


def hex_to_rgb(value: str) -> Color:
    """``#RRGGBB`` -> (r, g, b)。非法输入回退为白色。"""
    text = (value or "").strip().lstrip("#")
    if len(text) == 8:
        text = text[:6]
    if len(text) != 6:
        return (255, 255, 255)
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except ValueError:
        return (255, 255, 255)


def rgb_to_hex(color: Color) -> str:
    r, g, b = (max(0, min(255, int(c))) for c in color)
    return f"#{r:02X}{g:02X}{b:02X}"


def scale_color(color: Color, factor: float) -> Color:
    """按亮度系数缩放颜色，factor 取值 0.0 ~ 1.0。"""
    f = max(0.0, min(1.0, factor))
    return (int(color[0] * f), int(color[1] * f), int(color[2] * f))


def blend(a: Color, b: Color, t: float) -> Color:
    t = max(0.0, min(1.0, t))
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


def hsv_to_rgb(h: float, s: float, v: float) -> Color:
    """h 取 0~1。"""
    h = h % 1.0
    i = int(h * 6.0)
    f = h * 6.0 - i
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    r, g, b = [
        (v, t, p),
        (q, v, p),
        (p, v, t),
        (p, q, v),
        (t, p, v),
        (v, p, q),
    ][i % 6]
    return (int(r * 255), int(g * 255), int(b * 255))


# ---------------------------------------------------------------- 序列化工具
class Reader:
    """带边界检查的字节流读取器。"""

    __slots__ = ("_data", "_pos")

    def __init__(self, data: bytes):
        self._data = data
        self._pos = 0

    @property
    def remaining(self) -> int:
        return len(self._data) - self._pos

    def take(self, size: int) -> bytes:
        if size < 0 or self._pos + size > len(self._data):
            raise ProtocolError(
                t(
                    "数据不足：需要 {needed} 字节，仅剩 {remaining} 字节",
                    needed=size,
                    remaining=self.remaining,
                )
            )
        chunk = self._data[self._pos : self._pos + size]
        self._pos += size
        return chunk

    def u8(self) -> int:
        return self.take(1)[0]

    def u16(self) -> int:
        return struct.unpack("<H", self.take(2))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def i32(self) -> int:
        return struct.unpack("<i", self.take(4))[0]

    def string(self) -> str:
        length = self.u16()
        if length == 0:
            return ""
        return self.take(length).rstrip(b"\x00").decode("utf-8", "replace")

    def color(self) -> Color:
        r, g, b, _unused = self.take(4)
        return (r, g, b)

    def colors(self) -> list[Color]:
        return [self.color() for _ in range(self.u16())]


class Writer:
    """字节流写入器。"""

    __slots__ = ("_buf",)

    def __init__(self) -> None:
        self._buf = bytearray()

    def raw(self, data: bytes) -> "Writer":
        self._buf += data
        return self

    def u16(self, value: int) -> "Writer":
        self._buf += struct.pack("<H", int(value) & 0xFFFF)
        return self

    def u32(self, value: int) -> "Writer":
        self._buf += struct.pack("<I", int(value) & 0xFFFFFFFF)
        return self

    def i32(self, value: int) -> "Writer":
        self._buf += struct.pack("<i", int(value))
        return self

    def string(self, value: str) -> "Writer":
        data = (value or "").encode("utf-8") + b"\x00"
        if len(data) > 0xFFFF:
            data = data[:0xFFFE] + b"\x00"
        self.u16(len(data))
        self._buf += data
        return self

    def color(self, color: Color) -> "Writer":
        r, g, b = (max(0, min(255, int(c))) for c in color)
        self._buf += bytes((r, g, b, 0))
        return self

    def colors(self, colors: list[Color]) -> "Writer":
        self.u16(len(colors))
        for color in colors:
            self.color(color)
        return self

    def getvalue(self) -> bytes:
        return bytes(self._buf)

    def __len__(self) -> int:
        return len(self._buf)


def make_header(device_id: int, packet_id: int, size: int) -> bytes:
    return MAGIC + struct.pack("<III", device_id, packet_id, size)


def with_size_prefix(body: bytes) -> bytes:
    """SDK 中大部分写操作要求首字段是「整包长度」。"""
    return struct.pack("<I", len(body) + 4) + body


# ---------------------------------------------------------------- 数据模型
@dataclass
class Mode:
    """RGBController::modes 的一项。

    flags / speed / brightness 等是设备能力与当前值，回写时必须原样带上，
    否则服务器侧 ``SetModeValuesFromMode`` 会丢掉对应参数。
    """

    name: str = ""
    value: int = 0
    flags: int = 0
    speed_min: int = 0
    speed_max: int = 0
    brightness_min: int = 0
    brightness_max: int = 0
    colors_min: int = 0
    colors_max: int = 0
    speed: int = 0
    brightness: int = 0
    direction: int = 0
    color_mode: int = 0
    colors: list[Color] = field(default_factory=list)

    # -- 能力判断：不依赖 magic flags 数值，用字段范围 + 名称做启发式 --
    @property
    def has_speed(self) -> bool:
        return self.speed_max > self.speed_min

    @property
    def has_brightness(self) -> bool:
        return self.brightness_max > self.brightness_min and self.brightness_max > 0

    @property
    def has_mode_colors(self) -> bool:
        return self.colors_max > 0

    @property
    def is_direct(self) -> bool:
        return "direct" in self.name.lower()


@dataclass
class Zone:
    name: str = ""
    type: int = 0
    leds_min: int = 0
    leds_max: int = 0
    leds_count: int = 0
    matrix_height: int = 0
    matrix_width: int = 0


@dataclass
class LED:
    name: str = ""
    value: int = 0


@dataclass
class Device:
    index: int = 0
    type: int = DEVICE_TYPE_UNKNOWN
    name: str = ""
    vendor: str = ""
    description: str = ""
    version: str = ""
    serial: str = ""
    location: str = ""
    modes: list[Mode] = field(default_factory=list)
    active_mode: int = 0
    zones: list[Zone] = field(default_factory=list)
    leds: list[LED] = field(default_factory=list)
    colors: list[Color] = field(default_factory=list)

    @property
    def type_name(self) -> str:
        return DEVICE_TYPE_NAMES.get(self.type, "设备")

    @property
    def led_count(self) -> int:
        return len(self.leds) or sum(z.leds_count for z in self.zones)

    @property
    def active(self) -> Mode | None:
        if 0 <= self.active_mode < len(self.modes):
            return self.modes[self.active_mode]
        return self.modes[0] if self.modes else None

    def direct_mode_index(self) -> int | None:
        """返回逐灯珠可控（Direct）模式的下标。"""
        for idx, mode in enumerate(self.modes):
            if mode.is_direct:
                return idx
        # 没有显式 Direct 模式时，退化为「不带模式专属颜色」的模式
        for idx, mode in enumerate(self.modes):
            if not mode.has_mode_colors:
                return idx
        return None

    def zone_colors(self) -> list[Color]:
        """按区域展开的当前颜色（用于预览）。"""
        colors: list[Color] = []
        if self.leds and len(self.leds) == self.led_count:
            colors = [led_style_color(led) for led in self.leds]
        else:
            for zone in self.zones:
                colors.extend([(0, 0, 0)] * zone.leds_count)
        return colors


def led_style_color(led: LED) -> Color:
    """LED.value 是内部形式的 RGBColor，按 0xAARRGGBB 存储。"""
    value = led.value
    return ((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)


# ---------------------------------------------------------------- 解析
def _parse_mode(reader: Reader, protocol: int) -> Mode:
    mode = Mode(name=reader.string())
    mode.value = reader.i32() if protocol < 6 else 0
    mode.flags = reader.u32()
    mode.speed_min = reader.u32()
    mode.speed_max = reader.u32()
    if protocol >= 3:
        mode.brightness_min = reader.u32()
        mode.brightness_max = reader.u32()
    mode.colors_min = reader.u32()
    mode.colors_max = reader.u32()
    mode.speed = reader.u32()
    mode.brightness = reader.u32() if protocol >= 3 else 0
    mode.direction = reader.u32()
    mode.color_mode = reader.u32()
    mode.colors = reader.colors()
    return mode


def _parse_zone(reader: Reader, protocol: int) -> Zone:
    zone = Zone(name=reader.string())
    zone.type = reader.i32()
    zone.leds_min = reader.u32()
    zone.leds_max = reader.u32()
    zone.leds_count = reader.u32()

    matrix_len = reader.u16()
    if matrix_len:
        start = reader.remaining
        zone.matrix_height = reader.u32()
        zone.matrix_width = reader.u32()
        cells = zone.matrix_height * zone.matrix_width
        reader.take(min(cells * 4, reader.remaining))
        consumed = start - reader.remaining
        if consumed < matrix_len:
            reader.take(min(matrix_len - consumed, reader.remaining))

    if protocol >= 4:
        for _ in range(reader.u16()):
            reader.string()   # segment name
            reader.i32()      # segment type
            reader.u32()      # start idx
            reader.u32()      # leds count
    if protocol >= 5:
        reader.u32()          # zone flags
    if protocol >= 6:
        reader.i32()          # zone active mode
        for _ in range(reader.u16()):
            _parse_mode(reader, protocol)
        reader.string()       # zone display name
    return zone


def parse_device(device_id: int, payload: bytes, protocol: int) -> Device:
    """解析 ``REQUEST_CONTROLLER_DATA`` 的应答。"""
    reader = Reader(payload)
    if reader.remaining < 4:
        raise ProtocolError(t("控制器数据为空"))
    data_size = reader.u32()
    if data_size < 4 or data_size > len(payload):
        # 服务器偶尔会把 data_size 算成「不含自身」，做一下兼容
        data_size = len(payload)
    reader = Reader(payload[:data_size])
    reader.u32()

    device = Device(index=device_id)
    device.type = reader.i32()
    device.name = reader.string()
    if protocol >= 1:
        device.vendor = reader.string()
    device.description = reader.string()
    device.version = reader.string()
    device.serial = reader.string()
    device.location = reader.string()

    # Device Data 中 active_mode 位于 modes 之前；顺序写反会让后续整段错位。
    num_modes = reader.u16()
    device.active_mode = reader.i32()
    device.modes = [_parse_mode(reader, protocol) for _ in range(num_modes)]
    device.zones = [_parse_zone(reader, protocol) for _ in range(reader.u16())]

    for _ in range(reader.u16()):
        led = LED(name=reader.string())
        led.value = reader.u32() if protocol < 6 else 0
        device.leds.append(led)

    device.colors = reader.colors()

    # 协议 5+ 的附加字段，解析失败不影响主体
    if protocol >= 5 and reader.remaining >= 6:
        try:
            for _ in range(reader.u16()):
                reader.string()
            reader.u32()
        except ProtocolError:
            pass
    return device


# ---------------------------------------------------------------- 编码
def encode_mode(mode: Mode, protocol: int) -> bytes:
    writer = Writer()
    writer.string(mode.name)
    if protocol < 6:
        writer.i32(mode.value)
    writer.u32(mode.flags)
    writer.u32(mode.speed_min)
    writer.u32(mode.speed_max)
    if protocol >= 3:
        writer.u32(mode.brightness_min)
        writer.u32(mode.brightness_max)
    writer.u32(mode.colors_min)
    writer.u32(mode.colors_max)
    writer.u32(mode.speed)
    if protocol >= 3:
        writer.u32(mode.brightness)
    writer.u32(mode.direction)
    writer.u32(mode.color_mode)
    writer.colors(mode.colors)
    return writer.getvalue()


def payload_update_mode(mode_index: int, mode: Mode, protocol: int) -> bytes:
    body = Writer().i32(mode_index).raw(encode_mode(mode, protocol)).getvalue()
    return with_size_prefix(body)


def payload_update_leds(colors: list[Color]) -> bytes:
    return with_size_prefix(Writer().colors(colors).getvalue())


def payload_update_zone_leds(zone_index: int, colors: list[Color]) -> bytes:
    body = Writer().u32(zone_index).colors(colors).getvalue()
    return with_size_prefix(body)


def payload_update_single_led(led_index: int, color: Color) -> bytes:
    return Writer().i32(led_index).color(color).getvalue()


def led_count_of(device: Device) -> int:
    return len(device.leds) or sum(zone.leds_count for zone in device.zones)
