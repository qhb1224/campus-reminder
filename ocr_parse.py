# -*- coding: utf-8 -*-
"""把 HZAU 企业微信「学生课表查询(新)」周课表截图的 OCR 结果解析成课程。

主流程（推荐）：detect_cards(图片) 用「节次网格 + 卡片底色」定位每门课的卡片框，
再把每张卡片单独裁剪放大后做 OCR，逐卡解析，避免相邻课程串在一起。
兼容旧流程：parse(items) 只靠 OCR 文本框做纵向聚类（图片不可用时兜底）。
"""
import json
import re

LOCATION_RE = re.compile(r'[教楼室逸夫]|^\d+$')
WEEK_RE = re.compile(r'第\s*(\d+)\s*周')
DAY_CHARS = "一二三四五六日"
DAY_IDX = {c: i + 1 for i, c in enumerate(DAY_CHARS)}
# 该 App 截图（1080px 宽）的星期列中心 x 默认值
DEFAULT_CENTERS = {1: 155, 2: 298, 3: 434, 4: 570, 5: 706, 6: 842, 7: 979}


def detect_day_centers(items, scale=1.0):
    """从表头行（单字 一二三四五六日，y≈560~720）检测各星期列中心 x。"""
    centers = {}
    for it in items:
        t = it["text"].strip()
        if len(t) == 1 and t in DAY_IDX and 500 * scale <= it["y"] <= 720 * scale:
            centers[DAY_IDX[t]] = it["cx"]
    return centers


def _day_centers(items, scale=1.0):
    detected = detect_day_centers(items, scale)
    defaults = {d: DEFAULT_CENTERS[d] * scale for d in DEFAULT_CENTERS}
    if len(detected) < 3:
        return dict(defaults)
    # 用默认中心 + 检测到的偏移量来补齐缺失的列
    offs = [detected[d] - defaults[d] for d in detected]
    avg_off = sum(offs) / len(offs)
    return {d: detected.get(d, defaults[d] + avg_off) for d in range(1, 8)}


def build_boundaries(items, scale=1.0):
    """返回 6 个分界 x（第1~6列与下一列的中点）。"""
    centers = _day_centers(items, scale)
    return [(centers[i] + centers[i + 1]) / 2.0 for i in range(1, 7)]


def day_of(cx, bounds):
    for i, b in enumerate(bounds, start=1):
        if cx < b:
            return i
    return 7


def section_of(cy):
    # 节次标签中心 y：第N节 ≈ 655 + N*150
    s = round((cy - 655) / 150.0)
    return max(1, min(12, s))


def find_week(items):
    for it in items:
        m = WEEK_RE.search(it.get("text", ""))
        if m:
            return int(m.group(1))
    return None


def normalize_name(s):
    s = s.replace(" ", "").replace("\u3000", "")
    s = s.replace("(", "（").replace(")", "）")
    return s


# ---------------- 卡片检测（图片 + 表格几何） ----------------
def _colored_mask(img):
    import cv2
    import numpy as np
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    s, v = hsv[:, :, 1], hsv[:, :, 2]
    return (s > 90) & (v > 80)


def _section_geometry(items, img):
    """返回 (kx, ky, y_top, sec_h)：节次网格的纵向几何。

    左侧节次标签中心 y = y_top + (n-1)*sec_h + 44*k。
    """
    h, w = img.shape[:2]
    kx, ky = w / 1080.0, h / 2374.0
    labels = {}
    for it in items:
        t = it["text"].strip()
        if t.isdigit() and 1 <= int(t) <= 12 and it["cx"] < 90 * kx:
            labels[int(t)] = it["cy"]
    if len(labels) >= 4:
        ns = sorted(labels)
        n_mean = sum(ns) / len(ns)
        y_mean = sum(labels[n] for n in ns) / len(ns)
        denom = sum((n - n_mean) ** 2 for n in ns)
        b = sum((n - n_mean) * (labels[n] - y_mean) for n in ns) / denom if denom else 150 * ky
        a = y_mean - b * n_mean
        if 100 * ky <= b <= 250 * ky:
            return kx, ky, a + b - 44 * ky, b
    return kx, ky, 760 * ky, 150 * ky


def detect_cards(img, items):
    """用节次网格 + 卡片底色检测每门课的卡片框。

    返回 [{day,start_sec,end_sec,x0,x1,y0,y1}, ...]（按 day/节次排序）。
    """
    import numpy as np
    if img is None or getattr(img, "size", 0) == 0:
        return []
    h, w = img.shape[:2]
    kx, ky, y_top, sec_h = _section_geometry(items, img)
    colored = _colored_mask(img)
    centers = _day_centers(items, kx)

    cards = []
    for d in range(1, 8):
        cx = centers[d]
        x0 = max(0, int(round(cx - 72 * kx)))
        x1 = min(w, int(round(cx + 72 * kx)))
        if x1 <= x0:
            continue
        occ = [False] * 13
        for n in range(1, 13):
            ya = max(0, min(h, int(round(y_top + (n - 1) * sec_h))))
            yb = max(0, min(h, int(round(y_top + n * sec_h))))
            if yb - ya < 10:
                continue
            occ[n] = bool(colored[ya:yb, x0:x1].mean() > 0.2)

        n = 1
        while n <= 12:
            if not occ[n]:
                n += 1
                continue
            start = end = n
            while end < 12 and occ[end + 1]:
                yb = int(round(y_top + end * sec_h))
                band = max(8, int(round(55 * ky)))
                ya, yc = max(0, yb - band), min(h, yb + band)
                m1 = colored[ya:yb, x0:x1]
                m2 = colored[yb:yc, x0:x1]
                if m1.mean() < 0.15 or m2.mean() < 0.15:
                    break
                s1 = img[ya:yb, x0:x1][m1]
                s2 = img[yb:yc, x0:x1][m2]
                if s1.size == 0 or s2.size == 0:
                    break
                c1 = np.median(s1.reshape(-1, 3), axis=0)
                c2 = np.median(s2.reshape(-1, 3), axis=0)
                if float(np.linalg.norm(c1 - c2)) > 45:
                    break
                end += 1

            y0 = max(0, min(h, int(round(y_top + (start - 1) * sec_h))))
            y1 = max(0, min(h, int(round(y_top + end * sec_h))))
            # 用彩色像素的实际 x 范围收紧卡片左右边界（避开相邻列）
            if y1 > y0:
                colfrac = colored[y0:y1, :].mean(axis=0)
                c = int(round(cx))
                c = max(0, min(w - 1, c))
                if colfrac[c] <= 0.2:
                    # 在附近找一个属于卡片的位置
                    cand = [i for i in range(max(0, c - 20), min(w, c + 21)) if colfrac[i] > 0.2]
                    if cand:
                        c = min(cand, key=lambda i: abs(i - cx))
                lo = c
                while lo > 0 and colfrac[lo - 1] > 0.2:
                    lo -= 1
                hi = c
                while hi < w - 1 and colfrac[hi + 1] > 0.2:
                    hi += 1
                if hi - lo > 30:
                    x0, x1 = max(0, lo - 4), min(w, hi + 5)

            cards.append({
                "day": d, "start_sec": start, "end_sec": end,
                "x0": x0, "x1": x1, "y0": y0, "y1": y1,
            })
            n = end + 1

    cards.sort(key=lambda c: (c["day"], c["start_sec"]))
    return cards


def parse_card(lines, week, card):
    """把单张卡片 OCR 出的多行文本解析成一门课；失败返回 None。"""
    texts = []
    for t in lines:
        t = (t or "").strip()
        if t:
            texts.append(t)
    name_parts, loc_parts = [], []
    seen_loc = False
    for t in texts:
        if LOCATION_RE.search(t):
            seen_loc = True
            loc_parts.append(t)
        elif not seen_loc:
            name_parts.append(t)
        else:
            loc_parts.append(t)
    name = normalize_name("".join(name_parts))
    if not name:
        return None
    return {
        "name": name,
        "teacher": "",
        "day": card["day"],
        "start_sec": card["start_sec"],
        "end_sec": card["end_sec"],
        "location": "".join(loc_parts),
        "weeks": str(week) if week else "",
    }


# ---------------- 旧流程：纯 OCR 坐标聚类（兜底） ----------------
def parse(items):
    """返回 (week, [ {name, day, start_sec, end_sec, location, weeks}, ... ])

    不是「第N周」课表截图（例如考试便签）直接返回 (None, [])，避免垃圾数据入库。
    """
    week = find_week(items)
    if not week:
        return None, []
    bounds = build_boundaries(items)
    keep = []
    for it in items:
        if it["y"] < 700:  # 顶部状态栏/标题/周次/星期表头
            continue
        if it["x"] < 90:   # 左侧节次数字
            continue
        keep.append(it)
    keep.sort(key=lambda a: (day_of(a["cx"], bounds), a["cy"]))

    days = {}
    for it in keep:
        days.setdefault(day_of(it["cx"], bounds), []).append(it)

    courses = []
    for d in sorted(days):
        col = sorted(days[d], key=lambda a: a["cy"])
        clusters = []
        cur = []
        prev_bottom = None
        for it in col:
            top = it["y"]
            if prev_bottom is not None and (top - prev_bottom) > 25:
                clusters.append(cur)
                cur = []
            cur.append(it)
            prev_bottom = max(prev_bottom or 0, it["y"] + it["h"])
        if cur:
            clusters.append(cur)

        for cl in clusters:
            cl.sort(key=lambda a: a["cy"])
            course = parse_card([it["text"] for it in cl], week, {
                "day": d,
                "start_sec": section_of(cl[0]["cy"]),
                "end_sec": section_of(cl[-1]["cy"]),
            })
            if course:
                courses.append(course)
    return week, courses


if __name__ == "__main__":
    data = json.load(open("ocr_dump.json", encoding="utf-8"))
    for fname, items in data.items():
        week, courses = parse(items)
        print(f"=== {fname} (第{week}周) ===")
        for c in courses:
            print(f"  {c['name']} | 周{c['day']} 第{c['start_sec']}-{c['end_sec']}节 | {c['location']} | 第{c['weeks']}周")
