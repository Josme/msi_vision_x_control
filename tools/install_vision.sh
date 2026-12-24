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
sign_mok=0
if [[ ${1:-} == --sign-mok ]]; then
    sign_mok=1
    shift
fi
if [[ ${1:-} == --prepared ]]; then
    [[ $# == 1 ]] || fail "--prepared 不能与其他构建参数同时使用"
else
    python3 tools/build_vision.py "$@"
fi
[[ $(modinfo -F vermagic "$module") == "$release "* &&
   $(modinfo -F name "$module") == nct6683 ]] || fail "模块与当前内核不匹配"
[[ $(modinfo -F parmtype "$module") == *vision_customer_id:int* ]] || fail "模块不含 MS-B921 背光扩展，请重新构建"
if (( sign_mok )); then
    mok=/var/lib/shim-signed/mok/MOK
    sign_file="/lib/modules/$release/build/scripts/sign-file"
    [[ -x $sign_file && -r $mok.der ]] || fail "缺少内核签名工具或 Ubuntu MOK 公钥"
    mok_status=0
    mok_result=$(LC_ALL=C mokutil --ignore-keyring --test-key "$mok.der") || mok_status=$?
    if (( mok_status > 1 )) || [[ $mok_result != "$mok.der is already enrolled" ]]; then
        fail "无法确认本机 MOK 已注册（mokutil 返回 $mok_status）：$mok_result"
    fi
    [[ -z $(modinfo -F signer "$module") ]] || fail "模块已签名，请直接使用 --prepared 安装"
    sudo "$sign_file" sha512 "$mok.priv" "$mok.der" "$module"
    [[ -n $(modinfo -F signer "$module") ]] || fail "未检测到模块签名"
fi
if [[ -z $(modinfo -F signer "$module") ]]; then
    for flag in /sys/firmware/efi/efivars/SecureBoot-*; do
        if [[ -e $flag ]] && [[ $(od -An -tu1 -j4 -N1 "$flag") != *0* ]]; then
            fail "Secure Boot 已开启，请使用 bash tools/install_vision.sh --sign-mok --prepared 或自行签名后用 --prepared 安装"
        fi
    done
fi
getent group msi-panel >/dev/null || sudo groupadd --system msi-panel
sudo usermod -aG msi-panel "$(id -un)"
sudo install -m 0644 packaging/62-msi-vision.rules "$rule"
if [[ $(modinfo -F parmtype "$module") == *vision_fan_mask:uint* ]]; then
    getent group msi-fan >/dev/null || sudo groupadd --system msi-fan
    sudo usermod -aG msi-fan "$(id -un)"
    sudo install -D -m 0755 packaging/msi-fan-permissions /usr/local/lib/msi-control/fan-permissions
    sudo install -m 0644 packaging/61-msi-fan.rules /etc/udev/rules.d/61-msi-fan.rules
fi
sudo install -D -m 0644 "$module" "$dest"
sudo depmod -a "$release"
if [[ $(realpath "$(modinfo -n nct6683)") != "$(realpath "$dest")" ]]; then
    fail "另一个 nct6683 模块优先，请检查 modinfo -n nct6683 和 DKMS 配置"
fi
echo nct6683 | sudo tee /etc/modules-load.d/msi-vision.conf >/dev/null
echo "已安装。请重启后执行 python3 -m msi_control.panel status 检查背光。"
