#!/usr/bin/env bash
# Install an optional, per-kernel override. Never unload the active fan driver.
set -euo pipefail
cd "$(dirname "$0")/.."
release=$(uname -r)
module="build/$release/nct6683.ko"
dest="/lib/modules/$release/updates/msi-vision/nct6683.ko"
rule=/etc/udev/rules.d/62-msi-vision.rules
fail() { echo "$*" >&2; exit 1; }

if [[ ${1:-} == --remove ]]; then
    [[ -f "$dest" ]] || fail "当前内核没有安装此扩展"
    sudo rm -- "$dest"
    sudo depmod -a "$release"
    echo "已移除当前内核的扩展。重启后使用发行版驱动。"
    exit 0
fi
[[ $EUID != 0 ]] || fail "请以日常用户运行，安装时才会请求 sudo"
[[ $(cat /sys/class/dmi/id/board_name) == MS-B921 &&
   $(cat /sys/class/dmi/id/product_name) == 'MEG Z890 Vision X AI 2nd (MS-B921)' ]] ||
    fail "本扩展仅用于 MEG Z890 Vision X AI 2nd (MS-B921) 裸机"
if [[ ${1:-} != --prepared ]]; then
    python3 tools/build_vision.py "$@"
fi
[[ $(modinfo -F vermagic "$module") == "$release "* &&
   $(modinfo -F name "$module") == nct6683 ]] || fail "模块与当前内核不匹配"
if [[ -z $(modinfo -F signer "$module") ]]; then
    for flag in /sys/firmware/efi/efivars/SecureBoot-*; do
        if [[ -e $flag ]] && [[ $(od -An -tu1 -j4 -N1 "$flag") != *0* ]]; then
            fail "Secure Boot 已开启，请先用已受信任的密钥签署 $module，再用 --prepared 安装"
        fi
    done
fi
getent group msi-panel >/dev/null || sudo groupadd --system msi-panel
sudo usermod -aG msi-panel "$(id -un)"
sudo install -m 0644 packaging/62-msi-vision.rules "$rule"
sudo install -D -m 0644 "$module" "$dest"
sudo depmod -a "$release"
if [[ $(realpath "$(modinfo -n nct6683)") != "$(realpath "$dest")" ]]; then
    fail "另一个 nct6683 模块优先，请检查 modinfo -n nct6683 和 DKMS 配置"
fi
echo nct6683 | sudo tee /etc/modules-load.d/msi-vision.conf >/dev/null
echo "已安装。请重启后执行 python3 -m msi_control.panel status 检查背光。"
