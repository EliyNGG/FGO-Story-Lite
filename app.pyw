from __future__ import annotations

import gc
import importlib
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
import winsound
import cv2

import core.adb_client as adb_client
import core.battle as battle
import core.bot_core as bot_core
import core.vision as vision


I18N = {
    "zh": {
        "title": "FGO 主线轻助手",
        "status_ready": "状态: 就绪（未运行）",
        "status_story": "状态: 推主线中...",
        "status_interlude": "状态: 刷幕间中...",
        "status_hold": "状态: 长按抽池中...",
        "status_stopped": "状态: 已停止",
        "status_reloaded": "状态: 热重载完成",
        "stage_prefix": "当前关卡: ",
        "emu_label": "模拟器:",
        "emu_values": ["雷电", "MuMu"],
        "vm_label": "实例:",
        "auto_form": "自动编队",
        "topmost": "窗口置顶",
        "zero_ap": "仅0AP安全模式",
        "apple_label": "自动吃苹果:",
        "apple_values": ["不吃", "金苹果", "银苹果", "铜苹果"],
        "limit_label": "上限(个):",
        "btn_start": "开始推主线",
        "btn_interlude": "开始刷幕间",
        "btn_stop": "停止",
        "btn_reload": "热重载",
        "btn_probe": "单帧检测",
        "btn_hold": "长按抽池",
        "log_frame": "运行日志",
        "lang_btn": "EN",
    },
    "en": {
        "title": "FGO-Story-Lite",
        "status_ready": "Status: Ready",
        "status_story": "Status: Main Story...",
        "status_interlude": "Status: Interludes...",
        "status_hold": "Status: Hold Press...",
        "status_stopped": "Status: Stopped",
        "status_reloaded": "Status: Reloaded",
        "stage_prefix": "Stage: ",
        "emu_label": "Emu:",
        "emu_values": ["LDPlayer", "MuMu"],
        "vm_label": "VM:",
        "auto_form": "Auto-Form",
        "topmost": "Topmost",
        "zero_ap": "0-AP Only",
        "apple_label": "Apple:",
        "apple_values": ["Off", "Gold", "Silver", "Bronze"],
        "limit_label": "Max:",
        "btn_start": "Main Story",
        "btn_interlude": "Interludes",
        "btn_stop": "Stop",
        "btn_reload": "Reload",
        "btn_probe": "Probe",
        "btn_hold": "Hold",
        "log_frame": "Logs",
        "lang_btn": "中文",
    },
}

APPLE_INTERNAL_MAP = {
    "不吃": "不吃", "Off": "不吃",
    "金苹果": "金苹果", "Gold": "金苹果",
    "银苹果": "银苹果", "Silver": "银苹果",
    "铜苹果": "铜苹果", "Bronze": "铜苹果",
}


class StoryLiteApp:
    """Minimalist, hot-reloadable GUI for FGO-Story-Lite."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.lang = "zh"
        self._status_key = "status_ready"
        self._current_stage = "--"
        self.root.title(I18N[self.lang]["title"])
        self.root.geometry("590x480")
        self.root.minsize(550, 420)

        self.log_queue: queue.Queue[str] = queue.Queue()
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None

        self.emu_var = tk.StringVar(value="雷电")
        self.vm_var = tk.IntVar(value=0)
        self.auto_form_var = tk.BooleanVar(value=True)
        self.topmost_var = tk.BooleanVar(value=False)
        self.only_zero_ap_var = tk.BooleanVar(value=False)
        self.apple_type_var = tk.StringVar(value="不吃")
        self.apple_limit_var = tk.IntVar(value=0)
        self.status_var = tk.StringVar(value=I18N[self.lang]["status_ready"])
        self.stage_var = tk.StringVar(value=f"{I18N[self.lang]['stage_prefix']}--")

        self.adb: adb_client.MuMuAdbClient | None = None
        self.vis: vision.Vision | None = None

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_logs()
        self.log("[系统] 轻助手已就绪，点击“开始推主线”将自动连接 MuMu。")

    def _build_ui(self) -> None:
        pad = {"padx": 10, "pady": 6}
        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)

        ttk.Label(top, textvariable=self.status_var, font=("Microsoft YaHei UI", 10, "bold")).pack(side="left")
        self.btn_lang = ttk.Button(top, text=I18N[self.lang]["lang_btn"], width=5, command=self._toggle_lang)
        self.btn_lang.pack(side="right", padx=(8, 0))
        ttk.Label(top, textvariable=self.stage_var, font=("Microsoft YaHei UI", 10, "bold"), foreground="#1a6fb5").pack(side="right")

        opt = ttk.Frame(self.root)
        opt.pack(fill="x", padx=10, pady=2)
        self.lbl_emu = ttk.Label(opt, text=I18N[self.lang]["emu_label"])
        self.lbl_emu.pack(side="left")
        self.emu_cb = ttk.Combobox(opt, textvariable=self.emu_var, values=I18N[self.lang]["emu_values"], width=8, state="readonly")
        self.emu_cb.pack(side="left", padx=(4, 10))
        self.emu_cb.bind("<<ComboboxSelected>>", self._on_emu_change)
        self.lbl_vm = ttk.Label(opt, text=I18N[self.lang]["vm_label"])
        self.lbl_vm.pack(side="left")
        ttk.Spinbox(opt, from_=0, to=9, width=4, textvariable=self.vm_var).pack(side="left", padx=(4, 12))
        self.chk_auto_form = ttk.Checkbutton(opt, text=I18N[self.lang]["auto_form"], variable=self.auto_form_var)
        self.chk_auto_form.pack(side="left", padx=(0, 10))
        self.chk_topmost = ttk.Checkbutton(opt, text=I18N[self.lang]["topmost"], variable=self.topmost_var, command=self._toggle_topmost)
        self.chk_topmost.pack(side="left")

        opt2 = ttk.Frame(self.root)
        opt2.pack(fill="x", padx=10, pady=2)
        self.chk_zero_ap = ttk.Checkbutton(opt2, text=I18N[self.lang]["zero_ap"], variable=self.only_zero_ap_var)
        self.chk_zero_ap.pack(side="left", padx=(0, 12))
        self.lbl_apple = ttk.Label(opt2, text=I18N[self.lang]["apple_label"])
        self.lbl_apple.pack(side="left")
        self.apple_cb = ttk.Combobox(
            opt2,
            textvariable=self.apple_type_var,
            values=I18N[self.lang]["apple_values"],
            width=7,
            state="readonly",
        )
        self.apple_cb.pack(side="left", padx=(4, 10))
        self.lbl_limit = ttk.Label(opt2, text=I18N[self.lang]["limit_label"])
        self.lbl_limit.pack(side="left")
        ttk.Spinbox(opt2, from_=0, to=30, width=4, textvariable=self.apple_limit_var).pack(side="left", padx=(4, 0))

        btns = ttk.Frame(self.root)
        btns.pack(fill="x", **pad)
        self.btn_start = ttk.Button(btns, text=I18N[self.lang]["btn_start"], command=lambda: self.start_bot("story"))
        self.btn_start.pack(side="left", expand=True, fill="x", padx=(0, 3))
        self.btn_interlude = ttk.Button(btns, text=I18N[self.lang]["btn_interlude"], command=lambda: self.start_bot("interlude"))
        self.btn_interlude.pack(side="left", expand=True, fill="x", padx=3)
        self.btn_stop = ttk.Button(btns, text=I18N[self.lang]["btn_stop"], command=self.stop_bot, state="disabled")
        self.btn_stop.pack(side="left", expand=True, fill="x", padx=3)
        self.btn_reload = ttk.Button(btns, text=I18N[self.lang]["btn_reload"], command=self.hot_reload)
        self.btn_reload.pack(side="left", expand=True, fill="x", padx=3)
        self.btn_probe = ttk.Button(btns, text=I18N[self.lang]["btn_probe"], command=self.probe_once)
        self.btn_probe.pack(side="left", expand=True, fill="x", padx=3)
        self.btn_hold = ttk.Button(btns, text=I18N[self.lang]["btn_hold"], command=self.start_hold_press)
        self.btn_hold.pack(side="left", expand=True, fill="x", padx=(3, 0))

        self.log_frame = ttk.LabelFrame(self.root, text=I18N[self.lang]["log_frame"])
        self.log_frame.pack(fill="both", expand=True, padx=10, pady=(2, 10))
        self.log_text = tk.Text(self.log_frame, wrap="word", state="disabled", font=("Consolas", 9))
        scroll = ttk.Scrollbar(self.log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)

    def _toggle_lang(self) -> None:
        old_apple_idx = self.apple_cb.current()
        old_emu_idx = self.emu_cb.current()
        self.lang = "en" if self.lang == "zh" else "zh"
        t = I18N[self.lang]
        self.root.title(t["title"])
        self.status_var.set(t[self._status_key])
        self.stage_var.set(f"{t['stage_prefix']}{self._current_stage}")
        self.btn_lang.configure(text=t["lang_btn"])
        self.lbl_emu.configure(text=t["emu_label"])
        self.emu_cb.configure(values=t["emu_values"])
        self.emu_var.set(t["emu_values"][old_emu_idx if old_emu_idx >= 0 else 0])
        self.lbl_vm.configure(text=t["vm_label"])
        self.chk_auto_form.configure(text=t["auto_form"])
        self.chk_topmost.configure(text=t["topmost"])
        self.chk_zero_ap.configure(text=t["zero_ap"])
        self.lbl_apple.configure(text=t["apple_label"])
        self.apple_cb.configure(values=t["apple_values"])
        self.apple_var_set(t["apple_values"][old_apple_idx if old_apple_idx >= 0 else 0])
        self.lbl_limit.configure(text=t["limit_label"])
        self.btn_start.configure(text=t["btn_start"])
        self.btn_interlude.configure(text=t["btn_interlude"])
        self.btn_stop.configure(text=t["btn_stop"])
        self.btn_reload.configure(text=t["btn_reload"])
        self.btn_probe.configure(text=t["btn_probe"])
        self.btn_hold.configure(text=t["btn_hold"])
        self.log_frame.configure(text=t["log_frame"])

    def apple_var_set(self, val: str) -> None:
        self.apple_type_var.set(val)

    def _on_emu_change(self, _event=None) -> None:
        self.vm_var.set(0 if self.emu_var.get() in ("雷电", "LDPlayer") else 1)
        self.adb = None

    def _toggle_topmost(self) -> None:
        self.root.attributes("-topmost", self.topmost_var.get())

    def log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.log_queue.put(f"[{ts}] {msg}")

    def _poll_logs(self) -> None:
        while not self.log_queue.empty():
            line = self.log_queue.get_nowait()
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line + "\n")
            lines = int(self.log_text.index("end-1c").split(".")[0])
            if lines > 300:
                self.log_text.delete("1.0", f"{lines - 300}.0")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        self.root.after(150, self._poll_logs)

    def _on_stage(self, stage: str) -> None:
        self._current_stage = stage
        self.root.after(0, lambda s=stage: self.stage_var.set(f"{I18N[self.lang]['stage_prefix']}{s}"))

    def _on_alert(self, title: str, msg: str) -> None:
        def _show() -> None:
            try:
                winsound.MessageBeep(winsound.MB_ICONHAND)
            except Exception:
                pass
            messagebox.showwarning(title, msg)

        self.root.after(0, _show)

    def _ensure_clients(self) -> tuple[adb_client.MuMuAdbClient, vision.Vision]:
        vm = int(self.vm_var.get())
        emu_type = "leidian" if self.emu_var.get() in ("雷电", "LDPlayer") else "mumu"
        if self.adb is None or self.adb.vm_index != vm or self.adb.emulator_type != emu_type:
            self.adb = adb_client.MuMuAdbClient(vm_index=vm, emulator_type=emu_type)
            serial = self.adb.connect()
            self.log(f"[连接] 已连接 {self.emu_var.get()} #{vm} ({serial})")
        if self.vis is None:
            self.vis = vision.Vision()
            self.log(f"[模板] 已加载 {len(self.vis.templates)} 个界面模板, {len(self.vis.np_skill_templates)} 个NP技能模板")
        return self.adb, self.vis

    def start_bot(self, mode: str = "story") -> None:
        if self.worker and self.worker.is_alive():
            return
        self.stop_event.clear()
        self.btn_start.configure(state="disabled")
        self.btn_interlude.configure(state="disabled")
        self.btn_hold.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self._status_key = "status_interlude" if mode == "interlude" else "status_story"
        self.status_var.set(I18N[self.lang][self._status_key])

        def _run() -> None:
            try:
                adb, vis = self._ensure_clients()
                bot = bot_core.MainStoryBot(
                    adb=adb,
                    vision=vis,
                    log=self.log,
                    on_alert=self._on_alert,
                    auto_formation=self.auto_form_var.get(),
                    on_stage=self._on_stage,
                    mode=mode,
                    only_zero_ap=self.only_zero_ap_var.get(),
                    apple_type=APPLE_INTERNAL_MAP.get(self.apple_type_var.get(), "不吃"),
                    apple_limit=int(self.apple_limit_var.get()),
                )
                cv_err_streak = 0
                while not self.stop_event.is_set():
                    bot.auto_formation = self.auto_form_var.get()
                    bot.only_zero_ap = self.only_zero_ap_var.get()
                    bot.apple_type = APPLE_INTERNAL_MAP.get(self.apple_type_var.get(), "不吃")
                    bot.apple_limit = int(self.apple_limit_var.get())
                    try:
                        if not bot.step(self.stop_event.is_set):
                            break
                        cv_err_streak = 0
                    except cv2.error as cv_exc:
                        cv_err_streak += 1
                        gc.collect()
                        self.log(f"[警告] OpenCV 瞬时异常 ({cv_err_streak}/5)，自动回收内存并重试: {cv_exc}")
                        if cv_err_streak >= 5:
                            raise
                        time.sleep(1.0)
            except Exception as exc:
                self.log(f"[错误] {exc}")
                self._on_alert("运行出错", str(exc))
            finally:
                self.root.after(0, self._on_worker_exit)

        self.worker = threading.Thread(target=_run, daemon=True)
        self.worker.start()

    def _on_worker_exit(self) -> None:
        self.btn_start.configure(state="normal")
        self.btn_interlude.configure(state="normal")
        self.btn_hold.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self._status_key = "status_stopped"
        self.status_var.set(I18N[self.lang][self._status_key])

    def start_hold_press(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        self.stop_event.clear()
        self.btn_start.configure(state="disabled")
        self.btn_interlude.configure(state="disabled")
        self.btn_hold.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self._status_key = "status_hold"
        self.status_var.set(I18N[self.lang][self._status_key])

        def _run_hold() -> None:
            try:
                adb, _ = self._ensure_clients()
                self.log("[长按器] 开始持续长按 (490, 550)，点击“停止”即可松手")
                adb.hold_press(490, 550, self.stop_event.is_set)
            except Exception as exc:
                self.log(f"[错误] {exc}")
                self._on_alert("长按出错", str(exc))
            finally:
                self.root.after(0, self._on_worker_exit)

        self.worker = threading.Thread(target=_run_hold, daemon=True)
        self.worker.start()

    def stop_bot(self) -> None:
        if self.worker and self.worker.is_alive():
            self.stop_event.set()
            self.log("[系统] 正在停止...")

    def hot_reload(self) -> None:
        was_running = bool(self.worker and self.worker.is_alive())
        if was_running:
            self.stop_event.set()
            if self.worker:
                self.worker.join(timeout=3.0)
        try:
            if not getattr(sys, "frozen", False):
                importlib.reload(adb_client)
                importlib.reload(vision)
                importlib.reload(battle)
                importlib.reload(bot_core)
            self.adb = None
            self.vis = vision.Vision()
            self._status_key = "status_reloaded"
            self.status_var.set(I18N[self.lang][self._status_key])
            self.log(f"[系统] 热重载成功（已重新加载模板与核心模块，共 {len(self.vis.templates)} 个模板）")
        except Exception as exc:
            self.log(f"[热重载失败] {exc}")
            messagebox.showerror("热重载失败", str(exc))

    def probe_once(self) -> None:
        def _probe() -> None:
            try:
                adb, vis = self._ensure_clients()
                img = adb.screencap()
                hits = []
                for name in [
                    "defeat_or_revive", "ap_refill", "battle_attack", "command_cards",
                    "party_start", "support_screen", "support_forced", "story_skip",
                    "skip_confirm", "special_support_source_button", "loot_next",
                    "result_next", "post_battle_tap", "map_next",
                ]:
                    ok, score, _, _ = vis.match(name, img, threshold=0.72)
                    if ok:
                        hits.append(f"{name}({score:.2f})")
                arrow = vis.find_next_arrow(img)
                if arrow:
                    hits.append(f"next_arrow{arrow}")
                choice = vis.find_story_choice(img)
                if choice:
                    hits.append(f"story_choice{choice}")
                stage = vis.read_quest_stage(img)
                if stage:
                    self._on_stage(stage)
                    hits.append(f"stage={stage}")
                self.log(f"[检测] 命中: {', '.join(hits) if hits else '未命中特定模板（将走安全推进）'}")
            except Exception as exc:
                self.log(f"[检测失败] {exc}")

        threading.Thread(target=_probe, daemon=True).start()

    def _on_close(self) -> None:
        self.stop_event.set()
        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=1.5)
        self.root.destroy()
        os._exit(0)


def main() -> None:
    root = tk.Tk()
    StoryLiteApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
