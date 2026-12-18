class Rejected(Exception):
    """事件不符合 v1 白名单或取值规则。"""


class UsageError(Exception):
    """命令行用法错误，例如没有显式指定串口。"""


class SerialError(Exception):
    """串口打开发送失败。不包含事件正文。"""
