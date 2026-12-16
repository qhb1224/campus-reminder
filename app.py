# -*- coding: utf-8 -*-
"""Flask 应用：网页 UI + JSON API + 后台提醒调度。"""
import datetime
import logging
import os
import secrets

from flask import Flask, g, jsonify, render_template, request

import config
import db
import logger
import notify
import ocr

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 30 * 1024 * 1024  # 单次上传上限 30MB

UPLOAD_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")


def _owner():
    return getattr(g, "owner", db.LOCAL_OWNER)


def _safe_owner_for_dir(owner):
    return "".join(c for c in str(owner) if c.isalnum() or c in "-_")[:32] or "local"


def _upload_dir(owner=None):
    d = os.path.join(UPLOAD_ROOT, _safe_owner_for_dir(owner or _owner()))
    return d


def _clean_owner_cookie(v):
    v = (v or "").strip()
    if v and len(v) <= 32 and all(c.isalnum() or c in "-_" for c in v):
        return v
    return None


@app.before_request
def _resolve_owner():
    host = (request.host or "").split(":")[0].lower()
    if host in ("127.0.0.1", "localhost"):
        g.owner = db.LOCAL_OWNER
        g.new_owner = None
        return
    ck = _clean_owner_cookie(request.cookies.get("cr_uid"))
    if ck:
        g.owner = ck
        g.new_owner = None
    else:
        g.owner = secrets.token_hex(8)
        g.new_owner = g.owner


@app.after_request
def _set_owner_cookie(resp):
    n = getattr(g, "new_owner", None)
    if n:
        resp.set_cookie("cr_uid", n, max_age=3600 * 24 * 365, samesite="Lax")
    return resp


# ---------------- 页面 ----------------
@app.route("/")
def index():
    return render_template("index.html")


# ---------------- 配置 ----------------
@app.route("/api/config", methods=["GET"])
def api_get_config():
    cfg = config.load(_owner())
    return jsonify(cfg)


@app.route("/api/config", methods=["POST"])
def api_save_config():
    cfg = config.load(_owner())
    data = request.get_json(force=True) or {}
    for k in ("smtp_host", "smtp_port", "smtp_user", "smtp_password", "mail_to",
              "semester_start_date",
              "remind_minutes_before_class", "remind_minutes_before_exam",
              "push_enabled", "section_starts"):
        if k in data:
            cfg[k] = data[k]
    if "remind_minutes_before_class" in data:
        cfg["remind_minutes_before_class"] = int(data["remind_minutes_before_class"])
    if "remind_minutes_before_exam" in data:
        cfg["remind_minutes_before_exam"] = int(data["remind_minutes_before_exam"])
    config.save(cfg, _owner())
    return jsonify({"ok": True})


# ---------------- 数据查询 ----------------
@app.route("/api/data", methods=["GET"])
def api_data():
    owner = _owner()
    cfg = config.load(owner)
    week_no = notify.current_week_no(cfg)
    weeks = db.list_weeks(owner)
    req_week = request.args.get("week", type=int)
    if req_week is not None and req_week in weeks:
        selected = req_week
    elif req_week is not None:
        selected = None
    elif weeks:
        selected = week_no if week_no in weeks else weeks[0]
    else:
        selected = None
    if selected is not None:
        courses = db.list_week_courses(selected, owner)
        mode = "week"
    else:
        courses = db.list_courses(owner)
        mode = "manual"
    return jsonify({
        "courses": courses,
        "exams": db.list_exams(owner),
        "last_sync": db.get_meta(f"last_sync:{owner}") or "",
        "week_no": week_no,
        "weeks": weeks,
        "selected_week": selected,
        "mode": mode,
    })


# ---------------- 截图上传 ----------------
@app.route("/api/upload", methods=["POST"])
def api_upload():
    owner = _owner()
    up_dir = _upload_dir(owner)
    files = request.files.getlist("files")
    if not files:
        return jsonify({"ok": False, "error": "没有收到文件"}), 400
    os.makedirs(up_dir, exist_ok=True)
    saved = []
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    for i, f in enumerate(files):
        if not f or not f.filename:
            continue
        ext = os.path.splitext(f.filename)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
            continue
        name = f"{stamp}_{i}{ext}"
        f.save(os.path.join(up_dir, name))
        saved.append(name)
    if not saved:
        return jsonify({"ok": False, "error": "请上传 png/jpg 等图片格式"}), 400

    week_map, recognized, errors, skipped = {}, [], [], []
    for name in saved:
        try:
            week, courses = ocr.recognize_timetable(os.path.join(up_dir, name))
        except Exception as e:  # noqa: BLE001
            logging.exception("OCR 失败 %s", name)
            errors.append(f"{name}: {e}")
            continue
        if not week:
            skipped.append(name)
            continue
        # 同一批里同一周的截图合并，去重后整周替换
        bucket = week_map.setdefault(week, {})
        for c in courses:
            if not c.get("name"):
                continue
            key = (c["name"], c["day"], c["start_sec"], c["end_sec"])
            old = bucket.get(key)
            if old is None or len(c.get("location", "")) > len(old.get("location", "")):
                bucket[key] = c
            recognized.append({
                "name": c["name"], "day": c["day"],
                "start_sec": c["start_sec"], "end_sec": c["end_sec"],
                "location": c.get("location", ""), "weeks": str(week),
            })
    for week, bucket in week_map.items():
        db.replace_week_courses(week, list(bucket.values()), owner)
    db.set_meta(f"last_sync:{owner}", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return jsonify({
        "ok": True, "saved": saved, "weeks": sorted(week_map),
        "skipped": skipped, "total": len(recognized),
        "recognized": recognized, "errors": errors,
    })


@app.route("/api/uploads", methods=["GET"])
def api_uploads():
    up_dir = _upload_dir()
    try:
        names = sorted(os.listdir(up_dir)) if os.path.isdir(up_dir) else []
    except Exception:
        names = []
    return jsonify({"files": names})


# ---------------- 测试推送 ----------------
@app.route("/api/test_push", methods=["POST"])
def api_test_push():
    cfg = config.load(_owner())
    ok, msg = notify.send_notify(
        "测试消息", ["校园课表提醒", "这是一条测试消息，收到说明推送通道正常。"], cfg
    )
    return jsonify({"ok": ok, "msg": msg})


# ---------------- 手动添加/删除（兜底） ----------------
@app.route("/api/course", methods=["POST"])
def api_add_course():
    c = request.get_json(force=True) or {}
    need = ("name", "day", "start_sec", "end_sec")
    if not all(k in c and str(c[k]).strip() != "" for k in need):
        return jsonify({"ok": False, "error": "缺少课程名/星期/节次"}), 400
    db.add_course({
        "name": c["name"],
        "teacher": c.get("teacher", ""),
        "day": int(c["day"]),
        "start_sec": int(c["start_sec"]),
        "end_sec": int(c["end_sec"]),
        "weeks": c.get("weeks", ""),
        "location": c.get("location", ""),
    }, _owner())
    return jsonify({"ok": True})


@app.route("/api/course/<int:cid>", methods=["DELETE", "PUT"])
def api_mod_course(cid):
    owner = _owner()
    is_week = request.args.get("week") is not None
    if request.method == "DELETE":
        if is_week:
            db.delete_week_course(cid, owner)
        else:
            db.delete_course(cid, owner)
        return jsonify({"ok": True})
    c = request.get_json(force=True) or {}
    need = ("name", "day", "start_sec", "end_sec")
    if not all(k in c and str(c[k]).strip() != "" for k in need):
        return jsonify({"ok": False, "error": "缺少课程名/星期/节次"}), 400
    try:
        c["day"], c["start_sec"], c["end_sec"] = int(c["day"]), int(c["start_sec"]), int(c["end_sec"])
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "星期/节次必须是数字"}), 400
    if is_week:
        if not db.update_week_course(cid, c, owner):
            return jsonify({"ok": False, "error": "课程不存在"}), 404
    else:
        db.update_course(cid, c, owner)
    return jsonify({"ok": True})


@app.route("/api/exam", methods=["POST"])
def api_add_exam():
    e = request.get_json(force=True) or {}
    if not e.get("name") or not e.get("exam_time"):
        return jsonify({"ok": False, "error": "缺少考试名/时间"}), 400
    db.add_exam({
        "name": e["name"],
        "exam_time": e["exam_time"],
        "location": e.get("location", ""),
        "seat": e.get("seat", ""),
    }, _owner())
    return jsonify({"ok": True})


@app.route("/api/exam/<int:eid>", methods=["DELETE", "PUT"])
def api_mod_exam(eid):
    owner = _owner()
    if request.method == "DELETE":
        db.delete_exam(eid, owner)
        return jsonify({"ok": True})
    e = request.get_json(force=True) or {}
    if not e.get("name") or not e.get("exam_time"):
        return jsonify({"ok": False, "error": "缺少考试名/时间"}), 400
    db.update_exam(eid, {
        "name": e["name"],
        "exam_time": e["exam_time"],
        "location": e.get("location", ""),
        "seat": e.get("seat", ""),
    }, owner)
    return jsonify({"ok": True})


@app.route("/api/upload_exam", methods=["POST"])
def api_upload_exam():
    owner = _owner()
    up_dir = _upload_dir(owner)
    files = request.files.getlist("files")
    if not files:
        return jsonify({"ok": False, "error": "没有收到文件"}), 400
    os.makedirs(up_dir, exist_ok=True)
    saved = []
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    for i, f in enumerate(files):
        if not f or not f.filename:
            continue
        ext = os.path.splitext(f.filename)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
            continue
        name = f"exam_{stamp}_{i}{ext}"
        f.save(os.path.join(up_dir, name))
        saved.append(name)
    if not saved:
        return jsonify({"ok": False, "error": "请上传 png/jpg 等图片格式"}), 400

    existing = {(db._norm_name(e["name"]), e["exam_time"]) for e in db.list_exams(owner)}
    added, recognized, errors = 0, [], []
    for name in saved:
        try:
            exams = ocr.recognize_exams(os.path.join(up_dir, name))
        except Exception as e:  # noqa: BLE001
            logging.exception("考试 OCR 失败 %s", name)
            errors.append(f"{name}: {e}")
            continue
        for e in exams:
            key = (db._norm_name(e["name"]), e["exam_time"])
            if key in existing:
                continue
            db.add_exam({
                "name": e["name"],
                "exam_time": e["exam_time"],
                "location": e.get("location", ""),
                "seat": e.get("seat", ""),
                "source": "ocr",
            }, owner)
            existing.add(key)
            added += 1
            recognized.append(e)
    return jsonify({
        "ok": True, "saved": saved, "added": added,
        "recognized": recognized, "errors": errors,
    })


def main():
    logger.setup_logging()
    db.init_db()
    port = int(os.environ.get("PORT", "5000"))
    host = os.environ.get("HOST", "127.0.0.1")

    # 写 PID，供“停止”脚本结束进程
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.pid"), "w") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass

    notify.start(interval=60)
    logging.info("校园课表提醒已启动: http://%s:%s", host, port)
    try:
        app.run(host=host, port=port, debug=False, use_reloader=False)
    except OSError as e:
        logging.error("端口 %s 被占用，可能已经在运行：%s", port, e)


if __name__ == "__main__":
    main()
