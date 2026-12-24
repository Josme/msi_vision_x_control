#!/usr/bin/env bash
# MSI Control 一键安装脚本
#
#   ./install.sh                          # 安装依赖 + OpenRGB + 桌面入口 + 状态栏开机自启
#   ./install.sh --no-openrgb             # 跳过 OpenRGB（已自行安装）
#   ./install.sh --no-autostart           # 不设置开机自启
#   ./install.sh --autostart              # 开机自启直接全屏显示副屏仪表盘（替代默认托盘自启）
#   ./install.sh --openrgb-appimage FILE  # 用本地已下载的 OpenRGB AppImage 安装（离线可用）
#
# 说明：
#   * 不要用 sudo 运行本脚本，脚本会在需要时自行提权；
#     用 sudo 运行会把桌面入口装到 /root 下。
#   * 网络受限时脚本会优先从国内 Ubuntu 镜像下载 OpenRGB 的 .deb。
#   * 不会修改系统 Python 环境，只使用发行版自带的 python3-psutil。
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
AUTOSTART_DIR="${HOME}/.config/autostart"
ICON_NAME="preferences-desktop-display"

INSTALL_OPENRGB=1
INSTALL_AUTOSTART=0
INSTALL_TRAY_AUTOSTART=1
OPENRGB_APPIMAGE=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-openrgb) INSTALL_OPENRGB=0 ;;
        --no-autostart)
            INSTALL_TRAY_AUTOSTART=0
            INSTALL_AUTOSTART=0
            ;;
        --autostart)  INSTALL_AUTOSTART=1 ;;
        --openrgb-appimage)
            shift
            [[ $# -gt 0 ]] || { echo "--openrgb-appimage 需要一个文件路径" >&2; exit 1; }
            OPENRGB_APPIMAGE="$1"
            ;;
        -h|--help)
            sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *) echo "未知参数：$1" >&2; exit 1 ;;
    esac
    shift
done

info()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn()  { printf '\033[1;33m[!]\033[0m %s\n' "$*"; }
ok()    { printf '\033[1;32m[✓]\033[0m %s\n' "$*"; }
die()   { printf '\033[1;31m[x]\033[0m %s\n' "$*" >&2; exit 1; }

have() { command -v "$1" >/dev/null 2>&1; }

# ---------------------------------------------------------------- 运行身份
if [[ ${EUID} -eq 0 ]]; then
    if [[ -n ${SUDO_USER:-} ]]; then
        cat >&2 <<'EOF'
[x] 请不要用 sudo 运行本脚本。
    脚本内部会在需要时提权；用 sudo 运行会把桌面入口和配置装到 /root 下。

    正确用法：
        cd ~/code/msi_control && ./install.sh
EOF
        exit 1
    fi
    warn "当前以 root 身份运行，个人配置会写入 /root"
    SUDO=()
else
    SUDO=(sudo)
fi
as_root() { "${SUDO[@]}" "$@"; }

# ---------------------------------------------------------------- 基础检查
info "检查运行环境"
have python3 || die "未找到 python3"

python3 - <<'PY' || die "缺少 PyGObject/GTK4，请先安装：sudo apt install python3-gi gir1.2-gtk-4.0"
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
print("GTK", Gtk.get_major_version(), Gtk.get_minor_version())
PY

if ! python3 -c "import psutil" 2>/dev/null; then
    info "安装 python3-psutil"
    if have apt-get && as_root apt-get install -y python3-psutil; then
        ok "python3-psutil 已安装"
    else
        die "无法安装 psutil，请手动执行：sudo apt install python3-psutil"
    fi
fi
ok "Python 依赖就绪"

# ---------------------------------------------------------------- OpenRGB
install_openrgb_from_appimage() {
    local image="$1"
    [[ -f "$image" ]] || die "找不到 AppImage：$image"
    local opt_dir="${HOME}/.local/opt/OpenRGB"
    local tmp
    tmp="$(mktemp -d)"

    info "解包 AppImage（不依赖 FUSE）：$image"
    cp "$image" "$tmp/OpenRGB.AppImage"
    chmod +x "$tmp/OpenRGB.AppImage"
    if ! ( cd "$tmp" && ./OpenRGB.AppImage --appimage-extract >/dev/null 2>&1 ); then
        rm -rf "$tmp"
        return 1
    fi

    rm -rf "$opt_dir"
    mkdir -p "$(dirname "$opt_dir")"
    mv "$tmp/squashfs-root" "$opt_dir"
    rm -rf "$tmp"

    mkdir -p "$BIN_DIR"
    cat > "$BIN_DIR/openrgb" <<EOF
#!/usr/bin/env bash
exec "${opt_dir}/AppRun" "\$@"
EOF
    chmod +x "$BIN_DIR/openrgb"

    local rules
    rules="$(find "$opt_dir" -name '60-openrgb.rules' 2>/dev/null | head -n1 || true)"
    if [[ -n "$rules" ]]; then
        as_root install -m 644 "$rules" /etc/udev/rules.d/60-openrgb.rules
    fi
    return 0
}

install_openrgb_from_gitlab() {
    local api="https://gitlab.com/api/v4/projects/CalcProgrammer1%2FOpenRGB/releases?per_page=5"
    local url
    if have curl; then
        url="$(curl -fsSL --max-time 20 "$api" | python3 -c '
import json, sys
for release in json.load(sys.stdin):
    for link in release.get("assets", {}).get("links", []):
        name = link.get("name", "")
        if name.endswith(".AppImage") and "x86_64" in name:
            print(link["url"]); raise SystemExit(0)
raise SystemExit(1)
' 2>/dev/null)" || return 1
    else
        return 1
    fi
    [[ -n "$url" ]] || return 1

    local tmp
    tmp="$(mktemp -d)"
    info "下载 OpenRGB：$url"
    if ! curl -fL --max-time 600 --progress-bar -o "$tmp/OpenRGB.AppImage" "$url"; then
        rm -rf "$tmp"
        return 1
    fi
    install_openrgb_from_appimage "$tmp/OpenRGB.AppImage" || { rm -rf "$tmp"; return 1; }
    rm -rf "$tmp"
    return 0
}

install_openrgb_from_mirror() {
    command -v apt-get >/dev/null 2>&1 || return 1
    [[ -f "${REPO_DIR}/tools/fetch_openrgb.py" ]] || return 1

    local workdir
    workdir="$(mktemp -d)"
    info "从国内镜像解析 OpenRGB 依赖（gitlab/github 不可达时可用）"
    if ! python3 "${REPO_DIR}/tools/fetch_openrgb.py" "$workdir"; then
        rm -rf "$workdir"
        return 1
    fi
    local debs=("$workdir"/*.deb)
    if [[ ! -e "${debs[0]}" ]]; then
        rm -rf "$workdir"
        return 1
    fi
    info "安装 ${#debs[@]} 个 deb 包"
    if ! as_root apt-get install -y --no-install-recommends "${debs[@]}"; then
        rm -rf "$workdir"
        return 1
    fi
    rm -rf "$workdir"
    return 0
}

OPENRGB_OK=0
if [[ "$INSTALL_OPENRGB" -eq 1 ]]; then
    if have openrgb; then
        ok "已安装 OpenRGB：$(command -v openrgb)"
        OPENRGB_OK=1
    elif [[ -n "$OPENRGB_APPIMAGE" ]]; then
        info "使用本地 AppImage 安装 OpenRGB"
        install_openrgb_from_appimage "$OPENRGB_APPIMAGE" && OPENRGB_OK=1
    elif have apt-get && apt-cache show openrgb >/dev/null 2>&1; then
        info "从 apt 源安装 OpenRGB"
        as_root apt-get install -y openrgb && OPENRGB_OK=1
    else
        install_openrgb_from_mirror && OPENRGB_OK=1
        if [[ "$OPENRGB_OK" -eq 0 ]]; then
            warn "镜像安装失败，尝试 GitLab 上的 AppImage（可能被网络阻断）"
            install_openrgb_from_gitlab && OPENRGB_OK=1
        fi
    fi

    if [[ "$OPENRGB_OK" -eq 1 ]]; then
        hash -r
        if have openrgb; then
            ok "OpenRGB 就绪：$(openrgb --version 2>/dev/null | head -n1 || true)"
        else
            ok "OpenRGB 已交给 apt 安装（通常位于 /usr/bin/openrgb）"
        fi
        if [[ -f /usr/lib/udev/rules.d/60-openrgb.rules || -f /etc/udev/rules.d/60-openrgb.rules ]]; then
            as_root udevadm control --reload-rules || true
            as_root udevadm trigger || true
            ok "已重载 udev 规则"
        fi
    else
        warn "未能自动安装 OpenRGB（网络受限）。不影响本程序启动，可稍后按下方提示手动安装。"
    fi
fi

# MSI 前置灯控（1462:921b）的访问权限。
# 与 OpenRGB 是否已支持该 PID 无关：先放行，便于后续版本或诊断工具直接读取。
if [[ -f "${REPO_DIR}/packaging/60-msi-control.rules" ]]; then
    RULE_DST=/etc/udev/rules.d/60-msi-control.rules
    if ! cmp -s "${REPO_DIR}/packaging/60-msi-control.rules" "$RULE_DST" 2>/dev/null; then
        as_root install -m 644 "${REPO_DIR}/packaging/60-msi-control.rules" "$RULE_DST"
        as_root udevadm control --reload-rules || true
        as_root udevadm trigger || true
        ok "已安装 1462:921b 的 udev 权限规则"
    fi
fi

# ---------------------------------------------------------------- 风扇权限
# hwmon 的 pwmN / pwmN_enable 默认只有 root 可写。这里建立一个 msi-fan 组，
# 安装一个很小的权限脚本，并用 udev 规则在主板传感器出现时自动授权。
if [[ -f "${REPO_DIR}/packaging/msi-fan-permissions" && -f "${REPO_DIR}/packaging/61-msi-fan.rules" ]]; then
    info "配置风扇控制权限（nct6775 / nct6683 / IT87）"
    as_root install -d /usr/local/lib/msi-control
    as_root install -m 755 "${REPO_DIR}/packaging/msi-fan-permissions" \
        /usr/local/lib/msi-control/fan-permissions
    as_root install -m 644 "${REPO_DIR}/packaging/61-msi-fan.rules" \
        /etc/udev/rules.d/61-msi-fan.rules

    if ! getent group msi-fan >/dev/null 2>&1; then
        as_root groupadd --system msi-fan 2>/dev/null || true
    fi
    # 尽量现在就把模块加载起来；若内核没有该驱动则忽略。
    for module in nct6775 nct6683; do
        as_root modprobe "$module" 2>/dev/null || true
    done
    if ! grep -qsE '^(nct6[0-9]{3}|it8[0-9]{3})' /sys/class/hwmon/hwmon*/name 2>/dev/null; then
        warn "未检测到 nct6683 风扇控制器。"
        warn "MSI Z890 / NCT6687D-R 在 Ubuntu 24.04 内核上可能不被识别："
        warn "  sudo modprobe nct6683 force=1   # 仅监控，仍不能写 PWM"
        warn "写风扇曲线需要带 MSI NCT6687D 补丁的新内核（24.04 默认内核不支持）。"
    fi
    if [[ -d /etc/modules-load.d ]]; then
        cat <<'EOF' | as_root tee /etc/modules-load.d/msi-control-fan.conf >/dev/null
nct6775
nct6683
EOF
    fi

    as_root /usr/local/lib/msi-control/fan-permissions || \
        warn "风扇权限脚本执行失败；可稍后重新登录后再运行 ./install.sh"
    if getent group msi-fan >/dev/null 2>&1 && [[ ${EUID} -ne 0 ]]; then
        as_root usermod -aG msi-fan "$USER" || true
    fi
    as_root udevadm control --reload-rules 2>/dev/null || true
    as_root udevadm trigger --subsystem-match=hwmon 2>/dev/null || true
    ok "风扇权限已配置（组 msi-fan；仅当内核暴露可写 pwm 时才能调速）"
fi

if [[ $(cat /sys/class/dmi/id/board_name 2>/dev/null) == MS-B921 ]]; then
    info "前屏背光需另装 nct6683 扩展，详见 README 的 MS-B921 前屏背光章节"
fi

# 用户组（i2c / plugdev）
if have usermod && [[ ${EUID} -ne 0 ]]; then
    for grp in i2c plugdev; do
        if getent group "$grp" >/dev/null 2>&1; then
            as_root usermod -aG "$grp" "$USER" || true
        fi
    done
    ok "已把 $USER 加入 i2c/plugdev（需重新登录生效）"
fi

# ---------------------------------------------------------------- 程序入口
info "安装命令与桌面入口"
mkdir -p "$BIN_DIR" "$APP_DIR"

cat > "$BIN_DIR/msi-control" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="${REPO_DIR}\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m msi_control "\$@"
EOF
chmod +x "$BIN_DIR/msi-control"
ok "已安装命令：$BIN_DIR/msi-control"

cat > "$APP_DIR/msi-control.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=MSI Control
Name[zh_CN]=MSI Control（灯光 / 风扇 / 副屏）
Comment=MSI Center-style control for Mystic Light, fans and the secondary display
Comment[zh_CN]=MSI Center 风格：控制机箱灯光、风扇曲线与副屏仪表盘
Exec=${BIN_DIR}/msi-control
Icon=${ICON_NAME}
Terminal=false
Categories=System;Settings;Utility;
Keywords=RGB;Mystic;Light;MSI;Dashboard;
StartupNotify=true
EOF
ok "已安装桌面入口"

if [[ "$INSTALL_AUTOSTART" -eq 1 ]]; then
    mkdir -p "$AUTOSTART_DIR"
    rm -f "$AUTOSTART_DIR/msi-control.desktop"
    cat > "$AUTOSTART_DIR/msi-control-dashboard.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=MSI Control Dashboard
Comment=MSI Control secondary display dashboard (autostart)
Exec=${BIN_DIR}/msi-control --kiosk
Icon=${ICON_NAME}
Terminal=false
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF
    ok "已设置开机自动打开副屏仪表盘（状态栏图标仍可打开主界面；删除 ~/.config/autostart/msi-control-dashboard.desktop 可取消）"
elif [[ "$INSTALL_TRAY_AUTOSTART" -eq 1 ]]; then
    mkdir -p "$AUTOSTART_DIR"
    rm -f "$AUTOSTART_DIR/msi-control-dashboard.desktop"
    cat > "$AUTOSTART_DIR/msi-control.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=MSI Control
Comment=MSI Center-style control for Mystic Light, fans and the secondary display
Exec=${BIN_DIR}/msi-control --tray
Icon=${ICON_NAME}
Terminal=false
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF
    ok "已设置开机自启：登录后驻留状态栏，点击托盘图标可打开主界面"
fi

# ---------------------------------------------------------------- OpenRGB 服务
if have openrgb && have systemctl; then
    UNIT_DIR="${HOME}/.config/systemd/user"
    mkdir -p "$UNIT_DIR"
    cat > "$UNIT_DIR/openrgb-server.service" <<EOF
[Unit]
Description=OpenRGB SDK Server (lighting backend)
After=graphical-session.target

[Service]
Type=simple
ExecStart=$(command -v openrgb) --server
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload 2>/dev/null || true
    ok "已生成 systemd 用户服务 openrgb-server.service"
fi

# ---------------------------------------------------------------- 收尾
echo
if [[ "$OPENRGB_OK" -eq 1 || "$INSTALL_OPENRGB" -eq 0 ]]; then
    ok "安装完成"
else
    warn "基础安装完成，但 OpenRGB 仍缺失"
fi

cat <<EOF

下一步：
  1) 重新登录（让 i2c/plugdev/msi-fan 组生效）
  2) 启动灯光服务：openrgb --server
     或：systemctl --user enable --now openrgb-server
  3) 运行控制台：msi-control（或点击状态栏图标打开界面）
      登录后程序会驻留状态栏，关闭主窗口会最小化回状态栏
      无硬件时可先试：msi-control --simulate
  4) 打开「酷冷指南」确认 RPM；若「MSI Center 模式」灰色，
     说明 Ubuntu 24.04 的 nct6683 对 NCT6687D 只读，详见 README「风扇控制说明」
EOF

if [[ "$OPENRGB_OK" -eq 0 && "$INSTALL_OPENRGB" -eq 1 ]]; then
cat <<EOF

OpenRGB 手动安装（任选其一）：
  A. 已下载 AppImage：
       ./install.sh --openrgb-appimage ~/Downloads/OpenRGB_*.AppImage
  B. 用国内镜像的 deb（本机已验证可用）：
       python3 tools/fetch_openrgb.py ./openrgb-debs
       sudo apt-get install -y --no-install-recommends ./openrgb-debs/*.deb
  C. 自行安装后重跑：
       ./install.sh --no-openrgb
EOF
fi
