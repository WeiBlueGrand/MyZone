# -*- coding: utf-8 -*-
"""统一的业务异常：HTTP 层直接按 status_code 映射，CLI 层直接打印 message。"""


class MyZoneError(Exception):
    """所有业务异常的基类"""

    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFoundError(MyZoneError):
    """资源不存在：角色、会话、配置文件"""

    status_code = 404


class ConflictError(MyZoneError):
    """资源已存在：新建同名角色"""

    status_code = 409


class ConfigError(MyZoneError):
    """配置缺失 / 不合法 / 无法连接"""

    status_code = 400


class LLMError(MyZoneError):
    """模型调用失败：网络错误、HTTP 错误、返回格式异常"""

    status_code = 502
