# FGO-Story-Lite

**English** | [简体中文](README_zh.md)

A lightweight, personal-use **Fate/Grand Order (BGO / Simplified Chinese client)** automation runner for **Main Story** and **0-AP Interludes**, built with ADB + OpenCV + lightweight OCR for **Windows + MuMu / LDPlayer (`1600×900`)**.

> **Note for International Users**: UI templates and OCR rules are currently tailored for the **BGO (Simplified Chinese)** client at `1600×900`. It does not rely on fixed team setups and is shared as-is for anyone who finds it useful.

---

## Team & Support Tips

- **Support Selection**: Scans only the **first screen (top 3 slots)** of the support list and scores by `Friend > Kaleidoscope > Lv.120 > NP5` (falls back to slot 1 when NPC/forced support is locked).
- **In-Game Auto-Formation**: FGO's built-in auto-formation generally prioritizes class advantage first, then Berserkers, heavily favoring higher servant levels. If your AoE Berserkers (e.g., Summer Ibuki, Raikou, Louhi) are higher-level than class-advantage units, they are usually placed in the front row.
- **Box Setup**:
  - Keep strong AoE wave-clearers + **Kaleidoscope / Imaginary Element** in your active Box.
  - If high-level pure supports keep getting pulled into the front row by auto-formation, move them into the **Second Archive** temporarily.
  - Bond farming cannot be controlled with auto-formation.

![Auto-Formation Example](docs/auto_formation_example.jpg)
![Turn 1 Triple NP Example](docs/three_np_example.jpg)

---

## Quick Start

1. Set your MuMu or LDPlayer resolution to **`1600 × 900`** (16:9 landscape). Enable fast NP animations and disable skill confirmation popups in-game for best speed.
2. **Portable EXE (Recommended)**: Download `FGO-Story-Lite-win64.zip` from [Releases](https://github.com/EliyNGG/FGO-Story-Lite/releases), extract it, and run `FGO-Story-Lite.exe`.
3. **From Source**: Run `pip install -r requirements.txt`, then launch `app.pyw` (or `启动主线助手.bat`).
4. **Custom Emulator Path (Optional)**: Emulator paths are auto-detected via Windows Registry and common folders; if not found, copy `config.example.json` to `config.json` and fill in `mumu_manager_path` or `ld_dir`.

---

## Modes & Safety Options

- **Main Story (`开始推主线`)**: Enter the target chapter map first, then start. Stops automatically when the current chapter map finishes or on defeat (saves a screenshot in `runs/`, never spends SQ/Command Spells).
- **Interlude (`开始刷幕间`)**: Can be started from Terminal, Chaldea Gate, Interlude list, or Singularity maps. Handles nested singularity jumps (`前往故事的舞台`) and `Support not found` re-login recovery. On defeat, it safely retreats (3-step confirmation, no SQ/Command Spells) and saves the servant portrait into `templates/skipped_interludes/` to skip permanently (delete the PNG to retry later).
- **`0-AP Safety Mode` (`仅0AP安全模式`)**: Off by default (natural AP allowed). When enabled, only `AP 0` quests are allowed and any AP-cost prompt stops the bot.
- **`Auto Apple Refill` (`自动吃苹果` / `上限`)**: Off (`0`) by default. Supports Gold / Silver / Bronze apples up to a set limit with triple OCR + icon isolation to ensure **Saint Quartz is never clicked**.
- **Hot Reload (`热重载`)**: Reloads `core/` modules + templates from source, or external `templates/` in the `.exe` build.

---

## Disclaimer & Attribution

- **Visual-Only Mechanism**: Uses only OS-level `ADB screencap`, OpenCV/OCR, and `input tap` — no memory reading, no process injection, no APK modification, and no packet tampering. Technically comparable to a standard auto-clicker, with very low risk for personal use.
- **Terms & Attribution**: Any automation may still conflict with game ToS; use at your own discretion. Most of the codebase and logic were written with the assistance of **Gemini**.
