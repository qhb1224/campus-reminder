# -*- coding: utf-8 -*-
"""RapidOCR 单例封装：识别图片返回文本+坐标项列表。"""
import os

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _engine = RapidOCR()
    return _engine


def _items_from_result(result):
    items = []
    if result:
        for box, text, score in result:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            items.append({
                "text": text,
                "score": round(float(score), 3),
                "x": round(min(xs), 1), "y": round(min(ys), 1),
                "cx": round(sum(xs) / 4, 1), "cy": round(sum(ys) / 4, 1),
                "w": round(max(xs) - min(xs), 1), "h": round(max(ys) - min(ys), 1),
            })
    return items


def recognize(image_path, **kwargs):
    """返回 [{text,x,y,cx,cy,w,h}, ...]，失败返回 []。"""
    try:
        engine = get_engine()
        result, _ = engine(image_path, **kwargs)
    except Exception:
        return []
    return _items_from_result(result)


def recognize_array(img, **kwargs):
    """对 numpy BGR 图片做 OCR。"""
    try:
        engine = get_engine()
        result, _ = engine(img, **kwargs)
    except Exception:
        return []
    return _items_from_result(result)


def recognize_crop(img):
    """卡片裁剪后放大 2 倍再 OCR（低阈值，保住单字行，如"验"、"1"）。"""
    import cv2
    big = cv2.resize(img, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    items = recognize_array(big, text_score=0.2, box_thresh=0.1, unclip_ratio=2.0)
    for it in items:
        for key in ("x", "y", "cx", "cy", "w", "h"):
            it[key] = round(it[key] / 2.0, 1)
    return items


def recognize_timetable(image_path):
    """识别一张课表截图，返回 (week, courses)。

    流程：整图 OCR 找「第N周」→ 节次网格定位课程卡片 → 逐卡裁剪放大 OCR → 解析。
    没有「第N周」的图片（例如考试便签）返回 (None, [])，不入库。
    """
    import cv2
    import ocr_parse

    items = recognize(image_path)
    week = ocr_parse.find_week(items)
    if not week:
        return None, []

    img = None
    try:
        img = cv2.imread(image_path)
    except Exception:
        img = None

    courses = []
    if img is not None and getattr(img, "size", 0):
        cards = ocr_parse.detect_cards(img, items)
        for card in cards:
            crop = img[card["y0"]:card["y1"], card["x0"]:card["x1"]]
            if crop is None or getattr(crop, "size", 0) == 0:
                continue
            lines = [it["text"] for it in sorted(recognize_crop(crop), key=lambda a: a["cy"])]
            course = ocr_parse.parse_card(lines, week, card)
            if course:
                courses.append(course)

    if not courses:
        # 兜底：图片不可用或卡片检测失败时走旧的坐标聚类
        _, courses = ocr_parse.parse(items)
    return week, courses


def _exam_rows(items):
    """把 OCR 项按 y 聚成行，行内按 x 排序。"""
    rows = []
    for it in sorted(items, key=lambda a: a["cy"]):
        placed = False
        for row in rows:
            ref = row["items"][0]
            tol = max(12.0, min(it["h"] or 0, ref["h"] or 0, 40) * 0.7)
            if abs(row["cy"] - it["cy"]) <= tol:
                row["items"].append(it)
                row["cy"] = sum(i["cy"] for i in row["items"]) / len(row["items"])
                placed = True
                break
        if not placed:
            rows.append({"cy": it["cy"], "items": [it]})
    for row in rows:
        row["items"].sort(key=lambda a: a["x"])
        row["text"] = " ".join(i["text"].strip() for i in row["items"] if i["text"].strip())
    rows.sort(key=lambda r: r["cy"])
    return rows


def recognize_exams(image_path):
    """识别考试安排截图（打印或手写），返回 [{name, exam_time, location, seat}]。

    无法识别的行直接跳过；手写图片识别率有限，识别不出时由用户手动设置。
    """
    import re
    items = recognize(image_path)
    if not items:
        return []
    date_re = re.compile(r'(20\d{2})\s*[.\-/年]\s*(\d{1,2})\s*[.\-/月]\s*(\d{1,2})')
    time_re = re.compile(r'(\d{1,2})\s*[:：;]\s*(\d{2})\s*[-~–—一]\s*(\d{1,2})\s*[:：;]\s*(\d{2})')
    rows = _exam_rows(items)
    out = []
    for idx, row in enumerate(rows):
        text = row["text"]
        dm = date_re.search(text)
        if not dm:
            continue
        tm = time_re.search(text[dm.end():])
        name = text[:dm.start()].strip()
        name = re.sub(r'[，,、:：\s]+$', '', name)
        if not name:
            continue
        year, month, day = int(dm.group(1)), int(dm.group(2)), int(dm.group(3))
        if not tm:
            # 没有识别出具体时间范围的行（多为手写识别不全），不入库，避免垃圾数据
            continue
        hour, minute = int(tm.group(1)), int(tm.group(2))
        rest = text[dm.end() + tm.end():]
        loc = re.sub(r'[\s:：,，]+', '', rest)
        if len(loc) > 30:
            loc = loc[:30]
        try:
            exam_time = f"{year:04d}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}"
        except Exception:
            continue
        out.append({
            "name": name,
            "exam_time": exam_time,
            "location": loc,
            "seat": "",
        })
    return out
