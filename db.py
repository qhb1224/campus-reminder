# -*- coding: utf-8 -*-
"""SQLite 存储：课程、考试、提醒记录、元信息、多访客配置。

每个浏览器访客由 cookie 分配一个 owner 标识，数据互相隔离。
本机访问（127.0.0.1 / localhost）使用 owner="local"，保留本机原有数据。
"""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data.db")

LOCAL_OWNER = "local"


def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_owner_column(cur, table):
    cols = [r[1] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()]
    if "owner" not in cols:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN owner TEXT DEFAULT 'local'")
        cur.execute(f"UPDATE {table} SET owner='local' WHERE owner IS NULL OR owner=''")


def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            teacher TEXT DEFAULT '',
            day INTEGER NOT NULL,
            start_sec INTEGER NOT NULL,
            end_sec INTEGER NOT NULL,
            weeks TEXT DEFAULT '',
            location TEXT DEFAULT '',
            source TEXT DEFAULT 'manual',
            owner TEXT DEFAULT 'local'
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS week_courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            week INTEGER NOT NULL,
            name TEXT NOT NULL,
            teacher TEXT DEFAULT '',
            day INTEGER NOT NULL,
            start_sec INTEGER NOT NULL,
            end_sec INTEGER NOT NULL,
            location TEXT DEFAULT '',
            source TEXT DEFAULT 'ocr',
            owner TEXT DEFAULT 'local'
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS exams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            exam_time TEXT NOT NULL,
            location TEXT DEFAULT '',
            seat TEXT DEFAULT '',
            source TEXT DEFAULT 'manual',
            owner TEXT DEFAULT 'local'
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS reminders (
            key TEXT PRIMARY KEY,
            sent_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS configs (
            owner TEXT PRIMARY KEY,
            json TEXT NOT NULL
        )
    """)
    for t in ("courses", "week_courses", "exams"):
        _ensure_owner_column(cur, t)
    conn.commit()
    conn.close()


def _rows_to_dicts(rows):
    return [dict(r) for r in rows]


def _o(owner):
    return owner or LOCAL_OWNER


# ---------- 课程 ----------
def list_courses(owner="local"):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM courses WHERE owner=? ORDER BY day, start_sec", (_o(owner),)
    ).fetchall()
    conn.close()
    return _rows_to_dicts(rows)


def replace_courses(courses, owner="local"):
    """全量替换课程。"""
    conn = get_conn()
    conn.execute("DELETE FROM courses WHERE owner=?", (_o(owner),))
    for c in courses:
        conn.execute(
            "INSERT INTO courses (name, teacher, day, start_sec, end_sec, weeks, location, source, owner) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (c["name"], c.get("teacher", ""), c["day"], c["start_sec"], c["end_sec"],
             c.get("weeks", ""), c.get("location", ""), c.get("source", "zf"), _o(owner)),
        )
    conn.commit()
    conn.close()


def add_course(c, owner="local"):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO courses (name, teacher, day, start_sec, end_sec, weeks, location, source, owner) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (c["name"], c.get("teacher", ""), c["day"], c["start_sec"], c["end_sec"],
         c.get("weeks", ""), c.get("location", ""), c.get("source", "manual"), _o(owner)),
    )
    conn.commit()
    cid = cur.lastrowid
    conn.close()
    return cid


def _expand_weeks(s):
    weeks = set()
    for part in str(s or "").replace(",", " ").replace("，", " ").split():
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, _, b = part.partition("-")
            try:
                weeks.update(range(int(a), int(b) + 1))
            except ValueError:
                pass
        else:
            try:
                weeks.add(int(part))
            except ValueError:
                pass
    return weeks


def _compress_weeks(weeks):
    if not weeks:
        return ""
    ws = sorted(weeks)
    out, start, prev = [], ws[0], ws[0]
    for w in ws[1:]:
        if w == prev + 1:
            prev = w
        else:
            out.append(f"{start}-{prev}" if prev > start else str(start))
            start = prev = w
    out.append(f"{start}-{prev}" if prev > start else str(start))
    return ",".join(out)


def _norm_name(s):
    s = str(s or "").replace(" ", "").replace("\u3000", "")
    return s.replace("(", "（").replace(")", "）")


def upsert_course(c, owner="local"):
    """按 (name,day,start_sec,end_sec) 去重合并；返回 (id, 是否合并)。"""
    name = _norm_name(c.get("name", ""))
    conn = get_conn()
    row = conn.execute(
        "SELECT id, weeks, location FROM courses "
        "WHERE name=? AND day=? AND start_sec=? AND end_sec=? AND owner=?",
        (name, c["day"], c["start_sec"], c["end_sec"], _o(owner)),
    ).fetchone()
    merged = _compress_weeks(_expand_weeks(row["weeks"] if row else "") | _expand_weeks(c.get("weeks", "")))
    if row:
        new_loc = c.get("location", "") or ""
        old_loc = row["location"] or ""
        loc = new_loc if len(new_loc) > len(old_loc) else old_loc
        conn.execute("UPDATE courses SET weeks=?, location=? WHERE id=?", (merged, loc, row["id"]))
        conn.commit()
        conn.close()
        return row["id"], True
    cur = conn.execute(
        "INSERT INTO courses (name, teacher, day, start_sec, end_sec, weeks, location, source, owner) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (name, c.get("teacher", ""), c["day"], c["start_sec"], c["end_sec"],
         c.get("weeks", ""), c.get("location", ""), c.get("source", "ocr"), _o(owner)),
    )
    conn.commit()
    conn.close()
    return cur.lastrowid, False


def delete_course(cid, owner="local"):
    conn = get_conn()
    conn.execute("DELETE FROM courses WHERE id=? AND owner=?", (cid, _o(owner)))
    conn.commit()
    conn.close()


def update_course(cid, c, owner="local"):
    conn = get_conn()
    conn.execute(
        "UPDATE courses SET name=?, teacher=?, day=?, start_sec=?, end_sec=?, weeks=?, location=? "
        "WHERE id=? AND owner=?",
        (c["name"], c.get("teacher", ""), int(c["day"]), int(c["start_sec"]),
         int(c["end_sec"]), c.get("weeks", ""), c.get("location", ""), int(cid), _o(owner)),
    )
    conn.commit()
    conn.close()


def update_week_course(cid, c, owner="local"):
    conn = get_conn()
    row = conn.execute(
        "SELECT week FROM week_courses WHERE id=? AND owner=?", (int(cid), _o(owner))
    ).fetchone()
    if not row:
        conn.close()
        return False
    conn.execute(
        "UPDATE week_courses SET name=?, teacher=?, day=?, start_sec=?, end_sec=?, location=? "
        "WHERE id=? AND owner=?",
        (c["name"], c.get("teacher", ""), int(c["day"]), int(c["start_sec"]),
         int(c["end_sec"]), c.get("location", ""), int(cid), _o(owner)),
    )
    conn.commit()
    conn.close()
    return True


def clear_courses(owner="local"):
    conn = get_conn()
    conn.execute("DELETE FROM courses WHERE owner=?", (_o(owner),))
    conn.commit()
    conn.close()


# ---------- 按周课表（截图识别结果，逐周整周替换） ----------
def list_weeks(owner="local"):
    conn = get_conn()
    rows = conn.execute(
        "SELECT DISTINCT week FROM week_courses WHERE owner=? ORDER BY week", (_o(owner),)
    ).fetchall()
    conn.close()
    return [r["week"] for r in rows]


def list_week_courses(week, owner="local"):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM week_courses WHERE week=? AND owner=? ORDER BY day, start_sec",
        (int(week), _o(owner)),
    ).fetchall()
    conn.close()
    return _rows_to_dicts(rows)


def replace_week_courses(week, courses, owner="local"):
    """整周替换：同一周重新上传截图时覆盖该周课表。"""
    conn = get_conn()
    conn.execute("DELETE FROM week_courses WHERE week=? AND owner=?", (int(week), _o(owner)))
    for c in courses:
        conn.execute(
            "INSERT INTO week_courses (week, name, teacher, day, start_sec, end_sec, location, source, owner) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (int(week), c["name"], c.get("teacher", ""), c["day"], c["start_sec"],
             c["end_sec"], c.get("location", ""), c.get("source", "ocr"), _o(owner)),
        )
    conn.commit()
    conn.close()


def delete_week_course(cid, owner="local"):
    conn = get_conn()
    conn.execute("DELETE FROM week_courses WHERE id=? AND owner=?", (int(cid), _o(owner)))
    conn.commit()
    conn.close()


def clear_week_courses(owner="local"):
    conn = get_conn()
    conn.execute("DELETE FROM week_courses WHERE owner=?", (_o(owner),))
    conn.commit()
    conn.close()


# ---------- 考试 ----------
def list_exams(owner="local"):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM exams WHERE owner=? ORDER BY exam_time", (_o(owner),)
    ).fetchall()
    conn.close()
    return _rows_to_dicts(rows)


def replace_exams(exams, owner="local"):
    conn = get_conn()
    conn.execute("DELETE FROM exams WHERE owner=?", (_o(owner),))
    for e in exams:
        conn.execute(
            "INSERT INTO exams (name, exam_time, location, seat, source, owner) VALUES (?,?,?,?,?,?)",
            (e["name"], e["exam_time"], e.get("location", ""), e.get("seat", ""),
             e.get("source", "zf"), _o(owner)),
        )
    conn.commit()
    conn.close()


def add_exam(e, owner="local"):
    conn = get_conn()
    conn.execute(
        "INSERT INTO exams (name, exam_time, location, seat, source, owner) VALUES (?,?,?,?,?,?)",
        (e["name"], e["exam_time"], e.get("location", ""), e.get("seat", ""),
         e.get("source", "manual"), _o(owner)),
    )
    conn.commit()
    conn.close()


def delete_exam(eid, owner="local"):
    conn = get_conn()
    conn.execute("DELETE FROM exams WHERE id=? AND owner=?", (eid, _o(owner)))
    conn.commit()
    conn.close()


def update_exam(eid, e, owner="local"):
    conn = get_conn()
    conn.execute(
        "UPDATE exams SET name=?, exam_time=?, location=?, seat=? WHERE id=? AND owner=?",
        (e["name"], e["exam_time"], e.get("location", ""), e.get("seat", ""), int(eid), _o(owner)),
    )
    conn.commit()
    conn.close()


def clear_exams(owner="local"):
    conn = get_conn()
    conn.execute("DELETE FROM exams WHERE owner=?", (_o(owner),))
    conn.commit()
    conn.close()


# ---------- 提醒记录 ----------
def has_reminder(key):
    conn = get_conn()
    row = conn.execute("SELECT 1 FROM reminders WHERE key=?", (key,)).fetchone()
    conn.close()
    return row is not None


def add_reminder(key, sent_at):
    conn = get_conn()
    conn.execute("INSERT OR IGNORE INTO reminders (key, sent_at) VALUES (?,?)", (key, sent_at))
    conn.commit()
    conn.close()


# ---------- 元信息 ----------
def get_meta(key):
    conn = get_conn()
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else None


def set_meta(key, value):
    conn = get_conn()
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", (key, value))
    conn.commit()
    conn.close()


# ---------- 多访客配置 ----------
def get_config_row(owner):
    conn = get_conn()
    row = conn.execute("SELECT json FROM configs WHERE owner=?", (_o(owner),)).fetchone()
    conn.close()
    return row["json"] if row else None


def set_config_row(owner, text):
    conn = get_conn()
    conn.execute("INSERT OR REPLACE INTO configs (owner, json) VALUES (?,?)", (_o(owner), text))
    conn.commit()
    conn.close()


def list_owners():
    """所有有配置记录的 owner（供提醒调度遍历）。"""
    conn = get_conn()
    rows = conn.execute("SELECT owner FROM configs").fetchall()
    conn.close()
    owners = [r["owner"] for r in rows]
    if LOCAL_OWNER not in owners:
        owners.append(LOCAL_OWNER)
    return owners
