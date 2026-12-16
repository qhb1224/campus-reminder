# -*- coding: utf-8 -*-
"""配置读写：每个访客（owner）单独一份配置，存于 data.db 的 configs 表。

本机 owner="local" 首次会尝试从旧的 config.json 迁移。
"""
import json
import os

import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

DEFAULT_CONFIG = {
    "smtp_host": "smtp.qq.com",
    "smtp_port": 465,
    "smtp_user": "",
    "smtp_password": "",
    "mail_to": "",
    "push_enabled": True,
    "remind_minutes_before_class": 15,
    "remind_minutes_before_exam": 60,
    "section_starts": [
        "08:00", "08:55", "10:00", "10:55",
        "14:30", "15:25", "16:30", "17:25",
        "19:00", "19:50", "20:40", "21:30",
    ],
    "semester_start_date": "",
}


def _merge(saved):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if isinstance(saved, dict):
        for k in DEFAULT_CONFIG:
            if k in saved:
                cfg[k] = saved[k]
    return cfg


def load(owner="local"):
    text = db.get_config_row(owner)
    if text is None and owner == "local" and os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                text = f.read()
        except Exception:
            text = None
    if text:
        try:
            return _merge(json.loads(text))
        except Exception:
            pass
    return _merge(None)


def save(cfg, owner="local"):
    db.set_config_row(owner, json.dumps(cfg, ensure_ascii=False))
