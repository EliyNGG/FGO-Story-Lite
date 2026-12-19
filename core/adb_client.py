from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable
import winreg
import cv2
import numpy as np

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


class AdbError(RuntimeError):
    pass


def _get_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _load_config() -> dict:
    cfg_path = _get_app_dir() / "config.json"
    if cfg_path.is_file():
        try:
            return json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _detect_mumu_manager() -> Path:
    cfg = _load_config()
    if cfg.get("mumu_manager_path"):
        p = Path(cfg["mumu_manager_path"])
        if p.is_file():
            return p
    candidates: list[Path] = []
    for drive in ("C:", "D:", "E:", "F:"):
        candidates.extend([
            Path(rf"{drive}\Program Files\Netease\MuMuPlayer-12.0\shell\MuMuManager.exe"),
            Path(rf"{drive}\Program Files\Netease\MuMuPlayer-12.0\nx_main\MuMuManager.exe"),
            Path(rf"{drive}\Program Files\Netease\MuMu Player 12\shell\MuMuManager.exe"),
            Path(rf"{drive}\Program Files\Netease\MuMu Player 12\nx_main\MuMuManager.exe"),
            Path(rf"{drive}\Game Archives\MuMu\nx_main\MuMuManager.exe"),
            Path(rf"{drive}\MuMuPlayer-12.0\nx_main\MuMuManager.exe"),
        ])
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for sub in (
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer-12.0",
            r"SOFTWARE\Netease\MuMuPlayer-12.0",
        ):
            try:
                with winreg.OpenKey(root, sub) as k:
                    inst, _ = winreg.QueryValueEx(k, "InstallLocation")
                    for rel in ("nx_main\\MuMuManager.exe", "shell\\MuMuManager.exe"):
                        candidates.insert(0, Path(inst) / rel)
            except OSError:
                pass
    for c in candidates:
        if c.is_file():
            return c
    return candidates[0]


def _detect_ld_dir() -> Path:
    cfg = _load_config()
    if cfg.get("ld_dir"):
        p = Path(cfg["ld_dir"])
        if (p / "ldconsole.exe").is_file():
            return p
    candidates: list[Path] = []
    for drive in ("C:", "D:", "E:", "F:"):
        candidates.extend([
            Path(rf"{drive}\leidian\LDPlayer9"),
            Path(rf"{drive}\leidian\LDPlayer14"),
            Path(rf"{drive}\Program Files\leidian\LDPlayer9"),
            Path(rf"{drive}\Program Files\leidian\LDPlayer14"),
            Path(rf"{drive}\Game Archives\leidian\LDPlayer14"),
            Path(rf"{drive}\LDPlayer\LDPlayer9"),
        ])
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for sub in (r"SOFTWARE\leidian\LDPlayer9", r"SOFTWARE\leidian\LDPlayer"):
            try:
                with winreg.OpenKey(root, sub) as k:
                    inst, _ = winreg.QueryValueEx(k, "InstallDir")
                    candidates.insert(0, Path(inst))
            except OSError:
                pass
    for c in candidates:
        if (c / "ldconsole.exe").is_file():
            return c
    return candidates[0]


class MuMuAdbClient:
    """Fast, console-free MuMu / LDPlayer ADB client for 1600x900 FGO automation."""

    def __init__(
        self,
        manager_path: str | None = None,
        vm_index: int = 1,
        emulator_type: str = "mumu",
        ld_dir: str | None = None,
    ) -> None:
        self.emulator_type = emulator_type
        self.manager_path = Path(manager_path) if manager_path else _detect_mumu_manager()
        self.ld_dir = Path(ld_dir) if ld_dir else _detect_ld_dir()
        self.vm_index = vm_index
        self.adb_path = (
            self.ld_dir / "adb.exe" if emulator_type == "leidian" else self.manager_path.with_name("adb.exe")
        )
        self.serial: str | None = None

    def _run(self, args: list[str], timeout: float = 10.0) -> subprocess.CompletedProcess:
        return subprocess.run(
            args,
            capture_output=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )

    def connect(self) -> str:
        if self.emulator_type == "leidian":
            return self._connect_leidian()
        return self._connect_mumu()

    def _connect_leidian(self) -> str:
        ldconsole = self.ld_dir / "ldconsole.exe"
        if not ldconsole.is_file():
            raise AdbError(f"未找到 ldconsole.exe: {ldconsole}")
        if not self.adb_path.is_file():
            raise AdbError(f"未找到 adb.exe: {self.adb_path}")

        res = self._run([str(ldconsole), "list2"], timeout=8.0)
        if res.returncode != 0:
            raise AdbError("读取雷电模拟器列表失败")
        lines = res.stdout.decode("gbk", errors="replace").splitlines()
        found_running = False
        for line in lines:
            parts = line.strip().split(",")
            if len(parts) >= 5 and parts[0].isdigit() and int(parts[0]) == self.vm_index:
                if parts[4] != "1":
                    raise AdbError(f"雷电模拟器 #{self.vm_index} 尚未启动")
                found_running = True
                break
        if not found_running:
            raise AdbError(f"未找到雷电模拟器实例 #{self.vm_index}")

        tcp_port = 5555 + self.vm_index * 2
        # LDPlayer binds 0.0.0.0:5555 while MuMu #0 binds 127.0.0.1:5555; connecting via LAN IP hits LDPlayer cleanly
        lan_ips = []
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in lan_ips:
                    lan_ips.append(ip)
        except OSError:
            pass

        for ip in lan_ips:
            target = f"{ip}:{tcp_port}"
            conn = self._run([str(self.adb_path), "connect", target], timeout=6.0)
            out = conn.stdout.decode("utf-8", errors="replace").lower()
            if "connected" in out:
                self.serial = target
                return self.serial

        expected_serial = f"emulator-{5554 + self.vm_index * 2}"
        devs = self._run([str(self.adb_path), "devices"], timeout=8.0).stdout.decode("utf-8", errors="replace")
        if expected_serial not in devs:
            self._run([str(self.adb_path), "connect", f"127.0.0.1:{tcp_port}"], timeout=8.0)
            devs = self._run([str(self.adb_path), "devices"], timeout=8.0).stdout.decode("utf-8", errors="replace")
            if expected_serial not in devs and f"127.0.0.1:{tcp_port}" in devs:
                expected_serial = f"127.0.0.1:{tcp_port}"
        self.serial = expected_serial
        return self.serial

    def _connect_mumu(self) -> str:
        if not self.manager_path.is_file():
            raise AdbError(f"未找到 MuMuManager.exe: {self.manager_path}")
        if not self.adb_path.is_file():
            raise AdbError(f"未找到 adb.exe: {self.adb_path}")

        res = self._run([str(self.manager_path), "info", "-v", str(self.vm_index)], timeout=8.0)
        if res.returncode != 0:
            raise AdbError(f"读取 MuMu #{self.vm_index} 信息失败")

        info = json.loads(res.stdout.decode("utf-8", errors="replace"))
        if not info.get("is_android_started"):
            raise AdbError(f"MuMu #{self.vm_index} ({info.get('name', '')}) 尚未启动")

        host = info.get("adb_host_ip") or "127.0.0.1"
        port = info.get("adb_port")
        if not port:
            raise AdbError(f"未获取到 MuMu #{self.vm_index} 的 ADB 端口")

        self.serial = f"{host}:{port}"
        conn = self._run([str(self.adb_path), "connect", self.serial], timeout=8.0)
        out = conn.stdout.decode("utf-8", errors="replace").strip()
        if conn.returncode != 0 and "connected" not in out.lower():
            raise AdbError(f"ADB 连接 {self.serial} 失败: {out}")
        return self.serial

    def _ensure_serial(self) -> str:
        if not self.serial:
            return self.connect()
        return self.serial

    def screencap(self) -> np.ndarray:
        serial = self._ensure_serial()
        for attempt in range(2):
            res = self._run([str(self.adb_path), "-s", serial, "exec-out", "screencap", "-p"], timeout=8.0)
            if res.returncode != 0 or not res.stdout or not res.stdout.startswith(b"\x89PNG"):
                if attempt == 0:
                    time.sleep(0.2)
                    continue
                raise AdbError("ADB 截图失败")
            arr = np.frombuffer(res.stdout, dtype=np.uint8)
            try:
                img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            except cv2.error:
                img = None
            if img is None:
                if attempt == 0:
                    time.sleep(0.2)
                    continue
                raise AdbError("截图解码失败")
            h, w = img.shape[:2]
            if (w, h) != (1600, 900):
                img = cv2.resize(img, (1600, 900), interpolation=cv2.INTER_AREA)
            return img
        raise AdbError("ADB 截图失败")

    def tap(self, x: int, y: int) -> None:
        serial = self._ensure_serial()
        self._run(
            [str(self.adb_path), "-s", serial, "shell", "input", "tap", str(int(x)), str(int(y))],
            timeout=5.0,
        )

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 450) -> None:
        serial = self._ensure_serial()
        self._run(
            [
                str(self.adb_path),
                "-s",
                serial,
                "shell",
                "input",
                "swipe",
                str(int(x1)),
                str(int(y1)),
                str(int(x2)),
                str(int(y2)),
                str(int(duration_ms)),
            ],
            timeout=6.0,
        )

    def hold_press(self, x: int, y: int, stop_flag: Callable[[], bool], chunk_ms: int = 600000) -> None:
        """Continuously hold down at (x, y) until stop_flag() returns True."""
        serial = self._ensure_serial()
        while not stop_flag():
            proc = subprocess.Popen(
                [
                    str(self.adb_path),
                    "-s",
                    serial,
                    "shell",
                    "input",
                    "swipe",
                    str(int(x)),
                    str(int(y)),
                    str(int(x)),
                    str(int(y)),
                    str(int(chunk_ms)),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
            )
            while proc.poll() is None:
                if stop_flag():
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    return
                time.sleep(0.15)
            time.sleep(0.25)
