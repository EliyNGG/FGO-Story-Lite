from __future__ import annotations

from datetime import datetime
import gc
from pathlib import Path
import sys
import time
from typing import Callable

import cv2
import numpy as np

from .adb_client import MuMuAdbClient
from .battle import BattleController
from .vision import Vision


class MainStoryBot:
    """Lightweight state machine dedicated to FGO main story progression."""

    def __init__(
        self,
        adb: MuMuAdbClient,
        vision: Vision,
        log: Callable[[str], None],
        on_alert: Callable[[str, str], None],
        auto_formation: bool = True,
        on_stage: Callable[[str], None] | None = None,
        mode: str = "story",
        only_zero_ap: bool = False,
        apple_type: str = "不吃",
        apple_limit: int = 0,
    ) -> None:
        self.adb = adb
        self.vision = vision
        self.log = log
        self.on_alert = on_alert
        self.auto_formation = auto_formation
        self.on_stage = on_stage
        self.mode = mode
        self.only_zero_ap = only_zero_ap
        self.apple_type = apple_type
        self.apple_limit = apple_limit
        self._apples_used = 0
        self._step_count = 0
        self.battle = BattleController(adb, vision, log)
        base_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
        self.runs_dir = base_dir / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self._auto_formed_this_quest = False
        self._blank_ticks = 0
        self._interlude_scroll_dir = "up"
        self._interlude_empty_sweeps = 0
        self._empty_node_ticks = 0
        self._pending_interlude_portraits: list[np.ndarray] = []

    def _save_snapshot(self, prefix: str, img) -> str:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self.runs_dir / f"{prefix}_{ts}.png"
        cv2.imencode(".png", img)[1].tofile(str(path))
        return str(path)

    def _handle_ap_refill(self, img, ok_ap_btn: bool, ax: int, ay: int) -> bool:
        """Safely consume an apple up to apple_limit while strictly isolating Saint Quartz."""
        if self.only_zero_ap:
            self.log("[安全] 已开启 '仅0AP安全模式'，检测到消耗AP弹窗，已安全停止。")
            self.on_alert("0AP安全拦截", "已开启仅0AP安全模式，检测到当前关卡需要消耗AP，已安全停止。")
            return False
        if self.apple_type == "不吃" or self.apple_limit <= 0:
            snap = self._save_snapshot("ap_empty", img)
            self.log(f"[提示] 检测到体力不足弹窗，当前未开启自动吃苹果，已安全停止。截图: {snap}")
            self.on_alert("体力不足", "检测到体力不足弹窗，已安全停止，未消耗苹果/圣晶石。")
            return False
        if self._apples_used >= self.apple_limit:
            self.log(f"[提示] 已达本轮吃苹果上限 ({self._apples_used}/{self.apple_limit})，安全停止。")
            self.on_alert("体力不足", f"已达自动吃苹果上限 ({self._apples_used}/{self.apple_limit})，已安全停止。")
            return False

        if ok_ap_btn:
            self.log(f"[体力] 点击 '回复AP' ({ax}, {ay})")
            self.adb.tap(ax, ay)
            time.sleep(1.2)
            img = self.adb.screencap()

        hdr = self.vision._ocr_line(img[35:135, 560:1040])
        if not any(k in hdr for k in ("行动力", "回复", "道具")):
            self.log(f"[安全] 未识别到行动力回复列表标题 ({hdr!r})，取消操作并停止。")
            self.on_alert("体力恢复异常", "未识别到行动力回复列表，已安全停止。")
            return False

        target_map = {
            "金苹果": ("黄金",),
            "银苹果": ("白银",),
            "铜苹果": ("赤铜",),
        }
        keywords = target_map.get(self.apple_type, ())
        if not keywords:
            return False

        clicked_row = False
        for scroll_try in range(2):
            for y0, y1 in [(175, 335), (355, 515), (535, 695)]:
                # Anti-SQ Guard 1: never touch Saint Quartz row
                ok_sq, _, _, _ = self.vision.match("ap_sq_icon", img, roi=(360, y0, 560, y1), threshold=0.75)
                if ok_sq:
                    continue
                row_txt = self.vision._ocr_line(img[y0:y1, 520:1050])
                if "圣晶" in row_txt or "晶石" in row_txt:
                    continue
                matched = any(k in row_txt for k in keywords)
                if not matched and self.apple_type == "金苹果":
                    matched, _, _, _ = self.vision.match("ap_gold_icon", img, roi=(360, y0, 560, y1), threshold=0.85)
                if matched:
                    row_v = float(np.mean(cv2.cvtColor(img[y0 + 15 : y1 - 15, 520:1150], cv2.COLOR_BGR2HSV)[:, :, 2]))
                    if row_v < 140.0 or "0个" in row_txt:
                        self.log(f"[提示] {self.apple_type} 库存不足 (亮度 {row_v:.0f})，安全停止。")
                        self.adb.tap(800, 775)
                        self.on_alert("苹果不足", f"所选 {self.apple_type} 数量为 0，已安全停止。")
                        return False
                    self.log(f"[体力] 选择 {self.apple_type} ({y0}~{y1})")
                    self.adb.tap(800, (y0 + y1) // 2)
                    clicked_row = True
                    break
            if clicked_row:
                break
            if scroll_try == 0:
                self.adb.swipe(800, 620, 800, 260, 400)
                time.sleep(0.8)
                img = self.adb.screencap()

        if not clicked_row:
            self.log(f"[提示] 未找到可用 {self.apple_type}，安全停止。")
            self.adb.tap(800, 775)
            self.on_alert("未找到苹果", f"未在回复列表中找到可用 {self.apple_type}，已安全停止。")
            return False

        time.sleep(1.0)
        conf_img = self.adb.screencap()
        conf_txt = self.vision._ocr_line(conf_img[210:340, 420:1180])
        # Anti-SQ Guard 2: confirmation dialog MUST contain '果实' and NEVER '圣晶' / '晶石'
        if "圣晶" in conf_txt or "晶石" in conf_txt or "果实" not in conf_txt:
            self.log(f"[安全] 二次确认文字校验未通过 ({conf_txt!r})，立即点击取消！")
            self.adb.tap(540, 775)
            self.on_alert("安全拦截", f"吃苹果二次确认异常 ({conf_txt})，已自动取消并停止。")
            return False

        ok_dec, _, dx, dy = self.vision.match("ap_decide_btn", conf_img, roi=(850, 720, 1260, 830), threshold=0.86)
        if not ok_dec:
            self.log("[安全] 未匹配到 '决定' 按钮，点击取消并停止。")
            self.adb.tap(540, 775)
            return False

        self.adb.tap(dx, dy)
        self._apples_used += 1
        self.log(f"[体力] 已确认使用 1 个{self.apple_type} (本轮 {self._apples_used}/{self.apple_limit})")
        time.sleep(1.5)
        return True

    def step(self, stop_flag: Callable[[], bool]) -> bool:
        """Execute one state-machine tick. Return False to stop the bot."""
        self._step_count += 1
        if self._step_count % 200 == 0:
            gc.collect()
        img = self.adb.screencap()

        # 1. Safety stops / Interlude auto-retreat on defeat
        dark_overlay = float(np.mean(img[100:200, 300:600])) < 85.0
        ok_retreat, r_score, rx, ry = self.vision.match("retreat_btn", img, roi=(150, 340, 1000, 720), threshold=0.86)
        ok_rconf, _, rcx, rcy = (
            self.vision.match("retreat_confirm_btn", img, roi=(850, 420, 1360, 600), threshold=0.88)
            if dark_overlay
            else (False, 0.0, 0, 0)
        )
        ok_rdone, _, rdx, rdy = (
            self.vision.match("retreat_done_close_btn", img, roi=(550, 640, 1050, 780), threshold=0.88)
            if dark_overlay
            else (False, 0.0, 0, 0)
        )
        if ok_rconf or ok_rdone:
            hdr = self.vision._ocr_line(img[140:320, 600:1000])
            if "撤退" not in hdr:
                ok_rconf = False
                ok_rdone = False
        ok_defeat, score, _, _ = self.vision.match("defeat_or_revive", img, threshold=0.78)
        if (ok_retreat and dark_overlay) or ok_rconf or ok_rdone or ok_defeat:
            if self.mode == "interlude" and (ok_retreat or ok_rconf or ok_rdone):
                if ok_retreat:
                    self.log(f"[幕间] 检测到战败续关弹窗 (匹配度 {r_score:.2f})，点击撤退 ({rx}, {ry})")
                    self.adb.tap(rx, ry)
                    time.sleep(1.0)
                    img2 = self.adb.screencap()
                    ok_rconf, _, rcx, rcy = self.vision.match("retreat_confirm_btn", img2, roi=(850, 420, 1360, 600), threshold=0.82)
                if ok_rconf:
                    self.log(f"[幕间] 点击撤退二次确认 '决定' ({rcx}, {rcy})")
                    self.adb.tap(rcx, rcy)
                    time.sleep(3.0)
                    img3 = self.adb.screencap()
                    ok_rdone, _, rdx, rdy = self.vision.match("retreat_done_close_btn", img3, roi=(550, 640, 1050, 780), threshold=0.82)
                if ok_rdone:
                    self.log(f"[幕间] 点击撤退完成 '关闭' ({rdx}, {rdy})")
                    self.adb.tap(rdx, rdy)
                    time.sleep(2.0)

                saved_count = 0
                for p in self._pending_interlude_portraits:
                    self.vision.save_skipped_portrait(p, label="defeat")
                    saved_count += 1
                self._pending_interlude_portraits.clear()
                self.log(f"[幕间] 已安全撤退并记录 {saved_count} 张跳过头像至 skipped_interludes，继续下一个幕间")
                return True

            snap = self._save_snapshot("defeat", img)
            msg = f"检测到战败/复活界面 (匹配度 {max(score, r_score):.2f})，已安全停止！现场截图: {snap}"
            self.log(f"[警报] {msg}")
            self.on_alert("战斗失败提醒", msg)
            return False

        ok_ap_btn, _, ax, ay = self.vision.match("ap_refill_btn", img, roi=(850, 640, 1280, 770), threshold=0.84)
        ok_ap, _, _, _ = self.vision.match("ap_refill", img, threshold=0.78)
        if (ok_ap_btn and dark_overlay) or ok_ap:
            return self._handle_ap_refill(img, ok_ap_btn, ax, ay)

        # Recover from BGO "支援不存在" / session-expired error dialog -> Title Screen -> Home
        ok_sm, sm_score, smx, smy = self.vision.match("support_missing_exit_btn", img, roi=(550, 640, 1050, 780), threshold=0.84)
        if ok_sm:
            err_txt = self.vision._ocr_line(img[375:455, 420:1180])
            if "不存在" in err_txt or sm_score >= 0.90:
                self.log(f"[恢复] 检测到 '支援不存在' 弹窗 ({err_txt or f'score={sm_score:.2f}'})，点击退出 ({smx}, {smy}) 准备重连")
                self._pending_interlude_portraits.clear()
                self.adb.tap(smx, smy)
                time.sleep(3.5)
                return True

        # 2. Battle screens
        ok_atk, _, _, _ = self.vision.match("battle_attack", img, threshold=0.76)
        if ok_atk:
            self._auto_formed_this_quest = False
            self.battle.take_turn(stop_flag)
            time.sleep(1.2)
            return True

        ok_cards, _, _, _ = self.vision.match_any(
            ["command_cards_back", "command_cards"],
            img,
            roi=(1300, 780, 1600, 900),
            threshold=0.72,
        )
        if ok_cards:
            self.battle.pick_cards(img, stop_flag)
            time.sleep(1.2)
            return True

        ok_target, _, _, _ = self.vision.match("skill_target_support", img, threshold=0.75)
        if ok_target:
            self.adb.tap(350, 470)
            time.sleep(0.5)
            return True

        # 3. Modals & popups (close/confirm safely before checking underlying party_start)
        ok_detail, _, dx, dy = self.vision.match_any(
            ["battle_detail_close_bb", "battle_detail_close"],
            img,
            roi=(950, 10, 1300, 170),
            threshold=0.75,
        )
        if ok_detail:
            self.log(f"[弹窗] 关闭从者状态详情 ({dx}, {dy})")
            self.adb.tap(dx, dy)
            time.sleep(0.6)
            return True

        tut_name, _, tx, ty = self.vision.match_any(
            ["popup_close_x", "tutorial_close"],
            img,
            roi=(1380, 0, 1600, 180),
            threshold=0.80,
        )
        if tut_name:
            self.log(f"[弹窗] 识别到弹窗关闭按钮 ({tx}, {ty})")
            self.adb.tap(tx, ty)
            time.sleep(0.8)
            return True

        popup_name, _, px, py = self.vision.match_any(
            ["auto_formation", "auto_formation_simple", "auto_formation_decide"],
            img,
            roi=(800, 600, 1320, 790),
            threshold=0.80,
        )
        if popup_name:
            self.log(f"[编队弹窗] 点击 {popup_name} ({px}, {py})")
            self.adb.tap(px, py)
            time.sleep(1.0)
            return True

        ok_detail, _, dx, dy = self.vision.match_any(
            ["battle_detail_close_bb", "battle_detail_close"],
            img,
            roi=(950, 10, 1300, 170),
            threshold=0.75,
        )
        if ok_detail:
            self.log(f"[弹窗] 关闭从者状态详情 ({dx}, {dy})")
            self.adb.tap(dx, dy)
            time.sleep(0.6)
            return True

        tut_name, _, tx, ty = self.vision.match_any(
            ["popup_close_x", "tutorial_close"],
            img,
            roi=(1380, 0, 1600, 180),
            threshold=0.80,
        )
        if tut_name:
            self.log(f"[弹窗] 识别到弹窗关闭按钮 ({tx}, {ty})")
            self.adb.tap(tx, ty)
            time.sleep(0.8)
            return True

        popup_name, _, px, py = self.vision.match_any(
            [
                "special_support_source_button",
                "skill_unavailable_close",
                "battle_detail_close",
                "skip_confirm",
                "quest_confirm_start",
                "quest_no_battle_start",
                "special_quest_start",
            ],
            img,
            threshold=0.86,
        )
        if popup_name:
            self.log(f"[弹窗] 识别到 {popup_name}，点击 ({px}, {py})")
            self.adb.tap(px, py)
            time.sleep(0.8)
            return True

        # 4. Post-battle settlement & friend request (check loot/result buttons first)
        loot_name, _, lx, ly = self.vision.match_any(
            ["loot_next", "result_next", "post_battle_tap", "post_battle_tap_bright", "post_battle_tap_glow", "post_battle_tap_glow_wide"],
            img,
            threshold=0.76,
        )
        if loot_name:
            self._pending_interlude_portraits.clear()
            self._empty_node_ticks = 0
            self.log(f"[结算] {loot_name} -> 点击 ({lx}, {ly})")
            self.adb.tap(lx, ly)
            time.sleep(0.6)
            return True

        ok_fr, _, _, _ = self.vision.match("friend_request", img, threshold=0.86)
        if ok_fr:
            self.log("[结算] 关闭好友申请弹窗")
            self.adb.tap(412, 770)
            time.sleep(0.7)
            return True

        # 5. Party formation screen (队伍确认)
        ok_party, _, sx, sy = self.vision.match("party_start", img, threshold=0.76)
        if ok_party:
            if self.auto_formation and not self._auto_formed_this_quest and self.vision.is_auto_formation_enabled(img):
                self.log("[编队] 检测到可用自动编队按钮，点击自动编队")
                self._auto_formed_this_quest = True
                self.adb.tap(368, 848)
                time.sleep(1.0)
                confirm_img = self.adb.screencap()
                p_name, _, dx, dy = self.vision.match_any(
                    ["auto_formation", "auto_formation_simple", "auto_formation_decide"],
                    confirm_img,
                    roi=(800, 600, 1320, 790),
                    threshold=0.78,
                )
                if p_name:
                    self.adb.tap(dx, dy)
                    time.sleep(1.0)
                else:
                    self.adb.tap(1080, 700)
                    time.sleep(1.0)
                return True
            self.log(f"[编队] 点击开始任务 ({sx}, {sy})")
            self.adb.tap(sx, sy)
            time.sleep(1.8)
            return True

        # 6. Support selection (check full support screen first so friends beat slot-1 NPCs)
        ok_sup, _, _, _ = self.vision.match("support_screen", img, threshold=0.76)
        if ok_sup:
            self._auto_formed_this_quest = False
            sx, sy, desc = self.vision.pick_support_row(img)
            self.log(f"[助战] 选择 {desc}")
            self.adb.tap(sx, sy)
            time.sleep(1.0)
            return True

        ok_forced, _, _, _ = self.vision.match("support_forced", img, threshold=0.76)
        if ok_forced:
            self._auto_formed_this_quest = False
            self.log("[助战] 强制助战，选择第一位")
            self.adb.tap(800, 320)
            time.sleep(1.0)
            return True

        # 7. Story dialogue choices (check BEFORE skip: mandatory branch choices keep a grayed-out '跳过' button visible)
        choice = self.vision.find_story_choice(img)
        if choice:
            self.log(f"[剧情] 选择对话选项 {choice}")
            self.adb.tap(*choice)
            time.sleep(0.7)
            return True

        skip_pos = self.vision.find_story_skip(img)
        if skip_pos:
            skx, sky = skip_pos
            self.log("[剧情] 点击右上角跳过")
            self.adb.tap(skx, sky)
            time.sleep(0.65)
            after = self.adb.screencap()
            ok_conf, _, cx, cy = self.vision.match("skip_confirm", after, threshold=0.75)
            if ok_conf:
                self.adb.tap(cx, cy)
            elif not self.vision.find_story_choice(after):
                # Fallback to standard "是" center in 1600x900 if template threshold missed
                self.adb.tap(1044, 698)
            time.sleep(0.8)
            return True

        # 8. Map navigation: ONLY run when '菜单' button confirms we are on a map screen
        on_map, _, _, _ = self.vision.match("map_menu", img, roi=(1300, 750, 1600, 900), threshold=0.75)
        if on_map:
            if self.mode == "interlude":
                action = self.vision.find_interlude_action(img)
                if action:
                    kind, coords, desc = action
                    self._auto_formed_this_quest = False
                    if kind == "to_terminal":
                        self._empty_node_ticks += 1
                        if self._empty_node_ticks < 2:
                            self.log("[幕间] 等待特异点节点关卡列表加载完成...")
                            time.sleep(1.0)
                            return True
                        self._empty_node_ticks = 0
                        self.log(f"[幕间] {desc}")
                        self.adb.tap(coords[0], coords[1])
                        time.sleep(0.6)
                        self.adb.tap(coords[2], coords[3])
                        self._interlude_empty_sweeps = 0
                    elif kind == "gate_scroll_up":
                        self._empty_node_ticks = 0
                        self.log(f"[幕间] {desc}")
                        self.adb.swipe(coords[0], coords[1], coords[2], coords[3], 500)
                    elif kind == "tap":
                        if "返回幕间物语总表" in desc:
                            self._empty_node_ticks += 1
                            if self._empty_node_ticks < 2:
                                self.log("[幕间] 等待特异点节点关卡列表加载完成...")
                                time.sleep(1.2)
                                return True
                        self._empty_node_ticks = 0
                        self.log(f"[幕间] {desc} {coords}")
                        if any(k in desc for k in ("AP 0", "前往故事的舞台")) and self.vision.last_candidate_portrait is not None:
                            self._pending_interlude_portraits = (self._pending_interlude_portraits + [self.vision.last_candidate_portrait])[-2:]
                        self.adb.tap(coords[0], coords[1])
                        if "进入幕间物语" in desc:
                            # Entering Interlude from Chaldea Gate often lands at the bottom
                            self._interlude_scroll_dir = "up"
                        self._interlude_empty_sweeps = 0
                    else:
                        direction_label = "向上" if self._interlude_scroll_dir == "up" else "向下"
                        self.log(f"[幕间] {direction_label}滑动幕间列表")
                        if self._interlude_scroll_dir == "up":
                            self.adb.swipe(1150, 280, 1150, 650, 500)
                        else:
                            self.adb.swipe(1150, 650, 1150, 280, 500)
                        time.sleep(0.7)
                        after = self.adb.screencap()
                        diff = float(np.mean(cv2.absdiff(img[150:710, 780:1520], after[150:710, 780:1520])))
                        if diff < 3.0:
                            self._interlude_scroll_dir = "down" if self._interlude_scroll_dir == "up" else "up"
                            self._interlude_empty_sweeps += 1
                            next_label = "向下" if self._interlude_scroll_dir == "down" else "向上"
                            self.log(f"[幕间] 已到列表边界，切换为{next_label}滑动")
                            if self._interlude_empty_sweeps >= 2:
                                self.log("[幕间] 已完整扫描上下列表，未发现可刷取的幕间关卡，自动停止。")
                                self.on_alert("幕间刷取完成", "已扫描全部幕间列表，剩余关卡均未开放或已完成。")
                                return False
                    time.sleep(1.0)
                    return True
            else:
                if self.on_stage:
                    stage = self.vision.read_quest_stage(img)
                    if stage:
                        self.on_stage(stage)
                arrow_pos = self.vision.find_next_arrow(img)
                if arrow_pos:
                    if self.only_zero_ap:
                        has_ap0 = bool(self.vision._find_all("interlude_ap0", img, roi=(720, 120, 1540, 740), threshold=0.72))
                        if not has_ap0:
                            banner_txt = self.vision._ocr_line(img[160:420, 780:1450])
                            has_ap0 = "AP0" in banner_txt.replace(" ", "").upper() or "消耗0" in banner_txt.replace(" ", "")
                        if not has_ap0:
                            self.log("[安全] 已开启 '仅0AP安全模式'，当前关卡未检测到 AP 0，已安全停止。")
                            self.on_alert("0AP安全拦截", "已开启仅0AP安全模式，当前关卡可能消耗AP，已安全停止。")
                            return False
                    self._auto_formed_this_quest = False
                    self.log(f"[地图] 识别到 '下一个' 箭头，点击节点 {arrow_pos}")
                    self.adb.tap(*arrow_pos)
                    time.sleep(1.1)
                    return True

        ok_map, _, mx, my = self.vision.match_any(["map_next", "map_next_arrow", "title_tap", "loading_tap"], img, threshold=0.76)
        if ok_map:
            self.log(f"[界面] 点击 {ok_map} ({mx}, {my})")
            self.adb.tap(mx, my)
            time.sleep(1.0)
            return True

        # 9. Safe blank tap to advance loading/dialogue
        self._blank_ticks += 1
        if self._blank_ticks % 5 == 1:
            self.log("[推进] 等待加载或剧情中...")
        self.adb.tap(1095, 58)
        time.sleep(0.8)
        return True
