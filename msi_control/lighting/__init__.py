"""灯光子包：OpenRGB 协议、客户端、效果引擎与后台服务。"""

from .client import OpenRGBClient, OpenRGBError
from .protocol import Color, Device, Mode, Zone, hex_to_rgb, rgb_to_hex

__all__ = [
    "Color",
    "Device",
    "Mode",
    "Zone",
    "OpenRGBClient",
    "OpenRGBError",
    "hex_to_rgb",
    "rgb_to_hex",
]
