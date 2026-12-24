"""MSI Control —— 机箱灯效 + 风扇控制 + 副屏仪表盘控制器。

面向 MSI MEG Z890 Vision X AI 2nd（MS-B921）这类带 Mystic Light 灯控
和前置触摸副屏的整机：

* 灯光：通过 OpenRGB SDK 协议控制 Mystic Light 设备（模式/颜色/亮度/逐灯珠）。
* 风扇：通过 Linux hwmon（nct6775 / nct6683 / IT87）读取转速；
  驱动暴露可写 PWM 时执行自定义曲线。
* 副屏：在副屏上全屏显示系统监控仪表盘（CPU/GPU/内存/网络/风扇）。
"""

__version__ = "2.0.0"
APP_ID = "io.github.msi_control.MsiControl"
APP_NAME = "MSI Control"

__all__ = ["__version__", "APP_ID", "APP_NAME"]
