# DCS GlassPad — 安装指南

通过局域网在平板或其他浏览器上使用 DCS 座舱面板（当前支持 **C-130J-30 CNI-MU** 与 **F-16C Viper ICP / DED**）。默认情况下不修改任何 DCS 游戏本体文件，启动器内也提供 **显示器导出** 和 **游戏补丁** 两种高亮识别模式。

## 文件说明

```text
dcs-glasspad/
├── dcs-glasspad.exe             # 电脑端启动器与服务程序
├── config.ini                   # 可选的地址、端口与界面设置
├── README.md                    # 项目简介与快速开始（EN / 中文）
├── LICENSE                      # GNU AGPL-3.0 开源协议
├── INSTALL_EN.md                # 英文安装指南
├── INSTALL_CN.md                # 本指南
└── DCS_Saved_Games/
    ├── ADD_TO_Export.lua.txt    # 手动配置 Export.lua 用的代码行
    └── Scripts/
        └── dcs-glasspad/        # 全局导出主程序 + lib/ + modules/（启动器会自动安装）
            ├── dcs_glasspad_export.lua
            ├── dcs_glasspad_config.lua
            ├── lib/common.lua
            └── modules/c130j.lua
```

## 快速安装（推荐：使用启动器）

1. 将整个文件夹解压到一个固定位置（例如 `C:\Games\dcs-glasspad\`）。
2. 双击运行 **`dcs-glasspad.exe`**。如弹出 Windows 防火墙提示，勾选 **专用网络** 并点击 **允许访问**。
3. 确认自动检测到的 **存档目录** 和 **游戏目录**。
4. 选择 **模组**（`C-130J-30` 或 `F-16C Viper`）和 **高亮模式**：
   - **无（仅基础导出脚本）：** 保持绿盾且不修改任何游戏文件。
   - **显示器导出（可过绿盾）：** 驾驶 C-130J 时在主屏右下角添加一条小型 CNI 画面，不影响其他机型；勾选 **使用虚拟显示器** 可避免在主屏显示小画面。
   - **游戏补丁（精确高亮）：** 无需在屏幕显示小窗口即可精确同步高亮（游戏更新后需重新点击应用，严格联机服务器可能触发红盾）。
   - **F-16C Viper** 固定使用 **无**：ICP 开关与 DED 直接读取 DCS 标准导出数据，不需要显示器导出或游戏补丁。DED 点阵字体会在启动时自动从你本机 DCS 安装目录的 `ded_font.dds` 生成，仓库不附带任何游戏素材；找不到字库时（例如未选择 DCS 游戏目录）页面会回退到等宽字体；在源码检出中也可运行 `python aircraft/f16c/tools/build_ded_font.py --dcs-dir "<DCS World>"` 手动重建（仅用标准库）。
5. 点击 **应用模式**。
6. 在**同一局域网**的平板或浏览器中打开启动器显示的 **网页地址**（例如 `http://192.168.1.42:8130`）。

## 基本用法（C-130J-30）

- **切换席位：** 点击顶部的 **`PILOT`** 或 **`COPILOT`**。
- **带 `?` 的选项：** 如果高亮和座舱里不一致，直接点击**选项文字**（不是旁边的按钮）即可切换。
- **`RESET`：** 清除当前页面上你手动点过的切换。

## 手动安装导出脚本（可选）

如果不想让启动器自动修改 `Saved Games`：

1. 将 `DCS_Saved_Games\Scripts\dcs-glasspad\` 复制到 `Saved Games\DCS\Scripts\`。
2. 在 `Saved Games\DCS\Scripts\Export.lua` 最末尾追加以下一行（**切勿删除** SRS、Tacview、WinWing 等原有插件的导出行）：
   ```lua
   pcall(function() dofile(lfs.writedir()..[[Scripts\dcs-glasspad\dcs_glasspad_export.lua]]) end)
   ```

## 修改端口（可选）

如果默认端口与其他软件冲突，修改 `dcs-glasspad.exe` 同目录下的 `config.ini`，然后重新点击 **应用模式**（或同步修改 `Saved Games\DCS\Scripts\dcs-glasspad\dcs_glasspad_config.lua`）：

| 方向 | `dcs_glasspad_config.lua` | `config.ini` | 默认值 |
|---|---|---|---|
| DCS → 程序 | `send_host` / `send_port` | `[dcs] recv_host` / `recv_port` | `127.0.0.1:26130` |
| 程序 → DCS | `recv_host` / `recv_port` | `[dcs] send_host` / `send_port` | `127.0.0.1:26131` |
| 浏览器访问地址 | *（不使用）* | `[server] host` / `port` | `0.0.0.0:8130` |

## 常见问题

- **平板/浏览器打不开网页：** 确认两者在同一个局域网内（不要用访客网络），并在 Windows Defender 防火墙的**专用网络**中放行 **TCP `8130`**（或你修改后的端口）。
- **显示 `SERVER OFFLINE`：** 确认 `dcs-glasspad.exe` 仍在运行，且浏览器地址与启动器显示一致。
- **显示 `NO DCS DATA`：** 确认已进入 C-130J-30 座舱、已点击 **应用模式**，并重启了当前 DCS 任务。
- **杀毒软件提示风险：** 程序未签名，首次运行可能被 Windows Defender 或杀毒软件提示，添加信任/白名单即可。
