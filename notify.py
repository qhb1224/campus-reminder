# -*- coding: utf-8 -*-
"""提醒：PushPlus 推送 + 周次/上课判断 + 后台调度线程。"""
import datetime
import json
import logging
import smtplib
import threading
import time
from email.header import Header
from email.mime.text import MIMEText

import requests

import config
import db


def _now():
    return datetime.datetime.now()


def send_pushplus(title, content, cfg):
    """通过 PushPlus 推送（微信消息栏），返回 (ok, 消息)。"""
    token = (cfg.get("pushplus_token") or "").strip()
    if not token:
        return False, "未配置 PushPlus token"
    if not cfg.get("push_enabled", True):
        return False, "推送已禁用"
    try:
        r = requests.post(
            "https://www.pushplus.plus/send",
            json={"token": token, "title": title, "content": content, "template": "html"},
            timeout=15,
        )
        data = r.json()
        if data.get("code") == 200:
            return True, "ok"
        return False, f"PushPlus 返回错误: {data.get('msg', r.text[:200])}"
    except Exception as e:
        return False, f"推送异常: {e}"


def send_wecom(title, lines, cfg):
    """企业微信群机器人推送（免费）。返回 (ok, 消息)。"""
    webhook = (cfg.get("wecom_webhook") or "").strip()
    if not webhook:
        return False, "未配置企业微信群机器人 Webhook"
    if not cfg.get("push_enabled", True):
        return False, "推送已禁用"
    md = f"## {title}\n" + "\n".join(lines)
    try:
        r = requests.post(webhook, json={"msgtype": "markdown", "markdown": {"content": md}}, timeout=15)
        data = r.json()
        if data.get("errcode") == 0:
            return True, "ok"
        return False, f"企业微信返回错误: {data.get('errmsg', r.text[:200])}"
    except Exception as e:
        return False, f"推送异常: {e}"


def send_email(title, lines, cfg):
    """QQ邮箱 SMTP 推送（免费）。返回 (ok, 消息)。"""
    host = (cfg.get("smtp_host") or "smtp.qq.com").strip()
    try:
        port = int(cfg.get("smtp_port") or 465)
    except (TypeError, ValueError):
        port = 465
    user = (cfg.get("smtp_user") or "").strip()
    password = cfg.get("smtp_password") or ""
    to = (cfg.get("mail_to") or "").strip() or user
    if not user or not password:
        return False, "未配置邮箱（请填写 QQ邮箱地址和 SMTP 授权码）"
    if not cfg.get("push_enabled", True):
        return False, "推送已禁用"
    body = f"{title}\n\n" + "\n".join(lines)
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(title, "utf-8")
    msg["From"] = user
    msg["To"] = to
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=15)
        else:
            server = smtplib.SMTP(host, port, timeout=15)
            server.starttls()
        server.login(user, password)
        server.sendmail(user, [to], msg.as_string())
        server.quit()
        return True, "ok"
    except Exception as e:
        return False, f"邮件推送异常: {e}"


def send_notify(title, lines, cfg):
    """按已配置的通道发送：QQ邮箱 SMTP > 企业微信群机器人 > PushPlus。"""
    if (cfg.get("smtp_user") or "").strip() and cfg.get("smtp_password"):
        return send_email(title, lines, cfg)
    if (cfg.get("wecom_webhook") or "").strip():
        return send_wecom(title, lines, cfg)
    if (cfg.get("pushplus_token") or "").strip():
        return send_pushplus(title, _build_html(title, lines), cfg)
    return False, "未配置推送通道（请在设置中填写 QQ邮箱授权码 或 企业微信群机器人 Webhook）"


def section_start_time(sec_no, cfg):
    """第 sec_no 节课的开始时间（datetime.time），越界返回 None。"""
    starts = cfg.get("section_starts") or []
    if 1 <= sec_no <= len(starts):
        h, m = starts[sec_no - 1].split(":")
        return datetime.time(int(h), int(m))
    return None


def section_end_time(sec_no, cfg):
    """第 sec_no 节课的结束时间（下课即“正在上课”的终点）。"""
    starts = cfg.get("section_starts") or []
    if 1 <= sec_no < len(starts):
        h, m = starts[sec_no].split(":")
        return datetime.time(int(h), int(m))
    # 最后一节：默认上 45 分钟
    if sec_no == len(starts):
        t = section_start_time(sec_no, cfg)
        if t:
            d = datetime.datetime.combine(datetime.date.today(), t) + datetime.timedelta(minutes=45)
            return d.time()
    return None


def parse_weeks(weeks_str):
    """把 '1-16' / '1,3,5' / '2-16(双)' 解析成周次集合；空串返回 None（表示每周）。"""
    s = (weeks_str or "").strip()
    if not s:
        return None
    odd = "单" in s
    even = "双" in s
    s = s.replace("（", "(").replace("）", ")").replace("单", "").replace("双", "").replace("周", "").replace("(", "").replace(")", "").strip()
    weeks = set()
    for part in s.replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part or "~" in part or "～" in part:
            a, b = part.replace("~", "-").replace("～", "-").split("-")
            a, b = int(a), int(b)
            for w in range(a, b + 1):
                weeks.add(w)
        else:
            weeks.add(int(part))
    if odd:
        weeks = {w for w in weeks if w % 2 == 1}
    if even:
        weeks = {w for w in weeks if w % 2 == 0}
    return weeks


def current_week_no(cfg):
    """根据 semester_start_date 计算本周是第几周；未配置返回 None。"""
    start_str = (cfg.get("semester_start_date") or "").strip()
    if not start_str:
        return None
    try:
        start = datetime.datetime.strptime(start_str, "%Y-%m-%d").date()
    except ValueError:
        return None
    today = _now().date()
    delta = (today - start).days
    if delta < 0:
        return None
    return delta // 7 + 1


def course_active_today(course, cfg):
    """判断某课程今天是否上课（周次匹配 + 今天星期几）。"""
    weekday = _now().isoweekday()  # 1=周一
    if course["day"] != weekday:
        return False
    weeks = parse_weeks(course.get("weeks", ""))
    if weeks is None:
        return True
    wk = current_week_no(cfg)
    if wk is None:
        return True  # 未配置起始日则不去过滤周次
    return wk in weeks


def _fmt_weeks(weeks_str):
    if not weeks_str:
        return "每周"
    return weeks_str + "周"


def collect_due(owner="local"):
    """扫描某个 owner 的课程/考试，返回到点且未提醒过的提醒列表。"""
    cfg = config.load(owner)
    now = _now()
    due = []

    # ---- 课程 ----
    wk = current_week_no(cfg)
    courses = None
    if wk is not None:
        week_courses = db.list_week_courses(wk, owner)
        if week_courses:
            courses = week_courses
    if courses is None:
        courses = db.list_courses(owner)
    for c in courses:
        if not course_active_today(c, cfg):
            continue
        start = section_start_time(c["start_sec"], cfg)
        if start is None:
            continue
        start_dt = datetime.datetime.combine(now.date(), start)
        remind_dt = start_dt - datetime.timedelta(minutes=int(cfg.get("remind_minutes_before_class", 15)))
        # 只提醒“今天、且已到提醒时间、但还没下课”的课
        if now < remind_dt or now >= start_dt:
            continue
        key = f"{owner}:course:{now.date().isoformat()}:{c['id']}"
        if db.has_reminder(key):
            continue
        due.append({
            "key": key,
            "type": "course",
            "title": f"上课提醒 · {c['name']}",
            "lines": [
                f"课程：{c['name']}",
                f"教室：{c.get('location') or '未安排'}",
                f"时间：{start.strftime('%H:%M')} 第{c['start_sec']}-{c['end_sec']}节",
                f"教师：{c.get('teacher') or '-'}",
                f"周次：{_fmt_weeks(c.get('weeks',''))}",
            ],
            "notify_minutes": int(cfg.get("remind_minutes_before_class", 15)),
            "moment": start_dt,
        })

    # ---- 考试 ----
    for e in db.list_exams(owner):
        try:
            exam_dt = datetime.datetime.strptime(e["exam_time"], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        remind_dt = exam_dt - datetime.timedelta(minutes=int(cfg.get("remind_minutes_before_exam", 60)))
        if now < remind_dt or now >= exam_dt:
            continue
        key = f"{owner}:exam:{e['id']}:{e['exam_time']}"
        if db.has_reminder(key):
            continue
        loc = e.get("location") or "待定"
        seat = e.get("seat") or ""
        lines = [
            f"考试：{e['name']}",
            f"时间：{exam_dt.strftime('%Y-%m-%d %H:%M')}",
            f"地点：{loc}",
        ]
        if seat:
            lines.append(f"座位：{seat}")
        due.append({
            "key": key,
            "type": "exam",
            "title": f"考试提醒 · {e['name']}",
            "lines": lines,
            "notify_minutes": int(cfg.get("remind_minutes_before_exam", 60)),
            "moment": exam_dt,
        })

    return due, cfg


def _build_html(title, lines):
    rows = "".join(f"<li>{ln}</li>" for ln in lines)
    return (
        f"<div style='font-size:15px;line-height:1.7'>"
        f"<b>{title}</b><ul style='padding-left:18px;margin:6px 0'>{rows}</ul>"
        f"</div>"
    )


def run_tick():
    """执行一轮提醒扫描（遍历所有访客）；异常只记录不抛出（保证调度线程不崩）。"""
    for owner in db.list_owners():
        try:
            due, cfg = collect_due(owner)
            for rem in due:
                ok, msg = send_notify(rem["title"], rem["lines"], cfg)
                if ok:
                    db.add_reminder(rem["key"], _now().strftime("%Y-%m-%d %H:%M:%S"))
                    logging.info("sent: %s (%s)", rem["key"], msg)
                else:
                    logging.error("FAIL %s: %s", rem["key"], msg)
        except Exception as e:
            logging.error("tick error (%s): %s", owner, e)


def _loop(interval):
    while True:
        time.sleep(interval)
        run_tick()


def start(interval=60):
    """启动后台调度线程。"""
    t = threading.Thread(target=_loop, args=(interval,), daemon=True)
    t.start()
    logging.info("调度线程已启动，每 %ss 扫描一次", interval)
    return t
