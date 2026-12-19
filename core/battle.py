from __future__ import annotations

from itertools import combinations
import time
from typing import Callable
import cv2
import numpy as np

from .adb_client import MuMuAdbClient
from .vision import Vision

SKILL_X = [
    [85, 199, 313],
    [485, 599, 713],
    [885, 999, 1113],
]
SKILL_Y = 718

NP_BAR_ROIS = [
    (135, 853, 315, 870),
    (535, 853, 715, 870),
    (935, 853, 1115, 870),
]

TARGET_POINTS = [(350, 470), (800, 470), (1250, 470)]
NP_CARD_POINTS = [(500, 250), (800, 250), (1100, 250)]
CMD_CARD_POINTS = [(160, 625), (480, 625), (800, 625), (1120, 625), (1440, 625)]


class BattleController:
    """Turn-based battle controller: Non-NP skills -> NP check -> NP skills -> Attack & Cards."""

    def __init__(self, adb: MuMuAdbClient, vision: Vision, log: Callable[[str], None]) -> None:
        self.adb = adb
        self.vision = vision
        self.log = log

    def is_np_ready(self, img: np.ndarray, slot: int, dimmed: bool = False) -> bool:
        x0, y0, x1, y1 = NP_BAR_ROIS[slot]
        v_min = 110 if dimmed else 155
        bar = img[y0:y1, x0:x1]
        hsv = cv2.cvtColor(bar, cv2.COLOR_BGR2HSV)
        gold = cv2.inRange(hsv, np.array([14, 55, v_min]), np.array([45, 255, 255]))
        cyan200 = cv2.inRange(hsv, np.array([75, 45, v_min + 25]), np.array([100, 255, 255]))
        ready_px = cv2.bitwise_or(gold, cyan200)
        return float(np.max(np.mean(ready_px > 0, axis=1))) >= 0.45

    def is_skill_ready(self, img: np.ndarray, slot: int, idx: int) -> bool:
        cx, cy = SKILL_X[slot][idx], SKILL_Y
        crop = img[cy - 30 : cy + 30, cx - 30 : cx + 30]
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        mean_s = float(np.mean(hsv[:, :, 1]))
        mean_v = float(np.mean(hsv[:, :, 2]))
        return mean_v >= 155 and mean_s >= 32

    def is_np_skill(self, img: np.ndarray, slot: int, idx: int) -> bool:
        cx, cy = SKILL_X[slot][idx], SKILL_Y
        crop = img[cy - 34 : cy + 34, cx - 34 : cx + 34]
        for _, tmpl in self.vision.np_skill_templates:
            th, tw = tmpl.shape[:2]
            if crop.shape[0] >= th and crop.shape[1] >= tw:
                res = cv2.matchTemplate(crop, tmpl, cv2.TM_CCOEFF_NORMED)
                if float(cv2.minMaxLoc(res)[1]) >= 0.78:
                    return True
        return False

    def _cast_skill(self, slot: int, idx: int, target_slot: int = 0) -> bool:
        cx, cy = SKILL_X[slot][idx], SKILL_Y
        self.adb.tap(cx, cy)
        time.sleep(0.28)
        img = self.adb.screencap()

        # Confirm skill dialog if enabled in game settings
        ok_confirm, _, kx, ky = self.vision.match("auto_formation_decide", img, roi=(700, 450, 1250, 750), threshold=0.78)
        if ok_confirm:
            self.adb.tap(kx, ky)
            time.sleep(0.25)
            img = self.adb.screencap()

        # Target selection popup
        ok_target, _, _, _ = self.vision.match("skill_target_support", img, threshold=0.75)
        if ok_target:
            tx, ty = TARGET_POINTS[target_slot]
            self.adb.tap(tx, ty)
            time.sleep(0.20)

        # Tap safe left blank area to accelerate skill animation
        self.adb.tap(120, 320)
        deadline = time.time() + 6.0
        while time.time() < deadline:
            time.sleep(0.18)
            cur = self.adb.screencap()
            ok_close, _, clx, cly = self.vision.match("skill_unavailable_close", cur, threshold=0.78)
            if ok_close:
                self.adb.tap(clx, cly)
                time.sleep(0.20)
                return False
            ok_atk, _, _, _ = self.vision.match("battle_attack", cur, threshold=0.75)
            if ok_atk:
                return True
        return True

    def take_turn(self, stop_flag: Callable[[], bool]) -> None:
        img = self.adb.screencap()
        non_np_list: list[tuple[int, int]] = []
        np_list: list[tuple[int, int]] = []

        for s in range(3):
            for k in range(3):
                if self.is_skill_ready(img, s, k):
                    if self.is_np_skill(img, s, k):
                        np_list.append((s, k))
                    else:
                        non_np_list.append((s, k))

        # 1) Cast all non-NP skills first
        for s, k in non_np_list:
            if stop_flag():
                return
            self.log(f"[战斗] 释放非NP技能: 位置{s+1}-技能{k+1}")
            self._cast_skill(s, k, target_slot=0)

        # 2) Re-check frontline NP readiness; only cast NP skills when NP < 100%
        if np_list and not stop_flag():
            img = self.adb.screencap()
            np_ready = [self.is_np_ready(img, s) for s in range(3)]
            self.log(f"[战斗] 宝具就绪状态: {np_ready}")
            for s, k in np_list:
                if stop_flag():
                    return
                if np_ready[s]:
                    self.log(f"[战斗] 位置{s+1} NP已满100%，保留NP技能{k+1}")
                    continue
                target = next((i for i, ready in enumerate(np_ready) if not ready), 0)
                self.log(f"[战斗] 位置{s+1} NP不足100%，释放NP技能{k+1}")
                self._cast_skill(s, k, target_slot=target)
                img = self.adb.screencap()
                np_ready = [self.is_np_ready(img, i) for i in range(3)]

        if stop_flag():
            return

        # 3) Tap Attack
        img = self.adb.screencap()
        np_ready = [self.is_np_ready(img, s) for s in range(3)]
        ok_atk, _, ax, ay = self.vision.match("battle_attack", img, threshold=0.75)
        if not ok_atk:
            ax, ay = 1420, 745
        self.adb.tap(ax, ay)

        # Wait for command cards
        for _ in range(8):
            if stop_flag():
                return
            time.sleep(0.28)
            cur = self.adb.screencap()
            ok_cards, _, _, _ = self.vision.match_any(
                ["command_cards_back", "command_cards"],
                cur,
                roi=(1300, 780, 1600, 900),
                threshold=0.72,
            )
            if ok_cards:
                self.pick_cards(cur, stop_flag, np_ready=np_ready)
                return

    def _card_color(self, img: np.ndarray, cx: int, cy: int, is_np: bool = False) -> str:
        if not is_np and all(c in self.vision.card_templates for c in ("B", "A", "Q")):
            patch = img[cy + 20 : min(900, cy + 145), max(0, cx - 105) : min(1600, cx + 105)]
            best_c, best_s = None, 0.0
            for c in ("B", "A", "Q"):
                bgr, mask = self.vision.card_templates[c]
                if patch.shape[0] >= bgr.shape[0] and patch.shape[1] >= bgr.shape[1]:
                    res = cv2.matchTemplate(patch, bgr, cv2.TM_CCORR_NORMED, mask=mask)
                    score = float(cv2.minMaxLoc(res)[1])
                    if score > best_s:
                        best_c, best_s = c, score
            if best_c and best_s >= 0.85:
                return best_c

        y0 = cy + 10 if is_np else cy + 35
        y1 = min(900, cy + 115) if is_np else min(900, cy + 135)
        patch = img[y0:y1, max(0, cx - 95) : min(1600, cx + 95)]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        b = cv2.countNonZero(cv2.bitwise_or(
            cv2.inRange(hsv, np.array([0, 80, 70]), np.array([12, 255, 255])),
            cv2.inRange(hsv, np.array([165, 80, 70]), np.array([180, 255, 255])),
        ))
        a = cv2.countNonZero(cv2.inRange(hsv, np.array([98, 80, 70]), np.array([130, 255, 255])))
        q = cv2.countNonZero(cv2.inRange(hsv, np.array([42, 80, 70]), np.array([82, 255, 255])))
        return max([("B", b), ("A", a), ("Q", q)], key=lambda x: x[1])[0]

    def plan_cards(
        self,
        img: np.ndarray,
        np_ready: list[bool] | None = None,
    ) -> tuple[list[tuple[int, int, int, str]], list[tuple[int, int, int, str]]]:
        """Return (chosen_nps, chosen_cmds) with disabled/stunned cards filtered out."""
        if np_ready is None:
            np_ready = [self.is_np_ready(img, i, dimmed=True) for i in range(3)]
        chosen_nps: list[tuple[int, int, int, str]] = []
        for i, (nx, ny) in enumerate(NP_CARD_POINTS):
            if not np_ready[i]:
                continue
            roi = (max(0, nx - 130), max(0, ny - 130), min(1600, nx + 130), min(900, ny + 130))
            disabled, _, _, _ = self.vision.match_any(
                ["card_disabled_text", "card_action_disabled_text", "np_card_sealed_text", "np_card_error_text"],
                img,
                roi=roi,
                threshold=0.72,
            )
            if disabled:
                continue
            chosen_nps.append((i, nx, ny, self._card_color(img, nx, ny, is_np=True)))

        chosen_nps = chosen_nps[:3]
        need = 3 - len(chosen_nps)
        if need <= 0:
            return chosen_nps, []

        usable_cmds: list[tuple[int, int, int, str, float]] = []
        fallback_cmds: list[tuple[int, int, int, str, float]] = []
        for idx, (cx, cy) in enumerate(CMD_CARD_POINTS):
            roi = (max(0, cx - 130), max(0, cy - 130), min(1600, cx + 130), min(900, cy + 130))
            disabled, _, _, _ = self.vision.match_any(
                ["card_disabled_text", "card_action_disabled_text"],
                img,
                roi=roi,
                threshold=0.72,
            )
            seal_patch = img[562:610, max(0, cx - 85) : max(0, cx - 25)]
            seal_hsv = cv2.cvtColor(seal_patch, cv2.COLOR_BGR2HSV)
            seal_green = cv2.inRange(seal_hsv, np.array([45, 170, 180]), np.array([78, 255, 255]))
            is_sealed = float(np.count_nonzero(seal_green)) / seal_green.size >= 0.008
            color = self._card_color(img, cx, cy, is_np=False)
            affinity = 0.0
            aff_roi = img[max(0, cy - 150) : max(0, cy - 60), min(1600, cx + 5) : min(1600, cx + 125)]
            for aff_name, delta in (("weak", 5.0), ("resist", -5.0)):
                if aff_name in self.vision.card_templates:
                    tmpl_aff, _ = self.vision.card_templates[aff_name]
                    if aff_roi.shape[0] >= tmpl_aff.shape[0] and aff_roi.shape[1] >= tmpl_aff.shape[1]:
                        if float(cv2.minMaxLoc(cv2.matchTemplate(aff_roi, tmpl_aff, cv2.TM_CCOEFF_NORMED))[1]) >= 0.78:
                            affinity = delta
                            break
            if disabled or is_sealed:
                fallback_cmds.append((idx, cx, cy, color, affinity))
            else:
                usable_cmds.append((idx, cx, cy, color, affinity))

        pool = usable_cmds if len(usable_cmds) >= need else usable_cmds + fallback_cmds
        np_colors = [c for _, _, _, c in chosen_nps]
        color_rank = {"B": 3.0, "A": 2.0, "Q": 1.0}

        best_combo: tuple[tuple[int, int, int, str, float], ...] = ()
        best_score = -999.0
        for combo in combinations(pool, need):
            hand = np_colors + [c for _, _, _, c, _ in combo]
            chain_bonus = 0.0
            if len(hand) == 3:
                if hand == ["B", "B", "B"]:
                    chain_bonus = 100.0
                elif len(set(hand)) == 3:
                    chain_bonus = 80.0
                elif len(set(hand)) == 1:
                    chain_bonus = 60.0
            tie = sum(color_rank[c] + aff for _, _, _, c, aff in combo)
            score = chain_bonus + tie
            if score > best_score:
                best_score = score
                best_combo = combo

        return chosen_nps, [(idx, cx, cy, c) for idx, cx, cy, c, _ in best_combo]

    def pick_cards(
        self,
        img: np.ndarray,
        stop_flag: Callable[[], bool],
        np_ready: list[bool] | None = None,
    ) -> None:
        chosen_nps, chosen_cmds = self.plan_cards(img, np_ready=np_ready)
        for i, nx, ny, color in chosen_nps:
            if stop_flag():
                return
            self.log(f"[战斗] 释放 {i+1}号位宝具 ({color})")
            self.adb.tap(nx, ny)
            time.sleep(0.14)

        if chosen_cmds:
            desc = " ".join(f"{idx+1}({c})" for idx, _, _, c in chosen_cmds)
            self.log(f"[战斗] 选择指令卡: {desc}")
        for _, cx, cy, _ in chosen_cmds:
            if stop_flag():
                return
            self.adb.tap(cx, cy)
            time.sleep(0.14)

        # Self-healing guard: if still stuck on command_cards (e.g., an NP wasn't selectable), pick 3 normal cards
        time.sleep(0.45)
        if not stop_flag():
            after = self.adb.screencap()
            ok_still, _, _, _ = self.vision.match_any(
                ["command_cards_back", "command_cards"],
                after,
                roi=(1300, 780, 1600, 900),
                threshold=0.72,
            )
            if ok_still:
                self.log("[战斗] 选卡未完成，兜底补选普通指令卡")
                _, fallback_cmds = self.plan_cards(after, np_ready=[False, False, False])
                for _, cx, cy, _ in fallback_cmds:
                    if stop_flag():
                        return
                    self.adb.tap(cx, cy)
                    time.sleep(0.22)
