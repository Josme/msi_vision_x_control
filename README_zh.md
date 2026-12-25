# MSI Control

[English](README.md) | 简体中文

面向 **MSI MEG Z890 Vision X AI 2nd（MS-B921）** 这类带 Mystic Light 灯控、
前置触摸副屏的主机，在 **Ubuntu 24.04** 上实现的 **MSI Center 风格**控制程序。

界面参考 Windows 版 MSI Center 2.0：顶部「性能概览 / 功能 / 设置」导航、
炫光灯效网格、酷冷指南风扇卡片，以及 AI HMI 副屏预览。功能上补上了
**主板风扇监控与曲线编辑**；风扇写入是否可用取决于内核驱动（见下文）。

```
┌────────────────────────────────────────────────────────────────────┐
│  MSI Center                                               —  □  ×  │
├────────────────────────────────────────────────────────────────────┤
│        性能概览          功能          设置            ▦   ⚙   ●    │
│  ───────────────                                                   │
├────────────────────────────────────────────────────────────────────┤
│  功能                                                              │
│  ┌────────────────┐ ┌────────────────┐ ┌────────────────┐         │
│  │  炫光灯效       │ │  酷冷指南       │ │  AI HMI 副屏    │         │
│  │  Mystic Light  │ │  Cooling Wizard│ │  Vision X      │         │
│  │  打开 →        │ │  打开 →        │ │  打开 →        │         │
│  └────────────────┘ └────────────────┘ └────────────────┘         │
│                                                                    │
│  炫光灯效：灯效网格 + 颜色 / 亮度 / 速度 + 分区颜色                 │
│  酷冷指南：CPU / 水泵 / 系统风扇转速 + 可拖拽曲线 + 静音/平衡/性能   │
│  性能概览：CPU/GPU 大环、温度、显卡信息、内存、系统盘、风扇转速       │
└────────────────────────────────────────────────────────────────────┘
```

## 特性

**灯光（Mystic Light）**

- **内置 MSI 直连后端**：通过 `hidraw` 驱动 `1462:921b`（Nuvoton MCU，761 字节协议），
  不依赖 OpenRGB 是否支持该设备；只发 HID feature report，不碰 SMBus。
- 同时接入 OpenRGB 能识别的设备（键盘/内存等），用「控制设备」卡片切换。
- 软件灯效：关闭、长亮、呼吸、彩虹、水波、双色渐变、**CPU 温度联动**。
- 分区颜色、亮度、速度、设备固件内置模式、保存到设备。
- 3 个灯光配置文件（配置 1/2/3），切换时自动保存/恢复当前参数。
- 灯光总开关、实时灯珠预览、设备掉线自动重连；无硬件可用 `--simulate`。

**风扇（MSI Center 的「酷冷指南」）**

- 通过 Linux `hwmon` 读取 **CPU 风扇 / 水泵 / 系统风扇** 的转速和温度，
  支持 `nct6775`、`nct6683`、IT87 等常见 Super I/O。
- **先说明驱动现状**：本机同代 MSI Z890 使用 **NCT6687D-R**，Ubuntu 24.04
  默认 `nct6683` 驱动只提供只读监控，**不能写 PWM**；详见
  [风扇控制说明](#风扇控制说明)。界面会自动降级为只读并显示原因。
- 在驱动支持写 PWM 的内核上，提供两种模式：
  - **跟随 MSI Center 模式**：程序接管 PWM，按自定义曲线实时调速；
  - **BIOS 模式**：恢复主板固件自动控制（默认，最安全）。
- 每条风扇可独立选择温度来源（CPU 封装、CPU 脚座、PECI、系统温度、MOS、PCH……），
  独立启用/停用曲线；水泵默认使用更保守的高转速曲线。
- 预设曲线：静音 / 平衡 / 性能 / 全速；曲线图支持拖动节点、双击添加、右键删除。
- 5 个风扇配置文件，可为不同使用场景保存不同曲线。
- 退出程序时自动恢复 BIOS 自动模式；写入失败会暂停控制并提示权限解决方法。
- 默认**不接管风扇**，首次需要手动点「跟随 MSI Center 模式」。
- 驱动只读时仍可查看 RPM/PWM，`--simulate` 可完整预览曲线界面。

**副屏（AI HMI / Vision X Display）**

- 竖屏全屏仪表盘：时间日期、CPU 温度大环、CPU/内存/GPU/网络/风扇瓷砖。
- 第二页趋势图：CPU 温度、GPU 负载、网络下行（3 分钟历史）。
- 触摸交互：左右滑动切页、点底部圆点切页、Esc 退出。
- 设置页带 **9:16 实时预览**、显示器选择、刷新间隔、主题色。
- **显示器亮度**：DDC/CI（MCCS VCP 0x10）调光；前置 MSI Vision 小屏通常不支持。
- **前屏背光**：MS-B921 专用 NCT6687D 驱动扩展，支持亮度、休眠与唤醒。详见[安装与验证](#ms-b921-前屏背光)。
- **前屏视频输出**：通过 GNOME 单独关闭和恢复视频输出。

**界面**

- 仿 MSI Center 2.0：纯黑标题栏、顶部渐变下划线导航、暗色卡片、品牌红 `#eb2c43`。
- 设置页支持简体中文 / English 界面语言切换，切换后立即生效并保存到 `config.json`。
- 性能概览：大环 + 指标卡 + 硬件信息 + 风扇转速列表。
- 所有网络/sysfs/DDC 操作都在后台线程，界面只读不可变状态快照，不会卡死。

## 快速开始

```bash
cd ~/code/msi_vision_x_control
./install.sh                # 不要用 sudo：脚本会按需自行提权

msi-control                 # 打开 MSI Center 风格控制台
msi-control --simulate      # 无硬件时预览灯光/风扇界面（虚拟 5 路风扇）
msi-control --page fan      # 直接打开「酷冷指南」
msi-control --kiosk         # 只全屏显示副屏仪表盘（适合开机自启）
msi-control --tray          # 只驻留状态栏，点击图标再打开主界面（默认自启方式）
```

`install.sh` 会完成：

1. 安装 `python3-psutil`（如缺失）；
2. 安装 OpenRGB（可选，失败不影响机箱灯光直连）；
3. 安装 `1462:921b` 的 udev 规则；
4. 尝试加载 `nct6775` / `nct6683` 模块，创建 `msi-fan` 组，
   安装风扇权限脚本和 udev 规则（权限只解决文件权限，不改变驱动是否支持写 PWM）；
5. 生成 `msi-control` 命令和桌面入口；
6. 设置开机自启：登录后以 `--tray` 模式驻留状态栏，点击状态栏图标打开主界面
   （`--no-autostart` 跳过；`--autostart` 改为开机全屏显示副屏仪表盘，
   此时状态栏图标仍可打开主界面）。

有托盘时左键点击状态栏图标可打开主界面，关闭主窗口会隐藏到状态栏而不是退出程序；
右键点击状态栏图标可选择「退出 MSI Control」。

风扇权限需要重新登录（让 `msi-fan` 组生效），或者重新运行一次 `./install.sh`：
安装脚本会用 `setfacl` 给当前用户临时授权。

**Ubuntu 24.04 默认内核的风扇限制**：NCT6687D-R 通常只能读转速，
`pwmN` 是只读的，且没有 `pwmN_enable`；因此「跟随 MSI Center 模式」会被禁用。
这不是权限问题，安装 udev 规则也无法解决。详见下方驱动说明。

其它参数：

| 参数 | 说明 |
| --- | --- |
| `--simulate` | 使用内置虚拟灯控设备（MSI 主板 + 内存） |
| `--kiosk` | 只启动副屏全屏仪表盘 |
| `--tray` | 启动时只驻留状态栏，不打开主窗口（安装脚本默认自启方式） |
| `--dashboard` | 启动主窗口并立即打开副屏 |
| `--windowed` | 仪表盘用窗口显示（调试，不占满全屏） |
| `--page PAGE` | 启动页：`overview` / `hub` / `lighting` / `fan` / `display` / `settings` |
| `--screenshot PATH` | 渲染界面为 PNG 后退出（自检用） |
| `--debug` | 输出调试日志 |

## 界面说明

### 性能概览

对应 MSI Center 的「性能概览」：左侧 CPU 温度大环、CPU 频率、CPU/GPU 负载环；
右侧 GPU 使用率、CPU 核心/脚座温度、显卡信息、内存、系统盘和风扇转速列表。

### 功能

对应 MSI Center 的「功能」页：炫光灯效、酷冷指南、AI HMI 副屏三张功能卡。
点击卡片进入对应设置；顶部「功能」页签可随时回到这里。

### 炫光灯效

参考 MSI Center 的灯效网格：

- 顶部：灯效总开关、3 个灯光配置文件；
- 设备卡片：主板 / 内存等灯控设备，点击切换；
- 灯效卡片：关闭、长亮、呼吸、彩虹、水波、双色渐变、CPU 温度；
- 右侧：主色 / 副色、8 个预设色、亮度、速度、设备内置模式；
- 底部：「应用 / 取消」，分区颜色点击色块立即下发。

### 酷冷指南

参考 MSI Center 的「酷冷指南」：

- 5 个配置文件页签；
- 「跟随 MSI Center 模式 / BIOS 模式」切换；
- CPU 风扇、水泵、系统风扇卡片，显示实时 RPM 与占空比；
- 所选风扇的温度来源、曲线启用开关，以及可拖拽曲线；
- 静音 / 平衡 / 性能 / 全速预设；
- 显卡风扇工具区域（Linux 下仅监控，详见「已知限制」）。

### AI HMI 副屏

运行 `python3 -m msi_control --page display`，在「目标显示器」中选择前屏，再点「打开仪表盘」。
自动模式优先选择 MSI Vision，其次选择唯一的竖屏。仅有一块横屏时需要手动指定，指定接口离线时不会改投其他屏幕。
单屏试用可运行 `python3 -m msi_control --simulate --page display --dashboard --windowed`。

- 未打开时左侧显示概览示例，打开后同步显示实际仪表盘。
- 点击「性能概览」「实时趋势」或「时钟」立即切页，并将其保存为下次启动页。
- 轮播间隔为 5 到 600 秒。滑动、点按底部圆点或使用左右方向键均可临时切页并重置计时。按 Esc 退出仪表盘。
- 可设置启动时自动打开、刷新间隔、主题色，也可操作支持 DDC/CI 的显示器亮度和前屏显示开关。

### 设置

包含灯光连接、风扇安全、权限、语言与关于。**界面语言** 下拉框可在简体中文与
English 之间切换，立即生效并保存到 `config.json` 的 `language` 字段。

## 风扇控制说明

### 先看结论：Ubuntu 24.04 默认内核「能读、不能写」

这台 **MEG Z890 Vision X AI 2nd（MS-B921）** 与同代 MSI Z890 一样，使用
**Nuvoton NCT6687D-R**（MSI 定制 EC，本机实测客户 ID 为 `0x029E`）。
Ubuntu 24.04 默认内核的 `nct6683` 驱动对它存在两个限制：

> 最终以 Ubuntu 下 `grep . /sys/class/hwmon/hwmon*/name` 的实际输出为准。
> 如果显示的是 `nct6799` / `nct6798` 等，则走 `nct6775` 路径，通常可写，
> 不受下面的 NCT6687D 限制。

1. **6.8 内核可能不自动识别**：6.8 只登记了 MSI `0x200` / `0x201`，
   没有 `0x20d` / `0x207`；需要 `force=1` 才能加载并做只读监控。
   6.14+ 的 HWE 内核已加入这两个 ID，通常能自动显示风扇；
2. **PWM 只读**：即使驱动绑定成功，MSI 板的 `pwmN` 也是 `0444`，
   而且没有 `pwmN_enable`；向它写 PWM 会得到 `EACCES/EPERM`。

针对 MSI NCT6687D-R 的风扇写入支持，是 2026 年 10 月之后才提交到
Linux hwmon 的补丁系列（`pwmN_enable` + manual mode + 风扇曲线读取），
**没有进入 Ubuntu 24.04 的 6.8 / 6.14 HWE 内核**。因此：

| 功能 | Ubuntu 24.04 默认内核 | 说明 |
| --- | --- | --- |
| 风扇转速 / 温度 | ⚠️ 6.8 需 `force=1`；6.14+ HWE 自动 | 只读监控 |
| 主板 PWM 曲线写入 | ❌ 不支持 | 需要带 MSI 补丁的新内核 |
| 灯光（HID / OpenRGB） | ✅ | 与本限制无关 |
| 副屏（DRM / DDC） | ✅ | 与本限制无关 |

程序会自动识别这种情况：酷冷指南显示 **「只读监控」**，禁用
「跟随 MSI Center 模式」，并在横幅里说明原因。`--simulate` 仍可完整预览
曲线编辑界面。

### 在 Ubuntu 上确认

先跑一遍只读检查脚本：

```bash
./tools/check_drivers.sh
```

也可以手动检查：

```bash
uname -r
sudo modprobe nct6683
sudo modprobe nct6683 force=1     # 若上一步没有生成 hwmon，再试这个
dmesg | grep -i nct6683
grep . /sys/class/hwmon/hwmon*/name
ls -l /sys/class/hwmon/hwmon*/pwm*
```

典型只读输出（说明不能写）：

```
-r--r--r--  ... pwm1
-r--r--r--  ... pwm11
# 没有 pwm1_enable / pwm11_enable
```

对 NCT6687，只有 `pwmN` 与 `pwmN_enable` 都可写且模式为 1 或 2 的通道才可调速。

### MS-B921 风扇与背光扩展（实验）

针对实测 EC 客户 ID 为 `0x029E` 的 MS-B921，Ubuntu 24.04 HWE `7.0.0` 可选用
`--fans` 代替 `--fetch`。它下载并校验固定提交的上游 `nct6683`，保留前屏背光，
使用上游的手动调速和恢复接口。`0x029E` 的支持仍属实验性。
不需要 `force=1`。安装前切回 BIOS 模式并退出控制台，确保没有其他风扇控制程序运行。

```bash
python3 tools/build_vision.py --fans
bash tools/install_vision.sh --sign-mok --prepared
```

上述命令适用于已注册 Ubuntu MOK 的系统，其他签名方式见[背光安装说明](#ms-b921-前屏背光)。
重启后先以普通用户只读检查：

```bash
python3 tools/fan_probe.py
python3 -m msi_control.panel status
cat /sys/module/nct6683/parameters/vision_fan_mask
```

默认风扇版只检查机型、芯片和端口匹配的 CPU 与机箱风扇。七点自动曲线支持 `0x40`（8 位占空比）
和本机实测的 `0xc0`（按 16 位目标转速解析）。后者要求控制器已锁定且校验完成、无错误或配置事务，
并保守地限定每个目标为 256 至 10000 RPM。两种曲线的温度和输出均不得递减。
自动转速曲线不映射为 PWM 曲线。手动模式单独控制占空比，不改写固件曲线，水泵 `pwm2` 保持只读。

`candidates` 是候选通道，`enabled` 是通过检查的通道，不代表已接管。实测样本对应 `0xe001`
（1、14、15、16）；`0` 表示继续使用 BIOS 控制。`probe` 是启动时的判定，`mode`、`points`
和 `now` 是当前只读采样。`mode` 表示未知模式，`wide` 表示 PWM 超过 255，`rpm-range` 表示转速越界，
`engine` 表示控制器未就绪，`invalid` 表示温度越界或曲线递减。诊断不会改变权限。

**本机实测**：14 号机箱风扇的占空比从 21% 调至 36%，3 秒后转速从 627 升至 972 RPM，
试转结束后确认恢复 BIOS 自动模式。用户也已确认 1 号 CPU 风扇和 15、16 号机箱风扇可调速。

「跟随 MSI Center 模式」会接管所有已启用曲线的可写通道。只想控制 14 号时，请先切回
「BIOS 模式」，在 1、15、16 号上分别关闭「启用此风扇曲线」，再开启全局控制。

可选复测：切回「BIOS 模式」并退出控制台和其他调速程序。确认系统空闲，目标风扇正在转动、
显示「自动」和「可手动」、`probe=ok` 且 `now=ok` 后，运行 `python3 tools/fan_probe.py --test 14`。
将 `14` 换成 `15` 或 `16` 可复测对应通道，确认恢复自动模式后再测下一路。
仅对 14、15、16 中指定的一路临时提高 15 个百分点，3 秒后检查占空比和转速，再尝试恢复并确认自动模式。
该操作会写硬件。没有明显提速或读数异常时不要开启全局控制；未确认恢复时请重启。

恢复仅背光版：运行 `bash tools/install_vision.sh --sign-mok --fetch` 并重启。

#### 水泵满速接管（可选，实验）

**本机实测**：`--test-pump` 将 2 号水泵从 BIOS 自动切到手动满速，3 秒后确认恢复自动模式。
接管前为 3183 RPM，手动回读为 3174 RPM，两次占空比均为 255/255。
七个曲线点中的 `5000` 是固件原始值，不是实时转速。尚未确认水泵允许的最低占空比，
因此只支持 **BIOS 自动** 和 **手动满速 100%**，不提供降速、停泵或自定义水泵曲线。
普通 `--fans` 构建默认不开启此功能。切回 BIOS 模式、退出控制台和其他调速程序后运行：

```bash
python3 tools/build_vision.py --fans --pump
bash tools/install_vision.sh --sign-mok --prepared
```

重启后先运行 `python3 tools/fan_probe.py`。`vision_pump=Y` 只表示驱动允许探测。
若原四路风扇也通过，掩码应为 `0xe003`。只有 2 号显示「自动」「可切换满速/自动」、
`fan2 probe=ok`、`now=ok` 且为 255/255 时，才可在系统空闲时运行：

```bash
python3 tools/fan_probe.py --test-pump
```

这会写入 `pwm2_enable`，保持满速 3 秒，检查模式、占空比和转速，然后尝试交还 BIOS 并检查模式。
正常情况下转速不需要上升。2500 至 4000 RPM 是根据本机读数设定的接管检查范围，不是产品额定范围。
`pump-rpm`、`pump-duty` 或其他拒绝原因出现时不要强行写入，保留诊断输出。未确认恢复时请检查并重启。

控制台「酷冷指南」的「水泵满速接管」独立于风扇预设，不保存为开机选项。关闭开关、正常退出或
检测到异常时会尝试交还 BIOS。`pwm2` 始终只读，不能通过 `--set 2` 设置占空比。
回退到四路风扇和背光版：运行 `bash tools/install_vision.sh --sign-mok --fans` 并重启。

### 可选方案

1. **推荐：继续用 BIOS 风扇曲线**（本程序的只读页面仍可看转速/温度）。
2. **只读监控**：`sudo modprobe nct6683 force=1`，重启后如需自动加载，
   可写 `/etc/modprobe.d/msi-control-fan.conf`：
   ```
   options nct6683 force=1
   ```
   这不会让 PWM 变成可写，只解决「看不见风扇」的问题；`force=1` 属于
   未验证组合，个别传感器读数可能不准，仅建议用于观察。
3. **换带补丁的内核**（仅在你愿意承担内核/驱动风险时）：
   - `hwmon: (nct6683) Add fan control support for MSI boards with NCT6687D-R`
     （Hamza Mahfooz，2026-10）
   - `hwmon: (nct6683) Report the fan curves of MSI boards with NCT6687D-R`
     （Tomasz Bojanowski，2026-11）
   - 还需确认驱动支持当前主板的 EC 客户 ID。注意 Secure Boot 模块签名、NVIDIA 驱动
     与 Ubuntu 24.04 用户态的兼容性，不建议直接替换成随意的 7.x 内核。

### 原理（驱动支持写 PWM 时）

MSI Center 在 Windows 上通过 MSI 服务访问主板 EC。Linux 上对应的是：

```
/sys/class/hwmon/hwmonX/name          nct6799 / nct6687 / it8688 ...
/sys/class/hwmon/hwmonX/fanN_input    转速（RPM）
/sys/class/hwmon/hwmonX/tempN_input   温度（毫摄氏度）
/sys/class/hwmon/hwmonX/pwmN          占空比（0~255）
/sys/class/hwmon/hwmonX/pwmN_enable   1=手动 2=固件自动（NCT6687D-R）
```

程序自动探测「有 pwm/fan 通道」且名称属于 `nct67*` / `nct668*` / `it8*`
的 hwmon 设备，排除 GPU/CPU/NVMe 的 hwmon，避免误写。

「跟随 MSI Center 模式」会：

1. 记录当前 `pwmN_enable`；
2. 写入 `pwmN_enable=1`；
3. 按曲线计算占空比并写 `pwmN`；
4. 退出/切回 BIOS 模式时写回原来的自动模式。

### 默认策略

- 首次启动 **不接管** 风扇，只读显示；
- 最低占空比默认 18%，避免低负载停转（可在设置页调整）；
- 曲线回差默认 2%，避免在阈值附近频繁写 sysfs；
- 水泵（名称含 `PUMP` / `水泵`）默认使用 55%→100% 的保守曲线；
- 所有写操作在后台线程串行执行，失败会暂停控制并给出权限提示。

### 权限

`pwmN` 需要可写。`install.sh` 会创建 `msi-fan` 组并安装权限脚本，
但它只能改变**文件权限**；如果内核把 `pwmN` 固定成 `0444`，权限脚本也
无法让它可写。界面会区分这两种情况：

- 有 `pwmN_enable`、节点可写 → 权限问题，按提示安装规则；
- 无 `pwmN_enable`、节点只读 → 驱动限制，需换内核。

先用命令行确认通道和只读原因（不依赖 GTK）：

```bash
python3 tools/fan_probe.py
python3 tools/fan_probe.py --set 1 60    # 仅驱动支持写时有效
python3 tools/fan_probe.py --auto 1
```

## 灯效说明

| 效果 | 说明 | 依赖 |
| --- | --- | --- |
| 长亮 | 主色铺满所有灯珠 | Direct 模式 |
| 呼吸 | 主色/副色混合的亮度起伏 | Direct 模式 |
| 彩虹 | 色相沿灯珠 + 时间滚动 | Direct 模式 |
| 水波 | 色相沿灯珠反向推移 | Direct 模式 |
| 双色渐变 | 主色↔副色往返渐变 | Direct 模式 |
| CPU 温度 | 冷色→暖色随 CPU 温度变化，高温脉动 | Direct 模式 + coretemp |
| 关闭 | 全黑 | Direct 模式 |

这些效果由本程序以约 20 FPS 计算并逐灯珠下发；关闭程序后设备会回到最后下发的颜色。
若要「关掉程序也保持灯效」，请使用「设备内置模式」并点击「保存到设备」。

## 副屏说明

- 程序优先识别 MSI Vision，其次选择竖屏副屏；也可在「AI HMI 副屏」页手动指定。
- 显示器亮度通过 DP/HDMI DDC/CI（VCP 0x10）设置；前面板 MSI Vision 小屏
  通常不应答 DDC/CI。
- 前屏视频输出通过 GNOME Mutter DisplayConfig 识别 MSI Vision 并关闭/恢复其输出；仅适用于
  GNOME/Wayland。关闭后画面消失，但面板背光仍会点亮。
- 触摸操作：左右滑动切页、点击底部圆点切页、Esc 退出。

### MS-B921 前屏背光

这台机器的「休眠」把背光调为 0，保留触摸和视频输出。唤醒时恢复原来的背光值。
「关闭仪表盘」只关闭应用窗口。「前屏视频输出」调用 GNOME 改变显示布局，和背光分开控制。

**验证范围**　已核对本机 Windows 软件、注册表和日志。已在 Ubuntu 24.04 环境中用 6.8.0-31-generic
内核头文件编译模块，并通过模拟端口和 GTK 测试。WSL 看不到主板 EC，仍需原生 Linux 实测亮度和触摸。

#### 原生 Ubuntu 安装

扩展与 [Linux nct6683 驱动](https://github.com/torvalds/linux/blob/v6.8/drivers/hwmon/nct6683.c)
一起编译，沿用驱动申请的 EC Port 1 和传感器互斥锁。普通 `install.sh` 不会安装内核扩展。
在仓库根目录以普通用户运行，按 `uname -r` 选择构建方式。

**Ubuntu 24.04 HWE，7.0.0 内核**：没有匹配的源码包且使用发行版原装驱动时，
可用 `--fetch` 仅下载上游 Linux v7.0 的 `nct6683.c`，校验 SHA-256 后再构建。
已在 `7.0.0-44-generic` 上编译验证。以下签名步骤要求 Ubuntu 已注册本机 MOK。

```bash
sudo apt install build-essential "linux-headers-$(uname -r)" mokutil
python3 tools/build_vision.py --fetch
bash tools/install_vision.sh --sign-mok --prepared
```

`--sign-mok` 使用内核 `sign-file` 和本机 Ubuntu MOK 签名，不会注册密钥或更改 Secure Boot 设置。
模块已经签名或未启用 Secure Boot 时，最后一条改用 `bash tools/install_vision.sh --prepared`。
安装后重启，再检查下方的 `status`。

**Ubuntu 24.04，6.8 内核**：

```bash
uname -r
sudo apt install build-essential "linux-headers-$(uname -r)" linux-source-6.8.0
sudo apt install python3-gi gir1.2-gtk-4.0 python3-gi-cairo python3-psutil
bash tools/install_vision.sh
```

- 其他内核请使用匹配的源码和头文件。可运行 `bash tools/install_vision.sh --source /path/to/linux`，
  也可以传入发行版源码压缩包或其中的 `drivers/hwmon/nct6683.c`。若已有自定义风扇驱动，
  应使用原有驱动对应的源码，先检查 `modinfo -n nct6683`，避免覆盖已有的风扇功能。
- 只编译时运行 `python3 tools/build_vision.py`，同样支持 `--source`。启用 Secure Boot 时需要
  用本机受信任的模块签名密钥签署 `build/$(uname -r)/nct6683.ko`，再运行
  `bash tools/install_vision.sh --prepared`。未受信任的模块可能无法加载。
- 安装脚本把模块放到当前内核的 `updates/msi-vision`，加入开机加载，并通过 udev 给
  `msi-panel` 组授权专用亮度属性。保留原始模块文件，不在运行中卸载传感器驱动。
  安装后**重启**。切换内核版本后需重新构建。要撤回当前内核的模块覆盖，运行
  `bash tools/install_vision.sh --remove` 后重启。

#### 回读与实测

先检查驱动、节点和权限。测试前确认前屏亮着且能看到画面。

```bash
modinfo -n nct6683
python3 -m msi_control.panel status
python3 -m msi_control.panel test   # 临时变化约 5%，1 秒后尝试恢复原始字节
```

确认读数改变、画面亮度同步改变且恢复后，再试休眠和唤醒。

```bash
python3 -m msi_control.panel set 47
python3 -m msi_control.panel off
python3 -m msi_control.panel on
python3 -m msi_control --page display --dashboard
```

关闭模拟模式后，控制台「前屏背光」显示硬件回读值。仪表盘底部可点「休眠」，触摸黑屏或按键唤醒。
如果仪表盘未打开，使用控制台「唤醒」或上述 `on` 命令。命令行和控制台建议使用同一个普通账户。
没有先前亮度记录时，唤醒会使用保存的亮度或默认 75%。读数只能确认 EC 状态，实际发光效果需观察前屏。

找不到节点时，运行 `bash tools/check_drivers.sh` 和 `sudo dmesg | grep -i nct668`。
驱动模块已加载不代表控制器已绑定。如果扩展匹配到了控制器但没有注册背光节点，
`status` 会显示只读参数 `vision_customer_id` 记录的 EC 客户 ID。请保留该值及内核日志用于排查。
扩展仅对 MS-B921、匹配的产品名、NCT6687、端口基址 0xA20，以及已知的 MSI 客户 ID
（0x200、0x201、0x207、0x20D、0x029E）开放。若旧版扩展报告 `0x029E` 但没有背光节点，
请重新编译、安装新版扩展并重启。其他固件 ID 或端口需另行核实。
不要向触摸屏、灯控器、其他电脑的 EC 或通用风扇 PWM 写入猜测值。

#### Windows 控制链证据

本机版本为 MSI HMI 2.0.2611.1301、API_Engine.dll 3.2026.1106.01 和 CC_Engine_x64.exe 3.0.0.113。
以下偏移是该版 CC_Engine 的 RVA，换版本后可能变化。

1. MSI HMI 滑块释放时通过本地服务发送 `05 03 01 08 01 00 04 03 <百分比>`。
   休眠按钮显示黑色遮罩，保存亮度再发送 0，触摸后恢复。
2. API_Engine 取第 9 字节，通过 API_Kernel 的 SendCommand 发送 `HMI;<百分比>`。
   本机日志能看到 `HMI;47 → HMI;0 → HMI;47`。在 Windows PowerShell 中执行
   `./tools/check_vision_windows.ps1 -WatchSeconds 60`，可配合原厂界面观察命令与注册表变化。
3. `HKLM\SOFTWARE\WOW6432Node\MSI\MSI Center\CC_Engine` 中的 SuperIO 为 NCT6687D，
   ECAddress 为 2592（0xA20）。CC_Engine 在 0x08D284 选择 EC 基址加 4、5、6，
   对应本机的页、索引和数据端口 0xA24、0xA25、0xA26。
4. 从 0x295C92 开始的 HMI 分支经过 SuperIOMutex，写操作进入 0x669940，
   读操作进入 0x42AAF0。目标为页 0x0D、索引 0x06。写入值为
   `(百分比 * 255 + 50) // 100`。10 ms 后回读，按 `(原始值 * 100 + 127) // 255` 换算并更新 HMIBrightness。
5. Linux 端只开放 `/sys/class/hwmon/hwmonN/msi_vision_brightness`（0–255），写入会验证页、
   索引及延时回读。失败会报告错误。休眠保留原始字节，避免亮度换算损失。

## 架构

```
msi_control/
├── fan.py            # hwmon 检测、PWM 写入、曲线插值、FanService 后台线程
├── stats.py          # 指标采集（psutil + nvidia-smi）
├── i18n.py           # 中英文翻译、日期与运行时间格式化
├── backlight.py      # DDC/CI 背光
├── panel.py          # MS-B921 专用 EC 背光、休眠、回读和命令行
├── display.py        # 前屏视频输出（GNOME DisplayConfig）
├── lighting/
│   ├── protocol.py   # OpenRGB SDK 编解码
│   ├── client.py     # TCP 客户端
│   ├── msi761.py     # 1462:921b HID 直连
│   ├── hybrid.py     # MSI 直连 + OpenRGB 组合后端
│   ├── effects.py    # 软件灯效帧计算
│   └── service.py    # 灯光后台服务 / 命令队列
└── ui/
    ├── app.py        # Gtk.Application 入口
    ├── window.py     # 顶部导航 + 页面栈
    ├── hub.py        # 功能首页
    ├── overview.py   # 性能概览
    ├── lighting.py   # 炫光灯效
    ├── fan_page.py   # 酷冷指南
    ├── display_page.py # AI HMI 副屏
    ├── settings.py   # 设置/权限/关于
    ├── dashboard.py  # 副屏全屏仪表盘
    ├── widgets.py    # 环型仪表、曲线编辑器、灯效卡、预览等
    ├── monitors.py   # GDK 显示器枚举
    └── style.py      # MSI Center 风格 CSS

tools/fan_probe.py     # 命令行风扇诊断（不依赖 GTK）
tools/check_drivers.sh # HID/hwmon/i2c/GPU 只读体检
kernel/vision.h        # nct6683 扩展，固定访问 0x0D06
tools/build_vision.py  # 使用本地内核源码构建扩展
tools/install_vision.sh # 可选驱动安装
tools/check_vision_windows.ps1 # Windows 只读对照
```

设计要点：

- **界面永不阻塞**：网络、HID、sysfs、DDC 都在工作线程，UI 只轮询快照。
- **协议固定协商到 3**：可拿到亮度字段，同时避开 v4+ 的 segments/zone_flags 与 v6 ACK。
- **写操作只发不收**：协议 <6 的服务器不回应写包。
- **不依赖 pycairo**：自绘控件使用 GTK4 原生 `Gsk.Snapshot`。
- **风扇默认只读**：必须显式切到「跟随 MSI Center 模式」才会写 PWM
  （仅在内核驱动允许写时可用）。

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
  "lighting_profile": "1",
  "lighting_profiles": {},
  "dashboard_monitor": "",
  "backlight_bus": 16,
  "dashboard_interval": 1.0,
  "auto_start_dashboard": false,
  "auto_start_server": true,
  "use_direct_msi": true,
  "msi_zone_leds": [60, 60, 60, 8],
  "accent": "#39D0FF",
  "fan_control_enabled": false,
  "fan_restore_on_exit": true,
  "fan_preset": "balanced",
  "fan_profile": "1",
  "fan_profiles": {},
  "fan_curves": {
    "1": [[25, 28], [40, 36], [55, 50], [68, 68], [80, 88], [88, 100]]
  },
  "fan_curve_enabled": {"1": true},
  "fan_sources": {"1": "cpu"},
  "fan_min_percent": 18,
  "fan_hysteresis": 2,
  "language": "zh"
}
```

说明：

- `language` 选择界面语言（`"zh"` 或 `"en"`），也可在设置页直接切换；
- `fan_curves` 的键是 hwmon 通道号（`"1"` 开始），值是 `[温度℃, 占空比%]` 列表；
- `fan_sources` 可选 `"cpu"`（coretemp 封装温度）或 `"temp1"` / `"temp2"`；
- `fan_control_enabled` 默认 `false`，程序不会在启动时自动接管风扇；
- `fan_restore_on_exit` 为 `true` 时退出会恢复原 `pwmN_enable`；
- `lighting_profiles` / `fan_profiles` 由界面自动维护，一般不需要手改。

`msi_zone_leds` 对应 JARGB 1/2/3 与 JAF 四个通道的灯珠数量，影响彩虹/波浪等
渐变效果的有效灯珠数（未配置的槽位始终发黑色）。

## 测试

```bash
python3 -m pytest tests -q
```

测试包含：

- 独立实现的 OpenRGB 协议 3 模拟服务器（`tests/mock_server.py`）；
- DDC/CI 真实应答样本；
- **临时 sysfs 风扇后端测试**（`tests/test_fan.py`）：检测、通道映射、PWM 写入、
  自动模式恢复、曲线插值、温度源选择、FanService 曲线执行。

当前共 59 个测试。

无显示器环境可做一次界面自检（需要 `xvfb`）：

```bash
xvfb-run -a msi-control --simulate --page fan --screenshot /tmp/msi-fan.png
```

## 常见问题

**OpenRGB 没有列出 MYSTIC LIGHT 设备？**

不影响使用：程序已内置 `1462:921b` 直连后端，只要 USB 上有设备就能控制机箱灯光。
原理：HID feature report `0x50=289`、`0x51=726` 字节，对应 761 字节 Mystic Light 协议。

**风扇页面没有 RPM / 没有 pwm 通道？**

```bash
sudo modprobe nct6775
sudo modprobe nct6683
sudo modprobe nct6683 force=1   # Z890 / NCT6687D-R 先试这个
grep . /sys/class/hwmon/hwmon*/name
ls -l /sys/class/hwmon/hwmon*/pwm*
```

若仍然没有任何 `nct6683/nct6687` hwmon，说明 24.04 的 `nct6683`
不认识该 MSI customer ID；`force=1` 通常只解决监控，不能写 PWM。

**风扇显示「没有写权限」？**

先区分两种情况：

```bash
ls -l /sys/class/hwmon/hwmon*/pwm*
ls /sys/class/hwmon/hwmon*/pwm*_enable
```

- 如果有 `pwmN_enable`、只是当前用户不可写 → 权限问题：

```bash
./install.sh
# 重新登录，或让安装脚本用 ACL 授权
sudo sh ./packaging/msi-fan-permissions
```

- 如果 **没有 `pwmN_enable`、`pwmN` 是 `-r--r--r--`** → 驱动限制，
  安装权限规则也没用；需要带 MSI 风扇控制补丁的新内核。当前程序会
  自动显示只读原因并禁用 MSI Center 模式。

**切到 MSI Center 模式后风扇声音变大？**

检查曲线最低点、`fan_min_percent` 和温度来源。水泵通道建议至少 55%；
如果使用「性能」或「全速」预设，风扇会明显提速。随时点「BIOS 模式」恢复。
（在 24.04 默认内核上该按钮通常是禁用的。）

**程序退出后风扇会保持手动值吗？**

正常退出会在 `fan_restore_on_exit=true` 时恢复原自动模式。若程序被 `kill -9`
或断电，固件会保持最后一次写入的 PWM；重启后由 BIOS 重新接管。

**灯效页显示「没有可用的 Direct 模式」？**

说明该设备固件没有逐灯珠模式；此时仍可使用「设备内置模式」与分区颜色。

**「显示器亮度」显示某块屏不支持 / 调不了？**

程序用 EDID 枚举显示输出，并探测 MCCS 亮度（`VCP 0x10`）。本机实测：

| 输出 | EDID | 亮度 |
| --- | --- | --- |
| `/dev/i2c-16` | W3408SQK（34 寸主屏） | ✅ 支持 |
| `/dev/i2c-11` | MSI Vision（前面板小屏） | ❌ 不应答 DDC/CI |

访问 i2c 需要当前用户可读写，`install.sh` 会把用户加入 `i2c` 组（需重新登录）。

**副屏全屏跑到主屏了？**

Wayland 下由合成器决定输出位置。请在「AI HMI 副屏」页手动选择目标显示器；
确保副屏处于「扩展」而非「镜像」。

**能关闭前屏（副屏）显示 / 背光吗？**

- **显示**：控制台仅在能唯一识别 MSI Vision 时允许关闭对应输出。命令行默认操作 `DP-1`，请先用 status 核对接口；
  退出程序自动恢复。命令行：`python3 tools/panel_power.py off|on|status`。
- **背光**：安装 MS-B921 扩展后，使用「前屏背光 → 休眠」或 `python3 -m msi_control.panel off`。

## 已知限制

- 仅面向 Linux（GTK4 + psutil + hwmon），未适配 Windows。
- 风扇控制依赖主板驱动暴露 `pwmN` / `pwmN_enable`；部分主板/BIOS 不开放。
- 软件灯效关闭程序后不保持（颜色会停留在最后一帧）。
- OpenRGB 上游仍不认识 `1462:921b`，该设备只能通过本程序直连后端控制。
- JAF 通道默认按 8 颗灯珠处理，可在 `msi_zone_leds` 中调整。
- 前置 MSI Vision 小屏不支持 DDC 亮度；背光功能需单独安装专用驱动扩展。
- Linux 下 NVIDIA 显卡风扇需要 Coolbits 才能写，本程序只读取 GPU 风扇占空比；
  机箱风扇控制请使用「酷冷指南」曲线（需内核驱动支持，否则使用 BIOS 曲线）。
