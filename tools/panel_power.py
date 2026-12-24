#!/usr/bin/env python3
"""关闭 / 恢复前屏显示（GNOME Mutter）。

    python3 tools/panel_power.py status
    python3 tools/panel_power.py off        # 默认 DP-1（MSI Vision 前屏）
    python3 tools/panel_power.py on

关闭后画面消失、内核 connector 进入 DPMS Off；该面板的背光不受此控制。
布局会备份到 ~/.cache/msi-control/panel_layout.json，on 时按备份恢复。
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from msi_control.display import BACKUP, PanelError, PanelPower  # noqa: E402


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="GNOME 显示输出开关（前屏熄屏）")
    parser.add_argument("action", choices=["status", "off", "on"])
    parser.add_argument(
        "--connector",
        default="DP-1",
        help="要操作的输出名（默认 DP-1，即 MSI Vision 前屏）",
    )
    args = parser.parse_args(argv)

    panel = PanelPower(args.connector)
    try:
        if args.action == "status":
            print(panel.describe())
            print(panel.status_text())
            if panel.load_backup():
                print("存在布局备份：", BACKUP)
            return 0
        if args.action == "off":
            if not panel.is_enabled():
                print(f"{panel.connector} 已经是关闭状态")
                return 0
            panel.disable()
            print(f"已关闭 {panel.connector}（布局备份：{BACKUP}）；用 on 恢复")
            return 0
        had_backup = panel.load_backup() is not None
        panel.enable()
        print("已恢复原布局" if had_backup else "没有需要恢复的布局")
        return 0
    except PanelError as exc:
        print(f"操作失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
