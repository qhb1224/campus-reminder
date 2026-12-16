# -*- coding: utf-8 -*-
"""日志：同时写 app.log 文件，控制台存在时也输出（兼容 pythonw 无窗口模式）。"""
import logging
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(BASE_DIR, "app.log")


def setup_logging():
    handlers = [logging.FileHandler(LOG_PATH, encoding="utf-8")]
    if sys.stdout is not None:  # pythonw 下 stdout 为 None，跳过控制台输出
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=handlers,
    )


def log(msg):
    logging.info(msg)
