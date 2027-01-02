"""English and Simplified Chinese UI string table for the DCS GlassPad launcher.

Contains only aircraft-agnostic copy. Individual aircraft modules can supply
overrides via ``AircraftMetadata.mode_info``.
"""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "app_title": "DCS GlassPad",
        "lang_btn": "中文",
        "sec_server": "Server & Browser Connection",
        "status_running": "Server Running",
        "status_stopped": "Server Stopped",
        "status_starting": "Starting...",
        "btn_start": "Start Server",
        "btn_stop": "Stop Server",
        "lbl_url": "Web URL:",
        "btn_copy": "Copy URL",
        "btn_copied": "Copied!",
        "btn_open": "Open",
        "dcs_waiting": "DCS: Waiting for mission...",
        "dcs_connected": "DCS: Connected ({aircraft} · {mode})",
        "mode_tag_patched": "Patched",
        "mode_tag_display_export": "Display Export",
        "mode_tag_vanilla": "Vanilla",
        "sec_setup": "DCS Setup & Aircraft",
        "lbl_saved_games": "Saved Games:",
        "lbl_dcs_dir": "DCS Install:",
        "lbl_module": "Aircraft:",
        "btn_browse": "Browse…",
        "lbl_detected": "Detected:",
        "state_not_installed": "Not Installed",
        "state_none": "None",
        "state_display_export": "Display Export",
        "state_game_patch": "Game Patch",
        "state_mixed": "Mixed (Display Export + Game Patch — click Apply to fix)",
        "lbl_choose_mode": "Highlight Mode:",
        "opt_none": "None (Base Export Only)",
        "opt_display": "Display Export (Integrity Check Safe)",
        "opt_patch": "Game Patch (Exact Highlights)",
        "info_none": (
            "Uses only the standard DCS export script — completely Integrity Check safe and leaves game files untouched.\n"
            "Some display states may require manual adjustment in your browser."
        ),
        "info_display": (
            "Reads display states from small viewport exports added to your MonitorSetup file (Integrity Check safe).\n"
            "A small display strip will appear in the lower-right corner unless using Virtual Display."
        ),
        "info_patch": (
            "Applies a reversible patch to one aircraft cockpit file for exact output without adding anything to your screen.\n"
            "DCS updates will reset the patch (click Apply again). May not pass Integrity Check in multiplayer."
        ),
        "btn_apply": "Apply Mode",
        "btn_refresh": "Refresh Status",
        "rs_root": "Select a local DCS folder containing DCS.exe in bin or bin-mt.",
        "rs_running": "Exit DCS before changing capture components.",
        "rs_ini_path": "Unexpected ReShade.ini location or size.",
        "rs_ini_parse": "Cannot read the existing ReShade.ini. No changes made.",
        "rs_addon_dir": "The configured add-on folder is external or invalid. Existing settings were preserved.",
        "rs_installed": "A GlassPad receipt already exists. Remove capture before reinstalling.",
        "rs_host": "Conflicting or unrecognized graphics runtime. Existing files were preserved.",
        "rs_wrapper": "Unrecognized graphics runtime. No changes made.",
        "rs_duplicate": "A capture add-on already exists. No files were overwritten.",
        "rs_orphan": "Add-ons exist without a recognized host. Check the game folder.",
        "rs_receipt": "Missing or invalid GlassPad receipt.",
        "rs_ownership": "Cannot determine component ownership.",
        "rs_list": "Invalid component list.",
        "rs_path": "Invalid component path.",
        "rs_moved": "A component moved. Automatic removal stopped.",
        "rs_original": "Cannot confirm the original installation.",
        "rs_digest": "Invalid add-on receipt.",
        "rs_existing": "ReShade was already installed.",
        "rs_settings": "Found existing ReShade settings.",
        "rs_changed": "{name} has changed.",
        "rs_exclusive": "Cannot confirm exclusive ownership.",
        "rs_extra": "Other ReShade content is present.",
        "rs_foreign": "Found another add-on or configuration file ({name}).",
        "rs_replaced": "The add-on was replaced. Removal stopped to preserve it.",
        "rs_inventory": "Could not inspect the entire ReShade directory.",
        "rs_only": "Only the GlassPad add-on was selected for removal.",
        "rs_action": "Unknown capture operation.",
        "rs_removal": "Removal plan changed. Please retry.",
        "rs_modified": "A component changed during removal. Review the remaining files.",
        "rs_plan": "Installation plan changed. Please retry.",
        "rs_payload": "This build lacks required capture components.",
        "rs_verify": "Bundled component verification failed.",
        "rs_write": "Written file verification failed.",
        "rs_retained": "ReShade retained — {reason}",
        "rs_choose": "Both DCS folders exist. Use bin? Choose No for bin-mt or Cancel to stop.",
        "rs_unverified": "Detected ReShade {version}. Add-on support is unverified for this build. Only the GlassPad add-on and receipt will be added. The existing runtime and settings will be preserved.",
        "rs_uac": "Administrator access was declined or the elevated operation failed. Review the files before retrying.",
        "rs_io": "Cannot access capture files. {detail}",
        "rs_missing": "No GlassPad capture installation found in the selected DCS folder.",
        "rs_add": "Install capture",
        "rs_remove": "Remove capture",
        "rs_confirm": "Experimental. Requires aircraft support. Check server rules before use. Proceed with these files?",
        "rs_done": "ReShade operation complete.",
        "btn_uninstall": "Uninstall All",
        "dlg_err_title": "Error",
        "dlg_ok_title": "Done",
        "err_no_sg": "Please select a valid DCS Saved Games folder first (e.g. Saved Games\\DCS).",
        "err_no_dcs": (
            "Please select a valid DCS World installation folder containing the selected aircraft module."
        ),
        "confirm_uninstall": (
            "Remove all DCS GlassPad scripts, display outputs, and game patches (if applied)?\n\n"
            "Your other DCS plugins (SRS, Tacview, etc.) will not be touched."
        ),
        "msg_applied": "Applied mode: {mode}. Restart your DCS mission for changes to take effect.",
        "msg_uninstalled": "Uninstall complete.",
        "browse_sg": "Select DCS Saved Games folder",
        "browse_dcs": "Select DCS World installation folder",
        "port_note": "Port {port} · {config}",
        "config_builtin": "built-in defaults",
        "chk_use_vdd": "Use Virtual Display",
        "chk_vdd_auto_off": "Auto turn off Virtual Display on exit",
        "chk_live_feed": "Stream live viewport feed",
        "vdd_status_missing": "Virtual Display: Not installed (Apply installs it once via UAC)",
        "vdd_status_off": "Virtual Display: OFF",
        "vdd_status_on": "Virtual Display: Active ({w}×{h} at {x},{y})",
        "btn_vdd_on": "Turn ON",
        "btn_vdd_off": "Turn OFF",
        "btn_vdd_remove": "Remove Driver",
        "msg_vdd_on": "Virtual Display enabled. Restart DCS if it was already running.",
        "msg_vdd_off": "Virtual Display disabled and DCS options.lua restored.",
        "msg_vdd_removed": "Virtual Display Driver removed and DCS options.lua restored.",
        "confirm_vdd_remove_btn": (
            "Remove all Virtual Display Driver monitors added by DCS GlassPad and restore DCS options.lua?\n\n"
            "Your GlassPad DCS export scripts will stay installed."
        ),
        "confirm_remove_vdd": "Also uninstall the Virtual Display Driver (C:\\VirtualDisplayDriver)?",
        "warn_dcs_running_vdd": (
            "DCS World is currently running.\n\n"
            "Please close DCS first before turning off or removing the Virtual Display."
        ),
        "credit_line": (
            "Made by[omltcat](https://github.com/omltcat/)under AGPLv3 license. "
            "[GitHub Repo](https://github.com/omltcat/dcs-glasspad/)for updates and issues, and stars!"
        ),
    },
    "zh": {
        "app_title": "DCS GlassPad",
        "lang_btn": "EN",
        "sec_server": "服务与浏览器连接",
        "status_running": "服务运行中",
        "status_stopped": "服务已停止",
        "status_starting": "正在启动...",
        "btn_start": "启动服务",
        "btn_stop": "停止服务",
        "lbl_url": "网页地址：",
        "btn_copy": "复制地址",
        "btn_copied": "已复制！",
        "btn_open": "打开",
        "dcs_waiting": "DCS：等待任务数据...",
        "dcs_connected": "DCS：已连接（{aircraft} · {mode}）",
        "mode_tag_patched": "补丁模式",
        "mode_tag_display_export": "显示器导出",
        "mode_tag_vanilla": "原版模式",
        "sec_setup": "DCS 配置与机型",
        "lbl_saved_games": "存档目录：",
        "lbl_dcs_dir": "游戏目录：",
        "lbl_module": "机型：",
        "btn_browse": "浏览…",
        "lbl_detected": "当前检测：",
        "state_not_installed": "未安装",
        "state_none": "无增强",
        "state_display_export": "显示器导出",
        "state_game_patch": "游戏补丁",
        "state_mixed": "混合状态（同时存在显示器导出与补丁 — 点击应用以修正）",
        "lbl_choose_mode": "高亮模式：",
        "opt_none": "无（仅基础导出脚本）",
        "opt_display": "显示器导出（可过绿盾）",
        "opt_patch": "游戏补丁（精确高亮）",
        "info_none": (
            "仅使用标准导出脚本，保持绿盾且不修改任何游戏文件。\n"
            "部分显示状态可能需要在浏览器中手动校正。"
        ),
        "info_display": (
            "通过添加到 MonitorSetup 的小窗口读取显示状态，保持绿盾。\n"
            "若不使用虚拟显示器，主屏幕右下角会出现一小块导出画面。"
        ),
        "info_patch": (
            "对当前机型的一个座舱文件应用可还原补丁，无需在屏幕上显示小窗口即可精确同步状态。\n"
            "游戏更新或修复后会失效（重新点击应用即可），且严格联机服务器可能触发红盾。"
        ),
        "btn_apply": "应用模式",
        "btn_refresh": "刷新状态",
        "rs_root": "请选择 bin 或 bin-mt 中包含 DCS.exe 的本地 DCS 目录。",
        "rs_running": "请先退出 DCS 再更改直读组件。",
        "rs_ini_path": "ReShade.ini 路径或大小异常。",
        "rs_ini_parse": "无法解析已有 ReShade.ini，未更改。",
        "rs_addon_dir": "已有插件目录无效或位于外部，已保留原设置。",
        "rs_installed": "已有安装记录，请先卸载直读。",
        "rs_host": "图形组件冲突或无法识别，已保留原文件。",
        "rs_wrapper": "无法识别图形组件，未更改文件。",
        "rs_duplicate": "已存在直读插件，未覆盖文件。",
        "rs_orphan": "发现已有插件但未识别 ReShade，请核对游戏目录。",
        "rs_receipt": "缺少有效的 GlassPad 安装记录。",
        "rs_ownership": "无法确认组件归属。",
        "rs_list": "组件列表异常。",
        "rs_path": "组件路径异常。",
        "rs_moved": "组件位置已变化，未自动删除。",
        "rs_original": "无法确认原始安装内容。",
        "rs_digest": "插件安装记录无效。",
        "rs_existing": "ReShade 原本已安装。",
        "rs_settings": "检测到原有的 ReShade 配置。",
        "rs_changed": "{name} 已变化。",
        "rs_exclusive": "无法确认 ReShade 是否独占。",
        "rs_extra": "检测到其他 ReShade 内容。",
        "rs_foreign": "检测到其他插件或配置（{name}）。",
        "rs_replaced": "直读插件已被替换，已停止卸载。",
        "rs_inventory": "无法完整核对 ReShade 目录。",
        "rs_only": "已选择只卸载直读插件。",
        "rs_action": "未知直读操作。",
        "rs_removal": "卸载清单已变化，请重试。",
        "rs_modified": "组件在卸载过程中发生变化，请重新检查。",
        "rs_plan": "安装清单已变化，请重试。",
        "rs_payload": "当前版本缺少所需直读组件。",
        "rs_verify": "随包组件校验失败。",
        "rs_write": "写入校验失败。",
        "rs_retained": "保留 ReShade — {reason}",
        "rs_choose": "检测到两个游戏目录。选择“是”使用 bin，“否”使用 bin-mt，“取消”停止操作。",
        "rs_unverified": "检测到 ReShade {version}，尚未验证该版本能否加载直读插件。仅添加 GlassPad 插件和安装记录，保留已有运行时和配置。",
        "rs_uac": "未获得管理员权限或提权操作失败，请核对文件后重试。",
        "rs_io": "无法访问直读组件文件。{detail}",
        "rs_missing": "所选 DCS 目录中未找到直读安装记录。",
        "rs_add": "安装直读",
        "rs_remove": "卸载直读",
        "rs_confirm": "实验功能，需机型适配。联机前请核对服务器规则。确认操作以下文件？",
        "rs_done": "ReShade 操作完成。",
        "btn_uninstall": "全部卸载",
        "dlg_err_title": "错误",
        "dlg_ok_title": "完成",
        "err_no_sg": "请先选择有效的 DCS 存档目录（例如 Saved Games\\DCS）。",
        "err_no_dcs": (
            "请选择已安装所选机型的有效 DCS World 游戏目录。"
        ),
        "confirm_uninstall": (
            "确定要卸载所有 DCS GlassPad 脚本、显示输出和游戏补丁吗？\n\n"
            "其他插件（SRS、Tacview 等）不会受到影响。"
        ),
        "msg_applied": "已应用模式：{mode}。重启当前 DCS 任务后生效。",
        "msg_uninstalled": "已完成卸载。",
        "browse_sg": "选择 DCS 存档目录（Saved Games）",
        "browse_dcs": "选择 DCS World 安装目录",
        "port_note": "端口 {port} · {config}",
        "config_builtin": "内置默认配置",
        "chk_use_vdd": "使用虚拟显示器",
        "chk_vdd_auto_off": "退出时自动关闭虚拟显示器",
        "chk_live_feed": "推送实时导出画面",
        "vdd_status_missing": "虚拟显示器：未安装（点击“应用模式”时会通过 UAC 自动安装一次）",
        "vdd_status_off": "虚拟显示器：已关闭",
        "vdd_status_on": "虚拟显示器：已开启（{w}×{h}，位置 {x},{y}）",
        "btn_vdd_on": "开启",
        "btn_vdd_off": "关闭",
        "btn_vdd_remove": "卸载虚拟屏",
        "msg_vdd_on": "虚拟显示器已开启。如 DCS 已在运行请重启游戏。",
        "msg_vdd_off": "虚拟显示器已关闭，已恢复 DCS options.lua 分辨率。",
        "msg_vdd_removed": "已彻底移除虚拟显示器驱动，并恢复 DCS options.lua 分辨率。",
        "confirm_vdd_remove_btn": (
            "确定要彻底移除由 DCS GlassPad 添加的所有虚拟显示器并恢复 DCS options.lua 吗？\n\n"
            "基础导出脚本会保持安装。"
        ),
        "confirm_remove_vdd": "是否同时卸载虚拟显示器驱动（C:\\VirtualDisplayDriver）？",
        "warn_dcs_running_vdd": (
            "检测到 DCS World 正在运行。\n\n"
            "请先退出 DCS，再关闭或卸载虚拟显示器。"
        ),
        "credit_line": (
            "[小猫蛋卷](https://space.bilibili.com/257463461)制作，AGPLv3开源协议。"
            "更新、反馈和 Star，请见[GitHub仓库](https://github.com/omltcat/dcs-glasspad/)。"
        ),
    },
}


def capture_text(lang: str, key: str, **values: str) -> str:
    """Format a capture message outside the GUI, including on worker threads."""
    return STRINGS.get(lang, STRINGS["en"])[key].format(**values)
