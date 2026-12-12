# -*- coding: utf-8 -*-
"""
小工具：模型输出到 JSON、以及"名字当文件名"的清洗。

重构前这两件事在 manuscript / community / stories / director 里各写了一遍，
而且长度上限还不一致（40 / 64 / 64）。现在只有这一份。
"""

from __future__ import annotations

import json
import re

_BAD_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')

# Windows 上这些名字不能当文件/目录名（带扩展名也不行），建出来资源管理器打不开
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def safe_filename(name: str, max_len: int = 64) -> str:
    """把用户/模型给的名字洗成能当文件名的形状：非法字符换下划线、空白与下划线归一、限长。"""
    text = _BAD_FILENAME_CHARS.sub("_", (name or "").strip())
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"_+", "_", text).strip(" ._")
    if text.split(".")[0].upper() in _RESERVED_NAMES:
        text = text + "_"
    return text[:max_len]


def first_json(raw: str):
    """
    从模型回答里抠出第一段能解析的 JSON：先找 {...}，再退到 [...]
    （模型爱在前后加"好的，这是你要的："和代码围栏）。都解析不出来就返回 None。
    """
    text = raw or ""
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start < 0 or end <= start:
            continue
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            continue
    return None
