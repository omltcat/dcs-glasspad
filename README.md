# DCS GlassPad

[English](#dcs-glasspad) | [中文](#dcs-glasspad-中文)

Use DCS World cockpit panels on your tablet, phone, or another browser over your LAN.  
Currently supports **C-130J-30** (**CNI-MU** and **Autopilot / AFCS** panel).

An experimental **F-16C Block 50 – Volfrax** module (created by Volfrax and ChatGPT) is also included. Its MFD and EHSI pictures are captured from DCS's display-export viewports using Windows Graphics Capture; this is a work in progress, **not the final result** or a native cockpit-texture implementation. See [aircraft/f16c/README.md](aircraft/f16c/README.md) for preview images, usage, hardware requirements and the RWR/display limitations.

- **Download (Releases):** https://github.com/omltcat/dcs-glasspad/releases
- **Bug Reports & Feedback (Issues):** https://github.com/omltcat/dcs-glasspad/issues
- **Detailed Install Guide:** [docs/INSTALL_EN.md](docs/INSTALL_EN.md)
- **Developer Docs:** [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)
- **Adding a New Aircraft (Human & AI Guide):** [docs/ADDING_AIRCRAFT.md](docs/ADDING_AIRCRAFT.md) · [AGENTS.md](AGENTS.md)
- **Build a cockpit panel:** [First panel](docs/UI_GETTING_STARTED.md) · [Panel Studio](panel_studio/README.md) · [Control behavior](docs/UI_PRIMITIVES.md) · [Visual catalog](docs/UI_PRIMITIVE_VISUALS.md)

## Quick Start

1. Download the latest `.zip` from the [Releases](https://github.com/omltcat/dcs-glasspad/releases) page and extract the whole folder somewhere permanent (for example, `C:\Games\dcs-glasspad\`).
2. Double-click **`dcs-glasspad.exe`**. If Windows Firewall asks, allow access on **Private networks**.
3. Confirm your **Saved Games** and **DCS Install** folders (auto-detected on startup).
4. Pick your **Module** (`C-130J-30`) and a **Highlight Mode** (see below), then click **Apply Mode**.
5. On your tablet or another browser on the **same LAN**, open the **Web URL** shown in the launcher (for example, `http://192.168.1.42:8130`).
   - *Tip (iPad Safari):* Tap **Share → Add to Home Screen** for a full-screen panel without browser bars.

## Highlight Modes & Integrity Check Options

While the DCS C-130J module can export the texts on the CMI-MU screen, it does not share which texts are currently highlighted. We have a few options to solve this. You can choose whichever option fits how you fly (all of them can be reverted easily):

- **None (Base Export Only):** Leaves all DCS game files untouched and stays Integrity Check (IC) safe. Some switches show a small `?` — tap the option text to flip the highlight to match your cockpit.
- **Display Export (IC Safe Option):** Leaves DCS game files untouched and stays IC safe. Automatically reads highlights from a small C-130J display strip on your main monitor, or off-screen if you enable **Use Virtual Display**.
- **Game Patch (Exact Highlights):** Gives exact highlights with nothing added to your screen. Because it modifies one C-130J file, it may fail strict multiplayer Integrity Check and is reset after DCS updates (click **Apply Mode** again afterward).

## Basic Usage & Uninstall

- **Switch seats:** Tap **`PILOT`** or **`COPILOT`** at the top.
- **Swap panels:** Tap the corner swap key (⇄) beside the CNI-MU display to swap the display and keypad sides.
- **Refresh:** Tap the reload icon (**↻**) at the top right to pull updated UI files without closing the iPad Home Screen app.
- **Switches with `?`:** Tap the **option text** directly (not the side button) to match your cockpit.
- **`RESET`:** Clears your manual taps on the current page.
- **Uninstall:** Click **Uninstall All** in the launcher to cleanly remove DCS GlassPad scripts, display outputs, and the game patch (other addons like SRS and Tacview are not touched).

## License

- This project is licensed under the [GNU AGPL-3.0](LICENSE). 
- The bundled Virtual Display Driver (`drivers/vdd/`) is licensed under the [MIT License](drivers/vdd/LICENSE_VDD.txt). 
- The following bundled offline fonts (`frontend/fonts/`) are licensed under the [SIL Open Font License 1.1](frontend/fonts/OFL.txt):
  - B612 Mono, Barlow Condensed, Jost, DSEG7 Classic, DSEG14 Classic, Matrix Mono, and Sixteen Mono

---

# DCS GlassPad 中文

通过局域网在平板、手机或其他浏览器上使用 DCS World 座舱面板。  
当前支持 **C-130J-30**（**CNI-MU** 与 **自动驾驶 / AFCS** 面板）。

另含实验性的 **F-16C Block 50 – Volfrax** 模块（由 Volfrax 与 ChatGPT 制作）。它的 MFD 与 EHSI 画面由 Windows Graphics Capture 从 DCS 的显示器导出视口采集，属于进行中的工作，**并非最终结果**，也不是原生的座舱纹理输出。效果图、使用方法、硬件要求及 RWR／显示器限制见 [aircraft/f16c/README.md](aircraft/f16c/README.md)。

- **下载（Releases）：** https://github.com/omltcat/dcs-glasspad/releases
- **问题反馈（Issues）：** https://github.com/omltcat/dcs-glasspad/issues
- **详细安装指南：** [docs/INSTALL_CN.md](docs/INSTALL_CN.md)
- **开发者文档：** [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)
- **添加新机型指南（开发者与 AI 助手）：** [docs/ADDING_AIRCRAFT.md](docs/ADDING_AIRCRAFT.md) · [AGENTS.md](AGENTS.md)
- **制作座舱面板：** [入门指南](docs/UI_GETTING_STARTED.md) · [Panel Studio](panel_studio/README.md) · [控件行为](docs/UI_PRIMITIVES.md) · [外观与图层](docs/UI_PRIMITIVE_VISUALS.md)

## 快速开始

1. 前往 [Releases](https://github.com/omltcat/dcs-glasspad/releases) 下载最新压缩包，并将整个文件夹解压到一个固定位置（例如 `C:\Games\dcs-glasspad\`）。
2. 双击运行 **`dcs-glasspad.exe`**。如弹出 Windows 防火墙提示，勾选 **专用网络** 并点击 **允许访问**。
3. 确认自动检测到的 **存档目录** 和 **游戏目录**。
4. 选择 **模组**（`C-130J-30`）和 **高亮模式**（见下方说明），然后点击 **应用模式**。
5. 在**同一局域网**的平板或浏览器中打开启动器显示的 **网页地址**（例如 `http://192.168.1.42:8130`）。
   - *小提示（iPad Safari）：* 点击 **分享 → 添加到主屏幕**，可全屏无边框使用。

## 高亮模式与联机完整性检测（绿盾）选项

虽然 DCS C-130J 模组可以导出 CNI-MU 屏幕上的文字，但它不输出哪些文字当前被高亮选择。我们有几种方式绕开这一限制，你可以根据自己的偏好选择（均可一键恢复）：

- **无（仅基础导出脚本）：** 不修改任何 DCS 游戏文件，可过绿盾。部分选项会显示小 `?`，点击文字可手动对齐座舱状态。
- **显示器导出（可选绿盾方案）：** 不修改任何 DCS 游戏文件，可过绿盾。驾驶 C-130J 时通过主屏幕右下角的小画面自动识别高亮；勾选 **使用虚拟显示器** 可避免在主屏显示小画面。
- **游戏补丁（精确高亮）：** 无需在屏幕显示小画面即可精确同步所有高亮。由于会修改一个 C-130J 游戏文件，严格的联机服务器上可能无法通过绿盾，且 DCS 更新后会被还原（更新后重新点击 **应用模式** 即可）。

## 基本用法与卸载

- **切换席位：** 点击顶部的 **`PILOT`** 或 **`COPILOT`**。
- **交换面板：** 点击 CNI-MU 屏幕角落的交换键（⇄），可左右互换屏幕与键盘位置。
- **刷新页面：** 点击右上角的刷新图标（**↻**），无需关闭 iPad 主屏幕应用即可立即拉取最新界面。
- **带 `?` 的选项：** 直接点击**选项文字**（不是旁边的按钮）即可对齐座舱高亮。
- **`RESET`：** 清除当前页面上手动点过的切换。
- **卸载：** 在启动器中点击 **全部卸载**，即可干净移除 DCS GlassPad 脚本、显示输出和游戏补丁（不会影响 SRS、Tacview 等其他插件）。

## 开源协议

- 本项目基于 [GNU AGPL-3.0](LICENSE) 协议开源。
- 内置的虚拟显示器驱动（`drivers/vdd/`）采用 [MIT 协议](drivers/vdd/LICENSE_VDD.txt)。
- 下述内置的离线字体（`frontend/fonts/`）采用 [SIL Open Font License 1.1](frontend/fonts/OFL.txt) 协议：
  - B612 Mono、Barlow Condensed、Jost、DSEG7 Classic、DSEG14 Classic、Matrix Mono 与 Sixteen Mono
