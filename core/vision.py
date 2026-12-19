from __future__ import annotations

from pathlib import Path
import re
import sys
import cv2
import numpy as np


class Vision:
    """1600x900 template matching + HSV map/button/choice detectors."""

    def __init__(self, template_dir: Path | str | None = None) -> None:
        if template_dir:
            base = Path(template_dir)
        elif getattr(sys, "frozen", False):
            base = Path(sys.executable).resolve().parent / "templates"
        else:
            base = Path(__file__).resolve().parent.parent / "templates"
        self.template_dir = base
        from datetime import datetime
        self._dt = datetime
        self.templates: dict[str, np.ndarray] = {}
        self.np_skill_templates: list[tuple[str, np.ndarray]] = []
        self.card_templates: dict[str, tuple[np.ndarray, np.ndarray | None]] = {}
        self.skipped_dir = self.template_dir / "skipped_interludes"
        self.skipped_dir.mkdir(parents=True, exist_ok=True)
        self.skipped_templates: list[tuple[str, np.ndarray]] = []
        self.last_candidate_portrait: np.ndarray | None = None
        self._ocr = None
        self.reload_templates()

    def reload_templates(self) -> None:
        self.templates.clear()
        self.np_skill_templates.clear()
        self.card_templates.clear()
        self.skipped_templates.clear()
        if self.template_dir.is_dir():
            for p in self.template_dir.glob("*.png"):
                img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    self.templates[p.stem] = img
        np_dir = self.template_dir / "np_skills"
        if np_dir.is_dir():
            for p in np_dir.glob("*.png"):
                img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    self.np_skill_templates.append((p.stem, img))
        cards_dir = self.template_dir / "cards"
        if cards_dir.is_dir():
            for p in cards_dir.glob("*.png"):
                raw = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_UNCHANGED)
                if raw is not None:
                    if raw.ndim == 3 and raw.shape[2] == 4:
                        self.card_templates[p.stem] = (raw[:, :, :3], raw[:, :, 3])
                    else:
                        self.card_templates[p.stem] = (raw, None)
        if self.skipped_dir.is_dir():
            for p in sorted(self.skipped_dir.glob("*.png")):
                img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    self.skipped_templates.append((p.stem, img))

    def match(
        self,
        name: str,
        img: np.ndarray,
        roi: tuple[int, int, int, int] | None = None,
        threshold: float = 0.80,
    ) -> tuple[bool, float, int, int]:
        tmpl = self.templates.get(name)
        if tmpl is None:
            return False, 0.0, 0, 0
        x0, y0, x1, y1 = roi if roi else (0, 0, img.shape[1], img.shape[0])
        crop = img[y0:y1, x0:x1]
        th, tw = tmpl.shape[:2]
        if crop.shape[0] < th or crop.shape[1] < tw:
            return False, 0.0, 0, 0
        res = cv2.matchTemplate(crop, tmpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        cx = x0 + max_loc[0] + tw // 2
        cy = y0 + max_loc[1] + th // 2
        return max_val >= threshold, float(max_val), cx, cy

    def match_any(
        self,
        names: list[str],
        img: np.ndarray,
        roi: tuple[int, int, int, int] | None = None,
        threshold: float = 0.80,
    ) -> tuple[str | None, float, int, int]:
        best_name, best_score, best_x, best_y = None, 0.0, 0, 0
        for name in names:
            ok, score, cx, cy = self.match(name, img, roi=roi, threshold=threshold)
            if ok and score > best_score:
                best_name, best_score, best_x, best_y = name, score, cx, cy
        return best_name, best_score, best_x, best_y

    def find_next_arrow(self, img: np.ndarray) -> tuple[int, int] | None:
        """Find orange-yellow '下一个' arrow on open maps (1600x900) and return pin/banner center below it."""
        # 1) Prioritize open right-hand quest banner '下一个' (like Ordeal Call quest list)
        ok_banner, _, bx, by = self.match("map_next", img, roi=(720, 100, 1120, 260), threshold=0.68)
        if ok_banner:
            return bx + 120, by + 60
        ok_b_arrow, _, bax, bay = self.match("map_next_arrow", img, roi=(720, 100, 1120, 260), threshold=0.65)
        if ok_b_arrow:
            return bax + 120, bay + 40

        # 2) Check map pin '下一个' arrow
        ok_arrow, _, ax, ay = self.match("map_next_arrow", img, roi=(150, 90, 1480, 620), threshold=0.65)
        if ok_arrow:
            return ax, min(700, ay + 125)
        ok_next, _, nx, ny = self.match("map_next", img, roi=(150, 90, 1480, 620), threshold=0.68)
        if ok_next:
            return nx, min(700, ny + 140)

        # 3) HSV fallback (strictly exclude Master portrait bottom-left and Menu bottom-right)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, np.array([12, 140, 180]), np.array([28, 255, 255]))
        mask[:110, :] = 0
        mask[600:, :] = 0
        mask[520:, :460] = 0
        mask[:, :150] = 0
        mask[:, 1480:] = 0
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cands: list[tuple[float, int, int]] = []
        for c in contours:
            x, y, w, h = cv2.boundingRect(c)
            area = cv2.contourArea(c)
            if 35 <= w <= 140 and 12 <= h <= 50 and 1.6 <= (w / h) <= 5.5 and area >= 220:
                cx, cy = x + w // 2, y + h + 125
                if 740 <= cx <= 1050 and y <= 210:
                    return cx + 100, y + h + 45
                cands.append((area, cx, min(700, cy)))
        if not cands:
            return None
        cands.sort(reverse=True)
        return cands[0][1], cands[0][2]

    def is_auto_formation_enabled(self, img: np.ndarray) -> bool:
        """Check if bottom-left '自动编队' button is bright blue/cyan (clickable, not grayed out)."""
        roi = img[810:885, 310:425]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        blue_mask = cv2.inRange(hsv, np.array([90, 90, 100]), np.array([125, 255, 255]))
        ratio = float(np.count_nonzero(blue_mask)) / blue_mask.size
        return ratio >= 0.18

    def find_story_choice(self, img: np.ndarray) -> tuple[int, int] | None:
        """Detect dark dialogue choice bar in center of story screen (1600x900)."""
        roi = img[150:680, 160:1440]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        dark = (hsv[:, :, 2] <= 65).astype(np.uint8) * 255
        contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        bars: list[tuple[int, int, int]] = []
        for c in contours:
            x, y, w, h = cv2.boundingRect(c)
            cx = 160 + x + w // 2
            if 850 <= w <= 1260 and 65 <= h <= 135 and abs(cx - 800) <= 60:
                area_ratio = cv2.contourArea(c) / float(w * h)
                if area_ratio >= 0.75:
                    bars.append((y, cx, 150 + y + h // 2))
        if not bars:
            return None
        bars.sort()
        return bars[0][1], bars[0][2]

    def find_story_skip(self, img: np.ndarray) -> tuple[int, int] | None:
        """Background-independent '跳过' detection via BGR match, Canny edge match, and OCR fallback."""
        ok, _, sx, sy = self.match_any(
            ["bb_skip_2", "bb_skip_1", "story_skip_2", "story_skip"],
            img,
            roi=(1350, 0, 1600, 130),
            threshold=0.72,
        )
        if ok:
            return sx, sy

        tmpl = self.templates.get("story_skip_2")
        if tmpl is not None:
            roi = img[10:105, 1380:1595]
            e_tmpl = cv2.Canny(cv2.cvtColor(tmpl, cv2.COLOR_BGR2GRAY), 60, 160)
            e_roi = cv2.Canny(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), 60, 160)
            res = cv2.matchTemplate(e_roi, e_tmpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if float(max_val) >= 0.35:
                return 1380 + max_loc[0] + tmpl.shape[1] // 2, 10 + max_loc[1] + tmpl.shape[0] // 2

        try:
            if self._ocr is None:
                from pponnxcr import TextSystem
                self._ocr = TextSystem("zhs")
            text, _ = self._ocr.ocr_single_line(img[18:85, 1415:1585])
            if text and ("跳" in text or "过" in text):
                return 1496, 50
        except Exception:
            pass
        return None

    def read_quest_stage(self, img: np.ndarray) -> str | None:
        """Read current main story stage like '5-2' from the right-hand quest banner."""
        ok_banner, _, _, _ = self.match_any(["map_next_arrow", "map_next"], img, roi=(720, 100, 1120, 260), threshold=0.65)
        if not ok_banner:
            return None
        try:
            if self._ocr is None:
                from pponnxcr import TextSystem
                self._ocr = TextSystem("zhs")
            sec_crop = cv2.resize(img[262:312, 795:935], None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
            text, _ = self._ocr.ocr_single_line(sec_crop)
            nums = re.findall(r"\d+", text or "")
            if not nums:
                return None
            sec = nums[0]

            prog = img[265:312, 1130:1360]
            hsv = cv2.cvtColor(prog, cv2.COLOR_BGR2HSV)
            cyan = cv2.inRange(hsv, np.array([92, 110, 150]), np.array([116, 255, 255]))
            cb, _ = cv2.findContours(cyan, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            blue_xs = sorted(cv2.boundingRect(c)[0] for c in cb if cv2.contourArea(c) >= 120)
            if blue_xs:
                cur = max(1, round(blue_xs[0] / 33.0) + 1)
                return f"{sec}-{cur}"
            return f"第{sec}节"
        except Exception:
            return None

    def _find_topmost(
        self,
        name: str,
        img: np.ndarray,
        roi: tuple[int, int, int, int],
        threshold: float,
    ) -> tuple[int, int] | None:
        tmpl = self.templates.get(name)
        if tmpl is None:
            return None
        x0, y0, x1, y1 = roi
        crop = img[y0:y1, x0:x1]
        th, tw = tmpl.shape[:2]
        if crop.shape[0] < th or crop.shape[1] < tw:
            return None
        res = cv2.matchTemplate(crop, tmpl, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= threshold)
        if len(ys) == 0:
            return None
        idx = int(np.argmin(ys))
        return x0 + int(xs[idx]) + tw // 2, y0 + int(ys[idx]) + th // 2

    def _find_all(
        self,
        name: str,
        img: np.ndarray,
        roi: tuple[int, int, int, int],
        threshold: float,
        min_dy: int = 80,
    ) -> list[tuple[int, int]]:
        tmpl = self.templates.get(name)
        if tmpl is None:
            return []
        x0, y0, x1, y1 = roi
        crop = img[y0:y1, x0:x1]
        th, tw = tmpl.shape[:2]
        if crop.shape[0] < th or crop.shape[1] < tw:
            return []
        res = cv2.matchTemplate(crop, tmpl, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= threshold)
        if len(ys) == 0:
            return []
        pts = sorted((y0 + int(y) + th // 2, x0 + int(x) + tw // 2) for y, x in zip(ys, xs))
        dedup: list[tuple[int, int]] = []
        for cy, cx in pts:
            if not dedup or abs(cy - dedup[-1][1]) >= min_dy:
                dedup.append((cx, cy))
        return dedup

    def save_skipped_portrait(self, portrait: np.ndarray, label: str = "skip") -> str:
        self.skipped_dir.mkdir(parents=True, exist_ok=True)
        ts = self._dt.now().strftime("%Y%m%d_%H%M%S_%f")
        path = self.skipped_dir / f"{label}_{ts}.png"
        cv2.imencode(".png", portrait)[1].tofile(str(path))
        self.skipped_templates.append((path.stem, portrait.copy()))
        return str(path)

    def is_skipped_portrait(self, search_roi: np.ndarray, threshold: float = 0.84) -> bool:
        for _, tmpl in self.skipped_templates:
            th, tw = tmpl.shape[:2]
            if search_roi.shape[0] < th or search_roi.shape[1] < tw:
                continue
            res = cv2.matchTemplate(search_roi, tmpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, _ = cv2.minMaxLoc(res)
            if float(max_val) >= threshold:
                return True
        return False

    def _ocr_line(self, roi: np.ndarray) -> str:
        """Lazy-init OCR helper for short UI headers/buttons."""
        try:
            if self._ocr is None:
                from pponnxcr import TextSystem
                self._ocr = TextSystem("zhs")
            text, _ = self._ocr.ocr_single_line(roi)
            return text or ""
        except Exception:
            return ""

    def _extract_card_portrait(self, img: np.ndarray, ref_y: int) -> tuple[np.ndarray, np.ndarray]:
        """Return (tight_save_crop, wider_search_roi) for the servant portrait on an interlude card."""
        # Tight opaque face/bust region (avoids top-left '新!'/'上次执行' badges)
        sy0 = max(0, ref_y - 75)
        sy1 = min(img.shape[0], ref_y - 5)
        tight = img[sy0:sy1, 815:920].copy()
        ry0 = max(0, ref_y - 105)
        ry1 = min(img.shape[0], ref_y + 25)
        search = img[ry0:ry1, 790:945]
        return tight, search

    def find_interlude_action(self, img: np.ndarray) -> tuple[str, tuple[int, ...], str] | None:
        """Determine next map action in interlude mode: ('tap'|'scroll'|'to_terminal'|'gate_scroll_up', coords, description)."""
        ok_gate, _, gx, gy = self.match("interlude_gate_btn", img, roi=(760, 120, 1520, 780), threshold=0.72)
        if ok_gate:
            return "tap", (gx, gy), "进入幕间物语"

        list_roi = (780, 140, 1540, 710)
        for _, apy in self._find_all("interlude_ap0", img, roi=list_roi, threshold=0.80):
            tight, search = self._extract_card_portrait(img, apy)
            if self.is_skipped_portrait(search):
                continue
            self.last_candidate_portrait = tight
            return "tap", (1160, max(160, apy - 20)), "点击 AP 0 幕间关卡"

        for _, qly in self._find_all("interlude_quick_link", img, roi=list_roi, threshold=0.72):
            # Skip locked/dimmed quick-link cards (e.g. unreleased conditions at bottom)
            card_patch = img[max(0, qly - 20) : qly + 20, 820:1320]
            mean_v = float(np.mean(cv2.cvtColor(card_patch, cv2.COLOR_BGR2HSV)[:, :, 2]))
            if mean_v < 100.0:
                continue
            tight, search = self._extract_card_portrait(img, qly)
            if self.is_skipped_portrait(search):
                continue
            self.last_candidate_portrait = tight
            return "tap", (1160, max(160, qly - 10)), "前往故事的舞台（跳转特异点）"

        # Handle nested singularity exit -> Menu -> Terminal -> Chaldea Gate
        tr_text = self._ocr_line(img[15:105, 1180:1575])
        tl_text = self._ocr_line(img[20:105, 10:220])

        if any(k in tr_text for k in ("幕间", "物语", "幕", "慕")):
            # Background-independent OCR fallback for unlocked "前往故事的舞台" cards
            for y0 in range(160, 680, 45):
                card_txt = self._ocr_line(img[y0 : y0 + 55, 950:1320])
                if card_txt and sum(ch in card_txt for ch in "前往故事的舞台") >= 4:
                    card_patch = img[y0 : y0 + 55, 820:1320]
                    mean_v = float(np.mean(cv2.cvtColor(card_patch, cv2.COLOR_BGR2HSV)[:, :, 2]))
                    if mean_v < 100.0:
                        continue
                    tight, search = self._extract_card_portrait(img, y0 + 30)
                    if self.is_skipped_portrait(search):
                        continue
                    self.last_candidate_portrait = tight
                    return "tap", (1160, y0 + 25), "前往故事的舞台（跳转特异点）"
            return "scroll", (1150, 650, 1150, 280), "滑动幕间列表"

        if any(k in tr_text for k in ("迦勒底", "之门", "迦", "门")):
            for y0 in range(160, 730, 50):
                banner_txt = self._ocr_line(img[y0 : y0 + 80, 880:1360])
                if banner_txt and sum(ch in banner_txt for ch in "幕间物语") >= 3:
                    return "tap", (1080, y0 + 40), "进入幕间物语"
            return "gate_scroll_up", (1150, 280, 1150, 650), "迦勒底之门向上滑动寻找幕间物语"

        if any(k in tr_text for k in ("终端", "终", "端")) and "幕" not in tr_text:
            for y0 in range(300, 780, 60):
                banner_txt = self._ocr_line(img[y0 : y0 + 80, 780:1300])
                if any(k in banner_txt for k in ("迦勒底", "之门")):
                    return "tap", (1040, y0 + 40), "终端点击迦勒底之门"
            return "tap", (1040, 675), "终端点击迦勒底之门（默认位置）"

        if any(k in tr_text for k in ("主线", "记录", "丰线")):
            return "to_terminal", (1430, 820, 165, 775), "打开菜单直达终端"

        # Background-independent OCR fallback for AP 0 interlude cards inside dark singularity nodes
        for y0 in range(180, 650, 45):
            ap_txt = self._ocr_line(img[y0 : y0 + 60, 940:1130])
            norm = ap_txt.replace(" ", "").upper() if ap_txt else ""
            if norm and re.search(r"AP[0O](?!\d)", norm):
                tight, search = self._extract_card_portrait(img, y0 + 35)
                if self.is_skipped_portrait(search):
                    continue
                self.last_candidate_portrait = tight
                return "tap", (1160, max(160, y0 + 10)), "点击 AP 0 幕间关卡"

        ok_back, _, bx, by = self.match("interlude_back_list", img, roi=(0, 100, 260, 240), threshold=0.80)
        if ok_back:
            return "tap", (bx, by), "返回幕间物语总表"

        # Inside singularity node (only Free Quests or skipped interludes left) or singularity big map (管理室)
        if tl_text:
            return "to_terminal", (1430, 820, 165, 775), "节点无剩余幕间，打开菜单直达终端"

        return "scroll", (1150, 650, 1150, 280), "滑动幕间列表"

    def pick_support_row(self, img: np.ndarray) -> tuple[int, int, str]:
        """Score the 3 visible support rows: prefer Friend + Kaleidoscope + Lv120 + NP5 over NPC."""
        rows = [(220, 440), (445, 665), (670, 890)]
        best_score = -9999
        best_pos = (800, 330)
        best_desc = "默认第一位"

        for idx, (y0, y1) in enumerate(rows):
            # Check if row has content (avoid empty bottom slots)
            row_patch = img[y0 + 30 : y1 - 30, 250:1100]
            if float(np.std(row_patch)) < 18.0:
                continue

            score = 0
            tags: list[str] = []
            badge = img[y0:y1, 1310:1470]
            hsv = cv2.cvtColor(badge, cv2.COLOR_BGR2HSV)
            green = cv2.inRange(hsv, np.array([38, 80, 90]), np.array([80, 255, 255]))
            if float(np.count_nonzero(green)) / green.size >= 0.006:
                score += 1000
                tags.append("好友")
            else:
                ok_npc, _, _, _ = self.match("support_forced", img, roi=(1260, y0, 1520, y1), threshold=0.72)
                if ok_npc:
                    score -= 500
                    tags.append("客将")

            ok_kal, _, _, _ = self.match("support_kaleid", img, roi=(30, y0, 220, y1), threshold=0.76)
            if ok_kal:
                score += 300
                tags.append("宝石翁")

            ok_120, _, _, _ = self.match("support_level120", img, roi=(100, y0, 350, y1), threshold=0.72)
            if ok_120:
                score += 200
                tags.append("120级")

            ok_np5, _, _, _ = self.match("support_np5", img, roi=(400, y0, 1100, y1), threshold=0.78)
            if ok_np5:
                score += 150
                tags.append("5宝")

            # Slight tie-break for upper rows
            score -= idx
            if score > best_score:
                best_score = score
                best_pos = (800, (y0 + y1) // 2)
                best_desc = f"第{idx+1}位 ({'+'.join(tags) if tags else '普通'})"

        return best_pos[0], best_pos[1], best_desc
