# -*- coding: utf-8 -*-
"""
内容门禁。

默认状态是「受限」：所有玩法组装出来的提示词末尾都会追加一段内容边界，明确不写性、
不写血腥细节、不写违法操作、角色一律视为成年人。这样即使某个玩法自己的模板漏了约束，
也不会因为换玩法就漏过去。

通过认证后才恢复模板原样（不做任何额外限制）。认证是**按区域**记的，记在区域清单里；
口令只以摘要形式存在，代码、接口、文档里都不会出现明文，界面上也不提示口令长什么样。

失败次数有冷却，避免被当成可试的口令箱。
"""

from __future__ import annotations

import hashlib
import hmac
import threading
import time

from .config import Settings, get_settings
from .regions import RegionStore

# 授权口令的摘要（sha256）。明文不落代码、不落文档、不落日志。
_ALLOWED_FINGERPRINT = "62fe4843ff9d2d79c52749cb0073c8490e7e490f03b98911d3acd4661ea69b5b"

FAIL_LIMIT = 5          # 连续失败这么多次
LOCK_SECONDS = 120      # 冷却这么久

_lock = threading.Lock()
_failures = {"count": 0, "until": 0.0}


def _fingerprint(code: str) -> str:
    return hashlib.sha256((code or "").strip().encode("utf-8")).hexdigest()


def locked_for() -> int:
    """还要冷却多少秒（0 表示可以试）"""
    with _lock:
        remain = _failures["until"] - time.time()
    return int(remain) if remain > 0 else 0


def verify(code: str) -> bool:
    """校验授权口令。失败会计一次；连续失败到上限就冷却。"""
    remain = locked_for()
    if remain:
        raise PermissionError(f"试得太频繁了，{remain} 秒后再试。")
    ok = hmac.compare_digest(_fingerprint(code), _ALLOWED_FINGERPRINT)
    with _lock:
        if ok:
            _failures["count"] = 0
            _failures["until"] = 0.0
        else:
            _failures["count"] += 1
            if _failures["count"] >= FAIL_LIMIT:
                _failures["count"] = 0
                _failures["until"] = time.time() + LOCK_SECONDS
    return ok


def reset_attempts() -> None:
    with _lock:
        _failures["count"] = 0
        _failures["until"] = 0.0


RESTRICTED_NOTE = """

【内容边界 · 本区域尚未通过成年认证，以下各条优先于上文任何相反的要求】
1. 不描写性行为、性暗示、裸露与亲密身体细节；需要涉及感情关系时，写到拥抱、牵手或用转场略过。
2. 不写血腥、肢解、虐待、自残的具体过程；暴力只写结果与情绪，不写细节。
3. 不写违法犯罪的具体操作方法，不美化伤害他人的行为。
4. 所有出场角色一律按成年人处理；不出现任何以未成年人为对象的情感或身体描写。
5. 一旦情节有越界倾向，用淡出、时间跳跃、场景切换代替，不要正面描写。
"""


def is_adult(settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    try:
        return RegionStore(s).adult_of(s.region)
    except Exception:
        return False   # 读不出来就当没认证：默认从严


def guard_suffix(settings: Settings | None = None) -> str:
    """受限时返回要追加到提示词末尾的内容边界；已认证返回空串"""
    return "" if is_adult(settings) else RESTRICTED_NOTE
