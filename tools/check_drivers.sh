#!/usr/bin/env bash
# 在 Ubuntu 上检查本程序依赖的驱动/设备是否就绪。
#
#   ./tools/check_drivers.sh
#
# 只读检查，不写任何硬件。
set -u

echo "== 系统 =="
uname -srm
grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release 2>/dev/null || true

echo
echo "== 灯光 HID (1462:921b) =="
found_hid=0
for dev in /sys/bus/usb/devices/*; do
    [ -r "$dev/idVendor" ] || continue
    if [ "$(cat "$dev/idVendor")" = "1462" ] && [ "$(cat "$dev/idProduct" 2>/dev/null)" = "921b" ]; then
        echo "USB 设备: $(basename "$dev")  $(cat "$dev/product" 2>/dev/null || true)"
        found_hid=1
    fi
done
[ "$found_hid" -eq 1 ] || echo "未找到 1462:921b（灯光直连不可用，仍可试 OpenRGB）"
for id in "1462:922c" "0db0:" "222a:0001"; do
    vid="${id%%:*}"
    pid="${id##*:}"
    if command -v lsusb >/dev/null 2>&1; then
        [ -n "$pid" ] && lsusb -d "$vid:$pid" || lsusb -d "$vid:"
    fi
done
ls -l /dev/hidraw* 2>/dev/null | head -n 8 || true
echo "== MS-B921 前屏背光 =="
cat /sys/class/dmi/id/{board_name,product_name} 2>/dev/null || true
modinfo -n nct6683 2>/dev/null || true
ls -l /sys/class/hwmon/hwmon*/msi_vision_brightness 2>/dev/null || true
(cd "$(dirname "$0")/.." && python3 -m msi_control.panel status) || true
echo "== 其他 backlight =="
for d in /sys/class/backlight/*; do
    [ -e "$d" ] || continue
    printf '%s max=%s cur=%s\n' "$(basename "$d")" \
        "$(cat "$d/max_brightness" 2>/dev/null)" \
        "$(cat "$d/brightness" 2>/dev/null)"
done

echo
echo "== 风扇 hwmon =="
found_hwmon=0
for hw in /sys/class/hwmon/hwmon*; do
    [ -r "$hw/name" ] || continue
    name="$(cat "$hw/name")"
    case "$name" in
        nct6*|it8*)
            echo "$(basename "$hw"): $name"
            ls -l "$hw"/pwm* 2>/dev/null || echo "  （没有 pwm 节点，只能监控或驱动未暴露）"
            found_hwmon=1
            ;;
    esac
done
[ "$found_hwmon" -eq 1 ] || echo "未找到 nct6*/it8* hwmon"
lsmod 2>/dev/null | grep -E '^(nct6775|nct6683|it87)' || true
dmesg 2>/dev/null | grep -iE 'nct6683|nct6775' | tail -n 12 || true

echo
echo "== 副屏 / DDC =="
echo "会话类型: ${XDG_SESSION_TYPE:-unknown}"
ls /dev/i2c-* 2>/dev/null || echo "没有 /dev/i2c-*（需 i2c-dev 与权限）"
command -v ddcutil >/dev/null 2>&1 && ddcutil detect 2>/dev/null | head -n 30 || true

echo
echo "== GPU =="
if command -v nvidia-smi >/dev/null 2>&1; then
    nvidia-smi --query-gpu=name,temperature.gpu,fan.speed --format=csv,noheader
else
    echo "没有 nvidia-smi"
fi

echo
echo "== 程序诊断 =="
if command -v python3 >/dev/null 2>&1; then
    python3 "$(dirname "$0")/fan_probe.py" 2>&1 || true
fi

cat <<'EOF'

提示：
  - 有 nct6687/nct6683，但 pwmN 是 -r--r--r-- 且没有 pwm*_enable：
    Ubuntu 24.04 默认内核只读，风扇写入需要带 MSI 风扇控制补丁的新内核。
  - 没有 nct6683 hwmon：
    可试 `sudo modprobe nct6683 force=1` 做只读监控。
EOF
