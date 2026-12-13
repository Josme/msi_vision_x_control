# MSI Control

面向 **MSI MEG Z890 Vision X AI 2nd（MS-B921）** 这类带 Mystic Light 灯控与前置触摸副屏的整机的
图形化控制器：一个窗口同时管理 **机箱灯光** 与 **副屏仪表盘**。

```
┌──────────────── 控制窗口 ────────────────┐        ┌───── 副屏 1080×1920 ─────┐
│ 灯光 │ 副屏                              │        │ 23:17                    │
│                                          │        │ 12月2日 · 周三            │
│ ● 已连接 OpenRGB（协议 v3）               │        │      ╭───────╮           │
│ [主色][副色] 效果 常亮/呼吸/彩虹/温度联动  │  ───▶  │      │  52°C │  CPU 温度 │
│ [████████░░] 亮度 70%                    │        │      ╰───────╯           │
│ 分区：JARGB_V2_1 · EZ Debug · PCH …      │        │ CPU 33% │ 内存 36%        │
│ [应用灯效] [关闭灯光] [保存到设备]         │        │ GPU 50°C│ GPU 59%         │
└──────────────────────────────────────────┘        │ 网络    │ 风扇 / 功耗      │
                                                    └──────────────────────────┘
```

## 特性

**灯光**

- **内置 MSI 直连后端**：直接通过 `hidraw` 驱动 1462:921b（Nuvoton MCU，761 字节协议），
  不依赖 OpenRGB 是否支持该设备；只发 HID feature report，不碰 SMBus
- 同时接入 OpenRGB 能识别的设备（键盘/内存等），界面上用「控制设备」下拉框切换
- 设备 / 模式 / 分区自动枚举：区域改色、亮度、速度、逐灯珠下发
- 软件灯效：常亮、呼吸、彩虹流转、波浪、双色渐变、**温度联动**（按 CPU 温度渐变）、关闭
- 设备固件内置模式一键切换，并可「保存到设备」断电保持
- OpenRGB 掉线自动重连；无硬件时可用 `--simulate` 虚拟设备预览

**副屏**

- 竖屏全屏仪表盘：时间日期、CPU 温度大环、CPU/内存/GPU/网络/风扇功耗瓷砖
- 第二页趋势图：CPU 温度、GPU 负载、网络下行（3 分钟历史）
- 触摸交互：左右滑动切页、点底部圆点切页、Esc 退出
- 显示器自动挑选（优先竖屏副屏），也可手动指定
- **显示器亮度调节**：枚举 DDC/CI（MCCS VCP 0x10）显示器，可切换目标并调亮度
  （默认选中 34 寸主屏 W3408SQK；前面的 MSI Vision 小屏不支持该协议）
- **前屏电源**：一键关闭/恢复前屏显示（GNOME/Wayland，退出程序时自动恢复）
- 深色渐变主题 + 可配置主题色

## 快速开始

```bash
cd ~/code/msi_control
./install.sh                # 不要用 sudo：脚本会按需自行提权

msi-control                 # 打开控制台（6742 未监听时会自动拉起 openrgb --server）
msi-control --kiosk         # 只全屏显示副屏仪表盘（适合开机自启）
```

机箱灯控已内置直连（hidraw），**OpenRGB 是可选的**，只用于键盘/内存等额外设备。
`install.sh` 仍会尝试安装 OpenRGB：已安装 → apt 源 → **国内 Ubuntu 镜像里的 .deb**
（gitlab/github 被墙时也能装）→ GitLab AppImage；失败也不影响机箱灯光。

网络完全不可用时，可在能上网的机器下载 `OpenRGB.AppImage` 后拷贝过来：

```bash
./install.sh --openrgb-appimage ~/Downloads/OpenRGB_*.AppImage
```

无硬件 / 未装 OpenRGB 时先看界面：

```bash
msi-control --simulate
```

其它参数：

| 参数 | 说明 |
| --- | --- |
| `--simulate` | 使用内置虚拟设备（MSI 主板 + 内存） |
| `--kiosk` | 只启动副屏全屏仪表盘 |
| `--dashboard` | 启动主窗口并立即打开副屏 |
| `--windowed` | 仪表盘用窗口显示（调试，不占满全屏） |
| `--screenshot PATH` | 渲染界面为 PNG 后退出（自检用） |
| `--debug` | 输出调试日志 |

单独重新下载 OpenRGB 依赖（排查安装问题时）：

```bash
python3 tools/fetch_openrgb.py ./openrgb-debs
sudo apt-get install -y --no-install-recommends ./openrgb-debs/*.deb
```

## 灯效说明

| 效果 | 说明 | 依赖 |
| --- | --- | --- |
| 常亮 | 主色铺满所有灯珠 | Direct 模式 |
| 呼吸 | 主色/副色混合的亮度起伏 | Direct 模式 |
| 彩虹流转 | 色相沿灯珠 + 时间滚动 | Direct 模式 |
| 波浪 | 色相沿灯珠反向推移 | Direct 模式 |
| 双色渐变 | 主色↔副色往返渐变 | Direct 模式 |
| 温度联动 | 冷色→暖色随 CPU 温度变化，高温脉动 | Direct 模式 + coretemp |
| 关闭灯光 | 全黑 | Direct 模式 |

这些效果由本程序以约 20 FPS 计算并逐灯珠下发；关闭程序后设备会回到最后下发的颜色。
若要「关掉程序也保持灯效」，请使用「设备内置模式」并点击「保存到设备」。

## 架构

```
msi_control/
├── lighting/
│   ├── protocol.py   # OpenRGB SDK 编解码（协议 0~3 子集，兼容 v6 服务器）
│   ├── client.py     # 线程安全的 TCP 客户端（协商版本 / 枚举 / 写入）
│   ├── msi761.py     # 1462:921b 直连（HID feature report，761 字节协议）
│   ├── hybrid.py     # 组合后端：MSI 直连 + OpenRGB，按设备路由
│   ├── effects.py    # 灯效帧计算 + EffectRunner 推送线程
│   └── service.py    # 后台工作线程：连接、重连、命令队列、状态快照
├── stats.py          # 指标采集（psutil + nvidia-smi），后台线程
└── ui/
    ├── window.py     # 主控制窗口（灯光 / 副屏）
    ├── dashboard.py  # 副屏全屏仪表盘
    ├── widgets.py    # 环型仪表、折线图、灯珠预览等（Gsk 原生绘制）
    └── style.py      # CSS 主题
```

设计要点：

- **界面永不阻塞**：所有网络与子进程调用都在工作线程，UI 只轮询不可变状态快照。
- **协议版本固定协商到 3**：可拿到亮度字段，同时避开 v4+ 的 segments / zone_flags 与 v6 的 ACK，
  解析路径最短、兼容性最好。协议 0 的旧服务器也能自动降级。
- **写操作只发不收**：协议 <6 的服务器不回应写包，因此 `UPDATELEDS`/`UPDATEMODE` 采用单向发送。
- **不依赖 pycairo**：自绘控件使用 GTK4 原生 `Gsk.Snapshot`，只需 `python3-gi` 即可渲染。

## 配置

`~/.config/msi-control/config.json`：

```json
{
  "host": "127.0.0.1",
  "port": 6742,
  "color": "#FF3B6B",
  "color2": "#00E5FF",
  "brightness": 70,
  "effect": "static",
  "effect_speed": 1.0,
  "dashboard_monitor": "",
  "backlight_bus": 16,
  "dashboard_interval": 1.0,
  "auto_start_dashboard": false,
  "auto_start_server": true,
  "use_direct_msi": true,
  "msi_zone_leds": [60, 60, 60, 8],
  "accent": "#39D0FF"
}
```

`msi_zone_leds` 对应 JARGB 1/2/3 与 JAF 四个通道的灯珠数量，影响彩虹/波浪等
渐变效果的有效灯珠数（未配置的槽位始终发黑色）。

`backlight_bus` 是在「显示器亮度」中选中的 DDC 总线（`-1` 为自动探测；本机 34 寸主屏为 `16`）。

## 测试

```bash
python3 -m pytest tests -q
```

测试包含一个**独立实现的 OpenRGB 协议 3 模拟服务器**（`tests/mock_server.py`，用手工 `struct`
拼包，不复用被测编码器），覆盖设备解析、分区/整机写色、`UPDATEMODE` 完整模式回传、
协议 0 降级、灯效帧计算以及模拟服务流程。

## 常见问题

**OpenRGB 没有列出 MYSTIC LIGHT 设备？**

这不再影响使用：本程序已内置 `1462:921b` 的直连后端，只要 USB 上有设备就
能控制机箱灯光，OpenRGB 完全可不安装。

原理：该设备的 HID feature report 为 `0x50=289`、`0x51=726` 字节，对应 761 字节
Mystic Light 协议，程序直接下发：

- 配置包 `0x50`（290 字节，18 行 × 16 字节）
- 灯效包 `0x51`（727 字节 = 7 字节头 + 240×RGB），四通道头部分别为
  JARGB1 `04/00`、JARGB2 `04/01`、JARGB3 `04/02`、JAF `08/00`

OpenRGB 上游仍未注册该 PID，所以 `openrgb -l` 里看不到它，属正常现象。

若直连报权限错误：

```bash
./install.sh                                   # 安装 udev 规则（幂等）
sudo udevadm control --reload-rules && sudo udevadm trigger
```

单独验证通道映射：

```bash
python3 tools/msi761.py info
python3 tools/msi761.py zone jargb1 --color FF0000 --hold 5
```

**启动时提示 `Connection attempt failed` / `Failed to read i2c device PCI device ID`？**

两句都是正常提示，不是故障：

- `Connection attempt failed`：OpenRGB 启动时会先尝试连接本地 SDK 服务（6742 端口），
  没有服务时回退到本地设备检测；加 `--noautoconnect` 可消除该提示。
- `Failed to read i2c device PCI device ID`：OpenRGB 枚举 SMBus 适配器时的告警，
  属已知噪声，与 USB 灯控无关；可用 `--loglevel error` 减少输出。

本程序默认在 6742 端口未监听时自动执行 `openrgb --server --noautoconnect`，退出时
关闭自己拉起的服务（若你已用 systemd 常驻，则直接复用，不会重复启动）。

**灯效页显示「没有可用的 Direct 模式」？**
说明该设备固件没有逐灯珠模式，此时仍可使用「设备内置模式」与分区颜色（部分板型支持）。

**风扇转速一直是 `--`？**
MSI 主板的 Super I/O 需要 `nct6775` 驱动：

```bash
sudo modprobe nct6775
echo nct6775 | sudo tee /etc/modules-load.d/nct6775.conf
```

GPU 风扇在 `nvidia-smi` 中只有占空比（%），仪表盘会据此显示百分比而不是 RPM。

**副屏全屏跑到主屏了？**
Wayland 下由合成器决定输出位置。请在「副屏」页手动选择目标显示器；确保副屏处于「扩展」而非「镜像」。

**「显示器亮度」显示某块屏不支持 / 调不了？**

程序用 EDID 枚举显示输出，并探测 MCCS 亮度（`VCP 0x10`）。本机实测：

| 输出 | EDID | 亮度 |
| --- | --- | --- |
| `/dev/i2c-16` | W3408SQK（34 寸主屏） | ✅ 支持 |
| `/dev/i2c-11` | MSI Vision（前面板小屏） | ❌ 不应答 DDC/CI |

因此前屏背光无法通过 DDC 调节（Windows 侧也是同样情况）。需要访问 i2c 总线：

```bash
ls -l /dev/i2c-*          # 需要当前用户可读写（通常由 uaccess/ACL 提供）
./install.sh              # 会把用户加入 i2c 组（需重新登录）
```

手动确认枚举结果：

```bash
python3 - <<'PY'
from msi_control.backlight import enumerate_displays
for d in enumerate_displays():
    print(d.bus, d.name, d.supports_brightness, d.current, d.maximum)
PY
```

**开机自启的仪表盘没有数据？**
`--kiosk` 模式同样会启动指标采集与灯光服务；若某些指标为空，检查 `nvidia-smi` 与 `coretemp` 是否可用。

**能关闭前屏（副屏）显示 / 背光吗？**

- **显示**：可以。「副屏」页的「前屏电源 → 关闭前屏显示」会把 DP-1 输出移除，
  内核 connector 进入 `DPMS=Off`、`enabled=disabled`，画面消失；退出程序会自动恢复。
  命令行等价：`python3 tools/panel_power.py off|on|status`。
- **背光**：目前**关不掉**。该面板不支持 DDC/CI（VCP 0x10/0xD6 全部 NAK），
  DPMS Off 也不会熄灭背光（实测背光仍亮）。

Windows 侧 MSI HMI 使用私有 8 字节命令 `05 03 01 08 01 00 04 <亮度>` 经 MSI 服务下发；
本机 Linux 上既没有对应通道（所有 HID 描述符里都没有它需要的 report），
触摸屏 feature `0x06` 可写但无效、读取超时，output `0x03` 直接被拒（EPROTO）。
如需继续，最可靠的是在 Windows 上用 USBPcap 抓一次调亮度报文。

## 已知限制

- 仅面向 Linux（GTK4 + psutil + hwmon），未适配 Windows。
- 软件灯效关闭程序后不保持（颜色会停留在最后一帧）。
- OpenRGB 上游仍不认识 `1462:921b`，因此该设备只能通过本程序的直连后端控制；
  若同时用其它工具（或未来支持该 PID 的 OpenRGB）操作同一设备，可能互相覆盖。
- JAF 通道默认按 8 颗灯珠处理，可在 `msi_zone_leds` 中调整。
- 亮度调节依赖显示器支持 MCCS；前面板 MSI Vision 小屏不支持，无法通过 DDC 调背光。
