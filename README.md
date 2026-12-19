# FGO-Story-Lite

[中文说明](#中文说明) | [English Guide](#english-guide)

---

## 中文说明

自用的轻量级 **FGO（BGO）主线推图 & 0 AP 幕间清理脚本**，放出来给有需要的人自取。  
基于 ADB + OpenCV + 轻量 OCR，适配 **Windows + MuMu / 雷电模拟器（`1600×900`）**，不依赖固定队伍配置，适合小号补主线和 0 AP 活动期间挂机清幕间。

---

## 配队与助战实际机制（重要）

脚本本身不维护复杂的阵容表，战斗通关率主要靠**游戏自带的「自动编队」+ Box 练度**：

1. **助战逻辑**：只扫描助战列表**第一屏**的 3 个位置，按「好友 > 宝石翁 > 高等级（120级）> 5宝」打分挑选；遇到锁助战/客将直接选第一位。
2. **自动编队规律**：FGO 自身的自动编队大致是**优先克制职阶，其次狂阶**，同时很看重从者等级。如果狂阶光炮（如 100~120 级狂伊吹、源赖光、娄希）等级高于克制从者，系统通常会优先把狂阶排进前排。
3. **Box 整理建议**：
   - 尽量在常用 Box 里保留几名高练度光炮打手 + **宝石翁 / 虚数魔术**。
   - 如果高等级纯辅助从者（如杀狐、C呆等）经常被自动编队塞进前排拖慢输出，可以**暂时放进灵基保管室**，让前排尽量全是光炮。
   - 自动编队无法兼顾羁绊刷取，请自行取舍。
4. **实机效果**：开启 `自动编队` 和 `仅0AP安全模式` 后，日常清幕间的挂机连续性比较高，基本能实现 3 光炮首回合齐开宝具平推：

![自动编队阵容示例](docs/auto_formation_example.jpg)
![首回合三宝具示例](docs/three_np_example.jpg)

---

## 使用说明

### 1. 环境与启动
- 模拟器分辨率设为 **`1600 × 900`**（16:9 横屏），游戏内建议开启宝具高速、关闭技能确认弹窗。
- **绿包运行**：前往 [Releases](https://github.com/EliyNGG/FGO-Story-Lite/releases) 下载 `FGO-Story-Lite-win64.zip`，解压后双击 `FGO-Story-Lite.exe`。
- **源码运行**：`pip install -r requirements.txt` 后双击 `启动主线助手.bat`（或运行 `app.pyw`）。
- **模拟器路径**：自动探测常见目录与注册表中的 MuMu / 雷电路径；若未检测到，可复制 `config.example.json` 为 `config.json` 手动填写 `mumu_manager_path` 或 `ld_dir`。

### 2. 两种模式
- **主线模式（`开始推主线`）**：
  - 需先手动点进要推进的章节大地图再点开始；当前章节推完后自动停止，切下一章需手动进图再点一次。
  - 战斗逻辑：非 NP 技能先放，NP 满 100% 时保留充能技能；宝具优先从左到右，其次 3 红 / 同色 / QAB。
  - 遇到战败直接安全停止并弹窗提醒（截图存放在 `runs/`），绝不碰圣晶石或令咒。
- **幕间模式（`开始刷幕间`）**：
  - 终端、迦勒底之门、幕间列表、特异点地图任意位置均可直接启动，支持嵌套跳转型幕间（`前往故事的舞台`）与列表双向折返扫描。
  - 建议配合 `仅0AP安全模式` 在 **0 AP 活动期间**使用。
  - 打不过的幕间会自动执行 3 步安全撤退，并截取从者头像存入 `templates/skipped_interludes/` 永久跳过，继续刷下一个（想重打删掉对应 PNG 即可）。
  - 遇到 BGO 「该支援角色不存在」退回登录页弹窗时，会自动点退出重登并回到幕间续刷。

### 3. 界面选项

| 选项 / 按钮 | 说明 |
| :--- | :--- |
| `模拟器` / `实例` | 选择 `MuMu` 或 `雷电` 及多开实例编号 |
| `自动编队` | 进本前点击游戏内「自动编队」 |
| `仅0AP安全模式` | 默认关闭（允许消耗自然 AP）；开启后仅放行 `AP 0` 关卡，遇到耗体力弹窗立即停止 |
| `自动吃苹果` / `上限(个)` | 默认 `不吃`（`0`）；可选 `金/银/铜苹果` 及数量上限，带三重校验严格隔离圣晶石 |
| `热重载` | 源码版可重载 `core/` 与模板；`.exe` 版可重载外部 `templates/` 模板 |
| `单帧检测` / `长按抽池` | 当前帧模板调试 / 抽无限池长按辅助 |

---

## 目录结构

```text
FGO-Story-Lite/
├── app.pyw                 # GUI 主入口
├── 启动主线助手.bat          # 源码一键启动
├── config.example.json       # 自定义模拟器路径配置示例
├── requirements.txt          # Python 依赖
├── docs/                     # README 配图
├── core/                     # adb_client / vision / battle / bot_core
├── templates/                # 界面与按钮模板（skipped_interludes/ 存跳过头像）
└── runs/                     # 战败/异常现场截图
```

---

## 免责声明与说明

- **原理与安全性**：本工具仅基于系统层截屏（`ADB screencap`）与图像/OCR 识别模拟常规触摸点击，**不读取游戏内存、不注入进程、不修改客户端文件、也不拦截或伪造网络协议**，技术原理上与普通连点器一致，日常自用风险极低。
- **使用条款提示**：尽管如此，任何自动化操作在形式上仍可能涉及游戏服务条款限制，请自行评估并承担使用后果。
- **代码来源**：本项目大部分代码与工程逻辑在 **Gemini** 辅助下编写，仅供个人学习与减负参考，按“现状”免费开源分享。

---

## English Guide

A lightweight, personal-use **Fate/Grand Order (BGO / Simplified Chinese client)** automation runner for **Main Story** and **0-AP Interludes**, built with ADB + OpenCV + lightweight OCR for **Windows + MuMu / LDPlayer (`1600×900`)**.

> **Note for International Users**: UI templates and OCR rules are currently tailored for the **BGO (Simplified Chinese)** client at `1600×900`. It does not rely on fixed team setups and is shared as-is for anyone who finds it useful.

### Team & Support Tips
- **Support Selection**: Scans only the **first screen (top 3 slots)** of the support list and scores by `Friend > Kaleidoscope > Lv.120 > NP5` (falls back to slot 1 when NPC/forced support is locked).
- **In-Game Auto-Formation**: FGO's built-in auto-formation generally prioritizes class advantage first, then Berserkers, heavily favoring higher servant levels. If your AoE Berserkers (e.g., Summer Ibuki, Raikou, Louhi) are higher-level than class-advantage units, they are usually placed in the front row.
- **Box Setup**: Keep strong AoE wave-clearers + **Kaleidoscope / Imaginary Element** in your active Box. If high-level pure supports keep getting pulled into the front row by auto-formation, move them into the **Second Archive** temporarily. Bond farming cannot be controlled with auto-formation.

### Quick Start
1. Set your MuMu or LDPlayer resolution to **`1600 × 900`** (16:9 landscape).
2. **Portable EXE (Recommended)**: Download `FGO-Story-Lite-win64.zip` from [Releases](https://github.com/EliyNGG/FGO-Story-Lite/releases), extract it, and run `FGO-Story-Lite.exe`.
3. **From Source**: Run `pip install -r requirements.txt`, then launch `app.pyw` (or `启动主线助手.bat`).
4. **Custom Emulator Path (Optional)**: Emulator paths are auto-detected via Windows Registry and common folders; if not found, copy `config.example.json` to `config.json` and fill in `mumu_manager_path` or `ld_dir`.

### Modes & Safety Options
- **Main Story (`开始推主线`)**: Enter the target chapter map first, then start. Stops automatically when the current chapter map finishes or on defeat (saves a screenshot in `runs/`, never spends SQ/Command Spells).
- **Interlude (`开始刷幕间`)**: Can be started from Terminal, Chaldea Gate, Interlude list, or Singularity maps. Handles nested singularity jumps and `Support not found` re-login recovery. On defeat, it safely retreats (3-step confirmation, no SQ/Command Spells) and saves the servant portrait into `templates/skipped_interludes/` to skip permanently (delete the PNG to retry later).
- **`0-AP Safety Mode` (`仅0AP安全模式`)**: Off by default (natural AP allowed). When enabled, only `AP 0` quests are allowed and any AP-cost prompt stops the bot.
- **`Auto Apple Refill` (`自动吃苹果` / `上限`)**: Off (`0`) by default. Supports Gold / Silver / Bronze apples up to a set limit with triple OCR + icon isolation to ensure **Saint Quartz is never clicked**.

### Disclaimer
- **Visual-Only Mechanism**: Uses only OS-level `ADB screencap`, OpenCV/OCR, and `input tap` — no memory reading, no process injection, no APK modification, and no packet tampering. Technically comparable to a standard auto-clicker, with very low risk for personal use.
- **Terms & Attribution**: Any automation may still conflict with game ToS; use at your own discretion. Most of the codebase and logic were written with the assistance of **Gemini**.
